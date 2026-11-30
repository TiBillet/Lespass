"""
Imprimante de preparation par categorie ET par point de vente.
/ Preparation printer per category AND per point of sale.

1. CommandeSauvegarde.point_de_vente : le point de vente qui a saisi la commande.
2. Nouveau modele ImprimanteDeCategorie (categorie, point de vente, imprimante).
3. Reprise des donnees :
   - les commandes existantes prennent le point de vente de leur vente ;
   - chaque categorie qui avait une imprimante (CategorieProduct.printer) la garde,
     pour chaque point de vente qui propose cette categorie.

CategorieProduct.printer est supprime ensuite, par BaseBillet 0230.
/ CategorieProduct.printer is removed afterwards, by BaseBillet 0230.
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

    Un point de vente « propose » une categorie si :
    - la categorie est dans ses categories, OU
    - un de ses produits est dans cette categorie.
    Les autres points de vente n'ont pas de ligne : rien ne change pour eux, puisque
    leurs articles ne viennent pas de cette categorie.
    """
    schema_courant = connection.schema_name
    if schema_courant == "public":
        return

    CategorieProduct = apps.get_model("BaseBillet", "CategorieProduct")
    PointDeVente = apps.get_model("laboutik", "PointDeVente")
    ImprimanteDeCategorie = apps.get_model("laboutik", "ImprimanteDeCategorie")
    CommandeSauvegarde = apps.get_model("laboutik", "CommandeSauvegarde")

    # 1. Les commandes existantes : le point de vente de leur vente.
    # / Existing orders: the point of sale of their sale.
    nombre_de_commandes_completees = 0
    commandes_sans_point_de_vente = CommandeSauvegarde.objects.filter(
        point_de_vente__isnull=True,
        vente__point_de_vente__isnull=False,
    ).select_related("vente")
    for commande in commandes_sans_point_de_vente:
        commande.point_de_vente_id = commande.vente.point_de_vente_id
        commande.save(update_fields=["point_de_vente"])
        nombre_de_commandes_completees += 1

    # 2. Les imprimantes : une ligne par point de vente qui propose la categorie.
    # / Printers: one row per point of sale offering the category.
    nombre_de_lignes_creees = 0
    categories_avec_imprimante = CategorieProduct.objects.filter(printer__isnull=False)
    for categorie in categories_avec_imprimante:
        points_de_vente_qui_proposent_la_categorie = PointDeVente.objects.filter(
            models.Q(categories=categorie) | models.Q(products__categorie_pos=categorie)
        ).distinct()
        for point_de_vente in points_de_vente_qui_proposent_la_categorie:
            _ligne, ligne_creee = ImprimanteDeCategorie.objects.get_or_create(
                categorie=categorie,
                point_de_vente=point_de_vente,
                defaults={"printer_id": categorie.printer_id},
            )
            if ligne_creee:
                nombre_de_lignes_creees += 1

    if nombre_de_commandes_completees or nombre_de_lignes_creees:
        print(
            f"  -> [{schema_courant}] {nombre_de_commandes_completees} commande(s) "
            f"completee(s), {nombre_de_lignes_creees} imprimante(s) de categorie creee(s)"
        )


class Migration(migrations.Migration):

    dependencies = [
        # CategorieProduct.printer existe encore a 0229 : la reprise le lit.
        # / CategorieProduct.printer still exists at 0229: the copy reads it.
        ("BaseBillet", "0229_alter_event_full_url"),
        ("laboutik", "0002_preparer_chaque_lieu"),
    ]

    operations = [
        migrations.AddField(
            model_name="commandesauvegarde",
            name="point_de_vente",
            field=models.ForeignKey(
                blank=True,
                help_text="Point de vente qui a saisi la commande. Il choisit les imprimantes de préparation.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="commandes_de_table",
                to="laboutik.pointdevente",
                verbose_name="Point de vente",
            ),
        ),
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
                        on_delete=django.db.models.deletion.CASCADE,
                        help_text="Les commandes de table saisies depuis ce point de vente.",
                        related_name="imprimantes_de_categorie",
                        to="laboutik.pointdevente",
                        verbose_name="Point de vente",
                    ),
                ),
                (
                    "printer",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        help_text=(
                            "Imprimante qui reçoit les tickets de préparation de cette catégorie. "
                            "Sans ligne pour un point de vente, les articles ne partent pas en préparation."
                        ),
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
    ]
