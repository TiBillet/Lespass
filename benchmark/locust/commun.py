"""
Outils communs du generateur de charge : lecture de banc.json, sessions HTTPS, jeton CSRF,
connexion par code (code lu dans mailpit), paiement au faux Stripe.
/ Shared load generator helpers.

LOCALISATION : benchmark/locust/commun.py

Ces fonctions prennent un « client » qui se comporte comme `requests.Session` : une vraie
session requests (benchmark/locust/construire_argent.py) ou le client d'un utilisateur
Locust (benchmark/locust/locustfile.py, HttpUser). Le meme parcours sert donc aux fixtures
du temps 2 et aux scenarios mesures.
/ Functions take a requests-like client: same journeys for fixtures and measured scenarios.

Spec : TECH_DOC/SESSIONS/CHARGE/SPEC.md §7.
"""

import json
import os
import re
import time
import urllib.parse

import requests

# Fichiers et adresses vus depuis le conteneur du generateur (docker-compose.charge.yml).
# / Files and addresses as seen from the generator container.
CHEMIN_DE_BANC_JSON = os.environ.get("BANC_JSON", "/mnt/instantanes/en_cours/banc.json")

# Domaine racine du banc. Sur la machine du banc : tibillet.banc. Sur un serveur distant
# (docker-compose.distant.yml) : son vrai domaine, par exemple futur.devtib.fr.
# / Bench root domain: tibillet.banc locally, the real domain on a remote server.
DOMAINE_DU_BANC = os.environ.get("BANC_DOMAINE", "tibillet.banc")

# Autorite de certification du banc. Vide sur un serveur distant : ses certificats sont
# de vrais certificats (Let's Encrypt), verifies avec les autorites du systeme.
# / Bench CA. Empty on a remote server: real certificates, checked with system CAs.
AUTORITE_DU_BANC = os.environ.get("BANC_AUTORITE", "/certs/autorite.pem") or True
ADRESSE_DE_MAILPIT = "http://mailpit:8025"
ADRESSE_DU_FAUX_STRIPE = "http://faux-stripe:8080"


def lire_banc_json():
    """Description du banc ecrite par preparer_banc_de_charge. / Bench description."""
    with open(CHEMIN_DE_BANC_JSON, encoding="utf-8") as fichier:
        return json.load(fichier)


def ip_d_un_appareil(numero):
    """
    IP vue par Lespass pour un appareil ou un visiteur : dans 100.64.0.0/10, hors de
    172.16.0.0/12 que le nginx de production prend pour un intermediaire (SPEC §5.7).
    / IP seen by Lespass for a device or visitor, outside the trusted 172.16.0.0/12.
    """
    return f"100.{64 + (numero // 65536) % 64}.{(numero // 256) % 256}.{numero % 256}"


def preparer_une_session(client, ip_vue_par_lespass):
    """
    Pose le certificat du banc et l'IP choisie (X-Forwarded-For) sur un client.
    / Sets the bench CA and the chosen IP on a client.
    """
    client.verify = AUTORITE_DU_BANC
    client.headers["X-Forwarded-For"] = ip_vue_par_lespass
    return client


def lire_le_jeton_csrf(texte_de_la_page, client):
    """
    Le jeton CSRF : dans `hx-headers` de la page, sinon dans le cookie csrftoken.
    / CSRF token: from the page's hx-headers, else from the csrftoken cookie.
    """
    trouve = re.search(r'X-CSRFToken"\s*:\s*"([^"]+)"', texte_de_la_page)
    if trouve:
        return trouve.group(1)
    for cookie in client.cookies:
        if cookie.name == "csrftoken":
            return cookie.value
    return ""


def identifiants_des_mails_deja_recus(email):
    """
    Identifiants des mails deja dans mailpit pour cet email. A relever AVANT de demander
    un code : le mail du code part par Celery, en differe, et l'ancien mail d'une
    connexion precedente serait sinon lu a sa place.
    / Ids of mails already in mailpit for this email, to skip an older code.
    """
    reponse = requests.get(
        f"{ADRESSE_DE_MAILPIT}/api/v1/search",
        params={"query": f'to:"{email}"', "limit": 50},
        timeout=10,
    )
    identifiants = set()
    for message in reponse.json().get("messages") or []:
        identifiants.add(message["ID"])
    return identifiants


def lire_le_code_dans_mailpit(email, mails_a_ignorer, attente_maximale_s=60):
    """
    Lit le code a 6 chiffres du premier NOUVEAU mail envoye a cet email (API de mailpit).
    / Reads the 6-digit code of the first NEW mail sent to this email.
    """
    debut = time.time()
    while time.time() - debut < attente_maximale_s:
        reponse = requests.get(
            f"{ADRESSE_DE_MAILPIT}/api/v1/search",
            params={"query": f'to:"{email}"', "limit": 50},
            timeout=10,
        )
        for resume_du_message in reponse.json().get("messages") or []:
            if resume_du_message["ID"] in mails_a_ignorer:
                continue
            message = requests.get(
                f"{ADRESSE_DE_MAILPIT}/api/v1/message/{resume_du_message['ID']}",
                timeout=10,
            ).json()
            trouve = re.search(r"\b(\d{6})\b", message.get("Text", ""))
            if trouve:
                return trouve.group(1)
        time.sleep(0.5)
    raise RuntimeError(f"Aucun code recu dans mailpit pour {email}")


def se_connecter_par_code(client, adresse_du_lieu, email, nom_pour_locust=None):
    """
    Connexion par code, comme une personne : le lieu renvoie au guichet commun, le guichet
    envoie un code par mail, on le lit dans mailpit, on le saisit, puis le guichet renvoie
    au lieu avec un ticket. A la fin, le client a une session sur le lieu.
    / Login by code, like a person: venue -> desk -> mailed code -> back to the venue.

    :param nom_pour_locust: prefixe des noms de requetes dans les statistiques Locust
    """

    def nom(etape):
        return {"name": f"{nom_pour_locust} {etape}"} if nom_pour_locust else {}

    reponse = client.get(
        f"{adresse_du_lieu}/connexion/",
        params={"next": "/my_account/"},
        allow_redirects=False,
        **nom("connexion"),
    )
    adresse_du_guichet = reponse.headers["Location"]
    reponse = client.get(adresse_du_guichet, **nom("guichet"))
    parametres = urllib.parse.parse_qs(urllib.parse.urlparse(adresse_du_guichet).query)
    domaine_du_lieu = parametres["lieu"][0]
    state = parametres["state"][0]
    racine_du_guichet = "https://" + urllib.parse.urlparse(adresse_du_guichet).hostname
    entetes = {
        "X-CSRFToken": lire_le_jeton_csrf(reponse.text, client),
        "Referer": adresse_du_guichet,
        "HX-Request": "true",
    }
    mails_deja_recus = identifiants_des_mails_deja_recus(email)
    client.post(
        f"{racine_du_guichet}/sso/code/",
        data={"email": email, "lieu": domaine_du_lieu, "state": state},
        headers=entetes,
        **nom("envoi du code"),
    )
    code = lire_le_code_dans_mailpit(email, mails_deja_recus)
    reponse = client.post(
        f"{racine_du_guichet}/sso/code/verifier/",
        data={"email": email, "code": code, "lieu": domaine_du_lieu, "state": state},
        headers=entetes,
        allow_redirects=False,
        **nom("verification du code"),
    )
    adresse_de_retour = reponse.headers.get("HX-Redirect") or reponse.headers.get(
        "Location"
    )
    if not adresse_de_retour:
        raise RuntimeError(
            f"Connexion refusee pour {email} (code {reponse.status_code})"
        )
    client.get(adresse_de_retour, **nom("retour au lieu"))


def payer_au_faux_stripe(adresse_de_paiement, montant_en_centimes=None):
    """
    Geste de paiement : le faux Stripe passe la session a « payee » et envoie les webhooks.
    / Payment gesture on the fake Stripe.

    :param adresse_de_paiement: l'URL de la session renvoyee par Lespass ou l'ancien Fedow
    :return: la session payee (dict)
    """
    identifiant_de_session = adresse_de_paiement.rstrip("/").split("/")[-1]
    donnees = {}
    if montant_en_centimes is not None:
        donnees["montant"] = str(montant_en_centimes)
    reponse = requests.post(
        f"{ADRESSE_DU_FAUX_STRIPE}/banc/payer/{identifiant_de_session}",
        data=donnees,
        timeout=60,
    )
    reponse.raise_for_status()
    return reponse.json()["session"]


def recharger_en_ligne(
    client, adresse_du_lieu, montant_en_centimes, nom_pour_locust=None
):
    """
    Recharge FED en ligne, client deja connecte : /my_account/refill_wallet/ -> session
    creee par l'ancien Fedow sur le faux Stripe -> paiement -> webhook signe vers l'ancien
    Fedow -> retour sur Lespass (return_refill_wallet).
    / Online FED refill for a logged-in client.
    """

    def nom(etape):
        return {"name": f"{nom_pour_locust} {etape}"} if nom_pour_locust else {}

    reponse = client.get(
        f"{adresse_du_lieu}/my_account/refill_wallet/",
        headers={"HX-Request": "true"},
        allow_redirects=False,
        **nom("demande de recharge"),
    )
    adresse_de_paiement = reponse.headers.get("HX-Redirect")
    if not adresse_de_paiement or "checkout" not in adresse_de_paiement:
        raise RuntimeError(f"Pas de session de paiement (code {reponse.status_code})")
    session_payee = payer_au_faux_stripe(adresse_de_paiement, montant_en_centimes)
    client.get(session_payee["success_url"], **nom("retour de paiement"))
    return session_payee


class CaisseConnectee:
    """
    Une caisse LaBoutik connectee : bridge (cle API), carte primaire, point de vente.
    Garde ce qu'il faut pour vendre : jeton CSRF, point de vente, carte primaire.
    / A logged-in LaBoutik register: bridge, primary card, point of sale.
    """

    def __init__(self, client, adresse_du_lieu, terminal):
        self.client = client
        self.adresse_du_lieu = adresse_du_lieu
        self.terminal = terminal
        self.uuid_du_point_de_vente = terminal["point_de_vente_uuid"]
        self.carte_primaire = terminal["carte_primaire"]

    def ouvrir(self):
        """
        Comme l'application Android : formulaire POST anonyme vers le bridge, puis la
        carte primaire, puis le point de vente.
        / Like the Android app: anonymous form POST to the bridge, then primary card, then POS.
        """
        reponse = self.client.post(
            f"{self.adresse_du_lieu}/laboutik/auth/bridge/",
            data={"api_key": self.terminal["cle_api"], "type_app": "android"},
            name="caisse bridge",
        )
        if reponse.status_code != 200:
            raise RuntimeError(f"Bridge refuse : {reponse.status_code}")
        self.client.headers.update(
            {
                "X-CSRFToken": lire_le_jeton_csrf(reponse.text, self.client),
                "Referer": f"{self.adresse_du_lieu}/laboutik/caisse/",
                "HX-Request": "true",
            }
        )
        reponse = self.client.post(
            f"{self.adresse_du_lieu}/laboutik/caisse/carte_primaire/",
            data={"tag_id": self.carte_primaire, "type_app": "android"},
            name="caisse carte primaire",
        )
        adresse_du_point_de_vente = reponse.headers.get("HX-Redirect")
        if not adresse_du_point_de_vente:
            raise RuntimeError(f"Carte primaire refusee : {reponse.status_code}")
        self.client.get(
            f"{self.adresse_du_lieu}{adresse_du_point_de_vente}",
            name="caisse point de vente",
        )

    def donnees_du_panier(self, articles):
        # Le responsable de caisse est dans la session (cookie), posee par
        # l'ouverture par carte primaire : rien a envoyer de plus.
        # / The register manager lives in the session cookie set at opening.
        donnees = {
            "uuid_pv": self.uuid_du_point_de_vente,
            "type_app": "android",
        }
        for article in articles:
            cle = f"repid-{article['produit']}--{article['prix']}"
            donnees[cle] = str(int(donnees.get(cle, 0)) + 1)
        return donnees

    def vendre(
        self,
        articles,
        moyen_de_paiement,
        tag_de_la_carte_cliente=None,
        prefixe_des_noms="caisse",
    ):
        """
        Une vente : choix du moyen de paiement, ecran de lecture de la carte (NFC
        seulement), paiement. Renvoie « succes », « fonds insuffisants », « complement »
        ou « erreur ».
        `prefixe_des_noms` range les requetes dans Locust : « caisse » pour une vente,
        « recharge » pour une recharge (meme parcours, comptee a part).
        / One sale; returns the outcome. The prefix files the requests in Locust.
        """
        donnees = self.donnees_du_panier(articles)
        reponse = self.client.post(
            f"{self.adresse_du_lieu}/laboutik/paiement/moyens_paiement/",
            data=donnees,
            name=f"{prefixe_des_noms} moyens de paiement",
        )
        trouve = re.search(
            r'cle_idempotence_paiement[^>]*value="([^"]+)"', reponse.text
        )
        if not trouve:
            return "erreur"
        donnees["cle_idempotence_paiement"] = trouve.group(1)
        donnees["moyen_paiement"] = moyen_de_paiement
        if moyen_de_paiement == "nfc":
            total_en_centimes = sum(article["centimes"] for article in articles)
            self.client.get(
                f"{self.adresse_du_lieu}/laboutik/paiement/lire_nfc/",
                params={"total": total_en_centimes},
                name=f"{prefixe_des_noms} lecture NFC",
            )
            donnees["tag_id"] = tag_de_la_carte_cliente
        else:
            donnees["given_sum"] = "0"
            if tag_de_la_carte_cliente:
                donnees["tag_id"] = tag_de_la_carte_cliente
        reponse = self.client.post(
            f"{self.adresse_du_lieu}/laboutik/paiement/payer/",
            data=donnees,
            name=f"{prefixe_des_noms} payer ({moyen_de_paiement})",
        )
        return lire_le_resultat_du_paiement(reponse)


def lire_le_resultat_du_paiement(reponse):
    """
    Lit l'issue d'un paiement dans le partiel renvoye.
    / Reads the payment outcome from the returned partial.
    """
    if reponse.status_code >= 500:
        return "erreur"
    texte = reponse.text
    if 'data-testid="paiement-succes"' in texte:
        return "succes"
    if "complement" in texte.lower():
        return "complement"
    if "insuffisant" in texte.lower() or "insufficient" in texte.lower():
        return "fonds insuffisants"
    return "erreur"
