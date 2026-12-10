"""
Migration de données : les lieux qui ont gardé les anciens modèles de texte par
défaut reçoivent les nouveaux (description longue et prix libre).
/ Data migration: venues still on the old default text templates get the new ones.

LOCALISATION : reseaux_sociaux/migrations/0005_modeles_par_defaut_mis_a_jour_chez_les_lieux.py

La migration 0004 n'a changé que le défaut des champs. Le défaut ne sert qu'à la
création de la configuration : un lieu déjà configuré garde le texte enregistré.
Sans cette migration, « Régénérer les textes depuis le modèle » ne met jamais la
description longue dans les posts de ces lieux.
/ 0004 only changed the field defaults, which existing rows never see.

RÈGLE : on ne remplace un modèle QUE s'il est exactement l'ancien défaut. Un modèle
modifié par le lieu n'est jamais touché.
/ RULE: a template is replaced ONLY if it is exactly the old default.

Les textes sont écrits en dur, sans import depuis models.py : une migration doit
donner le même résultat même si les défauts changent plus tard.
/ Texts are hardcoded: a migration must not depend on the current models.py.
"""

from django.db import connection, migrations


# Chaque ligne : (nom du champ, ancien défaut de 0001, nouveau défaut de 0004).
# / Each row: (field name, old default from 0001, new default from 0004).
MODELES_A_METTRE_A_JOUR = [
    (
        "modele_texte_instagram",
        "{nom}\n{date} à {heure} — {lieu}\n\n{description_courte}\n\n{mentions}"
        "\n\nInfos et billets : lien dans la bio.",
        "{nom}\n{date} à {heure} — {lieu}\n\n{description_courte}\n\n"
        "{description_longue}\n\n{prix_libre}\n\n{mentions}"
        "\n\nInfos et billets : lien dans la bio.",
    ),
    (
        "modele_texte_mastodon",
        "{nom}\n{date} à {heure} — {lieu}\n\n{description_courte}\n\n{mentions}\n{lien}",
        "{nom}\n{date} à {heure} — {lieu}\n\n{description_courte}\n\n"
        "{description_longue}\n\n{prix_libre}\n\n{mentions}\n{lien}",
    ),
    (
        "modele_texte_relance_mastodon",
        "C'est aujourd'hui ! {nom}, {heure} — {lieu}\n{mentions}\n{lien}",
        "C'est aujourd'hui ! {nom}, {heure} — {lieu}\n{prix_libre}\n{mentions}\n{lien}",
    ),
]


def mettre_a_jour_les_modeles_par_defaut(apps, schema_editor):
    """
    Remplace chaque ancien modèle par défaut par le nouveau, champ par champ.
    / Replaces each old default template with the new one, field by field.

    IMPORTANT : ConfigurationReseauxSociaux est une TENANT_APP. La table n'existe pas
    dans le schéma public : on sort tout de suite si on y est.
    / TENANT_APP: the table does not exist in the public schema.

    La comparaison se fait après avoir changé « \\r\\n » en « \\n » : un modèle
    enregistré depuis l'admin a les retours à la ligne du navigateur.
    / Compared after turning "\\r\\n" into "\\n": admin-saved texts use browser line breaks.
    """
    schema_courant = connection.schema_name
    if schema_courant == "public":
        return

    ConfigurationReseauxSociaux = apps.get_model(
        "reseaux_sociaux", "ConfigurationReseauxSociaux"
    )

    for configuration in ConfigurationReseauxSociaux.objects.all():
        champs_modifies = []
        for nom_du_champ, ancien_defaut, nouveau_defaut in MODELES_A_METTRE_A_JOUR:
            modele_enregistre = getattr(configuration, nom_du_champ) or ""
            modele_avec_des_retours_unix = modele_enregistre.replace("\r\n", "\n")
            le_lieu_a_garde_l_ancien_defaut = (
                modele_avec_des_retours_unix == ancien_defaut
            )
            if le_lieu_a_garde_l_ancien_defaut:
                setattr(configuration, nom_du_champ, nouveau_defaut)
                champs_modifies.append(nom_du_champ)

        if champs_modifies:
            configuration.save(update_fields=champs_modifies)
            print(
                f"  -> [{schema_courant}] modèles mis à jour : "
                f"{', '.join(champs_modifies)}"
            )


class Migration(migrations.Migration):
    dependencies = [
        ("reseaux_sociaux", "0004_modeles_avec_description_longue_et_prix_libre"),
    ]

    operations = [
        migrations.RunPython(
            mettre_a_jour_les_modeles_par_defaut,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
