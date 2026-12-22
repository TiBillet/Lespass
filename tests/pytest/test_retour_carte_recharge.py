"""
tests/pytest/test_retour_carte_recharge.py
Popup « check carte » : la zone « Recharger » et ses etapes.
/ Card check popup: the "Top up" zone and its steps.

LOCALISATION : tests/pytest/test_retour_carte_recharge.py

CE QUI EST TESTE / WHAT IS TESTED
---------------------------------
1. retour_carte() propose les produits de recharge du LIEU, depuis n'importe
   quel point de vente (uuid_pv envoye par hx_check_card.html) — meme un PV
   qui ne contient aucun produit de recharge, comme le Bar. Rien sans PV.
   Regle : la zone ne s'affiche que si le responsable de caisse de la session
   est en « mode recharge » (ResponsableCaisse.mode_recharge). Un point de vente
   Cashless chez le responsable ne suffit pas.
2. recharge_carte() renvoie la zone a chaque etape : QUOI, COMBIEN,
   MONTANT LIBRE (valide ou non), CONFIRMER.
3. Les champs de l'etape CONFIRMER, postes tels quels vers les vues
   existantes, creditent bien la carte :
   - recharge payante (RE) → payer() en especes ;
   - recharge offerte (RC) → identifier_client().

/ 1. retour_carte() offers the current POS top-ups. 2. recharge_carte()
renders each step. 3. The confirm step fields, posted to the existing views,
really credit the card.

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_retour_carte_recharge.py -v
"""

import re
import uuid as uuid_module

import pytest
from django.db.models import Q
from django.test import Client as ClientHttpDjango
from django_tenants.utils import schema_context, tenant_context

from AuthBillet.models import TibilletUser, Wallet
from BaseBillet.models import LigneArticle, Product
from Customers.models import Client
from QrcodeCashless.models import CarteCashless, Detail
from fedow_core.models import Asset, Token, Transaction
from fedow_core.services import WalletService
from fabriques_responsable_caisse import (
    ouvrir_la_caisse_en_session,
    ouvrir_la_caisse_pour_ce_compte,
)
from laboutik.models import ResponsableCaisse, responsable_de_la_carte

# Prefixe pour reconnaitre les donnees de ce fichier (base de dev, sans rollback)
# / Prefix to recognise this file's data (dev DB, no rollback)
PREFIXE = "[rc_test]"
TAG_CAISSIER = "RCT00001"
TAG_CLIENT = "RCT00002"

URL_RETOUR_CARTE = "/laboutik/paiement/retour_carte/"
URL_RECHARGE_CARTE = "/laboutik/paiement/recharge_carte/"
URL_PAYER = "/laboutik/paiement/payer/"
URL_IDENTIFIER_CLIENT = "/laboutik/paiement/identifier_client/"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def tenant_lespass():
    return Client.objects.get(schema_name="lespass")


@pytest.fixture(scope="module")
def produits_de_recharge(tenant_lespass):
    """
    Deux monnaies du lieu : locale (TLF) et cadeau (TNF).
    Le signal post_save de Asset (fedow_core/signals.py) cree pour chacune un
    Product de recharge avec les tarifs 1, 5, 10 et Libre.
    / Two venue currencies. The Asset post_save signal creates a top-up
    Product for each, with prices 1, 5, 10 and Free.
    """
    with tenant_context(tenant_lespass):
        wallet_du_lieu, _created = Wallet.objects.get_or_create(name=f"{PREFIXE} Lieu")
        asset_local, _created = Asset.objects.get_or_create(
            name=f"{PREFIXE} Locale",
            category=Asset.TLF,
            defaults={
                "currency_code": "EUR",
                "wallet_origin": wallet_du_lieu,
                "tenant_origin": tenant_lespass,
            },
        )
        asset_cadeau, _created = Asset.objects.get_or_create(
            name=f"{PREFIXE} Cadeau",
            category=Asset.TNF,
            defaults={
                "currency_code": "EUR",
                "wallet_origin": wallet_du_lieu,
                "tenant_origin": tenant_lespass,
            },
        )
        # Reactive les monnaies archivees par le run precedent (voir fin de fixture).
        # Le signal propage l'archivage de l'Asset vers son Product de recharge.
        # / Re-enable the currencies archived by the previous run (see fixture end).
        for asset_de_test in (asset_local, asset_cadeau):
            if asset_de_test.archive or not asset_de_test.active:
                asset_de_test.archive = False
                asset_de_test.active = True
                asset_de_test.save()
        produit_local = Product.objects.get(asset=asset_local)
        produit_cadeau = Product.objects.get(asset=asset_cadeau)
        Product.objects.filter(pk__in=[produit_local.pk, produit_cadeau.pk]).update(
            archive=False, publish=True
        )
        yield {
            "asset_local": asset_local,
            "asset_cadeau": asset_cadeau,
            "produit_local": produit_local,
            "produit_cadeau": produit_cadeau,
        }

        # Par precaution, on retire ces produits de tout point de vente : ils ne
        # doivent pas s'afficher dans la vraie caisse.
        # / Just in case, remove these products from every POS.
        from laboutik.models import PointDeVente

        for produit_de_test in (produit_local, produit_cadeau):
            for pv in PointDeVente.objects.filter(products=produit_de_test):
                pv.products.remove(produit_de_test)

        # La recharge est proposee depuis TOUS les PV : une monnaie de test active
        # apparaitrait dans la vraie caisse. On l'archive en partant.
        # / Top-ups are offered from EVERY POS: an active test currency would show
        # up in the real POS. Archive it on the way out.
        # active=False aussi : d'autres tests prennent « le premier asset TLF actif »
        # (ex : test_pos_views_data) et tomberaient sur cette monnaie archivee.
        # / active=False too: other tests pick "the first active TLF asset".
        for asset_de_test in (asset_local, asset_cadeau):
            asset_de_test.archive = True
            asset_de_test.active = False
            asset_de_test.save()


@pytest.fixture
def carte_caissier(tenant_lespass):
    """Carte primaire du caissier : la carte du compte du responsable de caisse (le
    responsable est cree par la fixture `point_de_vente`).
    / Cashier's primary card: the register manager account's card."""
    with schema_context("lespass"):
        detail, _created = Detail.objects.get_or_create(
            base_url=f"{PREFIXE}_DETAIL",
            origine=tenant_lespass,
            defaults={"generation": 0},
        )
        adresse_du_responsable = f"{PREFIXE}_responsable@tibillet.localhost"
        compte_du_responsable, _created = TibilletUser.objects.get_or_create(
            email=adresse_du_responsable,
            defaults={
                "username": adresse_du_responsable,
                "espece": TibilletUser.TYPE_HUM,
            },
        )
        carte, _created = CarteCashless.objects.get_or_create(
            tag_id=TAG_CAISSIER,
            defaults={
                "number": TAG_CAISSIER,
                "uuid": uuid_module.uuid4(),
                "detail": detail,
            },
        )
        carte.user = compte_du_responsable
        carte.save(update_fields=["user"])
        yield carte


@pytest.fixture
def point_de_vente(carte_caissier, produits_de_recharge):
    """
    Un point de vente comme le Bar : il accepte les especes mais ne contient
    AUCUN produit de recharge. La recharge doit quand meme etre proposee et
    acceptee (regle : recharge depuis tous les PV), a condition que le responsable
    soit en mode recharge (fixture carte_caissier_en_mode_recharge).
    Le responsable de caisse du caissier y a acces.
    / A POS like the Bar: accepts cash but holds NO top-up product. Top-ups
    must still be offered and accepted (rule: top-up from every POS).
    """
    from laboutik.models import PointDeVente, ResponsableCaisse

    with schema_context("lespass"):
        pv, _created = PointDeVente.objects.get_or_create(
            name=f"{PREFIXE} PV",
            defaults={"comportement": "V", "hidden": False},
        )
        pv.accepte_especes = True
        pv.save()
        pv.products.remove(produits_de_recharge["produit_local"])
        pv.products.remove(produits_de_recharge["produit_cadeau"])
        responsable, _created = ResponsableCaisse.objects.get_or_create(
            user=carte_caissier.user,
            defaults={"edit_mode": False},
        )
        responsable.points_de_vente.add(pv)
        yield pv
        # La base de dev n'a pas de rollback : le responsable de test est retire.
        # / The dev DB has no rollback: the test manager is removed.
        responsable.delete()


@pytest.fixture
def carte_caissier_en_mode_recharge(carte_caissier, point_de_vente):
    """
    Le responsable de caisse du caissier passe en « mode recharge » pendant le test.
    Sans lui, la zone « Recharger » est cachee et le serveur refuse la recharge.
    La base de dev n'a pas de rollback : la case est remise a faux a la fin.
    / The cashier's register manager is in top-up mode during the test, reset after.
    """
    with schema_context("lespass"):
        responsable = responsable_de_la_carte(carte_caissier)
        responsable.mode_recharge = True
        responsable.save(update_fields=["mode_recharge"])
        yield responsable
        responsable.mode_recharge = False
        responsable.save(update_fields=["mode_recharge"])


@pytest.fixture
def point_de_vente_cashless_du_caissier(carte_caissier, point_de_vente):
    """
    Un point de vente CASHLESS donne au responsable de caisse du caissier.
    Il ne donne PAS le droit de recharger : seul le mode recharge le donne.
    Cache (hidden) pour ne pas apparaitre dans la vraie caisse.
    / A CASHLESS POS given to the cashier's register manager. It does NOT grant the
    top-up right.
    Hidden so it does not show up in the real POS.
    """
    from laboutik.models import PointDeVente

    with schema_context("lespass"):
        pv_cashless, _created = PointDeVente.objects.get_or_create(
            name=f"{PREFIXE} PV Cashless",
            defaults={"comportement": PointDeVente.CASHLESS, "hidden": True},
        )
        responsable = responsable_de_la_carte(carte_caissier)
        responsable.points_de_vente.add(pv_cashless)
        yield pv_cashless
        # Retire le PV du responsable : il ne doit pas rester dans la base de dev
        # / Remove the POS from the manager: it must not stay in the dev DB
        responsable.points_de_vente.remove(pv_cashless)
        # Vide le PV par precaution : rien ne doit rester rattache dans la base de dev
        # / Empty the POS just in case: nothing must stay attached in the dev DB
        pv_cashless.products.clear()


@pytest.fixture
def carte_client(tenant_lespass):
    """Carte anonyme du client, wallet vide. / Anonymous client card, empty wallet."""
    with schema_context("lespass"):
        detail, _created = Detail.objects.get_or_create(
            base_url=f"{PREFIXE}_DETAIL",
            origine=tenant_lespass,
            defaults={"generation": 0},
        )
        wallet_client = Wallet.objects.create(name=f"{PREFIXE} Wallet client")
        CarteCashless.objects.filter(tag_id=TAG_CLIENT).delete()
        carte = CarteCashless.objects.create(
            tag_id=TAG_CLIENT,
            number=TAG_CLIENT,
            uuid=uuid_module.uuid4(),
            detail=detail,
            wallet_ephemere=wallet_client,
        )
        yield carte
        # Nettoyage dans l'ordre des FK / Cleanup in FK order
        # La recharge cree une Transaction dont le wallet est le destinataire (FK PROTECT)
        # / The top-up creates a Transaction whose receiver is the wallet (PROTECT FK)
        LigneArticle.objects.filter(carte=carte).delete()
        Transaction.objects.filter(
            Q(card=carte) | Q(receiver=wallet_client) | Q(sender=wallet_client)
        ).delete()
        Token.objects.filter(wallet=wallet_client).delete()
        carte.delete()
        wallet_client.delete()


def _client_connecte_admin(tenant_lespass, mode_recharge=False, ouvrir_la_caisse=True):
    """
    Client HTTP connecte en admin du tenant (meme pattern que test_pos_vider_carte).
    / HTTP client logged in as tenant admin (same pattern as test_pos_vider_carte).
    """
    client_http = ClientHttpDjango(HTTP_HOST="lespass.tibillet.localhost")
    email = "rc_test-admin@tibillet.localhost"
    utilisateur, _created = TibilletUser.objects.get_or_create(
        email=email,
        defaults={
            "username": email,
            "espece": TibilletUser.TYPE_HUM,
            "is_staff": True,
            "is_active": True,
        },
    )
    utilisateur.client_admin.add(tenant_lespass)
    if not utilisateur.is_active or utilisateur.espece != TibilletUser.TYPE_HUM:
        utilisateur.is_active = True
        utilisateur.espece = TibilletUser.TYPE_HUM
        utilisateur.save(update_fields=["is_active", "espece"])
    client_http.force_login(utilisateur)
    if ouvrir_la_caisse:
        # La caisse exige un responsable en session, même pour un admin du lieu : l'admin
        # l'est ici, avec tous les points de vente créés AVANT cet appel (les fixtures).
        # `mode_recharge=True` pour les écrans de recharge.
        # / The register needs a manager in session, even for a venue admin: the admin
        # is it here, with every POS created BEFORE this call (the fixtures).
        with tenant_context(tenant_lespass):
            ouvrir_la_caisse_pour_ce_compte(
                client_http, utilisateur, mode_recharge=mode_recharge
            )
    return client_http


@pytest.fixture(autouse=True)
def _supprimer_le_responsable_de_caisse_de_l_admin_de_test(tenant_lespass):
    """
    La base de dev n'a pas de rollback : le responsable de caisse créé pour l'admin de
    test est supprimé à la fin de chaque test, pour ne pas rester dans la vraie liste.
    / The dev DB has no rollback: the manager created for the test admin is deleted at
    the end of each test.
    """
    yield
    with tenant_context(tenant_lespass):
        ResponsableCaisse.objects.filter(
            user__email="rc_test-admin@tibillet.localhost"
        ).delete()


def _ouvrir_la_caisse_du_caissier(client_http, carte_caissier):
    """
    Ouvre la caisse dans la session du client avec le responsable de caisse du caissier
    (le compte de sa carte).
    / Opens the register in the client's session with the cashier's register manager.
    """
    with schema_context("lespass"):
        responsable_du_caissier = responsable_de_la_carte(carte_caissier)
    ouvrir_la_caisse_en_session(client_http, responsable_du_caissier)


def _tarif(produit, montant_en_euros=None, libre=False):
    """Retrouve un tarif du produit de recharge. / Finds a top-up price."""
    with schema_context("lespass"):
        if libre:
            return produit.prices.get(free_price=True)
        return produit.prices.get(prix=montant_en_euros, free_price=False)


def _champs_du_formulaire_de_recharge(contenu_html):
    """
    Lit les champs caches de #card-recharge-form dans le HTML rendu.
    C'est exactement ce que htmx enverra (hx-include).
    / Reads #card-recharge-form hidden fields: exactly what htmx will send.
    """
    import re

    debut = contenu_html.index('id="card-recharge-form"')
    fin = contenu_html.index("</form>", debut)
    bloc_du_formulaire = contenu_html[debut:fin]
    champs = {}
    for nom, valeur in re.findall(
        r'name="([^"]+)" value="([^"]*)"', bloc_du_formulaire
    ):
        champs[nom] = valeur
    return champs


def _champs_de_recharge_forges_a_la_main(
    carte_client, point_de_vente, produit, tarif, total_centimes
):
    """
    Les champs de #card-recharge-form, écrits à la main : un POST forcé par un
    responsable qui n'a pas le droit de recharger (recharge_carte lui répond 403).
    / #card-recharge-form fields written by hand: a forged POST by a manager without
      the top-up right (recharge_carte answers 403).
    """
    return {
        "tag_id": carte_client.tag_id,
        "uuid_pv": str(point_de_vente.uuid),
        "total": str(total_centimes),
        "cle_idempotence_paiement": str(uuid_module.uuid4()),
        f"repid-{produit.uuid}--{tarif.uuid}": "1",
    }


# ---------------------------------------------------------------------------
# 1. retour_carte : la zone « Recharger » suit le point de vente
# ---------------------------------------------------------------------------


def test_retour_carte_avec_point_de_vente_affiche_les_tuiles_de_recharge(
    tenant_lespass,
    point_de_vente,
    carte_caissier_en_mode_recharge,
    carte_caissier,
    carte_client,
    produits_de_recharge,
):
    client_http = _client_connecte_admin(tenant_lespass)
    _ouvrir_la_caisse_du_caissier(client_http, carte_caissier)
    reponse = client_http.post(
        URL_RETOUR_CARTE,
        {
            "tag_id": carte_client.tag_id,
            "uuid_pv": str(point_de_vente.uuid),
        },
    )
    contenu = reponse.content.decode()

    assert reponse.status_code == 200
    # Le PV ne contient aucun produit de recharge : les tuiles s'affichent quand meme
    # / The POS holds no top-up product: tiles are shown anyway
    with schema_context("lespass"):
        assert not point_de_vente.products.filter(
            methode_caisse__in=["RE", "RC", "TM"]
        ).exists()
    assert 'data-testid="recharge-produit-1"' in contenu
    assert produits_de_recharge["asset_local"].name in contenu
    assert produits_de_recharge["asset_cadeau"].name in contenu
    # La reference de la carte est son numero imprime, jamais son tag NFC
    # / The card reference is its printed number, never its NFC tag
    assert re.search(r'class="card-ref">[^<]*RCT00002', contenu)


def test_retour_carte_sans_point_de_vente_ne_propose_pas_de_recharge(
    tenant_lespass, carte_client
):
    client_http = _client_connecte_admin(tenant_lespass)
    reponse = client_http.post(URL_RETOUR_CARTE, {"tag_id": carte_client.tag_id})
    contenu = reponse.content.decode()

    assert reponse.status_code == 200
    assert 'data-testid="retour-carte-anonyme"' in contenu
    assert 'data-testid="recharge-produit-1"' not in contenu


def test_retour_carte_avec_pv_cashless_mais_sans_mode_recharge_masque_la_recharge(
    tenant_lespass,
    point_de_vente,
    point_de_vente_cashless_du_caissier,
    carte_caissier,
    carte_client,
    produits_de_recharge,
):
    """
    Le responsable de caisse a un point de vente Cashless, mais pas le mode recharge :
    pas de zone « Recharger ».
    / The register manager has a Cashless POS but no top-up mode: no "Top up" zone.
    """
    client_http = _client_connecte_admin(tenant_lespass)
    _ouvrir_la_caisse_du_caissier(client_http, carte_caissier)
    reponse = client_http.post(
        URL_RETOUR_CARTE,
        {
            "tag_id": carte_client.tag_id,
            "uuid_pv": str(point_de_vente.uuid),
        },
    )
    contenu = reponse.content.decode()

    assert reponse.status_code == 200
    assert 'data-testid="recharge-produit-1"' not in contenu


def test_retour_carte_sans_responsable_renvoie_vers_l_ecran_d_ouverture(
    tenant_lespass,
    point_de_vente,
    carte_caissier_en_mode_recharge,
    carte_client,
    produits_de_recharge,
):
    """
    Aucun responsable de caisse dans la session, même pour un admin du lieu : la caisse
    renvoie vers l'écran d'ouverture (302), sans aucune zone de recharge.
    / No register manager in the session, even for a venue admin: redirect to the
    opening screen (302), no top-up zone.
    """
    client_http = _client_connecte_admin(tenant_lespass, ouvrir_la_caisse=False)
    reponse = client_http.post(
        URL_RETOUR_CARTE,
        {"tag_id": carte_client.tag_id, "uuid_pv": str(point_de_vente.uuid)},
    )

    assert reponse.status_code == 302
    assert "/laboutik/caisse/" in reponse["Location"]
    assert 'data-testid="recharge-produit-1"' not in reponse.content.decode()


def test_retour_carte_inconnue_propose_de_scanner_une_autre_carte(tenant_lespass):
    client_http = _client_connecte_admin(tenant_lespass)
    reponse = client_http.post(URL_RETOUR_CARTE, {"tag_id": "RCTXXXXX"})
    contenu = reponse.content.decode()

    assert 'data-testid="retour-carte-erreur"' in contenu
    assert 'data-testid="retour-carte-btn-rescanner"' in contenu
    assert 'data-testid="retour-carte-recharge"' not in contenu


def test_retour_carte_connue_affiche_les_boutons_cloturer_et_vider(
    tenant_lespass, carte_client
):
    """
    Carte connue : « Autres actions sur la carte » contient deux boutons.
    Chacun poste la carte scannee vers vider_carte_preview, avec son choix.
    / Known card: "Other card actions" holds two buttons posting to
    vider_carte_preview, each with its choice.
    """
    client_http = _client_connecte_admin(tenant_lespass)
    reponse = client_http.post(URL_RETOUR_CARTE, {"tag_id": carte_client.tag_id})
    contenu = reponse.content.decode()

    assert reponse.status_code == 200
    assert 'data-testid="retour-carte-autres-actions"' in contenu
    assert 'data-testid="retour-carte-btn-cloturer"' in contenu
    assert 'data-testid="retour-carte-btn-vider"' in contenu
    assert 'hx-post="/laboutik/paiement/vider_carte/preview/"' in contenu
    assert (
        f'"tag_id": "{carte_client.tag_id}", "action_carte": "cloturer"' in contenu
    )
    assert f'"tag_id": "{carte_client.tag_id}", "action_carte": "vider"' in contenu


def test_retour_carte_inconnue_masque_les_autres_actions(tenant_lespass):
    client_http = _client_connecte_admin(tenant_lespass)
    reponse = client_http.post(URL_RETOUR_CARTE, {"tag_id": "RCTXXXXX"})
    contenu = reponse.content.decode()

    assert 'data-testid="retour-carte-erreur"' in contenu
    assert 'data-testid="retour-carte-autres-actions"' not in contenu


# ---------------------------------------------------------------------------
# 2. recharge_carte : les etapes (POST, cumul « +1 / +5 / +10 »)
# ---------------------------------------------------------------------------


def test_recharge_etape_combien_affiche_les_tarifs_du_produit(
    tenant_lespass, point_de_vente, carte_client, produits_de_recharge
):
    client_http = _client_connecte_admin(tenant_lespass, mode_recharge=True)
    reponse = client_http.post(
        URL_RECHARGE_CARTE,
        {
            "tag_id": carte_client.tag_id,
            "uuid_pv": str(point_de_vente.uuid),
            "produit": str(produits_de_recharge["produit_local"].uuid),
        },
    )
    contenu = reponse.content.decode()

    assert reponse.status_code == 200
    assert 'aria-pressed="true"' in contenu
    assert 'data-testid="recharge-montant-libre"' in contenu
    assert 'data-testid="recharge-confirmation"' not in contenu


def test_recharge_tarif_fixe_affiche_la_confirmation_et_les_especes(
    tenant_lespass, point_de_vente, carte_client, produits_de_recharge
):
    produit_local = produits_de_recharge["produit_local"]
    tarif_5_euros = _tarif(produit_local, montant_en_euros=5)
    client_http = _client_connecte_admin(tenant_lespass, mode_recharge=True)
    reponse = client_http.post(
        URL_RECHARGE_CARTE,
        {
            "tag_id": carte_client.tag_id,
            "uuid_pv": str(point_de_vente.uuid),
            "produit": str(produit_local.uuid),
            "ajouts": str(tarif_5_euros.uuid),
            "valider_le_cumul": "1",
        },
    )
    contenu = reponse.content.decode()

    assert 'data-testid="recharge-confirmation"' in contenu
    assert 'data-testid="recharge-btn-especes"' in contenu
    champs = _champs_du_formulaire_de_recharge(contenu)
    assert champs[f"repid-{produit_local.uuid}--{tarif_5_euros.uuid}"] == "1"
    assert champs["total"] == "500"
    assert not any(nom.startswith("custom-") for nom in champs)


def test_recharge_montant_libre_invalide_affiche_une_erreur(
    tenant_lespass, point_de_vente, carte_client, produits_de_recharge
):
    produit_local = produits_de_recharge["produit_local"]
    tarif_libre = _tarif(produit_local, libre=True)
    client_http = _client_connecte_admin(tenant_lespass, mode_recharge=True)
    reponse = client_http.post(
        URL_RECHARGE_CARTE,
        {
            "tag_id": carte_client.tag_id,
            "uuid_pv": str(point_de_vente.uuid),
            "produit": str(produit_local.uuid),
            "prix": str(tarif_libre.uuid),
            "montant": "douze",
        },
    )
    contenu = reponse.content.decode()

    assert 'data-testid="recharge-input-montant"' in contenu
    assert 'role="alert"' in contenu
    assert 'data-testid="recharge-confirmation"' not in contenu


def test_recharge_montant_libre_avec_virgule_donne_des_centimes(
    tenant_lespass, point_de_vente, carte_client, produits_de_recharge
):
    produit_local = produits_de_recharge["produit_local"]
    tarif_libre = _tarif(produit_local, libre=True)
    client_http = _client_connecte_admin(tenant_lespass, mode_recharge=True)
    reponse = client_http.post(
        URL_RECHARGE_CARTE,
        {
            "tag_id": carte_client.tag_id,
            "uuid_pv": str(point_de_vente.uuid),
            "produit": str(produit_local.uuid),
            "prix": str(tarif_libre.uuid),
            "montant": "12,50",
        },
    )
    contenu = reponse.content.decode()

    champs = _champs_du_formulaire_de_recharge(contenu)
    assert champs[f"custom-{produit_local.uuid}--{tarif_libre.uuid}"] == "1250"
    assert champs["total"] == "1250"


# ---------------------------------------------------------------------------
# 3. Parcours complets : les champs de confirmation creditent la carte
# ---------------------------------------------------------------------------


def test_recharge_payee_en_especes_credite_la_carte(
    tenant_lespass,
    point_de_vente,
    carte_caissier,
    carte_caissier_en_mode_recharge,
    carte_client,
    produits_de_recharge,
):
    produit_local = produits_de_recharge["produit_local"]
    tarif_5_euros = _tarif(produit_local, montant_en_euros=5)
    client_http = _client_connecte_admin(tenant_lespass)
    _ouvrir_la_caisse_du_caissier(client_http, carte_caissier)

    # Etape CONFIRMER : on recupere les champs que htmx enverra
    # / CONFIRM step: get the fields htmx will send
    reponse_confirmation = client_http.post(
        URL_RECHARGE_CARTE,
        {
            "tag_id": carte_client.tag_id,
            "uuid_pv": str(point_de_vente.uuid),
            "produit": str(produit_local.uuid),
            "ajouts": str(tarif_5_euros.uuid),
            "valider_le_cumul": "1",
        },
    )
    champs = _champs_du_formulaire_de_recharge(reponse_confirmation.content.decode())

    # Clic sur la tuile ESPÈCE : hx-vals + hx-include
    # / Tap on the CASH tile: hx-vals + hx-include
    champs["moyen_paiement"] = "espece"
    reponse_paiement = client_http.post(URL_PAYER, champs)

    assert reponse_paiement.status_code == 200
    assert 'data-testid="paiement-succes"' in reponse_paiement.content.decode()
    with schema_context("lespass"):
        solde_local = WalletService.obtenir_solde(
            carte_client.wallet_ephemere, produits_de_recharge["asset_local"]
        )
    assert solde_local == 500


def test_une_recharge_depubliee_s_affiche_et_credite_la_carte(
    tenant_lespass,
    point_de_vente,
    carte_caissier,
    carte_caissier_en_mode_recharge,
    carte_client,
    produits_de_recharge,
):
    """La case « Publier » du produit ne bloque ni l'affichage ni l'encaissement.
    / The product's "publish" box blocks neither the tile nor the payment."""
    produit_local = produits_de_recharge["produit_local"]
    tarif_5_euros = _tarif(produit_local, montant_en_euros=5)
    client_http = _client_connecte_admin(tenant_lespass)
    _ouvrir_la_caisse_du_caissier(client_http, carte_caissier)

    with schema_context("lespass"):
        Product.objects.filter(pk=produit_local.pk).update(publish=False)
    try:
        reponse_du_scan = client_http.post(
            URL_RETOUR_CARTE,
            {"tag_id": carte_client.tag_id, "uuid_pv": str(point_de_vente.uuid)},
        )
        reponse_confirmation = client_http.post(
            URL_RECHARGE_CARTE,
            {
                "tag_id": carte_client.tag_id,
                "uuid_pv": str(point_de_vente.uuid),
                "produit": str(produit_local.uuid),
                "ajouts": str(tarif_5_euros.uuid),
                "valider_le_cumul": "1",
            },
        )
        champs = _champs_du_formulaire_de_recharge(
            reponse_confirmation.content.decode()
        )
        champs["moyen_paiement"] = "espece"
        reponse_paiement = client_http.post(URL_PAYER, champs)
    finally:
        with schema_context("lespass"):
            Product.objects.filter(pk=produit_local.pk).update(publish=True)

    assert str(produit_local.uuid) in reponse_du_scan.content.decode()
    assert 'data-testid="paiement-succes"' in reponse_paiement.content.decode()
    with schema_context("lespass"):
        solde_local = WalletService.obtenir_solde(
            carte_client.wallet_ephemere, produits_de_recharge["asset_local"]
        )
    assert solde_local == 500


def test_une_monnaie_desactivee_n_est_pas_proposee_a_la_recharge(
    tenant_lespass,
    point_de_vente,
    carte_caissier,
    carte_caissier_en_mode_recharge,
    carte_client,
    produits_de_recharge,
):
    """Desactiver la monnaie retire sa recharge du check carte.
    / Disabling the currency removes its top-up from the card check."""
    asset_local = produits_de_recharge["asset_local"]
    client_http = _client_connecte_admin(tenant_lespass)
    _ouvrir_la_caisse_du_caissier(client_http, carte_caissier)

    with schema_context("lespass"):
        Asset.objects.filter(pk=asset_local.pk).update(active=False)
    try:
        reponse = client_http.post(
            URL_RETOUR_CARTE,
            {"tag_id": carte_client.tag_id, "uuid_pv": str(point_de_vente.uuid)},
        )
    finally:
        with schema_context("lespass"):
            Asset.objects.filter(pk=asset_local.pk).update(active=True)

    contenu = reponse.content.decode()
    assert str(produits_de_recharge["produit_local"].uuid) not in contenu
    assert str(produits_de_recharge["produit_cadeau"].uuid) in contenu


def test_recharge_tuiles_payantes_ouvrent_la_popup_de_confirmation(
    tenant_lespass, point_de_vente, carte_client, produits_de_recharge
):
    """
    Les tuiles ESPÈCE / CB de la recharge ouvrent la popup de confirmation
    (confirmer, recharge=1) au lieu de payer tout de suite.
    / Cash / card top-up tiles open the confirmation popup instead of paying.
    """
    produit_local = produits_de_recharge["produit_local"]
    tarif_5_euros = _tarif(produit_local, montant_en_euros=5)
    client_http = _client_connecte_admin(tenant_lespass, mode_recharge=True)
    reponse = client_http.post(
        URL_RECHARGE_CARTE,
        {
            "tag_id": carte_client.tag_id,
            "uuid_pv": str(point_de_vente.uuid),
            "produit": str(produit_local.uuid),
            "ajouts": str(tarif_5_euros.uuid),
            "valider_le_cumul": "1",
        },
    )
    contenu = reponse.content.decode()

    assert "/laboutik/paiement/confirmer/?method=espece&total=5.00&recharge=1" in contenu
    assert "/laboutik/paiement/confirmer/?method=carte_bancaire&total=5.00&recharge=1" in contenu or (
        "carte_bancaire" not in contenu
    )
    # Le formulaire de recharge porte le moyen choisi et part vers payer()
    # / The top-up form carries the chosen method and posts to payer()
    champs = _champs_du_formulaire_de_recharge(contenu)
    assert "moyen_paiement" in champs
    assert 'hx-post="/laboutik/paiement/payer/"' in contenu


def test_confirmer_en_mode_recharge_soumet_le_formulaire_de_recharge(
    tenant_lespass, point_de_vente
):
    """
    confirmer?recharge=1 : le bouton Valider soumet #card-recharge-form.
    / confirmer?recharge=1: Validate submits #card-recharge-form.
    """
    client_http = _client_connecte_admin(tenant_lespass, mode_recharge=True)
    reponse = client_http.get(
        "/laboutik/paiement/confirmer/",
        {"method": "espece", "total": "5.00", "recharge": "1"},
    )
    contenu = reponse.content.decode()

    assert reponse.status_code == 200
    assert "htmx.trigger('#card-recharge-form', 'submit')" in contenu
    assert "htmx.trigger('#complement-form', 'submit')" not in contenu


def test_recharge_especes_avec_somme_donnee_a_virgule_credite_la_carte(
    tenant_lespass,
    point_de_vente,
    carte_caissier,
    carte_caissier_en_mode_recharge,
    carte_client,
    produits_de_recharge,
):
    """
    Le JS envoie « somme x 100 », parfois un nombre a virgule (999.9999999).
    payer() doit l'arrondir au lieu de planter.
    / The JS may send a float given sum: payer() must round it, not crash.
    """
    produit_local = produits_de_recharge["produit_local"]
    tarif_5_euros = _tarif(produit_local, montant_en_euros=5)
    client_http = _client_connecte_admin(tenant_lespass)
    _ouvrir_la_caisse_du_caissier(client_http, carte_caissier)

    reponse_confirmation = client_http.post(
        URL_RECHARGE_CARTE,
        {
            "tag_id": carte_client.tag_id,
            "uuid_pv": str(point_de_vente.uuid),
            "produit": str(produit_local.uuid),
            "ajouts": str(tarif_5_euros.uuid),
            "valider_le_cumul": "1",
        },
    )
    champs = _champs_du_formulaire_de_recharge(reponse_confirmation.content.decode())
    champs["moyen_paiement"] = "espece"
    champs["given_sum"] = "999.9999999999999"
    reponse_paiement = client_http.post(URL_PAYER, champs)

    assert reponse_paiement.status_code == 200
    assert 'data-testid="paiement-succes"' in reponse_paiement.content.decode()


def test_recharge_offerte_credite_la_carte_sans_paiement(
    tenant_lespass,
    point_de_vente,
    carte_caissier,
    carte_caissier_en_mode_recharge,
    carte_client,
    produits_de_recharge,
):
    produit_cadeau = produits_de_recharge["produit_cadeau"]
    tarif_10 = _tarif(produit_cadeau, montant_en_euros=10)
    client_http = _client_connecte_admin(tenant_lespass)
    _ouvrir_la_caisse_du_caissier(client_http, carte_caissier)

    reponse_confirmation = client_http.post(
        URL_RECHARGE_CARTE,
        {
            "tag_id": carte_client.tag_id,
            "uuid_pv": str(point_de_vente.uuid),
            "produit": str(produit_cadeau.uuid),
            "ajouts": str(tarif_10.uuid),
            "valider_le_cumul": "1",
        },
    )
    contenu_confirmation = reponse_confirmation.content.decode()
    assert 'data-testid="recharge-btn-offrir"' in contenu_confirmation
    # Une recharge offerte ne propose pas de moyen de paiement
    # / A free top-up offers no payment method
    assert 'data-testid="recharge-btn-especes"' not in contenu_confirmation

    champs = _champs_du_formulaire_de_recharge(contenu_confirmation)
    reponse_offrir = client_http.post(URL_IDENTIFIER_CLIENT, champs)

    assert reponse_offrir.status_code == 200
    assert 'data-testid="paiement-succes"' in reponse_offrir.content.decode()
    with schema_context("lespass"):
        solde_cadeau = WalletService.obtenir_solde(
            carte_client.wallet_ephemere, produits_de_recharge["asset_cadeau"]
        )
    assert solde_cadeau == 1000


def test_payer_une_recharge_sans_mode_recharge_refuse(
    tenant_lespass, point_de_vente, carte_caissier, carte_client, produits_de_recharge
):
    """
    La carte du caissier n'est pas en mode recharge (droit retiré pendant que la
    popup était ouverte, ou POST forcé). `payer` refuse la recharge : réponse 400
    avec le message, aucune ligne de vente, aucun crédit.
    / The cashier card is not in top-up mode: payer refuses with a 400, no sale
    line, no credit.
    """
    produit_local = produits_de_recharge["produit_local"]
    tarif_5_euros = _tarif(produit_local, montant_en_euros=5)
    client_http = _client_connecte_admin(tenant_lespass)
    _ouvrir_la_caisse_du_caissier(client_http, carte_caissier)
    with schema_context("lespass"):
        nombre_de_lignes_avant = LigneArticle.objects.filter(
            pricesold__price__product=produit_local
        ).count()

    # Sans le droit, recharge_carte refuse : le POST vers payer() est forcé à la main,
    # avec les champs que #card-recharge-form aurait portés.
    # / Without the right, recharge_carte refuses: the payer() POST is forged by hand.
    champs = _champs_de_recharge_forges_a_la_main(
        carte_client, point_de_vente, produit_local, tarif_5_euros, total_centimes=500
    )
    champs["moyen_paiement"] = "espece"
    reponse_paiement = client_http.post(URL_PAYER, champs)

    assert reponse_paiement.status_code == 400
    assert "droit de recharger" in reponse_paiement.content.decode()
    with schema_context("lespass"):
        nombre_de_lignes_apres = LigneArticle.objects.filter(
            pricesold__price__product=produit_local
        ).count()
        solde_local = WalletService.obtenir_solde(
            carte_client.wallet_ephemere, produits_de_recharge["asset_local"]
        )
    assert nombre_de_lignes_apres == nombre_de_lignes_avant
    assert solde_local == 0


def test_offrir_une_recharge_sans_mode_recharge_ne_credite_rien(
    tenant_lespass, point_de_vente, carte_caissier, carte_client, produits_de_recharge
):
    """
    « Offrir » une recharge cadeau avec une carte de caissier sans mode recharge :
    la carte du client n'est pas créditée.
    / "Offer" a gift top-up without top-up mode: the client card gets nothing.
    """
    produit_cadeau = produits_de_recharge["produit_cadeau"]
    tarif_10 = _tarif(produit_cadeau, montant_en_euros=10)
    client_http = _client_connecte_admin(tenant_lespass)
    _ouvrir_la_caisse_du_caissier(client_http, carte_caissier)

    champs = _champs_de_recharge_forges_a_la_main(
        carte_client, point_de_vente, produit_cadeau, tarif_10, total_centimes=1000
    )
    client_http.post(URL_IDENTIFIER_CLIENT, champs)

    with schema_context("lespass"):
        solde_cadeau = WalletService.obtenir_solde(
            carte_client.wallet_ephemere, produits_de_recharge["asset_cadeau"]
        )
    assert solde_cadeau == 0


def test_recharge_montant_libre_affiche_le_pave_numerique(
    tenant_lespass, point_de_vente, carte_client, produits_de_recharge
):
    """
    L'etape « montant libre » utilise le pave cotton/numpad.html en mode ⌫,
    relie au formulaire, avec le bouton Valider desactive tant que c'est vide.
    / The free amount step uses the numpad in backspace mode, wired to the
    form, with Validate disabled while empty.
    """
    produit_local = produits_de_recharge["produit_local"]
    tarif_libre = _tarif(produit_local, libre=True)
    client_http = _client_connecte_admin(tenant_lespass, mode_recharge=True)
    reponse = client_http.post(
        URL_RECHARGE_CARTE,
        {
            "tag_id": carte_client.tag_id,
            "uuid_pv": str(point_de_vente.uuid),
            "produit": str(produit_local.uuid),
            "prix": str(tarif_libre.uuid),
        },
    )
    contenu = reponse.content.decode()

    assert 'id="card-recharge-numpad"' in contenu
    assert 'data-cible="#card-recharge-montant-form"' in contenu
    assert 'data-key="Backspace"' in contenu
    assert 'data-key="C"' not in contenu
    assert "disabled" in contenu.split('data-testid="recharge-btn-montant-ok"')[1][:40]


def test_recharge_carte_sans_mode_recharge_refuse_la_zone(
    tenant_lespass, point_de_vente, carte_client, produits_de_recharge
):
    """
    Un responsable sans « mode recharge » n'obtient pas la zone « Recharger » :
    elle montre le solde de la carte du client. Le droit est relu à chaque appel.
    / A manager without top-up mode does not get the zone: 403, checked every call.
    """
    client_http = _client_connecte_admin(tenant_lespass, mode_recharge=False)
    reponse = client_http.post(
        URL_RECHARGE_CARTE,
        {
            "tag_id": carte_client.tag_id,
            "uuid_pv": str(point_de_vente.uuid),
            "produit": str(produits_de_recharge["produit_local"].uuid),
        },
    )

    assert reponse.status_code == 403


def test_recharge_carte_refuse_le_get(
    tenant_lespass, point_de_vente, carte_client, produits_de_recharge
):
    """
    La zone « Recharger » ne répond qu'en POST : le tag de la carte du client ne
    passe jamais dans une URL (journaux d'accès, Sentry).
    / POST only: the client card tag never goes into a URL.
    """
    client_http = _client_connecte_admin(tenant_lespass, mode_recharge=True)
    reponse = client_http.get(
        URL_RECHARGE_CARTE,
        {"tag_id": carte_client.tag_id, "uuid_pv": str(point_de_vente.uuid)},
    )

    assert reponse.status_code == 405


def _balise_du_bouton(contenu, data_testid):
    """
    La balise ouvrante du bouton qui porte ce data-testid.
    / The opening tag of the button holding this data-testid.
    """
    position = contenu.index(f'data-testid="{data_testid}"')
    return contenu[contenu.rindex("<button", 0, position) : contenu.index(">", position)]


def test_recharge_les_appuis_s_additionnent_dans_le_cumul(
    tenant_lespass, point_de_vente, carte_client, produits_de_recharge
):
    """
    Retour depuis la confirmation avec « +5 », « +5 », « +1 » : le serveur remet le
    cumul (11 €) et la liste des appuis dans le formulaire, « Effacer » est visible,
    et le bouton « +5 » porte ce que le JS additionne (uuid et centimes).
    / Back from confirmation: the server puts the sum and tap list back in the form,
    "Clear" is visible, and "+5" carries what the JS sums (uuid and cents).
    """
    produit_local = produits_de_recharge["produit_local"]
    tarif_5_euros = _tarif(produit_local, montant_en_euros=5)
    tarif_1_euro = _tarif(produit_local, montant_en_euros=1)
    liste_des_appuis = f"{tarif_5_euros.uuid},{tarif_5_euros.uuid},{tarif_1_euro.uuid}"
    client_http = _client_connecte_admin(tenant_lespass, mode_recharge=True)
    reponse = client_http.post(
        URL_RECHARGE_CARTE,
        {
            "tag_id": carte_client.tag_id,
            "uuid_pv": str(point_de_vente.uuid),
            "produit": str(produit_local.uuid),
            "ajouts": liste_des_appuis,
        },
    )
    contenu = reponse.content.decode()

    assert reponse.status_code == 200
    assert reponse.context["recharge"]["cumul_centimes"] == 1100
    assert 'data-testid="recharge-confirmation"' not in contenu
    assert 'data-cumul-centimes="1100"' in contenu
    assert f'name="ajouts" value="{liste_des_appuis}"' in contenu
    assert " hidden" not in _balise_du_bouton(contenu, "recharge-btn-effacer")

    position_du_tarif = contenu.index(f'data-uuid-tarif="{tarif_5_euros.uuid}"')
    bouton_plus_5 = contenu[
        contenu.rindex("<button", 0, position_du_tarif) : contenu.index(">", position_du_tarif)
    ]
    assert 'data-montant-centimes="500"' in bouton_plus_5
    assert "hx-post" not in bouton_plus_5


def test_recharge_sans_appui_le_cumul_est_desactive(
    tenant_lespass, point_de_vente, carte_client, produits_de_recharge
):
    """
    Aucun appui : le cumul vaut 0, son bouton est désactivé, « Effacer » est masqué.
    / No tap: the sum is 0, its button is disabled, "Clear" is hidden.
    """
    produit_local = produits_de_recharge["produit_local"]
    client_http = _client_connecte_admin(tenant_lespass, mode_recharge=True)
    reponse = client_http.post(
        URL_RECHARGE_CARTE,
        {
            "tag_id": carte_client.tag_id,
            "uuid_pv": str(point_de_vente.uuid),
            "produit": str(produit_local.uuid),
            "valider_le_cumul": "1",
        },
    )
    contenu = reponse.content.decode()

    assert reponse.context["recharge"]["cumul_centimes"] == 0
    assert 'data-testid="recharge-confirmation"' not in contenu
    assert " hidden" in _balise_du_bouton(contenu, "recharge-btn-effacer")
    assert "disabled" in _balise_du_bouton(contenu, "recharge-btn-cumul")


def test_recharge_un_tarif_d_un_autre_produit_est_ignore_dans_le_cumul(
    tenant_lespass, point_de_vente, carte_client, produits_de_recharge
):
    """
    Un appui forgé avec le tarif d'un autre produit ne compte pas.
    / A forged tap with another product's price does not count.
    """
    produit_local = produits_de_recharge["produit_local"]
    tarif_du_cadeau = _tarif(produits_de_recharge["produit_cadeau"], montant_en_euros=10)
    client_http = _client_connecte_admin(tenant_lespass, mode_recharge=True)
    reponse = client_http.post(
        URL_RECHARGE_CARTE,
        {
            "tag_id": carte_client.tag_id,
            "uuid_pv": str(point_de_vente.uuid),
            "produit": str(produit_local.uuid),
            "ajouts": str(tarif_du_cadeau.uuid),
            "valider_le_cumul": "1",
        },
    )

    assert reponse.context["recharge"]["cumul_centimes"] == 0
    assert 'data-testid="recharge-confirmation"' not in reponse.content.decode()


def test_recharge_le_cumul_valide_garde_une_ligne_par_tarif_et_credite_la_carte(
    tenant_lespass,
    point_de_vente,
    carte_caissier,
    carte_caissier_en_mode_recharge,
    carte_client,
    produits_de_recharge,
):
    """
    « +5 », « +5 », « +1 », puis le cumul : la confirmation porte 2 x « 5 » et
    1 x « 1 », total 11 €. Payé en espèces, la carte reçoit 11 €.
    / "+5", "+5", "+1", then the sum: 2 x "5" and 1 x "1", 11 € credited.
    """
    produit_local = produits_de_recharge["produit_local"]
    tarif_5_euros = _tarif(produit_local, montant_en_euros=5)
    tarif_1_euro = _tarif(produit_local, montant_en_euros=1)
    client_http = _client_connecte_admin(tenant_lespass)
    _ouvrir_la_caisse_du_caissier(client_http, carte_caissier)

    reponse_confirmation = client_http.post(
        URL_RECHARGE_CARTE,
        {
            "tag_id": carte_client.tag_id,
            "uuid_pv": str(point_de_vente.uuid),
            "produit": str(produit_local.uuid),
            "ajouts": f"{tarif_5_euros.uuid},{tarif_5_euros.uuid},{tarif_1_euro.uuid}",
            "valider_le_cumul": "1",
        },
    )
    champs = _champs_du_formulaire_de_recharge(reponse_confirmation.content.decode())

    assert champs[f"repid-{produit_local.uuid}--{tarif_5_euros.uuid}"] == "2"
    assert champs[f"repid-{produit_local.uuid}--{tarif_1_euro.uuid}"] == "1"
    assert champs["total"] == "1100"

    champs["moyen_paiement"] = "espece"
    reponse_paiement = client_http.post(URL_PAYER, champs)

    assert reponse_paiement.status_code == 200
    with schema_context("lespass"):
        solde_local = WalletService.obtenir_solde(
            carte_client.wallet_ephemere, produits_de_recharge["asset_local"]
        )
    assert solde_local == 1100
