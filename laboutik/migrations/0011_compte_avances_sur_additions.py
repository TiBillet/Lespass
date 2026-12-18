"""
Migration de données : ajoute le compte des avances sur additions (419800) au plan
comptable de chaque lieu qui a déjà un plan.
/ Data migration: adds the bill advances account (419800) to the chart of accounts of
every venue that already has one.

LOCALISATION : laboutik/migrations/0011_compte_avances_sur_additions.py

Le 419800 reçoit l'argent d'une part payée sur une addition encore ouverte (CHANTIER
10, §5.6) : crédit dans la J de la part, débit dans la J du solde.
/ 419800 receives the money of a part paid on a still-open bill.

TROIS CAS, dans chaque schéma de lieu :
1. Le lieu n'a aucun compte : rien. Le filet `s_assurer_que_le_plan_existe` lui
   chargera tout le plan (419800 compris) au premier besoin. Créer ce seul compte
   empêcherait le filet de se déclencher.
2. Le 419800 manque : il est créé.
3. Le 419800 existe avec un autre libellé : un message, rien n'est écrasé (le lieu
   l'utilise pour autre chose). Avec le même libellé : rien à faire.
/ No account: nothing (the safety net loads the whole chart). Missing: created. Taken
by another label: a message, nothing overwritten.

Un lieu NEUF reçoit le 419800 par `laboutik/0002_preparer_chaque_lieu` (qui lit
`COMPTES_DU_PLAN_PAR_DEFAUT`) : cette migration ne trouve alors rien à faire.
/ A NEW venue gets 419800 through 0002; this migration then has nothing to do.

`CompteComptable` est une TENANT_APP : sa table n'existe pas dans le schéma public.
La fonction ne fait rien dans `public`. Elle est idempotente : la rejouer ne change
rien. Le numéro et le libellé sont écrits ici, en dur : une migration ne suit pas les
changements futurs du plan par défaut.
/ TENANT_APP: nothing in public. Idempotent. Number and label are written here, frozen.

Spécification : TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-10-clotures-et-additions-ouvertes.md
(§5.6, §5.9, §10 Q2).
"""

from django.db import connection, migrations

NUMERO_DU_COMPTE_DES_AVANCES_SUR_ADDITIONS = "419800"
LIBELLE_DU_COMPTE_DES_AVANCES_SUR_ADDITIONS = "Avances reçues sur additions"
NATURE_DU_COMPTE_DES_AVANCES_SUR_ADDITIONS = "TIERS"


def ajouter_le_compte_des_avances_sur_additions(apps, schema_editor):
    """
    Crée le 419800 dans le lieu courant s'il a déjà un plan et que le numéro est
    libre. Prévient si le numéro est pris par un compte d'un autre libellé.
    / Creates 419800 in the current venue if it has a chart and the number is free.
    Warns if the number is taken by an account with another label.
    """
    # Vérification du schéma : la table n'existe pas dans le schéma public.
    # / Schema check: the table does not exist in the public schema.
    schema_courant = connection.schema_name
    if schema_courant == "public":
        return

    CompteComptable = apps.get_model("laboutik", "CompteComptable")

    le_lieu_a_deja_un_compte = CompteComptable.objects.exists()
    if not le_lieu_a_deja_un_compte:
        return

    compte_qui_porte_deja_ce_numero = CompteComptable.objects.filter(
        numero_de_compte=NUMERO_DU_COMPTE_DES_AVANCES_SUR_ADDITIONS
    ).first()

    if compte_qui_porte_deja_ce_numero is None:
        CompteComptable.objects.create(
            numero_de_compte=NUMERO_DU_COMPTE_DES_AVANCES_SUR_ADDITIONS,
            libelle_du_compte=LIBELLE_DU_COMPTE_DES_AVANCES_SUR_ADDITIONS,
            nature_du_compte=NATURE_DU_COMPTE_DES_AVANCES_SUR_ADDITIONS,
            taux_de_tva=None,
        )
        print(
            f"  -> [{schema_courant}] compte "
            f"{NUMERO_DU_COMPTE_DES_AVANCES_SUR_ADDITIONS} cree"
        )
        return

    le_numero_est_pris_pour_autre_chose = (
        compte_qui_porte_deja_ce_numero.libelle_du_compte
        != LIBELLE_DU_COMPTE_DES_AVANCES_SUR_ADDITIONS
    )
    if le_numero_est_pris_pour_autre_chose:
        print(
            f"  -> [{schema_courant}] ATTENTION : le numero "
            f"{NUMERO_DU_COMPTE_DES_AVANCES_SUR_ADDITIONS} est deja pris par "
            f"« {compte_qui_porte_deja_ce_numero.libelle_du_compte} ». Rien n'est "
            f"ecrase : les parts payees sur des additions ouvertes y seront ecrites."
        )


class Migration(migrations.Migration):
    dependencies = [
        ("laboutik", "0010_imprimante_de_categorie_et_suppression_des_commandes"),
    ]

    operations = [
        migrations.RunPython(
            ajouter_le_compte_des_avances_sur_additions,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
