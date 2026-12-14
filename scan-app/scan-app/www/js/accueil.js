/**
 * PAGE D'ACCUEIL — bouton « Démarrer l'application »
 * / Home page — "Start the app" button
 *
 * LOCALISATION : scan-app/scan-app/www/js/accueil.js
 * Page : index.html
 *
 * Appareil déjà appairé (clé enregistrée) : on ouvre la liste des événements.
 * Sinon : on ouvre l'appairage.
 * / Paired device: events list. Otherwise: pairing.
 */
document.addEventListener("DOMContentLoaded", function () {
  document.getElementById("startApp").addEventListener("click", function () {
    const cleDeLAppareil = localStorage.getItem("apiKey");
    if (cleDeLAppareil) {
      window.location.href = "events.html";
    } else {
      window.location.href = "pairing.html";
    }
  });
});
