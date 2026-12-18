/**
 * DÉCISIONS DE L'APPLICATION SCAN — fonctions pures
 * / Scan app decisions — pure functions
 *
 * LOCALISATION : scan-app/scan-app/www/js/decisions.js
 *
 * Ce fichier ne touche ni l'écran, ni le réseau, ni la base locale.
 * Chaque fonction reçoit des valeurs et renvoie une réponse.
 * On peut donc les tester avec Node, sans téléphone.
 * / No screen, no network, no local database: every function can run in Node.
 *
 * Utilisé par : api.js, rsa.js, db.js, scanner.js, events.js, list.js, pairing.js.
 * Chargé AVANT ces fichiers dans chaque page HTML.
 * / Loaded before the other scripts of each page.
 */

// ---------------------------------------------------------------------------
// 1. Phrases montrées au portier, une par code
// / 1. Sentences shown to the door staff, one per code
// ---------------------------------------------------------------------------

/**
 * Table des codes et de leur phrase en français.
 * / Table of codes and their French sentence.
 *
 * Les codes du serveur viennent de BaseBillet/views_scan.py (champ "code").
 * Les codes qui commencent par "app_" sont fabriqués par l'application.
 * / Server codes come from BaseBillet/views_scan.py; "app_" codes are made by the app.
 */
const PHRASES_DES_CODES = {
  // Réponses de scan du serveur
  // / Server scan answers
  ticket_scanned: "Billet scanné, bonne soirée.",
  ticket_already_scanned: "Billet déjà scanné.",
  ticket_canceled: "Billet annulé.",
  ticket_not_valid: "Billet non payé ou désactivé.",
  missing_event_uuid: "Aucun événement choisi. Revenez à la liste des événements.",
  missing_qrcode: "QR code vide.",
  invalid_qrcode: "QR code faux ou abîmé.",
  invalid_uuid: "QR code faux ou abîmé.",
  invalid_signature: "QR code faux ou abîmé.",
  ticket_not_found: "Billet inconnu dans ce lieu.",
  wrong_event: "Billet pour un autre événement.",
  event_not_found: "Événement introuvable sur le serveur.",
  nothing_to_validate: "Aucun autre billet à valider.",
  reservation_validated: "Billets de la réservation validés.",

  // Réponses de l'appairage
  // / Pairing answers
  pairing_expired:
    "QR d'appairage expiré (valable 5 minutes). Rechargez la page de l'administration et scannez le nouveau QR.",
  pairing_already_used:
    "Ce QR d'appairage a déjà servi. Créez un nouvel appareil dans l'administration.",
  pairing_invalid: "QR d'appairage non reconnu par le serveur.",

  // Codes fabriqués par l'application
  // / Codes made by the app
  app_api_key_refused:
    "Le serveur refuse la clé de cet appareil. Refaites l'appairage.",
  app_server_error: "Erreur du serveur. Réessayez dans un moment.",
  app_network_error: "Pas de réponse du serveur. Vérifiez le réseau.",
  app_unreadable_answer:
    "Réponse illisible du serveur (wifi avec page de connexion ?).",
  app_offline_no_public_key:
    "Ouvrez la liste des événements une fois avec du réseau.",
  app_offline_already_seen: "Billet déjà scanné sur cet appareil.",
  app_qr_without_uuid: "Ce QR code n'est pas un billet.",
  app_offline_wrong_key_or_forged: "Billet non valable pour cet événement (ou falsifié).",
  app_offline_accepted: "Signature du billet vérifiée sur ce téléphone.",
  app_ticket_with_instruction: "Billet validé, à vérifier avant d'entrer.",
  app_not_paired: "Cet appareil n'est pas appairé. Faites l'appairage.",
  app_no_event_selected: "Aucun événement choisi. Revenez à la liste des événements.",
  app_pairing_not_https:
    "Ce QR n'est pas un QR d'appairage TiBillet (adresse https:// attendue).",
  app_unexpected_error: "Erreur inattendue. Réessayez.",
};

/**
 * Donne la phrase française d'un code.
 * / Returns the French sentence of a code.
 *
 * @param {string} code - code du serveur ou de l'application
 * @returns {string} la phrase, ou une phrase générique si le code est inconnu
 */
function phraseDuCode(code) {
  const phraseConnue = PHRASES_DES_CODES[code];
  if (phraseConnue) {
    return phraseConnue;
  }
  return "Billet refusé.";
}

// ---------------------------------------------------------------------------
// 2. Lire une réponse du serveur
// / 2. Reading a server answer
// ---------------------------------------------------------------------------

/**
 * Lit un texte JSON sans jamais planter.
 * / Parses JSON text without ever throwing.
 *
 * Un wifi avec page de connexion (portail captif) renvoie du HTML au lieu du JSON.
 * Dans ce cas, et pour tout texte illisible, on renvoie null.
 * / A captive portal answers HTML: any unreadable text gives null.
 *
 * @param {string} texte - le corps de la réponse
 * @returns {Object|Array|null}
 */
function lireJsonSansPlanter(texte) {
  if (typeof texte !== "string" || texte === "") {
    return null;
  }
  try {
    return JSON.parse(texte);
  } catch (erreurDeLecture) {
    return null;
  }
}

/**
 * Dit si un statut HTTP veut dire « le réseau ne marche pas ».
 * / Tells whether an HTTP status means "the network is down".
 *
 * cordova.plugin.http donne un statut négatif quand la requête n'arrive pas
 * (-1 erreur, -3 serveur introuvable, -4 délai dépassé, -6 pas connecté).
 * 502, 503 et 504 viennent d'un proxy quand le serveur ne répond plus.
 * Un 500 n'est PAS une panne réseau : le serveur a répondu, avec une erreur.
 * / Negative status, 0, 502, 503, 504 = network down. 500 is a server error.
 *
 * @param {number} statutHttp
 * @returns {boolean}
 */
function estUnePanneReseau(statutHttp) {
  if (typeof statutHttp !== "number") {
    return true;
  }
  if (statutHttp <= 0) {
    return true;
  }
  if (statutHttp === 502 || statutHttp === 503 || statutHttp === 504) {
    return true;
  }
  return false;
}

/**
 * Trouve le code d'une réponse de scan, même avec un ancien serveur.
 * / Finds the code of a scan answer, even from an old server.
 *
 * Un serveur à jour envoie un champ "code".
 * Un ancien serveur (avant la version 1.2 de l'app) n'en envoie pas :
 * on se rabat alors sur le statut HTTP et sur le texte "message" ou "error".
 * Ces textes viennent de BaseBillet/views_scan.py et ne changent pas.
 * / New servers send "code". Old ones: fall back on HTTP status and message text.
 *
 * @param {number} statutHttp
 * @param {Object|null} donnees - le JSON de la réponse (ou null)
 * @returns {string} un code (voir PHRASES_DES_CODES)
 */
function codeDeLaReponse(statutHttp, donnees) {
  const donneesLisibles = donnees !== null && typeof donnees === "object";

  // Serveur à jour : le code est donné tel quel.
  // / Up-to-date server: the code is given as is.
  if (donneesLisibles && typeof donnees.code === "string" && donnees.code !== "") {
    return donnees.code;
  }

  if (statutHttp === 403) {
    return "app_api_key_refused";
  }

  // Textes envoyés par un ancien serveur.
  // / Texts sent by an old server.
  let texteDuServeur = "";
  if (donneesLisibles) {
    texteDuServeur = String(donnees.message || donnees.error || "");
  }

  if (statutHttp === 200) {
    if (!donneesLisibles) {
      return "app_unreadable_answer";
    }
    if (donnees.success === true) {
      return "ticket_scanned";
    }
    if (texteDuServeur === "Ticket already scanned") {
      return "ticket_already_scanned";
    }
    if (texteDuServeur === "Ticket canceled") {
      return "ticket_canceled";
    }
    if (texteDuServeur === "Ticket not valid") {
      return "ticket_not_valid";
    }
    if (donnees.error === "Event error") {
      return "wrong_event";
    }
    return "ticket_not_valid";
  }

  if (statutHttp === 400) {
    if (texteDuServeur === "Invalid ticket signature") {
      return "invalid_signature";
    }
    if (texteDuServeur === "Event uuid is required") {
      return "missing_event_uuid";
    }
    if (texteDuServeur === "QR code data is required") {
      return "missing_qrcode";
    }
    return "invalid_qrcode";
  }

  if (statutHttp === 404) {
    return "ticket_not_found";
  }

  if (statutHttp === 406) {
    if (texteDuServeur === "Event error") {
      return "wrong_event";
    }
    return "missing_qrcode";
  }

  // Un ancien serveur répond 500 quand l'uuid du QR est mal formé.
  // Son texte contient alors « UUID ».
  // / Old servers answer 500 with "UUID" in the text for a malformed uuid.
  if (statutHttp === 500 && texteDuServeur.indexOf("UUID") !== -1) {
    return "invalid_uuid";
  }

  if (estUnePanneReseau(statutHttp)) {
    return "app_network_error";
  }

  return "app_server_error";
}

/**
 * Classe la réponse d'un scan en ligne (POST /scan/ticket/).
 * / Classifies the answer of an online scan.
 *
 * Issues possibles / possible outcomes :
 * - "valide"          : billet accepté, écran vert
 * - "instruction"     : billet accepté, le tarif porte une instruction, écran orange
 * - "refuse"          : billet refusé, écran rouge avec la raison
 * - "panne_reseau"    : pas de réponse utile, on vérifie le billet en local
 * - "cle_refusee"     : 403, on propose de refaire l'appairage
 * - "erreur_serveur"  : 500 et autres, écran rouge « erreur du serveur »
 *
 * @param {number} statutHttp
 * @param {Object|null} donnees
 * @returns {{issue: string, code: string, billet: Object|null, donnees: Object|null}}
 */
function classerLaReponseDuScanEnLigne(statutHttp, donnees) {
  const donneesLisibles = donnees !== null && typeof donnees === "object";
  let billet = null;
  if (donneesLisibles && donnees.ticket && typeof donnees.ticket === "object") {
    billet = donnees.ticket;
  }

  if (estUnePanneReseau(statutHttp)) {
    return { issue: "panne_reseau", code: "app_network_error", billet: null, donnees: null };
  }

  // Un 200 illisible vient d'une page de connexion wifi, pas du serveur :
  // internet ne marche pas, on traite comme une panne réseau.
  // / An unreadable 200 comes from a captive portal: treat as network down.
  if (statutHttp === 200 && !donneesLisibles) {
    return { issue: "panne_reseau", code: "app_unreadable_answer", billet: null, donnees: null };
  }

  if (statutHttp === 403) {
    return { issue: "cle_refusee", code: "app_api_key_refused", billet: null, donnees: donnees };
  }

  // Erreur sans JSON lisible (proxy, pare-feu : 400, 401, 404, 429… en HTML) : ce n'est
  // pas une réponse du serveur Lespass sur le billet, on n'en tire aucune raison de refus.
  // / An error without readable JSON comes from a proxy: no refusal reason can be read.
  if (!donneesLisibles) {
    return { issue: "erreur_serveur", code: "app_unreadable_answer", billet: null, donnees: null };
  }

  const code = codeDeLaReponse(statutHttp, donnees);

  if (code === "app_server_error") {
    return { issue: "erreur_serveur", code: code, billet: null, donnees: donnees };
  }

  if (code === "ticket_scanned") {
    let instructionAuScan = "";
    if (billet && typeof billet.scan_instruction === "string") {
      instructionAuScan = billet.scan_instruction;
    }
    if (instructionAuScan !== "") {
      return { issue: "instruction", code: code, billet: billet, donnees: donnees };
    }
    return { issue: "valide", code: code, billet: billet, donnees: donnees };
  }

  return { issue: "refuse", code: code, billet: billet, donnees: donnees };
}

/**
 * Dit si un scan en ligne doit entrer dans le registre « déjà vu » de l'appareil.
 * / Tells whether an online scan goes into the device's "seen" register.
 *
 * Un billet scanné ou déjà scanné est « vu ».
 * Un billet refusé pour une autre raison (annulé, non payé) n'est pas « vu ».
 * / Scanned or already scanned = seen. Other refusals are not.
 *
 * @param {string} code
 * @returns {boolean}
 */
function leCodeRendLeBilletVu(code) {
  return code === "ticket_scanned" || code === "ticket_already_scanned";
}

// ---------------------------------------------------------------------------
// 3. Synchronisation des billets acceptés hors ligne
// / 3. Syncing tickets accepted offline
// ---------------------------------------------------------------------------

/**
 * Codes de refus du serveur qui disent quelque chose de SÛR sur le billet.
 * Un billet hors ligne n'est « rejete » que pour un de ces codes.
 * / Server refusal codes that say something certain about the ticket.
 */
const CODES_DE_REFUS_SURS_DU_SERVEUR = [
  "ticket_already_scanned",
  "ticket_canceled",
  "ticket_not_valid",
  "missing_event_uuid",
  "missing_qrcode",
  "invalid_qrcode",
  "invalid_uuid",
  "invalid_signature",
  "ticket_not_found",
  "wrong_event",
  "event_not_found",
];

/**
 * Lit le code d'une réponse de scan SEULEMENT s'il est reconnu avec certitude.
 * / Reads the code of a scan answer ONLY when it is recognised for sure.
 *
 * Serveur à jour : le champ "code", s'il est connu.
 * Ancien serveur : les textes exacts de BaseBillet/views_scan.py, avec leur statut.
 * Tout le reste (JSON illisible, texte inconnu, page HTML d'un proxy) donne null :
 * on ne sait pas ce qui s'est passé.
 * / Up-to-date server: a known "code". Old server: exact texts. Anything else: null.
 *
 * @param {number} statutHttp
 * @param {Object|null} donnees
 * @returns {string|null}
 */
function codeReconnuDeLaReponse(statutHttp, donnees) {
  const donneesLisibles = donnees !== null && typeof donnees === "object";
  if (!donneesLisibles) {
    return null;
  }

  if (typeof donnees.code === "string" && donnees.code !== "") {
    if (donnees.code === "ticket_scanned") {
      return "ticket_scanned";
    }
    if (CODES_DE_REFUS_SURS_DU_SERVEUR.indexOf(donnees.code) !== -1) {
      return donnees.code;
    }
    return null;
  }

  const texteDuServeur = String(donnees.message || donnees.error || "");

  if (statutHttp === 200) {
    if (donnees.success === true) {
      return "ticket_scanned";
    }
    if (texteDuServeur === "Ticket already scanned") {
      return "ticket_already_scanned";
    }
    if (texteDuServeur === "Ticket canceled") {
      return "ticket_canceled";
    }
    if (texteDuServeur === "Ticket not valid") {
      return "ticket_not_valid";
    }
    return null;
  }
  if (statutHttp === 400) {
    if (texteDuServeur === "Invalid ticket signature") {
      return "invalid_signature";
    }
    if (texteDuServeur === "Invalid QR code format") {
      return "invalid_qrcode";
    }
    if (texteDuServeur === "Ticket UUID not found in QR code data") {
      return "invalid_qrcode";
    }
    if (texteDuServeur.indexOf("Error decoding QR code data") === 0) {
      return "invalid_qrcode";
    }
    if (texteDuServeur === "Event uuid is required") {
      return "missing_event_uuid";
    }
    if (texteDuServeur === "QR code data is required") {
      return "missing_qrcode";
    }
    return null;
  }
  if (statutHttp === 404 && texteDuServeur === "Ticket not found") {
    return "ticket_not_found";
  }
  if (statutHttp === 406 && texteDuServeur === "Event error") {
    return "wrong_event";
  }
  return null;
}

/**
 * Décide l'état d'un billet hors ligne après son envoi au serveur.
 * / Decides the state of an offline ticket after sending it to the server.
 *
 * États / states :
 * - "synchronise" : le serveur a bien enregistré le scan de CET appareil
 * - "en_attente"  : à renvoyer plus tard
 * - "rejete"      : le serveur refuse le billet pour une raison sûre (annulé, déjà
 *                   scanné ailleurs…), voir codeReconnuDeLaReponse
 *
 * Le billet reste « en_attente » et la synchro s'ARRÊTE pour : panne réseau, 5xx,
 * 403, et toute réponse dont le code n'est pas reconnu avec certitude (page HTML d'un
 * proxy en 400, 401, 404, 429…). Un billet n'est jamais perdu sur un doute.
 * / Pending + stop on network errors, 5xx, 403 and any unrecognised answer.
 *
 * « Déjà scanné » compte comme synchronisé seulement si le scan précédent vient de
 * cet appareil : c'est le cas quand un envoi précédent est arrivé au serveur mais que
 * la réponse s'est perdue.
 * / "Already scanned" counts as synced only when scanned by this very device.
 *
 * @param {number} statutHttp
 * @param {Object|null} donnees
 * @param {string|null} uuidDeCetAppareil
 * @returns {{etat: string, code: string, arreterLaSynchro: boolean}}
 */
function classerLaReponseDeSynchro(statutHttp, donnees, uuidDeCetAppareil) {
  if (estUnePanneReseau(statutHttp)) {
    return { etat: "en_attente", code: "app_network_error", arreterLaSynchro: true };
  }
  if (statutHttp === 403) {
    return { etat: "en_attente", code: "app_api_key_refused", arreterLaSynchro: true };
  }
  if (statutHttp >= 500) {
    return { etat: "en_attente", code: "app_server_error", arreterLaSynchro: true };
  }

  const code = codeReconnuDeLaReponse(statutHttp, donnees);
  if (code === null) {
    return { etat: "en_attente", code: "app_unreadable_answer", arreterLaSynchro: true };
  }

  if (code === "ticket_scanned") {
    return { etat: "synchronise", code: code, arreterLaSynchro: false };
  }

  if (code === "ticket_already_scanned") {
    let uuidDeLAppareilQuiAScanne = null;
    if (donnees.ticket && donnees.ticket.scanned_by) {
      uuidDeLAppareilQuiAScanne = String(donnees.ticket.scanned_by);
    }
    const scanneParCetAppareil =
      uuidDeCetAppareil !== null &&
      uuidDeCetAppareil !== undefined &&
      uuidDeCetAppareil !== "" &&
      uuidDeLAppareilQuiAScanne === String(uuidDeCetAppareil);
    if (scanneParCetAppareil) {
      return { etat: "synchronise", code: code, arreterLaSynchro: false };
    }
  }

  return { etat: "rejete", code: code, arreterLaSynchro: false };
}

/**
 * Lit l'uuid de cet appareil, reçu du serveur à l'appairage.
 * / Reads this device's uuid, received from the server at pairing time.
 *
 * Appairé en 1.2 : clé "deviceUuid".
 * Appairé en 1.1.x : champ "device_uuid" de la réponse d'appairage gardée
 * dans "lastPairingResponse".
 * / 1.2: "deviceUuid". 1.1.x: "device_uuid" inside "lastPairingResponse".
 *
 * @param {function(string): (string|null)} lireDansLeStockage - ex. localStorage.getItem
 * @returns {string|null}
 */
function lireUuidDeCetAppareil(lireDansLeStockage) {
  const uuidEnregistre = lireDansLeStockage("deviceUuid");
  if (uuidEnregistre) {
    return uuidEnregistre;
  }
  const ancienneReponseDAppairage = lireJsonSansPlanter(
    lireDansLeStockage("lastPairingResponse")
  );
  if (ancienneReponseDAppairage && ancienneReponseDAppairage.device_uuid) {
    return String(ancienneReponseDAppairage.device_uuid);
  }
  return null;
}

/**
 * Nombre de jours avant d'effacer un billet hors ligne synchronisé ou rejeté.
 * / Days before deleting a synced or rejected offline ticket.
 */
const JOURS_AVANT_PURGE_DES_BILLETS_HORS_LIGNE = 3;

/**
 * Nombre de jours avant d'effacer un billet du registre « déjà vu ».
 * / Days before deleting a ticket from the "seen" register.
 */
const JOURS_AVANT_PURGE_DES_BILLETS_VUS = 30;

const MILLISECONDES_PAR_JOUR = 24 * 60 * 60 * 1000;

/**
 * Dit si un billet hors ligne peut être effacé.
 * / Tells whether an offline ticket can be deleted.
 *
 * Un billet « en_attente » n'est jamais effacé : il n'est pas encore au serveur.
 * / A pending ticket is never deleted.
 *
 * @param {{etat: string, mis_a_jour_le: number}} billetHorsLigne
 * @param {number} maintenantEnMillisecondes
 * @returns {boolean}
 */
function leBilletHorsLigneEstAPurger(billetHorsLigne, maintenantEnMillisecondes) {
  if (billetHorsLigne.etat === "en_attente") {
    return false;
  }
  const age = maintenantEnMillisecondes - Number(billetHorsLigne.mis_a_jour_le || 0);
  return age > JOURS_AVANT_PURGE_DES_BILLETS_HORS_LIGNE * MILLISECONDES_PAR_JOUR;
}

/**
 * Dit si une entrée du registre « déjà vu » peut être effacée.
 * / Tells whether a "seen" register entry can be deleted.
 *
 * @param {{vu_le: number}} billetVu
 * @param {number} maintenantEnMillisecondes
 * @returns {boolean}
 */
function leBilletVuEstAPurger(billetVu, maintenantEnMillisecondes) {
  const age = maintenantEnMillisecondes - Number(billetVu.vu_le || 0);
  return age > JOURS_AVANT_PURGE_DES_BILLETS_VUS * MILLISECONDES_PAR_JOUR;
}

// ---------------------------------------------------------------------------
// 4. QR code du billet et décision hors ligne
// / 4. Ticket QR code and offline decision
// ---------------------------------------------------------------------------

/**
 * Convertit du base64 « urlsafe » en base64 standard.
 * / Converts urlsafe base64 to standard base64.
 *
 * Le serveur encode en urlsafe (fedow_connect/utils.py) : "-" et "_" au lieu de
 * "+" et "/", et parfois sans "=" à la fin. atob() du navigateur veut le
 * base64 standard, complété par "=" jusqu'à une longueur multiple de 4.
 * / The server uses urlsafe base64; atob() needs standard base64 with padding.
 *
 * @param {string} texteUrlsafe
 * @returns {string}
 */
function urlsafeVersBase64Standard(texteUrlsafe) {
  let texteStandard = String(texteUrlsafe).replace(/-/g, "+").replace(/_/g, "/");
  while (texteStandard.length % 4 !== 0) {
    texteStandard = texteStandard + "=";
  }
  return texteStandard;
}

/**
 * Découpe et lit le QR code d'un billet.
 * / Splits and reads a ticket QR code.
 *
 * Forme du QR (BaseBillet/models.py, Ticket.qrcode) :
 *   "<JSON {"uuid": ...} en base64 urlsafe>:<signature en base64 urlsafe>"
 * Le message signé est le texte de la partie JSON en base64, tel quel.
 * / QR = "<urlsafe b64 JSON>:<urlsafe b64 signature>"; the signed message is the b64 part.
 *
 * @param {string} texteDuQr
 * @param {function(string): string} decoderLeBase64 - atob du navigateur ou de Node
 * @returns {{lisible: boolean, code: string, uuid: string|null,
 *            partieJsonEnBase64: string|null, signatureEnBase64Urlsafe: string|null}}
 */
function decoderLeQrCodeDuBillet(texteDuQr, decoderLeBase64) {
  const resultatIllisible = {
    lisible: false,
    code: "invalid_qrcode",
    uuid: null,
    partieJsonEnBase64: null,
    signatureEnBase64Urlsafe: null,
  };

  if (typeof texteDuQr !== "string") {
    return resultatIllisible;
  }
  const morceaux = texteDuQr.split(":");
  if (morceaux.length !== 2 || morceaux[0] === "" || morceaux[1] === "") {
    return resultatIllisible;
  }
  const partieJsonEnBase64 = morceaux[0];
  const signatureEnBase64Urlsafe = morceaux[1];

  let contenuDuBillet = null;
  try {
    contenuDuBillet = JSON.parse(decoderLeBase64(urlsafeVersBase64Standard(partieJsonEnBase64)));
  } catch (erreurDeLecture) {
    return resultatIllisible;
  }

  const uuidPresent =
    contenuDuBillet !== null &&
    typeof contenuDuBillet === "object" &&
    typeof contenuDuBillet.uuid === "string" &&
    contenuDuBillet.uuid !== "";
  if (!uuidPresent) {
    return {
      lisible: false,
      code: "app_qr_without_uuid",
      uuid: null,
      partieJsonEnBase64: partieJsonEnBase64,
      signatureEnBase64Urlsafe: signatureEnBase64Urlsafe,
    };
  }

  return {
    lisible: true,
    code: "",
    uuid: contenuDuBillet.uuid,
    partieJsonEnBase64: partieJsonEnBase64,
    signatureEnBase64Urlsafe: signatureEnBase64Urlsafe,
  };
}

/**
 * Décide si un billet est accepté hors ligne.
 * / Decides whether a ticket is accepted offline.
 *
 * Accepté seulement si TOUT est vrai, dans cet ordre :
 * 1. le QR est lisible et contient un uuid ;
 * 2. l'appareil a la clé publique de l'événement choisi ;
 * 3. la signature est valide pour cette clé (un billet d'un autre événement échoue ici,
 *    d'où la phrase « non valable pour cet événement (ou falsifié) ») ;
 * 4. cet appareil n'a jamais vu ce billet (en ligne ou hors ligne).
 * Hors ligne, l'appareil ne voit ni annulation, ni non-paiement, ni scan par un
 * autre appareil : c'est le serveur qui tranche à la synchro.
 * / Accepted only if: readable with uuid, key known, signature valid, never seen here.
 *
 * @param {{qrDecode: Object, clePubliqueTrouvee: boolean,
 *          signatureValide: boolean, dejaVuParCetAppareil: boolean}} faits
 * @returns {{accepte: boolean, code: string}}
 */
function deciderLeScanHorsLigne(faits) {
  if (!faits.qrDecode || !faits.qrDecode.lisible) {
    let codeDuQr = "invalid_qrcode";
    if (faits.qrDecode && faits.qrDecode.code) {
      codeDuQr = faits.qrDecode.code;
    }
    return { accepte: false, code: codeDuQr };
  }
  if (!faits.clePubliqueTrouvee) {
    return { accepte: false, code: "app_offline_no_public_key" };
  }
  if (!faits.signatureValide) {
    return { accepte: false, code: "app_offline_wrong_key_or_forged" };
  }
  if (faits.dejaVuParCetAppareil) {
    return { accepte: false, code: "app_offline_already_seen" };
  }
  return { accepte: true, code: "ticket_scanned" };
}

/**
 * Durée maximale pendant laquelle le dernier billet accepté est ignoré, en secondes.
 * / Maximum time the last accepted ticket is ignored, in seconds.
 */
const SECONDES_MAXIMUM_D_OUBLI_DU_DERNIER_BILLET_ACCEPTE = 60;

/**
 * Décide si le QR lu est le dernier billet accepté, encore devant la caméra.
 * / Decides whether the read QR is the last accepted ticket, still in front of the camera.
 *
 * La caméra relit le même QR dès que le scan repart, tant que le billet reste devant
 * elle. Le dernier billet accepté (en ligne, hors ligne ou avec sa réservation) est donc
 * ignoré EN SILENCE, tant qu'aucun AUTRE QR n'a été lu, et au plus 60 secondes.
 * Sans cette règle, le billet repartirait au serveur et afficherait « déjà scanné » en
 * rouge pour une entrée valide.
 * Dès qu'un autre QR est lu, le souvenir du dernier billet accepté est oublié.
 * / The last accepted ticket is silently ignored until another QR is read, 60 s at most.
 *
 * @param {string} texteDuQr - le QR qui vient d'être lu
 * @param {{texte: string, accepteLe: number}|null} dernierBilletAccepte
 * @param {number} maintenantEnMillisecondes
 * @returns {{ignorer: boolean, dernierBilletAccepte: ({texte: string, accepteLe: number}|null)}}
 *          ignorer : true si on ne fait rien de ce QR ;
 *          dernierBilletAccepte : le souvenir à garder pour la suite.
 */
function deciderPourLeDernierBilletAccepte(texteDuQr, dernierBilletAccepte, maintenantEnMillisecondes) {
  if (!dernierBilletAccepte) {
    return { ignorer: false, dernierBilletAccepte: null };
  }
  const leQrEstLeMeme = dernierBilletAccepte.texte === texteDuQr;
  const ecart = maintenantEnMillisecondes - dernierBilletAccepte.accepteLe;
  const laLimiteNEstPasDepassee = ecart < SECONDES_MAXIMUM_D_OUBLI_DU_DERNIER_BILLET_ACCEPTE * 1000;
  if (leQrEstLeMeme && laLimiteNEstPasDepassee) {
    return { ignorer: true, dernierBilletAccepte: dernierBilletAccepte };
  }
  return { ignorer: false, dernierBilletAccepte: null };
}

/**
 * Durée de la protection contre le double toucher, en millisecondes.
 * / Double-tap protection window, in milliseconds.
 */
const MILLISECONDES_DE_PROTECTION_CONTRE_LE_DOUBLE_TOUCHER = 500;

/**
 * Dit si un toucher sur l'écran de retour est le second toucher d'un double toucher.
 * / Tells whether a tap on the feedback screen is the second tap of a double tap.
 *
 * Exemple : le portier touche deux fois vite « Valider les N autres billets ». Le
 * premier toucher valide la réservation, l'écran du résultat apparaît, et le second
 * toucher le fermerait aussitôt. On l'ignore donc s'il arrive moins de 500 ms après
 * l'affichage ET si un autre toucher a eu lieu moins de 500 ms avant l'affichage.
 * Un écran qui apparaît après la lecture d'un QR (sans toucher juste avant) se ferme
 * au premier toucher, même rapide.
 * / Ignored if within 500 ms of the display AND a touch happened within 500 ms before it.
 *
 * @param {number} maintenantEnMillisecondes
 * @param {number|null} afficheLe - heure de l'affichage de l'écran
 * @param {number|null} dernierToucherAvantLAffichage - dernier toucher noté avant l'affichage
 * @returns {boolean}
 */
function leToucherEstLaSuiteDUnDoubleToucher(maintenantEnMillisecondes, afficheLe, dernierToucherAvantLAffichage) {
  if (afficheLe === null || afficheLe === undefined) {
    return false;
  }
  if (dernierToucherAvantLAffichage === null || dernierToucherAvantLAffichage === undefined) {
    return false;
  }
  const depuisLAffichage = maintenantEnMillisecondes - afficheLe;
  const entreLeToucherEtLAffichage = afficheLe - dernierToucherAvantLAffichage;
  return (
    depuisLAffichage < MILLISECONDES_DE_PROTECTION_CONTRE_LE_DOUBLE_TOUCHER &&
    entreLeToucherEtLAffichage < MILLISECONDES_DE_PROTECTION_CONTRE_LE_DOUBLE_TOUCHER
  );
}

// ---------------------------------------------------------------------------
// 5. Liste des événements et appairage
// / 5. Event list and pairing
// ---------------------------------------------------------------------------

/**
 * Met les événements reçus sous une seule forme, quel que soit le serveur.
 * / Puts received events into one shape, whatever the server.
 *
 * Serveur à jour : GET /scan/events/ → {"results": [{uuid, name, datetime, public_key_pem}]}
 * Ancien serveur : GET /api/events?only_futur=true → [{uuid, name, startDate, publicKeyPem}]
 * / New server: /scan/events/. Old server: /api/events (startDate, publicKeyPem).
 *
 * @param {Object|Array|null} donnees
 * @param {boolean} reponseDeLaRouteScanEvents - true si la réponse vient de /scan/events/
 * @returns {Array<{uuid: string, name: string, datetime: string|null, public_key_pem: string|null}>}
 */
function normaliserLesEvenements(donnees, reponseDeLaRouteScanEvents) {
  let listeBrute = [];
  if (Array.isArray(donnees)) {
    listeBrute = donnees;
  } else if (donnees && Array.isArray(donnees.results)) {
    listeBrute = donnees.results;
  }

  const evenements = [];
  for (const evenementBrut of listeBrute) {
    if (!evenementBrut || !evenementBrut.uuid) {
      continue;
    }
    let dateDeDebut = null;
    let clePubliquePem = null;
    if (reponseDeLaRouteScanEvents) {
      dateDeDebut = evenementBrut.datetime || null;
      clePubliquePem = evenementBrut.public_key_pem || null;
    } else {
      dateDeDebut = evenementBrut.startDate || null;
      clePubliquePem = evenementBrut.publicKeyPem || null;
    }
    evenements.push({
      uuid: String(evenementBrut.uuid),
      name: String(evenementBrut.name || ""),
      datetime: dateDeDebut,
      public_key_pem: clePubliquePem,
    });
  }
  return evenements;
}

/**
 * Vérifie le texte d'un QR d'appairage et prépare l'adresse à appeler.
 * / Checks a pairing QR text and prepares the URL to call.
 *
 * Le QR de l'admin (Administration/admin_tenant.py) vaut
 * "https://<domaine>/scan/<jeton>/pair", sans "/" final. La route du serveur
 * finit par "/" : on l'ajoute pour éviter une redirection.
 * L'adresse doit commencer par https:// : sinon la clé partirait en clair.
 * / Must start with https://; a trailing "/" is added to avoid a redirect.
 *
 * @param {string} texteDuQr
 * @returns {{valide: boolean, urlAAppeler: string|null, apiBaseUrl: string|null}}
 */
function lireLeQrDAppairage(texteDuQr) {
  const invalide = { valide: false, urlAAppeler: null, apiBaseUrl: null };
  if (typeof texteDuQr !== "string") {
    return invalide;
  }
  const texteNettoye = texteDuQr.trim();
  if (texteNettoye.indexOf("https://") !== 0) {
    return invalide;
  }
  const positionDeScan = texteNettoye.indexOf("/scan/");
  if (positionDeScan === -1) {
    return invalide;
  }
  const apiBaseUrl = texteNettoye.substring(0, positionDeScan);
  if (apiBaseUrl === "https://") {
    return invalide;
  }
  let urlAAppeler = texteNettoye;
  if (urlAAppeler.charAt(urlAAppeler.length - 1) !== "/") {
    urlAAppeler = urlAAppeler + "/";
  }
  return { valide: true, urlAAppeler: urlAAppeler, apiBaseUrl: apiBaseUrl };
}

/**
 * Trouve le code d'erreur d'une réponse d'appairage.
 * / Finds the error code of a pairing answer.
 *
 * Serveur à jour : champ "code" (pairing_expired, pairing_already_used, pairing_invalid).
 * Ancien serveur : 400 avec le texte de l'exception Django dans "error" :
 * « Signature age … » = expiré, « No ScanApp matches … » = déjà utilisé.
 * / New server: "code". Old server: guess from the Django exception text.
 *
 * @param {number} statutHttp
 * @param {Object|null} donnees
 * @returns {string}
 */
function codeDErreurDAppairage(statutHttp, donnees) {
  if (estUnePanneReseau(statutHttp)) {
    return "app_network_error";
  }
  const donneesLisibles = donnees !== null && typeof donnees === "object";
  if (!donneesLisibles) {
    return "app_unreadable_answer";
  }
  if (typeof donnees.code === "string" && donnees.code !== "") {
    return donnees.code;
  }
  const texteDuServeur = String(donnees.error || "");
  if (texteDuServeur.indexOf("Signature age") !== -1) {
    return "pairing_expired";
  }
  if (texteDuServeur.indexOf("No ScanApp matches") !== -1) {
    return "pairing_already_used";
  }
  if (statutHttp >= 500) {
    return "app_server_error";
  }
  return "pairing_invalid";
}

// ---------------------------------------------------------------------------
// 6. Liste des billets, compteur, validation d'une réservation
// / 6. Ticket list, counter, reservation validation
// ---------------------------------------------------------------------------

/**
 * Donne l'état d'un billet de la liste : not_scanned, scanned, canceled ou not_valid.
 * / Gives the state of a listed ticket.
 *
 * Serveur à jour : champ "state". Ancien serveur : seulement le booléen "is_scanned"
 * (il ne distingue pas un billet annulé ou non payé d'un billet non scanné).
 * / Up-to-date server: "state". Old server: only "is_scanned".
 *
 * @param {Object} billet - un billet de /scan/list_tickets/ ou /scan/search_ticket/
 * @returns {string}
 */
function etatDuBilletDeLaListe(billet) {
  const etatsConnus = ["not_scanned", "scanned", "canceled", "not_valid"];
  if (billet && etatsConnus.indexOf(billet.state) !== -1) {
    return billet.state;
  }
  if (billet && billet.is_scanned === true) {
    return "scanned";
  }
  return "not_scanned";
}

/**
 * Lit les chiffres du compteur dans la réponse de POST /scan/event_stats/.
 * / Reads the counter figures from the event_stats answer.
 *
 * @param {number} statutHttp
 * @param {Object|null} donnees
 * @returns {{scannes: number, valides: number}|null} null si la réponse n'est pas utilisable
 */
function lireLesChiffresDuCompteur(statutHttp, donnees) {
  if (statutHttp !== 200 || donnees === null || typeof donnees !== "object") {
    return null;
  }
  const scannes = Number(donnees.scanned_tickets);
  const valides = Number(donnees.valid_tickets);
  if (!isFinite(scannes) || !isFinite(valides) || scannes < 0 || valides < 0) {
    return null;
  }
  return { scannes: scannes, valides: valides };
}

/**
 * Nombre d'autres billets de la réservation à proposer après un scan, ou 0.
 * / Number of other reservation tickets to offer after a scan, or 0.
 *
 * Le bouton « Valider les N autres billets » n'existe que si :
 * - le serveur a les routes 1.2 (POST /scan/validate_reservation/) ;
 * - le scan a été vérifié EN LIGNE et le billet accepté ;
 * - la réponse dit qu'il reste des billets valides non scannés (remaining_count).
 * / Only for an online accepted scan on a 1.2 server with remaining tickets.
 *
 * @param {Object} resultat - résultat du scan (issue, horsLigne, donnees)
 * @param {boolean} serveurEnVersion12
 * @returns {number}
 */
function nombreDAutresBilletsAProposer(resultat, serveurEnVersion12) {
  if (!serveurEnVersion12 || resultat.horsLigne) {
    return 0;
  }
  if (resultat.issue !== "valide" && resultat.issue !== "instruction") {
    return 0;
  }
  const donnees = resultat.donnees;
  if (!donnees || !donnees.reservation) {
    return 0;
  }
  const nombreRestant = Number(donnees.reservation.remaining_count);
  if (!isFinite(nombreRestant) || nombreRestant <= 0) {
    return 0;
  }
  return nombreRestant;
}

/**
 * Libellé du bouton de validation de la réservation.
 * / Label of the reservation validation button.
 *
 * @param {number} nombreDAutresBillets
 * @returns {string}
 */
function texteDuBoutonDeLaReservation(nombreDAutresBillets) {
  if (nombreDAutresBillets === 1) {
    return "Valider l'autre billet";
  }
  return "Valider les " + nombreDAutresBillets + " autres billets";
}

/**
 * Question posée avant de valider la réservation
 * / Question asked before validating the reservation.
 *
 * @param {number} nombreDAutresBillets
 * @returns {string}
 */
function questionDeLaConfirmationDeLaReservation(nombreDAutresBillets) {
  if (nombreDAutresBillets === 1) {
    return "Faire entrer l'autre billet ?";
  }
  return "Faire entrer les " + nombreDAutresBillets + " autres billets ?";
}

/**
 * Classe la réponse de POST /scan/validate_reservation/.
 * / Classifies the validate_reservation answer.
 *
 * Issues : "valide" (billets validés), "instruction" (au moins un billet validé porte
 * une instruction : écran jaune avec la liste), "rien_a_valider", "refuse",
 * "cle_refusee", "erreur_serveur", "panne_reseau".
 * / Outcomes of a reservation validation.
 *
 * @param {number} statutHttp
 * @param {Object|null} donnees
 * @returns {{issue: string, code: string, nombreValide: number,
 *            instructions: Array<string>, billets: Array<Object>}}
 */
function classerLaReponseDeLaReservation(statutHttp, donnees) {
  const resultatVide = { nombreValide: 0, instructions: [], billets: [] };
  if (estUnePanneReseau(statutHttp)) {
    return Object.assign({ issue: "panne_reseau", code: "app_network_error" }, resultatVide);
  }
  if (statutHttp === 403) {
    return Object.assign({ issue: "cle_refusee", code: "app_api_key_refused" }, resultatVide);
  }
  const donneesLisibles = donnees !== null && typeof donnees === "object";
  if (!donneesLisibles) {
    return Object.assign({ issue: "erreur_serveur", code: "app_unreadable_answer" }, resultatVide);
  }
  if (statutHttp >= 500) {
    return Object.assign({ issue: "erreur_serveur", code: "app_server_error" }, resultatVide);
  }
  if (donnees.code === "nothing_to_validate") {
    return Object.assign({ issue: "rien_a_valider", code: "nothing_to_validate" }, resultatVide);
  }
  if (statutHttp !== 200 || donnees.success !== true) {
    return Object.assign({ issue: "refuse", code: codeDeLaReponse(statutHttp, donnees) }, resultatVide);
  }

  const billets = Array.isArray(donnees.tickets) ? donnees.tickets : [];
  const instructions = [];
  for (const billet of billets) {
    if (billet && typeof billet.scan_instruction === "string" && billet.scan_instruction !== "") {
      const nomDuTitulaire = ((billet.first_name || "") + " " + (billet.last_name || "")).trim();
      if (nomDuTitulaire !== "") {
        instructions.push(nomDuTitulaire + " : " + billet.scan_instruction);
      } else {
        instructions.push(billet.scan_instruction);
      }
    }
  }
  let nombreValide = Number(donnees.validated_count);
  if (!isFinite(nombreValide)) {
    nombreValide = billets.length;
  }
  return {
    issue: instructions.length > 0 ? "instruction" : "valide",
    code: "reservation_validated",
    nombreValide: nombreValide,
    instructions: instructions,
    billets: billets,
  };
}

/**
 * Compte les billets hors ligne d'un lieu dans un état donné.
 * / Counts a venue's offline tickets in a given state.
 *
 * @param {Array<Object>} billetsHorsLigne
 * @param {string} apiBaseUrl
 * @param {string} etat - "en_attente", "synchronise" ou "rejete"
 * @returns {number}
 */
function compterLesBilletsHorsLigne(billetsHorsLigne, apiBaseUrl, etat) {
  let nombre = 0;
  for (const billet of billetsHorsLigne) {
    if (billet.apiBaseUrl === apiBaseUrl && billet.etat === etat) {
      nombre = nombre + 1;
    }
  }
  return nombre;
}

// Export pour les bancs de test Node. Dans le navigateur, "module" n'existe pas
// et les fonctions restent globales.
// / Export for Node test benches; in the browser the functions stay global.
if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    PHRASES_DES_CODES,
    phraseDuCode,
    lireJsonSansPlanter,
    estUnePanneReseau,
    codeDeLaReponse,
    classerLaReponseDuScanEnLigne,
    leCodeRendLeBilletVu,
    codeReconnuDeLaReponse,
    classerLaReponseDeSynchro,
    lireUuidDeCetAppareil,
    leBilletHorsLigneEstAPurger,
    leBilletVuEstAPurger,
    urlsafeVersBase64Standard,
    decoderLeQrCodeDuBillet,
    deciderLeScanHorsLigne,
    deciderPourLeDernierBilletAccepte,
    leToucherEstLaSuiteDUnDoubleToucher,
    normaliserLesEvenements,
    lireLeQrDAppairage,
    etatDuBilletDeLaListe,
    lireLesChiffresDuCompteur,
    nombreDAutresBilletsAProposer,
    texteDuBoutonDeLaReservation,
    questionDeLaConfirmationDeLaReservation,
    classerLaReponseDeLaReservation,
    compterLesBilletsHorsLigne,
    codeDErreurDAppairage,
  };
}
