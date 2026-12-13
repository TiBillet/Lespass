"""
tests/pytest/test_recharge_client_identifie.py
Zone « Ajouter une recharge » de l'écran « client identifié » de la caisse.
/ "Add a top-up" zone of the register's identified-client screen.

LOCALISATION : tests/pytest/test_recharge_client_identifie.py

Le caissier met une adhésion au panier, valide, pose la carte du client. L'écran
« client identifié » propose « +1 », « +5 », « +10 » : chaque appui ajoute une ligne
de recharge au panier. Un seul paiement encaisse l'adhésion et la recharge.
/ Membership in the cart, card scanned: the identified-client screen offers
"+1 / +5 / +10". One payment cashes the membership and the top-up.

Spec : TECH_DOC/SESSIONS/RECHARGE_CAISSE/CHANTIER-02-recharge-au-panier-client-identifie.md

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_recharge_client_identifie.py -v
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.utils import translation
from django_tenants.utils import tenant_context

from BaseBillet.models import Membership, Product
from fabriques_panier import (
    configuration_modifiee,
    creer_adhesion,
    creer_utilisateur,
    taches_celery_enregistrees,
)
from fabriques_responsable_caisse import ouvrir_la_caisse_pour_ce_compte
from fedow_connect.models import FedowConfig
from fedow_core.models import Asset
from fedow_core.services import AssetService, WalletService
from test_caisse_ecrit_la_vente import URL_DE_L_IDENTIFICATION_DU_CLIENT, cle_de_panier
from test_caisse_effets_adhesion import creer_la_carte_de_l_adherente_avec_10_euros
from test_caracterisation_caisse import creer_un_point_de_vente, payer_a_la_caisse
from test_caracterisation_en_ligne import creer_un_administrateur_du_lieu

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _langue_par_defaut_apres_chaque_test():
    """Les signaux activent la langue du lieu sans la remettre (tests/PIEGES.md, 10.5).
    / Signals activate the venue language without resetting it."""
    yield
    translation.deactivate()


@pytest.fixture
def lieu(tenant):
    """
    Le lieu `lespass`, caisse activée EN MÉMOIRE, avec Celery simulé pendant tout le
    test (tests/PIEGES.md 13.22).
    / The `lespass` venue, register on in memory, Celery faked for the whole test.
    """
    with tenant_context(tenant):
        with configuration_modifiee(module_caisse=True, module_monnaie_locale=True):
            with taches_celery_enregistrees() as taches_demandees:
                yield SimpleNamespace(tenant=tenant, taches_demandees=taches_demandees)


@pytest.fixture
def vente_d_adhesion(lieu):
    """
    Une adhésion à 20 € dans un point de vente, l'adhérente et sa carte (10 € de
    monnaie locale), et le produit de recharge payante de CETTE monnaie avec ses
    tarifs « 1 », « 5 », « 10 » (créés par le signal d'Asset).
    / A 20 € membership, the member and her card, and the paid top-up product of the
      card's currency with its fixed prices.
    """
    adherente = creer_utilisateur(prenom="Ada", nom="Lovelace")
    adhesion = creer_adhesion(prix="20.00")
    point_de_vente = creer_un_point_de_vente([adhesion.produit])
    carte = creer_la_carte_de_l_adherente_avec_10_euros(lieu, adherente)

    # La carte est créditée dans la PREMIÈRE monnaie locale du lieu : on recharge
    # dans celle-là (tests/PIEGES.md 9.97).
    # / The card holds the venue's FIRST local currency: top up in that one.
    monnaie_locale = (
        AssetService.obtenir_assets_accessibles(lieu.tenant)
        .filter(category=Asset.TLF)
        .first()
    )
    recharge = Product.objects.filter(
        asset=monnaie_locale, methode_caisse=Product.RECHARGE_EUROS
    ).first()
    assert recharge is not None, "Précondition : la monnaie locale a sa recharge."

    return SimpleNamespace(
        adherente=adherente,
        adhesion=adhesion,
        point_de_vente=point_de_vente,
        carte=carte,
        monnaie_locale=monnaie_locale,
        recharge=recharge,
        tarif_5=recharge.prices.get(prix=5, free_price=False),
        tarif_1=recharge.prices.get(prix=1, free_price=False),
    )


def client_du_caissier(lieu, mode_recharge):
    """Un admin du lieu, caisse ouverte à son nom, avec ou sans « mode recharge ».
    / A venue admin, register opened in his name, with or without top-up mode."""
    client_http = creer_un_administrateur_du_lieu(lieu)
    ouvrir_la_caisse_pour_ce_compte(client_http, mode_recharge=mode_recharge)
    return client_http


def identifier_la_carte(client_http, vente, champs_en_plus=None):
    """
    Le caissier pose la carte de l'adhérente : POST identifier_client avec le panier
    (une adhésion) et, en plus, les champs d'un appui de la zone ou les recharges déjà
    ajoutées. L'argent du réseau (ancien Fedow) est simulé à 0.
    / The cashier scans the member's card; extra fields carry a zone tap.
    """
    donnees_du_formulaire = {
        "uuid_pv": str(vente.point_de_vente.uuid),
        "tag_id": vente.carte.tag_id,
        "moyens_paiement": "espece,carte_bancaire",
        "panier_a_adhesions": "True",
        f"repid-{cle_de_panier(vente.adhesion)}": "1",
    }
    if champs_en_plus is not None:
        donnees_du_formulaire.update(champs_en_plus)
    with patch("laboutik.views.lire_depensable_fed_frais", return_value=(0, True)):
        return client_http.post(
            URL_DE_L_IDENTIFICATION_DU_CLIENT, donnees_du_formulaire
        )


def appui_sur(vente, tarif):
    """La valeur envoyée par un bouton « +N » de la zone. / A "+N" button value."""
    return {"recharge_du_client": f"{vente.recharge.uuid}--{tarif.uuid}"}


def champ_de_la_recharge(vente, tarif):
    """Le nom du champ caché d'une ligne de recharge. / A top-up line field name."""
    return f"repid-{vente.recharge.uuid}--{tarif.uuid}"


def champs_hors_bande(reponse):
    """Les champs cachés que le serveur renvoie dans #addition-recharges-du-client.
    / Hidden fields sent out of band."""
    zone = reponse.context["zone_de_recharge_du_client"]
    champs = {}
    for champ in zone["champs_des_recharges"]:
        champs[champ["nom"]] = champ["quantite"]
    return champs


# ---------------------------------------------------------------------------
# Quand la zone s'affiche / When the zone shows
# ---------------------------------------------------------------------------


def test_zone_visible_avec_mode_recharge_carte_et_adhesion(lieu, vente_d_adhesion):
    reponse = identifier_la_carte(
        client_du_caissier(lieu, mode_recharge=True), vente_d_adhesion
    )
    contenu = reponse.content.decode()

    assert reponse.status_code == 200
    assert reponse.context["zone_de_recharge_du_client"] is not None
    assert 'data-testid="client-zone-recharge"' in contenu
    assert str(vente_d_adhesion.tarif_5.uuid) in contenu
    # Rien n'est encore ajouté : pas de « Retirer », conteneur hors bande vide
    # / Nothing added yet: no "Remove", empty out-of-band container
    assert 'data-testid="client-recharge-retirer"' not in contenu
    assert champs_hors_bande(reponse) == {}
    assert 'id="addition-recharges-du-client" hx-swap-oob="true"' in contenu


def test_zone_cachee_sans_mode_recharge(lieu, vente_d_adhesion):
    reponse = identifier_la_carte(
        client_du_caissier(lieu, mode_recharge=False), vente_d_adhesion
    )

    assert reponse.context["zone_de_recharge_du_client"] is None
    assert 'data-testid="client-zone-recharge"' not in reponse.content.decode()


def test_zone_cachee_si_le_panier_de_la_grille_a_deja_une_recharge(
    lieu, vente_d_adhesion
):
    reponse = identifier_la_carte(
        client_du_caissier(lieu, mode_recharge=True),
        vente_d_adhesion,
        {"panier_a_recharges": "True"},
    )

    assert reponse.context["zone_de_recharge_du_client"] is None


def test_zone_cachee_pour_un_client_identifie_par_email_sans_carte(
    lieu, vente_d_adhesion
):
    """Sans carte posée, il n'y a pas de carte à recharger.
    / Without a scanned card there is no card to top up."""
    reponse = identifier_la_carte(
        client_du_caissier(lieu, mode_recharge=True),
        vente_d_adhesion,
        {
            "tag_id": "",
            "email_adhesion": vente_d_adhesion.adherente.email,
            "prenom_adhesion": "Ada",
            "nom_adhesion": "Lovelace",
        },
    )

    assert reponse.status_code == 200
    assert reponse.context["client_identifie"] is True
    assert reponse.context["zone_de_recharge_du_client"] is None


# ---------------------------------------------------------------------------
# Les appuis / The taps
# ---------------------------------------------------------------------------


def test_deux_appuis_sur_plus_5_donnent_deux_fois_le_tarif_5(lieu, vente_d_adhesion):
    """
    1er appui : 1 × « 5 ». 2e appui (le formulaire porte la ligne renvoyée hors bande) :
    2 × « 5 ». Le total monte à 30 €, et le paiement par carte (NFC) disparaît.
    / 1st tap: 1 × "5". 2nd tap: 2 × "5". Total 30 €, NFC payment gone.
    """
    client_http = client_du_caissier(lieu, mode_recharge=True)
    champ_5 = champ_de_la_recharge(vente_d_adhesion, vente_d_adhesion.tarif_5)

    premier_appui = identifier_la_carte(
        client_http,
        vente_d_adhesion,
        appui_sur(vente_d_adhesion, vente_d_adhesion.tarif_5),
    )
    assert champs_hors_bande(premier_appui) == {champ_5: 1}

    champs_du_deuxieme_appui = appui_sur(vente_d_adhesion, vente_d_adhesion.tarif_5)
    champs_du_deuxieme_appui[champ_5] = "1"
    deuxieme_appui = identifier_la_carte(
        client_http, vente_d_adhesion, champs_du_deuxieme_appui
    )
    contenu = deuxieme_appui.content.decode()

    assert champs_hors_bande(deuxieme_appui) == {champ_5: 2}
    assert f'name="{champ_5}" value="2"' in contenu
    assert deuxieme_appui.context["total"] == 30.0
    assert "nfc" not in deuxieme_appui.context["moyens_paiement"]
    assert 'data-testid="client-recharge-retirer"' in contenu


def test_un_tarif_d_un_autre_produit_est_ignore(lieu, vente_d_adhesion):
    """Un appui forgé avec le tarif de l'adhésion ne compte pas : le panier reste intact.
    / A forged tap with the membership's price does not count."""
    reponse = identifier_la_carte(
        client_du_caissier(lieu, mode_recharge=True),
        vente_d_adhesion,
        {
            "recharge_du_client": f"{vente_d_adhesion.recharge.uuid}--{vente_d_adhesion.adhesion.tarif.uuid}"
        },
    )

    assert champs_hors_bande(reponse) == {}
    assert reponse.context["total"] == 20.0


def test_une_recharge_offerte_n_est_pas_proposee_ni_acceptee(lieu, vente_d_adhesion):
    """La zone ne propose que les recharges payantes ; un appui forgé sur une recharge
    cadeau est ignoré.
    / Only paid top-ups are offered; a forged gift top-up tap is ignored."""
    recharge_cadeau = Product.objects.filter(
        methode_caisse=Product.RECHARGE_CADEAU, archive=False
    ).first()
    assert recharge_cadeau is not None, "Précondition : une recharge cadeau existe."
    tarif_cadeau = recharge_cadeau.prices.filter(free_price=False).first()

    reponse = identifier_la_carte(
        client_du_caissier(lieu, mode_recharge=True),
        vente_d_adhesion,
        {"recharge_du_client": f"{recharge_cadeau.uuid}--{tarif_cadeau.uuid}"},
    )

    uuids_proposes = []
    for produit in reponse.context["zone_de_recharge_du_client"]["produits"]:
        uuids_proposes.append(produit["uuid"])
    assert str(recharge_cadeau.uuid) not in uuids_proposes
    assert champs_hors_bande(reponse) == {}


def test_un_appui_illisible_est_ignore_sans_vider_le_panier(lieu, vente_d_adhesion):
    """Une valeur qui n'est pas « <uuid>--<uuid> » est refusée par le serializer :
    la popup revient avec le panier intact (l'adhésion seule).
    / A value that is not "<uuid>--<uuid>" is rejected: the cart stays intact."""
    reponse = identifier_la_carte(
        client_du_caissier(lieu, mode_recharge=True),
        vente_d_adhesion,
        {"recharge_du_client": "pas-un-uuid--ni-celui-ci"},
    )

    assert reponse.status_code == 200
    assert champs_hors_bande(reponse) == {}
    assert reponse.context["total"] == 20.0


def test_la_popup_garde_aria_live_apres_remplacement(lieu, vente_d_adhesion):
    """La popup remplace #messages (outerHTML) : sa racine porte aria-live, sinon le
    lecteur d'écran n'annonce plus le total mis à jour.
    / The popup replaces #messages: its root carries aria-live."""
    reponse = identifier_la_carte(
        client_du_caissier(lieu, mode_recharge=True),
        vente_d_adhesion,
        appui_sur(vente_d_adhesion, vente_d_adhesion.tarif_5),
    )

    assert '<div id="messages" aria-live="polite">' in reponse.content.decode()


def test_retirer_la_recharge_vide_les_lignes_de_recharge(lieu, vente_d_adhesion):
    champ_5 = champ_de_la_recharge(vente_d_adhesion, vente_d_adhesion.tarif_5)
    reponse = identifier_la_carte(
        client_du_caissier(lieu, mode_recharge=True),
        vente_d_adhesion,
        {champ_5: "2", "retirer_les_recharges_du_client": "1"},
    )

    assert champs_hors_bande(reponse) == {}
    assert reponse.context["total"] == 20.0
    assert 'data-testid="client-recharge-retirer"' not in reponse.content.decode()


# ---------------------------------------------------------------------------
# Le paiement / The payment
# ---------------------------------------------------------------------------


def test_adhesion_et_recharge_payees_ensemble_en_especes(lieu, vente_d_adhesion):
    """
    Adhésion 20 € + 2 × « 5 » + 1 × « 1 », payés en espèces en une fois : l'adhésion
    est créée et la carte reçoit 11 € de monnaie locale (10 € avant, 21 € après).
    / Membership + 2 × "5" + 1 × "1" paid in cash at once: membership created, card
      credited with 11 €.
    """
    client_http = client_du_caissier(lieu, mode_recharge=True)
    portefeuille_de_la_carte = vente_d_adhesion.adherente.wallet
    solde_avant = WalletService.obtenir_solde(
        portefeuille_de_la_carte, vente_d_adhesion.monnaie_locale
    )

    # Les champs que #addition-form porte après les appuis (conteneur hors bande),
    # plus la carte posée. / Fields #addition-form carries after the taps.
    champs_des_recharges = {
        "tag_id": vente_d_adhesion.carte.tag_id,
        champ_de_la_recharge(vente_d_adhesion, vente_d_adhesion.tarif_5): "2",
        champ_de_la_recharge(vente_d_adhesion, vente_d_adhesion.tarif_1): "1",
    }
    with patch.object(FedowConfig, "can_fedow", return_value=True):
        with patch("fedow_connect.services.declarer_wallet_user_a_fedow"):
            reponse = payer_a_la_caisse(
                client_http,
                vente_d_adhesion.point_de_vente,
                vente_d_adhesion.adhesion,
                quantite=1,
                moyen_de_paiement="espece",
                autres_champs=champs_des_recharges,
            )

    assert reponse.status_code == 200, reponse.content.decode()[:500]
    assert Membership.objects.filter(
        user=vente_d_adhesion.adherente, price=vente_d_adhesion.adhesion.tarif
    ).exists()
    solde_apres = WalletService.obtenir_solde(
        portefeuille_de_la_carte, vente_d_adhesion.monnaie_locale
    )
    assert solde_apres - solde_avant == 1100


def test_l_ecran_de_succes_affiche_le_total_avec_la_recharge(lieu, vente_d_adhesion):
    """
    Le champ « total » envoyé par le navigateur ne compte que l'adhésion (20 €) :
    le JS ignore les recharges de la zone. L'écran de succès affiche pourtant le
    total du serveur, adhésion + 2 × « 5 » + 1 × « 1 » = 31 €.
    / The browser's "total" counts only the membership; the success screen shows
      the server total (31 €).
    """
    client_http = client_du_caissier(lieu, mode_recharge=True)
    champs_des_recharges = {
        "tag_id": vente_d_adhesion.carte.tag_id,
        champ_de_la_recharge(vente_d_adhesion, vente_d_adhesion.tarif_5): "2",
        champ_de_la_recharge(vente_d_adhesion, vente_d_adhesion.tarif_1): "1",
    }
    with patch.object(FedowConfig, "can_fedow", return_value=True):
        with patch("fedow_connect.services.declarer_wallet_user_a_fedow"):
            reponse = payer_a_la_caisse(
                client_http,
                vente_d_adhesion.point_de_vente,
                vente_d_adhesion.adhesion,
                quantite=1,
                moyen_de_paiement="espece",
                autres_champs=champs_des_recharges,
            )

    assert reponse.status_code == 200, reponse.content.decode()[:500]
    assert reponse.context["payment"]["total"] == 3100
