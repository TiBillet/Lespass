"""
Migration de données : éteint le financement participatif là où il ne sert pas.
/ Data migration: turns crowdfunding off where it is not used.

LOCALISATION : BaseBillet/migrations/0255_financement_participatif_inutilise.py

Le module « Financement participatif » (`Configuration.module_crowdfunding`) était
allumé par défaut. Beaucoup de lieux l'ont donc allumé sans le vouloir. La catégorie
« Financement participatif » était aussi créée dans chaque lieu par
`laboutik 0002_preparer_chaque_lieu`, même sans aucune contribution. Elle apparaissait
alors dans les écrans de la caisse.
/ The crowdfunding module was on by default, and its category was created in every
venue. Many venues have both without using them.

Un lieu A UN BUDGET CONTRIBUTIF s'il a au moins un projet (`crowds.Initiative`) ou un
financement global (`crowds.GlobalFunding`). Les autres tables de `crowds` (lignes de
budget, contributions, votes, participations) dépendent toutes d'un projet.
/ A venue HAS A CONTRIBUTIVE BUDGET if it has at least one project or global funding.

FLUX, idempotent (la rejouer ne change rien) :
1. Lieu sans budget contributif, module allumé : le module est éteint.
2. Lieu sans budget contributif, module éteint : la catégorie « Financement
   participatif » est supprimée si aucun produit n'y est rangé. Une catégorie qui
   contient un produit est gardée : la supprimer viderait la catégorie du produit
   (`Product.categorie_pos` est en SET_NULL) et changerait son compte comptable.
/ 1. No contributive budget, module on: module turned off.
/ 2. No contributive budget, module off: the category is deleted if it holds no product.

Un lieu qui a un budget contributif garde son module et sa catégorie, quel que soit
leur état.
/ A venue with a contributive budget keeps its module and category.

Dans un schéma neuf (création d'un lieu), la Configuration n'existe pas encore : rien
à faire. Les tables de `BaseBillet` et de `crowds` n'existent pas dans le schéma
`public` : rien à faire non plus.
/ In a new schema the Configuration does not exist yet; public schema: nothing to do.
"""

from django.db import connection, migrations

from laboutik.plan_comptable_par_defaut import NOM_CATEGORIE_FINANCEMENT_PARTICIPATIF


def eteindre_le_financement_participatif_inutilise(apps, schema_editor):
    """
    Éteint le module et supprime la catégorie vide des lieux sans budget contributif.
    / Turns the module off and deletes the empty category in venues without budget.
    """
    schema_courant = connection.schema_name
    if schema_courant == "public":
        return

    Configuration = apps.get_model("BaseBillet", "Configuration")
    CategorieProduct = apps.get_model("BaseBillet", "CategorieProduct")
    Product = apps.get_model("BaseBillet", "Product")
    Initiative = apps.get_model("crowds", "Initiative")
    GlobalFunding = apps.get_model("crowds", "GlobalFunding")

    # La Configuration est un singleton : une ligne par lieu, absente d'un schéma neuf.
    # / The Configuration is a singleton: one row per venue, missing in a new schema.
    configuration_du_lieu = Configuration.objects.first()
    if configuration_du_lieu is None:
        return

    le_lieu_a_un_budget_contributif = (
        Initiative.objects.exists() or GlobalFunding.objects.exists()
    )
    if le_lieu_a_un_budget_contributif:
        return

    # 1. Le module allumé sans budget contributif est éteint.
    # / 1. The module switched on without contributive budget is turned off.
    if configuration_du_lieu.module_crowdfunding:
        configuration_du_lieu.module_crowdfunding = False
        configuration_du_lieu.save(update_fields=["module_crowdfunding"])
        print(f"  -> [{schema_courant}] module financement participatif éteint")

    # 2. La catégorie, seulement si aucun produit n'y est rangé.
    # Son nom n'est pas unique en base : on traite chaque catégorie de ce nom.
    # / 2. The category, only if no product is filed in it. Its name is not unique.
    categories_du_financement_participatif = CategorieProduct.objects.filter(
        name=NOM_CATEGORIE_FINANCEMENT_PARTICIPATIF
    )
    for categorie in categories_du_financement_participatif:
        la_categorie_contient_un_produit = Product.objects.filter(
            categorie_pos=categorie
        ).exists()
        if la_categorie_contient_un_produit:
            continue
        categorie.delete()
        print(
            f"  -> [{schema_courant}] catégorie "
            f"« {NOM_CATEGORIE_FINANCEMENT_PARTICIPATIF} » vide supprimée"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("BaseBillet", "0254_module_crowdfunding_eteint_par_defaut"),
        ("crowds", "0009_libelle_fr_de_la_description"),
        # Supprimer une catégorie avec les modèles historiques suit toutes ses
        # relations. Sans cette dépendance, l'état historique peut encore contenir le
        # lien PointDeVente.categories, retiré par laboutik 0004 : la suppression
        # chercherait alors une table qui n'existe plus.
        # / Deleting a category follows every relation of the historical state: the
        # old PointDeVente.categories link must already be removed (laboutik 0004).
        ("laboutik", "0004_pointdevente_sans_categories"),
    ]

    operations = [
        migrations.RunPython(
            eteindre_le_financement_participatif_inutilise,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
