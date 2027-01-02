"""
tests/pytest/test_reprise_de_solde_ecriture.py
L'écriture d'une reprise de solde : crédit TLF sur la carte TiBillet, et vente
réglée en « Reprise de solde », une seule fois par ancienne carte.
/ Writing a balance takeover: TLF credit on the TiBillet card and a sale settled
in "Reprise de solde", once per old card.

LOCALISATION : tests/pytest/test_reprise_de_solde_ecriture.py

Spec : TECH_DOC/SESSIONS/REPRISE_SOLDE/SPEC.md §5.2-5.3.

Chaque test est `django_db` : sa transaction est annulée à la fin. Tout se passe dans
le lieu de dev `lespass`, avec `tenant_context` (pas `schema_context` : le code lit
`connection.tenant`). La base de dev contient déjà d'autres monnaies TLF de lieu : la
fixture les désactive, le temps du test, pour que la monnaie du test soit la seule.
/ Each test is django_db (rolled back). Runs in the `lespass` dev venue. Other TLF
assets of the venue are deactivated for the test so ours is the only one.
"""

import uuid as uuid_module
from decimal import Decimal

import pytest
from django.db import connection
from django_tenants.utils import tenant_context

from AuthBillet.models import Wallet
from BaseBillet.models import LigneArticle, PaymentMethod, SaleOrigin
from BaseBillet.models_vente import Reglement, Vente
from BaseBillet.services_vente import ouvrir_vente
from Customers.models import Client as TenantClient
from QrcodeCashless.models import CarteCashless, Detail
from fedow_core.models import Asset, Transaction
from fedow_core.services import CarteService, WalletService
from laboutik import reprise_de_solde
from laboutik.models import CompteComptable, MappingMoyenDePaiement
from laboutik.reprise_de_solde import RepriseRefusee, reprendre_le_solde

ANCIEN_UID = "0119107C37"
AUTRE_ANCIEN_UID = "0119107C38"
UID_ABSENT_DU_CSV = "AAAAAAAAAA"
UID_AU_SOLDE_NUL = "0000000000"

# Les tag_id de CarteCashless font 8 caractères au maximum (tests/PIEGES.md 9.31).
# / CarteCashless tag_id is 8 characters max.
TAG_CARTE_TIBILLET = "RSD00001"
TAG_CARTE_D_UN_AUTRE_LIEU = "RSD00002"


@pytest.fixture
def lieu():
    return TenantClient.objects.get(schema_name="lespass")


@pytest.fixture
def csv_des_anciens_soldes(tmp_path, monkeypatch):
    """
    Un CSV de test à la place du fichier du lieu.
    / A test CSV in place of the venue's file.
    """
    chemin = tmp_path / "lespass.csv"
    chemin.write_text(
        "N° Carte;Solde actuel\n"
        f"{ANCIEN_UID};23,50\n"
        f"{AUTRE_ANCIEN_UID};10,00\n"
        f"{UID_AU_SOLDE_NUL};0\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(reprise_de_solde, "chemin_du_csv_du_lieu", lambda: chemin)
    return chemin


@pytest.fixture
def monnaie_locale_du_test(lieu):
    """
    La seule monnaie TLF active du lieu pendant le test. Créée dans le contexte du
    lieu : le signal post_save d'Asset crée son produit de recharge et ses 4 tarifs.
    / The venue's only active TLF during the test, with its top-up product.
    """
    with tenant_context(lieu):
        Asset.objects.filter(tenant_origin=lieu, category=Asset.TLF).update(
            active=False
        )
        wallet_du_lieu = Wallet.objects.create(name="[reprise_test] Lieu")
        return Asset.objects.create(
            name="[reprise_test] Monnaie locale",
            category=Asset.TLF,
            currency_code="EUR",
            wallet_origin=wallet_du_lieu,
            tenant_origin=lieu,
        )


@pytest.fixture
def compte_de_la_reprise(lieu):
    """
    La correspondance « Reprise de solde » → 471000, créée à la main dans l'admin
    en vrai (le plan par défaut n'est pas rechargé pour un lieu existant).
    `update_or_create` : le moyen de paiement est unique, et le lieu de dev peut déjà
    avoir cette correspondance.
    / The RS → 471000 mapping, hand-made in the admin in real life. The dev venue may
    already have it, and the payment method is unique.
    """
    with tenant_context(lieu):
        compte_d_attente = CompteComptable.objects.filter(
            numero_de_compte="471000"
        ).first()
        correspondance, _creee = MappingMoyenDePaiement.objects.update_or_create(
            moyen_de_paiement=PaymentMethod.REPRISE_SOLDE,
            defaults={
                "libelle_moyen": "Reprise de solde",
                "compte_de_tresorerie": compte_d_attente,
            },
        )
        return correspondance


def fabriquer_une_carte(tag_id, lieu_d_origine):
    detail = Detail.objects.create(
        base_url=f"https://test.invalid/{tag_id}",
        origine=lieu_d_origine,
        generation=1,
    )
    return CarteCashless.objects.create(
        tag_id=tag_id,
        number=tag_id,
        uuid=uuid_module.uuid4(),
        detail=detail,
    )


@pytest.fixture
def carte_tibillet(lieu):
    with tenant_context(lieu):
        return fabriquer_une_carte(TAG_CARTE_TIBILLET, lieu)


@pytest.fixture
def reprise_prete(
    lieu,
    csv_des_anciens_soldes,
    monnaie_locale_du_test,
    compte_de_la_reprise,
    carte_tibillet,
):
    """Tout ce qu'il faut pour une reprise nominale. / Everything for a nominal takeover."""
    return lieu


def solde_tlf_de_la_carte(carte, monnaie):
    carte.refresh_from_db()
    wallet = CarteService.scanner_carte(carte, carte.detail.origine).wallet
    return WalletService.obtenir_solde(wallet, monnaie)


@pytest.mark.django_db
def test_une_reprise_credite_le_tlf_de_la_carte(
    reprise_prete, carte_tibillet, monnaie_locale_du_test
):
    with tenant_context(reprise_prete):
        resultat = reprendre_le_solde(ANCIEN_UID, TAG_CARTE_TIBILLET, "127.0.0.1")

        assert resultat.montant_en_centimes == 2350
        assert resultat.numero_de_la_carte == TAG_CARTE_TIBILLET
        assert resultat.nouveau_solde_tlf_en_centimes == 2350
        assert solde_tlf_de_la_carte(carte_tibillet, monnaie_locale_du_test) == 2350


@pytest.mark.django_db
def test_une_reprise_ecrit_une_vente_reglee_hors_chiffre_d_affaires(
    reprise_prete, carte_tibillet
):
    with tenant_context(reprise_prete):
        reprendre_le_solde(ANCIEN_UID, TAG_CARTE_TIBILLET, "127.0.0.1")

        vente = Vente.objects.get(idempotency_key=f"reprise-solde-{ANCIEN_UID}")
        assert vente.statut == Vente.Statut.REGLEE
        assert vente.nature == Vente.Nature.VENTE

        articles = list(LigneArticle.objects.filter(vente=vente))
        assert len(articles) == 1
        assert articles[0].hors_chiffre_affaires is True
        assert articles[0].vat == Decimal("0")
        assert articles[0].total_ttc == 2350

        reglements = list(Reglement.objects.filter(vente=vente))
        assert len(reglements) == 1
        assert reglements[0].moyen == PaymentMethod.REPRISE_SOLDE
        assert reglements[0].montant == 2350
        assert reglements[0].carte_id == carte_tibillet.pk
        assert reglements[0].fedow_transaction_uuid is not None
        # Sans monnaie sur le règlement : le compte vient du moyen (471000), pas de la
        # monnaie (qui peut être mappée sur 419100 → écriture qui s'annule).
        # / No asset on the payment: the account comes from the method.
        assert reglements[0].asset is None


@pytest.mark.django_db
def test_une_seconde_reprise_est_refusee_sans_rien_ecrire(
    reprise_prete, carte_tibillet, monnaie_locale_du_test
):
    with tenant_context(reprise_prete):
        reprendre_le_solde(ANCIEN_UID, TAG_CARTE_TIBILLET, "127.0.0.1")
        nombre_de_transactions_avant = Transaction.objects.count()

        with pytest.raises(RepriseRefusee) as refus:
            reprendre_le_solde(ANCIEN_UID, TAG_CARTE_TIBILLET, "127.0.0.1")

        assert refus.value.code == "deja_reprise"
        assert Transaction.objects.count() == nombre_de_transactions_avant
        assert (
            Vente.objects.filter(idempotency_key=f"reprise-solde-{ANCIEN_UID}").count()
            == 1
        )
        assert solde_tlf_de_la_carte(carte_tibillet, monnaie_locale_du_test) == 2350


@pytest.mark.django_db
def test_une_vente_creee_pendant_la_reprise_empeche_le_credit(
    reprise_prete, monkeypatch
):
    """
    Simule la course perdue : un autre appel a écrit et réglé la vente de cette
    ancienne carte APRÈS la première vérification (étape 1) mais AVANT l'ouverture de
    la vente (étape 4). `ouvrir_vente` rend alors cette vente sans erreur : seule la
    garde « vente neuve » empêche le second crédit.
    / Simulates a lost race: only the "fresh sale" guard prevents a double credit.
    """
    scanner_carte_d_origine = CarteService.scanner_carte

    def scanner_carte_pendant_qu_un_autre_appel_reprend(
        carte, tenant_origine, ip="0.0.0.0"
    ):
        vente_de_l_autre_appel = ouvrir_vente(
            origine=SaleOrigin.LABOUTIK,
            nature=Vente.Nature.VENTE,
            unite="EUR",
            idempotency_key=f"reprise-solde-{ANCIEN_UID}",
        )
        Vente.objects.filter(pk=vente_de_l_autre_appel.pk).update(
            statut=Vente.Statut.REGLEE
        )
        return scanner_carte_d_origine(carte, tenant_origine, ip)

    monkeypatch.setattr(
        CarteService,
        "scanner_carte",
        staticmethod(scanner_carte_pendant_qu_un_autre_appel_reprend),
    )

    with tenant_context(reprise_prete):
        nombre_de_transactions_avant = Transaction.objects.count()
        with pytest.raises(RepriseRefusee) as refus:
            reprendre_le_solde(ANCIEN_UID, TAG_CARTE_TIBILLET, "127.0.0.1")

        assert refus.value.code == "deja_reprise"
        assert Transaction.objects.count() == nombre_de_transactions_avant


@pytest.mark.django_db
def test_une_carte_tibillet_inconnue_est_refusee(reprise_prete):
    with tenant_context(reprise_prete):
        with pytest.raises(RepriseRefusee) as refus:
            reprendre_le_solde(ANCIEN_UID, "ZZZZ9999", "127.0.0.1")
        assert refus.value.code == "carte_tibillet_inconnue"
        assert not Vente.objects.filter(
            idempotency_key=f"reprise-solde-{ANCIEN_UID}"
        ).exists()


@pytest.mark.django_db
def test_une_ancienne_carte_absente_du_csv_est_refusee(reprise_prete):
    with tenant_context(reprise_prete):
        with pytest.raises(RepriseRefusee) as refus:
            reprendre_le_solde(UID_ABSENT_DU_CSV, TAG_CARTE_TIBILLET, "127.0.0.1")
        assert refus.value.code == "ancienne_carte_inconnue"


@pytest.mark.django_db
def test_un_solde_nul_est_refuse(reprise_prete):
    with tenant_context(reprise_prete):
        with pytest.raises(RepriseRefusee) as refus:
            reprendre_le_solde(UID_AU_SOLDE_NUL, TAG_CARTE_TIBILLET, "127.0.0.1")
        assert refus.value.code == "solde_nul"


@pytest.mark.django_db
def test_sans_compte_de_contrepartie_la_reprise_est_refusee_sans_ecrire(
    lieu, csv_des_anciens_soldes, monnaie_locale_du_test, carte_tibillet
):
    # Pas de fixture `compte_de_la_reprise` : la correspondance RS manque.
    # / No RS mapping.
    with tenant_context(lieu):
        MappingMoyenDePaiement.objects.filter(
            moyen_de_paiement=PaymentMethod.REPRISE_SOLDE
        ).delete()
        nombre_de_transactions_avant = Transaction.objects.count()

        with pytest.raises(RepriseRefusee) as refus:
            reprendre_le_solde(ANCIEN_UID, TAG_CARTE_TIBILLET, "127.0.0.1")

        assert refus.value.code == "configuration_incomplete"
        assert Transaction.objects.count() == nombre_de_transactions_avant
        assert not Vente.objects.filter(
            idempotency_key=f"reprise-solde-{ANCIEN_UID}"
        ).exists()


@pytest.mark.django_db
def test_l_etat_d_une_carte_deja_reprise_donne_la_date_et_la_carte(reprise_prete):
    with tenant_context(reprise_prete):
        reprendre_le_solde(ANCIEN_UID, TAG_CARTE_TIBILLET, "127.0.0.1")
        etat = reprise_de_solde.etat_de_l_ancienne_carte(ANCIEN_UID)

        assert etat.statut == "deja_reprise"
        assert etat.date_de_reprise is not None
        assert etat.numero_de_la_carte_creditee == TAG_CARTE_TIBILLET


@pytest.mark.django_db
def test_l_etat_d_une_carte_a_reprendre_donne_le_montant(reprise_prete):
    with tenant_context(reprise_prete):
        etat = reprise_de_solde.etat_de_l_ancienne_carte(ANCIEN_UID.lower())
        assert etat.statut == "a_reprendre"
        assert etat.montant_en_centimes == 2350


@pytest.mark.django_db
def test_l_etat_d_une_vente_sans_reglement_rs_rend_un_numero_vide(reprise_prete):
    with tenant_context(reprise_prete):
        ouvrir_vente(
            origine=SaleOrigin.LABOUTIK,
            nature=Vente.Nature.VENTE,
            unite="EUR",
            idempotency_key=f"reprise-solde-{ANCIEN_UID}",
        )
        etat = reprise_de_solde.etat_de_l_ancienne_carte(ANCIEN_UID)
        assert etat.statut == "deja_reprise"
        assert etat.numero_de_la_carte_creditee is None


@pytest.mark.django_db
def test_deux_anciennes_cartes_s_additionnent_sur_la_meme_carte_tibillet(
    reprise_prete, carte_tibillet, monnaie_locale_du_test
):
    with tenant_context(reprise_prete):
        reprendre_le_solde(ANCIEN_UID, TAG_CARTE_TIBILLET, "127.0.0.1")
        resultat = reprendre_le_solde(AUTRE_ANCIEN_UID, TAG_CARTE_TIBILLET, "127.0.0.1")

        assert resultat.nouveau_solde_tlf_en_centimes == 3350
        assert solde_tlf_de_la_carte(carte_tibillet, monnaie_locale_du_test) == 3350


@pytest.mark.django_db
def test_une_carte_d_un_autre_lieu_est_acceptee(reprise_prete, monnaie_locale_du_test):
    with tenant_context(reprise_prete):
        autre_lieu = TenantClient.objects.exclude(
            schema_name__in=["public", connection.schema_name]
        ).first()
        carte_d_un_autre_lieu = fabriquer_une_carte(
            TAG_CARTE_D_UN_AUTRE_LIEU, autre_lieu
        )

        resultat = reprendre_le_solde(
            ANCIEN_UID, TAG_CARTE_D_UN_AUTRE_LIEU, "127.0.0.1"
        )

        assert resultat.nouveau_solde_tlf_en_centimes == 2350
        assert (
            solde_tlf_de_la_carte(carte_d_un_autre_lieu, monnaie_locale_du_test) == 2350
        )


@pytest.mark.django_db
def test_seul_le_tlf_du_lieu_est_credite(reprise_prete, monnaie_locale_du_test):
    # Une monnaie TLF active d'un AUTRE lieu existe aussi : elle n'est jamais prise.
    # / An active TLF of another venue also exists: never picked.
    with tenant_context(reprise_prete):
        autre_lieu = TenantClient.objects.exclude(
            schema_name__in=["public", connection.schema_name]
        ).first()
        Asset.objects.create(
            name="[reprise_test] Monnaie d'un autre lieu",
            category=Asset.TLF,
            currency_code="EUR",
            wallet_origin=Wallet.objects.create(name="[reprise_test] Autre lieu"),
            tenant_origin=autre_lieu,
        )

        reprendre_le_solde(ANCIEN_UID, TAG_CARTE_TIBILLET, "127.0.0.1")

        transaction_de_la_reprise = Transaction.objects.filter(
            uuid=Reglement.objects.get(
                vente__idempotency_key=f"reprise-solde-{ANCIEN_UID}"
            ).fedow_transaction_uuid
        ).first()
        assert transaction_de_la_reprise.asset_id == monnaie_locale_du_test.pk


@pytest.mark.django_db
def test_la_chaine_des_ventes_reste_valide(reprise_prete):
    from laboutik.integrity import verifier_chaine_ventes
    from laboutik.models import LaboutikConfiguration

    with tenant_context(reprise_prete):
        cle_de_l_empreinte = LaboutikConfiguration.get_solo().get_or_create_hmac_key()
        assert verifier_chaine_ventes(cle_de_l_empreinte) == [], (
            "La chaîne des ventes du lieu est déjà invalide avant le test."
        )
        reprendre_le_solde(ANCIEN_UID, TAG_CARTE_TIBILLET, "127.0.0.1")
        assert verifier_chaine_ventes(cle_de_l_empreinte) == []
