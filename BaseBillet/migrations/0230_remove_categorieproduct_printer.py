"""
Supprime CategorieProduct.printer.
/ Removes CategorieProduct.printer.

L'imprimante de preparation depend maintenant de la categorie ET du point de vente :
laboutik.ImprimanteDeCategorie. La migration laboutik 0003 recopie d'abord les
imprimantes existantes. Elle doit donc passer AVANT cette suppression.
/ laboutik 0003 copies the existing printers first, so it must run before this removal.
"""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("BaseBillet", "0229_alter_event_full_url"),
        ("laboutik", "0003_imprimante_de_categorie"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="categorieproduct",
            name="printer",
        ),
    ]
