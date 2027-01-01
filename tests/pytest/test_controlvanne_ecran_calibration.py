"""
Tests de l'écran kiosk (couleur d'accent, états vides, rechargement).
/ Tests for the kiosk screen (accent color, empty states, reload).

LOCALISATION : tests/pytest/test_controlvanne_ecran_calibration.py

Couvre les corrections des lots 3 et 4 de l'audit du 2026-09-26 :
- rendu du kiosk : couleur d'accent du fût, écran « Aucun article sur cette tireuse » ;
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


class _RelationFictive:
    """Imite une relation Django (un gestionnaire avec .all()). / Mimics a related manager."""

    def __init__(self, objets):
        self.objets = objets

    def all(self):
        return self.objets


def _tireuse_fictive(couleur="#8b5cf6", avec_fut=True, textes=("Blanche", "4,4°")):
    """
    Tireuse en mémoire, sans base de données, pour tester le rendu des templates.
    / In-memory tap, no database, to test template rendering.
    """
    caracteristiques = []
    for texte in textes:
        caracteristiques.append(SimpleNamespace(texte=texte))

    fut = None
    prix_litre = Decimal("0")
    if avec_fut:
        fut = SimpleNamespace(
            name="Ramberte",
            couleur_fond_pos=couleur,
            caracteristiques_du_fut=_RelationFictive(caracteristiques),
            # Un tag posé sur le fût ne doit jamais s'afficher sur le kiosk
            # / A tag on the keg must never show on the kiosk
            tag=_RelationFictive([SimpleNamespace(name="Tag agenda")]),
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
        """Sans fût actif : écran « Aucun article sur cette tireuse », pas d'invitation à badger."""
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


def _rendre_les_pastilles(textes):
    """Le HTML des pastilles d'un fût qui porte ces textes. / Chips HTML for these texts."""
    return render_to_string(
        "controlvanne/partial/biere_pastilles.html",
        {"bec": _tireuse_fictive(textes=textes)},
    )


class TestPastillesDuFut:
    """Les textes du fût s'affichent en pastilles. / Keg texts are shown as chips."""

    def test_les_pastilles_suivent_l_ordre_choisi(self):
        """L'ordre du tableau est gardé, sans tri alphabétique."""
        html = _rendre_les_pastilles(["Triple", "8°", "Bio"])
        assert html.index("Triple") < html.index("8°") < html.index("Bio")

    def test_un_fut_sans_texte_n_affiche_ni_pastille_ni_tag(self):
        """Sans texte, la liste est absente. Les tags du fût sont ignorés."""
        html = _rendre_les_pastilles([])
        assert "tireuse-pastilles" not in html
        assert "Tag agenda" not in html

    def test_le_html_saisi_est_echappe(self):
        """Une balise saisie dans l'admin s'affiche comme du texte."""
        html = _rendre_les_pastilles(["<script>alert(1)</script>"])
        assert "<script>" not in html
        assert "&lt;script&gt;" in html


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


# ─────────────────────────────────────────────────────────────────────
# Fiche du fût dans l'admin / Keg admin form
# ─────────────────────────────────────────────────────────────────────


class TestCaracteristiquesDansLAdmin:
    """Le tableau des textes de la fiche du fût. / The keg form's text table."""

    @pytest.mark.parametrize(
        "lignes_postees, textes_attendus",
        [
            # Lignes ajoutées sans glisser-déposer : l'ordre de saisie est gardé
            # / Rows added without dragging: typing order is kept
            (
                [("Triple", ""), ("8°", ""), ("Bio", ""), ("IBU 25", ""), ("Citra", "")],
                ["Triple", "8°", "Bio", "IBU 25", "Citra"],
            ),
            # Deux lignes déplacées, puis une ligne ajoutée : elle va à la fin
            # / Two dragged rows, then one added row: it goes last
            (
                [("4,4°", "1"), ("Blanche", "0"), ("Bio", "")],
                ["Blanche", "4,4°", "Bio"],
            ),
        ],
    )
    def test_enregistrer_la_fiche_garde_l_ordre_et_recharge_le_kiosk(
        self,
        tireuse_et_deux_futs,
        tenant,
        admin_client,
        lignes_postees,
        textes_attendus,
    ):
        """
        Poster la vraie fiche du fût : les textes sont enregistrés dans l'ordre
        affiché, et le kiosk de la tireuse reçoit une demande de rechargement.
        / Posting the real keg form saves the texts in order and reloads the kiosk.
        """
        from unittest import mock

        fut = tireuse_et_deux_futs.fut_a
        url_de_la_fiche = f"/admin/BaseBillet/futproduct/{fut.pk}/change/"

        reponse = admin_client.get(url_de_la_fiche)
        assert reponse.status_code == 200
        formulaire = reponse.context["adminform"].form
        assert "tag" not in formulaire.fields

        donnees = {}
        for champ in formulaire:
            valeur = champ.value()
            if valeur not in (None, False) and champ.name != "img":
                donnees[champ.html_name] = valeur
        # La catégorie est obligatoire, et la boucle ci-dessus saute un prix d'achat
        # à 0 (en Python, 0 vaut False).
        # / The category is required; the loop above skips a 0 purchase price.
        with tenant_context(tenant):
            from BaseBillet.models import CategorieProduct

            categorie = CategorieProduct.objects.create(name="Catégorie tireuse test")
        donnees["categorie_pos"] = str(categorie.pk)
        donnees["prix_achat"] = "0"
        for formset_admin in reponse.context["inline_admin_formsets"]:
            for champ in formset_admin.formset.management_form:
                donnees[champ.html_name] = champ.value() or 0

        prefixe = "caracteristiques_du_fut"
        donnees[f"{prefixe}-TOTAL_FORMS"] = len(lignes_postees)
        for numero, (texte, ordre) in enumerate(lignes_postees):
            donnees[f"{prefixe}-{numero}-texte"] = texte
            donnees[f"{prefixe}-{numero}-ordre"] = ordre
            donnees[f"{prefixe}-{numero}-fut"] = str(fut.pk)

        canal = _CanalFictif()
        with mock.patch("controlvanne.groupes_ws.get_channel_layer", return_value=canal):
            reponse = admin_client.post(url_de_la_fiche, donnees)
        # Base de dev partagée, sans rollback : on retire la catégorie du test, même
        # si la fiche est refusée.
        # / Shared dev DB, no rollback: remove the test category in every case.
        with tenant_context(tenant):
            categorie.delete()
        if reponse.status_code != 302:
            pytest.fail(str(reponse.context["errors"]))

        with tenant_context(tenant):
            textes = [ligne.texte for ligne in fut.caracteristiques_du_fut.all()]
        assert textes == textes_attendus
        assert canal.demandes_de_rechargement(tireuse_et_deux_futs.tireuse)

    def test_dupliquer_un_fut_copie_ses_textes(self, tireuse_et_deux_futs, tenant):
        """La copie porte les mêmes textes, dans le même ordre. L'original les garde."""
        with tenant_context(tenant):
            from Administration.admin.site import staff_admin_site
            from BaseBillet.models import FutProduct
            from controlvanne.models import CaracteristiqueDuFut

            fut = tireuse_et_deux_futs.fut_a
            CaracteristiqueDuFut.objects.create(fut=fut, texte="Triple", ordre=0)
            CaracteristiqueDuFut.objects.create(fut=fut, texte="8°", ordre=1)

            copie = staff_admin_site._registry[FutProduct]._duplicate_product(fut)
            try:
                textes_copies = [ligne.texte for ligne in copie.caracteristiques_du_fut.all()]
                assert textes_copies == ["Triple", "8°"]
                assert fut.caracteristiques_du_fut.count() == 2
            finally:
                copie.delete()
