/**
 * LISTE DES ÉVÉNEMENTS À SCANNER
 * / List of events to scan
 *
 * LOCALISATION : scan-app/scan-app/www/js/events.js
 * Page : events.html (maquette 02, classes du thème : DESIGN-V1.2.md §10)
 *
 * FLUX :
 * 1. GET /scan/events/ (serveur à jour : événements publiés ou non, avec la clé).
 *    - 200 : on note que le serveur est en 1.2 (localStorage "serveurScanV12").
 *    - 404 : ancien serveur. On lit GET /api/events?only_futur=true (v1 publique).
 *    - 403 : clé refusée, on propose de refaire l'appairage.
 *    - autre : bandeau d'erreur avec « Réessayer ».
 * 2. Les clés publiques de tous les événements reçus sont enregistrées (db.js) :
 *    elles servent à vérifier les billets hors ligne.
 * 3. Le portier touche un événement : on garde son uuid, son nom et sa date,
 *    puis on ouvre scanner.html.
 * / Load events (new route, old route as fallback), save keys, pick one.
 *
 * DÉPENDANCES : decisions.js, index.js, api.js, db.js.
 */

let lesEvenementsSontAffiches = false;

document.addEventListener("deviceready", function () {
  const champDeRecherche = document.getElementById("search");
  champDeRecherche.value = "";
  champDeRecherche.addEventListener("input", function () {
    filtrerLesEvenements(champDeRecherche.value || "");
  });
  document.getElementById("formulaire-recherche-evenement").addEventListener("submit", function (evenement) {
    evenement.preventDefault();
  });

  chargerLesEvenements();
});

/**
 * Affiche le bandeau d'erreur du chargement, avec « Réessayer ».
 * / Shows the loading error banner, with "Retry".
 */
function afficherLaPanneDeChargementDesEvenements() {
  poserUnBandeau("bandeau-evenements", fabriquerUnBandeau({
    type: "erreur",
    titre: "Impossible de charger les événements",
    texte: "Vérifiez le réseau, puis réessayez.",
    action: {
      texte: "Réessayer",
      icone: "synchro",
      testid: "events-btn-reessayer",
      quandOnClique: chargerLesEvenements,
    },
  }));
}

/**
 * Affiche ou cache le texte « aucun événement ».
 * / Shows or hides the "no event" text.
 *
 * @param {string} texte - vide pour cacher
 */
function afficherLaListeDesEvenementsVide(texte) {
  const zone = document.getElementById("evenements-vide");
  zone.textContent = texte;
  zone.hidden = texte === "";
}

/**
 * Charge la liste des événements, depuis la nouvelle route ou l'ancienne.
 * / Loads the event list, from the new route or the old one.
 */
async function chargerLesEvenements() {
  lesEvenementsSontAffiches = false;
  poserUnBandeau("bandeau-evenements", null);
  afficherLaListeDesEvenementsVide("");
  const apiBaseUrl = localStorage.getItem("apiBaseUrl");
  if (!apiBaseUrl) {
    afficherLaListeDesEvenementsVide(phraseDuCode("app_not_paired"));
    return;
  }

  const liste = document.getElementById("events-list");
  liste.setAttribute("aria-busy", "true");

  const reponseNouvelleRoute = await envoyerUneRequete(
    "get", apiBaseUrl + "/scan/events/", null, true
  );

  let evenements = null;

  if (reponseNouvelleRoute.statutHttp === 200 && reponseNouvelleRoute.donnees !== null) {
    localStorage.setItem("serveurScanV12", apiBaseUrl);
    evenements = normaliserLesEvenements(reponseNouvelleRoute.donnees, true);
  } else if (reponseNouvelleRoute.statutHttp === 403) {
    liste.setAttribute("aria-busy", "false");
    poserUnBandeau("bandeau-evenements", fabriquerLeMessageCleRefusee("events"));
    return;
  } else if (reponseNouvelleRoute.statutHttp === 404) {
    // Ancien serveur : la route /scan/events/ n'existe pas.
    // / Old server: /scan/events/ does not exist.
    localStorage.removeItem("serveurScanV12");
    const reponseAncienneRoute = await envoyerUneRequete(
      "get", apiBaseUrl + "/api/events?only_futur=true", null, false
    );
    if (reponseAncienneRoute.statutHttp === 200 && reponseAncienneRoute.donnees !== null) {
      evenements = normaliserLesEvenements(reponseAncienneRoute.donnees, false);
    }
  }
  liste.setAttribute("aria-busy", "false");

  if (evenements === null) {
    afficherLaPanneDeChargementDesEvenements();
    return;
  }

  // Les clés publiques servent au mode hors ligne. Une erreur ici ne doit pas
  // empêcher d'afficher la liste.
  // / Public keys feed the offline mode; a failure must not hide the list.
  try {
    await enregistrerLesClesPubliques(evenements);
  } catch (erreurDeLaBaseLocale) {
    console.error("Clés publiques non enregistrées :", erreurDeLaBaseLocale);
  }

  // Les données brutes gardent le champ "published" (route 1.2 seulement).
  // / Raw data keeps "published" (1.2 route only).
  const evenementsPublies = {};
  if (reponseNouvelleRoute.statutHttp === 200 && Array.isArray(reponseNouvelleRoute.donnees.results)) {
    for (const evenementBrut of reponseNouvelleRoute.donnees.results) {
      evenementsPublies[evenementBrut.uuid] = evenementBrut.published !== false;
    }
  }
  afficherLesEvenements(evenements, evenementsPublies);
}

/**
 * Écrit la date d'un événement : « Samedi 12 décembre · 21:00 ».
 * / Writes an event date.
 *
 * @param {HTMLElement} zone
 * @param {string|null} dateIso
 */
function ecrireLaDateDeLEvenement(zone, dateIso) {
  const date = lireUneDate(dateIso);
  if (!date) {
    return;
  }
  const jour = formaterLeJourLong(date);
  zone.appendChild(document.createTextNode(jour.charAt(0).toUpperCase() + jour.slice(1) + " · "));
  zone.appendChild(fabriquerUneHeure(date));
}

/**
 * Fabrique un badge d'événement (« En cours de scan », « Non publié »).
 * / Builds an event badge.
 *
 * @param {string} classeDuBadge
 * @param {string} texte
 * @param {string|null} icone
 * @returns {HTMLElement}
 */
function fabriquerUnBadgeDEvenement(classeDuBadge, texte, icone) {
  const badge = document.createElement("span");
  badge.className = "badge " + classeDuBadge;
  if (icone) {
    badge.appendChild(fabriquerUneIcone(icone, true));
  }
  badge.appendChild(document.createTextNode(texte));
  return badge;
}

/**
 * Affiche un bouton par événement.
 * / Shows one button per event.
 *
 * @param {Array<{uuid: string, name: string, datetime: string|null}>} evenements
 * @param {Object<string, boolean>} evenementsPublies - uuid → publié (route 1.2)
 */
function afficherLesEvenements(evenements, evenementsPublies) {
  const liste = document.getElementById("events-list");
  liste.textContent = "";

  if (evenements.length === 0) {
    afficherLaListeDesEvenementsVide("Aucun événement à scanner pour l'instant.");
    return;
  }

  const uuidDeLEvenementChoisi = localStorage.getItem("selectedEventUuid");

  for (const evenement of evenements) {
    const ligne = document.createElement("li");

    const bouton = document.createElement("button");
    bouton.type = "button";
    bouton.className = "evenement";
    bouton.setAttribute("data-testid", "evenement-" + evenement.uuid);
    bouton.setAttribute("data-uuid", evenement.uuid);

    const textes = document.createElement("span");
    textes.className = "evenement__textes";
    const nom = document.createElement("span");
    nom.className = "evenement__nom";
    nom.textContent = evenement.name;
    textes.appendChild(nom);
    const date = document.createElement("span");
    date.className = "evenement__date";
    ecrireLaDateDeLEvenement(date, evenement.datetime);
    textes.appendChild(date);

    const badges = document.createElement("span");
    badges.className = "evenement__badges";
    if (evenement.uuid === uuidDeLEvenementChoisi) {
      bouton.classList.add("evenement--choisi");
      bouton.setAttribute("aria-current", "true");
      badges.appendChild(fabriquerUnBadgeDEvenement("badge--choisi", "En cours de scan", "scan"));
    }
    if (evenementsPublies[evenement.uuid] === false) {
      badges.appendChild(fabriquerUnBadgeDEvenement("badge--neutre", "Non publié", null));
    }
    if (badges.childNodes.length > 0) {
      textes.appendChild(badges);
    }
    bouton.appendChild(textes);

    const chevron = fabriquerUneIcone("chevron");
    chevron.classList.add("evenement__chevron");
    bouton.appendChild(chevron);

    bouton.addEventListener("click", function () {
      localStorage.setItem("selectedEventUuid", evenement.uuid);
      localStorage.setItem("selectedEventName", evenement.name);
      localStorage.setItem("selectedEventDatetime", evenement.datetime || "");
      window.location.href = "scanner.html";
    });

    ligne.appendChild(bouton);
    liste.appendChild(ligne);
  }
  lesEvenementsSontAffiches = true;
  filtrerLesEvenements(document.getElementById("search").value || "");

  // Court statut pour le lecteur d'écran, à la place d'annoncer toute la liste.
  // / Short status for screen readers instead of announcing the whole list.
  let statut = evenements.length + " événements à scanner";
  if (evenements.length === 1) {
    statut = "1 événement à scanner";
  }
  document.getElementById("statut-evenements").textContent = statut;
}

/**
 * Cache les événements dont le nom ne contient pas le texte cherché.
 * La recherche ignore les majuscules et les accents.
 * / Hides events whose name does not contain the searched text (case and accents ignored).
 *
 * @param {string} texteCherche
 */
function filtrerLesEvenements(texteCherche) {
  if (!lesEvenementsSontAffiches) {
    return;
  }
  const texteSimplifie = texteCherche
    .toLowerCase()
    .trim()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "");

  const lignes = document.getElementById("events-list").querySelectorAll("li");
  for (const ligne of lignes) {
    const zoneDuNom = ligne.querySelector(".evenement__nom");
    if (!zoneDuNom) {
      continue;
    }
    const nomSimplifie = zoneDuNom.textContent
      .toLowerCase()
      .normalize("NFD")
      .replace(/[̀-ͯ]/g, "");
    ligne.hidden = !(texteSimplifie === "" || nomSimplifie.includes(texteSimplifie));
  }
}
