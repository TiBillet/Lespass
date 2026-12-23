"""
Charge le contenu du site de TiBillet dans le CMS de la landing.
/ Loads the TiBillet website content into the landing's CMS.

LOCALISATION : pages/management/commands/charger_site_tibillet.py

Les textes et les images vivent dans pages/fixtures/site_tibillet/.
/ Texts and images live in pages/fixtures/site_tibillet/.

CE QUE LA COMMANDE CRÉE, dans cet ordre de navigation :
- `accueil` : la page d'accueil ;
- `features` : la liste des fonctionnalités, et une sous-page par fiche ;
- `informations-legales`, et ses trois sous-pages `mentions-legales`, `cgu`,
  `confidentialite`.

RELANCER LA COMMANDE EST SANS DANGER :
- une page déjà présente n'est pas touchée : le travail fait dans l'admin est gardé ;
- les trois pages légales sont TOUJOURS réécrites : leur texte de référence est dans git ;
- une image de fond déjà choisie par le lieu est gardée ;
- `--ecraser` réécrit toutes les pages et l'image de fond, et efface donc ce que l'admin
  y a changé.
/ Safe to re-run: existing pages are kept, except the three legal pages, whose reference
text is in git. `--ecraser` rewrites every page.

NOINDEX : tant que le lieu ne sert pas le domaine racine, une page créée est en `noindex`.
La commande `basculer_la_racine` le retire. Sur une page déjà présente, `noindex` ne change pas.
/ New pages are `noindex` while the venue does not serve the root domain.

LANCEMENT :
    manage.py charger_site_tibillet --schema landing
    manage.py charger_site_tibillet --schema landing --ecraser
"""

import os
from pathlib import Path

import yaml
from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django_tenants.utils import get_public_schema_name, tenant_context

from BaseBillet.models import Configuration
from Customers.models import Client
from pages.fixtures.site_tibillet import accueil
from pages.fixtures.site_tibillet.fiches import FICHES
from pages.models import Bloc, ImageGalerie, Page

DOSSIER_DU_CONTENU = Path(settings.BASE_DIR) / "pages" / "fixtures" / "site_tibillet"
DOSSIER_DES_CAPTURES = DOSSIER_DU_CONTENU / "captures"
DOSSIER_DES_LOGOS = DOSSIER_DU_CONTENU / "logos"
DOSSIER_DES_TEXTES_LEGAUX = DOSSIER_DU_CONTENU / "legal"
IMAGE_DES_BANNIERES = DOSSIER_DU_CONTENU / "banniere.jpg"

# La carte montrée quand l'accueil est partagé sur un réseau social ou une messagerie.
# / The card shown when the home page is shared.
IMAGE_DE_PARTAGE_DE_L_ACCUEIL = (
    Path(settings.BASE_DIR) / "seo" / "static" / "seo" / "social-card.png"
)

# Les pages légales, dans l'ordre d'affichage. Un fichier <slug>.md par page.
# / Legal pages in display order. One <slug>.md file each.
SLUGS_DES_PAGES_LEGALES = ["mentions-legales", "cgu", "confidentialite"]

# Plus grand que le nombre de sous-pages et de lieux à montrer : la liste n'est pas coupée.
# / Larger than the number of items to show: the list is never cut.
NOMBRE_MAX_POUR_TOUT_MONTRER = 100


def lire_un_texte_legal(slug):
    """
    Lit un fichier légal : un en-tête YAML entre deux lignes `---`, puis du Markdown.
    / Reads a legal file: a YAML header between two `---` lines, then Markdown.

    :param slug: le nom du fichier, sans `.md`
    :return: (en-tête sous forme de dictionnaire, texte Markdown)
    """
    contenu = (DOSSIER_DES_TEXTES_LEGAUX / f"{slug}.md").read_text(encoding="utf-8")
    _vide, en_tete, texte_markdown = contenu.split("---\n", 2)
    return yaml.safe_load(en_tete), texte_markdown.strip()


class Command(BaseCommand):
    help = "Charge l'accueil, les fiches et les pages légales de TiBillet dans un lieu."

    def add_arguments(self, parser):
        parser.add_argument(
            "--schema", required=True, help="Le schéma du lieu qui est la landing."
        )
        parser.add_argument(
            "--ecraser",
            action="store_true",
            help="Réécrit aussi les pages déjà présentes. Les changements faits dans "
            "l'admin sur ces pages sont perdus.",
        )

    def handle(self, *args, **options):
        schema = options["schema"]
        if schema == get_public_schema_name():
            raise CommandError(
                "Le schéma public n'a pas de CMS : donner celui du lieu."
            )

        lieu = Client.objects.filter(schema_name=schema).first()
        if lieu is None:
            raise CommandError(f"Lieu introuvable : {schema}")

        self.ecraser = options["ecraser"]
        self.le_lieu_sert_la_racine = lieu.domains.filter(
            domain=os.environ["DOMAIN"]
        ).exists()

        # Tout ou rien : une erreur au milieu ne laisse pas un site à moitié chargé.
        # / All or nothing: an error never leaves a half-loaded site.
        with tenant_context(lieu), transaction.atomic():
            self._poser_l_image_des_bannieres()
            self._charger_l_accueil_et_les_fiches()
            self._charger_les_pages_legales()

    # ------------------------------------------------------------------
    # Écriture d'une page et de ses blocs / Writing one page and its blocks
    # ------------------------------------------------------------------
    def _preparer_la_page(self, slug, toujours_reecrire=False, **champs):
        """
        Crée la page, ou la vide pour la réécrire.
        / Creates the page, or empties it to rewrite it.

        :param champs: les champs du modèle Page à poser
        :return: (page, à_remplir). `à_remplir` est faux quand la page existe et doit
                 rester telle quelle : l'appelant n'y ajoute alors aucun bloc.
        """
        page = Page.objects.filter(slug=slug).first()

        if page is not None and not (self.ecraser or toujours_reecrire):
            self.stdout.write(f"  gardée    /{slug}/")
            return page, False

        if page is None:
            page = Page(slug=slug, noindex=not self.le_lieu_sert_la_racine)
            self.stdout.write(f"  créée     /{slug}/")
        else:
            page.blocs.all().delete()
            self.stdout.write(f"  réécrite  /{slug}/")

        page.publie = True
        for nom_du_champ, valeur in champs.items():
            setattr(page, nom_du_champ, valeur)
        page.save()
        self.position_du_bloc = 0
        return page, True

    def _ajouter_un_bloc(self, page, **champs):
        """Ajoute un bloc à la fin de la page. / Appends a block to the page."""
        self.position_du_bloc += 1
        return Bloc.objects.create(page=page, position=self.position_du_bloc, **champs)

    def _ajouter_la_banniere(self, page, titre, sous_titre=""):
        """
        La bannière porte le seul titre principal de la page (<h1>).
        / The banner holds the page's only main heading.
        """
        self._ajouter_un_bloc(
            page,
            type_bloc=Bloc.SECTION,
            affichage=Bloc.BANNIERE,
            titre=titre,
            sous_titre=sous_titre,
        )

    def _poser_l_image_des_bannieres(self):
        """
        Le fond d'une bannière est l'image de fond du lieu (Paramètres), pas un champ du
        bloc. Une seule image suffit donc pour toutes les pages.
        / A banner's background is the venue's own image, so one image covers every page.
        """
        configuration = Configuration.get_solo()
        if configuration.img and not self.ecraser:
            self.stdout.write("  gardée    image de fond du lieu")
            return
        self._poser_un_fichier(configuration, "img", IMAGE_DES_BANNIERES)
        self.stdout.write("  posée     image de fond du lieu")

    def _poser_un_fichier(self, objet, nom_du_champ, chemin):
        """Copie un fichier du dépôt dans le média du lieu. / Copies a repo file to media."""
        with open(chemin, "rb") as fichier:
            getattr(objet, nom_du_champ).save(chemin.name, File(fichier), save=True)

    # ------------------------------------------------------------------
    # Accueil et fiches / Home and feature sheets
    # ------------------------------------------------------------------
    def _charger_l_accueil_et_les_fiches(self):
        """
        L'accueil montre les sous-pages de `features` : cette page est donc créée avant.
        / Home lists the `features` sub-pages, so that page is created first.
        """
        page_des_fonctionnalites = self._charger_la_page_des_fonctionnalites()
        for position, fiche in enumerate(FICHES, start=1):
            self._charger_une_fiche(fiche, position, page_des_fonctionnalites)
        self._charger_l_accueil(page_des_fonctionnalites)

    def _charger_la_page_des_fonctionnalites(self):
        page, a_remplir = self._preparer_la_page(
            "features",
            titre=accueil.FONCTIONNALITES_TITRE,
            position=1,
            # Le menu latéral montre toutes les fiches. Un menu déroulant de vingt lignes
            # ne tiendrait pas dans la barre du haut.
            # / The side menu lists every sheet; a twenty-line dropdown would not fit.
            affichage_nav=Page.SIDEBAR,
            meta_title="Fonctionnalités : billetterie, adhésions, caisse, bénévolat",
            meta_description=(
                "Billetterie, adhésions, caisse, cashless, bénévolat, réservation de "
                "salles, monnaie locale : tout ce que TiBillet fait pour votre lieu."
            ),
        )
        if a_remplir:
            self._ajouter_la_banniere(
                page, accueil.FONCTIONNALITES_TITRE, accueil.FONCTIONNALITES_TEXTE
            )
            self._ajouter_un_bloc(
                page,
                type_bloc=Bloc.LISTE,
                source=Bloc.SOUS_PAGES,
                nombre_max=NOMBRE_MAX_POUR_TOUT_MONTRER,
            )
        return page

    def _charger_une_fiche(self, fiche, position, page_des_fonctionnalites):
        page, a_remplir = self._preparer_la_page(
            fiche["slug"],
            titre=fiche["titre"],
            position=position,
            parent=page_des_fonctionnalites,
            meta_title=fiche["meta_title"],
            meta_description=fiche["meta_description"],
        )
        if not a_remplir:
            return

        self._ajouter_la_banniere(page, fiche["titre"], fiche["accroche"])
        self._ajouter_un_bloc(page, type_bloc=Bloc.TEXTE, texte=fiche["introduction"])

        image_a_droite = True
        premiere_capture = None
        for titre, texte, nom_de_la_capture in fiche["sections"]:
            # L'image change de côté d'une section à l'autre.
            # / The picture alternates sides.
            affichage = (
                Bloc.TEXTE_IMAGE_DROITE if image_a_droite else Bloc.TEXTE_IMAGE_GAUCHE
            )
            bloc = self._ajouter_un_bloc(
                page,
                type_bloc=Bloc.SECTION,
                affichage=affichage,
                titre=titre,
                texte=f"<p>{texte}</p>",
            )
            if nom_de_la_capture:
                chemin = DOSSIER_DES_CAPTURES / nom_de_la_capture
                self._poser_un_fichier(bloc, "image", chemin)
                image_a_droite = not image_a_droite
                premiere_capture = premiere_capture or chemin

        # La première capture illustre la carte de /features/ et les partages.
        # / The first screenshot illustrates the /features/ card and social shares.
        if premiere_capture:
            self._poser_un_fichier(page, "image", premiere_capture)

        self._ajouter_un_bloc(
            page,
            type_bloc=Bloc.SECTION,
            affichage=Bloc.APPEL_ACTION,
            titre="Envie d'essayer ?",
            bouton_label="Créer son espace",
            bouton_url="/onboard/",
            bouton2_label="Lire la documentation",
            bouton2_url=fiche["documentation"],
        )

    def _charger_l_accueil(self, page_des_fonctionnalites):
        page, a_remplir = self._preparer_la_page(
            "accueil",
            titre="TiBillet",
            position=0,
            est_accueil=True,
            meta_title=accueil.META_TITLE,
            meta_description=accueil.META_DESCRIPTION,
        )
        if not a_remplir:
            return

        self._poser_un_fichier(page, "image", IMAGE_DE_PARTAGE_DE_L_ACCUEIL)
        self._ajouter_la_banniere(page, accueil.BANNIERE_TITRE)
        self._ajouter_un_bloc(
            page,
            type_bloc=Bloc.SECTION,
            affichage=Bloc.APPEL_ACTION,
            titre="Par où commencer ?",
            bouton_label="Explorer le réseau",
            bouton_url="/federation/",
            bouton2_label="Créer son espace",
            bouton2_url="/onboard/",
            contenu=[
                {
                    "titre": "Documentation",
                    "url": accueil.ADRESSE_DE_LA_DOCUMENTATION,
                },
                {
                    "titre": "Contribuer à TiBillet",
                    "url": accueil.ADRESSE_DU_BUDGET_CONTRIBUTIF,
                },
            ],
        )
        self._ajouter_un_bloc(
            page,
            type_bloc=Bloc.TEXTE,
            titre=accueil.PRESENTATION_TITRE,
            texte=accueil.PRESENTATION_TEXTE,
        )
        self._ajouter_un_bloc(
            page,
            type_bloc=Bloc.TEXTE,
            titre=accueil.FONCTIONNALITES_TITRE,
            texte=accueil.FONCTIONNALITES_TEXTE,
        )
        self._ajouter_un_bloc(
            page,
            type_bloc=Bloc.LISTE,
            source=Bloc.SOUS_PAGES,
            page_source=page_des_fonctionnalites,
            nombre_max=NOMBRE_MAX_POUR_TOUT_MONTRER,
        )
        self._ajouter_un_bloc(
            page,
            type_bloc=Bloc.SECTION,
            affichage=Bloc.APPEL_ACTION,
            titre=accueil.PARTICIPER_TITRE,
            texte=accueil.PARTICIPER_TEXTE,
            bouton_label="Participer au projet",
            bouton_url=accueil.ADRESSE_DU_BUDGET_CONTRIBUTIF,
        )
        self._ajouter_un_bloc(
            page,
            type_bloc=Bloc.LISTE,
            source=Bloc.LIEUX_DU_RESEAU,
            titre=accueil.LIEUX_TITRE,
            nombre_max=NOMBRE_MAX_POUR_TOUT_MONTRER,
        )
        self._ajouter_un_bloc(
            page,
            type_bloc=Bloc.LISTE,
            source=Bloc.EVENEMENTS_DU_RESEAU,
            titre=accueil.EVENEMENTS_TITRE,
        )
        self._ajouter_un_bloc(page, type_bloc=Bloc.TEXTE, titre=accueil.QUESTIONS_TITRE)
        for question, reponse in accueil.QUESTIONS:
            self._ajouter_un_bloc(
                page, type_bloc=Bloc.FAQ, titre=question, texte=f"<p>{reponse}</p>"
            )

        bande_de_logos = self._ajouter_un_bloc(
            page,
            type_bloc=Bloc.IMAGES,
            affichage=Bloc.BANDE_LOGOS,
            titre=accueil.CONTRIBUTEURS_TITRE,
        )
        for position, (nom, nom_du_logo, adresse) in enumerate(accueil.CONTRIBUTEURS):
            image = ImageGalerie(
                bloc=bande_de_logos, position=position, legende=nom, lien_url=adresse
            )
            self._poser_un_fichier(image, "image", DOSSIER_DES_LOGOS / nom_du_logo)

    # ------------------------------------------------------------------
    # Pages légales / Legal pages
    # ------------------------------------------------------------------
    def _charger_les_pages_legales(self):
        """
        Les trois textes légaux sont rangés sous une page `informations-legales`.
        Cette page est dans la barre du haut ET dans le pied de page : la loi demande que
        les mentions légales soient faciles à trouver.
        / The three legal texts sit under `informations-legales`, listed in both the top bar
        and the footer: the law requires legal notices to be easy to find.
        """
        page_parente, a_remplir = self._preparer_la_page(
            "informations-legales",
            titre="Informations légales",
            position=2,
            affichage_nav=Page.NAVBAR,
            meta_title="Informations légales",
            meta_description=(
                "Mentions légales, conditions générales d'utilisation et politique de "
                "confidentialité de TiBillet."
            ),
        )
        if a_remplir:
            self._ajouter_la_banniere(page_parente, "Informations légales")
            self._ajouter_un_bloc(
                page_parente, type_bloc=Bloc.LISTE, source=Bloc.SOUS_PAGES
            )

        for position, slug in enumerate(SLUGS_DES_PAGES_LEGALES, start=1):
            en_tete, texte_markdown = lire_un_texte_legal(slug)
            page, _a_remplir = self._preparer_la_page(
                slug,
                toujours_reecrire=True,
                titre=en_tete["titre"],
                position=position,
                parent=page_parente,
                afficher_sommaire=True,
                meta_title=en_tete["meta_title"],
                meta_description=en_tete["meta_description"],
            )
            self._ajouter_la_banniere(
                page,
                en_tete["titre"],
                f"Dernière mise à jour : {en_tete['mise_a_jour']}",
            )
            self._ajouter_un_bloc(page, type_bloc=Bloc.TEXTE, texte=texte_markdown)
