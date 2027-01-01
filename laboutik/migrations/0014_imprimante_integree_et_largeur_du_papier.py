"""
La tablette qui porte une imprimante integree, et la largeur du papier en deux choix.
/ The tablet hosting a built-in printer, and the paper width as two choices.

LOCALISATION : laboutik/migrations/0014_imprimante_integree_et_largeur_du_papier.py
"""

import django.db.models.deletion
from django.db import connection, migrations, models

PAPIER_57_MM = 384
PAPIER_80_MM = 576


def ranger_les_imprimantes_existantes(apps, schema_editor):
    """
    1. Une largeur saisie librement prend l'une des deux valeurs : 576 points ou plus pour
       80 mm, moins pour 57 mm.
    2. Une imprimante integree utilisee par UN SEUL terminal prend ce terminal pour hote.
       Si plusieurs l'utilisent, on ne devine pas : l'admin doit choisir. En attendant, la
       caisse recoit l'alerte « Ticket non imprime ».
    / 1. Free widths become one of two values. 2. A built-in printer used by exactly one
    terminal gets it as host; with several, the admin must choose.
    """
    # La table n'existe pas dans le schema public. / No such table in the public schema.
    if connection.schema_name == "public":
        return

    Printer = apps.get_model("laboutik", "Printer")
    Terminal = apps.get_model("laboutik", "Terminal")

    Printer.objects.filter(dots_per_line__lt=PAPIER_80_MM).update(
        dots_per_line=PAPIER_57_MM
    )
    Printer.objects.filter(dots_per_line__gt=PAPIER_80_MM).update(
        dots_per_line=PAPIER_80_MM
    )

    for imprimante in Printer.objects.filter(printer_type="SI", host__isnull=True):
        terminaux = list(Terminal.objects.filter(printer=imprimante, archived=False))
        if len(terminaux) == 1:
            imprimante.host = terminaux[0]
            imprimante.save(update_fields=["host"])
        else:
            print(
                f"  -> [{connection.schema_name}] imprimante integree "
                f"{imprimante.name} : {len(terminaux)} terminaux, hote a choisir "
                f"dans l'admin"
            )


class Migration(migrations.Migration):

    dependencies = [
        ("laboutik", "0013_impression_reseau_et_envois_en_preparation"),
    ]

    operations = [
        migrations.AddField(
            model_name="printer",
            name="host",
            field=models.OneToOneField(blank=True, help_text="La tablette dans laquelle cette imprimante est intégrée. D'autres terminaux peuvent aussi y sortir leurs tickets.", null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="imprimante_integree", to="laboutik.terminal", verbose_name="Tablette qui porte l'imprimante"),
        ),
        migrations.AddField(
            model_name="printer",
            name="papier_a_verifier",
            field=models.BooleanField(default=False, editable=False, verbose_name="Papier à vérifier"),
        ),
        migrations.AlterField(
            model_name="printer",
            name="dots_per_line",
            field=models.SmallIntegerField(choices=[(384, "57 ou 58 mm"), (576, "80 mm")], default=576, help_text="Mesurez le rouleau de papier, ou lisez l'étiquette de l'imprimante.", verbose_name="Largeur du papier"),
        ),
        migrations.RunPython(
            ranger_les_imprimantes_existantes,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
