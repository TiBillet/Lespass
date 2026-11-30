"""
Filtre des événements envoyés à Sentry.
/ Filter for the events sent to Sentry.

LOCALISATION : TiBillet/sentry_filtres.py

Branché dans TiBillet/settings.py : sentry_sdk.init(before_send=...).
Sentry appelle ce filtre sur chaque événement d'erreur, juste avant de l'envoyer.
Le filtre peut modifier l'événement.
/ Plugged in settings.py. Sentry calls it on every error event, right before sending.

Testé par tests/pytest/test_sentry_filtres.py.
"""

NOM_DE_LA_TACHE_DU_CODE_DE_CONNEXION = "code_de_connexion_celery_mailer"
TEXTE_A_LA_PLACE_DU_CODE = "[retiré : contient le code de connexion]"


def _retirer_les_variables_locales(liste_de_valeurs):
    """
    Retire les variables locales de chaque frame de la pile d'appels.
    / Removes the local variables of every stack frame.

    :param liste_de_valeurs: event["exception"]["values"] ou event["threads"]["values"]
    """
    for valeur in liste_de_valeurs or []:
        pile_d_appels = valeur.get("stacktrace") or {}
        for frame in pile_d_appels.get("frames") or []:
            frame.pop("vars", None)


def retirer_le_code_de_connexion_des_evenements(event, hint):
    """
    Le code de connexion à 6 chiffres ne doit jamais partir chez Sentry.
    / The 6-digit login code must never reach Sentry.

    Le code est présent à deux endroits quand la tâche
    code_de_connexion_celery_mailer plante (SMTP en panne, par exemple) :
    1. Les arguments de la tâche (email, code, langue), joints par l'intégration
       Celery dans extra["celery-job"]. On les remplace.
    2. Les variables locales de la pile d'appels : code_otp, sujet, corps du mail,
       et le message entier dans les frames de smtplib (`msg`). La liste de noms
       masqués de settings.py ne suffit pas : elle compare des noms exacts et n'entre
       pas dans les dictionnaires. Pour cette tâche, on retire donc TOUTES les
       variables locales. La pile d'appels elle-même (fichiers, lignes) reste.
    / The code sits in the task args AND in the stack locals (smtplib `msg` holds the
      whole message). For this task, drop args and ALL frame locals; keep the stack.
    """
    tache_celery = event.get("extra", {}).get("celery-job")
    if not tache_celery:
        return event

    nom_de_la_tache = str(tache_celery.get("task_name", ""))
    if NOM_DE_LA_TACHE_DU_CODE_DE_CONNEXION not in nom_de_la_tache:
        return event

    tache_celery["args"] = TEXTE_A_LA_PLACE_DU_CODE
    tache_celery["kwargs"] = TEXTE_A_LA_PLACE_DU_CODE
    _retirer_les_variables_locales(event.get("exception", {}).get("values"))
    _retirer_les_variables_locales(event.get("threads", {}).get("values"))
    return event
