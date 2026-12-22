"""
Ajoute la categorie `LANDING` aux choix de `Client.categorie`.
/ Adds the `LANDING` category to the `Client.categorie` choices.

LOCALISATION : Customers/migrations/0007_categorie_landing.py

Seule la liste des choix change : aucune modification de table. `Customers` est une app
partagee, la migration ne tourne que dans le schema public.
/ Choices only, no table change. Shared app: runs in the public schema only.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('Customers', '0006_moteur_de_monnaie'),
    ]

    operations = [
        migrations.AlterField(
            model_name='client',
            name='categorie',
            field=models.CharField(choices=[('A', 'Artist'), ('S', 'Scene'), ('F', 'Festival'), ('T', 'Tour operator'), ('P', 'Producer'), ('M', 'Event aggregator'), ('W', 'Waiting configuration'), ('R', 'Root public tenant'), ('L', 'Landing du réseau')], default='S', max_length=3, verbose_name='Category'),
        ),
    ]
