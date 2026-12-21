"""
Appairage de la borne : échange un code PIN contre l'adresse du lieu et une clé.
/ Kiosk pairing: trades a PIN code for the venue URL and an API key.

LOCALISATION : controlvanne/Pi/reprise_solde/appairage.py

Usage (depuis controlvanne/Pi/) :
    python3 -m reprise_solde.appairage <PIN> https://tibillet.coop [--insecure]
ou : make claim-borne PIN=<PIN>

Le PIN vient d'un Terminal de rôle « LaBoutik » créé dans l'admin du lieu. Il se
demande au DOMAINE PUBLIC (https://tibillet.coop) : le domaine du lieu répond 404.
Le serveur rend {server_url, api_key, device_name} ; on l'écrit dans
reprise_solde/.env (droits 600). On n'utilise PAS `make claim` : il exige une
tireuse dans la réponse, et le PIN (à usage unique) serait consommé pour rien.

Bibliothèque standard SEULEMENT (urllib) : l'appairage tourne avec le python3 du
système, avant l'installation du virtualenv. Le PIN ne vit qu'une heure, et
l'installation d'un Pi 3 est longue : on appaire donc en premier.
/ Standard library ONLY: pairing runs with the system python3, before the
virtualenv is installed (the PIN lives one hour, the install is long).
"""

import json
import os
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

FICHIER_DE_CONFIGURATION = Path(__file__).resolve().parent / ".env"
DELAI_D_ATTENTE_DU_SERVEUR_EN_SECONDES = 15


def appairer(code_pin, url_du_serveur, verifier_le_certificat=True):
    """
    Envoie le PIN à /api/discovery/claim/ et écrit l'adresse et la clé reçues dans
    reprise_solde/.env. Arrête le programme si le serveur refuse (PIN expiré : une
    heure de validité).
    / Sends the PIN, writes the received URL and key; exits if refused.
    """
    url_du_serveur = url_du_serveur.rstrip("/")
    requete = urllib.request.Request(
        f"{url_du_serveur}/api/discovery/claim/",
        data=json.dumps({"pin_code": code_pin}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    contexte_tls = None
    if not verifier_le_certificat:
        contexte_tls = ssl._create_unverified_context()

    try:
        with urllib.request.urlopen(
            requete,
            timeout=DELAI_D_ATTENTE_DU_SERVEUR_EN_SECONDES,
            context=contexte_tls,
        ) as reponse:
            donnees = json.loads(reponse.read().decode("utf-8"))
    except urllib.error.HTTPError as erreur:
        corps_de_la_reponse = erreur.read().decode("utf-8", errors="replace")
        print(f"Appairage refusé ({erreur.code}) : {corps_de_la_reponse[:300]}")
        sys.exit(1)
    except urllib.error.URLError as erreur:
        print(f"Serveur injoignable : {erreur.reason}")
        sys.exit(1)

    lignes_du_fichier = [
        f"SERVER_URL={donnees['server_url']}",
        f"API_KEY={donnees['api_key']}",
        f"SSL_VERIFY={'True' if verifier_le_certificat else 'False'}",
    ]
    FICHIER_DE_CONFIGURATION.write_text("\n".join(lignes_du_fichier) + "\n")
    os.chmod(FICHIER_DE_CONFIGURATION, 0o600)
    print(
        f"Borne appairée : {donnees.get('device_name', '')} → {donnees['server_url']}"
    )


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(
            "Usage : python3 -m reprise_solde.appairage <PIN> https://tibillet.coop [--insecure]"
        )
        sys.exit(1)
    appairer(
        sys.argv[1],
        sys.argv[2],
        verifier_le_certificat="--insecure" not in sys.argv,
    )
