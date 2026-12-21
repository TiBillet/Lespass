"""
Appairage de la borne : échange un code PIN contre l'adresse du lieu et une clé.
/ Kiosk pairing: trades a PIN code for the venue URL and an API key.

LOCALISATION : controlvanne/Pi/reprise_solde/appairage.py

Usage (depuis controlvanne/Pi/) :
    python3 -m reprise_solde.appairage <PIN> <URL_DU_SERVEUR> [--insecure]

Le PIN vient d'un Terminal de rôle « LaBoutik » créé dans l'admin du lieu. Le
serveur rend {server_url, api_key, device_name} ; on l'écrit dans
reprise_solde/.env (droits 600). On n'utilise PAS `make claim` : il exige une
tireuse dans la réponse, et le PIN (à usage unique) serait consommé pour rien.
/ The PIN comes from a LaBoutik-role Terminal. `make claim` is not used: it requires
a tap in the answer and would burn the single-use PIN.
"""

import os
import sys
from pathlib import Path

import requests

from reprise_solde.client_reprise import DELAI_D_ATTENTE_DU_SERVEUR_EN_SECONDES

FICHIER_DE_CONFIGURATION = Path(__file__).resolve().parent / ".env"


def appairer(code_pin, url_du_serveur, verifier_le_certificat=True):
    """
    Envoie le PIN à /api/discovery/claim/ et écrit l'adresse et la clé reçues dans
    reprise_solde/.env. Arrête le programme si le serveur refuse (PIN expiré : une
    heure de validité).
    / Sends the PIN, writes the received URL and key; exits if refused.
    """
    url_du_serveur = url_du_serveur.rstrip("/")
    reponse = requests.post(
        f"{url_du_serveur}/api/discovery/claim/",
        json={"pin_code": code_pin},
        timeout=DELAI_D_ATTENTE_DU_SERVEUR_EN_SECONDES,
        verify=verifier_le_certificat,
    )
    if reponse.status_code != 200:
        print(f"Appairage refusé ({reponse.status_code}) : {reponse.text[:300]}")
        sys.exit(1)

    donnees = reponse.json()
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
            "Usage : python3 -m reprise_solde.appairage <PIN> <URL_DU_SERVEUR> [--insecure]"
        )
        sys.exit(1)
    appairer(
        sys.argv[1], sys.argv[2], verifier_le_certificat="--insecure" not in sys.argv
    )
