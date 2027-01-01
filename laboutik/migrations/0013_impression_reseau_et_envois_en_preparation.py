"""
Imprimantes du reseau local, numero du jour des commandes, identifiants Sunmi chiffres.
/ Local network printers, daily order numbers, encrypted Sunmi credentials.

LOCALISATION : laboutik/migrations/0013_impression_reseau_et_envois_en_preparation.py
"""

from cryptography.fernet import InvalidToken
from django.conf import settings
import django.core.validators
from django.db import connection, migrations, models
import django.db.models.deletion

from root_billet.utils import fernet_decrypt, fernet_encrypt


def _chiffrer_si_en_clair(valeur):
    """
    Chiffre une valeur en clair. Une valeur vide ou deja chiffree ne change pas.
    / Encrypts a plain value; empty or already encrypted values stay as they are.
    """
    if not valeur:
        return valeur
    try:
        fernet_decrypt(valeur)
        return valeur
    except InvalidToken:
        return fernet_encrypt(valeur.strip())


def chiffrer_les_identifiants_sunmi(apps, schema_editor):
    """
    L'admin enregistrait ces identifiants en clair, et l'impression les lit chiffres.
    / The admin stored these credentials in plain text; printing expects them encrypted.
    """
    # La table n'existe pas dans le schema public. / No such table in the public schema.
    if connection.schema_name == "public":
        return

    LaboutikConfiguration = apps.get_model("laboutik", "LaboutikConfiguration")
    for configuration in LaboutikConfiguration.objects.all():
        LaboutikConfiguration.objects.filter(pk=configuration.pk).update(
            sunmi_app_id=_chiffrer_si_en_clair(configuration.sunmi_app_id),
            sunmi_app_key=_chiffrer_si_en_clair(configuration.sunmi_app_key),
        )


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('laboutik', '0012_type_restaurant'),
    ]

    operations = [
        migrations.RunPython(
            chiffrer_les_identifiants_sunmi,
            reverse_code=migrations.RunPython.noop,
        ),
        migrations.AddField(
            model_name='printer',
            name='copies_des_commandes',
            field=models.PositiveSmallIntegerField(default=1, help_text='Nombre de tickets imprimés pour chaque commande (1 à 5). Les tickets des clients sortent toujours en un exemplaire.', validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(5)], verbose_name='Copies des tickets de commande'),
        ),
        migrations.AlterField(
            model_name='printer',
            name='ip_address',
            field=models.GenericIPAddressField(blank=True, help_text="Adresse de l'imprimante sur le réseau local, par exemple 192.168.1.50. Inutile pour les autres types.", null=True, verbose_name='IP address'),
        ),
        migrations.AlterField(
            model_name='printer',
            name='printer_type',
            field=models.CharField(choices=[('SC', 'Sunmi Cloud'), ('SI', 'Sunmi Inner'), ('LN', 'Réseau local : Sunmi'), ('EP', 'Réseau local : ESC/POS (Epson et compatibles)'), ('MK', 'Mock (console)')], default='SC', help_text="Sunmi Cloud : imprimante reliée à internet. Sunmi Inner : imprimante intégrée à la tablette. Réseau local : la tablette qui fait la vente envoie le ticket à l'adresse IP. Elle doit être sur le même réseau que l'imprimante.", max_length=2, verbose_name='Printer type'),
        ),
        migrations.CreateModel(
            name='EnvoiEnPreparation',
            fields=[
                ('uuid_de_l_envoi', models.UUIDField(editable=False, primary_key=True, serialize=False, verbose_name="Identifiant de l'envoi")),
                ('jour_de_service', models.DateField(verbose_name='Jour de service')),
                ('numero_du_jour', models.PositiveIntegerField(verbose_name='Numéro du jour')),
                ('operateur', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='envois_en_preparation', to=settings.AUTH_USER_MODEL, verbose_name='Pris par')),
            ],
            options={
                'verbose_name': 'Envoi en préparation',
                'verbose_name_plural': 'Envois en préparation',
            },
        ),
        migrations.AddConstraint(
            model_name='envoienpreparation',
            constraint=models.UniqueConstraint(fields=('jour_de_service', 'numero_du_jour'), name='un_numero_d_envoi_par_jour_de_service'),
        ),
    ]
