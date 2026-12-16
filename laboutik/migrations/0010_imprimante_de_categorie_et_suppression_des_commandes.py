"""
Imprimante de preparation par categorie ET par point de vente. Suppression des
anciennes commandes de table.
/ Preparation printer per category AND per point of sale. Removal of the old table
orders.

LOCALISATION : laboutik/migrations/0010_imprimante_de_categorie_et_suppression_des_commandes.py

1. Nouveau modele ImprimanteDeCategorie (categorie, point de vente, imprimante).
2. Reprise des donnees : chaque categorie qui avait une imprimante
   (CategorieProduct.printer) la garde, pour chaque point de vente qui propose cette
   categorie.
3. Suppression de CommandeSauvegarde et ArticleCommandeSauvegarde. Les ventes en
   pause utilisent maintenant Vente.table et PartDesArticles (BaseBillet 0261).

CategorieProduct.printer est supprime ensuite, par BaseBillet 0261.
/ CategorieProduct.printer is removed afterwards, by BaseBillet 0261.
"""

import uuid

import django.db.models.deletion
from django.db import connection, migrations, models


def recopier_les_imprimantes_par_point_de_vente(apps, schema_editor):
    """
    Recopie CategorieProduct.printer vers ImprimanteDeCategorie.
    / Copies CategorieProduct.printer into ImprimanteDeCategorie.

    IMPORTANT : ces tables sont des TENANT_APPS. Elles n'existent pas dans le schema
    public. On ne fait rien dans public.
    / TENANT_APPS tables: nothing to do in the public schema.

    Un point de vente « propose » une categorie si un de ses produits est dans
    cette categorie. C'est la meme regle que les boutons de categorie de la caisse
    (laboutik/views.py, _construire_donnees_categories).
    Les autres points de vente n'ont pas de ligne : rien ne change pour eux, puisque
    leurs articles ne viennent pas de cette categorie.
    / A point of sale offers a category when one of its products is in it.
    """
    schema_courant = connection.schema_name
    if schema_courant == "public":
        return

    CategorieProduct = apps.get_model("BaseBillet", "CategorieProduct")
    PointDeVente = apps.get_model("laboutik", "PointDeVente")
    ImprimanteDeCategorie = apps.get_model("laboutik", "ImprimanteDeCategorie")

    # Une ligne par point de vente qui propose la categorie.
    # / One row per point of sale offering the category.
    nombre_de_lignes_creees = 0
    categories_avec_imprimante = CategorieProduct.objects.filter(printer__isnull=False)
    for categorie in categories_avec_imprimante:
        points_de_vente_qui_proposent_la_categorie = PointDeVente.objects.filter(
            products__categorie_pos=categorie
        ).distinct()
        for point_de_vente in points_de_vente_qui_proposent_la_categorie:
            _ligne, ligne_creee = ImprimanteDeCategorie.objects.get_or_create(
                categorie=categorie,
                point_de_vente=point_de_vente,
                defaults={"printer_id": categorie.printer_id},
            )
            if ligne_creee:
                nombre_de_lignes_creees += 1

    if nombre_de_lignes_creees:
        print(
            f"  -> [{schema_courant}] "
            f"{nombre_de_lignes_creees} imprimante(s) de categorie creee(s)"
        )


class Migration(migrations.Migration):
    dependencies = [
        # CategorieProduct.printer existe encore a 0260 : la reprise le lit.
        # BaseBillet 0261 le supprime APRES cette migration.
        # / CategorieProduct.printer still exists at 0260: the copy reads it.
        ("BaseBillet", "0260_texte_mail_adhesion_par_produit"),
        ("laboutik", "0009_cacher_les_points_de_vente_cashless"),
    ]

    operations = [
        migrations.CreateModel(
            name="ImprimanteDeCategorie",
            fields=[
                (
                    "uuid",
                    models.UUIDField(
                        db_index=True,
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                        unique=True,
                    ),
                ),
                (
                    "categorie",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="imprimantes_par_point_de_vente",
                        to="BaseBillet.categorieproduct",
                        verbose_name="Catégorie",
                    ),
                ),
                (
                    "point_de_vente",
                    models.ForeignKey(
                        help_text="Les commandes de table saisies depuis ce point de vente.",
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="imprimantes_de_categorie",
                        to="laboutik.pointdevente",
                        verbose_name="Point de vente",
                    ),
                ),
                (
                    "printer",
                    models.ForeignKey(
                        help_text=(
                            "Imprimante qui reçoit les tickets de préparation de cette "
                            "catégorie. Sans ligne pour un point de vente, les articles "
                            "ne partent pas en préparation."
                        ),
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="categories_par_point_de_vente",
                        to="laboutik.printer",
                        verbose_name="Imprimante",
                    ),
                ),
            ],
            options={
                "verbose_name": "Imprimante de préparation",
                "verbose_name_plural": "Imprimantes de préparation",
            },
        ),
        migrations.AddConstraint(
            model_name="imprimantedecategorie",
            constraint=models.UniqueConstraint(
                fields=("categorie", "point_de_vente"),
                name="une_imprimante_par_categorie_et_point_de_vente",
            ),
        ),
        migrations.RunPython(
            recopier_les_imprimantes_par_point_de_vente,
            reverse_code=migrations.RunPython.noop,
        ),
        migrations.RemoveField(
            model_name="commandesauvegarde",
            name="responsable",
        ),
        migrations.RemoveField(
            model_name="commandesauvegarde",
            name="table",
        ),
        migrations.RemoveField(
            model_name="commandesauvegarde",
            name="vente",
        ),
        migrations.DeleteModel(
            name="ArticleCommandeSauvegarde",
        ),
        migrations.DeleteModel(
            name="CommandeSauvegarde",
        ),
    ]
