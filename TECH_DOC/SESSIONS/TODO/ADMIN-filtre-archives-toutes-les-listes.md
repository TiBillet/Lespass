# Admin : cacher les objets archivés dans toutes les listes

**Statut :** codé et testé le 2026-12-22, puis **annulé le même jour**, avant tout commit. Un autre
développeur travaille sur les mêmes fichiers. À reprendre **une fois son merge fait**.

## Le besoin
Dans l'admin, une liste ne doit pas montrer les objets archivés. On les voit seulement en
choisissant « Archivés » ou « Tous » dans le filtre « Archivé ».

Les billets, pass, adhésions et ressources le font déjà, avec `ProductArchiveFilter`
(`Administration/admin/products.py`).

## Les listes à corriger

| Liste | Vue admin | Champ | Situation au 2026-12-22 |
|---|---|---|---|
| Articles de caisse | `POSProductAdmin` | `archive` | aucun filtre |
| Fûts | `FutProductAdmin` | `archive` | aucun filtre |
| Applications de scan | `ScanAppAdmin` | `archive` | aucun filtre |
| Financements participatifs | `InitiativeAdmin` | `archived` | aucun filtre |
| Tables | `TableAdmin` | `archive` | filtre Oui/Non, archivées visibles par défaut |
| Terminaux | `TerminalAdmin` | `archived` | filtre Oui/Non, archivés visibles par défaut |
| Bornes | `BorneAdmin` | `archived` | filtre Oui/Non, archivées visibles par défaut |

## La solution retenue
- Déplacer `ProductArchiveFilter` dans `Administration/admin/filtres.py`, sous le nom
  `ArchiveFilter` : il ne sert plus seulement aux produits.
- Ajouter `ArchivedFilter`, le même filtre pour les modèles dont le champ s'appelle `archived`.
- Brancher l'un ou l'autre dans le `list_filter` des sept vues.
- Ne pas filtrer dans `get_queryset` : la fiche d'un objet archivé deviendrait inaccessible.
- Un test parcourt toutes les vues admin et échoue si un modèle archivable n'a pas le filtre.

## Laissé tel quel, exprès
- **Tarifs** (`PriceAdmin`) : archiver un tarif équivaut à le supprimer.
- **Monnaies** (`AssetAdmin`, dans `admin_tenant.py` et `fedow_core/admin.py`) : `get_queryset`
  retire toujours les archivées. Dans `fedow_core`, le filtre `archive` ne sert donc à rien.
- **Événements** : ils ont déjà `EventArchiveFilter`.

## À savoir
- Clôturer un financement participatif l'archive (`crowds/views.py`). Les projets clôturés
  quitteront donc la liste par défaut.

## Résultat des tests avant l'annulation
- Nouveau fichier de test : 22 réussis. Filtre neutralisé exprès : échec sur les 7 listes.
- Tests admin et voisins : 980 réussis, 1 échec sans rapport
  (`test_filet_charge_le_plan_si_aucun_compte` ne connaît pas le moyen `RS`, commit `38db13375`).
- Non fait : vérification dans le navigateur, capture pour le CHANGELOG, tests E2E, suite complète.

## Reprendre
1. Vérifier après le merge que les sept listes ont encore le défaut, et si `ProductArchiveFilter`
   existe toujours.
2. Copier le bloc ci-dessous dans un fichier `archives.patch`, hors du dépôt.
3. Essai à blanc, depuis la racine : `patch -p1 --dry-run < archives.patch`.
4. Si tout passe : la même commande sans `--dry-run`. Sinon, refaire les changements à la main.
5. Mettre à jour la date et le nom du fichier CHANGELOG.
6. Lancer `manage.py check`, le nouveau test et les tests admin, puis prendre la capture.

## Le patch complet
Il contient le code, le test et le CHANGELOG. Base : commit `7220792e4`.

~~~~diff
diff -ruN a/Administration/admin/filtres.py b/Administration/admin/filtres.py
--- a/Administration/admin/filtres.py	2026-12-22 10:01:30.823310141 +0100
+++ b/Administration/admin/filtres.py	2026-12-22 10:01:30.824963287 +0100
@@ -9,8 +9,10 @@
 / Never import from admin_tenant.py here: it would be a circular import.
 """
 
+from django.contrib import admin
 from django.core.exceptions import ValidationError
 from django.core.validators import EMPTY_VALUES
+from django.utils.translation import gettext_lazy as _
 from unfold.contrib.filters.admin import RangeDateTimeFilter
 from unfold.utils import parse_datetime_str
 
@@ -66,3 +68,51 @@
             return queryset.filter(**filters)
         except (ValueError, ValidationError):
             return None
+
+
+class ArchiveFilter(admin.SimpleListFilter):
+    """
+    Filtre « Archivé » : la liste cache les objets archivés, sauf si on les demande.
+    / "Archived" filter: the list hides archived objects unless asked for.
+
+    LOCALISATION : Administration/admin/filtres.py
+
+    - aucun choix : seulement les objets non archivés ;
+    - « Archivés » : seulement les objets archivés ;
+    - « Tous » : les deux.
+
+    Pour un modèle dont le champ s'appelle `archive`. Si le champ s'appelle `archived`,
+    utiliser ArchivedFilter, plus bas.
+    / For models whose field is named `archive`. See ArchivedFilter for `archived`.
+    """
+
+    title = _("Archivé")
+    parameter_name = "archive"
+    nom_du_champ = "archive"
+
+    def lookups(self, request, model_admin):
+        return [
+            ("yes", _("Archivés")),
+            ("all", _("Tous")),
+        ]
+
+    def queryset(self, request, queryset):
+        objets_archives_seulement = {self.nom_du_champ: True}
+        value = self.value()
+        if value is None:
+            return queryset.exclude(**objets_archives_seulement)
+        if value == "yes":
+            return queryset.filter(**objets_archives_seulement)
+        return queryset
+
+
+class ArchivedFilter(ArchiveFilter):
+    """
+    Le même filtre, pour un modèle dont le champ s'appelle `archived`.
+    / Same filter, for models whose field is named `archived`.
+
+    LOCALISATION : Administration/admin/filtres.py
+    """
+
+    parameter_name = "archived"
+    nom_du_champ = "archived"
diff -ruN a/Administration/admin/laboutik.py b/Administration/admin/laboutik.py
--- a/Administration/admin/laboutik.py	2026-12-22 10:01:30.823539490 +0100
+++ b/Administration/admin/laboutik.py	2026-12-22 10:01:30.825114766 +0100
@@ -24,6 +24,7 @@
 # d'Unfold plus le placeholder de recherche tire de search_fields.
 # / Project ModelAdmin: Unfold's, plus the search placeholder.
 from Administration.admin.base import ModelAdmin, SingletonAdmin
+from Administration.admin.filtres import ArchivedFilter, ArchiveFilter
 from unfold.admin import TabularInline
 from unfold.contrib.filters.admin import RelatedDropdownFilter
 from unfold.decorators import display, action
@@ -727,7 +728,7 @@
         'printer', 'lecteur_de_carte', 'archived',
     )
     list_select_related = ('term_user', 'printer', 'tpe')
-    list_filter = ['terminal_role', 'archived']
+    list_filter = ['terminal_role', ArchivedFilter]
     search_fields = ['name']
 
     # Le compte de l'appareil est en LECTURE SEULE. Il est pose par l'appairage (le claim),
@@ -1436,7 +1437,7 @@
     """
     form = TableAdminForm
     list_display = ('name', 'categorie', 'poids', 'statut', 'archive')
-    list_filter = ['categorie', 'archive']
+    list_filter = ['categorie', ArchiveFilter]
     search_fields = ['name']
     ordering = ('poids', 'name')
     fields = ('name', 'categorie', 'poids', 'archive')
diff -ruN a/Administration/admin/products.py b/Administration/admin/products.py
--- a/Administration/admin/products.py	2026-12-22 10:01:30.823818923 +0100
+++ b/Administration/admin/products.py	2026-12-22 10:01:30.825314657 +0100
@@ -20,6 +20,7 @@
 # d'Unfold plus le placeholder de recherche tire de search_fields.
 # / Project ModelAdmin: Unfold's, plus the search placeholder.
 from Administration.admin.base import ModelAdmin
+from Administration.admin.filtres import ArchiveFilter
 from unfold.admin import StackedInline, TabularInline
 from unfold.components import register_component, BaseComponent
 from unfold.contrib.filters.admin import ChoicesDropdownFilter, RelatedDropdownFilter
@@ -1385,27 +1386,6 @@
     return autres_produits_non_archives_du_meme_nom.exists()
 
 
-class ProductArchiveFilter(admin.SimpleListFilter):
-    title = _("Archivé")
-    parameter_name = "archive"
-
-    def lookups(self, request, model_admin):
-        return [
-            ("yes", _("Archivés")),
-            ("all", _("Tous")),
-        ]
-
-    def queryset(self, request, queryset):
-        value = self.value()
-        if value is None:
-            return queryset.exclude(archive=True)
-        if value == "yes":
-            return queryset.filter(archive=True)
-        if value == "all":
-            return queryset
-        return queryset
-
-
 @admin.register(Product, site=staff_admin_site)
 class ProductAdmin(ModelAdmin):
     compressed_fields = True  # Default: False
@@ -1457,7 +1437,7 @@
         "categorie_article",
         "poids",
     )
-    list_filter = ["publish", "categorie_article", ProductArchiveFilter]
+    list_filter = ["publish", "categorie_article", ArchiveFilter]
     search_fields = ["name"]
 
     # Pour les bouton en haut de la vue change
@@ -1798,7 +1778,7 @@
         ]
 
         # Get the archived filter value
-        filter_param = request.GET.get(ProductArchiveFilter.parameter_name, None)
+        filter_param = request.GET.get(ArchiveFilter.parameter_name, None)
 
         # Check the archived filter status
         if filter_param == "yes":
@@ -2175,7 +2155,7 @@
     form = TicketProductForm
     inlines = [TicketPriceInline, ProductFormFieldInline]
 
-    list_filter = ["publish", ProductArchiveFilter]  # categorie_article inutile, deja filtre
+    list_filter = ["publish", ArchiveFilter]  # categorie_article inutile, deja filtre
 
     # Onglet « Badges » (app openbadge), seulement si le module est actif.
     # / "Badges" tab (openbadge app), only when the module is on.
@@ -2199,7 +2179,7 @@
     # / Events first: the price derives from them.
     inlines = [EvenementDuPassInline, PassPriceInline, ProductFormFieldInline]
 
-    list_filter = ["publish", ProductArchiveFilter]
+    list_filter = ["publish", ArchiveFilter]
 
     # Sans les champs réservés aux adhésions : descriptions, texte du bouton d'adhésion,
     # lien vers les mentions légales. Sans le maximum par personne du produit : celui du
@@ -2311,7 +2291,7 @@
     changeform_help_text = HELP_MESSAGES_DICT["ADHESION_PRODUIT"]["changeform_help_text"]
     changeform_help_url = HELP_MESSAGES_DICT["ADHESION_PRODUIT"]["changeform_help_url"]
 
-    list_filter = ["publish", ProductArchiveFilter]  # categorie_article inutile, deja filtre
+    list_filter = ["publish", ArchiveFilter]  # categorie_article inutile, deja filtre
 
     # Onglet « Badges » (app openbadge), seulement si le module est actif.
     # / "Badges" tab (openbadge app), only when the module is on.
@@ -2370,7 +2350,7 @@
     )
     list_display = ("name",)
     ordering = ("name",)
-    list_filter = [ProductArchiveFilter]  # categorie_article inutile, deja filtre
+    list_filter = [ArchiveFilter]  # categorie_article inutile, deja filtre
     # Pas de get_queryset : ResourceProduct.objects (ResourceProductManager) filtre deja.
     # / No get_queryset: ResourceProduct.objects (ResourceProductManager) already filters.
 
@@ -2738,6 +2718,9 @@
         ("methode_caisse", ChoicesDropdownFilter),
         ("categorie_pos", RelatedDropdownFilter),
         EtatStockFilter,
+        # Cache les articles archivés, sauf si on les demande dans le filtre.
+        # / Hides archived products unless the filter asks for them.
+        ArchiveFilter,
     ]
     search_fields = ["name"]
 
@@ -3197,7 +3180,9 @@
         "publish",
     )
 
-    list_filter = ["publish", EtatStockFilter]
+    # ArchiveFilter cache les fûts archivés, sauf si on les demande dans le filtre.
+    # / ArchiveFilter hides archived kegs unless the filter asks for them.
+    list_filter = ["publish", EtatStockFilter, ArchiveFilter]
     search_fields = ["name"]
 
     def get_fieldsets(self, request, obj=None):
diff -ruN a/Administration/admin_tenant.py b/Administration/admin_tenant.py
--- a/Administration/admin_tenant.py	2026-12-22 10:01:30.824565651 +0100
+++ b/Administration/admin_tenant.py	2026-12-22 10:01:30.826026689 +0100
@@ -128,7 +128,7 @@
 # d'Unfold plus le placeholder de recherche tire de search_fields.
 # / Project ModelAdmin: Unfold's, plus the search placeholder.
 from Administration.admin.base import ModelAdmin, SingletonAdmin
-from Administration.admin.filtres import RangeDateTimeFilterWithTimeZone
+from Administration.admin.filtres import ArchivedFilter, ArchiveFilter, RangeDateTimeFilterWithTimeZone
 from unfold.admin import TabularInline
 from unfold.components import register_component, BaseComponent
 from unfold.contrib.filters.admin import (
@@ -394,6 +394,8 @@
         'archive',
     ]
 
+    list_filter = [ArchiveFilter]
+
     fields = [
         'name',
         'archive',
@@ -8137,7 +8139,7 @@
     # Filtre en liste déroulante avec recherche (Unfold), envoyé par le bouton « Filtrer ».
     # Une liste de liens devient illisible dès qu'il y a beaucoup de choix.
     # / Searchable dropdown filter (Unfold), sent by the "Filter" button.
-    list_filter = ("created_at", ("tags", RelatedDropdownFilter))
+    list_filter = ("created_at", ("tags", RelatedDropdownFilter), ArchivedFilter)
     search_fields = ("name", "description", "tags__name")
     date_hierarchy = "created_at"
     inlines = [VoteInline, BudgetItemInline, ContributionInline, ParticipationInline]
diff -ruN a/CHANGELOG/2026-12-22-articles-de-caisse-archives-caches.md b/CHANGELOG/2026-12-22-articles-de-caisse-archives-caches.md
--- a/CHANGELOG/2026-12-22-articles-de-caisse-archives-caches.md	1970-01-01 01:00:00.000000000 +0100
+++ b/CHANGELOG/2026-12-22-articles-de-caisse-archives-caches.md	2026-12-22 10:01:30.826307549 +0100
@@ -0,0 +1,33 @@
+# Objets archivés cachés dans les listes de l'admin / Archived objects hidden in admin lists
+
+**Date :** 2026-12-22
+**Migration :** Non
+**Documentation :** https://doc.tibillet.coop/docs/creer-des-articles
+
+## Résumé / Summary
+
+**Quoi / What :** Dans l'admin, les listes des articles de caisse, fûts, tables, terminaux, bornes, applications de scan et financements participatifs n'affichent plus les objets archivés. Pour les voir, on choisit « Archivés » ou « Tous » dans le filtre « Archivé ». / In the admin, the lists of POS products, kegs, tables, terminals, kiosks, scan apps and crowdfunding projects no longer show archived objects. Pick "Archived" or "All" in the filter to see them.
+
+**Pourquoi / Why :** Les listes des billets, adhésions et ressources fonctionnent déjà ainsi. / The ticket, membership and resource lists already work this way.
+
+### Fichiers modifiés / Modified files
+
+| Fichier / File | Changement / Change |
+|---|---|
+| `Administration/admin/filtres.py` | `ArchiveFilter` (champ `archive`, remplace `ProductArchiveFilter`) et `ArchivedFilter` (champ `archived`) |
+| `Administration/admin/products.py` | Filtre ajouté aux articles de caisse et aux fûts |
+| `Administration/admin/laboutik.py` | Filtre sur les terminaux et les tables |
+| `Administration/admin_tenant.py` | Filtre sur les applications de scan et les financements participatifs |
+| `kiosk/admin.py` | Filtre sur les bornes |
+| `TECH_DOC/SKILLS/unfold/SKILL.md` | Nouveau nom du filtre dans les exemples |
+| `tests/pytest/test_admin_objets_archives_caches.py` | Nouveau : les 7 listes, plus un contrôle de toutes les vues admin |
+
+---
+
+## Comment tester (à la main) / Manual test
+
+Pour chaque liste (articles de caisse, fûts, tables, terminaux, bornes, applications de scan, financements participatifs) :
+
+1. Archiver un objet : il disparaît de la liste.
+2. Ouvrir les filtres, choisir « Archivés », puis « Filtrer » : seuls les objets archivés sont affichés.
+3. Choisir « Tous » : les objets actifs et archivés sont affichés.
diff -ruN a/kiosk/admin.py b/kiosk/admin.py
--- a/kiosk/admin.py	2026-12-22 10:01:30.823914202 +0100
+++ b/kiosk/admin.py	2026-12-22 10:01:30.825389763 +0100
@@ -21,6 +21,7 @@
 # d'Unfold plus le placeholder de recherche tire de search_fields.
 # / Project ModelAdmin: Unfold's, plus the search placeholder.
 from Administration.admin.base import ModelAdmin
+from Administration.admin.filtres import ArchivedFilter
 
 from Administration.admin_tenant import staff_admin_site
 from ApiBillet.permissions import TenantAdminPermissionWithRequest
@@ -164,7 +165,7 @@
     list_display = (
         "name", "etat_de_l_appairage", "printer", "lecteur_de_carte", "archived",
     )
-    list_filter = ["archived"]
+    list_filter = [ArchivedFilter]
 
     def save_model(self, request, obj, form, change):
         """
diff -ruN a/TECH_DOC/SKILLS/unfold/SKILL.md b/TECH_DOC/SKILLS/unfold/SKILL.md
--- a/TECH_DOC/SKILLS/unfold/SKILL.md	2026-12-22 10:01:30.823996422 +0100
+++ b/TECH_DOC/SKILLS/unfold/SKILL.md	2026-12-22 10:01:30.825486637 +0100
@@ -335,7 +335,7 @@
         return queryset.filter(some_field=False)
 ```
 
-Exemples réels : `ProductArchiveFilter`, `MembershipStatusFilter`, `EventFutureFilter`.
+Exemples réels : `ArchiveFilter` / `ArchivedFilter` (`Administration/admin/filtres.py`), `MembershipStatusFilter`, `EventFutureFilter`.
 
 ---
 
diff -ruN a/tests/pytest/test_admin_objets_archives_caches.py b/tests/pytest/test_admin_objets_archives_caches.py
--- a/tests/pytest/test_admin_objets_archives_caches.py	1970-01-01 01:00:00.000000000 +0100
+++ b/tests/pytest/test_admin_objets_archives_caches.py	2026-12-22 10:01:30.826269042 +0100
@@ -0,0 +1,165 @@
+"""
+Dans l'admin, les listes cachent les objets archivés.
+On les voit seulement en les demandant dans le filtre « Archivé ».
+/ In the admin, lists hide archived objects unless the filter asks for them.
+
+LOCALISATION : tests/pytest/test_admin_objets_archives_caches.py
+
+Code testé / Tested code : Administration/admin/filtres.py
+- ArchiveFilter (champ `archive`)
+- ArchivedFilter (champ `archived`)
+
+Lancer / Run : make test ARGS="tests/pytest/test_admin_objets_archives_caches.py"
+"""
+
+import uuid
+
+import pytest
+from django.urls import reverse
+from django_tenants.utils import tenant_context
+
+pytestmark = pytest.mark.django_db
+
+
+def creer_un_article_de_caisse(nom, est_archive):
+    from BaseBillet.models import Product
+
+    return Product.objects.create(
+        name=nom, methode_caisse=Product.VENTE, archive=est_archive
+    )
+
+
+def creer_un_fut(nom, est_archive):
+    from BaseBillet.models import Product
+
+    return Product.objects.create(
+        name=nom, categorie_article=Product.FUT, archive=est_archive
+    )
+
+
+def creer_une_table(nom, est_archive):
+    from laboutik.models import Table
+
+    return Table.objects.create(name=nom, archive=est_archive)
+
+
+def creer_une_application_de_scan(nom, est_archive):
+    from BaseBillet.models import ScanApp
+
+    return ScanApp.objects.create(name=nom, archive=est_archive)
+
+
+def creer_un_terminal(nom, est_archive):
+    from laboutik.models import Terminal
+
+    return Terminal.objects.create(name=nom, archived=est_archive)
+
+
+def creer_une_borne(nom, est_archive):
+    from AuthBillet.models import TibilletUser
+    from laboutik.models import Terminal
+
+    return Terminal.objects.create(
+        name=nom, terminal_role=TibilletUser.ROLE_KIOSQUE, archived=est_archive
+    )
+
+
+def creer_un_financement_participatif(nom, est_archive):
+    from crowds.models import Initiative
+
+    return Initiative.objects.create(name=nom, archived=est_archive)
+
+
+@pytest.mark.parametrize(
+    "valeur_du_filtre, objet_actif_visible, objet_archive_visible",
+    [
+        (None, True, False),
+        ("yes", False, True),
+        ("all", True, True),
+    ],
+)
+@pytest.mark.parametrize(
+    "nom_de_la_liste, parametre_du_filtre, creer_un_objet",
+    [
+        ("BaseBillet_posproduct", "archive", creer_un_article_de_caisse),
+        ("BaseBillet_futproduct", "archive", creer_un_fut),
+        ("laboutik_table", "archive", creer_une_table),
+        ("BaseBillet_scanapp", "archive", creer_une_application_de_scan),
+        ("laboutik_terminal", "archived", creer_un_terminal),
+        ("kiosk_borne", "archived", creer_une_borne),
+        ("crowds_initiative", "archived", creer_un_financement_participatif),
+    ],
+)
+def test_les_objets_archives_ne_sont_visibles_que_par_le_filtre(
+    admin_client,
+    tenant,
+    nom_de_la_liste,
+    parametre_du_filtre,
+    creer_un_objet,
+    valeur_du_filtre,
+    objet_actif_visible,
+    objet_archive_visible,
+):
+    """Sans filtre : actifs seuls. « Archivés » : archivés seuls. « Tous » : les deux.
+    / No filter: active only. "yes": archived only. "all": both."""
+    mot_unique = uuid.uuid4().hex[:8]
+    parametres = {}
+    if valeur_du_filtre is not None:
+        parametres[parametre_du_filtre] = valeur_du_filtre
+
+    with tenant_context(tenant):
+        objet_actif = creer_un_objet(f"Actif {mot_unique}", est_archive=False)
+        objet_archive = creer_un_objet(f"Rangé {mot_unique}", est_archive=True)
+        reponse = admin_client.get(
+            reverse(f"staff_admin:{nom_de_la_liste}_changelist"), parametres
+        )
+
+        # L'admin redirige (302) quand il ne connaît pas un paramètre de filtre.
+        # / The admin redirects (302) on an unknown filter parameter.
+        assert reponse.status_code == 200
+
+        # `queryset` contient toute la liste filtrée, sans la pagination.
+        # / `queryset` holds the whole filtered list, without pagination.
+        objets_de_la_liste = reponse.context["cl"].queryset
+        actif_est_visible = objets_de_la_liste.filter(pk=objet_actif.pk).exists()
+        archive_est_visible = objets_de_la_liste.filter(pk=objet_archive.pk).exists()
+
+    assert actif_est_visible == objet_actif_visible
+    assert archive_est_visible == objet_archive_visible
+
+
+# Ces vues admin ne montrent jamais les objets archivés : leur get_queryset les retire.
+# / These admin views never show archived objects: get_queryset removes them.
+VUES_QUI_RETIRENT_TOUJOURS_LES_ARCHIVES = [
+    "BaseBillet.Price",
+    "fedow_public.AssetFedowPublic",
+    "fedow_core.Asset",
+]
+
+
+def test_chaque_modele_archivable_a_un_filtre_archive_dans_l_admin():
+    """Une nouvelle vue admin sur un modèle archivable doit cacher les archivés.
+    / Any new admin view on an archivable model must hide archived objects."""
+    from Administration.admin.filtres import ArchiveFilter
+    from Administration.admin.site import staff_admin_site
+    from Administration.admin_tenant import EventArchiveFilter
+
+    vues_sans_filtre = []
+    for modele, vue_admin in staff_admin_site._registry.items():
+        noms_des_champs = [champ.name for champ in modele._meta.get_fields()]
+        modele_archivable = "archive" in noms_des_champs or "archived" in noms_des_champs
+        if not modele_archivable:
+            continue
+        if modele._meta.label in VUES_QUI_RETIRENT_TOUJOURS_LES_ARCHIVES:
+            continue
+
+        a_un_filtre_archive = False
+        for filtre in vue_admin.list_filter:
+            if isinstance(filtre, type) and issubclass(
+                filtre, (ArchiveFilter, EventArchiveFilter)
+            ):
+                a_un_filtre_archive = True
+        if not a_un_filtre_archive:
+            vues_sans_filtre.append(modele._meta.label)
+
+    assert vues_sans_filtre == []
~~~~
