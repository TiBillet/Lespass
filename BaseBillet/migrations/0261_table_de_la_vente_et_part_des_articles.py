"""
Caisse LaBoutik : table de la vente, part des articles, fin de l'imprimante par
categorie.
/ LaBoutik register: sale's table, articles share, end of the per-category printer.

LOCALISATION : BaseBillet/migrations/0261_table_de_la_vente_et_part_des_articles.py

1. CategorieProduct.printer est supprime. L'imprimante de preparation se regle
   maintenant par categorie ET par point de vente (laboutik.ImprimanteDeCategorie).
2. Vente.table : la table du restaurant qui porte la vente (vente en pause).
3. Nouveau modele PartDesArticles : quels articles d'une vente en pause un
   reglement a payes, et en quelle quantite.

ORDRE OBLIGATOIRE : cette migration passe APRES laboutik 0010. laboutik 0010 recopie
CategorieProduct.printer dans ImprimanteDeCategorie : le champ doit encore exister.
/ MANDATORY ORDER: runs AFTER laboutik 0010, which copies CategorieProduct.printer.
"""

import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("BaseBillet", "0260_texte_mail_adhesion_par_produit"),
        # La copie des imprimantes lit CategorieProduct.printer : elle passe avant.
        # / The printer copy reads CategorieProduct.printer: it runs first.
        ("laboutik", "0010_imprimante_de_categorie_et_suppression_des_commandes"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="categorieproduct",
            name="printer",
        ),
        migrations.AddField(
            model_name="vente",
            name="table",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="ventes",
                to="laboutik.table",
                verbose_name="Table",
            ),
        ),
        migrations.CreateModel(
            name="PartDesArticles",
            fields=[
                (
                    "uuid",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("quantite", models.PositiveIntegerField(verbose_name="Quantité")),
                (
                    "ligne",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="parts_des_articles",
                        to="BaseBillet.lignearticle",
                        verbose_name="Article",
                    ),
                ),
                (
                    "reglement",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="parts_des_articles",
                        to="BaseBillet.reglement",
                        verbose_name="Règlement",
                    ),
                ),
            ],
            options={
                "verbose_name": "Part des articles",
                "verbose_name_plural": "Parts des articles",
            },
        ),
        migrations.AddConstraint(
            model_name="partdesarticles",
            constraint=models.CheckConstraint(
                check=models.Q(("quantite__gt", 0)),
                name="part_des_articles_quantite_positive",
            ),
        ),
    ]
