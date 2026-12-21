"""
Le client HTTP de la borne : parle à l'API de reprise de Lespass.
/ The kiosk's HTTP client for the Lespass takeover API.

LOCALISATION : controlvanne/Pi/reprise_solde/client_reprise.py

Routes appelées (laboutik/views_reprise_de_solde.py) :
- POST {SERVER_URL}/laboutik/reprise-solde/consulter/ {ancien_uid}
- POST {SERVER_URL}/laboutik/reprise-solde/reprendre/ {ancien_uid, tag_id}
En-tête : Authorization: Api-Key <API_KEY> (clé obtenue à l'appairage).

Chaque méthode rend un dictionnaire qui a TOUJOURS une clé "statut" : l'écran
n'a qu'une chose à regarder.
/ Each method returns a dict that ALWAYS has a "statut" key.
"""

import requests

DELAI_D_ATTENTE_DU_SERVEUR_EN_SECONDES = 15


class ClientReprise:
    """
    Appelle les deux routes de la borne avec la clé d'API de l'appairage.
    / Calls the two kiosk routes with the pairing API key.
    """

    def __init__(self, url_du_serveur, cle_api, verifier_le_certificat=True):
        self.url_du_serveur = url_du_serveur.rstrip("/")
        self.en_tetes = {"Authorization": f"Api-Key {cle_api}"}
        self.verifier_le_certificat = verifier_le_certificat

    def _envoyer(self, chemin, donnees):
        """
        Envoie une requête POST et rend la réponse JSON du serveur, avec un
        "statut" garanti.
        / Sends a POST and returns the server's JSON, with a guaranteed "statut".
        """
        try:
            reponse = requests.post(
                f"{self.url_du_serveur}{chemin}",
                json=donnees,
                headers=self.en_tetes,
                timeout=DELAI_D_ATTENTE_DU_SERVEUR_EN_SECONDES,
                verify=self.verifier_le_certificat,
            )
        except requests.RequestException:
            return {"statut": "serveur_injoignable"}

        if reponse.status_code == 429:
            # Deux freins possibles : la limite de 20 appels par minute (réponse
            # DRF, sans "statut"), ou le blocage après trop de cartes inconnues.
            # / Two brakes: the 20/min throttle, or the unknown-cards block.
            try:
                statut_du_frein = reponse.json().get("statut", "trop_d_essais")
            except ValueError:
                statut_du_frein = "trop_d_essais"
            return {"statut": statut_du_frein}
        if reponse.status_code in (401, 403):
            return {"statut": "borne_non_autorisee"}
        if reponse.status_code == 404:
            return {"statut": "pas_de_reprise"}

        try:
            donnees_de_la_reponse = reponse.json()
        except ValueError:
            return {"statut": "erreur_serveur"}
        if "statut" not in donnees_de_la_reponse:
            return {"statut": "erreur_serveur"}
        return donnees_de_la_reponse

    def consulter(self, ancien_uid):
        return self._envoyer(
            "/laboutik/reprise-solde/consulter/", {"ancien_uid": ancien_uid}
        )

    def reprendre(self, ancien_uid, tag_id):
        return self._envoyer(
            "/laboutik/reprise-solde/reprendre/",
            {"ancien_uid": ancien_uid, "tag_id": tag_id},
        )
