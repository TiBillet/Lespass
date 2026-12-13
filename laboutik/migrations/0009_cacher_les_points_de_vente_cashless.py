"""
Cache les points de vente Cashless existants.
/ Hides the existing Cashless points of sale.

LOCALISATION : laboutik/migrations/0009_cacher_les_points_de_vente_cashless.py

Le type Cashless n'est plus utilise : les recharges et le vidage de carte se font
depuis le bouton « check carte », sur tous les points de vente. On coche « cache »
sur les points de vente Cashless : la caisse ne les propose plus. On ne les supprime
pas : des ventes passees y sont rattachees (compta).
/ The Cashless type is no longer used ("check card" replaces it). Existing Cashless
  POS are hidden, not deleted: past sales point to them.
"""

from django.db import connection, migrations


def cacher_les_points_de_vente_cashless(apps, schema_editor):
    # PointDeVente est une TENANT_APP : sa table n'existe pas dans le schema public.
    # / PointDeVente is a TENANT_APP: no table in the public schema.
    if connection.schema_name == "public":
        return

    PointDeVente = apps.get_model("laboutik", "PointDeVente")
    nombre_de_points_de_vente_caches = PointDeVente.objects.filter(
        comportement="C",
        hidden=False,
    ).update(hidden=True)

    if nombre_de_points_de_vente_caches:
        print(
            f"  -> [{connection.schema_name}] "
            f"{nombre_de_points_de_vente_caches} point(s) de vente Cashless cache(s)"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("laboutik", "0008_mode_recharge_aide_carte_obligatoire"),
    ]

    operations = [
        migrations.RunPython(
            cacher_les_points_de_vente_cashless,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
