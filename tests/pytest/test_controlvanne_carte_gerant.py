# ruff: noqa: F811
# F811 : les paramètres des tests portent le nom des fixtures importées de
# test_controlvanne_billing.py — c'est ainsi que pytest les injecte.
# / Test parameters are named after imported fixtures: that is how pytest injects them.
"""
Tests de l'état de la tireuse, de la carte gérant et de l'étalonnage en une tirée.
/ Tests for the tap state, the manager card and the one-pour calibration.

LOCALISATION : tests/pytest/test_controlvanne_carte_gerant.py

Spec : TECH_DOC/SESSIONS/CONTROLVANNE/CHANTIER-09-carte-gerant-et-etalonnage.md

- Le sélecteur de la tireuse (EN_SERVICE / RINCAGE / MAINTENANCE) décide de ce que
  fait une carte posée (viewsets.py, authorize).
- La carte gérant = carte d'un ResponsableCaisse en « Mode gérant » (edit_mode).
- En service, la bière servie à la carte gérant sort du fût et devient une vente
  entièrement offerte (billing.py, enregistrer_tirage_offert).
- L'étalonnage : demande 25/33/50 cl, tirée, saisie du volume lu
  (controles_tireuse_views.py, etat_ecran.py).

Une seule tireuse pour tout le fichier (créée une fois, base de dev partagée) :
chaque test la remet en service, sans demande, facteur 6,5, avant de commencer.
/ One tap for the whole file; each test resets it first.
"""

import json
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import pytest
from django.test import Client as DjangoClient
from django.utils import timezone
from django_tenants.utils import tenant_context

from fabriques_controlvanne import cle_api_de_la_tireuse
from test_controlvanne_billing import asset_tlf  # noqa: F401 (fixture pytest)


NOM_TIREUSE_GERANT = "Tireuse carte gerant test"
NOM_FUT_GERANT = "Fut carte gerant test"
NOM_FUT_SANS_TARIF = "Fut carte gerant sans tarif test"
HOTE = "lespass.tibillet.localhost"


# ─────────────────────────────────────────────────────────────────────
# Fixtures et aides / Fixtures and helpers
# ─────────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def tireuse_et_cle(tenant):
    """
    Une tireuse avec un fût à 5 €/L, et sa clé API. Créée une fois pour le fichier.
    / A tap with a 5 €/L keg, and its API key. Created once for the file.
    """
    with tenant_context(tenant):
        from BaseBillet.models import Price, Product
        from controlvanne.models import TireuseBec
        from laboutik.models import PointDeVente

        produit_fut, _created = Product.objects.get_or_create(
            name=NOM_FUT_GERANT, categorie_article=Product.FUT
        )
        if not produit_fut.prices.filter(poids_mesure=True).exists():
            Price.objects.create(
                product=produit_fut,
                name="Litre",
                prix=Decimal("5.00"),
                poids_mesure=True,
            )
        tireuse, _created = TireuseBec.objects.get_or_create(
            nom_tireuse=NOM_TIREUSE_GERANT,
            defaults={"fut_actif": produit_fut, "reservoir_ml": Decimal("30000.00")},
        )
        # Le point de vente créé par le signal ne doit pas polluer les autres tests
        # / The signal-created POS must not pollute other tests
        if tireuse.point_de_vente_id:
            PointDeVente.objects.filter(pk=tireuse.point_de_vente_id).update(
                hidden=True
            )
    cle = cle_api_de_la_tireuse(tenant, tireuse)
    return tireuse, {"HTTP_AUTHORIZATION": f"Api-Key {cle}"}


@pytest.fixture
def tireuse(tenant, tireuse_et_cle):
    """
    La tireuse du fichier, remise à zéro : en service, sans demande, facteur 6,5,
    réservoir 30 L, stock du fût 100 L, aucune session.
    / The file's tap, reset before each test.
    """
    tireuse_du_fichier, _entetes = tireuse_et_cle
    with tenant_context(tenant):
        from BaseBillet.models import Product
        from controlvanne.models import RfidSession, TireuseBec
        from inventaire.models import Stock, UniteStock

        produit_fut = Product.objects.get(name=NOM_FUT_GERANT)
        RfidSession.objects.filter(tireuse_bec=tireuse_du_fichier).delete()
        TireuseBec.objects.filter(pk=tireuse_du_fichier.pk).update(
            etat=TireuseBec.EN_SERVICE,
            etalonnage_demande_ml=None,
            etalonnage_demande_le=None,
            flow_calibration_factor=6.5,
            reservoir_ml=Decimal("30000.00"),
            fut_actif=produit_fut,
        )
        stock, _created = Stock.objects.get_or_create(
            product=produit_fut, defaults={"quantite": 10000, "unite": UniteStock.CL}
        )
        Stock.objects.filter(pk=stock.pk).update(quantite=10000, actif=True)
        tireuse_du_fichier.refresh_from_db()
    return tireuse_du_fichier


@pytest.fixture
def entetes(tireuse_et_cle):
    """En-têtes HTTP du Pi de la tireuse. / The tap's Pi HTTP headers."""
    return tireuse_et_cle[1]


def _carte_de_responsable(tenant, edit_mode):
    """
    Carte liée au compte d'un responsable de caisse, en mode gérant ou non.
    / Card of a cash-desk manager account, with or without manager mode.
    """
    with tenant_context(tenant):
        from AuthBillet.models import TibilletUser
        from laboutik.models import ResponsableCaisse
        from QrcodeCashless.models import CarteCashless

        suffixe = uuid.uuid4().hex[:8]
        email = f"test-gerant-{suffixe}@example.org"
        compte = TibilletUser.objects.create(
            email=email, username=email, is_active=True
        )
        ResponsableCaisse.objects.create(user=compte, edit_mode=edit_mode)
        carte = CarteCashless.objects.create(
            tag_id=suffixe.upper(), number=suffixe.upper(), user=compte
        )
    return carte


def _carte_client(tenant, asset, solde_centimes=2000):
    """Carte client anonyme avec un solde TLF. / Anonymous customer card with TLF."""
    with tenant_context(tenant):
        from AuthBillet.models import Wallet
        from fedow_core.models import Token
        from QrcodeCashless.models import CarteCashless

        tag_id = uuid.uuid4().hex[:8].upper()
        wallet = Wallet.objects.create(origin=tenant, name=f"Wallet gerant {tag_id}")
        carte = CarteCashless.objects.create(
            tag_id=tag_id, number=uuid.uuid4().hex[:8].upper(), wallet_ephemere=wallet
        )
        Token.objects.create(wallet=wallet, asset=asset, value=solde_centimes)
    return carte


def _api(entetes, chemin, donnees):
    """POST sur l'API du Pi. / POST on the Pi API."""
    return DjangoClient(HTTP_HOST=HOTE).post(
        f"/controlvanne/api/tireuse/{chemin}/",
        data=json.dumps(donnees),
        content_type="application/json",
        **entetes,
    )


def _badger(entetes, tireuse, carte):
    """Pose une carte : authorize. / Badge a card."""
    return _api(
        entetes, "authorize", {"tireuse_uuid": str(tireuse.uuid), "uid": carte.tag_id}
    )


def _evenement(entetes, tireuse, carte, type_d_evenement, volume_ml):
    """Envoie un événement du Pi. / Sends a Pi event."""
    return _api(
        entetes,
        "event",
        {
            "tireuse_uuid": str(tireuse.uuid),
            "uid": carte.tag_id,
            "event_type": type_d_evenement,
            "volume_ml": str(volume_ml),
        },
    )


def _derniere_session(tenant, tireuse):
    with tenant_context(tenant):
        from controlvanne.models import RfidSession

        return (
            RfidSession.objects.filter(tireuse_bec=tireuse)
            .order_by("-started_at")
            .first()
        )


def _relire(tenant, tireuse):
    with tenant_context(tenant):
        tireuse.refresh_from_db()
    return tireuse


def _mettre_l_etat(tenant, tireuse, etat):
    with tenant_context(tenant):
        from controlvanne.models import TireuseBec

        TireuseBec.objects.filter(pk=tireuse.pk).update(etat=etat)


def _demander(admin_client, tireuse, dose_ml):
    return admin_client.post(
        f"/controlvanne/kiosk/{tireuse.uuid}/etalonnage/demander/", {"dose_ml": dose_ml}
    )


def _saisir(admin_client, tireuse, volume_lu_cl):
    return admin_client.post(
        f"/controlvanne/kiosk/{tireuse.uuid}/etalonnage/saisir/",
        {"volume_lu_cl": volume_lu_cl},
    )


# ─────────────────────────────────────────────────────────────────────
# Ce que fait chaque carte selon l'état / What each card does per state
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestCarteSelonLEtat:
    def test_01_carte_gerant_en_service_sert_en_offert_sans_plafond(
        self, tenant, tireuse, entetes
    ):
        """Carte gérant, tireuse en service → session OFFERT, allowed_ml = 0."""
        carte = _carte_de_responsable(tenant, edit_mode=True)
        reponse = _badger(entetes, tireuse, carte).json()

        assert reponse["authorized"] is True
        assert reponse["allowed_ml"] == 0.0
        assert _derniere_session(tenant, tireuse).mode == "OFFERT"

    def test_02_carte_gerant_en_rincage_rince_sans_plafond(
        self, tenant, tireuse, entetes
    ):
        """Carte gérant, tireuse en rinçage → session RINCAGE, allowed_ml = 0."""
        _mettre_l_etat(tenant, tireuse, "RINCAGE")
        carte = _carte_de_responsable(tenant, edit_mode=True)
        reponse = _badger(entetes, tireuse, carte).json()

        assert reponse["authorized"] is True
        assert reponse["allowed_ml"] == 0.0
        assert _derniere_session(tenant, tireuse).mode == "RINCAGE"

    def test_03_carte_client_en_rincage_est_refusee(
        self, tenant, tireuse, entetes, asset_tlf
    ):
        """Carte client, tireuse en rinçage → refus (pas de produit de nettoyage vendu)."""
        _mettre_l_etat(tenant, tireuse, "RINCAGE")
        carte = _carte_client(tenant, asset_tlf)
        reponse = _badger(entetes, tireuse, carte).json()

        assert reponse["authorized"] is False
        assert _derniere_session(tenant, tireuse) is None

    def test_04_en_maintenance_toutes_les_cartes_sont_refusees(
        self, tenant, tireuse, entetes, asset_tlf
    ):
        """Tireuse en maintenance → carte gérant ET carte client refusées."""
        _mettre_l_etat(tenant, tireuse, "MAINTENANCE")
        carte_gerant = _carte_de_responsable(tenant, edit_mode=True)
        carte_client = _carte_client(tenant, asset_tlf)

        assert _badger(entetes, tireuse, carte_gerant).json()["authorized"] is False
        assert _badger(entetes, tireuse, carte_client).json()["authorized"] is False
        assert _derniere_session(tenant, tireuse) is None

    def test_05_responsable_sans_mode_gerant_est_un_client(
        self, tenant, tireuse, entetes
    ):
        """Responsable SANS edit_mode → traité comme un client (jamais en OFFERT)."""
        carte = _carte_de_responsable(tenant, edit_mode=False)
        _badger(entetes, tireuse, carte)

        session = _derniere_session(tenant, tireuse)
        assert session is None or session.mode == "CLIENT"


# ─────────────────────────────────────────────────────────────────────
# Ce qui est compté à la fin du service / What is counted at the end
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestComptage:
    def test_06_service_offert_decremente_le_fut_et_ecrit_une_vente_offerte(
        self, tenant, tireuse, entetes
    ):
        """
        pour_end OFFERT de 400 ml → réservoir −400 ml, une ligne de 0,4 L
        entièrement offerte (OFFRIR) avec son motif, stock −40 cl.
        """
        carte = _carte_de_responsable(tenant, edit_mode=True)
        _badger(entetes, tireuse, carte)
        _evenement(entetes, tireuse, carte, "pour_end", "400.00")

        with tenant_context(tenant):
            from BaseBillet.models import LigneArticle, Product
            from inventaire.models import Stock

            session = _derniere_session(tenant, tireuse)
            assert session.ended_at is not None
            ligne = LigneArticle.objects.get(pk=session.ligne_article_id)
            assert ligne.qty == Decimal("0.4")
            assert ligne.source_offert == LigneArticle.SourceOffert.OFFRIR
            assert ligne.total_ttc == 0
            assert ligne.metadata == {"motif": "offert_gerant"}
            stock = Stock.objects.get(product=Product.objects.get(name=NOM_FUT_GERANT))
            assert stock.quantite == 10000 - 40
        assert _relire(tenant, tireuse).reservoir_ml == Decimal("29600.00")

    def test_07_fut_sans_tarif_ferme_la_session_sans_vente(
        self, tenant, tireuse, entetes
    ):
        """Fût sans tarif au litre → session fermée, réservoir décrémenté, aucune vente."""
        with tenant_context(tenant):
            from BaseBillet.models import Product
            from controlvanne.models import TireuseBec

            fut_sans_tarif, _created = Product.objects.get_or_create(
                name=NOM_FUT_SANS_TARIF, categorie_article=Product.FUT
            )
            TireuseBec.objects.filter(pk=tireuse.pk).update(fut_actif=fut_sans_tarif)

        carte = _carte_de_responsable(tenant, edit_mode=True)
        _badger(entetes, tireuse, carte)
        reponse = _evenement(entetes, tireuse, carte, "pour_end", "300.00")

        assert reponse.status_code == 200
        session = _derniere_session(tenant, tireuse)
        assert session.ended_at is not None
        assert session.ligne_article_id is None
        assert _relire(tenant, tireuse).reservoir_ml == Decimal("29700.00")

    def test_08_rincage_ne_compte_rien(self, tenant, tireuse, entetes):
        """pour_end RINCAGE → réservoir et stock inchangés, aucune vente."""
        _mettre_l_etat(tenant, tireuse, "RINCAGE")
        carte = _carte_de_responsable(tenant, edit_mode=True)
        _badger(entetes, tireuse, carte)
        _evenement(entetes, tireuse, carte, "pour_end", "2000.00")

        with tenant_context(tenant):
            from BaseBillet.models import Product
            from inventaire.models import Stock

            stock = Stock.objects.get(product=Product.objects.get(name=NOM_FUT_GERANT))
            assert stock.quantite == 10000
        session = _derniere_session(tenant, tireuse)
        assert session.ended_at is not None
        assert session.ligne_article_id is None
        assert _relire(tenant, tireuse).reservoir_ml == Decimal("30000.00")

    def test_09_pour_update_offert_ne_lit_aucun_solde(self, tenant, tireuse, entetes):
        """pour_update d'un service offert → aucune lecture de solde (pas d'argent)."""
        carte = _carte_de_responsable(tenant, edit_mode=True)
        _badger(entetes, tireuse, carte)
        with mock.patch("controlvanne.viewsets._lire_le_solde_de_la_carte") as lecture:
            _evenement(entetes, tireuse, carte, "pour_update", "120.00")
        lecture.assert_not_called()

    def test_21_service_offert_envoie_la_valeur_servie_a_l_ecran(
        self, tenant, tireuse, entetes
    ):
        """
        Service offert : l'écran reçoit le prix du volume servi, affiché comme
        « Valeur offerte ». Fût à 5 €/L : 200 ml = 1,00 €, 400 ml = 2,00 €.
        / Free service: the screen gets the served value (5 €/L keg).
        """
        carte = _carte_de_responsable(tenant, edit_mode=True)
        messages_envoyes = []

        def capturer(uuid_tireuse, payload, uuid_du_lieu):
            messages_envoyes.append(payload)

        with mock.patch(
            "controlvanne.viewsets.pousser_aux_kiosks", side_effect=capturer
        ):
            _badger(entetes, tireuse, carte)
            _evenement(entetes, tireuse, carte, "pour_update", "200.00")
            _evenement(entetes, tireuse, carte, "pour_end", "400.00")

        message_versement, message_fin = messages_envoyes[-2:]
        assert message_versement["mode"] == "OFFERT"
        assert message_versement["prix_servi_centimes"] == 100
        assert message_fin["prix_servi_centimes"] == 200


# ─────────────────────────────────────────────────────────────────────
# Étalonnage / Calibration
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestEtalonnage:
    def test_10_demande_puis_carte_gerant_coupe_a_la_dose_meme_au_second_authorize(
        self, tenant, tireuse, entetes, admin_client
    ):
        """Demande 25 cl puis carte gérant → ETALONNAGE, 250 ml ; un second authorize aussi."""
        assert _demander(admin_client, tireuse, 250).status_code == 200
        carte = _carte_de_responsable(tenant, edit_mode=True)

        premiere_reponse = _badger(entetes, tireuse, carte).json()
        seconde_reponse = _badger(entetes, tireuse, carte).json()

        assert premiere_reponse["allowed_ml"] == 250.0
        assert seconde_reponse["allowed_ml"] == 250.0
        assert _derniere_session(tenant, tireuse).mode == "ETALONNAGE"

    def test_11_carte_client_pendant_une_demande_est_refusee(
        self, tenant, tireuse, entetes, admin_client, asset_tlf
    ):
        """Demande puis carte client → refus, aucune session, la demande reste."""
        _demander(admin_client, tireuse, 330)
        carte = _carte_client(tenant, asset_tlf)
        reponse = _badger(entetes, tireuse, carte).json()

        assert reponse["authorized"] is False
        assert _derniere_session(tenant, tireuse) is None
        assert _relire(tenant, tireuse).etalonnage_demande_ml == 330

    def test_12_demande_de_plus_de_15_minutes_est_ignoree(
        self, tenant, tireuse, entetes, admin_client
    ):
        """Demande vieille de 16 min puis carte gérant → OFFERT, sans plafond."""
        _demander(admin_client, tireuse, 250)
        with tenant_context(tenant):
            from controlvanne.models import TireuseBec

            TireuseBec.objects.filter(pk=tireuse.pk).update(
                etalonnage_demande_le=timezone.now() - timedelta(minutes=16)
            )
        carte = _carte_de_responsable(tenant, edit_mode=True)
        reponse = _badger(entetes, tireuse, carte).json()

        assert reponse["allowed_ml"] == 0.0
        assert _derniere_session(tenant, tireuse).mode == "OFFERT"

    def test_13_saisie_corrige_le_facteur_et_vide_la_demande(
        self, tenant, tireuse, entetes, admin_client
    ):
        """Pi a mesuré 252 ml, verre 24 cl, facteur 6,5 → 6,825 ; demande vidée."""
        _demander(admin_client, tireuse, 250)
        carte = _carte_de_responsable(tenant, edit_mode=True)
        _badger(entetes, tireuse, carte)
        _evenement(entetes, tireuse, carte, "pour_end", "252.00")

        reponse = _saisir(admin_client, tireuse, "24")

        assert reponse.status_code == 200
        tireuse_a_jour = _relire(tenant, tireuse)
        assert tireuse_a_jour.flow_calibration_factor == pytest.approx(6.825)
        assert tireuse_a_jour.etalonnage_demande_ml is None
        assert _derniere_session(tenant, tireuse).volume_reel_ml == Decimal("240.00")

    def test_14_une_seconde_saisie_est_refusee(
        self, tenant, tireuse, entetes, admin_client
    ):
        """Seconde saisie → 422, le facteur ne bouge pas deux fois."""
        _demander(admin_client, tireuse, 250)
        carte = _carte_de_responsable(tenant, edit_mode=True)
        _badger(entetes, tireuse, carte)
        _evenement(entetes, tireuse, carte, "pour_end", "252.00")
        _saisir(admin_client, tireuse, "24")

        reponse = _saisir(admin_client, tireuse, "24")

        assert reponse.status_code == 422
        assert _relire(tenant, tireuse).flow_calibration_factor == pytest.approx(6.825)

    def test_15_saisie_sans_tiree_mesuree_est_refusee(
        self, tenant, tireuse, entetes, admin_client
    ):
        """Saisie avant le pour_end, puis après une session à 0 ml → 422, facteur inchangé."""
        _demander(admin_client, tireuse, 250)
        carte = _carte_de_responsable(tenant, edit_mode=True)
        _badger(entetes, tireuse, carte)
        assert _saisir(admin_client, tireuse, "24").status_code == 422

        _evenement(entetes, tireuse, carte, "card_removed", "0.00")
        assert _saisir(admin_client, tireuse, "24").status_code == 422
        assert _relire(tenant, tireuse).flow_calibration_factor == pytest.approx(6.5)

    def test_16_etat_d_etalonnage_suit_la_tiree_et_survit_au_retrait(
        self, tenant, tireuse, entetes, admin_client
    ):
        """
        attente → service → saisie, lu en base ; le message de card_removed
        (sans session) porte encore etalonnage="saisie".
        """
        from controlvanne.etat_ecran import etat_d_etalonnage

        assert etat_d_etalonnage(_relire(tenant, tireuse))[0] is None
        _demander(admin_client, tireuse, 250)
        with tenant_context(tenant):
            assert etat_d_etalonnage(_relire(tenant, tireuse))[0] == "attente"

        carte = _carte_de_responsable(tenant, edit_mode=True)
        _badger(entetes, tireuse, carte)
        with tenant_context(tenant):
            assert etat_d_etalonnage(_relire(tenant, tireuse))[0] == "service"

        _evenement(entetes, tireuse, carte, "pour_end", "251.00")
        messages_pousses = []
        with mock.patch(
            "controlvanne.viewsets.pousser_aux_kiosks",
            side_effect=lambda uuid_tireuse, payload, uuid_du_lieu: (
                messages_pousses.append(payload)
            ),
        ):
            _evenement(entetes, tireuse, carte, "card_removed", "0.00")

        with tenant_context(tenant):
            assert etat_d_etalonnage(_relire(tenant, tireuse))[0] == "saisie"
        assert messages_pousses[-1]["etalonnage"] == "saisie"
        assert messages_pousses[-1]["volume_mesure_ml"] == 251.0

    def test_20_carte_reposee_sans_tirer_garde_la_mesure(
        self, tenant, tireuse, entetes, admin_client
    ):
        """
        Dose servie (252 ml), puis carte reposée et retirée sans tirer : la mesure
        reste, la saisie corrige le facteur avec les 252 ml.
        / Card badged again without pouring: the measured pour is kept.
        """
        _demander(admin_client, tireuse, 250)
        carte = _carte_de_responsable(tenant, edit_mode=True)
        _badger(entetes, tireuse, carte)
        _evenement(entetes, tireuse, carte, "pour_end", "252.00")
        _evenement(entetes, tireuse, carte, "card_removed", "0.00")
        _badger(entetes, tireuse, carte)
        _evenement(entetes, tireuse, carte, "card_removed", "0.00")

        reponse = _saisir(admin_client, tireuse, "24")

        assert reponse.status_code == 200
        assert _relire(tenant, tireuse).flow_calibration_factor == pytest.approx(6.825)

    def test_17_pas_d_etalonnage_hors_service(self, tenant, tireuse, admin_client):
        """Demande sur une tireuse en rinçage → 422 ; passer en rinçage vide la demande."""
        _demander(admin_client, tireuse, 250)
        reponse_etat = admin_client.post(
            f"/controlvanne/kiosk/{tireuse.uuid}/etat/", {"etat": "RINCAGE"}
        )
        assert reponse_etat.status_code == 200
        tireuse_a_jour = _relire(tenant, tireuse)
        assert tireuse_a_jour.etat == "RINCAGE"
        assert tireuse_a_jour.etalonnage_demande_ml is None

        assert _demander(admin_client, tireuse, 250).status_code == 422


# ─────────────────────────────────────────────────────────────────────
# Page /controlvanne/kiosk/ et écran / Kiosk page and screen
# ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestPageEtEcran:
    def test_18_controles_reserves_a_l_admin_du_lieu(
        self, tenant, tireuse, admin_client
    ):
        """
        Visiteur → connexion ; compte qui n'administre pas ce lieu → 403 ;
        l'admin voit la tireuse en maintenance et son panneau.
        """
        visiteur = DjangoClient(HTTP_HOST=HOTE)
        assert visiteur.get("/controlvanne/kiosk/").status_code == 302
        assert (
            visiteur.post(
                f"/controlvanne/kiosk/{tireuse.uuid}/etat/", {"etat": "RINCAGE"}
            ).status_code
            == 302
        )

        from AuthBillet.models import TibilletUser

        email = "test-gerant-staff-autre-lieu@example.org"
        staff_d_un_autre_lieu, _created = TibilletUser.objects.get_or_create(
            email=email, defaults={"username": email}
        )
        staff_d_un_autre_lieu.is_staff = True
        staff_d_un_autre_lieu.is_active = True
        staff_d_un_autre_lieu.save()
        staff_d_un_autre_lieu.client_admin.clear()
        navigateur = DjangoClient(HTTP_HOST=HOTE)
        navigateur.force_login(staff_d_un_autre_lieu)
        assert navigateur.get("/controlvanne/kiosk/").status_code == 403
        assert (
            navigateur.post(
                f"/controlvanne/kiosk/{tireuse.uuid}/etat/", {"etat": "RINCAGE"}
            ).status_code
            == 403
        )
        assert _relire(tenant, tireuse).etat == "EN_SERVICE"

        _mettre_l_etat(tenant, tireuse, "MAINTENANCE")
        page = admin_client.get("/controlvanne/kiosk/").content.decode()
        assert NOM_TIREUSE_GERANT in page
        assert 'data-testid="panneau-gerant"' in page

    def test_19_changer_l_etat_pendant_une_tiree_garde_la_session_a_l_ecran(
        self, tenant, tireuse, entetes, asset_tlf
    ):
        """
        Passer en rinçage pendant un service client : la photo de la tireuse dit
        encore « carte posée », avec le mode de la session et le nouvel état.
        """
        carte = _carte_client(tenant, asset_tlf)
        _badger(entetes, tireuse, carte)
        _mettre_l_etat(tenant, tireuse, "RINCAGE")

        from controlvanne.etat_ecran import snapshot_de_la_tireuse

        with tenant_context(tenant):
            photo = snapshot_de_la_tireuse(_relire(tenant, tireuse))
        assert photo["present"] is True
        assert photo["mode"] == "CLIENT"
        assert photo["etat_tireuse"] == "RINCAGE"
