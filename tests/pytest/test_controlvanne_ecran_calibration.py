"""
Tests de l'écran kiosk (couleur d'accent, états vides, rechargement).
/ Tests for the kiosk screen (accent color, empty states, reload).

LOCALISATION : tests/pytest/test_controlvanne_ecran_calibration.py

Couvre les corrections des lots 3 et 4 de l'audit du 2026-09-26 :
- rendu du kiosk : couleur d'accent du fût, écran « Aucun fût branché » ;
- palette des couleurs de fût : exactement la palette « Létireuz » ;
- FutProductForm : couleur hors format refusée ;
- rechargement des kiosks quand le fût change.
L'étalonnage du débitmètre est testé dans test_controlvanne_carte_gerant.py.
/ Calibration is tested in test_controlvanne_carte_gerant.py.
"""

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.template.loader import render_to_string
from django_tenants.utils import tenant_context


# ─────────────────────────────────────────────────────────────────────
# Rendu du kiosk / Kiosk rendering
# ─────────────────────────────────────────────────────────────────────


# Palette « Létireuz » : design tokens --color-tireuse-{teinte}, dans l'ordre.
# / "Létireuz" palette: --color-tireuse-{hue} design tokens, in order.
PALETTE_LETIREUZ = [
    "#0f96f0",  # blue
    "#009eb3",  # teal
    "#884dff",  # violet
    "#00a84c",  # green
    "#ff589f",  # pink
    "#a89500",  # olive
    "#9d6401",  # brown
    "#fa6000",  # orange
    "#fd2629",  # red
    "#2ca300",  # lime
    "#5757ff",  # indigo
]


class TestPaletteDesFuts:
    """
    L'admin propose exactement la palette « Létireuz », sans variante inventée.
    / The admin offers exactly the "Létireuz" palette, no invented variant.
    """

    def test_01_les_couleurs_proposees_sont_la_palette_letireuz(self):
        """Les 11 couleurs, dans l'ordre du nuancier. / The 11 colors, in order."""
        from Administration.admin.products import COULEURS_ACCENT

        codes_des_couleurs_proposees = []
        for code_couleur, _nom_couleur in COULEURS_ACCENT:
            codes_des_couleurs_proposees.append(code_couleur)

        assert codes_des_couleurs_proposees == PALETTE_LETIREUZ

    def test_02_chaque_code_est_en_minuscules(self):
        """Le widget compare la couleur du fût en minuscules : la liste doit l'être aussi."""
        from Administration.admin.products import COULEURS_ACCENT

        for code_couleur, nom_couleur in COULEURS_ACCENT:
            assert code_couleur == code_couleur.lower(), nom_couleur


class _TagsFictifs:
    """Imite fut_actif.tag (un gestionnaire avec .all()). / Mimics fut_actif.tag."""

    def __init__(self, noms):
        self.noms = noms

    def all(self):
        return [SimpleNamespace(name=nom) for nom in self.noms]


def _tireuse_fictive(couleur="#8b5cf6", avec_fut=True):
    """
    Tireuse en mémoire, sans base de données, pour tester le rendu des templates.
    / In-memory tap, no database, to test template rendering.
    """
    fut = None
    prix_litre = Decimal("0")
    if avec_fut:
        fut = SimpleNamespace(
            name="Ramberte",
            couleur_fond_pos=couleur,
            tag=_TagsFictifs(["Blanche", "4,4°"]),
            long_description="<p>Fraîche.</p>",
            short_description="Brasserie de la Loire",
            img=None,
        )
        prix_litre = Decimal("15.00")
    return SimpleNamespace(
        uuid=uuid.uuid4(),
        nom_tireuse="Tireuse test rendu",
        etat="EN_SERVICE",
        etalonnage_demande_ml=None,
        etalonnage_demande_le=None,
        flow_calibration_factor=6.5,
        fut_actif=fut,
        liquid_label="Ramberte" if avec_fut else "Liquide",
        prix_litre=prix_litre,
        prix_verre_25cl=prix_litre * Decimal("0.25"),
        reservoir_ml=Decimal("10000"),
        reservoir_max_ml=20000.0,
        reservoir_illimite=False,
    )


class TestRenduKiosk:
    """Le template pose les bonnes variables et gère l'absence de fût."""

    def test_05_detail_pose_la_couleur_du_fut(self):
        """Avec une couleur de fût, le <head> pose --tireuse-accent (texte toujours blanc)."""
        tireuse = _tireuse_fictive(couleur="#884dff")
        html = render_to_string(
            "controlvanne/kiosk_detail.html",
            {"tireuse": tireuse, "config": None, "slug_focus": str(tireuse.uuid)},
        )
        assert "--tireuse-accent: #884dff;" in html
        assert "--tireuse-accent-ink" not in html

    def test_06_veille_sans_fut_affiche_aucun_fut(self):
        """Sans fût actif : écran « Aucun fût branché », pas d'invitation à badger."""
        tireuse = _tireuse_fictive(avec_fut=False)
        html = render_to_string(
            "controlvanne/kiosk_detail.html",
            {"tireuse": tireuse, "config": None, "slug_focus": str(tireuse.uuid)},
        )
        assert 'data-testid="tireuse-sans-fut"' in html
        assert "present-hint" not in html

    def test_07_chaque_vignette_porte_l_accent_de_son_fut(self):
        """Dans la liste, chaque vignette pose l'accent de son propre fût."""
        from controlvanne.controles_tireuse_views import contexte_du_panneau

        tireuse_violette = _tireuse_fictive(couleur="#884dff")
        tireuse_verte = _tireuse_fictive(couleur="#228747")
        html = render_to_string(
            "controlvanne/kiosk_list.html",
            {
                "tireuses_et_panneaux": [
                    {"bec": tireuse_violette, "panneau": contexte_du_panneau(tireuse_violette)},
                    {"bec": tireuse_verte, "panneau": contexte_du_panneau(tireuse_verte)},
                ],
                "config": None,
            },
        )
        assert "--tireuse-accent: #884dff;" in html
        assert "--tireuse-accent: #228747;" in html


# ─────────────────────────────────────────────────────────────────────
# Formulaire des fûts / Keg form
# ─────────────────────────────────────────────────────────────────────


class TestCouleurDuFut:
    """La couleur d'accent du fût doit être un code #rrggbb."""

    def test_15_couleur_hors_format_refusee(self):
        """« rouge » est refusé ; « #8B5CF6 » est accepté et mis en minuscules."""
        from Administration.admin.products import FutProductForm

        formulaire = FutProductForm.__new__(FutProductForm)
        formulaire.cleaned_data = {"couleur_fond_pos": "rouge"}
        with pytest.raises(Exception):
            formulaire.clean_couleur_fond_pos()

        formulaire.cleaned_data = {"couleur_fond_pos": "#8B5CF6"}
        assert formulaire.clean_couleur_fond_pos() == "#8b5cf6"

        formulaire.cleaned_data = {"couleur_fond_pos": ""}
        assert formulaire.clean_couleur_fond_pos() == ""


# ─────────────────────────────────────────────────────────────────────
# Rechargement du kiosk quand le fût change / Kiosk reload on keg change
# ─────────────────────────────────────────────────────────────────────


class _CanalFictif:
    """
    Remplace le channel layer : garde les messages envoyés au lieu de les pousser.
    / Replaces the channel layer: keeps sent messages instead of pushing them.
    """

    def __init__(self):
        self.messages_envoyes = []

    async def group_send(self, groupe, message):
        self.messages_envoyes.append((groupe, message["payload"]))

    def demandes_de_rechargement(self, tireuse):
        """Groupes ayant reçu un kiosk_reload pour cette tireuse."""
        groupes = []
        for groupe, payload in self.messages_envoyes:
            if payload.get("kiosk_reload") and payload.get("tireuse_bec_uuid") == str(
                tireuse.uuid
            ):
                groupes.append(groupe)
        return groupes


NOM_TIREUSE_RECHARGEMENT = "Tireuse rechargement test"


@pytest.fixture
def tireuse_et_deux_futs(tenant):
    """
    Une tireuse avec un fût A, et un fût B prêt à être branché.
    Nettoyés après le test (base dev partagée, pas de rollback).
    / A tap with keg A, and a keg B ready to be plugged in.
    """
    with tenant_context(tenant):
        from BaseBillet.models import Product
        from controlvanne.models import TireuseBec
        from laboutik.models import PointDeVente, Terminal

        TireuseBec.objects.filter(nom_tireuse=NOM_TIREUSE_RECHARGEMENT).delete()
        PointDeVente.objects.filter(name=NOM_TIREUSE_RECHARGEMENT).delete()
        Terminal.objects.filter(name=NOM_TIREUSE_RECHARGEMENT).delete()
        Product.objects.filter(
            name__in=["Fût rechargement A", "Fût rechargement B"]
        ).delete()

        fut_a = Product.objects.create(
            name="Fût rechargement A", categorie_article=Product.FUT
        )
        fut_b = Product.objects.create(
            name="Fût rechargement B", categorie_article=Product.FUT
        )
        tireuse = TireuseBec.objects.create(
            nom_tireuse=NOM_TIREUSE_RECHARGEMENT, fut_actif=fut_a
        )

    yield SimpleNamespace(tireuse=tireuse, fut_a=fut_a, fut_b=fut_b)

    with tenant_context(tenant):
        TireuseBec.objects.filter(pk=tireuse.pk).delete()
        PointDeVente.objects.filter(name=NOM_TIREUSE_RECHARGEMENT).delete()
        Terminal.objects.filter(name=NOM_TIREUSE_RECHARGEMENT).delete()
        Product.objects.filter(pk__in=[fut_a.pk, fut_b.pk]).delete()


class TestRechargementDuKiosk:
    """Le kiosk recharge sa page quand le fût branché change ou est modifié."""

    def test_16_changer_le_fut_recharge_les_kiosks(self, tireuse_et_deux_futs, tenant):
        """Brancher le fût B → kiosk_reload sur l'écran de la tireuse et sur la liste."""
        from unittest import mock

        canal = _CanalFictif()
        tireuse = tireuse_et_deux_futs.tireuse
        with (
            tenant_context(tenant),
            mock.patch("controlvanne.groupes_ws.get_channel_layer", return_value=canal),
        ):
            tireuse.fut_actif = tireuse_et_deux_futs.fut_b
            tireuse.save()

        # Groupes nommés PAR LIEU (controlvanne/groupes_ws.py, audit point 1.2)
        # / Groups named PER VENUE
        from controlvanne.groupes_ws import groupe_de_la_tireuse, groupe_de_tout_le_lieu

        groupes = canal.demandes_de_rechargement(tireuse)
        assert groupe_de_la_tireuse(tenant.uuid, tireuse.uuid) in groupes
        assert groupe_de_tout_le_lieu(tenant.uuid) in groupes
        # Plus aucun envoi vers l'ancien groupe commun à tous les lieux
        # / No more sends to the old group shared by all venues
        assert "rfid_state.all" not in groupes

    def test_17_modifier_le_fut_branche_recharge_les_kiosks(
        self, tireuse_et_deux_futs, tenant
    ):
        """Changer la couleur du fût branché → kiosk_reload pour sa tireuse."""
        from unittest import mock

        from BaseBillet.models import FutProduct

        canal = _CanalFictif()
        with (
            tenant_context(tenant),
            mock.patch("controlvanne.groupes_ws.get_channel_layer", return_value=canal),
        ):
            # Comme l'admin des fûts : on enregistre le modèle proxy FutProduct
            # / Like the keg admin: the FutProduct proxy is saved
            fut_vu_par_l_admin = FutProduct.objects.get(
                pk=tireuse_et_deux_futs.fut_a.pk
            )
            fut_vu_par_l_admin.couleur_fond_pos = "#884dff"
            fut_vu_par_l_admin.save()

        assert canal.demandes_de_rechargement(tireuse_et_deux_futs.tireuse)

    def test_18_mise_a_jour_du_reservoir_ne_recharge_pas(
        self, tireuse_et_deux_futs, tenant
    ):
        """Le niveau du fût change à chaque tirage : snapshot seulement, pas de rechargement."""
        from unittest import mock

        canal = _CanalFictif()
        tireuse = tireuse_et_deux_futs.tireuse
        with (
            tenant_context(tenant),
            mock.patch("controlvanne.groupes_ws.get_channel_layer", return_value=canal),
        ):
            tireuse.reservoir_ml = Decimal("1234.00")
            tireuse.save(update_fields=["reservoir_ml"])

        assert canal.demandes_de_rechargement(tireuse) == []
        assert canal.messages_envoyes, "un snapshot doit quand même partir"
