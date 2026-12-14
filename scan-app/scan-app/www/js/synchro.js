/**
 * SYNCHRO DES BILLETS ACCEPTÉS HORS LIGNE
 * / Sync of offline-accepted tickets
 *
 * LOCALISATION : scan-app/scan-app/www/js/synchro.js
 * Pages : scanner.html, changer-lieu.html
 *
 * Envoie au serveur, un par un, les billets « en_attente » du lieu où l'appareil est
 * appairé (POST /scan/ticket/ avec le QR gardé, BaseBillet/views_scan.py).
 * - Silencieuse : aucun écran, aucun son, aucune caméra.
 * - Protégée par un verrou : une seule synchro à la fois.
 * - L'état de chaque billet est décidé par classerLaReponseDeSynchro (decisions.js).
 * - Elle s'arrête au premier billet resté « en_attente » (réseau, serveur, clé
 *   refusée ou réponse non reconnue) : les suivants échoueraient de la même façon.
 * - Les vieux billets synchronisés ou rejetés sont purgés au début (db.js).
 * / Silent, locked, stops at the first ticket left pending; purges old entries first.
 *
 * DÉPENDANCES : decisions.js, api.js, db.js.
 */

// Verrou de la synchro : une seule synchro à la fois.
// / Sync lock: one sync at a time.
let laSynchroEstEnCours = false;

/**
 * Synchronise les billets hors ligne en attente de ce lieu.
 * / Syncs this venue's pending offline tickets.
 *
 * @returns {Promise<{dejaEnCours: boolean, cleRefusee: boolean, nombreSynchronise: number,
 *                    nombreRejete: number}>}
 */
async function synchroniserLesBilletsHorsLigne() {
  const bilan = { dejaEnCours: false, cleRefusee: false, nombreSynchronise: 0, nombreRejete: 0 };
  if (laSynchroEstEnCours) {
    bilan.dejaEnCours = true;
    return bilan;
  }
  laSynchroEstEnCours = true;
  try {
    await purgerLesVieuxBillets(Date.now());

    const configuration = lireLaConfigurationDeLAppareil();
    if (!configuration.apiBaseUrl || !configuration.apiKey) {
      return bilan;
    }
    const uuidDeCetAppareil = lireUuidDeCetAppareil(function (cle) {
      return localStorage.getItem(cle);
    });

    const billetsHorsLigne = await lireLesBilletsHorsLigne();
    for (const billet of billetsHorsLigne) {
      if (billet.etat !== "en_attente") {
        continue;
      }
      if (billet.apiBaseUrl !== configuration.apiBaseUrl) {
        continue;
      }

      const reponse = await envoyerUneRequete(
        "post",
        configuration.apiBaseUrl + "/scan/ticket/",
        { qrcode_data: billet.qrcode_data, event_uuid: billet.event_uuid },
        true
      );
      const decision = classerLaReponseDeSynchro(reponse.statutHttp, reponse.donnees, uuidDeCetAppareil);

      if (decision.etat !== "en_attente") {
        await changerLEtatDUnBilletHorsLigne(billet.uuid, decision.etat, decision.code);
        if (decision.etat === "synchronise") {
          bilan.nombreSynchronise = bilan.nombreSynchronise + 1;
        } else {
          bilan.nombreRejete = bilan.nombreRejete + 1;
        }
      }
      if (decision.code === "app_api_key_refused") {
        bilan.cleRefusee = true;
      }
      if (decision.arreterLaSynchro) {
        break;
      }
    }
  } catch (erreurDeSynchro) {
    console.error("Synchro hors ligne interrompue :", erreurDeSynchro);
  } finally {
    laSynchroEstEnCours = false;
  }
  return bilan;
}

/**
 * Compte les billets hors ligne de ce lieu dans un état donné.
 * / Counts this venue's offline tickets in a given state.
 *
 * @param {string} etat - "en_attente", "synchronise" ou "rejete"
 * @returns {Promise<number>} 0 si la base locale est illisible
 */
async function compterLesBilletsHorsLigneDuLieu(etat) {
  const configuration = lireLaConfigurationDeLAppareil();
  try {
    const billetsHorsLigne = await lireLesBilletsHorsLigne();
    return compterLesBilletsHorsLigne(billetsHorsLigne, configuration.apiBaseUrl, etat);
  } catch (erreurDeLaBaseLocale) {
    console.error("Billets hors ligne illisibles :", erreurDeLaBaseLocale);
    return 0;
  }
}
