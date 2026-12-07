"""
tests/pytest/test_addition_payee_en_nfc_et_offerte.py — Une addition de table se paie
aussi en cashless, et s'offre.
/ A table bill can also be paid by cashless card, and gifted.

LOCALISATION : tests/pytest/test_addition_payee_en_nfc_et_offerte.py

CE QUI EST COUVERT / WHAT IS COVERED :
- Une table paie son addition avec sa carte NFC (jetons cadeau puis monnaie locale) :
  aucune ligne n'est creee au paiement. La part payee en jetons est posee sur les
  lignes deja ecrites (`part_en_jetons`, hors TVA), les reglements portent le reste.
- Une table s'offre (OFFRIR, carte primaire en mode gerant) : ses lignes deja ecrites
  deviennent entierement offertes (TVA 0, reglement FREE).
- Le service `appliquer_le_paiement_a_un_article` refuse une vente deja reglee.
- Une addition avec un article en points ne se paie pas en cashless.

D'OU VIENNENT LES VALEURS ATTENDUES (calculees a la main)
- 2 bieres a 5,00 € + 1 jus a 3,50 € = 1350 = jetons 300 + monnaie locale 1050 ;
- les jetons vont aux bieres d'abord (ordre d'ecriture) : part en jetons 300 sur les
  bieres (1000), HT bieres = 300 + arrondi(700 × 100 / 120 = 583,33) = 883, TVA 117 ;
- offert : part offerte = total catalogue, TVA 0, HT = TTC = 0.

SIMULATIONS
Meme cadre que tests/pytest/test_caisse_une_ligne_par_article.py : transaction
annulee a la fin de chaque test, caisse activee en memoire, Celery simule, cascade des
monnaies du lieu en base locale.

Lancer / Run : poetry run pytest tests/pytest/test_addition_payee_en_nfc_et_offerte.py
"""

import uuid as uuid_module
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.utils import translation
from django_tenants.utils import tenant_context

from BaseBillet.models import LigneArticle, PaymentMethod
from BaseBillet.models_vente import Vente
from BaseBillet.services_vente import appliquer_le_paiement_a_un_article
from QrcodeCashless.models import CarteCashless
from fabriques_panier import configuration_modifiee, taches_celery_enregistrees
from fabriques_vente import verifier_egalites
from laboutik.models import CartePrimaire, PointDeVente, Table
from laboutik.services_table import vente_de_l_addition_de_la_table
from test_caisse_ecrit_la_vente import (
    ajouter_un_solde_sur_la_carte,
    creer_un_article_de_caisse,
    monnaie_cadeau_du_lieu,
    payer_le_reste_en_especes_ou_en_cb,
    reglements_de_la_vente,
)
from test_caracterisation_caisse import (
    creer_un_point_de_vente,
    creer_une_carte_nfc_chargee,
)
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
    """Le lieu `lespass`, caisse activee en memoire, Celery simule.
    / The `lespass` venue, register on in memory, Celery faked."""
    with tenant_context(tenant):
        with configuration_modifiee(module_caisse=True, module_monnaie_locale=True):
            with taches_celery_enregistrees():
                yield SimpleNamespace(tenant=tenant)


@pytest.fixture
def salle(lieu):
    """Une salle (commandes a table), une biere a 5,00 €, un jus a 3,50 €, une table,
    un caissier administrateur.
    / A room (table orders), a 5.00 € beer, a 3.50 € juice, a table, an admin cashier."""
    biere = creer_un_article_de_caisse("biere", prix_en_euros="5.00", taux_tva="20.00")
    jus = creer_un_article_de_caisse("jus", prix_en_euros="3.50", taux_tva="20.00")
    point_de_vente = creer_un_point_de_vente([biere.produit, jus.produit])
    PointDeVente.objects.filter(pk=point_de_vente.pk).update(
        service_direct=False, accepte_commandes=True
    )
    point_de_vente.refresh_from_db()
    table = Table.objects.create(name=f"Table NFC {uuid_module.uuid4().hex[:6]}")
    return SimpleNamespace(
        lieu=lieu,
        biere=biere,
        jus=jus,
        point_de_vente=point_de_vente,
        table=table,
        caissier=creer_un_administrateur_du_lieu(lieu),
    )


def formulaire_de_la_table(salle, articles=(), tag_id_cm=""):
    """Les champs de #addition-form avec la table. articles = [(article, quantite)].
    / The #addition-form fields with the table."""
    donnees = {
        "uuid_pv": str(salle.point_de_vente.uuid),
        "id_table": str(salle.table.uuid),
        "tag_id_cm": tag_id_cm,
        "type_app": "unknown",
    }
    for article, quantite in articles:
        donnees[f"repid-{article.produit.uuid}--{article.tarif.uuid}"] = str(quantite)
    return donnees


def envoyer_a_la_table(salle, articles):
    """« Ajouter a la table » : les lignes sont ecrites au statut O.
    / "Add to table": lines are written CREATED."""
    reponse = salle.caissier.post(
        "/laboutik/commande/ajouter_a_la_table/",
        formulaire_de_la_table(salle, articles),
    )
    assert reponse.status_code == 200, reponse.content.decode()[:400]


def payer_la_table(salle, moyen, total_attendu, autres_champs=None):
    """payer() avec la table et un panier vide : l'addition entiere.
    / payer() with the table and an empty cart: the whole bill."""
    donnees = formulaire_de_la_table(salle)
    donnees.update(
        {
            "moyen_paiement": moyen,
            "total": "",
            "given_sum": "",
            "total_attendu_addition": str(total_attendu),
            "cle_idempotence_paiement": str(uuid_module.uuid4()),
        }
    )
    if autres_champs:
        donnees.update(autres_champs)
    return salle.caissier.post("/laboutik/paiement/payer/", donnees)


def ligne_du_tarif(vente, tarif):
    return LigneArticle.objects.get(vente=vente, pricesold__price=tarif)


# --------------------------------------------------------------------------
# Cashless / Cashless card
# --------------------------------------------------------------------------


def test_une_table_se_paie_en_nfc_sans_nouvelle_ligne(salle):
    """
    2 bieres + 1 jus envoyes a la table, payes par la carte du client : 3,00 € de
    jetons cadeau puis 10,50 € de monnaie locale. Toujours 2 lignes, passees en V ;
    les jetons sont la part en jetons des bieres ; reglements jetons 300 + monnaie
    locale 1050 ; la table est liberee.
    / Table paid by NFC: still 2 lines (now VALID); token part on the beers; payments
    LG 300 + LE 1050; the table is freed.
    """
    envoyer_a_la_table(salle, [(salle.biere, 2), (salle.jus, 1)])
    vente = vente_de_l_addition_de_la_table(salle.table)
    uuids_des_lignes_avant = set(
        LigneArticle.objects.filter(vente=vente).values_list("uuid", flat=True)
    )
    carte_du_client = creer_une_carte_nfc_chargee(salle.lieu, solde_en_centimes=2000)
    ajouter_un_solde_sur_la_carte(
        carte_du_client, monnaie_cadeau_du_lieu(salle.lieu), 300
    )

    reponse = payer_la_table(
        salle, "nfc", 1350, autres_champs={"tag_id": carte_du_client.tag_id}
    )

    assert reponse.status_code == 200, reponse.content.decode()[:400]
    vente.refresh_from_db()
    assert vente.statut == Vente.Statut.REGLEE
    uuids_des_lignes_apres = set(
        LigneArticle.objects.filter(vente=vente).values_list("uuid", flat=True)
    )
    assert uuids_des_lignes_apres == uuids_des_lignes_avant
    for ligne in LigneArticle.objects.filter(vente=vente):
        assert ligne.status == LigneArticle.VALID

    ligne_des_bieres = ligne_du_tarif(vente, salle.biere.tarif)
    assert ligne_des_bieres.total_catalogue == 1000
    assert ligne_des_bieres.part_en_jetons == 300
    assert ligne_des_bieres.total_ttc == 1000
    assert ligne_des_bieres.total_ht == 883
    assert ligne_des_bieres.total_tva == 117
    ligne_du_jus = ligne_du_tarif(vente, salle.jus.tarif)
    assert ligne_du_jus.part_en_jetons == 0

    assert reglements_de_la_vente(vente) == [
        (PaymentMethod.LOCAL_EURO, 1050),
        (PaymentMethod.LOCAL_GIFT, 300),
    ]
    verifier_egalites(vente)
    salle.table.refresh_from_db()
    assert salle.table.statut == Table.LIBRE


def test_les_jetons_se_repartissent_sur_les_envois(salle):
    """
    Une biere envoyee, puis une autre : deux lignes de 500. La carte porte 7,00 € de
    jetons cadeau : 500 sur la 1re ligne, 200 sur la 2e (ordre d'ecriture, jamais plus
    que le total d'une ligne). Reglements : jetons 700, monnaie locale 300.
    / Two sends, two lines of 500; 700 of tokens: 500 then 200.
    """
    envoyer_a_la_table(salle, [(salle.biere, 1)])
    envoyer_a_la_table(salle, [(salle.biere, 1)])
    vente = vente_de_l_addition_de_la_table(salle.table)
    carte_du_client = creer_une_carte_nfc_chargee(salle.lieu, solde_en_centimes=2000)
    ajouter_un_solde_sur_la_carte(
        carte_du_client, monnaie_cadeau_du_lieu(salle.lieu), 700
    )

    reponse = payer_la_table(
        salle, "nfc", 1000, autres_champs={"tag_id": carte_du_client.tag_id}
    )

    assert reponse.status_code == 200, reponse.content.decode()[:400]
    lignes = list(LigneArticle.objects.filter(vente=vente).order_by("datetime", "uuid"))
    assert len(lignes) == 2
    assert [ligne.part_en_jetons for ligne in lignes] == [500, 200]
    assert reglements_de_la_vente(vente) == [
        (PaymentMethod.LOCAL_EURO, 300),
        (PaymentMethod.LOCAL_GIFT, 700),
    ]
    verifier_egalites(vente)


def test_une_table_se_paie_en_nfc_puis_en_especes(salle):
    """
    Table a 13,50 €, carte a 5,00 € de monnaie locale : la carte paie 5,00 €, le
    reste (8,50 €) en especes (paiement complementaire). Toujours 2 lignes, en V ;
    reglements monnaie locale 500 + especes 850 ; la table est liberee.
    / Card covers 5.00 €, the rest is paid in cash: still 2 lines, two payments.
    """
    envoyer_a_la_table(salle, [(salle.biere, 2), (salle.jus, 1)])
    vente = vente_de_l_addition_de_la_table(salle.table)
    carte_du_client = creer_une_carte_nfc_chargee(salle.lieu, solde_en_centimes=500)
    champs_de_la_table = formulaire_de_la_table(salle)
    champs_de_la_table["total_attendu_addition"] = "1350"

    reponse = payer_le_reste_en_especes_ou_en_cb(
        salle.caissier,
        salle.point_de_vente,
        champs_de_la_table,
        carte_du_client,
        "espece",
        str(uuid_module.uuid4()),
    )

    assert reponse.status_code == 200, reponse.content.decode()[:400]
    vente.refresh_from_db()
    assert vente.statut == Vente.Statut.REGLEE
    lignes = LigneArticle.objects.filter(vente=vente)
    assert lignes.count() == 2
    for ligne in lignes:
        assert ligne.status == LigneArticle.VALID
    assert reglements_de_la_vente(vente) == [
        (PaymentMethod.CASH, 850),
        (PaymentMethod.LOCAL_EURO, 500),
    ]
    verifier_egalites(vente)
    salle.table.refresh_from_db()
    assert salle.table.statut == Table.LIBRE


def test_une_addition_en_points_ne_se_paie_pas_en_nfc(salle):
    """Un article en points sur l'addition : le cashless est refuse, rien n'est ecrit.
    / A points item on the bill: cashless refused, nothing written."""
    envoyer_a_la_table(salle, [(salle.biere, 1)])
    vente = vente_de_l_addition_de_la_table(salle.table)
    tarif_de_la_biere = salle.biere.tarif
    tarif_de_la_biere.non_fiduciaire = True
    tarif_de_la_biere.save(update_fields=["non_fiduciaire"])
    carte_du_client = creer_une_carte_nfc_chargee(salle.lieu, solde_en_centimes=2000)

    reponse = payer_la_table(
        salle, "nfc", 500, autres_champs={"tag_id": carte_du_client.tag_id}
    )

    assert reponse.status_code == 400
    assert "points" in reponse.content.decode()
    vente.refresh_from_db()
    assert vente.statut == Vente.Statut.EN_ATTENTE
    assert not vente.reglements.exists()


# --------------------------------------------------------------------------
# OFFRIR / GIFT
# --------------------------------------------------------------------------


def carte_primaire_en_mode_gerant(salle):
    """La carte du caissier, en mode gerant, avec acces a la salle.
    / The cashier's card, manager mode, with access to the room."""
    tag_id = uuid_module.uuid4().hex[:8].upper()
    carte_du_caissier = CarteCashless.objects.create(tag_id=tag_id, number=tag_id)
    carte_primaire = CartePrimaire.objects.create(
        carte=carte_du_caissier, edit_mode=True
    )
    carte_primaire.points_de_vente.add(salle.point_de_vente)
    return carte_du_caissier


def test_une_table_s_offre(salle):
    """
    2 bieres offertes par le gerant : la ligne deja ecrite devient entierement offerte
    (part offerte 1000, TVA 0), un reglement FREE de 1000, la vente est reglee.
    / Gifted table: the existing line becomes fully offered; one FREE payment.
    """
    envoyer_a_la_table(salle, [(salle.biere, 2)])
    vente = vente_de_l_addition_de_la_table(salle.table)
    carte_du_gerant = carte_primaire_en_mode_gerant(salle)

    reponse = payer_la_table(
        salle, "gift", 1000, autres_champs={"tag_id_cm": carte_du_gerant.tag_id}
    )

    assert reponse.status_code == 200, reponse.content.decode()[:400]
    vente.refresh_from_db()
    assert vente.statut == Vente.Statut.REGLEE
    ligne = LigneArticle.objects.get(vente=vente)
    assert ligne.status == LigneArticle.VALID
    assert ligne.total_catalogue == 1000
    assert ligne.part_offerte == 1000
    assert ligne.source_offert == LigneArticle.SourceOffert.OFFRIR
    assert ligne.vat == Decimal("0")
    assert ligne.total_ttc == 0
    assert reglements_de_la_vente(vente) == [(PaymentMethod.FREE, 1000)]
    verifier_egalites(vente)


def test_la_tuile_offrir_est_proposee_pour_une_table(salle):
    """Carte en mode gerant : l'ecran des moyens d'une table propose OFFRIR et le
    cashless. / Manager card: the table's payment screen offers GIFT and cashless."""
    envoyer_a_la_table(salle, [(salle.biere, 1)])
    carte_du_gerant = carte_primaire_en_mode_gerant(salle)

    reponse = salle.caissier.post(
        "/laboutik/paiement/moyens_paiement/",
        formulaire_de_la_table(salle, tag_id_cm=carte_du_gerant.tag_id),
    )

    contenu = reponse.content.decode()
    assert 'data-testid="paiement-btn-offrir"' in contenu
    assert 'data-testid="paiement-btn-cashless"' in contenu


# --------------------------------------------------------------------------
# Le service / The service
# --------------------------------------------------------------------------


def test_le_service_refuse_une_vente_reglee(salle):
    """Une vente reglee ne se modifie plus (D14) : ValueError, la ligne ne change pas.
    / A settled sale never changes: ValueError, the line is unchanged."""
    envoyer_a_la_table(salle, [(salle.biere, 1)])
    vente = vente_de_l_addition_de_la_table(salle.table)
    reponse = payer_la_table(salle, "espece", 500)
    assert reponse.status_code == 200, reponse.content.decode()[:400]
    ligne = LigneArticle.objects.get(vente=vente)

    with pytest.raises(ValueError):
        appliquer_le_paiement_a_un_article(
            ligne, taux_tva=Decimal("0"), offert_en_totalite=True
        )

    ligne.refresh_from_db()
    assert ligne.part_offerte == 0
