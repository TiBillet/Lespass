"""
Supprime ConfigurationTireuse : un singleton vide depuis l'import du module
(son seul champ, allow_self_register, a disparu avec l'appairage par code PIN).
Aucun code ne le lisait ; sa page d'admin était vide.
/ Removes ConfigurationTireuse: an empty singleton, read by no code.

LOCALISATION : controlvanne/migrations/0006_supprime_configuration_tireuse.py
"""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('controlvanne', '0005_etat_tireuse_carte_gerant_etalonnage'),
    ]

    operations = [
        migrations.DeleteModel(
            name='ConfigurationTireuse',
        ),
    ]
