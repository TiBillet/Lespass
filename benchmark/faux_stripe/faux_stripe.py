"""
Faux Stripe du banc de charge : un petit serveur HTTP a etat.
/ The load bench's fake Stripe: a small stateful HTTP server.

LOCALISATION : benchmark/faux_stripe/faux_stripe.py (conteneur charge_faux_stripe)

POURQUOI PAS `stripe-mock` : il ne garde aucun etat (une session de paiement ne passe
jamais a « payee ») et n'envoie aucun webhook. Or Lespass lit `payment_status == "paid"`,
et l'ancien Fedow credite le FED a la reception du webhook.
Voir TECH_DOC/SESSIONS/CHARGE/SPEC.md §5.5.
/ stripe-mock is stateless and sends no webhooks.

CE QU'IL IMITE (l'API Stripe v1, appelee par la bibliotheque `stripe` via STRIPE_API_BASE) :
- POST /v1/<ressource>            cree un objet (produit, prix, compte, session...) ;
- GET  /v1/<ressource>/<id>       relit un objet ;
- POST /v1/<ressource>/<id>       modifie un objet ;
- GET  /v1/<ressource>            liste les objets (format « list » de Stripe).
Les sessions de paiement (`checkout/sessions`) ont un traitement a part : leur montant
total est calcule a partir des prix, et elles passent a « payee » au geste de paiement.

L'API DU BANC (appelee par le generateur et les scripts, pas par Lespass) :
- POST /banc/payer/<id_session>   geste de paiement ; corps optionnel `montant=<centimes>`
                                  pour un prix a montant libre (recharge de l'ancien Fedow).
                                  Envoie ensuite le webhook `checkout.session.completed`
                                  aux deux serveurs, comme le vrai Stripe ;
- POST /banc/sauvegarder          ecrit l'etat dans le fichier d'etat ;
- GET  /banc/etat                 renvoie tout l'etat (pour les instantanes) ;
- GET  /banc/journal              renvoie le journal des sessions payees et des webhooks.

FLUX D'UN PAIEMENT :
1. Lespass (ou l'ancien Fedow) cree la session : POST /v1/checkout/sessions.
2. Le generateur « paie » : POST /banc/payer/<id>.
3. Le faux Stripe calcule `amount_total`, passe la session a « paid », puis envoie le
   webhook a Lespass (domaine de success_url) et a l'ancien Fedow (signe).
4. Le generateur suit success_url ; Lespass relit la session (GET) et la trouve payee.

Bibliotheque standard seulement : le conteneur n'installe rien.
/ Standard library only.
"""

import hashlib
import hmac
import json
import os
import secrets
import ssl
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Le fichier ou l'etat est garde entre deux redemarrages (instantanes du banc).
# / Where the state is kept between restarts (bench snapshots).
FICHIER_D_ETAT = os.environ.get("FAUX_STRIPE_FICHIER_ETAT", "/etat/faux_stripe.json")

# Secret de signature des webhooks de l'ancien Fedow (STRIPE_ENDPOINT_SECRET_TEST).
# / Signing secret of the old Fedow's webhooks.
SECRET_DES_WEBHOOKS = os.environ.get("FAUX_STRIPE_SECRET_WEBHOOK", "whsec_banc_faux")

# Adresse du webhook de l'ancien Fedow. Celui de Lespass se deduit de success_url.
# / Old Fedow's webhook address. Lespass's comes from success_url.
URL_WEBHOOK_FEDOW = os.environ.get(
    "FAUX_STRIPE_WEBHOOK_FEDOW", "https://fedow.tibillet.banc/webhook_stripe/"
)

# Prefixe des identifiants, comme chez Stripe (prod_..., price_..., cs_test_...).
# / Id prefixes, like Stripe.
PREFIXES_DES_IDENTIFIANTS = {
    "products": "prod",
    "prices": "price",
    "accounts": "acct",
    "checkout/sessions": "cs_test",
    "payment_intents": "pi",
    "customers": "cus",
    "refunds": "re",
    "account_links": "acctlink",
    "subscriptions": "sub",
    "invoices": "in",
}

# Nom de l'objet renvoye dans le champ « object », comme chez Stripe.
# / Object name returned in the "object" field.
NOMS_DES_OBJETS = {
    "products": "product",
    "prices": "price",
    "accounts": "account",
    "checkout/sessions": "checkout.session",
    "payment_intents": "payment_intent",
    "customers": "customer",
    "refunds": "refund",
    "account_links": "account_link",
    "subscriptions": "subscription",
    "invoices": "invoice",
}

verrou_de_l_etat = threading.Lock()
etat = {"objets": {}, "journal": []}


def charger_l_etat():
    """Relit l'etat garde sur disque, s'il existe. / Loads the saved state, if any."""
    global etat
    if os.path.exists(FICHIER_D_ETAT):
        with open(FICHIER_D_ETAT, encoding="utf-8") as fichier:
            etat = json.load(fichier)
        print(f"Faux Stripe : etat relu ({len(etat['objets'])} objets)", flush=True)


def sauvegarder_l_etat():
    """Ecrit l'etat sur disque. / Writes the state to disk."""
    dossier = os.path.dirname(FICHIER_D_ETAT)
    if dossier:
        os.makedirs(dossier, exist_ok=True)
    with verrou_de_l_etat:
        contenu = json.dumps(etat)
    with open(FICHIER_D_ETAT, "w", encoding="utf-8") as fichier:
        fichier.write(contenu)


def poser_une_valeur(dictionnaire, chemin_de_cles, valeur):
    """
    Range une valeur a un chemin de cles « a[b][0][c] », comme le fait Stripe.
    Une cle qui est un nombre fabrique une liste.
    / Puts a value at a bracket key path; numeric keys build lists.
    """
    courant = dictionnaire
    for position, cle in enumerate(chemin_de_cles):
        derniere_cle = position == len(chemin_de_cles) - 1
        cle_suivante = None if derniere_cle else chemin_de_cles[position + 1]
        conteneur_attendu = (
            [] if (cle_suivante is not None and cle_suivante.isdigit()) else {}
        )

        if isinstance(courant, list):
            index = int(cle)
            while len(courant) <= index:
                courant.append(None)
            if derniere_cle:
                courant[index] = valeur
            else:
                if courant[index] is None:
                    courant[index] = conteneur_attendu
                courant = courant[index]
        else:
            if derniere_cle:
                courant[cle] = valeur
            else:
                if cle not in courant:
                    courant[cle] = conteneur_attendu
                courant = courant[cle]


def lire_les_parametres(texte_du_formulaire):
    """
    Transforme un corps « a[b]=1&c=2 » (format de la bibliotheque stripe) en dictionnaire.
    / Turns a Stripe form body into a nested dict.
    """
    parametres = {}
    for nom, valeur in urllib.parse.parse_qsl(
        texte_du_formulaire, keep_blank_values=True
    ):
        if nom.endswith("[]"):
            nom = nom[:-2]
        morceaux = nom.replace("]", "").split("[")
        poser_une_valeur(parametres, morceaux, valeur)
    return parametres


def convertir_les_nombres(objet):
    """
    La bibliotheque stripe envoie tout en texte. Lespass lit des entiers (montants,
    quantites) : on reconvertit les champs numeriques connus.
    / The stripe library sends text; convert known numeric fields back to integers.
    """
    champs_numeriques = {
        "unit_amount",
        "quantity",
        "amount",
        "amount_total",
        "minimum",
        "maximum",
        "preset",
    }
    if isinstance(objet, dict):
        for cle, valeur in objet.items():
            if (
                cle in champs_numeriques
                and isinstance(valeur, str)
                and valeur.lstrip("-").isdigit()
            ):
                objet[cle] = int(valeur)
            else:
                convertir_les_nombres(valeur)
    elif isinstance(objet, list):
        for element in objet:
            convertir_les_nombres(element)
    return objet


def fabriquer_un_identifiant(ressource):
    prefixe = PREFIXES_DES_IDENTIFIANTS.get(ressource, "obj")
    return f"{prefixe}_{secrets.token_hex(12)}"


def creer_un_objet(ressource, parametres):
    """Cree et range un objet Stripe. / Creates and stores a Stripe object."""
    objet = convertir_les_nombres(dict(parametres))
    objet["id"] = fabriquer_un_identifiant(ressource)
    objet["object"] = NOMS_DES_OBJETS.get(ressource, ressource)
    objet["created"] = int(time.time())
    objet["livemode"] = False
    objet.setdefault("metadata", {})

    if ressource == "prices":
        objet.setdefault("active", True)
        objet.setdefault("currency", "eur")
        objet.setdefault("type", "recurring" if "recurring" in objet else "one_time")
    if ressource == "products":
        objet.setdefault("active", True)
    if ressource == "accounts":
        objet.setdefault("charges_enabled", True)
        objet.setdefault("payouts_enabled", True)
        objet.setdefault("details_submitted", True)
        objet.setdefault(
            "capabilities",
            {
                "card_payments": "active",
                "transfers": "active",
                "sepa_debit_payments": "active",
            },
        )
    if ressource == "account_links":
        objet["url"] = "https://faux-stripe.banc/onboarding"
    if ressource == "checkout/sessions":
        objet["status"] = "open"
        objet["payment_status"] = "unpaid"
        objet["amount_total"] = calculer_le_montant_de_la_session(
            objet, montant_libre=None
        )
        objet["currency"] = "eur"
        objet["payment_intent"] = None
        objet["subscription"] = None
        objet["url"] = f"https://faux-stripe.banc/checkout/{objet['id']}"
        objet.setdefault("customer_details", {"email": objet.get("customer_email")})

    with verrou_de_l_etat:
        etat["objets"][objet["id"]] = {"ressource": ressource, "objet": objet}
    return objet


def calculer_le_montant_de_la_session(session, montant_libre):
    """
    Somme des lignes : prix unitaire x quantite. Un prix a montant libre
    (`custom_unit_amount`) prend le montant donne au geste de paiement.
    / Sum of line items; a pay-what-you-want price takes the amount given at payment.
    """
    total_en_centimes = 0
    for ligne in session.get("line_items", []) or []:
        if not ligne:
            continue
        quantite = int(ligne.get("quantity", 1) or 1)
        prix_unitaire = None
        identifiant_du_prix = ligne.get("price")
        if identifiant_du_prix:
            with verrou_de_l_etat:
                prix_range = etat["objets"].get(identifiant_du_prix)
            if prix_range:
                prix = prix_range["objet"]
                if prix.get("custom_unit_amount") and montant_libre is not None:
                    prix_unitaire = int(montant_libre)
                else:
                    prix_unitaire = prix.get("unit_amount")
        donnees_de_prix = ligne.get("price_data")
        if donnees_de_prix and prix_unitaire is None:
            prix_unitaire = donnees_de_prix.get("unit_amount")
        if prix_unitaire is None and montant_libre is not None:
            prix_unitaire = int(montant_libre)
        total_en_centimes += int(prix_unitaire or 0) * quantite
    return total_en_centimes


def signer_le_webhook(charge_utile_texte):
    """En-tete Stripe-Signature : t=<horodatage>,v1=<HMAC-SHA256>. / Stripe-Signature header."""
    horodatage = int(time.time())
    message_a_signer = f"{horodatage}.{charge_utile_texte}".encode()
    signature = hmac.new(
        SECRET_DES_WEBHOOKS.encode(), message_a_signer, hashlib.sha256
    ).hexdigest()
    return f"t={horodatage},v1={signature}"


def envoyer_un_webhook(url, session):
    """
    Envoie `checkout.session.completed` a une adresse, et note la reponse dans le journal.
    Les certificats du banc sont signes par l'autorite locale (SSL_CERT_FILE).
    / Sends checkout.session.completed to one address and logs the answer.
    """
    evenement = {
        "id": f"evt_{secrets.token_hex(12)}",
        "object": "event",
        "type": "checkout.session.completed",
        "created": int(time.time()),
        "livemode": False,
        "api_version": "2024-06-20",
        "data": {"object": session},
    }
    charge_utile_texte = json.dumps(evenement)
    requete = urllib.request.Request(
        url,
        data=charge_utile_texte.encode(),
        headers={
            "Content-Type": "application/json",
            "Stripe-Signature": signer_le_webhook(charge_utile_texte),
        },
        method="POST",
    )
    contexte_tls = ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE"))
    debut = time.time()
    try:
        with urllib.request.urlopen(
            requete, timeout=30, context=contexte_tls
        ) as reponse:
            code_http = reponse.status
    except urllib.error.HTTPError as erreur:
        code_http = erreur.code
    except Exception as erreur:
        code_http = f"erreur: {erreur}"
    duree_en_ms = int((time.time() - debut) * 1000)
    with verrou_de_l_etat:
        etat["journal"].append(
            {
                "quand": int(time.time()),
                "type": "webhook",
                "url": url,
                "session": session["id"],
                "code_http": code_http,
                "duree_ms": duree_en_ms,
            }
        )
    return code_http


def payer_une_session(identifiant_de_session, montant_libre):
    """Geste de paiement du generateur. / The generator's payment gesture."""
    with verrou_de_l_etat:
        objet_range = etat["objets"].get(identifiant_de_session)
    if not objet_range or objet_range["ressource"] != "checkout/sessions":
        return None, "session inconnue"
    session = objet_range["objet"]
    if session["payment_status"] == "paid":
        return session, "deja payee"

    session["amount_total"] = calculer_le_montant_de_la_session(session, montant_libre)
    session["payment_status"] = "paid"
    session["status"] = "complete"
    session["payment_intent"] = fabriquer_un_identifiant("payment_intents")
    with verrou_de_l_etat:
        etat["journal"].append(
            {
                "quand": int(time.time()),
                "type": "paiement",
                "session": session["id"],
                "amount_total": session["amount_total"],
                "success_url": session.get("success_url"),
            }
        )

    # Les deux serveurs recoivent l'evenement, comme avec le vrai Stripe : Lespass
    # (domaine de success_url) repond 205 aux recharges, l'ancien Fedow 203 aux billets.
    # / Both servers receive the event, like with the real Stripe.
    adresses = [URL_WEBHOOK_FEDOW]
    url_de_retour = session.get("success_url") or ""
    if url_de_retour.startswith("https://"):
        domaine_du_lieu = urllib.parse.urlparse(url_de_retour).netloc
        adresses.append(f"https://{domaine_du_lieu}/api/webhook_stripe/")
    for adresse in adresses:
        envoyer_un_webhook(adresse, session)
    return session, "payee"


def reponse_liste(ressource, parametres_de_requete):
    with verrou_de_l_etat:
        objets = [
            r["objet"] for r in etat["objets"].values() if r["ressource"] == ressource
        ]
    limite = int(parametres_de_requete.get("limit", ["100"])[0])
    return {
        "object": "list",
        "data": objets[:limite],
        "has_more": False,
        "url": f"/v1/{ressource}",
    }


class GestionnaireDuFauxStripe(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        # Journal court sur la sortie du conteneur. / Short log on the container output.
        print(
            f"{self.command} {self.path} -> {args[1] if len(args) > 1 else ''}",
            flush=True,
        )

    def repondre(self, code_http, donnees):
        corps = json.dumps(donnees).encode()
        self.send_response(code_http)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Request-Id", f"req_{secrets.token_hex(8)}")
        self.end_headers()
        self.wfile.write(corps)

    def lire_le_corps(self):
        longueur = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(longueur).decode() if longueur else ""

    def decouper_le_chemin(self):
        """
        /v1/checkout/sessions/cs_x -> ("checkout/sessions", "cs_x")
        / Splits a /v1/... path into (resource, id).
        """
        adresse = urllib.parse.urlparse(self.path)
        morceaux = [m for m in adresse.path.split("/") if m][1:]
        parametres_de_requete = urllib.parse.parse_qs(adresse.query)
        if not morceaux:
            return None, None, parametres_de_requete
        if morceaux[0] == "checkout":
            ressource = "/".join(morceaux[:2])
            reste = morceaux[2:]
        else:
            ressource = morceaux[0]
            reste = morceaux[1:]
        identifiant = reste[0] if reste else None
        return ressource, identifiant, parametres_de_requete

    def erreur_stripe(self, code_http, message):
        self.repondre(
            code_http, {"error": {"type": "invalid_request_error", "message": message}}
        )

    def do_GET(self):
        if self.path.startswith("/banc/etat"):
            with verrou_de_l_etat:
                self.repondre(200, etat)
            return
        if self.path.startswith("/banc/journal"):
            with verrou_de_l_etat:
                self.repondre(200, etat["journal"])
            return
        if self.path.startswith("/banc/sante"):
            self.repondre(200, {"ok": True})
            return

        ressource, identifiant, parametres_de_requete = self.decouper_le_chemin()
        if not ressource:
            self.erreur_stripe(404, "chemin inconnu")
            return
        if identifiant is None:
            self.repondre(200, reponse_liste(ressource, parametres_de_requete))
            return
        with verrou_de_l_etat:
            objet_range = etat["objets"].get(identifiant)
        if not objet_range:
            self.erreur_stripe(404, f"No such {ressource}: '{identifiant}'")
            return
        self.repondre(200, objet_range["objet"])

    def do_POST(self):
        corps = self.lire_le_corps()

        if self.path.startswith("/banc/payer/"):
            identifiant_de_session = self.path.rstrip("/").split("/")[-1]
            parametres = urllib.parse.parse_qs(corps)
            montant_libre = parametres.get("montant", [None])[0]
            session, resultat = payer_une_session(identifiant_de_session, montant_libre)
            if session is None:
                self.repondre(404, {"resultat": resultat})
            else:
                self.repondre(200, {"resultat": resultat, "session": session})
            return
        if self.path.startswith("/banc/sauvegarder"):
            sauvegarder_l_etat()
            self.repondre(200, {"ok": True, "fichier": FICHIER_D_ETAT})
            return

        ressource, identifiant, _parametres_de_requete = self.decouper_le_chemin()
        if not ressource:
            self.erreur_stripe(404, "chemin inconnu")
            return
        parametres = lire_les_parametres(corps)

        if identifiant is None:
            self.repondre(200, creer_un_objet(ressource, parametres))
            return

        # Modification d'un objet existant. / Update of an existing object.
        with verrou_de_l_etat:
            objet_range = etat["objets"].get(identifiant)
        if not objet_range:
            self.erreur_stripe(404, f"No such {ressource}: '{identifiant}'")
            return
        objet_range["objet"].update(convertir_les_nombres(parametres))
        self.repondre(200, objet_range["objet"])

    def do_DELETE(self):
        _ressource, identifiant, _parametres = self.decouper_le_chemin()
        with verrou_de_l_etat:
            etat["objets"].pop(identifiant, None)
        self.repondre(200, {"id": identifiant, "deleted": True})


if __name__ == "__main__":
    charger_l_etat()
    port = int(os.environ.get("FAUX_STRIPE_PORT", "8080"))
    serveur = ThreadingHTTPServer(("0.0.0.0", port), GestionnaireDuFauxStripe)
    print(f"Faux Stripe du banc a l'ecoute sur le port {port}", flush=True)
    serveur.serve_forever()
