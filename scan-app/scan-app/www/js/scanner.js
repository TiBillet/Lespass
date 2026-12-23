/**
 * SCAN DES BILLETS — boucle de scan, vérification en ligne et hors ligne, retour plein écran
 * / Ticket scanning — scan loop, online and offline check, full-screen feedback
 *
 * LOCALISATION : scan-app/scan-app/www/js/scanner.js
 * Page : scanner.html (classes du thème : DESIGN-V1.2.md §10)
 *
 * BOUCLE DE SCAN (un seul endroit relance la caméra) :
 *   lancerLeScan()
 *     → QRScanner.prepare (une fois) → QRScanner.scan + QRScanner.show
 *     → quandUnQrEstLu(erreur, texte)
 *        → traiterLeQrLu(texte) → un résultat (valide, instruction, refuse…)
 *        → afficherLeRetourDuScan(resultat)
 *            vert : se ferme seul après 2 s (sauf s'il propose la réservation) ;
 *            rouge et jaune : au toucher ou par « Continuer »
 *        → fermerLeRetourDuScan() → lancerLeScan()   ← SEULE relance
 *   Si la caméra s'arrête (erreur du plugin), le bouton « Lancer le scan » revient.
 * / The single relaunch point is fermerLeRetourDuScan(); camera errors bring the button back.
 *
 * VÉRIFICATION D'UN BILLET :
 * - billet déjà connu de cet appareil (vu, ou accepté hors ligne et pas encore
 *   envoyé) : refusé sur place, sans requête ;
 * - en ligne : POST /scan/ticket/ (BaseBillet/views_scan.py) ;
 * - panne réseau (pas de réponse, délai dépassé, 502/503/504, page wifi) ou
 *   téléphone sans réseau : vérification locale de la signature (rsa.js) et du
 *   registre « déjà vu » (db.js). Le billet accepté est gardé « en_attente ».
 * - après un billet valide d'une réservation de plusieurs billets (serveur 1.2) :
 *   bouton « Valider les N autres billets », puis confirmation « Faire entrer les N
 *   autres billets ? » → POST /scan/validate_reservation/.
 *
 * SYNCHRO (synchro.js) : à l'ouverture, au retour du réseau, après chaque scan en
 * ligne réussi. COMPTEUR (compteur.js) : rafraîchi après chaque scan.
 *
 * DÉPENDANCES (chargées avant) : decisions.js, index.js, api.js, db.js, rsa.js,
 * synchro.js, compteur.js. PLUGIN : QRScanner (cordova-plugin-qrscanner).
 */

// ---------------------------------------------------------------------------
// État de la page
// / Page state
// ---------------------------------------------------------------------------

// Vrai pendant que QRScanner.scan attend un QR : évite deux attentes en même temps.
// / True while QRScanner.scan waits for a QR.
let leScanAttendUnQr = false;

// Vrai quand QRScanner.prepare a réussi. INDISPENSABLE : sur Android, prepare() sur une
// caméra déjà prête la démonte et la remonte (lent). On ne l'appelle donc qu'une fois.
// / True once QRScanner.prepare succeeded; on Android prepare() again rebuilds the camera.
let laCameraEstPreparee = false;

// Résultat affiché à l'écran en ce moment (null si aucun écran de retour).
// / Result currently shown on screen.
let resultatAffiche = null;

// Souvenir du dernier billet accepté : voir deciderPourLeDernierBilletAccepte (decisions.js).
// / Memory of the last accepted ticket.
let dernierBilletAccepte = null;

// Minuterie qui ferme l'écran vert. Gardée pour pouvoir l'annuler.
// / Timer closing the green screen, kept to cancel it.
let minuterieDeFermetureDuRetour = null;

// Vrai pendant la validation des autres billets d'une réservation : l'écran ne se
// ferme pas pendant ce temps.
// / True while the other tickets of a reservation are being validated.
let laReservationEstEnCoursDeValidation = false;

// Heure du dernier toucher sur la page, et heure de l'affichage de l'écran de retour,
// avec le dernier toucher qui l'a précédé : voir leToucherEstLaSuiteDUnDoubleToucher.
// / Time of the last touch, of the feedback display, and of the touch before it.
let dernierToucherLe = null;
let retourAfficheLe = null;
let dernierToucherAvantLAffichage = null;

// Même chose pour la confirmation de la réservation : un double toucher sur « Valider
// les N autres billets » ne doit pas toucher aussi « Oui, valider ».
// / Same for the reservation confirmation: a double tap must not also hit "Yes".
let confirmationAfficheeLe = null;
let dernierToucherAvantLaConfirmation = null;

/**
 * Durée d'affichage de l'écran vert, en millisecondes.
 * / Display time of the green screen, in milliseconds.
 */
const DUREE_DE_L_ECRAN_VERT_EN_MILLISECONDES = 2000;

// ---------------------------------------------------------------------------
// Démarrage de la page
// / Page start
// ---------------------------------------------------------------------------

document.addEventListener("deviceready", function () {
  document.getElementById("startScan").addEventListener("click", lancerLeScan);
  document.getElementById("scan-feedback").addEventListener("click", quandOnToucheLeRetour);
  // Chaque toucher sur la page est noté (phase de capture : avant tout autre écouteur).
  // / Every touch on the page is recorded (capture phase).
  document.addEventListener("pointerdown", function () {
    dernierToucherLe = Date.now();
  }, true);
  document.getElementById("scan-continuer").addEventListener("click", function (evenementDeClic) {
    evenementDeClic.stopPropagation();
    quandOnToucheLeRetour();
  });
  // stopPropagation : un toucher sur ces boutons ne doit pas fermer l'écran de retour.
  // / These taps must not close the feedback screen.
  document.getElementById("scan-valider-reservation").addEventListener("click", function (evenementDeClic) {
    evenementDeClic.stopPropagation();
    ouvrirLaConfirmationDeLaReservation();
  });
  document.getElementById("scan-confirmation-reservation").addEventListener("click", function (evenementDeClic) {
    evenementDeClic.stopPropagation();
  });
  document.getElementById("scan-annuler-reservation").addEventListener("click", function () {
    fermerLaConfirmationDeLaReservation();
  });
  document.getElementById("scan-confirmer-reservation").addEventListener("click", function () {
    if (leToucherEstLaSuiteDUnDoubleToucher(Date.now(), confirmationAfficheeLe, dernierToucherAvantLaConfirmation)) {
      return;
    }
    validerLesAutresBilletsDeLaReservation();
  });
  document.getElementById("btn-liste-billets").addEventListener("click", function () {
    fermerLaCameraPuisOuvrir("list.html");
  });
  document.getElementById("entete-retour").addEventListener("click", function (evenementDeClic) {
    evenementDeClic.preventDefault();
    fermerLaCameraPuisOuvrir("events.html");
  });

  // La caméra native reste ouverte quand la page change (bouton retour d'Android) :
  // on la ferme en partant.
  // / The native camera stays open across pages: close it when leaving.
  window.addEventListener("pagehide", function () {
    if (window.QRScanner) {
      QRScanner.destroy();
    }
  });

  window.addEventListener("online", synchroniserPuisMettreAJourLesCompteurs);
  synchroniserPuisMettreAJourLesCompteurs();
  demarrerLeCompteur();

  const configuration = lireLaConfigurationDeLAppareil();
  if (!configuration.eventUuid) {
    afficherLeBoutonLancerLeScan();
    afficherLeBandeau(fabriquerUnBandeau({
      type: "erreur",
      titre: "Aucun événement choisi",
      texte: phraseDuCode("app_no_event_selected"),
    }));
    return;
  }
  lancerLeScan();
});

/**
 * Ferme la caméra native, puis ouvre une autre page.
 * / Closes the native camera, then opens another page.
 *
 * @param {string} page - ex. "list.html"
 */
function fermerLaCameraPuisOuvrir(page) {
  if (!window.QRScanner) {
    window.location.href = page;
    return;
  }
  QRScanner.destroy(function () {
    window.location.href = page;
  });
}

// ---------------------------------------------------------------------------
// Bandeaux et compteurs
// / Banners and counters
// ---------------------------------------------------------------------------

/**
 * Affiche un bandeau dans le panneau de la page (à la place d'un alert()).
 * / Shows a banner in the page panel (instead of alert()).
 *
 * @param {HTMLElement} bandeau - fabriqué par fabriquerUnBandeau (index.js)
 */
function afficherLeBandeau(bandeau) {
  poserUnBandeau("bandeau-scanner", bandeau);
}

/**
 * Cache le bandeau de la page.
 * / Hides the page banner.
 */
function cacherLeBandeau() {
  poserUnBandeau("bandeau-scanner", null);
}

/**
 * Lance la synchro des billets hors ligne, puis met à jour les deux compteurs.
 * Appelée à l'ouverture, au retour du réseau (« online ») et après un scan en ligne
 * réussi : c'est le seul écouteur « online » de la page.
 * / Runs the offline sync, then updates both counters; the page's only "online" listener.
 */
async function synchroniserPuisMettreAJourLesCompteurs() {
  const bilan = await synchroniserLesBilletsHorsLigne();
  if (bilan.cleRefusee) {
    afficherLeBandeau(fabriquerLeMessageCleRefusee("scanner-synchro"));
  }
  await mettreAJourLeCompteurDesRefus();
  rafraichirLeCompteur();
}

/**
 * Met à jour le bandeau « N billets hors ligne refusés par le serveur ».
 * / Updates the "N offline tickets refused by the server" banner.
 */
async function mettreAJourLeCompteurDesRefus() {
  const nombreDeRefus = await compterLesBilletsHorsLigneDuLieu("rejete");
  if (nombreDeRefus === 0) {
    poserUnBandeau("compteur-refus-hors-ligne", null);
    return;
  }
  let titre = nombreDeRefus + " billets hors ligne refusés par le serveur";
  if (nombreDeRefus === 1) {
    titre = "1 billet hors ligne refusé par le serveur";
  }
  poserUnBandeau("compteur-refus-hors-ligne", fabriquerUnBandeau({
    type: "alerte",
    titre: titre,
    texte: "Déjà scannés ailleurs, annulés ou non payés. Les personnes sont déjà entrées.",
    testid: "bandeau-refuses-hors-ligne",
  }));
}

// ---------------------------------------------------------------------------
// Boucle de scan
// / Scan loop
// ---------------------------------------------------------------------------

/**
 * Montre le bouton « Lancer le scan » et cache la zone de la caméra.
 * / Shows the "Start scan" button and hides the camera zone.
 */
function afficherLeBoutonLancerLeScan() {
  document.getElementById("zone-camera").hidden = true;
  document.body.classList.remove("ecran--camera");
  // QRScanner.show() force un fond transparent sur <body> : on rend la main au CSS.
  // / QRScanner.show() forces a transparent <body>: give control back to the CSS.
  document.body.style.backgroundColor = "";
  document.getElementById("startScan").hidden = false;
}

/**
 * Montre la zone de la caméra (consigne et cadre de visée) et cache le bouton.
 * / Shows the camera zone (hint and frame) and hides the button.
 */
function afficherLaZoneDeLaCamera() {
  document.getElementById("startScan").hidden = true;
  document.getElementById("zone-camera").hidden = false;
  document.getElementById("scan-consigne-visee").hidden = false;
  document.getElementById("scan-verification").hidden = true;
  document.body.classList.add("ecran--camera");
}

/**
 * Ouvre la caméra et attend un QR.
 * / Opens the camera and waits for a QR.
 *
 * QRScanner.prepare passe AVANT scan et show, et seulement si la caméra n'est pas
 * prête. INDISPENSABLE : le plugin Android garde un seul rappel en attente, remplacé à
 * chaque appel. Si scan() part pendant la demande de permission caméra, la réponse de
 * cette demande prend la place du rappel du scan et le QR lu est perdu.
 * / prepare() first, then scan() and show(): the Android plugin keeps a single callback.
 */
function lancerLeScan() {
  if (!window.QRScanner) {
    afficherLeBoutonLancerLeScan();
    afficherLeBandeau(fabriquerUnBandeau({
      type: "erreur",
      titre: "Caméra indisponible",
      texte: "Lancez l'application sur un téléphone.",
    }));
    return;
  }
  if (leScanAttendUnQr) {
    return;
  }
  leScanAttendUnQr = true;

  if (laCameraEstPreparee) {
    scannerEtMontrerLaCamera();
    return;
  }
  QRScanner.prepare(function (erreurDePreparation, etatDeLaCamera) {
    const laCameraEstAutorisee = !erreurDePreparation && etatDeLaCamera && etatDeLaCamera.authorized;
    if (!laCameraEstAutorisee) {
      leScanAttendUnQr = false;
      afficherLeBoutonLancerLeScan();
      afficherLeBandeau(fabriquerUnBandeau({
        type: "erreur",
        titre: "Caméra refusée",
        texte: "Autorisez la caméra dans les réglages du téléphone, puis touchez « Lancer le scan ».",
      }));
      return;
    }
    laCameraEstPreparee = true;
    scannerEtMontrerLaCamera();
  });
}

/**
 * Attend un QR (QRScanner.scan) et montre l'image de la caméra (QRScanner.show).
 * / Waits for a QR and shows the camera image.
 */
function scannerEtMontrerLaCamera() {
  afficherLaZoneDeLaCamera();
  QRScanner.scan(quandUnQrEstLu);
  QRScanner.show();
}

/**
 * Reçoit le résultat de QRScanner.scan.
 * / Receives the result of QRScanner.scan.
 *
 * @param {Object|null} erreurDuScanner - {name: "SCAN_CANCELED" | "CAMERA_ACCESS_DENIED" | …}
 * @param {string} texteDuQr
 */
async function quandUnQrEstLu(erreurDuScanner, texteDuQr) {
  leScanAttendUnQr = false;

  if (erreurDuScanner) {
    console.error("Erreur de la caméra :", erreurDuScanner);
    // Après une erreur, la caméra est peut-être démontée : on la prépare de nouveau.
    // / After an error the camera may be torn down: prepare it again next time.
    laCameraEstPreparee = false;
    afficherLeBoutonLancerLeScan();
    const leScanAEteAnnule = erreurDuScanner.name === "SCAN_CANCELED";
    if (!leScanAEteAnnule) {
      afficherLeBandeau(fabriquerUnBandeau({
        type: "erreur",
        titre: "La caméra s'est arrêtée",
        texte: "Vérifiez la permission caméra, puis touchez « Lancer le scan ».",
      }));
    }
    return;
  }

  // La caméra marche : un ancien message du bandeau (caméra, clé) n'a plus lieu d'être.
  // / The camera works: an old banner message is no longer relevant.
  cacherLeBandeau();

  // Dernier billet accepté encore devant la caméra : ignoré en silence.
  // / Last accepted ticket still in front of the camera: silently ignored.
  const decisionPourLeMemeQr = deciderPourLeDernierBilletAccepte(texteDuQr, dernierBilletAccepte, Date.now());
  dernierBilletAccepte = decisionPourLeMemeQr.dernierBilletAccepte;
  if (decisionPourLeMemeQr.ignorer) {
    lancerLeScan();
    return;
  }

  document.getElementById("scan-consigne-visee").hidden = true;
  document.getElementById("scan-verification").hidden = false;

  let resultat = null;
  try {
    resultat = await traiterLeQrLu(texteDuQr);
  } catch (erreurInattendue) {
    // Le scan ne doit jamais rester bloqué : toute erreur donne un écran rouge,
    // et l'écran rouge relance la caméra au toucher.
    // / The loop never blocks: any error gives a red screen that relaunches on tap.
    console.error("Erreur pendant le traitement du QR :", erreurInattendue);
    resultat = { issue: "refuse", code: "app_unexpected_error", billet: null, donnees: null, horsLigne: false };
  }
  resultat.texteDuQr = texteDuQr;

  if (resultat.issue === "valide" || resultat.issue === "instruction") {
    dernierBilletAccepte = { texte: texteDuQr, accepteLe: Date.now() };
  }

  document.getElementById("scan-verification").hidden = true;
  afficherLeRetourDuScan(resultat);
  rafraichirLeCompteur();
}

// ---------------------------------------------------------------------------
// Vérification d'un billet
// / Ticket check
// ---------------------------------------------------------------------------

/**
 * Vérifie un QR lu : d'abord ce que l'appareil sait déjà, puis en ligne, puis en
 * local si le réseau ne répond pas.
 * / Checks a read QR: local knowledge first, then online, then locally on network failure.
 *
 * @param {string} texteDuQr
 * @returns {Promise<Object>} {issue, code, billet, donnees, horsLigne}
 */
async function traiterLeQrLu(texteDuQr) {
  const configuration = lireLaConfigurationDeLAppareil();
  if (!configuration.apiBaseUrl || !configuration.apiKey) {
    return { issue: "refuse", code: "app_not_paired", billet: null, donnees: null, horsLigne: false };
  }
  if (!configuration.eventUuid) {
    return { issue: "refuse", code: "app_no_event_selected", billet: null, donnees: null, horsLigne: false };
  }

  // Un billet déjà vu par cet appareil, ou accepté hors ligne et pas encore envoyé, est
  // refusé sans requête. Sinon, la copie d'un billet accepté hors ligne passerait en
  // ligne avant que l'original arrive au serveur par la synchro.
  // / A ticket already known by this device is refused without a request.
  const qrDecode = decoderLeQrCodeDuBillet(texteDuQr, atob);
  if (qrDecode.lisible && (await leBilletEstConnuDeCetAppareil(qrDecode.uuid))) {
    return { issue: "refuse", code: "app_offline_already_seen", billet: null, donnees: null, horsLigne: false };
  }

  // Le téléphone n'a aucun réseau : inutile d'attendre 8 secondes.
  // / No network at all: no need to wait 8 seconds.
  if (navigator.onLine === false) {
    return verifierLeBilletHorsLigne(texteDuQr, configuration);
  }

  const reponse = await envoyerUneRequete(
    "post",
    configuration.apiBaseUrl + "/scan/ticket/",
    { qrcode_data: texteDuQr, event_uuid: configuration.eventUuid },
    true
  );
  const resultat = classerLaReponseDuScanEnLigne(reponse.statutHttp, reponse.donnees);
  resultat.horsLigne = false;

  if (resultat.issue === "panne_reseau") {
    return verifierLeBilletHorsLigne(texteDuQr, configuration);
  }

  if (leCodeRendLeBilletVu(resultat.code)) {
    await noterLeBilletVu(resultat.billet, texteDuQr, configuration.eventUuid);
  }

  if (resultat.issue === "valide" || resultat.issue === "instruction") {
    // Le réseau marche : c'est le moment d'envoyer les billets hors ligne.
    // / The network works: good time to send offline tickets.
    synchroniserPuisMettreAJourLesCompteurs();
  }

  return resultat;
}

/**
 * Ajoute un billet au registre « déjà vu ».
 * / Adds a ticket to the "seen" register.
 *
 * L'uuid vient du bloc billet de la réponse, sinon du QR lui-même.
 * Une erreur de la base locale n'empêche pas d'afficher le résultat.
 * / The uuid comes from the answer, else from the QR. Local DB errors are logged only.
 *
 * @param {Object|null} billet - bloc « ticket » de la réponse du serveur
 * @param {string|null} texteDuQr
 * @param {string} eventUuid
 */
async function noterLeBilletVu(billet, texteDuQr, eventUuid) {
  let uuidDuBillet = null;
  if (billet && billet.uuid) {
    uuidDuBillet = String(billet.uuid);
  } else if (texteDuQr) {
    uuidDuBillet = decoderLeQrCodeDuBillet(texteDuQr, atob).uuid;
  }
  if (!uuidDuBillet) {
    return;
  }
  try {
    await marquerLeBilletCommeVu(uuidDuBillet, eventUuid);
  } catch (erreurDeLaBaseLocale) {
    console.error("Registre « déjà vu » non mis à jour :", erreurDeLaBaseLocale);
  }
}

/**
 * Vérifie un billet sans le serveur, puis le garde « en_attente » s'il est accepté.
 * / Checks a ticket without the server, then keeps it pending if accepted.
 *
 * Les règles sont dans deciderLeScanHorsLigne (decisions.js).
 * / Rules live in deciderLeScanHorsLigne.
 *
 * @param {string} texteDuQr
 * @param {{apiBaseUrl: string, eventUuid: string}} configuration
 * @returns {Promise<Object>} {issue: "valide"|"refuse", code, billet: null, horsLigne: true}
 */
async function verifierLeBilletHorsLigne(texteDuQr, configuration) {
  const qrDecode = decoderLeQrCodeDuBillet(texteDuQr, atob);

  let clePubliquePem = null;
  let signatureValide = false;
  let dejaVuParCetAppareil = false;

  if (qrDecode.lisible) {
    clePubliquePem = await lireLaClePublique(configuration.eventUuid);
    if (clePubliquePem) {
      signatureValide = await verifierLaSignatureDuBillet(
        qrDecode.partieJsonEnBase64,
        qrDecode.signatureEnBase64Urlsafe,
        clePubliquePem
      );
    }
    dejaVuParCetAppareil = await leBilletEstConnuDeCetAppareil(qrDecode.uuid);
  }

  const decision = deciderLeScanHorsLigne({
    qrDecode: qrDecode,
    clePubliqueTrouvee: clePubliquePem !== null,
    signatureValide: signatureValide,
    dejaVuParCetAppareil: dejaVuParCetAppareil,
  });

  if (!decision.accepte) {
    return { issue: "refuse", code: decision.code, billet: null, donnees: null, horsLigne: true };
  }

  await enregistrerUnBilletHorsLigne({
    uuid: qrDecode.uuid,
    qrcode_data: texteDuQr,
    event_uuid: configuration.eventUuid,
    apiBaseUrl: configuration.apiBaseUrl,
  });
  await marquerLeBilletCommeVu(qrDecode.uuid, configuration.eventUuid);

  return { issue: "valide", code: "app_offline_accepted", billet: null, donnees: null, horsLigne: true };
}

// ---------------------------------------------------------------------------
// Écran de retour du scan (plein écran)
// / Full-screen scan feedback
// ---------------------------------------------------------------------------

/**
 * Prépare le contenu de l'écran de retour à partir d'un résultat.
 * / Prepares the feedback screen content from a result.
 *
 * @param {Object} resultat
 * @returns {{etat: string, mot: string, icone: string, raison: string,
 *            horsLigne: boolean, consignes: Array<string>, note: string,
 *            details: Array<{libelle: string, valeur: string, testid: string}>}}
 */
function contenuDuRetourDuScan(resultat) {
  const contenu = {
    etat: "refuse",
    mot: "Refusé",
    icone: "refuse",
    raison: phraseDuCode(resultat.code),
    horsLigne: false,
    consignes: [],
    note: "",
    details: [],
  };

  if (resultat.issue === "valide") {
    contenu.etat = resultat.horsLigne ? "valide-hors-ligne" : "valide";
    contenu.mot = "Valide";
    contenu.icone = "valide";
    contenu.horsLigne = resultat.horsLigne;
  } else if (resultat.issue === "instruction") {
    contenu.etat = "consigne";
    contenu.mot = "Consigne";
    contenu.icone = "consigne";
    contenu.raison = phraseDuCode("app_ticket_with_instruction");
    if (Array.isArray(resultat.consignes)) {
      for (const consigne of resultat.consignes) {
        contenu.consignes.push(String(consigne));
      }
    } else {
      contenu.consignes.push(String(resultat.billet.scan_instruction));
    }
  } else if (resultat.issue === "erreur_serveur") {
    contenu.mot = "Erreur";
  }

  // Phrase imposée par l'appelant (résultat de la validation d'une réservation).
  // / Reason set by the caller (reservation validation result).
  if (resultat.raisonAffichee) {
    contenu.raison = resultat.raisonAffichee;
  }

  if (resultat.horsLigne && resultat.issue === "valide") {
    contenu.note =
      "Sans réseau, l'app ne voit ni les annulations, ni les impayés, ni les entrées " +
      "scannées par un autre téléphone, ni l'instruction du tarif.";
    contenu.details.push({ libelle: "Envoi au serveur", valeur: "Dès le retour du réseau", testid: "retour-scan-envoi" });
  }

  // Billet déjà scanné : quand et par qui (U2).
  // / Already scanned ticket: when and by whom.
  const billet = resultat.billet;
  if (resultat.code === "ticket_already_scanned" && billet) {
    const dateDuScan = lireUneDate(billet.scanned_at);
    if (dateDuScan) {
      contenu.details.push({
        libelle: "Scanné le",
        valeur: formaterLeJourLong(dateDuScan) + " à " +
          dateDuScan.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" }),
        testid: "retour-scan-scanne-le",
      });
    }
    if (billet.scanned_by_name) {
      contenu.details.push({ libelle: "Par", valeur: String(billet.scanned_by_name), testid: "retour-scan-scanne-par" });
    }
  }

  // Billet d'un autre événement : le serveur à jour dit lequel.
  // / Ticket of another event: an up-to-date server says which one.
  if (resultat.code === "wrong_event" && resultat.donnees && resultat.donnees.ticket_event) {
    const evenementDuBillet = resultat.donnees.ticket_event;
    let valeur = String(evenementDuBillet.name || "");
    const dateDeLEvenement = lireUneDate(evenementDuBillet.datetime);
    if (dateDeLEvenement) {
      valeur = valeur + " · " + formaterLeJourCourt(dateDeLEvenement);
    }
    contenu.details.push({ libelle: "Billet pour", valeur: valeur, testid: "retour-scan-evenement-du-billet" });
  }

  if (billet) {
    const nomComplet = ((billet.first_name || "") + " " + (billet.last_name || "")).trim();
    if (nomComplet) {
      contenu.details.push({ libelle: "Titulaire", valeur: nomComplet, testid: "retour-scan-nom" });
    }
    if (billet.price) {
      contenu.details.push({ libelle: "Tarif", valeur: String(billet.price), testid: "retour-scan-tarif" });
    }
  }
  if (resultat.donnees && resultat.donnees.reservation && resultat.issue !== "refuse") {
    const reservation = resultat.donnees.reservation;
    const nombreDeBillets = Number(reservation.tickets_count);
    if (nombreDeBillets > 1) {
      let valeur = nombreDeBillets + " billets";
      const nombreRestant = Number(reservation.remaining_count);
      if (isFinite(nombreRestant)) {
        valeur = valeur + ", " + nombreRestant + (nombreRestant > 1 ? " pas encore entrés" : " pas encore entré");
      }
      contenu.details.push({ libelle: "Réservation", valeur: valeur, testid: "retour-scan-reservation" });
    }
  }
  return contenu;
}

/**
 * Ajoute un paragraphe à une zone.
 * / Appends a paragraph to a zone.
 */
function ajouterUnParagraphe(zone, classeCss, texte, testid) {
  const paragraphe = document.createElement("p");
  paragraphe.className = classeCss;
  paragraphe.textContent = texte;
  if (testid) {
    paragraphe.setAttribute("data-testid", testid);
  }
  zone.appendChild(paragraphe);
  return paragraphe;
}

/**
 * Affiche un résultat en plein écran, avec un son et une annonce pour lecteur d'écran.
 * / Shows a result full screen, with a sound and a screen reader announcement.
 *
 * - vert « Valide » : se ferme seul après 2 s, sauf s'il propose la réservation ;
 * - vert « Valide » + pastille « Hors ligne » : idem ;
 * - jaune « Consigne » (instruction du tarif) : fermé au toucher ;
 * - rouge « Refusé » ou « Erreur » : fermé au toucher.
 * Le mot est écrit en minuscules dans le HTML et affiché en capitales par le thème
 * (.retour-scan__mot) : le lecteur d'écran lit un mot, pas une suite de lettres.
 * La fermeture relance la caméra (fermerLeRetourDuScan).
 * / Green closes after 2 s; yellow and red close on tap. Closing relaunches the camera.
 *
 * @param {Object} resultat
 */
function afficherLeRetourDuScan(resultat) {
  const ecranDeRetour = document.getElementById("scan-feedback");
  const zoneDuMot = document.getElementById("scan-titre");
  const zoneDesDetails = document.getElementById("scan-details");
  const boutonDeLaReservation = document.getElementById("scan-valider-reservation");
  const boutonContinuer = document.getElementById("scan-continuer");

  clearTimeout(minuterieDeFermetureDuRetour);
  resultatAffiche = resultat;

  const contenu = contenuDuRetourDuScan(resultat);

  ecranDeRetour.className = "retour-scan retour-scan--" + (contenu.etat.indexOf("valide") === 0 ? "valide" : contenu.etat);
  ecranDeRetour.setAttribute("data-etat", contenu.etat);
  document.getElementById("scan-icone").className = "retour-scan__icone icone icone--" + contenu.icone;

  // Hors ligne : le titre lu par le lecteur d'écran dit « Valide (hors ligne) ».
  // La pastille visible « Hors ligne » est donc cachée au lecteur (pas de doublon).
  // / Offline: the heading reads "VALIDE (hors ligne)"; the visible pill is aria-hidden.
  zoneDuMot.textContent = contenu.mot;
  if (contenu.horsLigne) {
    const suiteDuMot = document.createElement("span");
    suiteDuMot.className = "visuellement-cache";
    suiteDuMot.textContent = " (hors ligne)";
    zoneDuMot.appendChild(suiteDuMot);
  }

  zoneDesDetails.textContent = "";
  ajouterUnParagraphe(zoneDesDetails, "retour-scan__raison", contenu.raison, "retour-scan-raison");
  if (contenu.horsLigne) {
    const mention = document.createElement("p");
    mention.className = "retour-scan__mention";
    mention.setAttribute("aria-hidden", "true");
    mention.setAttribute("data-testid", "retour-scan-hors-ligne");
    mention.appendChild(fabriquerUneIcone("hors-ligne"));
    mention.appendChild(document.createTextNode("Hors ligne"));
    zoneDesDetails.appendChild(mention);
  }
  for (const consigne of contenu.consignes) {
    ajouterUnParagraphe(zoneDesDetails, "retour-scan__consigne", consigne, "retour-scan-consigne");
  }
  if (contenu.note) {
    ajouterUnParagraphe(zoneDesDetails, "retour-scan__note", contenu.note, "retour-scan-note");
  }
  if (contenu.details.length > 0) {
    const listeDesDetails = document.createElement("dl");
    listeDesDetails.className = "retour-scan__details";
    listeDesDetails.setAttribute("data-testid", "retour-scan-details");
    for (const detail of contenu.details) {
      const ligne = document.createElement("div");
      ligne.className = "retour-scan__ligne";
      const libelle = document.createElement("dt");
      libelle.className = "retour-scan__libelle";
      libelle.textContent = detail.libelle;
      const valeur = document.createElement("dd");
      valeur.className = "retour-scan__valeur";
      valeur.setAttribute("data-testid", detail.testid);
      valeur.textContent = detail.valeur;
      ligne.appendChild(libelle);
      ligne.appendChild(valeur);
      listeDesDetails.appendChild(ligne);
    }
    zoneDesDetails.appendChild(listeDesDetails);
  }
  if (resultat.issue === "cle_refusee") {
    zoneDesDetails.appendChild(fabriquerLeMessageCleRefusee("scanner"));
  }

  // Bouton « Valider les N autres billets » (#539).
  // / "Validate the N other tickets" button.
  const nombreDAutresBillets = nombreDAutresBilletsAProposer(resultat, leServeurEstEnVersion12());
  cacherLaConfirmationDeLaReservation();
  if (nombreDAutresBillets > 0) {
    boutonDeLaReservation.setAttribute("data-nombre", String(nombreDAutresBillets));
    boutonDeLaReservation.textContent = texteDuBoutonDeLaReservation(nombreDAutresBillets);
    boutonDeLaReservation.hidden = false;
  } else {
    boutonDeLaReservation.hidden = true;
  }

  const seFermeSeul = resultat.issue === "valide" && nombreDAutresBillets === 0;
  boutonContinuer.textContent = seFermeSeul ? "Continuer le scan" : "Touchez pour continuer";
  if (resultat.issue === "instruction") {
    boutonContinuer.textContent = "C'est vérifié, continuer";
  }
  if (seFermeSeul) {
    minuterieDeFermetureDuRetour = setTimeout(fermerLeRetourDuScan, DUREE_DE_L_ECRAN_VERT_EN_MILLISECONDES);
  }

  ecranDeRetour.hidden = false;
  rendreLeFondInactif(true);
  retourAfficheLe = Date.now();
  dernierToucherAvantLAffichage = dernierToucherLe;
  boutonContinuer.focus();

  // Son : succès pour le vert, son d'erreur pour le rouge ET pour le jaune (le
  // portier doit s'arrêter et vérifier).
  // / Sound: success for green, error sound for red AND yellow (the staff must check).
  if (resultat.issue === "valide") {
    jouerUnSon(document.getElementById("sound-success"));
  } else {
    jouerUnSon(document.getElementById("sound-error"));
  }

  let texteDuBoutonDeLot = "";
  if (nombreDAutresBillets > 0) {
    texteDuBoutonDeLot = boutonDeLaReservation.textContent;
  }
  annoncerLeResultat(contenu, texteDuBoutonDeLot);
}

/**
 * Rend le fond de la page inactif (ou actif) pendant l'écran de retour.
 * / Makes the page background inert (or active) while the feedback is shown.
 *
 * L'écran de retour est une fenêtre modale (role="dialog", aria-modal="true") :
 * le clavier et le lecteur d'écran ne doivent pas atteindre ce qu'il y a dessous.
 * « inert » fait cela ; aria-hidden couvre les WebView qui ne connaissent pas inert.
 * / The feedback is a modal: inert + aria-hidden on the page behind it.
 *
 * @param {boolean} fondInactif
 */
function rendreLeFondInactif(fondInactif) {
  const idsDuFond = ["entete-scan", "zone-camera", "panneau-scan"];
  for (const idDuFond of idsDuFond) {
    const element = document.getElementById(idDuFond);
    if (!element) {
      continue;
    }
    if (fondInactif) {
      element.setAttribute("inert", "");
      element.setAttribute("aria-hidden", "true");
    } else {
      element.removeAttribute("inert");
      element.removeAttribute("aria-hidden");
    }
  }
}

/**
 * Annonce le résultat complet au lecteur d'écran : mot, raison, consigne, note hors
 * ligne, détails, et le bouton de la réservation s'il est proposé.
 * / Announces the full result to screen readers.
 *
 * Chaque morceau perd son point final avant d'être joint par « . » : sinon le
 * lecteur lirait « .. ».
 * On vide puis on remplit la zone, pour que deux résultats identiques de suite
 * soient annoncés tous les deux.
 * / Each piece loses its final dot before joining; clear then fill to re-announce.
 *
 * @param {Object} contenu - voir contenuDuRetourDuScan
 * @param {string} texteDuBoutonDeLot - vide si aucun bouton de réservation
 */
function annoncerLeResultat(contenu, texteDuBoutonDeLot) {
  const textesAnnonces = [contenu.mot.toLowerCase()];
  if (contenu.horsLigne) {
    textesAnnonces.push("hors ligne");
  }
  textesAnnonces.push(contenu.raison);
  for (const consigne of contenu.consignes) {
    textesAnnonces.push("Consigne : " + consigne);
  }
  if (contenu.note) {
    textesAnnonces.push(contenu.note);
  }
  for (const detail of contenu.details) {
    textesAnnonces.push(detail.libelle + " : " + detail.valeur);
  }
  if (texteDuBoutonDeLot) {
    textesAnnonces.push("Bouton disponible : " + texteDuBoutonDeLot);
  }

  const morceauxSansPointFinal = [];
  for (const texte of textesAnnonces) {
    morceauxSansPointFinal.push(String(texte).replace(/[.\s]+$/, ""));
  }
  const zoneDAnnonce = document.getElementById("annonce-du-scan");
  zoneDAnnonce.textContent = "";
  setTimeout(function () {
    zoneDAnnonce.textContent = morceauxSansPointFinal.join(". ") + ".";
  }, 50);
}

/**
 * Joue un son sans planter si le téléphone le refuse.
 * / Plays a sound without failing if the phone refuses.
 *
 * @param {HTMLAudioElement|null} son
 */
function jouerUnSon(son) {
  if (!son || typeof son.play !== "function") {
    return;
  }
  try {
    son.currentTime = 0;
    const lecture = son.play();
    if (lecture && typeof lecture.catch === "function") {
      lecture.catch(function (erreurDeLecture) {
        console.warn("Son non joué :", erreurDeLecture);
      });
    }
  } catch (erreurDeLecture) {
    console.warn("Son non joué :", erreurDeLecture);
  }
}

/**
 * Toucher l'écran de retour, ou « Continuer », le ferme.
 * / Tapping the feedback screen, or "Continue", closes it.
 */
function quandOnToucheLeRetour() {
  if (resultatAffiche === null || laReservationEstEnCoursDeValidation) {
    return;
  }
  // Second toucher d'un double toucher (ex. sur « Valider les N autres billets ») :
  // il ne doit pas fermer l'écran qui vient d'apparaître.
  // / Second tap of a double tap: must not close the screen that just appeared.
  if (leToucherEstLaSuiteDUnDoubleToucher(Date.now(), retourAfficheLe, dernierToucherAvantLAffichage)) {
    return;
  }
  fermerLeRetourDuScan();
}

/**
 * Ferme l'écran de retour et relance la caméra. SEUL endroit qui relance le scan.
 * / Closes the feedback screen and relaunches the camera. ONLY relaunch point.
 */
function fermerLeRetourDuScan() {
  clearTimeout(minuterieDeFermetureDuRetour);
  minuterieDeFermetureDuRetour = null;
  resultatAffiche = null;

  const ecranDeRetour = document.getElementById("scan-feedback");
  ecranDeRetour.hidden = true;
  ecranDeRetour.removeAttribute("data-etat");
  document.getElementById("scan-valider-reservation").hidden = true;
  cacherLaConfirmationDeLaReservation();
  rendreLeFondInactif(false);

  lancerLeScan();

  // Le focus revient sur la page : le bouton « Lancer le scan » s'il est affiché,
  // sinon la zone de la caméra.
  // / Focus goes back to the page: start button if shown, else the camera zone.
  const boutonLancerLeScan = document.getElementById("startScan");
  if (!boutonLancerLeScan.hidden) {
    boutonLancerLeScan.focus();
  } else {
    document.getElementById("zone-camera").focus();
  }
}

// ---------------------------------------------------------------------------
// Validation des autres billets de la réservation (#539)
// / Validation of the reservation's other tickets
// ---------------------------------------------------------------------------

/**
 * Remplace « Valider les N autres billets » par la question « Faire entrer les N
 * autres billets ? » et les boutons « Oui, valider » / « Non ».
 * / Replaces the button with an "Let the N others in?" confirmation.
 */
function ouvrirLaConfirmationDeLaReservation() {
  if (resultatAffiche === null || laReservationEstEnCoursDeValidation) {
    return;
  }
  const boutonDeLaReservation = document.getElementById("scan-valider-reservation");
  const nombreDAutresBillets = Number(boutonDeLaReservation.getAttribute("data-nombre"));
  document.getElementById("scan-question-reservation").textContent =
    questionDeLaConfirmationDeLaReservation(nombreDAutresBillets);

  confirmationAfficheeLe = Date.now();
  dernierToucherAvantLaConfirmation = dernierToucherLe;

  boutonDeLaReservation.hidden = true;
  document.getElementById("scan-confirmation-reservation").hidden = false;
  document.getElementById("scan-confirmer-reservation").focus();
}

/**
 * « Non » : revient au bouton « Valider les N autres billets ».
 * / "No": back to the "Validate the N other tickets" button.
 */
function fermerLaConfirmationDeLaReservation() {
  if (laReservationEstEnCoursDeValidation) {
    return;
  }
  cacherLaConfirmationDeLaReservation();
  const boutonDeLaReservation = document.getElementById("scan-valider-reservation");
  boutonDeLaReservation.hidden = false;
  boutonDeLaReservation.focus();
}

/**
 * Cache la confirmation et remet ses boutons dans leur état de départ.
 * / Hides the confirmation and resets its buttons.
 */
function cacherLaConfirmationDeLaReservation() {
  document.getElementById("scan-confirmation-reservation").hidden = true;
  const boutonOui = document.getElementById("scan-confirmer-reservation");
  boutonOui.disabled = false;
  boutonOui.removeAttribute("aria-busy");
  document.getElementById("scan-annuler-reservation").disabled = false;
  confirmationAfficheeLe = null;
  dernierToucherAvantLaConfirmation = null;
}

/**
 * Valide d'un coup les autres billets de la réservation du billet affiché.
 * / Validates at once the other tickets of the shown ticket's reservation.
 *
 * POST /scan/validate_reservation/. Les billets validés entrent dans le registre
 * « déjà vu ». Si un billet validé porte une instruction de tarif, l'écran jaune
 * montre la liste des instructions.
 * / Validated tickets enter the "seen" register; instructions give a yellow screen.
 */
async function validerLesAutresBilletsDeLaReservation() {
  if (resultatAffiche === null || laReservationEstEnCoursDeValidation) {
    return;
  }
  const resultatDuScan = resultatAffiche;
  const configuration = lireLaConfigurationDeLAppareil();
  const billetScanne = resultatDuScan.billet;
  if (!billetScanne || !billetScanne.uuid) {
    return;
  }

  laReservationEstEnCoursDeValidation = true;
  const boutonOui = document.getElementById("scan-confirmer-reservation");
  boutonOui.disabled = true;
  boutonOui.setAttribute("aria-busy", "true");
  document.getElementById("scan-annuler-reservation").disabled = true;

  const reponse = await envoyerUneRequete(
    "post",
    configuration.apiBaseUrl + "/scan/validate_reservation/",
    { ticket_uuid: String(billetScanne.uuid), event_uuid: configuration.eventUuid },
    true
  );
  const resultatDeLaReservation = classerLaReponseDeLaReservation(reponse.statutHttp, reponse.donnees);

  for (const billetValide of resultatDeLaReservation.billets) {
    await noterLeBilletVu(billetValide, null, configuration.eventUuid);
  }

  laReservationEstEnCoursDeValidation = false;
  afficherLeRetourDeLaReservation(resultatDeLaReservation, resultatDuScan.texteDuQr);
  rafraichirLeCompteur();
}

/**
 * Phrase affichée quand la validation de la réservation échoue.
 * / Sentence shown when the reservation validation fails.
 */
const PHRASE_D_ECHEC_DE_LA_RESERVATION =
  "Le premier billet est entré. Les autres ne sont pas validés : scannez-les un par un.";

/**
 * Affiche le résultat de la validation d'une réservation avec le même écran.
 * / Shows the reservation validation result with the same screen.
 *
 * @param {Object} resultatDeLaReservation - voir classerLaReponseDeLaReservation
 * @param {string} texteDuQr - le QR du billet scanné au départ (encore devant la caméra)
 */
function afficherLeRetourDeLaReservation(resultatDeLaReservation, texteDuQr) {
  const nombreValide = resultatDeLaReservation.nombreValide;
  let phraseDesBillets = nombreValide + " autres billets validés";
  if (nombreValide === 1) {
    phraseDesBillets = "1 autre billet validé";
  }

  // Les écrans de la réservation passent par afficherLeRetourDuScan, avec un résultat
  // fabriqué ici et la phrase à afficher (raisonAffichee).
  // / Reservation screens reuse afficherLeRetourDuScan with a crafted result.
  let resultatAAfficher = null;
  if (resultatDeLaReservation.issue === "valide") {
    resultatAAfficher = { issue: "valide", code: "reservation_validated", billet: null, donnees: null, horsLigne: false };
    resultatAAfficher.raisonAffichee = phraseDesBillets + ", bonne soirée.";
  } else if (resultatDeLaReservation.issue === "instruction") {
    resultatAAfficher = {
      issue: "instruction",
      code: "reservation_validated",
      billet: null,
      donnees: null,
      horsLigne: false,
    };
    resultatAAfficher.consignes = resultatDeLaReservation.instructions;
    resultatAAfficher.raisonAffichee = phraseDesBillets + ", à vérifier avant d'entrer.";
  } else if (resultatDeLaReservation.issue === "rien_a_valider") {
    // Écran jaune et non rouge : le billet scanné, lui, est bien entré.
    // / Yellow, not red: the scanned ticket itself did get in.
    resultatAAfficher = {
      issue: "instruction",
      code: "nothing_to_validate",
      billet: { scan_instruction: "Les autres billets sont déjà entrés, annulés ou non payés." },
      donnees: null,
      horsLigne: false,
    };
    resultatAAfficher.raisonAffichee = phraseDuCode("nothing_to_validate");
  } else if (resultatDeLaReservation.issue === "cle_refusee") {
    resultatAAfficher = { issue: "cle_refusee", code: "app_api_key_refused", billet: null, donnees: null, horsLigne: false };
    resultatAAfficher.raisonAffichee = PHRASE_D_ECHEC_DE_LA_RESERVATION;
  } else {
    // Panne, erreur du serveur ou refus : le premier billet est entré, les autres non.
    // / Outage, server error or refusal: the first ticket got in, the others did not.
    resultatAAfficher = { issue: "erreur_serveur", code: resultatDeLaReservation.code, billet: null, donnees: null, horsLigne: false };
    resultatAAfficher.raisonAffichee = PHRASE_D_ECHEC_DE_LA_RESERVATION;
  }
  resultatAAfficher.texteDuQr = texteDuQr;
  afficherLeRetourDuScan(resultatAAfficher);
}
