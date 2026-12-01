"""
Fabrique benchmark/.env.banc, le fichier d'environnement de la pile du banc.
/ Builds benchmark/.env.banc, the bench stack's environment file.

LOCALISATION : benchmark/scripts/fabriquer_env_banc.py

POURQUOI UN FICHIER A PART : le banc ne copie JAMAIS le .env de dev. Il ne doit contenir
ni Sentry, ni vrai SMTP, ni vraie cle Stripe, ni le domaine de l'ancien Fedow de dev.
Les secrets sont tires au hasard a la premiere fabrication, puis gardes (le fichier n'est
pas refait s'il existe) : une base du banc reste lisible d'une relance a l'autre.
Voir TECH_DOC/SESSIONS/CHARGE/SPEC.md §5.2.
/ Never a copy of the dev .env. Secrets are drawn once, then kept.

Lancement (depuis la racine du depot) : python3 benchmark/scripts/fabriquer_env_banc.py
"""

import base64
import os
import secrets
import sys

DOSSIER_DU_BANC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHEMIN_DU_FICHIER = os.path.join(DOSSIER_DU_BANC, ".env.banc")
CHEMIN_DU_FICHIER_FEDOW = os.path.join(DOSSIER_DU_BANC, ".env.banc.fedow")


def fabriquer_une_cle_fernet():
    # Une cle Fernet = 32 octets aleatoires en base64 « url-safe ».
    # / A Fernet key = 32 random bytes, url-safe base64.
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


def main():
    if os.path.exists(CHEMIN_DU_FICHIER):
        print(f"{CHEMIN_DU_FICHIER} existe deja : on le garde.")
        return 0

    # Domaine racine : tibillet.banc sur la machine du banc, le vrai domaine sur un serveur
    # distant (BANC_DOMAINE, voir docker-compose.distant.yml).
    # / Root domain: tibillet.banc locally, the real one on a remote server.
    domaine_du_banc = os.environ.get("BANC_DOMAINE", "tibillet.banc")

    lignes = [
        "# Fichier fabrique par benchmark/scripts/fabriquer_env_banc.py — banc de charge seulement.",
        "# / Built by fabriquer_env_banc.py — load bench only. Never a copy of the dev .env.",
        "",
        "# --- Django Lespass ---",
        f"DJANGO_SECRET={secrets.token_urlsafe(64)[:50]}",
        f"SECRET_KEY={secrets.token_urlsafe(64)[:50]}",
        f"FERNET_KEY={fabriquer_une_cle_fernet()}",
        "DEBUG=0",
        "TEST=0",
        "DEMO=0",
        "TIME_ZONE=Europe/Paris",
        "",
        "# --- Base du banc (le nom contient « banc » : les scripts le verifient) ---",
        "POSTGRES_USER=banc",
        f"POSTGRES_PASSWORD={secrets.token_urlsafe(24)}",
        "POSTGRES_DB=lespass_banc",
        "",
        "# --- Domaines du banc ---",
        f"DOMAIN={domaine_du_banc}",
        "DOMAIN_REGEX=",
        "PUBLIC=TiBillet Banc",
        "SUB=banc-admin",
        "META=agenda",
        f"ADMIN_EMAIL=admin@{domaine_du_banc}",
        f"FEDOW_DOMAIN=fedow.{domaine_du_banc}",
        "",
        "# --- Faux Stripe (TECH_DOC/SESSIONS/CHARGE/SPEC.md §5.5) ---",
        "# Fausse cle : si STRIPE_API_BASE manquait, le vrai Stripe refuserait l'appel.",
        "# / Fake key: without STRIPE_API_BASE, the real Stripe would refuse the call.",
        "STRIPE_TEST=1",
        "STRIPE_KEY_TEST=sk_test_banc_faux",
        "STRIPE_KEY=",
        "STRIPE_ENDPOINT_SECRET_TEST=whsec_banc_faux",
        "STRIPE_API_BASE=http://faux-stripe:8080",
        "",
        "# --- Mails : mailpit du banc ---",
        "EMAIL_HOST=mailpit",
        "EMAIL_PORT=1025",
        "EMAIL_USE_SSL=False",
        "EMAIL_USE_TLS=False",
        f"EMAIL_HOST_USER=banc@{domaine_du_banc}",
        f"DEFAULT_FROM_EMAIL=banc@{domaine_du_banc}",
        "",
        "# --- Plafond de demandes de code par IP : valeur de production ---",
        "CONNEXION_CODE_PLAFOND_IP_10_MIN=500",
    ]

    with open(CHEMIN_DU_FICHIER, "w", encoding="utf-8") as fichier:
        fichier.write("\n".join(lignes) + "\n")
    os.chmod(CHEMIN_DU_FICHIER, 0o644)
    print(f"{CHEMIN_DU_FICHIER} fabrique.")

    # L'ancien Fedow lit les memes noms de variables (SECRET_KEY, FERNET_KEY, DOMAIN...)
    # avec d'autres valeurs : il a donc son propre fichier.
    # / The old Fedow reads the same variable names with other values: its own file.
    lignes_fedow = [
        "# Fichier fabrique par benchmark/scripts/fabriquer_env_banc.py — ancien Fedow du banc.",
        f"SECRET_KEY={secrets.token_urlsafe(64)[:50]}",
        f"FERNET_KEY={fabriquer_une_cle_fernet()}",
        f"DOMAIN=fedow.{domaine_du_banc}",
        "DEBUG=0",
        "TEST=0",
        "STRIPE_TEST=1",
        "STRIPE_KEY_TEST=sk_test_banc_faux",
        "STRIPE_ENDPOINT_SECRET_TEST=whsec_banc_faux",
        "STRIPE_API_BASE=http://faux-stripe:8080",
    ]
    with open(CHEMIN_DU_FICHIER_FEDOW, "w", encoding="utf-8") as fichier:
        fichier.write("\n".join(lignes_fedow) + "\n")
    os.chmod(CHEMIN_DU_FICHIER_FEDOW, 0o644)
    print(f"{CHEMIN_DU_FICHIER_FEDOW} fabrique.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
