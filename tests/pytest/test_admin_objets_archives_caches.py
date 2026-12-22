"""
Dans l'admin, les listes cachent les objets archivés.
On les voit seulement en les demandant dans le filtre « Archivé ».
/ In the admin, lists hide archived objects unless the filter asks for them.

LOCALISATION : tests/pytest/test_admin_objets_archives_caches.py

Code testé / Tested code : Administration/admin/filtres.py
- ArchiveFilter (champ `archive`)
- ArchivedFilter (champ `archived`)

Lancer / Run : make test ARGS="tests/pytest/test_admin_objets_archives_caches.py"
"""

import uuid

import pytest
from django.urls import reverse
from django_tenants.utils import tenant_context

pytestmark = pytest.mark.django_db


def creer_un_article_de_caisse(nom, est_archive):
    from BaseBillet.models import Product

    return Product.objects.create(
        name=nom, methode_caisse=Product.VENTE, archive=est_archive
    )


def creer_un_fut(nom, est_archive):
    from BaseBillet.models import Product

    return Product.objects.create(
        name=nom, categorie_article=Product.FUT, archive=est_archive
    )


def creer_une_table(nom, est_archive):
    from laboutik.models import Table

    return Table.objects.create(name=nom, archive=est_archive)


def creer_une_application_de_scan(nom, est_archive):
    from BaseBillet.models import ScanApp

    return ScanApp.objects.create(name=nom, archive=est_archive)


def creer_un_terminal(nom, est_archive):
    from laboutik.models import Terminal

    return Terminal.objects.create(name=nom, archived=est_archive)


def creer_une_borne(nom, est_archive):
    from AuthBillet.models import TibilletUser
    from laboutik.models import Terminal

    return Terminal.objects.create(
        name=nom, terminal_role=TibilletUser.ROLE_KIOSQUE, archived=est_archive
    )


def creer_un_financement_participatif(nom, est_archive):
    from crowds.models import Initiative

    return Initiative.objects.create(name=nom, archived=est_archive)


@pytest.mark.parametrize(
    "valeur_du_filtre, objet_actif_visible, objet_archive_visible",
    [
        (None, True, False),
        ("yes", False, True),
        ("all", True, True),
    ],
)
@pytest.mark.parametrize(
    "nom_de_la_liste, parametre_du_filtre, creer_un_objet",
    [
        ("BaseBillet_posproduct", "archive", creer_un_article_de_caisse),
        ("BaseBillet_futproduct", "archive", creer_un_fut),
        ("laboutik_table", "archive", creer_une_table),
        ("BaseBillet_scanapp", "archive", creer_une_application_de_scan),
        ("laboutik_terminal", "archived", creer_un_terminal),
        ("kiosk_borne", "archived", creer_une_borne),
        ("crowds_initiative", "archived", creer_un_financement_participatif),
    ],
)
def test_les_objets_archives_ne_sont_visibles_que_par_le_filtre(
    admin_client,
    tenant,
    nom_de_la_liste,
    parametre_du_filtre,
    creer_un_objet,
    valeur_du_filtre,
    objet_actif_visible,
    objet_archive_visible,
):
    """Sans filtre : actifs seuls. « Archivés » : archivés seuls. « Tous » : les deux.
    / No filter: active only. "yes": archived only. "all": both."""
    mot_unique = uuid.uuid4().hex[:8]
    parametres = {}
    if valeur_du_filtre is not None:
        parametres[parametre_du_filtre] = valeur_du_filtre

    with tenant_context(tenant):
        objet_actif = creer_un_objet(f"Actif {mot_unique}", est_archive=False)
        objet_archive = creer_un_objet(f"Rangé {mot_unique}", est_archive=True)
        reponse = admin_client.get(
            reverse(f"staff_admin:{nom_de_la_liste}_changelist"), parametres
        )

        # L'admin redirige (302) quand il ne connaît pas un paramètre de filtre.
        # / The admin redirects (302) on an unknown filter parameter.
        assert reponse.status_code == 200

        # `queryset` contient toute la liste filtrée, sans la pagination.
        # / `queryset` holds the whole filtered list, without pagination.
        objets_de_la_liste = reponse.context["cl"].queryset
        actif_est_visible = objets_de_la_liste.filter(pk=objet_actif.pk).exists()
        archive_est_visible = objets_de_la_liste.filter(pk=objet_archive.pk).exists()

    assert actif_est_visible == objet_actif_visible
    assert archive_est_visible == objet_archive_visible


def test_le_choix_par_defaut_du_filtre_s_appelle_non_archives(admin_client, tenant):
    """Le choix par défaut cache les archivés : son libellé doit le dire.
    / The default choice hides archived objects: its label must say so."""
    from django.utils.translation import gettext

    with tenant_context(tenant):
        reponse = admin_client.get(reverse("staff_admin:laboutik_terminal_changelist"))
        changelist = reponse.context["cl"]
        filtre_archive = None
        for filtre in changelist.filter_specs:
            if getattr(filtre, "parameter_name", None) == "archived":
                filtre_archive = filtre
        premier_choix = list(filtre_archive.choices(changelist))[0]

    assert premier_choix["selected"]
    assert str(premier_choix["display"]) == gettext("Non archivés")


# Ces vues admin ne montrent jamais les objets archivés : leur get_queryset les retire.
# / These admin views never show archived objects: get_queryset removes them.
VUES_QUI_RETIRENT_TOUJOURS_LES_ARCHIVES = [
    "BaseBillet.Price",
    "fedow_public.AssetFedowPublic",
    "fedow_core.Asset",
]


def test_chaque_modele_archivable_a_un_filtre_archive_dans_l_admin():
    """Une nouvelle vue admin sur un modèle archivable doit cacher les archivés.
    / Any new admin view on an archivable model must hide archived objects."""
    from Administration.admin.filtres import ArchiveFilter
    from Administration.admin.site import staff_admin_site
    from Administration.admin_tenant import EventArchiveFilter

    vues_sans_filtre = []
    for modele, vue_admin in staff_admin_site._registry.items():
        noms_des_champs = [champ.name for champ in modele._meta.get_fields()]
        modele_archivable = "archive" in noms_des_champs or "archived" in noms_des_champs
        if not modele_archivable:
            continue
        if modele._meta.label in VUES_QUI_RETIRENT_TOUJOURS_LES_ARCHIVES:
            continue

        a_un_filtre_archive = False
        for filtre in vue_admin.list_filter:
            if isinstance(filtre, type) and issubclass(
                filtre, (ArchiveFilter, EventArchiveFilter)
            ):
                a_un_filtre_archive = True
        if not a_un_filtre_archive:
            vues_sans_filtre.append(modele._meta.label)

    assert vues_sans_filtre == []
