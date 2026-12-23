"""
Tests des deux briques du réseau : « lieux du réseau » et « évènements du réseau ».
Sur un lieu, elles montrent ce lieu et son réseau. Sur la landing, tout TiBillet.
/ Tests of the two network bricks: a venue and its network, or everything on the landing.

LOCALISATION : tests/pytest/test_landing_briques.py
Code testé :
- seo/services.py : `lieux_du_bandeau`, `evenements_du_bandeau`, `lieux_du_reseau`,
  `evenements_du_reseau` ;
- pages/models.py : les sources `LIEUX_DU_RESEAU` et `EVENEMENTS_DU_RESEAU` du bloc LISTE ;
- pages/templates/pages/{V2,classic}/partials/bloc_liste.html ;
- pages/admin.py : `BlocAdminForm`, choix proposés si le module fédération est actif ;
- seo/templates/seo/landing.html : l'ancienne landing, avec les mêmes bandeaux.
Spec : TECH_DOC/SESSIONS/LANDING_PUBLIQUE/SPEC.md, §3.3

Le lieu `lespass` joue la landing dans une transaction annulée. Le cache SEO est remplacé.
/ `lespass` plays the landing in a rolled-back transaction. The SEO cache is faked.
"""

from unittest.mock import Mock, patch

import pytest
from django.test import Client as ClientDeTest
from django.urls import reverse
from django_tenants.utils import tenant_context
from fabriques_panier import identifiant_unique

from BaseBillet.models import Event
from Customers.models import Client
from pages.models import Bloc, Page
from seo.models import SEOCache

pytestmark = pytest.mark.django_db

LES_DEUX_SOURCES = ("LIEUX_DU_RESEAU", "EVENEMENTS_DU_RESEAU")


@pytest.fixture
def lieu_lespass():
    return Client.objects.get(schema_name="lespass")


@pytest.fixture
def navigateur(lieu_lespass):
    """Un visiteur anonyme sur lespass. / An anonymous visitor on lespass."""
    return ClientDeTest(HTTP_HOST=lieu_lespass.get_primary_domain().domain)


@pytest.fixture
def lespass_est_la_landing(lieu_lespass):
    lieu_lespass.categorie = Client.LANDING
    lieu_lespass.save()
    return lieu_lespass


def _faux_cache(lieux, evenements):
    """Remplace la lecture du cache SEO. / Fakes the SEO cache reads."""

    def lire(type_de_cache, *args, **kwargs):
        if type_de_cache == SEOCache.AGGREGATE_LIEUX:
            return {"lieux": lieux}
        if type_de_cache == SEOCache.AGGREGATE_EVENTS:
            return {"events": evenements}
        return {}

    return patch("seo.views_common.get_seo_cache", side_effect=lire)


def _lieu(nom, uuid_du_lieu="lieu-inconnu"):
    return {
        "tenant_id": uuid_du_lieu,
        "name": nom,
        "domain": "lieu.example.org",
        "locality": "Saint-Denis",
    }


def _evenement(nom, prive=False, uuid_du_lieu="lieu-inconnu", tags=()):
    return {
        "tenant_id": uuid_du_lieu,
        "tags": [{"slug": slug} for slug in tags],
        "name": nom,
        "datetime": "2030-05-01T18:00:00+00:00",
        "canonical_url": "https://lieu.example.org/event/x/",
        "tenant_name": "Le Lieu",
        "private": prive,
    }


def _page_avec_les_deux_briques(lieu, nombre_max=6):
    slug = f"briques-{identifiant_unique()}"
    with tenant_context(lieu):
        page = Page.objects.create(titre="Page des briques", slug=slug, publie=True)
        for position, source in enumerate(LES_DEUX_SOURCES):
            Bloc.objects.create(
                page=page,
                type_bloc=Bloc.LISTE,
                source=source,
                titre=f"Titre {source}",
                nombre_max=nombre_max,
                position=position,
            )
    return f"/{slug}/"


# ---------------------------------------------------------------------------
# Préparation des listes / List preparation
# ---------------------------------------------------------------------------
def test_les_lieux_ont_une_initiale_et_sont_limites():
    from seo.services import lieux_du_bandeau

    with _faux_cache([_lieu("alpha"), _lieu("beta"), _lieu("gamma")], []):
        bandeau = lieux_du_bandeau(nombre_max=2)

    assert len(bandeau["lieux"]) == 2
    for lieu in bandeau["lieux"]:
        assert lieu["initiale"] == lieu["name"][0].upper()


def test_la_vitesse_du_bandeau_reste_constante():
    """150 px par lieu à 40 px par seconde, et jamais moins de 30 secondes."""
    from seo.services import lieux_du_bandeau

    with _faux_cache([_lieu(f"Lieu {numero}") for numero in range(150)], []):
        grand_bandeau = lieux_du_bandeau(nombre_max=500)
        petit_bandeau = lieux_du_bandeau(nombre_max=2)

    # Le plafond de 100 lieux gagne sur le nombre demandé.
    # / The 100-venue cap wins over the requested number.
    assert len(grand_bandeau["lieux"]) == 100
    assert grand_bandeau["duree_en_secondes"] == 375
    assert petit_bandeau["duree_en_secondes"] == 30


def test_un_evenement_prive_n_est_jamais_dans_le_bandeau():
    from seo.services import evenements_du_bandeau

    evenements = [_evenement("Secret", prive=True), _evenement("Concert")]
    with _faux_cache([], evenements):
        noms = [evenement["name"] for evenement in evenements_du_bandeau()]

    assert noms == ["Concert"]


# ---------------------------------------------------------------------------
# Le réseau d'un lieu ordinaire / An ordinary venue's network
# ---------------------------------------------------------------------------
def test_une_action_benevole_n_est_dans_aucun_bandeau(lieu_lespass):
    """
    Une action est un creneau de benevolat rattache a un evenement. L'agenda ne la montre
    pas seule, les bandeaux non plus, meme pour une action du lieu courant.
    / A volunteer action is never listed on its own, as in the agenda.
    """
    from seo.services import evenements_du_bandeau, evenements_du_reseau

    action = _evenement("Tenir le bar", uuid_du_lieu=str(lieu_lespass.uuid))
    action["categorie"] = Event.ACTION
    concert = _evenement("Concert", uuid_du_lieu=str(lieu_lespass.uuid))

    with _faux_cache([], [action, concert]):
        with tenant_context(lieu_lespass):
            assert [e["name"] for e in evenements_du_bandeau()] == ["Concert"]
            assert [e["name"] for e in evenements_du_reseau()] == ["Concert"]


@pytest.fixture
def reseau_de_lespass(lieu_lespass):
    """
    Lespass a ajouté un seul lieu à son réseau, et ne suit aucun tag.
    / Lespass added one venue to its network, and follows no tag.
    """
    from BaseBillet.models import FederatedPlace, FederationConfiguration

    voisin = Client.objects.exclude(
        schema_name__in=["public", lieu_lespass.schema_name]
    ).first()
    with tenant_context(lieu_lespass):
        FederatedPlace.objects.all().delete()
        lieu_federe = FederatedPlace.objects.create(tenant=voisin)
        config = FederationConfiguration.get_solo()
        config.tags_federation.clear()
        config.afficher_lieux_sans_adresse = True
        config.afficher_seulement_lieux_avec_event = False
        with patch.object(FederationConfiguration, "get_solo", return_value=config):
            yield lieu_federe


def _tag(nom):
    from BaseBillet.models import Tag

    return Tag.objects.create(name=f"{nom} {identifiant_unique()}")


def test_un_lieu_montre_lui_meme_et_ses_voisins_seulement(
    lieu_lespass, reseau_de_lespass
):
    from seo.services import evenements_du_reseau, lieux_du_reseau

    uuid_de_lespass = str(lieu_lespass.uuid)
    uuid_du_voisin = str(reseau_de_lespass.tenant.uuid)
    lieux = [
        _lieu("Lespass", uuid_de_lespass),
        _lieu("Le Voisin", uuid_du_voisin),
        _lieu("Le Lieu Lointain"),
    ]
    evenements = [
        _evenement("Ici", uuid_du_lieu=uuid_de_lespass),
        _evenement("À côté", uuid_du_lieu=uuid_du_voisin),
        _evenement("Secret du voisin", prive=True, uuid_du_lieu=uuid_du_voisin),
        _evenement("Très loin"),
    ]

    with _faux_cache(lieux, evenements):
        noms_des_lieux = {lieu["name"] for lieu in lieux_du_reseau()["lieux"]}
        noms_des_evenements = [evenement["name"] for evenement in evenements_du_reseau()]

    assert noms_des_lieux == {"Lespass", "Le Voisin"}
    assert noms_des_evenements == ["Ici", "À côté"]


def test_les_tags_du_lieu_federe_filtrent_ses_evenements(lieu_lespass, reseau_de_lespass):
    from seo.services import evenements_du_reseau

    uuid_du_voisin = str(reseau_de_lespass.tenant.uuid)
    tag_affiche, tag_exclu = _tag("Danse"), _tag("Bruit")
    reseau_de_lespass.tag_filter.add(tag_affiche)
    reseau_de_lespass.tag_exclude.add(tag_exclu)
    evenements = [
        _evenement("Sans tag", uuid_du_lieu=uuid_du_voisin),
        _evenement("Bal", uuid_du_lieu=uuid_du_voisin, tags=[tag_affiche.slug]),
        _evenement(
            "Bal bruyant",
            uuid_du_lieu=uuid_du_voisin,
            tags=[tag_affiche.slug, tag_exclu.slug],
        ),
    ]

    with _faux_cache([], evenements):
        noms = [evenement["name"] for evenement in evenements_du_reseau()]

    assert noms == ["Bal"]


def test_un_tag_suivi_amene_les_evenements_d_un_lieu_inconnu(reseau_de_lespass):
    from BaseBillet.models import FederationConfiguration
    from seo.services import evenements_du_reseau

    tag_suivi = _tag("Vélo")
    FederationConfiguration.get_solo().tags_federation.add(tag_suivi)
    evenements = [
        _evenement("Atelier vélo", tags=[tag_suivi.slug]),
        _evenement("Autre chose du même lieu"),
    ]

    with _faux_cache([], evenements):
        noms = [evenement["name"] for evenement in evenements_du_reseau()]

    assert noms == ["Atelier vélo"]


# ---------------------------------------------------------------------------
# Rendu dans le CMS / CMS rendering
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("skin", ["V2", "reunion", "faire_festival"])
def test_les_deux_briques_s_affichent_dans_une_page(
    navigateur, lespass_est_la_landing, skin
):
    adresse = _page_avec_les_deux_briques(lespass_est_la_landing)

    with (
        patch("BaseBillet.views.get_skin_courant", return_value=skin),
        _faux_cache([_lieu("Le Bisik")], [_evenement("Bal du quartier")]),
    ):
        page = navigateur.get(adresse).content.decode()

    assert 'data-testid="bandeau-lieux"' in page
    assert "Le Bisik" in page
    assert 'data-testid="bandeau-evenements"' in page
    assert "Bal du quartier" in page
    # Dans le CMS, la suite est sur la carte du réseau de la landing.
    # / In the CMS, "see all" leads to the landing's network map.
    assert page.count('href="/federation/" data-testid="bandeau-voir-tous') == 2
    # Le style est dans le <head> : une page chargée par htmx ne le perd pas.
    # / The stylesheet is in <head>, so htmx navigation keeps it.
    assert "seo/bandeaux_reseau.css" in page.split("</head>")[0]


def test_nombre_max_du_bloc_limite_les_deux_briques(navigateur, lespass_est_la_landing):
    adresse = _page_avec_les_deux_briques(lespass_est_la_landing, nombre_max=2)
    lieux = [_lieu(f"Lieu {numero}") for numero in range(5)]
    evenements = [_evenement(f"Soirée {numero}") for numero in range(5)]

    with _faux_cache(lieux, evenements):
        page = navigateur.get(adresse).content.decode()

    # Deux éléments tiennent dans la largeur : pas de défilement, donc pas de copie.
    # / Two items fit the width: no scrolling, hence no copy.
    assert page.count('class="marquee-item"') == 2
    assert page.count('class="event-marquee-card"') == 2
    assert page.count("marquee-track--fixe") == 2


def test_la_copie_du_bandeau_n_est_pas_atteinte_au_clavier(
    navigateur, lespass_est_la_landing
):
    adresse = _page_avec_les_deux_briques(lespass_est_la_landing, nombre_max=8)
    lieux = [_lieu(f"Lieu {numero}") for numero in range(8)]
    evenements = [_evenement(f"Soirée {numero}") for numero in range(8)]

    with _faux_cache(lieux, evenements):
        page = navigateur.get(adresse).content.decode()

    # Assez d'éléments pour défiler : chacun est écrit deux fois, pour la boucle.
    # / Enough items to scroll: each one is written twice, for the loop.
    assert page.count('class="marquee-item"') == 16
    assert "marquee-track--fixe" not in page

    for bandeau in ("bandeau-lieux", "bandeau-evenements"):
        contenu = page.split(f'data-testid="{bandeau}"')[1]
        original, copie = contenu.split('aria-hidden="true" data-copie')[:2]
        assert 'tabindex="-1"' not in original
        assert 'tabindex="-1"' in copie.split("</a>")[0]


def test_sans_donnees_les_briques_le_disent(navigateur, lespass_est_la_landing):
    adresse = _page_avec_les_deux_briques(lespass_est_la_landing)

    with _faux_cache([], []):
        reponse = navigateur.get(adresse)
    page = reponse.content.decode()

    assert reponse.status_code == 200
    assert 'data-testid="bloc-liste-lieux-du-reseau-vide"' in page
    assert 'data-testid="bloc-liste-evenements-du-reseau-vide"' in page
    assert 'data-testid="bandeau-lieux"' not in page
    # Une source inconnue du gabarit afficherait la liste des sous-pages.
    # / A source unknown to the template would show the sub-pages list.
    assert 'data-testid="bloc-liste-sous-pages-vide"' not in page


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------
def _sources_proposees(lieu, module_federation, bloc=None):
    from pages.admin import BlocAdminForm

    config = Mock(module_federation=module_federation)
    with (
        tenant_context(lieu),
        patch("BaseBillet.models.Configuration.get_solo", return_value=config),
    ):
        formulaire = BlocAdminForm(instance=bloc)
        return [valeur for valeur, _libelle in formulaire.fields["source"].choices]


def test_l_admin_de_la_landing_propose_toujours_les_deux_sources(lespass_est_la_landing):
    sources = _sources_proposees(lespass_est_la_landing, module_federation=False)

    for source in LES_DEUX_SOURCES:
        assert source in sources


def test_l_admin_d_un_lieu_les_propose_si_le_module_federation_est_actif(lieu_lespass):
    sources = _sources_proposees(lieu_lespass, module_federation=True)

    for source in LES_DEUX_SOURCES:
        assert source in sources


def test_un_bloc_garde_sa_source_quand_le_module_est_eteint(lieu_lespass):
    bloc = Bloc(type_bloc=Bloc.LISTE, source=Bloc.LIEUX_DU_RESEAU)

    sources = _sources_proposees(lieu_lespass, module_federation=False, bloc=bloc)

    assert Bloc.LIEUX_DU_RESEAU in sources


def test_l_admin_ne_les_propose_pas_sans_le_module_federation(lieu_lespass):
    sources = _sources_proposees(lieu_lespass, module_federation=False)

    for source in LES_DEUX_SOURCES:
        assert source not in sources
    assert "SOUS_PAGES" in sources
    assert "EVENEMENTS" in sources


def test_l_apercu_de_l_admin_montre_la_brique(admin_client, lespass_est_la_landing):
    with tenant_context(lespass_est_la_landing):
        page = Page.objects.create(titre="Aperçu", slug=f"apercu-{identifiant_unique()}")

    with _faux_cache([_lieu("Le Bisik")], []):
        reponse = admin_client.post(
            reverse("staff_admin:pages_bloc_apercu"),
            {
                "modele": "LISTE:",
                "page": str(page.pk),
                "source": "LIEUX_DU_RESEAU",
                "nombre_max": "6",
            },
        )

    assert reponse.status_code == 200
    assert "Le Bisik" in reponse.content.decode()


# ---------------------------------------------------------------------------
# L'ancienne landing, servie par le schéma public / The current ROOT landing
# ---------------------------------------------------------------------------
def test_l_ancienne_landing_garde_ses_deux_bandeaux():
    domaine_de_la_racine = (
        Client.objects.get(schema_name="public").get_primary_domain().domain
    )

    with _faux_cache([_lieu("Le Bisik")], [_evenement("Bal du quartier")]):
        page = (
            ClientDeTest(HTTP_HOST=domaine_de_la_racine).get("/").content.decode()
        )

    assert 'data-testid="bandeau-lieux"' in page
    assert 'data-testid="bandeau-evenements"' in page
    assert "Le Bisik" in page
    assert "Bal du quartier" in page
    assert "seo/bandeaux_reseau.css" in page
    # Les deux boutons « Voir tous » mènent à l'explorer du schéma public.
    # / Both "Voir tous" buttons lead to the public schema's explorer.
    assert page.count('href="/explorer/" class="btn btn-outline-primary btn-sm"') == 2
