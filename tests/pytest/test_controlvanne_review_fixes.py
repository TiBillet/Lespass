"""
Tests de garde issus de la review critique du 2026-07-06 (CHANTIER-03).
/ Guard tests from the 2026-07-06 critical review (CHANTIER-03).

Réf : TECH_DOC/SESSIONS/CONTROLVANNE/REVIEW-2026-07-06-tour-critique.md
- C1 : double facturation sur pour_end concurrents (verrou session manquant)
- C3 : 500 au lieu d'un refus propre sur carte sans wallet résoluble
- I2 : swap de fût sans Stock inventaire → reservoir_ml périmé
- I3 : volume_ml négatif accepté par EventSerializer
- I4 : dernier_volume_ml pas mis à jour à la fermeture de session
"""
import json
import threading
import uuid
from decimal import Decimal
from unittest import mock

import pytest
from django.test import Client as DjangoClient
from django_tenants.utils import schema_context


# ─────────────────────────────────────────────────────────────────────
# Fixtures locales (pattern de test_controlvanne_billing, noms distincts
# pour ne pas entrer en collision sur la DB dev partagée)
# / Local fixtures (same pattern as test_controlvanne_billing, distinct
# names to avoid collisions on the shared dev DB)
# ─────────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def rf_api_key(tenant, rf_tireuse):
    """Clé API du terminal de rf_tireuse (appairé comme par discovery).
    Une clé doit appartenir au terminal de la tireuse visée (audit, point 1.4).
    / API key of rf_tireuse's terminal (paired like discovery does)."""
    from fabriques_controlvanne import cle_api_de_la_tireuse

    return cle_api_de_la_tireuse(tenant, rf_tireuse)


@pytest.fixture(scope="module")
def rf_asset_tlf(tenant):
    """
    L'asset TLF que la cascade de la tireuse débite : il est choisi par la MÊME requête
    que `controlvanne.billing.obtenir_contexte_cashless` (`obtenir_assets_accessibles`,
    puis le premier de la catégorie). La carte est créditée sur cet asset-là, quel que
    soit l'état des monnaies de `tenant` sur la base de dev (monnaies archivées, monnaies
    laissées par d'autres tests).
    / The TLF asset the tap cascade debits, picked by the same query as the cascade.
    """
    with schema_context(tenant.schema_name):
        from fedow_core.models import Asset
        from fedow_core.services import AssetService
        from AuthBillet.models import Wallet

        wallet_lieu, _ = Wallet.objects.get_or_create(
            origin=tenant,
            name=f"Wallet du lieu {tenant.schema_name}",
        )
        asset = (
            AssetService.obtenir_assets_accessibles(tenant)
            .filter(category=Asset.TLF)
            .first()
        )
        if asset is None:
            asset = Asset.objects.create(
                name="TLF review fixes",
                currency_code="RFX",
                category=Asset.TLF,
                tenant_origin=tenant,
                wallet_origin=wallet_lieu,
            )
        return asset


@pytest.fixture
def rf_carte_avec_solde(tenant, rf_asset_tlf):
    """CarteCashless avec wallet éphémère et 10.00 EUR de solde TLF.
    / CarteCashless with ephemeral wallet and 10.00 EUR TLF balance."""
    with schema_context(tenant.schema_name):
        from QrcodeCashless.models import CarteCashless
        from AuthBillet.models import Wallet
        from fedow_core.models import Token

        tag_id = uuid.uuid4().hex[:8].upper()
        wallet_client = Wallet.objects.create(
            origin=tenant,
            name=f"Wallet review fixes {tag_id}",
        )
        carte = CarteCashless.objects.create(
            tag_id=tag_id,
            number=uuid.uuid4().hex[:8].upper(),
            wallet_ephemere=wallet_client,
        )
        Token.objects.create(wallet=wallet_client, asset=rf_asset_tlf, value=1000)
        return carte


@pytest.fixture
def rf_carte_sans_wallet(tenant):
    """CarteCashless SANS user et SANS wallet éphémère (carte vierge).
    / CarteCashless WITHOUT user and WITHOUT ephemeral wallet (blank card)."""
    with schema_context(tenant.schema_name):
        from QrcodeCashless.models import CarteCashless

        return CarteCashless.objects.create(
            tag_id=uuid.uuid4().hex[:8].upper(),
            number=uuid.uuid4().hex[:8].upper(),
        )


@pytest.fixture(scope="module")
def rf_tireuse(tenant):
    """TireuseBec avec fût à 5 EUR/L et réservoir suivi (non illimité).
    / TireuseBec with a 5 EUR/L keg and tracked reservoir (not unlimited)."""
    with schema_context(tenant.schema_name):
        from controlvanne.models import RfidSession, TireuseBec
        from BaseBillet.models import Product, Price
        from django.utils import timezone
        from laboutik.models import PointDeVente
        from fabriques_vente import categorie_de_caisse_de_test

        # On ne supprime JAMAIS la tireuse, son point de vente ni son terminal : une vente
        # enregistrée (le test C1 facture un vrai tirage, sans rollback) protège le point
        # de vente contre la suppression (PROTECT). On les réutilise s'ils existent.
        # / NEVER delete the tap, its POS or its terminal: a recorded sale (test C1 bills a
        # real pour, without rollback) protects the POS from deletion (PROTECT).
        # They are reused when they exist.

        produit_fut, _ = Product.objects.get_or_create(
            name="Fut review fixes",
            categorie_article="U",
            defaults={"publish": True},
        )
        # Le fût est vendu pour de vrai (test C1, sans rollback) : il a un compte, sinon
        # la vraie journée du lieu ne s'exporte plus (FEC, Dolibarr).
        # / The keg is really sold (no rollback): it needs an account.
        if produit_fut.categorie_pos_id is None:
            produit_fut.categorie_pos = categorie_de_caisse_de_test()
            produit_fut.save(update_fields=["categorie_pos"])
        if not produit_fut.prices.filter(poids_mesure=True).exists():
            Price.objects.create(
                product=produit_fut,
                name="Litre",
                prix=Decimal("5.00"),
                poids_mesure=True,
            )

        etat_attendu = {
            "etat": "EN_SERVICE",
            "fut_actif": produit_fut,
            "reservoir_illimite": True,
            "reservoir_ml": Decimal("30000.00"),
        }
        tireuse = TireuseBec.objects.filter(nom_tireuse="Tireuse review fixes").first()
        if tireuse is None:
            tireuse = TireuseBec.objects.create(
                nom_tireuse="Tireuse review fixes", **etat_attendu
            )
        else:
            # Tireuse d'un lancement précédent : on remet l'état attendu par les tests
            # et on ferme les sessions restées ouvertes.
            # / Tap from a previous run: restore the state the tests expect and close
            # the sessions left open.
            TireuseBec.objects.filter(pk=tireuse.pk).update(**etat_attendu)
            RfidSession.objects.filter(
                tireuse_bec=tireuse, ended_at__isnull=True
            ).update(ended_at=timezone.now())
            tireuse.refresh_from_db()
        if tireuse.point_de_vente:
            PointDeVente.objects.filter(pk=tireuse.point_de_vente_id).update(
                hidden=True
            )
        return tireuse


def _ouvrir_session(tenant, tireuse, carte):
    """Crée une RfidSession ouverte et autorisée (comme après un authorize).
    / Creates an open, authorized RfidSession (as after an authorize call)."""
    with schema_context(tenant.schema_name):
        from controlvanne.models import RfidSession

        return RfidSession.objects.create(
            tireuse_bec=tireuse,
            uid=carte.tag_id,
            carte=carte,
            authorized=True,
            allowed_ml_session=Decimal("2000.00"),
        )


# ─────────────────────────────────────────────────────────────────────
# C1 — Double facturation sur pour_end concurrents
# ─────────────────────────────────────────────────────────────────────


class TestC1DoubleFacturationConcurrente:
    def test_deux_pour_end_concurrents_facturent_une_seule_fois(
        self, tenant, rf_api_key, rf_tireuse, rf_carte_avec_solde
    ):
        """Deux pour_end simultanés (retry réseau du Pi) sur la même session :
        UNE seule facturation doit passer, l'autre doit être ignorée proprement.
        / Two simultaneous pour_end (Pi network retry) on the same session:
        exactly ONE billing must happen, the other must be cleanly ignored."""
        session = _ouvrir_session(tenant, rf_tireuse, rf_carte_avec_solde)

        with schema_context(tenant.schema_name):
            from BaseBillet.models import LigneArticle

            # La ligne ne porte pas la carte : elle est sur la vente et ses
            # règlements (Q-H2). On retrouve la ligne par sa vente.
            # / The line no longer carries the card: found through its sale.
            lignes_avant = LigneArticle.objects.filter(
                vente__carte=rf_carte_avec_solde
            ).count()

        # Barrier : les 2 threads envoient leur POST exactement en même temps
        # / Barrier: both threads send their POST at the exact same time
        barriere = threading.Barrier(2)
        reponses = []
        erreurs = []

        def envoyer_pour_end():
            # Chaque thread a son propre client et sa propre connexion DB
            # / Each thread gets its own client and DB connection
            from django.db import connections

            try:
                client_http = DjangoClient(HTTP_HOST="lespass.tibillet.localhost")
                barriere.wait(timeout=10)
                reponse = client_http.post(
                    "/controlvanne/api/tireuse/event/",
                    data=json.dumps(
                        {
                            "tireuse_uuid": str(rf_tireuse.uuid),
                            "uid": rf_carte_avec_solde.tag_id,
                            "event_type": "pour_end",
                            "volume_ml": "250.00",
                        }
                    ),
                    content_type="application/json",
                    HTTP_AUTHORIZATION=f"Api-Key {rf_api_key}",
                )
                reponses.append(reponse.status_code)
            except Exception as erreur:
                erreurs.append(erreur)
            finally:
                connections.close_all()

        thread_a = threading.Thread(target=envoyer_pour_end)
        thread_b = threading.Thread(target=envoyer_pour_end)
        thread_a.start()
        thread_b.start()
        thread_a.join(timeout=30)
        thread_b.join(timeout=30)

        assert not erreurs, f"Erreurs dans les threads : {erreurs}"
        # Les deux appels doivent aboutir sans 500 (le concurrent est ignoré,
        # pas planté) / Both calls must succeed without a 500 (the concurrent
        # one is ignored, not crashed)
        assert all(code == 200 for code in reponses), f"Codes HTTP : {reponses}"

        with schema_context(tenant.schema_name):
            from BaseBillet.models import LigneArticle

            lignes_apres = LigneArticle.objects.filter(
                vente__carte=rf_carte_avec_solde
            ).count()

        nombre_facturations = lignes_apres - lignes_avant
        assert nombre_facturations == 1, (
            f"{nombre_facturations} facturations pour UN tirage "
            f"(double débit client !) — session {session.pk}"
        )


# ─────────────────────────────────────────────────────────────────────
# C3 — Carte sans wallet résoluble : refus propre, pas d'exception
# ─────────────────────────────────────────────────────────────────────


class TestC3CarteSansWallet:
    def test_contexte_cashless_carte_vierge_retourne_none(
        self, tenant, rf_carte_sans_wallet, rf_asset_tlf
    ):
        """Carte sans user ni wallet éphémère, inconnue du Fedow legacy :
        obtenir_contexte_cashless doit retourner None (refus propre),
        PAS lever une Exception (qui devenait un 500 au POS tireuse).
        / Blank card unknown to legacy Fedow: obtenir_contexte_cashless must
        return None (clean refusal), NOT raise (which became a 500)."""
        with schema_context(tenant.schema_name):
            from controlvanne.billing import obtenir_contexte_cashless

            # Simule un Fedow legacy qui ne connaît pas la carte (ou can_fedow
            # False) / Simulates a legacy Fedow that doesn't know the card
            with mock.patch(
                "laboutik.views.obtenir_wallet_carte_depuis_fedow",
                return_value=None,
            ):
                contexte = obtenir_contexte_cashless(rf_carte_sans_wallet)

            assert contexte is None


# ─────────────────────────────────────────────────────────────────────
# I2 — Swap de fût sans Stock : le réservoir ne doit pas rester périmé
# ─────────────────────────────────────────────────────────────────────


class TestI2SwapFutSansStock:
    def test_swap_fut_sans_stock_remet_le_reservoir_a_zero(self, tenant):
        """Changer le fût actif vers un produit SANS Stock inventaire :
        reservoir_ml doit être remis à 0 (pas d'info = pas de réserve connue),
        pas conserver la valeur de l'ancien fût.
        / Swapping to a keg WITHOUT inventory Stock: reservoir_ml must reset
        to 0 (no info = no known reserve), not keep the old keg's value."""
        with schema_context(tenant.schema_name):
            from controlvanne.models import TireuseBec
            from BaseBillet.models import Product
            from laboutik.models import PointDeVente, Terminal

            TireuseBec.objects.filter(nom_tireuse="Tireuse swap fut test").delete()
            PointDeVente.objects.filter(name="Tireuse swap fut test").delete()
            # Le Terminal auto-cree porte la meme contrainte unique sur "name"
            # et survit a la suppression de la TireuseBec (cf. meme nettoyage
            # dans test_controlvanne_billing).
            # / The auto-created Terminal is unique on "name" too and survives.
            Terminal.objects.filter(name="Tireuse swap fut test").delete()

            fut_a, _ = Product.objects.get_or_create(
                name="Fut swap A", categorie_article="U", defaults={"publish": True}
            )
            fut_b_sans_stock, _ = Product.objects.get_or_create(
                name="Fut swap B sans stock",
                categorie_article="U",
                defaults={"publish": True},
            )

            tireuse = TireuseBec.objects.create(
                nom_tireuse="Tireuse swap fut test",
                etat="EN_SERVICE",
                fut_actif=fut_a,
                reservoir_illimite=False,
                reservoir_ml=Decimal("150.00"),
            )
            if tireuse.point_de_vente:
                PointDeVente.objects.filter(pk=tireuse.point_de_vente_id).update(
                    hidden=True
                )

            # Swap vers un fût neuf qui n'a pas d'enregistrement Stock
            # / Swap to a fresh keg that has no Stock record
            tireuse.fut_actif = fut_b_sans_stock
            tireuse.save()
            tireuse.refresh_from_db()

            assert tireuse.reservoir_ml == Decimal("0.00"), (
                f"reservoir_ml={tireuse.reservoir_ml} : la valeur de l'ancien "
                f"fût a été conservée sur le nouveau fût"
            )


# ─────────────────────────────────────────────────────────────────────
# I3 — volume_ml négatif refusé par le serializer
# ─────────────────────────────────────────────────────────────────────


class TestI3VolumeNegatif:
    def test_volume_negatif_rejete(self):
        """Un Pi défaillant qui envoie volume_ml négatif doit être rejeté
        à la validation, pas propagé jusqu'au kiosk (« -100 cl »).
        / A faulty Pi sending negative volume_ml must be rejected at
        validation, not propagated to the kiosk ("-100 cl")."""
        from controlvanne.serializers import EventSerializer

        serializer = EventSerializer(
            data={
                "tireuse_uuid": str(uuid.uuid4()),
                "uid": "A1B2C3D4",
                "event_type": "pour_update",
                "volume_ml": "-100.00",
            }
        )
        assert not serializer.is_valid()
        assert "volume_ml" in serializer.errors


# ─────────────────────────────────────────────────────────────────────
# I4 — dernier_volume_ml mis à jour à la fermeture
# ─────────────────────────────────────────────────────────────────────


class TestI4DernierVolumeALaFermeture:
    def test_close_with_volume_met_a_jour_dernier_volume(
        self, tenant, rf_tireuse, rf_carte_avec_solde
    ):
        """Un tirage court sans pour_update : le volume affiché au kiosk
        (dernier_volume_ml) doit refléter le volume final, pas rester à 0.
        / A short pour without any pour_update: the kiosk-displayed volume
        (dernier_volume_ml) must reflect the final volume, not stay at 0."""
        session = _ouvrir_session(tenant, rf_tireuse, rf_carte_avec_solde)

        with schema_context(tenant.schema_name):
            session.close_with_volume(250.0)
            session.refresh_from_db()

            assert session.dernier_volume_ml == Decimal("250.00"), (
                f"dernier_volume_ml={session.dernier_volume_ml} : le kiosk "
                f"affichera 0 cl pour un tirage de 250 ml"
            )


# ─────────────────────────────────────────────────────────────────────
# pour_update en retard : ne réécrit pas une session déjà close
# / Late pour_update: does not rewrite an already closed session
# ─────────────────────────────────────────────────────────────────────


class TestPourUpdateEnRetard:
    def test_pour_update_traite_apres_la_cloture_ne_touche_pas_la_session(
        self, tenant, rf_api_key, rf_tireuse, rf_carte_avec_solde
    ):
        """
        Course réelle : le Pi abandonne un pour_update au bout de 1 s, le serveur le
        lit encore ouvert, puis pour_end clôt la session (250 ml) avant l'écriture.
        Le pour_update (100 ml) ne doit ni réécrire les volumes, ni pousser l'écran.
        / Late pour_update read the session open, pour_end closed it meanwhile.

        La course est rendue certaine : la lecture de la session par la vue est
        enveloppée, et la session est close juste après cette lecture.
        / The race is made certain: the session is closed right after the view reads it.
        """
        from django.db.models.query import QuerySet
        from django.utils import timezone

        session = _ouvrir_session(tenant, rf_tireuse, rf_carte_avec_solde)
        first_d_origine = QuerySet.first
        deja_fermee = {"oui": False}

        def first_puis_cloture_concurrente(queryset):
            resultat = first_d_origine(queryset)
            lecture_de_notre_session = (
                getattr(resultat, "pk", None) == session.pk
                and resultat.ended_at is None
            )
            if lecture_de_notre_session and not deja_fermee["oui"]:
                deja_fermee["oui"] = True
                type(resultat).objects.filter(pk=session.pk).update(
                    ended_at=timezone.now(),
                    volume_end_ml=Decimal("250.00"),
                    volume_delta_ml=Decimal("250.00"),
                    dernier_volume_ml=Decimal("250.00"),
                )
            return resultat

        client_http = DjangoClient(HTTP_HOST="lespass.tibillet.localhost")
        with mock.patch.object(QuerySet, "first", first_puis_cloture_concurrente), \
                mock.patch("controlvanne.viewsets._push_ws_kiosk", return_value=0.0) as envoi_a_l_ecran:
            reponse = client_http.post(
                "/controlvanne/api/tireuse/event/",
                data=json.dumps(
                    {
                        "tireuse_uuid": str(rf_tireuse.uuid),
                        "uid": rf_carte_avec_solde.tag_id,
                        "event_type": "pour_update",
                        "volume_ml": "100.00",
                    }
                ),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Api-Key {rf_api_key}",
            )

        assert deja_fermee["oui"], "la vue n'a pas lu la session : course non jouée"
        assert reponse.status_code == 200
        envoi_a_l_ecran.assert_not_called()
        with schema_context(tenant.schema_name):
            session.refresh_from_db()
        assert session.volume_delta_ml == Decimal("250.00")
        assert session.volume_end_ml == Decimal("250.00")
        assert session.dernier_volume_ml == Decimal("250.00")
