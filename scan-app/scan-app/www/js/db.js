/**
 * BASE LOCALE DE L'APPAREIL (IndexedDB) — mode hors ligne
 * / Device local database (IndexedDB) — offline mode
 *
 * LOCALISATION : scan-app/scan-app/www/js/db.js
 *
 * Trois tables (« object stores ») :
 * - publicKeys       : clé publique de chaque événement, pour vérifier les billets
 *                      hors ligne. Clé : event_uuid. Remplie par events.js.
 * - billetsHorsLigne : billets acceptés hors ligne, à envoyer au serveur.
 *                      Clé : uuid du billet. États : en_attente, synchronise, rejete.
 * - billetsVus       : registre « déjà vu » de cet appareil (scans en ligne réussis
 *                      ou déjà scannés, validations depuis la liste, acceptations
 *                      hors ligne). Clé : uuid du billet.
 * / Three stores: event public keys, offline-accepted tickets, "seen" register.
 *
 * IndexedDB répond par des événements (onsuccess / onerror), pas par des promesses.
 * Chaque lecture et chaque écriture passe donc par attendreLaRequete() ou
 * attendreLaFinDeLaTransaction() : un simple "await" sur une requête IndexedDB
 * renverrait la requête elle-même, pas la donnée.
 * / IndexedDB is event based: every call is wrapped in a promise.
 *
 * DÉPENDANCES : decisions.js (leBilletHorsLigneEstAPurger, leBilletVuEstAPurger).
 * Utilisé par : events.js, scanner.js, list.js.
 */

const NOM_DE_LA_BASE_LOCALE = "billetsDB";

// Version 2 : ajoute billetsHorsLigne et billetsVus.
// La table "tickets" de la version 1 est supprimée : la version 1 ne pouvait pas
// y écrire (sa lecture de clé publique renvoyait toujours null), elle est vide.
// / Version 2 adds two stores and drops the always-empty v1 "tickets" store.
const VERSION_DE_LA_BASE_LOCALE = 2;

/**
 * Transforme une requête IndexedDB en promesse.
 * / Turns an IndexedDB request into a promise.
 *
 * @param {IDBRequest} requete
 * @returns {Promise<any>} le résultat de la requête
 */
function attendreLaRequete(requete) {
  return new Promise(function (resoudre, rejeter) {
    requete.onsuccess = function () {
      resoudre(requete.result);
    };
    requete.onerror = function () {
      rejeter(requete.error);
    };
  });
}

/**
 * Attend la fin d'une transaction d'écriture.
 * / Waits for a write transaction to finish.
 *
 * Une écriture n'est sûre qu'une fois la transaction terminée (oncomplete).
 * / A write is safe only once the transaction completes.
 *
 * @param {IDBTransaction} transaction
 * @returns {Promise<void>}
 */
function attendreLaFinDeLaTransaction(transaction) {
  return new Promise(function (resoudre, rejeter) {
    transaction.oncomplete = function () {
      resoudre();
    };
    transaction.onerror = function () {
      rejeter(transaction.error);
    };
    transaction.onabort = function () {
      rejeter(transaction.error);
    };
  });
}

/**
 * Ouvre la base locale, et la crée ou la met à jour si besoin.
 * / Opens the local database, creating or upgrading it if needed.
 *
 * @returns {Promise<IDBDatabase>}
 */
function ouvrirLaBaseLocale() {
  return new Promise(function (resoudre, rejeter) {
    const requeteDOuverture = indexedDB.open(NOM_DE_LA_BASE_LOCALE, VERSION_DE_LA_BASE_LOCALE);

    requeteDOuverture.onupgradeneeded = function () {
      const base = requeteDOuverture.result;

      if (!base.objectStoreNames.contains("publicKeys")) {
        base.createObjectStore("publicKeys", { keyPath: "event_uuid" });
      }
      if (!base.objectStoreNames.contains("billetsHorsLigne")) {
        base.createObjectStore("billetsHorsLigne", { keyPath: "uuid" });
      }
      if (!base.objectStoreNames.contains("billetsVus")) {
        base.createObjectStore("billetsVus", { keyPath: "uuid" });
      }
      if (base.objectStoreNames.contains("tickets")) {
        base.deleteObjectStore("tickets");
      }
    };

    requeteDOuverture.onsuccess = function () {
      resoudre(requeteDOuverture.result);
    };
    requeteDOuverture.onerror = function () {
      rejeter(requeteDOuverture.error);
    };
  });
}

// ---------------------------------------------------------------------------
// Clés publiques des événements
// / Event public keys
// ---------------------------------------------------------------------------

/**
 * Enregistre les clés publiques d'une liste d'événements.
 * / Saves the public keys of a list of events.
 *
 * Appelée par events.js à chaque chargement réussi de la liste.
 * Un événement sans clé est ignoré.
 * / Called by events.js at each successful load; events without a key are skipped.
 *
 * @param {Array<{uuid: string, public_key_pem: string|null}>} evenements
 * @returns {Promise<number>} le nombre de clés enregistrées
 */
async function enregistrerLesClesPubliques(evenements) {
  const base = await ouvrirLaBaseLocale();
  try {
    const transaction = base.transaction("publicKeys", "readwrite");
    const table = transaction.objectStore("publicKeys");
    let nombreDeClesEnregistrees = 0;
    for (const evenement of evenements) {
      if (!evenement.public_key_pem) {
        continue;
      }
      table.put({ event_uuid: evenement.uuid, publicKeyPem: evenement.public_key_pem });
      nombreDeClesEnregistrees = nombreDeClesEnregistrees + 1;
    }
    await attendreLaFinDeLaTransaction(transaction);
    return nombreDeClesEnregistrees;
  } finally {
    base.close();
  }
}

/**
 * Lit la clé publique d'un événement.
 * / Reads an event's public key.
 *
 * @param {string} eventUuid
 * @returns {Promise<string|null>} la clé PEM, ou null si l'appareil ne l'a pas
 */
async function lireLaClePublique(eventUuid) {
  const base = await ouvrirLaBaseLocale();
  try {
    const table = base.transaction("publicKeys", "readonly").objectStore("publicKeys");
    const enregistrement = await attendreLaRequete(table.get(eventUuid));
    if (enregistrement && enregistrement.publicKeyPem) {
      return enregistrement.publicKeyPem;
    }
    return null;
  } finally {
    base.close();
  }
}

// ---------------------------------------------------------------------------
// Registre « déjà vu »
// / "Seen" register
// ---------------------------------------------------------------------------

/**
 * Note qu'un billet a été vu par cet appareil.
 * / Records that a ticket was seen by this device.
 *
 * @param {string} uuidDuBillet
 * @param {string} eventUuid
 * @returns {Promise<void>}
 */
async function marquerLeBilletCommeVu(uuidDuBillet, eventUuid) {
  const base = await ouvrirLaBaseLocale();
  try {
    const transaction = base.transaction("billetsVus", "readwrite");
    transaction.objectStore("billetsVus").put({
      uuid: uuidDuBillet,
      event_uuid: eventUuid,
      vu_le: Date.now(),
    });
    await attendreLaFinDeLaTransaction(transaction);
  } finally {
    base.close();
  }
}

/**
 * Dit si cet appareil a déjà vu ce billet.
 * / Tells whether this device has already seen this ticket.
 *
 * @param {string} uuidDuBillet
 * @returns {Promise<boolean>}
 */
async function leBilletADejaEteVu(uuidDuBillet) {
  const base = await ouvrirLaBaseLocale();
  try {
    const table = base.transaction("billetsVus", "readonly").objectStore("billetsVus");
    const enregistrement = await attendreLaRequete(table.get(uuidDuBillet));
    return enregistrement !== undefined && enregistrement !== null;
  } finally {
    base.close();
  }
}

/**
 * Dit si cet appareil connaît déjà ce billet : vu (registre) ou en attente d'envoi.
 * / Tells whether this device already knows this ticket: seen or pending.
 *
 * Utilisée AVANT le scan en ligne (scanner.js) : la copie d'un billet accepté hors
 * ligne ne doit jamais passer en ligne avant que l'original soit synchronisé.
 * / Checked before the online scan: a copy of an offline ticket never passes online.
 *
 * @param {string} uuidDuBillet
 * @returns {Promise<boolean>}
 */
async function leBilletEstConnuDeCetAppareil(uuidDuBillet) {
  const base = await ouvrirLaBaseLocale();
  try {
    const transaction = base.transaction(["billetsVus", "billetsHorsLigne"], "readonly");
    const billetVu = await attendreLaRequete(transaction.objectStore("billetsVus").get(uuidDuBillet));
    if (billetVu) {
      return true;
    }
    const billetHorsLigne = await attendreLaRequete(
      transaction.objectStore("billetsHorsLigne").get(uuidDuBillet)
    );
    return Boolean(billetHorsLigne) && billetHorsLigne.etat === "en_attente";
  } finally {
    base.close();
  }
}

// ---------------------------------------------------------------------------
// Billets acceptés hors ligne
// / Tickets accepted offline
// ---------------------------------------------------------------------------

/**
 * Enregistre un billet accepté hors ligne, à l'état « en_attente ».
 * / Saves a ticket accepted offline, as "en_attente".
 *
 * apiBaseUrl est gardé : la synchro n'envoie un billet qu'au serveur du lieu où il
 * a été scanné, même si l'appareil a été appairé ailleurs entre-temps.
 * / apiBaseUrl is kept so a ticket is only sent to its own venue's server.
 *
 * @param {{uuid: string, qrcode_data: string, event_uuid: string, apiBaseUrl: string}} billet
 * @returns {Promise<void>}
 */
async function enregistrerUnBilletHorsLigne(billet) {
  const base = await ouvrirLaBaseLocale();
  try {
    const maintenant = Date.now();
    const transaction = base.transaction("billetsHorsLigne", "readwrite");
    transaction.objectStore("billetsHorsLigne").put({
      uuid: billet.uuid,
      qrcode_data: billet.qrcode_data,
      event_uuid: billet.event_uuid,
      apiBaseUrl: billet.apiBaseUrl,
      etat: "en_attente",
      code: "",
      scanne_le: maintenant,
      mis_a_jour_le: maintenant,
    });
    await attendreLaFinDeLaTransaction(transaction);
  } finally {
    base.close();
  }
}

/**
 * Lit tous les billets hors ligne (tous états confondus).
 * / Reads all offline tickets (every state).
 *
 * @returns {Promise<Array<Object>>}
 */
async function lireLesBilletsHorsLigne() {
  const base = await ouvrirLaBaseLocale();
  try {
    const table = base.transaction("billetsHorsLigne", "readonly").objectStore("billetsHorsLigne");
    const tousLesBillets = await attendreLaRequete(table.getAll());
    return tousLesBillets || [];
  } finally {
    base.close();
  }
}

/**
 * Change l'état d'un billet hors ligne après un envoi au serveur.
 * / Changes the state of an offline ticket after sending it.
 *
 * @param {string} uuidDuBillet
 * @param {string} nouvelEtat - "en_attente", "synchronise" ou "rejete"
 * @param {string} code - le code reçu du serveur (ou de decisions.js)
 * @returns {Promise<boolean>} false si le billet n'existe pas
 */
async function changerLEtatDUnBilletHorsLigne(uuidDuBillet, nouvelEtat, code) {
  const base = await ouvrirLaBaseLocale();
  try {
    const transaction = base.transaction("billetsHorsLigne", "readwrite");
    const table = transaction.objectStore("billetsHorsLigne");
    const billet = await attendreLaRequete(table.get(uuidDuBillet));
    if (!billet) {
      await attendreLaFinDeLaTransaction(transaction);
      return false;
    }
    billet.etat = nouvelEtat;
    billet.code = code || "";
    billet.mis_a_jour_le = Date.now();
    table.put(billet);
    await attendreLaFinDeLaTransaction(transaction);
    return true;
  } finally {
    base.close();
  }
}

/**
 * Efface les vieux billets synchronisés ou rejetés, et les vieux billets vus.
 * / Deletes old synced or rejected tickets, and old seen tickets.
 *
 * Les billets « en_attente » ne sont jamais effacés.
 * Les durées sont dans decisions.js.
 * / Pending tickets are never deleted; durations live in decisions.js.
 *
 * @param {number} maintenantEnMillisecondes
 * @returns {Promise<number>} le nombre d'entrées effacées
 */
async function purgerLesVieuxBillets(maintenantEnMillisecondes) {
  const base = await ouvrirLaBaseLocale();
  try {
    const transaction = base.transaction(["billetsHorsLigne", "billetsVus"], "readwrite");
    const tableHorsLigne = transaction.objectStore("billetsHorsLigne");
    const tableVus = transaction.objectStore("billetsVus");

    const billetsHorsLigne = await attendreLaRequete(tableHorsLigne.getAll());
    const billetsVus = await attendreLaRequete(tableVus.getAll());

    let nombreDEntreesEffacees = 0;
    for (const billetHorsLigne of billetsHorsLigne) {
      if (leBilletHorsLigneEstAPurger(billetHorsLigne, maintenantEnMillisecondes)) {
        tableHorsLigne.delete(billetHorsLigne.uuid);
        nombreDEntreesEffacees = nombreDEntreesEffacees + 1;
      }
    }
    for (const billetVu of billetsVus) {
      if (leBilletVuEstAPurger(billetVu, maintenantEnMillisecondes)) {
        tableVus.delete(billetVu.uuid);
        nombreDEntreesEffacees = nombreDEntreesEffacees + 1;
      }
    }
    await attendreLaFinDeLaTransaction(transaction);
    return nombreDEntreesEffacees;
  } finally {
    base.close();
  }
}

/**
 * Efface tous les billets hors ligne d'un lieu (en attente, synchronisés, rejetés).
 * / Deletes every offline ticket of a venue.
 *
 * Appelée seulement par « Changer de lieu » (changer-lieu.js), après la confirmation
 * du portier, qui a vu le nombre de billets en attente qui seront perdus.
 * / Only called by "change venue", after an explicit confirmation.
 *
 * @param {string} apiBaseUrl
 * @returns {Promise<number>} le nombre de billets effacés
 */
async function effacerLesBilletsHorsLigneDuLieu(apiBaseUrl) {
  const base = await ouvrirLaBaseLocale();
  try {
    const transaction = base.transaction("billetsHorsLigne", "readwrite");
    const table = transaction.objectStore("billetsHorsLigne");
    const tousLesBillets = await attendreLaRequete(table.getAll());
    let nombreDeBilletsEffaces = 0;
    for (const billet of tousLesBillets) {
      if (billet.apiBaseUrl === apiBaseUrl) {
        table.delete(billet.uuid);
        nombreDeBilletsEffaces = nombreDeBilletsEffaces + 1;
      }
    }
    await attendreLaFinDeLaTransaction(transaction);
    return nombreDeBilletsEffaces;
  } finally {
    base.close();
  }
}

// Export pour les bancs de test Node.
// / Export for Node test benches.
if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    ouvrirLaBaseLocale,
    enregistrerLesClesPubliques,
    lireLaClePublique,
    marquerLeBilletCommeVu,
    leBilletADejaEteVu,
    leBilletEstConnuDeCetAppareil,
    effacerLesBilletsHorsLigneDuLieu,
    enregistrerUnBilletHorsLigne,
    lireLesBilletsHorsLigne,
    changerLEtatDUnBilletHorsLigne,
    purgerLesVieuxBillets,
  };
}
