"""
Le code de connexion ne part jamais chez Sentry.
/ The login code never reaches Sentry.

LOCALISATION : tests/pytest/test_sentry_filtres.py

Teste TiBillet/sentry_filtres.py, branché dans settings.py (before_send).
Fonction pure : pas de base de données.

Lancer / Run :
    docker exec lespass_django poetry run pytest tests/pytest/test_sentry_filtres.py -v
"""

from TiBillet.sentry_filtres import (
    TEXTE_A_LA_PLACE_DU_CODE,
    retirer_le_code_de_connexion_des_evenements,
)


def fabriquer_un_evenement_de_tache(nom_de_la_tache):
    """
    Un événement Sentry comme celui d'une tâche Celery qui plante dans smtplib.
    / A Sentry event like the one of a Celery task crashing inside smtplib.
    """
    return {
        "extra": {
            "celery-job": {
                "task_name": nom_de_la_tache,
                "args": ["personne@exemple.org", "123456", "fr"],
                "kwargs": {},
            }
        },
        "exception": {
            "values": [
                {
                    "type": "SMTPServerDisconnected",
                    "stacktrace": {
                        "frames": [
                            {
                                "filename": "AuthBillet/otp_service.py",
                                "vars": {
                                    "code_otp": "'123456'",
                                    "sujet": "'123456 – votre code'",
                                },
                            },
                            {
                                "filename": "smtplib.py",
                                "vars": {"msg": "b'Subject: 123456 – votre code'"},
                            },
                        ]
                    },
                }
            ]
        },
    }


def test_la_tache_du_code_perd_ses_arguments_et_ses_variables_locales():
    """La tâche du code : arguments remplacés, plus aucune variable locale, pile gardée.
    / Login-code task: args replaced, no frame locals left, stack kept."""
    evenement = fabriquer_un_evenement_de_tache(
        "BaseBillet.tasks.code_de_connexion_celery_mailer"
    )

    evenement_filtre = retirer_le_code_de_connexion_des_evenements(evenement, hint={})

    tache = evenement_filtre["extra"]["celery-job"]
    assert tache["args"] == TEXTE_A_LA_PLACE_DU_CODE
    assert tache["kwargs"] == TEXTE_A_LA_PLACE_DU_CODE
    frames = evenement_filtre["exception"]["values"][0]["stacktrace"]["frames"]
    assert len(frames) == 2
    for frame in frames:
        assert "vars" not in frame
    assert "123456" not in str(evenement_filtre)


def test_une_autre_tache_garde_ses_arguments_et_ses_variables_locales():
    """Une autre tâche n'est pas touchée : ses variables locales servent au diagnostic.
    / Another task is untouched: its locals help the diagnosis."""
    evenement = fabriquer_un_evenement_de_tache("BaseBillet.tasks.ticket_celery_mailer")

    evenement_filtre = retirer_le_code_de_connexion_des_evenements(evenement, hint={})

    assert evenement_filtre["extra"]["celery-job"]["args"][1] == "123456"
    frames = evenement_filtre["exception"]["values"][0]["stacktrace"]["frames"]
    assert "vars" in frames[0]


def test_un_evenement_hors_celery_passe_tel_quel():
    """Un événement d'une requête web (sans celery-job) passe sans changement.
    / A web request event (no celery-job) goes through unchanged."""
    evenement = {"exception": {"values": []}}

    assert retirer_le_code_de_connexion_des_evenements(evenement, hint={}) == {
        "exception": {"values": []}
    }
