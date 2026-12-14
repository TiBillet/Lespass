"""
Migration CHANTIER-09 : état de la tireuse, carte gérant, étalonnage en une tirée.
/ CHANTIER-09 migration: tap state, manager card, one-pour calibration.

LOCALISATION : controlvanne/migrations/0005_etat_tireuse_carte_gerant_etalonnage.py

ORDRE :
1. Ajoute TireuseBec.etat, RfidSession.mode et la demande d'étalonnage.
2. Recopie les anciennes valeurs (recopier_l_etat_et_le_mode) :
   - enabled=True → EN_SERVICE, enabled=False → MAINTENANCE ;
   - session is_maintenance → RINCAGE, session is_calibration → ETALONNAGE.
3. Supprime CarteMaintenance, les proxys de maintenance et de calibration,
   et les anciens champs.
Les cartes de maintenance sont supprimées sans reprise : la carte gérant
(ResponsableCaisse en « Mode gérant ») les remplace.
/ Adds the new fields, copies the old values, then removes the old models/fields.
"""

from django.db import connection, migrations, models


def recopier_l_etat_et_le_mode(apps, schema_editor):
    """
    Recopie enabled → etat sur les tireuses, et is_maintenance / is_calibration
    → mode sur les sessions.
    / Copies enabled → etat, and the old session flags → mode.

    TENANT_APP : rien à faire dans le schéma public (les tables n'y sont pas).
    / TENANT_APP: nothing to do in the public schema.
    """
    if connection.schema_name == "public":
        return

    TireuseBec = apps.get_model("controlvanne", "TireuseBec")
    RfidSession = apps.get_model("controlvanne", "RfidSession")

    TireuseBec.objects.filter(enabled=False).update(etat="MAINTENANCE")
    RfidSession.objects.filter(is_maintenance=True).update(mode="RINCAGE")
    RfidSession.objects.filter(is_calibration=True).update(mode="ETALONNAGE")


class Migration(migrations.Migration):
    dependencies = [
        ("controlvanne", "0004_adresses_du_pi"),
    ]

    operations = [
        migrations.AddField(
            model_name="rfidsession",
            name="mode",
            field=models.CharField(
                choices=[
                    ("CLIENT", "Client"),
                    ("OFFERT", "Offert (carte gérant)"),
                    ("RINCAGE", "Rinçage"),
                    ("ETALONNAGE", "Étalonnage"),
                ],
                default="CLIENT",
                max_length=10,
                verbose_name="Mode",
            ),
        ),
        migrations.AddField(
            model_name="tireusebec",
            name="etalonnage_demande_le",
            field=models.DateTimeField(
                blank=True,
                editable=False,
                null=True,
                verbose_name="Étalonnage demandé le",
            ),
        ),
        migrations.AddField(
            model_name="tireusebec",
            name="etalonnage_demande_ml",
            field=models.PositiveIntegerField(
                blank=True,
                editable=False,
                null=True,
                verbose_name="Dose d'étalonnage demandée (ml)",
            ),
        ),
        migrations.AddField(
            model_name="tireusebec",
            name="etat",
            field=models.CharField(
                choices=[
                    ("EN_SERVICE", "En service"),
                    ("RINCAGE", "Rinçage"),
                    ("MAINTENANCE", "Maintenance"),
                ],
                default="EN_SERVICE",
                max_length=12,
                verbose_name="État",
            ),
        ),
        migrations.RunPython(
            recopier_l_etat_et_le_mode,
            reverse_code=migrations.RunPython.noop,
        ),
        migrations.RemoveField(
            model_name="cartemaintenance",
            name="carte",
        ),
        migrations.RemoveField(
            model_name="cartemaintenance",
            name="tireuses",
        ),
        migrations.DeleteModel(
            name="HistoriqueMaintenance",
        ),
        migrations.DeleteModel(
            name="SessionCalibration",
        ),
        migrations.RemoveField(
            model_name="rfidsession",
            name="carte_maintenance",
        ),
        migrations.RemoveField(
            model_name="rfidsession",
            name="is_calibration",
        ),
        migrations.RemoveField(
            model_name="rfidsession",
            name="is_maintenance",
        ),
        migrations.RemoveField(
            model_name="rfidsession",
            name="produit_maintenance_snapshot",
        ),
        migrations.RemoveField(
            model_name="tireusebec",
            name="enabled",
        ),
        migrations.DeleteModel(
            name="CarteMaintenance",
        ),
    ]
