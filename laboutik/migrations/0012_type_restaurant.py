"""
Le type « Restaurant » remplace les cases « Service direct » et « Accepte les commandes ».
/ The "Restaurant" type replaces the "Direct service" and "Accepts orders" checkboxes.

LOCALISATION : laboutik/migrations/0012_type_restaurant.py

La valeur « V » s'appelle maintenant « Restaurant ». C'est le type qui decide si la
caisse montre la grille des tables. Les deux cases restent en base : l'ancien code les
lit jusqu'au redemarrage du serveur.
/ Value "V" is now labelled "Restaurant" and alone decides the table mode. Both columns
  stay: the old code reads them until the server restarts.
"""

from django.db import connection, migrations, models


def donner_le_type_restaurant(apps, schema_editor):
    # PointDeVente est une TENANT_APP : sa table n'existe pas dans le schema public.
    # / PointDeVente is a TENANT_APP: no table in the public schema.
    if connection.schema_name == "public":
        return

    PointDeVente = apps.get_model("laboutik", "PointDeVente")

    # L'ordre des deux etapes compte. L'etape 1 remet en Direct les anciens « V » sans
    # tables. L'etape 2 cherche des points de vente regles pour les tables : elle ne reprend donc
    # aucun point de vente de l'etape 1.
    # / Order matters: step 2 never picks up what step 1 just changed.

    # Etape 1 : un ancien « V » (Avance) sans aucun reglage de tables devient Direct.
    # / Step 1: an old "V" (Advanced) with no table setting becomes Direct.
    nombre_devenus_direct = PointDeVente.objects.filter(
        comportement="V",
        service_direct=True,
        accepte_commandes=False,
    ).update(comportement="D")

    # Etape 2 : un point de vente qui accepte les commandes, ou qui n'est pas en service
    # direct, devient Restaurant. Le type « A » (Adhesions) se comporte comme Direct.
    # Le type « T » (Billetterie) ne change pas : il perdrait les tarifs des evenements.
    # / Step 2: a Direct or Memberships POS with any table setting becomes Restaurant.
    #   Ticketing is left alone: it would lose its event prices.
    nombre_devenus_restaurant = PointDeVente.objects.filter(
        models.Q(accepte_commandes=True) | models.Q(service_direct=False),
        comportement__in=["D", "A"],
    ).update(comportement="V")

    if nombre_devenus_direct or nombre_devenus_restaurant:
        print(
            f"  -> [{connection.schema_name}] "
            f"{nombre_devenus_restaurant} point(s) de vente Restaurant, "
            f"{nombre_devenus_direct} ancien(s) Avance remis en Direct"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("laboutik", "0011_compte_avances_sur_additions"),
    ]

    operations = [
        migrations.AlterField(
            model_name="pointdevente",
            name="comportement",
            field=models.CharField(
                choices=[
                    ("D", "Direct"),
                    ("A", "Memberships"),
                    ("C", "Cashless"),
                    ("T", "Ticketing"),
                    ("V", "Restaurant"),
                    ("I", "Connected tap"),
                ],
                default="D",
                help_text=(
                    "Direct : vend les produits choisis. "
                    "Billetterie : ajoute les tarifs des événements à venir. "
                    "Restaurant : ouvre la caisse sur la grille des tables."
                ),
                max_length=1,
                verbose_name="POS type",
            ),
        ),
        migrations.RunPython(
            donner_le_type_restaurant,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
