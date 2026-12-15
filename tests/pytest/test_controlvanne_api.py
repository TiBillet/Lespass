"""
Tests de l'API tireuse connectée (controlvanne) — Phase 2.
/ Tests for the connected tap API (controlvanne) — Phase 2.

LOCALISATION : tests/pytest/test_controlvanne_api.py

Couvre :
- TireuseAPIKey : création et validation de clé
- HasTireuseAccess : permission clé API + session admin
- TireuseViewSet : ping, authorize, event
- AuthKioskView : POST token → session cookie

Utilise la base dev existante (django-tenants, pas de test DB).
/ Uses existing dev database (django-tenants, no test DB).
"""

import pytest
import json
import uuid
from decimal import Decimal

from django.test import Client as DjangoClient
from django_tenants.utils import schema_context


# ──────────────────────────────────────────────────────────────────────
# Fixtures
# ──────────────────────────────────────────────────────────────────────


@pytest.fixture(scope="session")
def tireuse_api_key(tenant, test_tireuse):
    """Clé API du terminal de test_tireuse (appairé comme par discovery).
    Une clé doit appartenir au terminal de la tireuse visée (audit, point 1.4).
    / API key of test_tireuse's terminal (paired like discovery does)."""
    from fabriques_controlvanne import cle_api_de_la_tireuse

    return cle_api_de_la_tireuse(tenant, test_tireuse)


@pytest.fixture(scope="session")
def tireuse_headers(tireuse_api_key):
    """En-têtes d'auth avec clé TireuseAPIKey.
    / Auth headers with TireuseAPIKey."""
    return {"HTTP_AUTHORIZATION": f"Api-Key {tireuse_api_key}"}


@pytest.fixture(scope="session")
def tireuse_client():
    """Client Django pour le tenant lespass.
    / Django client for the lespass tenant."""
    return DjangoClient(HTTP_HOST="lespass.tibillet.localhost")


@pytest.fixture(scope="session")
def test_asset_tlf_api(tenant):
    """Asset TLF actif pour les tests API Phase 2.
    / Active TLF asset for Phase 2 API tests."""
    with schema_context(tenant.schema_name):
        from fedow_core.models import Asset
        from fedow_core.services import AssetService
        from AuthBillet.models import Wallet

        # La fixture et la cascade doivent choisir le même asset : même requête
        # que controlvanne.billing.obtenir_contexte_cashless.
        # / The fixture and the cascade must pick the same asset.
        asset = (
            AssetService.obtenir_assets_accessibles(tenant)
            .filter(category=Asset.TLF)
            .first()
        )
        if not asset:
            wallet_lieu = Wallet.objects.create(
                origin=tenant, name="Wallet lieu test API"
            )
            asset = Asset.objects.create(
                name="Monnaie locale test API",
                category=Asset.TLF,
                currency_code="EUR",
                wallet_origin=wallet_lieu,
                tenant_origin=tenant,
                active=True,
            )
        yield asset


@pytest.fixture(scope="session")
def test_tireuse(tenant, test_asset_tlf_api):
    """Crée une TireuseBec de test avec un débitmètre et un fut actif.
    / Creates a test TireuseBec with a flow meter and active keg."""
    with schema_context(tenant.schema_name):
        from controlvanne.models import TireuseBec
        from BaseBillet.models import Product, Price

        # Fut avec prix au litre / Keg with per-liter price
        fut, _ = Product.objects.get_or_create(
            name="Test Fut API",
            categorie_article=Product.FUT,
            defaults={"publish": True},
        )
        Price.objects.get_or_create(
            product=fut,
            name="Litre",
            defaults={"prix": Decimal("5.00"), "poids_mesure": True},
        )
        tireuse, _created = TireuseBec.objects.get_or_create(
            nom_tireuse="Test Tap Phase2",
            defaults={
                "etat": "EN_SERVICE",
                "flow_meter_model": "Test YF-S201",
                "flow_calibration_factor": 6.5,
                "fut_actif": fut,
                "reservoir_ml": Decimal("5000.00"),
            },
        )
        # Le signal post_save cree automatiquement un PointDeVente non masque.
        # On le masque pour ne pas polluer premier_pv (test_menu_ventes.py,
        # test_cloture_caisse.py) qui prend le 1er PV non masque par poid_liste
        # — meme pattern que tireuse_billing dans test_controlvanne_billing.py.
        # / post_save signal auto-creates a non-hidden PointDeVente. Hide it so
        # it doesn't pollute premier_pv (test_menu_ventes.py, test_cloture_caisse.py)
        # which takes the 1st non-hidden PV by poid_liste — same pattern as
        # tireuse_billing in test_controlvanne_billing.py.
        if tireuse.point_de_vente:
            from laboutik.models import PointDeVente

            PointDeVente.objects.filter(pk=tireuse.point_de_vente_id).update(
                hidden=True
            )
        yield tireuse
        # Pas de nettoyage — les fixtures utilisent get_or_create sur dev DB
        # / No cleanup — fixtures use get_or_create on dev DB


@pytest.fixture(scope="session")
def test_carte(tenant, test_asset_tlf_api):
    """CarteCashless de test avec wallet crédité (500 centimes = 5 EUR).
    / Test CarteCashless with credited wallet (500 cents = 5 EUR).

    CarteCashless.tag_id et number sont editable=False,
    on passe par le ORM directement (pas de formulaire).
    / CarteCashless.tag_id and number are editable=False,
    we go through the ORM directly (no form).
    """
    with schema_context(tenant.schema_name):
        from QrcodeCashless.models import CarteCashless
        from AuthBillet.models import Wallet
        from fedow_core.models import Token

        carte = CarteCashless.objects.filter(tag_id="TSTCV01").first()
        if not carte:
            carte = CarteCashless(
                tag_id="TSTCV01",
                number="TSTCV01",
                uuid=uuid.uuid4(),
            )
            carte.save()

        # Ajouter un wallet avec du solde / Add a wallet with balance
        if not carte.wallet_ephemere:
            wallet = Wallet.objects.create(
                origin=tenant, name="Wallet test API TSTCV01"
            )
            carte.wallet_ephemere = wallet
            carte.save(update_fields=["wallet_ephemere"])

        Token.objects.update_or_create(
            wallet=carte.wallet_ephemere,
            asset=test_asset_tlf_api,
            defaults={"value": 500},
        )

        yield carte


# ──────────────────────────────────────────────────────────────────────
# Tests : TireuseAPIKey
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestTireuseAPIKey:
    """Tests de création et validation de TireuseAPIKey.
    / Tests for TireuseAPIKey creation and validation."""

    def test_01_create_key(self, tenant):
        """On peut créer une clé et la valider.
        / Can create a key and validate it."""
        with schema_context(tenant.schema_name):
            from controlvanne.models import TireuseAPIKey

            _obj, key_string = TireuseAPIKey.objects.create_key(name="test-create")
            assert key_string is not None
            assert len(key_string) > 0
            # Vérifier que la clé est valide / Check the key is valid
            assert TireuseAPIKey.objects.is_valid(key_string)
            # Nettoyage / Cleanup
            TireuseAPIKey.objects.filter(name="test-create").delete()


# ──────────────────────────────────────────────────────────────────────
# Tests : Permission HasTireuseAccess
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestPermission:
    """Tests de la permission HasTireuseAccess.
    / Tests for HasTireuseAccess permission."""

    def test_02_ping_sans_auth_refuse(self, tireuse_client):
        """Requête sans auth → 403.
        / Request without auth → 403."""
        response = tireuse_client.post(
            "/controlvanne/api/tireuse/ping/",
            content_type="application/json",
            data="{}",
        )
        assert response.status_code == 403

    def test_03_ping_avec_cle_tireuse(self, tireuse_client, tireuse_headers):
        """Requête avec TireuseAPIKey → 200.
        / Request with TireuseAPIKey → 200."""
        response = tireuse_client.post(
            "/controlvanne/api/tireuse/ping/",
            content_type="application/json",
            data="{}",
            **tireuse_headers,
        )
        assert response.status_code == 200

    def test_04_ping_avec_laboutik_key_refuse(self, tireuse_client, auth_headers):
        """LaBoutikAPIKey ne doit PAS marcher sur l'endpoint tireuse → 403.
        / LaBoutikAPIKey must NOT work on the tap endpoint → 403."""
        response = tireuse_client.post(
            "/controlvanne/api/tireuse/ping/",
            content_type="application/json",
            data="{}",
            **auth_headers,
        )
        assert response.status_code == 403

    def test_04b_cle_sans_compte_refusee(self, tireuse_client, tenant):
        """Ancienne clé sans compte de terminal → 403 (audit, point 1.4).
        / Legacy key without terminal account → 403."""
        with schema_context(tenant.schema_name):
            from controlvanne.models import TireuseAPIKey

            _obj, cle_sans_compte = TireuseAPIKey.objects.create_key(
                name="test-cle-sans-compte"
            )
        try:
            response = tireuse_client.post(
                "/controlvanne/api/tireuse/ping/",
                content_type="application/json",
                data="{}",
                HTTP_AUTHORIZATION=f"Api-Key {cle_sans_compte}",
            )
            assert response.status_code == 403
        finally:
            with schema_context(tenant.schema_name):
                TireuseAPIKey.objects.filter(name="test-cle-sans-compte").delete()

    def test_04c_cle_d_une_autre_tireuse_refusee(
        self, tireuse_client, tenant, test_tireuse
    ):
        """La clé du terminal d'une autre tireuse ne peut pas agir sur test_tireuse → 403.
        / Another tap's terminal key cannot act on test_tireuse → 403."""
        from django_tenants.utils import tenant_context

        from fabriques_controlvanne import cle_api_de_la_tireuse

        nom_autre_tireuse = "Tireuse autre terminal test"
        with tenant_context(tenant):
            from controlvanne.models import TireuseBec
            from laboutik.models import PointDeVente, Terminal

            TireuseBec.objects.filter(nom_tireuse=nom_autre_tireuse).delete()
            PointDeVente.objects.filter(name=nom_autre_tireuse).delete()
            Terminal.objects.filter(name=nom_autre_tireuse).delete()
            autre_tireuse = TireuseBec.objects.create(
                nom_tireuse=nom_autre_tireuse, etat="EN_SERVICE"
            )
        cle_de_l_autre_tireuse = cle_api_de_la_tireuse(tenant, autre_tireuse)
        try:
            for chemin, donnees in [
                ("ping", {"tireuse_uuid": str(test_tireuse.uuid)}),
                ("authorize", {"tireuse_uuid": str(test_tireuse.uuid), "uid": "AAAAAAAA"}),
            ]:
                response = tireuse_client.post(
                    f"/controlvanne/api/tireuse/{chemin}/",
                    content_type="application/json",
                    data=json.dumps(donnees),
                    HTTP_AUTHORIZATION=f"Api-Key {cle_de_l_autre_tireuse}",
                )
                assert response.status_code == 403, chemin

            # Sa propre tireuse reste accessible / Its own tap stays reachable
            response = tireuse_client.post(
                "/controlvanne/api/tireuse/ping/",
                content_type="application/json",
                data=json.dumps({"tireuse_uuid": str(autre_tireuse.uuid)}),
                HTTP_AUTHORIZATION=f"Api-Key {cle_de_l_autre_tireuse}",
            )
            assert response.status_code == 200
        finally:
            with tenant_context(tenant):
                TireuseBec.objects.filter(pk=autre_tireuse.pk).delete()
                PointDeVente.objects.filter(name=nom_autre_tireuse).delete()
                Terminal.objects.filter(name=nom_autre_tireuse).delete()

    def test_04d_authorize_limite_par_cle(self, tireuse_client, tenant, test_tireuse):
        """Au-delà de la limite de authorize, la clé reçoit 429 (audit, point 1.6).
        Limite abaissée à 2/min pour le test ; clé neuve = compteur neuf.
        / Beyond the authorize limit the key gets 429. Limit lowered to 2/min."""
        from unittest import mock

        from controlvanne.viewsets import AuthorizeTireuseThrottle
        from fabriques_controlvanne import cle_api_de_la_tireuse

        cle_neuve = cle_api_de_la_tireuse(tenant, test_tireuse)
        codes_de_reponse = []
        with mock.patch.object(AuthorizeTireuseThrottle, "rate", "2/min"):
            for _numero_d_essai in range(3):
                response = tireuse_client.post(
                    "/controlvanne/api/tireuse/authorize/",
                    content_type="application/json",
                    data=json.dumps(
                        {"tireuse_uuid": str(test_tireuse.uuid), "uid": "ZZZZZZZZ"}
                    ),
                    HTTP_AUTHORIZATION=f"Api-Key {cle_neuve}",
                )
                codes_de_reponse.append(response.status_code)
        assert codes_de_reponse[:2] == [200, 200]
        assert codes_de_reponse[2] == 429

    def test_05_ping_avec_admin_session(self, admin_client):
        """Admin tenant connecté via session → 200.
        / Tenant admin logged in via session → 200."""
        response = admin_client.post(
            "/controlvanne/api/tireuse/ping/",
            content_type="application/json",
            data="{}",
        )
        assert response.status_code == 200


# ──────────────────────────────────────────────────────────────────────
# Tests : TireuseViewSet
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestTireuseViewSet:
    """Tests du ViewSet tireuse.
    / Tests for the tap ViewSet."""

    def test_06_ping_simple(self, tireuse_client, tireuse_headers):
        """Ping sans UUID → pong.
        / Ping without UUID → pong."""
        response = tireuse_client.post(
            "/controlvanne/api/tireuse/ping/",
            content_type="application/json",
            data="{}",
            **tireuse_headers,
        )
        data = response.json()
        assert data["status"] == "pong"
        assert data["message"] == "Server online"

    def test_07_ping_avec_uuid(self, tireuse_client, tireuse_headers, test_tireuse):
        """Ping avec UUID → config de la tireuse.
        / Ping with UUID → tap config."""
        response = tireuse_client.post(
            "/controlvanne/api/tireuse/ping/",
            content_type="application/json",
            data=json.dumps({"tireuse_uuid": str(test_tireuse.uuid)}),
            **tireuse_headers,
        )
        data = response.json()
        assert data["status"] == "pong"
        assert data["tireuse"]["nom"] == "Test Tap Phase2"
        assert data["tireuse"]["etat"] == "EN_SERVICE"
        assert data["tireuse"]["calibration_factor"] == 6.5

    def test_07b_ping_enregistre_les_adresses_du_pi(
        self, tenant, tireuse_client, tireuse_headers, test_tireuse
    ):
        """
        Le ping range sur la tireuse l'adresse locale envoyée par le Pi, et
        l'adresse publique vue par le serveur. L'adresse publique est la
        dernière de X-Forwarded-For (ajoutée par nginx, NUM_PROXIES = 1).
        / Ping stores the Pi's local address and the public address seen by the server.
        """
        response = tireuse_client.post(
            "/controlvanne/api/tireuse/ping/",
            content_type="application/json",
            data=json.dumps(
                {"tireuse_uuid": str(test_tireuse.uuid), "ip_locale": "192.168.1.42"}
            ),
            HTTP_X_FORWARDED_FOR="198.51.100.1, 203.0.113.7",
            **tireuse_headers,
        )
        assert response.status_code == 200

        with schema_context(tenant.schema_name):
            from controlvanne.models import TireuseBec

            tireuse = TireuseBec.objects.get(pk=test_tireuse.pk)
            assert tireuse.ip_locale == "192.168.1.42"
            assert tireuse.ip_publique == "203.0.113.7"
            assert tireuse.dernier_ping is not None

    def test_07c_ping_sans_ip_locale_d_un_ancien_pi(
        self, tenant, tireuse_client, tireuse_headers, test_tireuse
    ):
        """
        Un Pi pas encore mis à jour n'envoie pas son adresse locale : le ping
        répond quand même, et l'adresse locale reste vide.
        / An old Pi sends no local address: ping still answers, local address empty.
        """
        response = tireuse_client.post(
            "/controlvanne/api/tireuse/ping/",
            content_type="application/json",
            data=json.dumps({"tireuse_uuid": str(test_tireuse.uuid)}),
            **tireuse_headers,
        )
        assert response.status_code == 200
        assert response.json()["status"] == "pong"

        with schema_context(tenant.schema_name):
            from controlvanne.models import TireuseBec

            assert TireuseBec.objects.get(pk=test_tireuse.pk).ip_locale is None

    def test_08_ping_uuid_inexistant(self, tireuse_client, tireuse_headers):
        """Ping avec UUID invalide → 404.
        / Ping with invalid UUID → 404."""
        response = tireuse_client.post(
            "/controlvanne/api/tireuse/ping/",
            content_type="application/json",
            data=json.dumps({"tireuse_uuid": str(uuid.uuid4())}),
            **tireuse_headers,
        )
        assert response.status_code == 404

    def test_09_authorize_carte_inconnue(
        self, tireuse_client, tireuse_headers, test_tireuse
    ):
        """Authorize avec UID inconnu → non autorisé.
        / Authorize with unknown UID → not authorized."""
        response = tireuse_client.post(
            "/controlvanne/api/tireuse/authorize/",
            content_type="application/json",
            data=json.dumps(
                {
                    "tireuse_uuid": str(test_tireuse.uuid),
                    "uid": "XXXXXXXX",
                }
            ),
            **tireuse_headers,
        )
        data = response.json()
        assert data["authorized"] is False
        assert "Unknown card" in data["message"]

    def test_10_authorize_carte_valide(
        self, tireuse_client, tireuse_headers, test_tireuse, test_carte
    ):
        """Authorize avec carte valide → autorisé + session créée.
        / Authorize with valid card → authorized + session created."""
        response = tireuse_client.post(
            "/controlvanne/api/tireuse/authorize/",
            content_type="application/json",
            data=json.dumps(
                {
                    "tireuse_uuid": str(test_tireuse.uuid),
                    "uid": test_carte.tag_id,
                }
            ),
            **tireuse_headers,
        )
        data = response.json()
        assert data["authorized"] is True
        assert "session_id" in data

    def test_11_event_pour_end(
        self, tireuse_client, tireuse_headers, test_tireuse, test_carte, tenant
    ):
        """Event pour_end → session fermée.
        / Event pour_end → session closed."""
        # D'abord autoriser pour créer une session ouverte
        # / First authorize to create an open session
        tireuse_client.post(
            "/controlvanne/api/tireuse/authorize/",
            content_type="application/json",
            data=json.dumps(
                {
                    "tireuse_uuid": str(test_tireuse.uuid),
                    "uid": test_carte.tag_id,
                }
            ),
            **tireuse_headers,
        )

        # Envoyer pour_end / Send pour_end
        response = tireuse_client.post(
            "/controlvanne/api/tireuse/event/",
            content_type="application/json",
            data=json.dumps(
                {
                    "tireuse_uuid": str(test_tireuse.uuid),
                    "uid": test_carte.tag_id,
                    "event_type": "pour_end",
                    "volume_ml": "250.00",
                }
            ),
            **tireuse_headers,
        )
        data = response.json()
        assert data["status"] == "ok"
        assert data["event_type"] == "pour_end"

        # Vérifier que la session est fermée / Check session is closed
        with schema_context(tenant.schema_name):
            from controlvanne.models import RfidSession

            session = (
                RfidSession.objects.filter(
                    tireuse_bec=test_tireuse, uid=test_carte.tag_id
                )
                .order_by("-started_at")
                .first()
            )
            assert session.ended_at is not None
            assert session.volume_delta_ml == Decimal("250.00")

    def test_11b_card_removed_sans_pour_end_facture_le_dernier_volume(
        self, tireuse_client, tireuse_headers, test_tireuse, test_carte, tenant
    ):
        """card_removed à 0 ml, sans pour_end avant : le dernier volume reçu est facturé.
        / card_removed at 0 ml with no pour_end before: the last received volume is billed.

        Le Pi envoie toujours card_removed avec un volume de 0. Si son pour_end s'est
        perdu en chemin (4G coupée, délai dépassé), c'est card_removed qui clôt la
        session. Le serveur doit alors facturer le dernier volume reçu par pour_update.
        / The Pi always sends card_removed with 0 ml. If its pour_end got lost,
        card_removed closes the session: the last pour_update volume must be billed.
        """
        # 1. Badge : ouvre une session / Badge: opens a session
        tireuse_client.post(
            "/controlvanne/api/tireuse/authorize/",
            content_type="application/json",
            data=json.dumps(
                {
                    "tireuse_uuid": str(test_tireuse.uuid),
                    "uid": test_carte.tag_id,
                }
            ),
            **tireuse_headers,
        )

        # 2. Le Pi signale 200 ml servis / The Pi reports 200 ml served
        tireuse_client.post(
            "/controlvanne/api/tireuse/event/",
            content_type="application/json",
            data=json.dumps(
                {
                    "tireuse_uuid": str(test_tireuse.uuid),
                    "uid": test_carte.tag_id,
                    "event_type": "pour_update",
                    "volume_ml": "200.00",
                }
            ),
            **tireuse_headers,
        )

        # 3. Le pour_end est perdu. Le retrait arrive seul, à 0 ml.
        # / The pour_end is lost. The removal arrives alone, at 0 ml.
        response = tireuse_client.post(
            "/controlvanne/api/tireuse/event/",
            content_type="application/json",
            data=json.dumps(
                {
                    "tireuse_uuid": str(test_tireuse.uuid),
                    "uid": test_carte.tag_id,
                    "event_type": "card_removed",
                    "volume_ml": "0.00",
                }
            ),
            **tireuse_headers,
        )
        data = response.json()
        assert data["status"] == "ok"

        # 200 ml à 5 €/L = 100 centimes / 200 ml at 5 €/L = 100 cents
        assert data["montant_centimes"] == 100

        with schema_context(tenant.schema_name):
            from controlvanne.models import RfidSession

            session = (
                RfidSession.objects.filter(
                    tireuse_bec=test_tireuse, uid=test_carte.tag_id
                )
                .order_by("-started_at")
                .first()
            )
            assert session.ended_at is not None
            assert session.volume_delta_ml == Decimal("200.00")

    def test_10b_authorize_renvoie_le_facteur_de_calibration(
        self, tireuse_client, tireuse_headers, test_tireuse, test_carte
    ):
        """Authorize renvoie le facteur de calibration du débitmètre.
        / Authorize returns the flow meter calibration factor.

        Le Pi applique ce facteur à chaque badge. Une calibration faite dans
        l'admin compte donc dès le client suivant.
        / The Pi applies this factor on every badge: a new calibration counts
        from the next customer.
        """
        response = tireuse_client.post(
            "/controlvanne/api/tireuse/authorize/",
            content_type="application/json",
            data=json.dumps(
                {
                    "tireuse_uuid": str(test_tireuse.uuid),
                    "uid": test_carte.tag_id,
                }
            ),
            **tireuse_headers,
        )
        data = response.json()
        assert data["authorized"] is True
        assert data["calibration_factor"] == test_tireuse.flow_calibration_factor


# ──────────────────────────────────────────────────────────────────────
# Tests : AuthKioskView
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestAuthKiosk:
    """Tests de l'auth kiosk (POST token → session cookie).
    / Tests for kiosk auth (POST token → session cookie)."""

    def test_12b_route_kiosk_token_supprimee(self, tireuse_client):
        """L'ancienne route /controlvanne/kiosk-token/<token>/ n'existe plus (404).
        Le Pi passe le jeton à la page du kiosk (?kiosk_token=). Audit, point 1.3.
        / The old kiosk-token route no longer exists (404)."""
        response = tireuse_client.get(
            "/controlvanne/kiosk-token/nimporte-quoi/?next=https://evil.example"
        )
        assert response.status_code == 404

    def test_12_auth_kiosk_sans_auth(self, tireuse_client):
        """Auth kiosk sans clé → 403.
        / Auth kiosk without key → 403."""
        response = tireuse_client.post(
            "/controlvanne/auth-kiosk/",
            content_type="application/json",
            data="{}",
        )
        assert response.status_code == 403

    def test_13_auth_kiosk_avec_cle(self, tireuse_client, tireuse_headers):
        """Auth kiosk avec clé → 200 + session_key.
        / Auth kiosk with key → 200 + session_key."""
        response = tireuse_client.post(
            "/controlvanne/auth-kiosk/",
            content_type="application/json",
            data="{}",
            **tireuse_headers,
        )
        data = response.json()
        assert response.status_code == 200
        assert data["status"] == "ok"
        assert "session_key" in data
        assert len(data["session_key"]) > 0


# ──────────────────────────────────────────────────────────────────────
# Tests : Vue kiosk
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestKioskView:
    """Tests de la vue kiosk (GET /controlvanne/kiosk/<uuid>/).
    / Tests for the kiosk view."""

    def test_14_kiosk_sans_auth(self, tireuse_client, test_tireuse):
        """Kiosk sans session → 403.
        / Kiosk without session → 403."""
        response = tireuse_client.get(
            f"/controlvanne/kiosk/{test_tireuse.uuid}/",
        )
        assert response.status_code == 403

    def test_15_kiosk_avec_admin_session(self, admin_client, test_tireuse):
        """Kiosk avec admin session → 200.
        / Kiosk with admin session → 200."""
        response = admin_client.get(
            f"/controlvanne/kiosk/{test_tireuse.uuid}/",
        )
        assert response.status_code == 200
        content = response.content.decode()
        assert 'data-testid="kiosk-cards-grid"' in content

    def test_15_bis_kiosk_contient_la_licorne_du_service_offert(
        self, admin_client, test_tireuse
    ):
        """La page d'une tireuse contient la licorne du service offert, cachée
        aux lecteurs d'écran (décorative). Le CSS ne la montre qu'en mode OFFERT.
        / The tap page holds the free-service unicorn, hidden from screen readers."""
        response = admin_client.get(
            f"/controlvanne/kiosk/{test_tireuse.uuid}/",
        )
        content = response.content.decode()
        assert 'data-testid="tireuse-licorne-offert"' in content
        assert 'class="licorne-offert" aria-hidden="true"' in content

    def test_16_kiosk_uuid_inexistant(self, admin_client):
        """Kiosk avec UUID inexistant → 404.
        / Kiosk with nonexistent UUID → 404."""
        import uuid as uuid_module

        response = admin_client.get(
            f"/controlvanne/kiosk/{uuid_module.uuid4()}/",
        )
        assert response.status_code == 404

    def test_17_kiosk_avec_session_auth_kiosk(
        self, tireuse_client, tireuse_headers, test_tireuse
    ):
        """Auth kiosk puis kiosk → 200.
        / Auth kiosk then kiosk → 200."""
        # D'abord auth-kiosk pour obtenir le cookie
        # / First auth-kiosk to get the cookie
        tireuse_client.post(
            "/controlvanne/auth-kiosk/",
            content_type="application/json",
            data="{}",
            **tireuse_headers,
        )
        # Puis kiosk (meme client = meme cookie)
        # / Then kiosk (same client = same cookie)
        response = tireuse_client.get(
            f"/controlvanne/kiosk/{test_tireuse.uuid}/",
        )
        assert response.status_code == 200
