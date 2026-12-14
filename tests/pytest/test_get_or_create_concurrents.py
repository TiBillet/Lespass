"""
Création concurrente du produit vendu (`ProductSold`) et du portefeuille du lieu.
/ Concurrent creation of the sold product (`ProductSold`) and of the venue wallet.

LOCALISATION : tests/pytest/test_get_or_create_concurrents.py

Les deux tables n'ont pas de contrainte d'unicité. Plusieurs requêtes simultanées qui
créent la même ligne doivent pourtant n'en créer qu'UNE : c'est le rôle du verrou
PostgreSQL de `obtenir_ou_creer_produit_vendu` (BaseBillet/services_vente.py) et de
`WalletService.get_or_create_wallet_tenant` (fedow_core/services.py).
/ No unique constraint: concurrent requests must still create a single row (advisory lock).

POURQUOI CES TESTS N'ONT PAS LA MARQUE `django_db` :
Chaque fil (thread) ouvre sa propre connexion à la base. Il ne voit que les lignes
VALIDÉES (commit). Le produit de départ doit donc être validé avant de lancer les fils.
Sous `django_db`, il resterait dans la transaction du test, invisible pour les fils.
`transaction=True` est interdit (il viderait la base de dev, voir le skill
tibillet-test). Les tests écrivent donc pour de vrai, avec des noms uniques (uuid4), et
nettoient ce qui vit dans le schéma du lieu.
/ Threads have their own connection and only see committed rows: no `django_db` mark,
unique names, and cleanup of the tenant rows.

POURQUOI CHAQUE FIL GARDE SA TRANSACTION OUVERTE UN MOMENT :
En caisse, le produit vendu est créé au milieu de la transaction de la vente, qui dure
encore après. C'est là que le doublon naît : la ligne créée par la première caisse
n'est pas encore validée, la seconde ne la voit pas et crée la sienne. Le `sleep`
reproduit cette fin de vente.
/ Each thread keeps its transaction open a moment, like the rest of a sale.

Fiche : TECH_DOC/SESSIONS/CHARGE/CHANTIER-09-get-or-create-concurrents.md

LANCEMENT :
    docker exec lespass_django poetry run pytest tests/pytest/test_get_or_create_concurrents.py -q
"""

import threading
import time
import uuid

import pytest
from django.db import connection, connections, transaction
from django_tenants.utils import tenant_context

# Nombre de requêtes simultanées : dix tireuses ou dix caisses qui démarrent ensemble.
# / Number of simultaneous requests: ten taps or ten tills starting together.
NOMBRE_DE_REQUETES_SIMULTANEES = 10

# Durée pendant laquelle chaque fil garde sa transaction ouverte (la fin de la vente).
# / How long each thread keeps its transaction open (the end of the sale).
DUREE_DE_LA_FIN_DE_VENTE_EN_SECONDES = 0.3


def _lancer_en_meme_temps(tenant, fonction_a_appeler):
    """
    Lance `fonction_a_appeler` dans plusieurs fils en même temps, chacun dans sa propre
    transaction, sur le schéma du lieu. Rend la liste des erreurs levées dans les fils.
    / Runs the function in several threads at once, each in its own transaction.

    La barrière fait partir tous les fils au même instant. Chaque fil ferme sa
    connexion à la fin : sinon les connexions restent ouvertes après le test.
    / The barrier starts all threads at once. Each thread closes its connection.
    """
    barriere_de_depart = threading.Barrier(NOMBRE_DE_REQUETES_SIMULTANEES)
    erreurs_dans_les_fils = []

    def travail_d_un_fil():
        try:
            # La connexion d'un fil part du schéma public : on la place sur le lieu.
            # / A thread's connection starts on public: set it on the venue.
            connection.set_tenant(tenant)
            barriere_de_depart.wait(timeout=10)
            with transaction.atomic():
                fonction_a_appeler()
                time.sleep(DUREE_DE_LA_FIN_DE_VENTE_EN_SECONDES)
        except Exception as erreur:
            erreurs_dans_les_fils.append(erreur)
        finally:
            connections.close_all()

    fils = []
    for _numero_du_fil in range(NOMBRE_DE_REQUETES_SIMULTANEES):
        fil = threading.Thread(target=travail_d_un_fil)
        fils.append(fil)
        fil.start()
    for fil in fils:
        fil.join(timeout=60)

    return erreurs_dans_les_fils


@pytest.fixture
def produit_neuf_jamais_vendu(tenant):
    """
    Un produit du lieu `lespass`, validé en base, qui n'a encore aucun produit vendu.
    À la fin, ses produits vendus sont supprimés et le produit est archivé. Le produit
    n'est pas supprimé : `Product.delete()` déclenche le nettoyage de l'image
    (stdimage), qui plante sur un produit sans image.
    / A committed product with no sold product yet. At the end: sold products deleted,
    product archived (deleting it crashes in the stdimage cleanup).
    """
    from BaseBillet.models import Product, ProductSold

    with tenant_context(tenant):
        produit = Product.objects.create(
            name=f"Test concurrence {uuid.uuid4()}",
            categorie_article=Product.NONE,
            publish=False,
        )

    yield produit

    with tenant_context(tenant):
        ProductSold.objects.filter(product=produit).delete()
        Product.objects.filter(pk=produit.pk).update(archive=True)


def test_dix_caisses_qui_vendent_un_produit_neuf_creent_un_seul_produit_vendu(
    tenant, produit_neuf_jamais_vendu
):
    """
    Dix ventes simultanées du même produit neuf : un seul `ProductSold` en base.
    / Ten simultaneous sales of the same new product: a single `ProductSold`.
    """
    from BaseBillet.models import ProductSold
    from BaseBillet.services_vente import obtenir_ou_creer_produit_vendu

    def vendre_le_produit():
        obtenir_ou_creer_produit_vendu(
            produit=produit_neuf_jamais_vendu,
            evenement=None,
        )

    erreurs_dans_les_fils = _lancer_en_meme_temps(tenant, vendre_le_produit)

    assert erreurs_dans_les_fils == []
    with tenant_context(tenant):
        nombre_de_produits_vendus = ProductSold.objects.filter(
            product=produit_neuf_jamais_vendu,
            event=None,
        ).count()
    assert nombre_de_produits_vendus == 1


def test_un_produit_vendu_deja_en_double_est_relu_sans_erreur(
    tenant, produit_neuf_jamais_vendu
):
    """
    Deux `ProductSold` déjà en base pour le même produit (créés avant le verrou) :
    la fonction ne plante pas et rend toujours le même, celui au plus petit uuid.
    / Two existing duplicates: no error, always the same one (smallest uuid).
    """
    from BaseBillet.models import Product, ProductSold
    from BaseBillet.services_vente import obtenir_ou_creer_produit_vendu

    with tenant_context(tenant):
        premier_doublon = ProductSold.objects.create(
            product=produit_neuf_jamais_vendu,
            event=None,
            categorie_article=Product.NONE,
        )
        second_doublon = ProductSold.objects.create(
            product=produit_neuf_jamais_vendu,
            event=None,
            categorie_article=Product.NONE,
        )
        uuid_attendu = min(premier_doublon.uuid, second_doublon.uuid)

        produit_vendu_rendu = obtenir_ou_creer_produit_vendu(
            produit=produit_neuf_jamais_vendu,
            evenement=None,
        )

    assert produit_vendu_rendu.uuid == uuid_attendu


def _lieu_avec_un_nom_de_schema_jamais_vu(tenant):
    """
    Le lieu `lespass`, avec un nom de schéma unique EN MÉMOIRE seulement (jamais
    enregistré). Le portefeuille du lieu s'appelle « Lieu <schéma> » : ce nom n'existe
    donc pas encore, et le test peut observer sa toute première création.
    / The `lespass` venue with a unique schema name IN MEMORY only (never saved), so
    the venue wallet « Lieu <schema> » does not exist yet.

    Le portefeuille est dans le schéma public : il n'est pas supprimé après le test
    (le supprimer ferait vérifier les clés de tous les schémas, voir tests/PIEGES.md
    13.24). Il reste en base de dev, sous un nom de test.
    / The wallet lives in public and is not deleted (PIEGES 13.24).
    """
    from Customers.models import Client

    lieu_en_memoire = Client.objects.get(pk=tenant.pk)
    lieu_en_memoire.schema_name = f"test-concurrence-{uuid.uuid4()}"
    return lieu_en_memoire


def test_dix_tireuses_qui_demarrent_ensemble_creent_un_seul_portefeuille_du_lieu(
    tenant,
):
    """
    Dix premiers appels simultanés : un seul portefeuille « Lieu <schéma> » en base.
    / Ten simultaneous first calls: a single venue wallet.
    """
    from AuthBillet.models import Wallet
    from fedow_core.services import WalletService

    lieu_en_memoire = _lieu_avec_un_nom_de_schema_jamais_vu(tenant)

    def demarrer_une_tireuse():
        WalletService.get_or_create_wallet_tenant(lieu_en_memoire)

    erreurs_dans_les_fils = _lancer_en_meme_temps(tenant, demarrer_une_tireuse)

    assert erreurs_dans_les_fils == []
    nombre_de_portefeuilles_du_lieu = Wallet.objects.filter(
        origin=tenant,
        name=f"Lieu {lieu_en_memoire.schema_name}",
    ).count()
    assert nombre_de_portefeuilles_du_lieu == 1


def test_un_portefeuille_du_lieu_deja_en_double_fait_planter_l_appel(tenant):
    """
    Deux portefeuilles du lieu déjà en base : l'appel lève MultipleObjectsReturned.
    C'est voulu : ce portefeuille porte de l'argent, un humain choisit, jamais le code.
    / Two existing venue wallets: the call raises. On purpose: a human repairs it.
    """
    from AuthBillet.models import Wallet
    from fedow_core.services import WalletService

    lieu_en_memoire = _lieu_avec_un_nom_de_schema_jamais_vu(tenant)
    nom_du_portefeuille_du_lieu = f"Lieu {lieu_en_memoire.schema_name}"
    Wallet.objects.create(origin=tenant, name=nom_du_portefeuille_du_lieu)
    Wallet.objects.create(origin=tenant, name=nom_du_portefeuille_du_lieu)

    with pytest.raises(Wallet.MultipleObjectsReturned):
        WalletService.get_or_create_wallet_tenant(lieu_en_memoire)
