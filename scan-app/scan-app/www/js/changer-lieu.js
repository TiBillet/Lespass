/**
 * CHANGER DE LIEU (#536)
 * / Change venue
 *
 * LOCALISATION : scan-app/scan-app/www/js/changer-lieu.js
 * Page : changer-lieu.html (maquette 10)
 *
 * FLUX :
 * 1. À l'ouverture, on tente d'envoyer les billets hors ligne en attente (synchro.js).
 * 2. S'il en reste, un bandeau dit combien seraient perdus, avec « Réessayer l'envoi ».
 * 3. « Oui, changer de lieu » efface la clé, l'adresse du serveur, le nom du lieu,
 *    l'uuid de l'appareil, l'événement choisi et les billets hors ligne de ce lieu,
 *    puis ouvre l'appairage. « Annuler » revient aux événements.
 * Rien n'est effacé sans ce geste du portier.
 * / Try a sync, show what would be lost, wipe the venue only after confirmation.
 *
 * DÉPENDANCES : decisions.js, index.js, api.js, db.js, synchro.js.
 */

document.addEventListener("deviceready", function () {
  const nomDuLieu = localStorage.getItem("tenantName");
  if (nomDuLieu) {
    document.getElementById("changer-lieu-titre").textContent = "Quitter " + nomDuLieu + " ?";
    document.getElementById("changer-lieu-consequence").textContent =
      "Ce téléphone ne pourra plus scanner les billets de " + nomDuLieu + ".";
  }

  document.getElementById("changer-lieu-confirmer").addEventListener("click", changerDeLieu);
  envoyerPuisCompterLesBilletsEnAttente();
});

/**
 * Tente la synchro, puis montre les billets en attente qui seraient perdus.
 * / Tries the sync, then shows the pending tickets that would be lost.
 *
 * @param {boolean} [remettreLeFocus] - true après « Réessayer l'envoi » : le bouton
 *        touché disparaît avec l'ancien bandeau, le focus va sur le nouveau.
 */
async function envoyerPuisCompterLesBilletsEnAttente(remettreLeFocus) {
  const boutonConfirmer = document.getElementById("changer-lieu-confirmer");
  boutonConfirmer.disabled = true;
  boutonConfirmer.setAttribute("aria-busy", "true");
  poserUnBandeau("bandeau-changer-lieu", fabriquerUnBandeau({
    type: "info",
    titre: "Envoi des billets scannés hors ligne…",
  }));

  const bilan = await synchroniserLesBilletsHorsLigne();
  const nombreEnAttente = await compterLesBilletsHorsLigneDuLieu("en_attente");

  boutonConfirmer.disabled = false;
  boutonConfirmer.removeAttribute("aria-busy");

  if (nombreEnAttente === 0) {
    poserUnBandeau("bandeau-changer-lieu", null);
    if (remettreLeFocus) {
      boutonConfirmer.focus();
    }
    return;
  }

  // Accord au singulier ou au pluriel. / Singular or plural agreement.
  let titre = nombreEnAttente + " billets scannés hors ligne ne sont pas envoyés";
  let texte =
    "Si vous changez de lieu maintenant, ils seront perdus. Le serveur ne saura pas que ces personnes sont entrées.";
  if (nombreEnAttente === 1) {
    titre = "1 billet scanné hors ligne n'est pas envoyé";
    texte =
      "Si vous changez de lieu maintenant, il sera perdu. Le serveur ne saura pas que cette personne est entrée.";
  }
  if (bilan.cleRefusee) {
    texte = texte + " Le serveur refuse aussi la clé de cet appareil.";
  }
  const bandeauDesBilletsEnAttente = fabriquerUnBandeau({
    type: "alerte",
    titre: titre,
    texte: texte,
    testid: "bandeau-billets-en-attente",
    action: {
      texte: "Réessayer l'envoi",
      icone: "synchro",
      testid: "changer-lieu-reessayer",
      quandOnClique: function () {
        envoyerPuisCompterLesBilletsEnAttente(true);
      },
    },
  });
  poserUnBandeau("bandeau-changer-lieu", bandeauDesBilletsEnAttente);
  if (remettreLeFocus) {
    bandeauDesBilletsEnAttente.querySelector(".bandeau__action").focus();
  }
}

/**
 * Efface tout ce qui relie l'appareil au lieu, puis ouvre l'appairage.
 * / Wipes everything tying the device to the venue, then opens pairing.
 */
async function changerDeLieu() {
  const boutonConfirmer = document.getElementById("changer-lieu-confirmer");
  boutonConfirmer.disabled = true;
  boutonConfirmer.setAttribute("aria-busy", "true");

  const apiBaseUrl = localStorage.getItem("apiBaseUrl");
  if (apiBaseUrl) {
    try {
      await effacerLesBilletsHorsLigneDuLieu(apiBaseUrl);
    } catch (erreurDeLaBaseLocale) {
      console.error("Billets hors ligne non effacés :", erreurDeLaBaseLocale);
    }
  }

  const clesAEffacer = [
    "apiKey",
    "apiBaseUrl",
    "tenantName",
    "deviceUuid",
    "lastPairingResponse",
    "serveurScanV12",
    "selectedEventUuid",
    "selectedEventName",
    "selectedEventDatetime",
  ];
  for (const cle of clesAEffacer) {
    localStorage.removeItem(cle);
  }
  window.location.href = "pairing.html";
}
