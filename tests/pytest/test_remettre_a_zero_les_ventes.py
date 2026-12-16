"""
Tests de la commande `remettre_a_zero_les_ventes` (fin du mode école).
/ Tests for the `remettre_a_zero_les_ventes` command (end of training mode).

LOCALISATION : tests/pytest/test_remettre_a_zero_les_ventes.py

Fiche : TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-09-remise-a-zero-mode-ecole.md (§8).

Marque django_db : chaque test tourne dans une transaction annulée à la fin. La
commande supprime les ventes du lieu `lespass` (base de dev partagée) À L'INTÉRIEUR de
cette transaction : rien ne disparaît pour de vrai, les autres sessions ne voient rien.
Le verrou des ventes du lieu est tenu le temps du test (quelques secondes).
/ django_db mark: each test runs in a rolled-back transaction. Deletions happen inside
it: nothing is really deleted.

La personne qui lance la commande est simulée par `PersonneQuiRepond` : elle remplace
`input` et répond « OUI » aux catégories choisies, puis à la confirmation globale.
/ The person running the command is simulated by PersonneQuiRepond (replaces input).

Lancement / Run:
    docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 \
        poetry run pytest tests/pytest/test_remettre_a_zero_les_ventes.py -v"
"""

import io
import uuid
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django_tenants.utils import tenant_context

pytestmark = pytest.mark.django_db

TITRE_VENTES = "Ventes et caisse"
TITRE_BILLETS = "Billets et réservations"
TITRE_ADHESIONS = "Adhésions"
TITRE_RESSOURCES = "Réservations de ressources"
TITRE_BENEVOLES = "Inscriptions de bénévoles"
TITRE_TIREUSES = "Consommations des tireuses"
TITRE_JETONS = "Jetons V2 du lieu (hors FED)"
TITRE_STOCK = "Stock"
TOUS_LES_TITRES = [
    TITRE_VENTES,
    TITRE_BILLETS,
    TITRE_ADHESIONS,
    TITRE_RESSOURCES,
    TITRE_BENEVOLES,
    TITRE_TIREUSES,
    TITRE_JETONS,
    TITRE_STOCK,
]


# ─────────────────────────────────────────────────────────────────────
# La personne qui répond, et le lancement
# / The answering person, and the launch
# ─────────────────────────────────────────────────────────────────────


class PersonneQuiRepond:
    """
    Remplace `input` : répond « OUI » aux catégories de `titres_acceptes`, Entrée aux
    autres, et `confirmation_globale` à la dernière question. Garde les questions posées.
    / Replaces input: "OUI" to the accepted categories, Enter to the others, and the
    global confirmation at the end. Keeps the questions asked.

    `action_avant_la_confirmation` (facultative) est appelée juste avant de répondre à
    la confirmation globale : elle simule une vente passée pendant que la personne lit.
    / Optional action called right before the global confirmation answer.
    """

    def __init__(
        self, titres_acceptes, confirmation_globale, action_avant_la_confirmation=None
    ):
        self.titres_acceptes = titres_acceptes
        self.confirmation_globale = confirmation_globale
        self.action_avant_la_confirmation = action_avant_la_confirmation
        self.questions_posees = []

    def __call__(self, question):
        self.questions_posees.append(question)
        if "retapez le nom du schéma" in question:
            if self.action_avant_la_confirmation is not None:
                self.action_avant_la_confirmation()
            return self.confirmation_globale
        for titre in self.titres_acceptes:
            if f"supprimer : {titre} (" in question:
                return "OUI"
        return ""

    def a_pose_la_question_de(self, titre):
        for question in self.questions_posees:
            if f"supprimer : {titre} (" in question:
                return True
        return False


def lancer_la_commande(tenant, monkeypatch, personne):
    """
    Lance la commande sur le lieu, avec `personne` à la place de `input`.
    / Runs the command on the venue, with `personne` instead of input.

    :return: le texte affiché par la commande
    """
    monkeypatch.setattr("builtins.input", personne)
    sortie = io.StringIO()
    call_command("remettre_a_zero_les_ventes", tenant.schema_name, stdout=sortie)
    return sortie.getvalue()


# ─────────────────────────────────────────────────────────────────────
# Fabriques
# / Factories
# ─────────────────────────────────────────────────────────────────────


def fabriquer_une_vente_en_especes():
    """
    Une vente de caisse réglée en espèces, écrite par le service de vente.
    À appeler dans un tenant_context.
    / A cash POS sale, written by the sale service (inside a tenant_context).
    """
    from BaseBillet.models import PaymentMethod, SaleOrigin
    from fabriques_vente import creer_tarif_vendu, fabriquer_vente_encaissee

    tarif_vendu = creer_tarif_vendu(nom=f"TEST remise a zero {uuid.uuid4().hex[:6]}")
    return fabriquer_vente_encaissee(
        origine=SaleOrigin.LABOUTIK,
        articles=[
            {
                "pricesold": tarif_vendu,
                "quantite": Decimal("1"),
                "prix_unitaire": 500,
                "taux_tva": Decimal("20"),
            },
        ],
        reglements=[{"moyen": PaymentMethod.CASH, "montant": 500}],
    )


def fabriquer_une_adhesion(email=None):
    """
    Une adhésion, avec un compte si `email` est donné. Dans un tenant_context.
    / A membership, with an account when an e-mail is given.
    """
    from AuthBillet.models import TibilletUser
    from BaseBillet.models import Membership

    personne = None
    if email:
        personne = TibilletUser.objects.create(email=email, username=email)
    return Membership.objects.create(user=personne, contribution_value=Decimal("10.00"))


def fabriquer_un_portefeuille():
    from AuthBillet.models import Wallet

    return Wallet.objects.create(name=f"TEST remise a zero {uuid.uuid4().hex[:6]}")


def fabriquer_un_asset(lieu, categorie):
    """
    Une monnaie V2 créée par `lieu`. / A V2 currency created by the venue.
    """
    from fedow_core.models import Asset

    return Asset.objects.create(
        name=f"TEST remise a zero {categorie} {uuid.uuid4().hex[:6]}",
        currency_code="EUR",
        category=categorie,
        wallet_origin=fabriquer_un_portefeuille(),
        tenant_origin=lieu,
    )


def crediter_par_une_transaction(lieu, portefeuille, asset, montant):
    """
    Une recharge : la transaction ET le jeton, cohérents entre eux.
    / A refill: the transaction AND the token, consistent with each other.
    """
    from django.utils import timezone
    from fedow_core.models import Token, Transaction

    Transaction.objects.create(
        sender=asset.wallet_origin,
        receiver=portefeuille,
        asset=asset,
        amount=montant,
        action=Transaction.REFILL,
        tenant=lieu,
        datetime=timezone.now(),
        ip="127.0.0.1",
    )
    jeton, _cree = Token.objects.get_or_create(wallet=portefeuille, asset=asset)
    jeton.value = jeton.value + montant
    jeton.save()
    return jeton


def un_autre_lieu(tenant):
    from Customers.models import Client

    autre_lieu = Client.objects.exclude(
        schema_name__in=["public", tenant.schema_name]
    ).first()
    assert autre_lieu is not None, "Il faut un deuxième lieu dans la base de dev."
    return autre_lieu


# ─────────────────────────────────────────────────────────────────────
# Refus
# / Refusals
# ─────────────────────────────────────────────────────────────────────


def test_tout_refuser_ne_supprime_rien(tenant, monkeypatch):
    """Entrée à chaque question : rien n'est supprimé.
    / Enter to every question: nothing is deleted."""
    from BaseBillet.models import Membership
    from BaseBillet.models_vente import Vente

    with tenant_context(tenant):
        fabriquer_une_vente_en_especes()
        fabriquer_une_adhesion()
        nombre_de_ventes_avant = Vente.objects.count()
        nombre_d_adhesions_avant = Membership.objects.count()

    personne = PersonneQuiRepond(
        titres_acceptes=[], confirmation_globale=tenant.schema_name
    )
    sortie = lancer_la_commande(tenant, monkeypatch, personne)

    assert "rien n'est supprimé" in sortie
    with tenant_context(tenant):
        assert Vente.objects.count() == nombre_de_ventes_avant
        assert Membership.objects.count() == nombre_d_adhesions_avant


def test_ventes_refusees_les_categories_dependantes_ne_sont_pas_proposees(
    tenant, monkeypatch
):
    """Ventes refusées : billets, adhésions, ressources et jetons ne sont pas proposés.
    / Sales refused: dependent categories are not offered."""
    from BaseBillet.models import Membership

    with tenant_context(tenant):
        fabriquer_une_vente_en_especes()
        fabriquer_une_adhesion()
        nombre_d_adhesions_avant = Membership.objects.count()

    personne = PersonneQuiRepond(
        titres_acceptes=[
            TITRE_BILLETS,
            TITRE_ADHESIONS,
            TITRE_RESSOURCES,
            TITRE_JETONS,
        ],
        confirmation_globale=tenant.schema_name,
    )
    lancer_la_commande(tenant, monkeypatch, personne)

    assert personne.a_pose_la_question_de(TITRE_VENTES)
    assert not personne.a_pose_la_question_de(TITRE_BILLETS)
    assert not personne.a_pose_la_question_de(TITRE_ADHESIONS)
    assert not personne.a_pose_la_question_de(TITRE_RESSOURCES)
    assert not personne.a_pose_la_question_de(TITRE_JETONS)
    with tenant_context(tenant):
        assert Membership.objects.count() == nombre_d_adhesions_avant


def test_confirmation_globale_fausse_ne_supprime_rien(tenant, monkeypatch):
    """OUI partout, mais un autre texte à la confirmation globale : rien n'est supprimé.
    / OUI everywhere but a wrong global confirmation: nothing is deleted."""
    from BaseBillet.models_vente import Vente

    with tenant_context(tenant):
        fabriquer_une_vente_en_especes()
        nombre_de_ventes_avant = Vente.objects.count()

    personne = PersonneQuiRepond(
        titres_acceptes=TOUS_LES_TITRES, confirmation_globale="oui"
    )
    sortie = lancer_la_commande(tenant, monkeypatch, personne)

    assert "Confirmation différente : rien n'est supprimé." in sortie
    with tenant_context(tenant):
        assert Vente.objects.count() == nombre_de_ventes_avant


def test_une_vente_passee_avant_la_confirmation_annule_tout(tenant, monkeypatch):
    """Le décompte est refait sous verrou : une vente passée entre le décompte et la
    confirmation annule tout.
    / The count is re-done under the lock: a sale made meanwhile cancels everything."""
    from BaseBillet.models_vente import Vente

    with tenant_context(tenant):
        fabriquer_une_vente_en_especes()

    def vendre_pendant_la_lecture():
        with tenant_context(tenant):
            fabriquer_une_vente_en_especes()

    personne = PersonneQuiRepond(
        titres_acceptes=[TITRE_VENTES],
        confirmation_globale=tenant.schema_name,
        action_avant_la_confirmation=vendre_pendant_la_lecture,
    )
    with pytest.raises(CommandError, match="a changé depuis le décompte"):
        lancer_la_commande(tenant, monkeypatch, personne)

    with tenant_context(tenant):
        assert Vente.objects.count() > 0


# ─────────────────────────────────────────────────────────────────────
# Tout accepté
# / Everything accepted
# ─────────────────────────────────────────────────────────────────────


def test_tout_accepter_vide_chaque_categorie(tenant, monkeypatch):
    """OUI partout : il ne reste rien dans aucune catégorie.
    / OUI everywhere: nothing is left in any category."""
    from BaseBillet.models import (
        Commande,
        LigneArticle,
        Membership,
        Paiement_stripe,
        Reservation,
        Ticket,
    )
    from BaseBillet.models_vente import Reglement, Vente
    from booking.models import Booking, InscriptionBenevole
    from comptabilite.models import ClotureCaisse
    from controlvanne.models import RfidSession
    from inventaire.models import MouvementStock

    with tenant_context(tenant):
        fabriquer_une_vente_en_especes()
        fabriquer_une_adhesion()

    personne = PersonneQuiRepond(
        titres_acceptes=TOUS_LES_TITRES, confirmation_globale=tenant.schema_name
    )
    sortie = lancer_la_commande(tenant, monkeypatch, personne)

    assert "REMISE À ZÉRO FAITE" in sortie
    with tenant_context(tenant):
        modeles_qui_doivent_etre_vides = [
            Vente,
            Reglement,
            LigneArticle,
            ClotureCaisse,
            Paiement_stripe,
            Commande,
            Reservation,
            Ticket,
            Membership,
            Booking,
            InscriptionBenevole,
            RfidSession,
            MouvementStock,
        ]
        for modele in modeles_qui_doivent_etre_vides:
            assert modele.objects.count() == 0, modele.__name__


def test_un_paiement_stripe_lie_a_une_vente_est_supprime_avant_elle(
    tenant, monkeypatch, admin_user
):
    """`Paiement_stripe.vente` est en PROTECT : la remise à zéro aboutit quand même.
    / Paiement_stripe.vente is PROTECT: the reset still succeeds."""
    from BaseBillet.models import Paiement_stripe
    from BaseBillet.models_vente import Vente

    with tenant_context(tenant):
        vente = fabriquer_une_vente_en_especes()
        Paiement_stripe.objects.create(user=admin_user, vente=vente)

    personne = PersonneQuiRepond(
        titres_acceptes=[TITRE_VENTES], confirmation_globale=tenant.schema_name
    )
    lancer_la_commande(tenant, monkeypatch, personne)

    with tenant_context(tenant):
        assert Paiement_stripe.objects.count() == 0
        assert Vente.objects.count() == 0


def test_apres_la_remise_a_zero_la_chaine_des_ventes_repart_au_numero_1(
    tenant, monkeypatch
):
    """Après la remise à zéro, la vente suivante porte le n° 1 et `previous_hmac` vide ;
    aucune clôture ne reste, la suivante portera le n° 1.
    / After the reset, the next sale is n° 1 with an empty previous_hmac."""
    from comptabilite.models import ClotureCaisse

    with tenant_context(tenant):
        fabriquer_une_vente_en_especes()
        fabriquer_une_vente_en_especes()

    personne = PersonneQuiRepond(
        titres_acceptes=[TITRE_VENTES], confirmation_globale=tenant.schema_name
    )
    lancer_la_commande(tenant, monkeypatch, personne)

    with tenant_context(tenant):
        vente_apres = fabriquer_une_vente_en_especes()
        assert vente_apres.numero == 1
        assert vente_apres.previous_hmac == ""
        assert ClotureCaisse.objects.count() == 0
        assert ClotureCaisse.derniere_journaliere() is None


# ─────────────────────────────────────────────────────────────────────
# Jetons
# / Tokens
# ─────────────────────────────────────────────────────────────────────


def test_jetons_du_lieu_a_zero_fed_et_autre_lieu_intacts(tenant, monkeypatch, settings):
    """Les jetons des monnaies du lieu passent à 0 et leurs transactions disparaissent.
    Le jeton FED du même portefeuille, et le jeton d'une monnaie d'un autre lieu, ne
    bougent pas. Le portefeuille et les assets restent.
    / The venue's tokens go to 0; FED and another venue's token do not move.

    Le FED est créé ICI avec `tenant_origin` = le lieu : le pire cas. Seule sa
    catégorie l'exclut de la remise à zéro. Sa création locale est interdite par
    défaut (`Asset.save`) : le réglage de test `FEDOW_AUTORISER_ASSET_FED_LOCAL` la
    permet.
    / FED created here with the venue as origin (worst case): only its category
    excludes it. Local FED creation needs the test setting."""
    settings.FEDOW_AUTORISER_ASSET_FED_LOCAL = True
    from AuthBillet.models import Wallet
    from fedow_core.models import Asset, Token, Transaction

    autre_lieu = un_autre_lieu(tenant)
    with tenant_context(tenant):
        portefeuille = fabriquer_un_portefeuille()
        asset_du_lieu = fabriquer_un_asset(tenant, Asset.TLF)
        asset_fed = fabriquer_un_asset(tenant, Asset.FED)
        asset_d_un_autre_lieu = fabriquer_un_asset(autre_lieu, Asset.TLF)
        jeton_du_lieu = crediter_par_une_transaction(
            tenant, portefeuille, asset_du_lieu, 2000
        )
        jeton_fed = crediter_par_une_transaction(tenant, portefeuille, asset_fed, 700)
        jeton_d_un_autre_lieu = crediter_par_une_transaction(
            autre_lieu, portefeuille, asset_d_un_autre_lieu, 300
        )

    personne = PersonneQuiRepond(
        titres_acceptes=[TITRE_VENTES, TITRE_JETONS],
        confirmation_globale=tenant.schema_name,
    )
    lancer_la_commande(tenant, monkeypatch, personne)

    with tenant_context(tenant):
        assert Token.objects.get(pk=jeton_du_lieu.pk).value == 0
        assert Transaction.objects.filter(asset=asset_du_lieu).count() == 0
        assert Token.objects.get(pk=jeton_fed.pk).value == 700
        assert Transaction.objects.filter(asset=asset_fed).count() == 1
        assert Token.objects.get(pk=jeton_d_un_autre_lieu.pk).value == 300
        assert Wallet.objects.filter(pk=portefeuille.pk).exists()
        assert Asset.objects.filter(pk=asset_du_lieu.pk).exists()


def test_une_transaction_du_lieu_faite_dans_un_autre_lieu_bloque_les_jetons(
    tenant, monkeypatch
):
    """Une transaction d'une monnaie du lieu faite dans un autre lieu : la catégorie
    « jetons » est bloquée, sans question.
    / A transaction of the venue's currency made elsewhere blocks the token category."""
    from fedow_core.models import Asset, Token

    autre_lieu = un_autre_lieu(tenant)
    with tenant_context(tenant):
        portefeuille = fabriquer_un_portefeuille()
        asset_du_lieu = fabriquer_un_asset(tenant, Asset.TLF)
        jeton = crediter_par_une_transaction(
            autre_lieu, portefeuille, asset_du_lieu, 1000
        )

    personne = PersonneQuiRepond(
        titres_acceptes=[TITRE_VENTES, TITRE_JETONS],
        confirmation_globale=tenant.schema_name,
    )
    sortie = lancer_la_commande(tenant, monkeypatch, personne)

    assert "BLOQUÉE" in sortie
    assert not personne.a_pose_la_question_de(TITRE_JETONS)
    with tenant_context(tenant):
        assert Token.objects.get(pk=jeton.pk).value == 1000


# ─────────────────────────────────────────────────────────────────────
# Stock
# ─────────────────────────────────────────────────────────────────────


def test_stock_garde_a_zero_non_suivi_avec_son_unite_et_reprend_le_suivi(
    tenant, monkeypatch
):
    """Les mouvements sont supprimés ; le stock reste, à 0, non suivi, avec son unité.
    Le suivi se reprend ensuite normalement.
    / Movements deleted; the stock stays at 0, untracked, with its unit; tracking resumes."""
    from BaseBillet.models import Product
    from inventaire.models import MouvementStock, Stock, UniteStock
    from inventaire.services import StockService

    with tenant_context(tenant):
        produit = Product.objects.create(
            name=f"TEST remise a zero biere {uuid.uuid4().hex[:6]}",
            methode_caisse=Product.VENTE,
        )
        stock = Stock.objects.create(
            product=produit,
            quantite=5000,
            unite=UniteStock.CL,
            seuil_alerte=500,
            actif=True,
        )
        StockService.ajuster_inventaire(stock=stock, stock_reel=4000, motif="TEST")

    personne = PersonneQuiRepond(
        titres_acceptes=[TITRE_STOCK], confirmation_globale=tenant.schema_name
    )
    lancer_la_commande(tenant, monkeypatch, personne)

    with tenant_context(tenant):
        stock_apres = Stock.objects.get(pk=stock.pk)
        assert stock_apres.quantite == 0
        assert stock_apres.actif is False
        assert stock_apres.unite == UniteStock.CL
        assert stock_apres.seuil_alerte == 500
        assert MouvementStock.objects.count() == 0

        StockService.reprendre_suivi(stock_apres, quantite_comptee=3000)
        stock_repris = Stock.objects.get(pk=stock.pk)
        assert stock_repris.actif is True
        assert stock_repris.quantite == 3000


# ─────────────────────────────────────────────────────────────────────
# Blocages, jamais touché, décompte
# / Blocks, never touched, count
# ─────────────────────────────────────────────────────────────────────


def test_un_financement_global_bloque_les_ventes(tenant, monkeypatch, admin_user):
    """`GlobalFunding.ligne_article` est en PROTECT : la catégorie « ventes » est
    bloquée, et ses dépendantes ne sont pas proposées.
    / A GlobalFunding blocks the sales category and its dependents."""
    from BaseBillet.models_vente import Vente
    from crowds.models import GlobalFunding

    with tenant_context(tenant):
        vente = fabriquer_une_vente_en_especes()
        GlobalFunding.objects.create(
            amount_funded=500,
            user=admin_user,
            ligne_article=vente.articles.first(),
        )

    personne = PersonneQuiRepond(
        titres_acceptes=TOUS_LES_TITRES, confirmation_globale=tenant.schema_name
    )
    sortie = lancer_la_commande(tenant, monkeypatch, personne)

    assert "BLOQUÉE" in sortie
    assert not personne.a_pose_la_question_de(TITRE_VENTES)
    assert not personne.a_pose_la_question_de(TITRE_ADHESIONS)
    with tenant_context(tenant):
        assert Vente.objects.filter(pk=vente.pk).exists()


def test_comptes_portefeuilles_produits_et_evenements_ne_sont_jamais_touches(
    tenant, monkeypatch
):
    """Après une remise à zéro complète : mêmes produits, événements, points de vente,
    responsables de caisse ; le compte et le portefeuille d'un adhérent restent.
    / After a full reset: same products, events, POS; the member's account stays."""
    from AuthBillet.models import TibilletUser
    from BaseBillet.models import Event, Product
    from laboutik.models import PointDeVente, ResponsableCaisse

    email_de_l_adherent = f"remise-a-zero-{uuid.uuid4().hex[:6]}@example.org"
    with tenant_context(tenant):
        fabriquer_une_vente_en_especes()
        adhesion = fabriquer_une_adhesion(email=email_de_l_adherent)
        adherent = adhesion.user
        adherent.wallet = fabriquer_un_portefeuille()
        adherent.save()
        uuid_du_portefeuille = adherent.wallet.uuid
        nombres_avant = [
            Product.objects.count(),
            Event.objects.count(),
            PointDeVente.objects.count(),
            ResponsableCaisse.objects.count(),
        ]

    personne = PersonneQuiRepond(
        titres_acceptes=TOUS_LES_TITRES, confirmation_globale=tenant.schema_name
    )
    lancer_la_commande(tenant, monkeypatch, personne)

    with tenant_context(tenant):
        nombres_apres = [
            Product.objects.count(),
            Event.objects.count(),
            PointDeVente.objects.count(),
            ResponsableCaisse.objects.count(),
        ]
        assert nombres_apres == nombres_avant
        adherent_apres = TibilletUser.objects.get(email=email_de_l_adherent)
        assert adherent_apres.wallet.uuid == uuid_du_portefeuille


def test_le_decompte_affiche_les_premiers_emails(tenant, monkeypatch):
    """Le décompte des adhésions montre les e-mails des adhérents, sans doublon.
    / The membership count shows the members' e-mails, without duplicates."""
    email_de_l_adherent = f"0000-remise-a-zero-{uuid.uuid4().hex[:6]}@example.org"
    with tenant_context(tenant):
        adhesion = fabriquer_une_adhesion(email=email_de_l_adherent)
        from BaseBillet.models import Membership

        Membership.objects.create(user=adhesion.user)

    personne = PersonneQuiRepond(
        titres_acceptes=[], confirmation_globale=tenant.schema_name
    )
    sortie = lancer_la_commande(tenant, monkeypatch, personne)

    assert sortie.count(email_de_l_adherent) == 1
