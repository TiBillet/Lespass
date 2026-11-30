"""
Pose un défaut '' EN BASE sur TibilletUser.jeton_de_session.
/ Sets a '' default IN THE DATABASE on TibilletUser.jeton_de_session.

LOCALISATION : AuthBillet/migrations/0026_jeton_de_session_defaut_en_base.py

INDISPENSABLE au déploiement. La migration 0025 ajoute la colonne en NOT NULL, puis
Django 4.2 retire le défaut de la base (le défaut ne vit que dans le code Python).
Pendant un déploiement, migrate_schemas migre d'abord le schéma public (AuthBillet
est une app partagée), puis parcourt tous les lieux pendant plusieurs minutes.
Pendant ce temps, l'ancien code tourne encore : il ne connaît pas la colonne. Sans
défaut en base, chacune de ses créations de compte plante (IntegrityError, page 500).
Avec ce défaut, la base remplit '' toute seule. Un jeton vide donne l'empreinte de
session Django d'origine : rien ne change pour les sessions existantes.
/ REQUIRED for deployment: while migrate_schemas walks the venues, the old code still
  runs and inserts users without this column. The DB default keeps those inserts valid.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("AuthBillet", "0025_tibilletuser_jeton_de_session"),
    ]

    operations = [
        migrations.RunSQL(
            sql='ALTER TABLE "AuthBillet_tibilletuser" ALTER COLUMN "jeton_de_session" SET DEFAULT \'\';',
            reverse_sql='ALTER TABLE "AuthBillet_tibilletuser" ALTER COLUMN "jeton_de_session" DROP DEFAULT;',
        ),
    ]
