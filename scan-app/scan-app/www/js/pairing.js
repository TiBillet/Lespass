/**
 * APPAIRAGE DE L'APPAREIL AVEC UN LIEU
 * / Pairing the device with a venue
 *
 * LOCALISATION : scan-app/scan-app/www/js/pairing.js
 * Page : pairing.html (maquette 01)
 *
 * FLUX :
 * 1. Le portier touche « Scanner le QR d'appairage » (#startPairing).
 * 2. La caméra lit le QR affiché dans l'admin Lespass (« Application de Scan »).
 * 3. lireLeQrDAppairage (decisions.js) vérifie l'adresse : https:// obligatoire.
 * 4. GET <adresse du QR>/ : le serveur (BaseBillet/views_scan.py, Pair) renvoie la clé.
 * 5. Succès : on enregistre l'adresse, la clé, le nom du lieu et l'uuid de
 *    l'appareil, puis on ouvre events.html.
 *    Échec : rien n'est enregistré, l'écran revient avec un bandeau en français.
 * / Scan the admin QR, check https, call the server, save only on success.
 *
 * DÉPENDANCES : decisions.js, index.js, api.js.
 */

/**
 * Montre ou cache le mode « caméra » de la page.
 * / Shows or hides the page's camera mode.
 *
 * @param {boolean} cameraVisible
 */
function basculerLeModeCamera(cameraVisible) {
  document.getElementById("pairing-contenu").hidden = cameraVisible;
  document.getElementById("pairing-camera").hidden = !cameraVisible;
  document.getElementById("startPairing").hidden = cameraVisible;
  document.getElementById("pairing-annuler").hidden = !cameraVisible;
  if (cameraVisible) {
    document.body.classList.add("ecran--camera");
  } else {
    document.body.classList.remove("ecran--camera");
    // QRScanner.show() force un fond transparent sur <body> : on rend la main au CSS.
    // / QRScanner.show() forces a transparent <body>: give control back to the CSS.
    document.body.style.backgroundColor = "";
  }
}

/**
 * Remet l'écran d'appairage dans son état de départ, avec un message d'erreur.
 * / Restores the pairing screen to its start state, with an error message.
 *
 * @param {string} titre - titre du bandeau (vide pour aucun bandeau)
 * @param {string} [texte]
 */
function remettreLEcranDAppairage(titre, texte) {
  if (window.QRScanner) {
    QRScanner.hide();
    QRScanner.destroy();
  }
  basculerLeModeCamera(false);
  const boutonDAppairage = document.getElementById("startPairing");
  boutonDAppairage.disabled = false;
  boutonDAppairage.removeAttribute("aria-busy");
  if (titre) {
    poserUnBandeau("pairing-message", fabriquerUnBandeau({
      type: "erreur",
      titre: titre,
      texte: texte || "",
      fermable: true,
    }));
  } else {
    poserUnBandeau("pairing-message", null);
  }
}

/**
 * Enregistre le résultat d'un appairage réussi.
 * / Saves the result of a successful pairing.
 *
 * Si l'appareil change de lieu, l'événement choisi est oublié : il appartient à
 * l'ancien lieu. Les billets hors ligne en attente sont gardés : chacun connaît
 * l'adresse de son lieu (db.js) et n'est envoyé qu'à ce serveur.
 * / Changing venue forgets the chosen event; pending offline tickets are kept.
 *
 * @param {string} apiBaseUrl
 * @param {Object} reponseDuServeur - JSON de Pair (api_key, tenant_name, device_uuid…)
 */
function enregistrerLAppairageReussi(apiBaseUrl, reponseDuServeur) {
  const ancienneAdresse = localStorage.getItem("apiBaseUrl");
  if (ancienneAdresse !== apiBaseUrl) {
    localStorage.removeItem("selectedEventUuid");
    localStorage.removeItem("selectedEventName");
    localStorage.removeItem("selectedEventDatetime");
  }

  localStorage.setItem("apiBaseUrl", apiBaseUrl);
  localStorage.setItem("apiKey", reponseDuServeur.api_key);

  if (reponseDuServeur.tenant_name) {
    localStorage.setItem("tenantName", reponseDuServeur.tenant_name);
  } else {
    localStorage.removeItem("tenantName");
  }

  // L'uuid de l'appareil sert à reconnaître ses propres scans pendant la synchro
  // hors ligne. L'ancienne réponse d'appairage (apps 1.1.x) devient inutile.
  // / The device uuid recognises its own scans during offline sync.
  if (reponseDuServeur.device_uuid) {
    localStorage.setItem("deviceUuid", String(reponseDuServeur.device_uuid));
  } else {
    localStorage.removeItem("deviceUuid");
  }
  localStorage.removeItem("lastPairingResponse");
}

/**
 * Appelle le serveur avec l'adresse lue dans le QR d'appairage.
 * / Calls the server with the URL read in the pairing QR.
 *
 * @param {string} texteDuQr
 */
async function appairerAvecLeQr(texteDuQr) {
  const qrDAppairage = lireLeQrDAppairage(texteDuQr);
  if (!qrDAppairage.valide) {
    remettreLEcranDAppairage("Ce QR n'est pas un QR d'appairage", phraseDuCode("app_pairing_not_https"));
    return;
  }

  const boutonDAppairage = document.getElementById("startPairing");
  boutonDAppairage.disabled = true;
  boutonDAppairage.setAttribute("aria-busy", "true");
  poserUnBandeau("pairing-message", fabriquerUnBandeau({ type: "info", titre: "Appairage en cours…" }));

  const reponse = await envoyerUneRequete("get", qrDAppairage.urlAAppeler, null, false);
  const donnees = reponse.donnees;

  const appairageReussi =
    reponse.statutHttp === 200 &&
    donnees !== null &&
    typeof donnees === "object" &&
    typeof donnees.api_key === "string" &&
    donnees.api_key !== "";

  if (!appairageReussi) {
    const codeDErreur = codeDErreurDAppairage(reponse.statutHttp, donnees);
    remettreLEcranDAppairage("Appairage impossible", phraseDuCode(codeDErreur));
    return;
  }

  enregistrerLAppairageReussi(qrDAppairage.apiBaseUrl, donnees);
  window.location.href = "events.html";
}

/**
 * Ouvre la caméra et attend le QR d'appairage.
 * / Opens the camera and waits for the pairing QR.
 *
 * prepare() d'abord, puis scan() et show() dans son rappel : le plugin Android garde
 * un seul rappel en attente (voir scanner.js, lancerLeScan).
 * / prepare() first, then scan() and show() in its callback.
 */
function lancerLeScanDAppairage() {
  if (!window.QRScanner) {
    remettreLEcranDAppairage("Caméra indisponible", "Lancez l'application sur un téléphone.");
    return;
  }

  const boutonDAppairage = document.getElementById("startPairing");
  boutonDAppairage.disabled = true;
  poserUnBandeau("pairing-message", null);

  QRScanner.prepare(function (erreurDePreparation, etatDeLaCamera) {
    if (erreurDePreparation || !etatDeLaCamera || !etatDeLaCamera.authorized) {
      remettreLEcranDAppairage(
        "Caméra refusée",
        "Autorisez la caméra dans les réglages du téléphone, puis réessayez."
      );
      return;
    }

    basculerLeModeCamera(true);

    QRScanner.scan(function (erreurDeScan, texteDuQr) {
      if (erreurDeScan) {
        // Annulation par le bouton « Annuler » : pas de message d'erreur.
        // / Cancelled with the "Cancel" button: no error message.
        if (erreurDeScan.name === "SCAN_CANCELED") {
          remettreLEcranDAppairage("");
        } else {
          remettreLEcranDAppairage("Lecture du QR interrompue", "Réessayez.");
        }
        return;
      }

      // La caméra est fermée tout de suite : la suite n'a plus besoin d'elle.
      // / The camera is closed right away.
      QRScanner.hide();
      QRScanner.destroy();
      basculerLeModeCamera(false);

      appairerAvecLeQr(texteDuQr).catch(function (erreurInattendue) {
        console.error("Appairage :", erreurInattendue);
        remettreLEcranDAppairage("Appairage impossible", phraseDuCode("app_unexpected_error"));
      });
    });

    QRScanner.show();
  });
}

document.addEventListener("deviceready", function () {
  document.getElementById("startPairing").addEventListener("click", lancerLeScanDAppairage);
  document.getElementById("pairing-annuler").addEventListener("click", function () {
    if (window.QRScanner) {
      QRScanner.cancelScan();
    }
  });

  // Bouton retour d'Android pendant la caméra : la caméra native resterait allumée
  // derrière la page suivante. On la ferme en partant.
  // / Android back button during the camera: close the native camera when leaving.
  window.addEventListener("pagehide", function () {
    if (window.QRScanner) {
      QRScanner.destroy();
    }
  });
});
