"""
Reprend chaque carte primaire en responsable de caisse.
/ Turns every primary card into a cash register manager.

LOCALISATION : laboutik/migrations/0006_cartes_primaires_vers_responsables.py

Les droits (points de vente, mode gérant, mode recharge) passent de la carte
primaire au responsable de caisse, c'est-à-dire au COMPTE qui porte la carte.

Règles :
- une carte primaire liée à un compte : le responsable de ce compte est créé
  (ou complété s'il existe déjà) ;
- plusieurs cartes primaires pour le même compte : les points de vente
  s'additionnent, chaque case est cochée si elle l'était sur au moins une carte,
  et la date de création est la plus ancienne ;
- une carte primaire SANS compte ne peut pas être reprise : un responsable a
  toujours un compte. Elle est listée dans la sortie de la migration, par son
  numéro imprimé (jamais le tag NFC). Le lieu crée ensuite le responsable dans
  l'admin.
/ Account-linked primary cards become managers (rights merged per account).
  Primary cards without an account cannot be migrated: they are listed.

laboutik est une application de lieu : rien à faire dans le schéma public.
La rejouer ne change rien (get_or_create, union, OU).
/ Tenant app: nothing to do in public. Idempotent.

Spec : TECH_DOC/SESSIONS/RESPONSABLE_CAISSE/CHANTIER-01-ouverture-sans-carte.md (§4.3)
"""

from django.db import connection, migrations


def reprendre_les_cartes_primaires_en_responsables(apps, schema_editor):
    schema_courant = connection.schema_name
    if schema_courant == "public":
        return

    CartePrimaire = apps.get_model("laboutik", "CartePrimaire")
    ResponsableCaisse = apps.get_model("laboutik", "ResponsableCaisse")

    cartes_primaires_du_lieu = CartePrimaire.objects.select_related("carte").order_by(
        "datetime"
    )

    numeros_des_cartes_sans_compte = []
    nombre_de_cartes_reprises = 0

    for carte_primaire in cartes_primaires_du_lieu:
        compte_de_la_carte_id = carte_primaire.carte.user_id
        if compte_de_la_carte_id is None:
            numeros_des_cartes_sans_compte.append(str(carte_primaire.carte.number))
            continue

        responsable, responsable_cree = ResponsableCaisse.objects.get_or_create(
            user_id=compte_de_la_carte_id,
        )

        # Les cases : cochées si au moins une carte du compte les avait
        # / Boxes: ticked if at least one of the account's cards had them
        if carte_primaire.edit_mode:
            responsable.edit_mode = True
        if carte_primaire.mode_recharge:
            responsable.mode_recharge = True
        responsable.save()

        # Les points de vente s'additionnent
        # / Points of sale add up
        for point_de_vente in carte_primaire.points_de_vente.all():
            responsable.points_de_vente.add(point_de_vente)

        # La date de création est la plus ancienne des cartes du compte.
        # update() : auto_now_add ne s'applique qu'à la création.
        # / Creation date = the oldest card of the account.
        if responsable_cree or carte_primaire.datetime < responsable.datetime:
            ResponsableCaisse.objects.filter(pk=responsable.pk).update(
                datetime=carte_primaire.datetime,
            )

        nombre_de_cartes_reprises += 1

    if nombre_de_cartes_reprises:
        print(
            f"  -> [{schema_courant}] {nombre_de_cartes_reprises} carte(s) primaire(s) "
            f"reprise(s) en responsable(s) de caisse."
        )
    if numeros_des_cartes_sans_compte:
        print(
            f"  -> [{schema_courant}] ATTENTION : {len(numeros_des_cartes_sans_compte)} carte(s) "
            f"primaire(s) sans compte, non reprise(s) : "
            f"{', '.join(numeros_des_cartes_sans_compte)}. "
            f"Créer les responsables de caisse dans l'admin."
        )


class Migration(migrations.Migration):
    dependencies = [
        ("laboutik", "0005_responsable_caisse"),
    ]

    operations = [
        migrations.RunPython(
            reprendre_les_cartes_primaires_en_responsables,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
