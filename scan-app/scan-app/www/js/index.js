/**
 * CODE COMMUN À TOUTES LES PAGES : en-tête, icônes, bandeaux, dates
 * / Code shared by every page: header, icons, banners, dates
 *
 * LOCALISATION : scan-app/scan-app/www/js/index.js
 *
 * Au démarrage de chaque page (événement "deviceready" de Cordova) :
 * - remplit l'en-tête : nom du lieu (#nom-lieu), événement choisi (#entete-evenement),
 *   pastille réseau (#network-status) mise à jour quand le réseau change ;
 * - masque l'écran de démarrage Android.
 * Les classes viennent du thème css/theme-tibillet.css (TECH_DOC/SESSIONS/SCAN_APP/
 * DESIGN-V1.2.md, section 10). Rien n'est écrit en HTML : tout passe par
 * createElement et textContent.
 * / Fills the header on each page; shared builders for icons, banners and dates.
 *
 * Hors téléphone (navigateur de développement), Cordova n'existe pas et
 * "deviceready" n'arrive jamais : on l'envoie nous-mêmes, une seule fois.
 * Sur le téléphone, window.cordova existe : rien n'est envoyé en double.
 * / In a dev browser (no Cordova) we fire "deviceready" ourselves, once.
 */

/**
 * Détecte si la WebView sait espacer les éléments d'une flexbox avec « gap ».
 * / Detects whether the WebView supports "gap" in flexbox.
 *
 * Chromium sait le faire depuis la version 84. Une WebView plus ancienne (vieux
 * terminal Sunmi) ignore « gap » : les boutons et les icônes se collent. Dans ce
 * cas, on pose la classe sans-gap-flex sur <html>, et le thème espace les éléments
 * avec des marges (css/theme-tibillet.css, section « repli sans gap »).
 * Le test se fait tout de suite, avant le premier affichage des pages.
 * / Chromium < 84 ignores flex gap: add html.sans-gap-flex so the theme uses margins.
 */
function detecterLeGapDesFlexbox() {
  const essai = document.createElement("div");
  essai.style.display = "flex";
  essai.style.flexDirection = "column";
  essai.style.rowGap = "1px";
  essai.style.position = "absolute";
  essai.style.visibility = "hidden";
  essai.appendChild(document.createElement("div"));
  essai.appendChild(document.createElement("div"));
  document.documentElement.appendChild(essai);
  const leGapMarche = essai.scrollHeight === 1;
  document.documentElement.removeChild(essai);
  if (!leGapMarche) {
    document.documentElement.classList.add("sans-gap-flex");
  }
}
detecterLeGapDesFlexbox();

document.addEventListener("deviceready", function () {
  remplirLEntete();
  mettreAJourLEtatDuReseau();
  window.addEventListener("online", mettreAJourLEtatDuReseau);
  window.addEventListener("offline", mettreAJourLEtatDuReseau);

  if (navigator.splashscreen) {
    navigator.splashscreen.hide();
  }
});

// ---------------------------------------------------------------------------
// Icônes et dates
// / Icons and dates
// ---------------------------------------------------------------------------

/**
 * Fabrique une icône du thème (un masque SVG de img/icones/, couleur du texte).
 * L'icône est décorative : le texte à côté porte le sens.
 * / Builds a theme icon; decorative, the text next to it carries the meaning.
 *
 * @param {string} nomDeLIcone - ex. "valide", "refuse", "lieu" (voir DESIGN-V1.2.md §6)
 * @param {boolean} [petite] - 18 px au lieu de 24 px
 * @returns {HTMLElement}
 */
function fabriquerUneIcone(nomDeLIcone, petite) {
  const icone = document.createElement("span");
  icone.className = "icone icone--" + nomDeLIcone;
  if (petite) {
    icone.classList.add("icone--petite");
  }
  icone.setAttribute("aria-hidden", "true");
  return icone;
}

/**
 * Fabrique « 21:42 » en police des chiffres (classe .heure).
 * / Builds "21:42" with the digits font.
 *
 * @param {Date} date
 * @returns {HTMLElement}
 */
function fabriquerUneHeure(date) {
  const heure = document.createElement("span");
  heure.className = "heure";
  heure.textContent = date.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  return heure;
}

/**
 * Lit une date ISO. Renvoie null si elle est absente ou illisible.
 * / Reads an ISO date; null when missing or unreadable.
 *
 * @param {string|null} dateIso
 * @returns {Date|null}
 */
function lireUneDate(dateIso) {
  if (!dateIso) {
    return null;
  }
  const date = new Date(dateIso);
  if (isNaN(date.getTime())) {
    return null;
  }
  return date;
}

/**
 * Écrit le jour en court : « sam. 12 déc. », avec l'année si ce n'est pas l'année en cours.
 * / Short day: "sam. 12 déc.", with the year when it is not the current year.
 *
 * @param {Date} date
 * @returns {string}
 */
function formaterLeJourCourt(date) {
  const options = { weekday: "short", day: "numeric", month: "short" };
  if (date.getFullYear() !== new Date().getFullYear()) {
    options.year = "numeric";
  }
  return date.toLocaleDateString("fr-FR", options);
}

/**
 * Écrit le jour en long : « samedi 12 décembre », avec l'année si ce n'est pas l'année
 * en cours (« mardi 31 octobre 2028 »).
 * / Long day, with the year when it is not the current year.
 *
 * @param {Date} date
 * @returns {string}
 */
function formaterLeJourLong(date) {
  const options = { weekday: "long", day: "numeric", month: "long" };
  if (date.getFullYear() !== new Date().getFullYear()) {
    options.year = "numeric";
  }
  return date.toLocaleDateString("fr-FR", options);
}

// ---------------------------------------------------------------------------
// En-tête : lieu, événement, réseau
// / Header: venue, event, network
// ---------------------------------------------------------------------------

/**
 * Remplit l'en-tête avec le nom du lieu et l'événement choisi.
 * / Fills the header with the venue name and the chosen event.
 *
 * L'événement s'écrit « Nom · sam. 12 déc. · 21:00 » (nom et date gardés par
 * events.js au moment du choix).
 * / The event reads "Name · short day · time".
 */
function remplirLEntete() {
  const zoneDuNomDuLieu = document.getElementById("nom-lieu");
  const nomDuLieu = localStorage.getItem("tenantName");
  if (zoneDuNomDuLieu && nomDuLieu) {
    zoneDuNomDuLieu.textContent = nomDuLieu;
  }

  const zoneDeLEvenement = document.getElementById("entete-evenement");
  if (!zoneDeLEvenement) {
    return;
  }
  const nomDeLEvenement = localStorage.getItem("selectedEventName");
  if (!nomDeLEvenement) {
    zoneDeLEvenement.textContent = "";
    zoneDeLEvenement.hidden = true;
    return;
  }
  zoneDeLEvenement.textContent = nomDeLEvenement;
  const dateDeLEvenement = lireUneDate(localStorage.getItem("selectedEventDatetime"));
  if (dateDeLEvenement) {
    zoneDeLEvenement.appendChild(
      document.createTextNode(" · " + formaterLeJourCourt(dateDeLEvenement) + " · ")
    );
    zoneDeLEvenement.appendChild(fabriquerUneHeure(dateDeLEvenement));
  }
  zoneDeLEvenement.hidden = false;
}

/**
 * Affiche la pastille « En ligne » ou « Hors ligne ».
 * / Shows the "online" or "offline" pill.
 *
 * navigator.onLine dit seulement si le téléphone a un réseau. Un wifi sans
 * internet compte « en ligne » : le scan, lui, bascule en vérification locale
 * quand le serveur ne répond pas (scanner.js).
 * La pastille porte toujours une icône ET un mot : la couleur n'est jamais seule.
 * / navigator.onLine only tells whether a network exists; icon and word, never colour alone.
 */
function mettreAJourLEtatDuReseau() {
  const pastille = document.getElementById("network-status");
  if (!pastille) {
    return;
  }
  pastille.textContent = "";
  if (navigator.onLine) {
    pastille.className = "reseau reseau--en-ligne";
    pastille.appendChild(fabriquerUneIcone("en-ligne", true));
    pastille.appendChild(document.createTextNode("En ligne"));
  } else {
    pastille.className = "reseau reseau--hors-ligne";
    pastille.appendChild(fabriquerUneIcone("hors-ligne", true));
    pastille.appendChild(document.createTextNode("Hors ligne"));
  }
}

// ---------------------------------------------------------------------------
// Bandeaux (remplacent les alert())
// / Banners (instead of alert())
// ---------------------------------------------------------------------------

/**
 * Fabrique un bandeau de message.
 * / Builds a message banner.
 *
 * Types : "erreur", "alerte", "succes", "info". Une erreur ou une alerte porte
 * role="alert" (lue tout de suite), le reste role="status".
 * Un bandeau ne disparaît jamais tout seul : on le ferme, ou un autre le remplace.
 * / Error and warning use role="alert", others role="status"; never auto-hidden.
 *
 * @param {Object} options
 * @param {string} options.type - "erreur" | "alerte" | "succes" | "info"
 * @param {string} options.titre
 * @param {string} [options.texte]
 * @param {boolean} [options.fermable] - ajoute le bouton « Fermer le message »
 * @param {{texte: string, icone: string, testid: string, quandOnClique: Function}} [options.action]
 * @param {string} [options.testid] - data-testid du bandeau (défaut : "bandeau")
 * @returns {HTMLElement}
 */
function fabriquerUnBandeau(options) {
  const iconeParType = { erreur: "refuse", alerte: "consigne", succes: "valide", info: "info" };

  const bandeau = document.createElement("div");
  bandeau.className = "bandeau bandeau--" + options.type;
  const estUrgent = options.type === "erreur" || options.type === "alerte";
  bandeau.setAttribute("role", estUrgent ? "alert" : "status");
  bandeau.setAttribute("data-testid", options.testid || "bandeau");

  const icone = fabriquerUneIcone(iconeParType[options.type] || "info");
  icone.classList.add("bandeau__icone");
  bandeau.appendChild(icone);

  const corps = document.createElement("div");
  corps.className = "bandeau__corps";
  const titre = document.createElement("p");
  titre.className = "bandeau__titre";
  titre.setAttribute("data-testid", "bandeau-titre");
  titre.textContent = options.titre;
  corps.appendChild(titre);
  if (options.texte) {
    const texte = document.createElement("p");
    texte.className = "bandeau__texte";
    texte.setAttribute("data-testid", "bandeau-texte");
    texte.textContent = options.texte;
    corps.appendChild(texte);
  }
  if (options.action) {
    const boutonDAction = document.createElement("button");
    boutonDAction.type = "button";
    boutonDAction.className = "bandeau__action bouton bouton--secondaire bouton--compact";
    boutonDAction.setAttribute("data-testid", options.action.testid);
    if (options.action.icone) {
      boutonDAction.appendChild(fabriquerUneIcone(options.action.icone));
    }
    boutonDAction.appendChild(document.createTextNode(options.action.texte));
    boutonDAction.addEventListener("click", function (evenementDeClic) {
      // Le bandeau peut être posé sur l'écran de retour du scan : le clic ne doit
      // pas aussi fermer cet écran.
      // / The banner may sit on the scan feedback screen: don't close it too.
      evenementDeClic.stopPropagation();
      options.action.quandOnClique(boutonDAction);
    });
    corps.appendChild(boutonDAction);
  }
  bandeau.appendChild(corps);

  if (options.fermable) {
    const boutonFermer = document.createElement("button");
    boutonFermer.type = "button";
    boutonFermer.className = "bandeau__fermer bouton-icone";
    boutonFermer.setAttribute("aria-label", "Fermer le message");
    boutonFermer.setAttribute("data-testid", "bandeau-fermer");
    boutonFermer.appendChild(fabriquerUneIcone("fermer"));
    boutonFermer.addEventListener("click", function () {
      bandeau.remove();
    });
    bandeau.appendChild(boutonFermer);
  }
  return bandeau;
}

/**
 * Pose un bandeau dans une zone, à la place du précédent.
 * / Puts a banner in a zone, replacing the previous one.
 *
 * @param {string} idDeLaZone - ex. "bandeau-liste"
 * @param {HTMLElement|null} bandeau - null pour vider la zone
 */
function poserUnBandeau(idDeLaZone, bandeau) {
  const zone = document.getElementById(idDeLaZone);
  if (!zone) {
    return;
  }
  zone.textContent = "";
  if (bandeau) {
    zone.appendChild(bandeau);
    zone.hidden = false;
  } else {
    zone.hidden = true;
  }
}

if (!window.cordova) {
  document.addEventListener("DOMContentLoaded", function () {
    console.log("Pas de Cordova : navigateur de développement.");
    document.dispatchEvent(new Event("deviceready"));
  });
}
