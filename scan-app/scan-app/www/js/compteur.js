/**
 * COMPTEUR « X / Y BILLETS SCANNÉS » (#538)
 * / "X / Y scanned tickets" counter
 *
 * LOCALISATION : scan-app/scan-app/www/js/compteur.js
 * Pages : scanner.html, list.html (bloc div#compteur, classes du thème .compteur*)
 *
 * - Chiffres lus par POST /scan/event_stats/ (BaseBillet/views_scan.py).
 * - Rafraîchi à l'ouverture, toutes les 30 secondes, et quand la page le demande
 *   (après un scan, une validation, le retour du réseau : la page appelle
 *   rafraichirLeCompteur()). Le compteur n'écoute pas lui-même « online » : la page
 *   le fait déjà, pour ne pas envoyer deux requêtes.
 * - La minuterie s'arrête quand l'app passe en arrière-plan (événement Cordova
 *   « pause ») et repart au retour (« resume »).
 * - Chaque lecture porte un numéro : seule la réponse de la DERNIÈRE lecture est
 *   affichée. Une vieille réponse lente n'écrase jamais un chiffre plus récent.
 * - Caché si le serveur n'a pas les routes 1.2 (leServeurEstEnVersion12, api.js).
 * - Sans réseau ou sans réponse : les derniers chiffres restent, en gris
 *   (compteur--perime), avec « Non à jour · N billets en attente d'envoi ». Sans
 *   aucun chiffre reçu, seule cette mention s'affiche s'il y a des billets en attente.
 * / Counter from event_stats, every 30 s, paused in background, newest answer wins.
 *
 * DÉPENDANCES : decisions.js, index.js, api.js, db.js, synchro.js (compterLesBilletsHorsLigneDuLieu).
 */

const SECONDES_ENTRE_DEUX_RAFRAICHISSEMENTS_DU_COMPTEUR = 30;

// Vrai quand le compteur a déjà reçu des chiffres du serveur.
// / True once the counter got figures from the server.
let leCompteurADesChiffres = false;

// Numéro de la dernière lecture lancée. / Number of the latest read.
let numeroDeLaDerniereLectureDuCompteur = 0;

// Minuterie des 30 secondes (null quand elle est arrêtée). / 30 s timer.
let minuterieDuCompteur = null;

/**
 * Lance le compteur : premier chargement puis toutes les 30 secondes.
 * Appelée une fois par page.
 * / Starts the counter: first load, then every 30 seconds. Called once per page.
 */
function demarrerLeCompteur() {
  rafraichirLeCompteur();
  demarrerLaMinuterieDuCompteur();

  document.addEventListener("pause", arreterLaMinuterieDuCompteur);
  document.addEventListener("resume", function () {
    rafraichirLeCompteur();
    demarrerLaMinuterieDuCompteur();
  });
  window.addEventListener("offline", rafraichirLeCompteur);
}

/**
 * Démarre la minuterie des 30 secondes, si elle ne tourne pas déjà.
 * / Starts the 30 s timer if not already running.
 */
function demarrerLaMinuterieDuCompteur() {
  if (minuterieDuCompteur !== null) {
    return;
  }
  minuterieDuCompteur = setInterval(
    rafraichirLeCompteur,
    SECONDES_ENTRE_DEUX_RAFRAICHISSEMENTS_DU_COMPTEUR * 1000
  );
}

/**
 * Arrête la minuterie (app en arrière-plan).
 * / Stops the timer (app in background).
 */
function arreterLaMinuterieDuCompteur() {
  if (minuterieDuCompteur === null) {
    return;
  }
  clearInterval(minuterieDuCompteur);
  minuterieDuCompteur = null;
}

/**
 * Écrit les chiffres dans le compteur et les montre.
 * / Writes the figures into the counter and shows them.
 *
 * @param {{scannes: number, valides: number}} chiffres
 */
function ecrireLesChiffresDuCompteur(chiffres) {
  document.getElementById("compteur-scannes").textContent = String(chiffres.scannes);
  document.getElementById("compteur-valides").textContent = String(chiffres.valides);
  const jauge = document.getElementById("compteur-jauge");
  jauge.max = Math.max(chiffres.valides, 1);
  jauge.value = Math.min(chiffres.scannes, jauge.max);
  jauge.textContent = chiffres.scannes + " sur " + chiffres.valides;
  montrerLesChiffresDuCompteur(true);
}

/**
 * Montre ou cache les chiffres, le libellé et la jauge (la mention reste à part).
 * / Shows or hides the figures, label and gauge.
 *
 * @param {boolean} chiffresVisibles
 */
function montrerLesChiffresDuCompteur(chiffresVisibles) {
  document.getElementById("compteur-chiffres").hidden = !chiffresVisibles;
  document.getElementById("compteur-libelle").hidden = !chiffresVisibles;
  document.getElementById("compteur-jauge").hidden = !chiffresVisibles;
}

/**
 * Écrit la mention « Non à jour · N billets en attente d'envoi ».
 * / Writes the "not up to date · N tickets waiting" note.
 *
 * @param {number} nombreEnAttente
 */
function ecrireLaMentionNonAJour(nombreEnAttente) {
  const mention = document.getElementById("compteur-mention");
  let texte = "Non à jour";
  if (nombreEnAttente === 1) {
    texte = texte + " · 1 billet en attente d'envoi";
  } else if (nombreEnAttente > 1) {
    texte = texte + " · " + nombreEnAttente + " billets en attente d'envoi";
  }
  mention.textContent = "";
  mention.appendChild(fabriquerUneIcone("attente", true));
  mention.appendChild(document.createTextNode(texte));
  mention.hidden = false;
}

/**
 * Relit les chiffres du serveur et met le compteur à jour.
 * / Reads the figures again and updates the counter.
 *
 * @returns {Promise<void>}
 */
async function rafraichirLeCompteur() {
  const compteur = document.getElementById("compteur");
  if (!compteur) {
    return;
  }
  const configuration = lireLaConfigurationDeLAppareil();
  if (!leServeurEstEnVersion12() || !configuration.eventUuid) {
    compteur.hidden = true;
    return;
  }

  numeroDeLaDerniereLectureDuCompteur = numeroDeLaDerniereLectureDuCompteur + 1;
  const numeroDeCetteLecture = numeroDeLaDerniereLectureDuCompteur;

  let chiffres = null;
  if (navigator.onLine !== false) {
    const reponse = await envoyerUneRequete(
      "post",
      configuration.apiBaseUrl + "/scan/event_stats/",
      { event_uuid: configuration.eventUuid },
      true
    );
    chiffres = lireLesChiffresDuCompteur(reponse.statutHttp, reponse.donnees);
  }
  const nombreEnAttente = await compterLesBilletsHorsLigneDuLieu("en_attente");

  // Une lecture plus récente a été lancée : sa réponse fera foi.
  // / A newer read was started: its answer wins.
  if (numeroDeCetteLecture !== numeroDeLaDerniereLectureDuCompteur) {
    return;
  }

  if (chiffres !== null) {
    ecrireLesChiffresDuCompteur(chiffres);
    leCompteurADesChiffres = true;
    compteur.classList.remove("compteur--perime");
    document.getElementById("compteur-mention").hidden = true;
    compteur.hidden = false;
    return;
  }

  // Pas de chiffres frais : on garde les anciens, marqués « non à jour ».
  // Sans aucun chiffre reçu, seule la mention s'affiche, s'il y a des billets en attente.
  // / No fresh figures: keep the old ones as stale; none at all: only the note, if needed.
  compteur.classList.add("compteur--perime");
  if (leCompteurADesChiffres) {
    ecrireLaMentionNonAJour(nombreEnAttente);
    compteur.hidden = false;
    return;
  }
  if (nombreEnAttente > 0) {
    montrerLesChiffresDuCompteur(false);
    ecrireLaMentionNonAJour(nombreEnAttente);
    compteur.hidden = false;
    return;
  }
  compteur.hidden = true;
}
