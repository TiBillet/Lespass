/**
 * LISTE DES BILLETS DE L'ÉVÉNEMENT CHOISI — recherche et validation à la main
 * / Ticket list of the chosen event — search and manual validation
 *
 * LOCALISATION : scan-app/scan-app/www/js/list.js
 * Page : list.html (maquette 09, classes du thème : DESIGN-V1.2.md §10)
 *
 * FLUX :
 * - Chargement : POST /scan/list_tickets/ (pages de 40, « Afficher plus de billets »).
 * - Recherche : POST /scan/search_ticket/, 300 ms après la dernière touche.
 * - Chaque requête de liste ou de recherche reçoit un numéro : seule la réponse de la
 *   DERNIÈRE requête est affichée (les réponses peuvent arriver dans le désordre).
 * - Chaque billet porte un badge d'état (champ "state" de l'API) : non scanné,
 *   scanné à HH:MM, annulé, non payé, ou « en attente d'envoi » (accepté hors ligne).
 *   Seul un billet non scanné a le bouton « Valider ».
 * - « Valider » ouvre une confirmation dans la ligne (« Faire entrer X ? »).
 *   « Oui, valider » : POST /scan/validate_ticket/ (serveur 1.2), sinon
 *   POST /scan/ticket/ avec le QR du billet. Seule la ligne est mise à jour.
 * - Les messages passent par un bandeau (jamais alert()). Une panne affiche un bandeau
 *   d'erreur avec « Réessayer », jamais « Aucun billet ».
 * Toutes les données du serveur sont écrites avec textContent, jamais en HTML :
 * le nom et les réponses du formulaire sont saisis par l'acheteur.
 * / Server data is written with textContent only: buyers type names and form answers.
 *
 * DÉPENDANCES : decisions.js, index.js, api.js, db.js, synchro.js, compteur.js.
 */

const NOMBRE_DE_BILLETS_PAR_PAGE = 40;
const DELAI_APRES_LA_DERNIERE_TOUCHE_EN_MILLISECONDES = 300;
const NOMBRE_MINIMUM_DE_CARACTERES_POUR_CHERCHER = 2;

// État de la liste / List state
let numeroDeLaPageAffichee = 1;
let numeroDeLaDerniereRequeteDeListe = 0;
let minuterieDeLaRecherche = null;

// Billets affichés, par uuid : « Afficher plus » ne remet pas un billet déjà affiché
// (la liste a pu bouger entre deux pages).
// / Displayed tickets by uuid: "load more" never shows a ticket twice.
let billetsAffichesParUuid = {};

// Uuid des billets acceptés hors ligne et pas encore envoyés.
// / Uuids of tickets accepted offline and not sent yet.
let uuidsDesBilletsEnAttente = [];

document.addEventListener("deviceready", function () {
  const champDeRecherche = document.getElementById("search");
  champDeRecherche.value = "";

  champDeRecherche.addEventListener("input", function () {
    clearTimeout(minuterieDeLaRecherche);
    const texteTape = (champDeRecherche.value || "").trim();
    const texteTropCourt =
      texteTape !== "" && texteTape.length < NOMBRE_MINIMUM_DE_CARACTERES_POUR_CHERCHER;
    if (texteTropCourt) {
      return;
    }
    minuterieDeLaRecherche = setTimeout(function () {
      chargerLaListeOuLaRecherche();
    }, DELAI_APRES_LA_DERNIERE_TOUCHE_EN_MILLISECONDES);
  });

  // La touche « Rechercher » du clavier ne recharge pas la page.
  // / The keyboard "search" key does not reload the page.
  document.getElementById("formulaire-recherche").addEventListener("submit", function (evenement) {
    evenement.preventDefault();
    clearTimeout(minuterieDeLaRecherche);
    chargerLaListeOuLaRecherche();
  });

  document.getElementById("load-more").addEventListener("click", function () {
    chargerUnePageDeLaListe(numeroDeLaPageAffichee + 1, true);
  });

  demarrerLeCompteur();
  window.addEventListener("online", rafraichirLeCompteur);
  chargerLaListeOuLaRecherche();
});

/**
 * Charge la liste complète (champ vide) ou la recherche (texte tapé).
 * / Loads the full list (empty field) or the search (typed text).
 */
function chargerLaListeOuLaRecherche() {
  const texteCherche = (document.getElementById("search").value || "").trim();
  if (texteCherche === "") {
    chargerUnePageDeLaListe(1, false);
  } else {
    chercherDesBillets(texteCherche);
  }
}

// ---------------------------------------------------------------------------
// Messages
// / Messages
// ---------------------------------------------------------------------------

/**
 * Affiche le bandeau d'erreur d'une panne de chargement, avec « Réessayer ».
 * / Shows the loading failure banner, with "Retry".
 *
 * @param {number} statutHttp
 */
function afficherLaPanneDeChargement(statutHttp) {
  if (statutHttp === 403) {
    poserUnBandeau("bandeau-liste", fabriquerLeMessageCleRefusee("list"));
    return;
  }
  poserUnBandeau("bandeau-liste", fabriquerUnBandeau({
    type: "erreur",
    titre: "Impossible de charger les billets",
    texte: "Vérifiez le réseau, puis réessayez.",
    action: {
      texte: "Réessayer",
      icone: "synchro",
      testid: "billets-reessayer",
      quandOnClique: function () {
        poserUnBandeau("bandeau-liste", null);
        chargerLaListeOuLaRecherche();
      },
    },
  }));
}

/**
 * Affiche ou cache le texte « aucun billet ».
 * / Shows or hides the "no ticket" text.
 *
 * @param {string} texte - vide pour cacher
 */
function afficherLaListeVide(texte) {
  const zoneListeVide = document.getElementById("liste-vide");
  zoneListeVide.textContent = texte;
  zoneListeVide.hidden = texte === "";
}

// ---------------------------------------------------------------------------
// Chargement
// / Loading
// ---------------------------------------------------------------------------

/**
 * Relit la liste des billets acceptés hors ligne et pas encore envoyés.
 * / Reads again the offline tickets not sent yet.
 */
async function lireLesBilletsEnAttente() {
  try {
    const billetsHorsLigne = await lireLesBilletsHorsLigne();
    const uuids = [];
    for (const billet of billetsHorsLigne) {
      if (billet.etat === "en_attente") {
        uuids.push(billet.uuid);
      }
    }
    uuidsDesBilletsEnAttente = uuids;
  } catch (erreurDeLaBaseLocale) {
    console.error("Billets en attente illisibles :", erreurDeLaBaseLocale);
  }
}

/**
 * Charge une page de la liste (POST /scan/list_tickets/).
 * / Loads one page of the list.
 *
 * @param {number} numeroDePage
 * @param {boolean} ajouterALaSuite - true pour « Afficher plus de billets »
 */
async function chargerUnePageDeLaListe(numeroDePage, ajouterALaSuite) {
  const configuration = lireLaConfigurationDeLAppareil();
  if (!configuration.eventUuid) {
    afficherLaListeVide(phraseDuCode("app_no_event_selected"));
    return;
  }

  numeroDeLaDerniereRequeteDeListe = numeroDeLaDerniereRequeteDeListe + 1;
  const numeroDeCetteRequete = numeroDeLaDerniereRequeteDeListe;
  marquerLeChargement(true);

  const reponse = await envoyerUneRequete(
    "post",
    configuration.apiBaseUrl + "/scan/list_tickets/",
    {
      event_uuid: configuration.eventUuid,
      page: numeroDePage,
      page_size: NOMBRE_DE_BILLETS_PAR_PAGE,
      order_by: "reservation__datetime",
      order_dir: "desc",
    },
    true
  );
  await lireLesBilletsEnAttente();

  // Une requête plus récente (recherche, autre page) a été lancée : on oublie celle-ci.
  // / A newer request was started: forget this one.
  if (numeroDeCetteRequete !== numeroDeLaDerniereRequeteDeListe) {
    return;
  }
  marquerLeChargement(false);

  const donnees = reponse.donnees;
  const reponseLisible =
    reponse.statutHttp === 200 && donnees !== null && typeof donnees === "object" &&
    Array.isArray(donnees.results);
  if (!reponseLisible) {
    afficherLaPanneDeChargement(reponse.statutHttp);
    return;
  }
  poserUnBandeau("bandeau-liste", null);

  numeroDeLaPageAffichee = Number(donnees.page) || numeroDePage;
  const nombreDePages = Number(donnees.total_pages) || 1;
  afficherLesBillets(donnees.results, ajouterALaSuite);
  document.getElementById("load-more").hidden = numeroDeLaPageAffichee >= nombreDePages;

  if (!ajouterALaSuite && donnees.results.length === 0) {
    afficherLaListeVide("Aucun billet pour cet événement.");
  }
}

/**
 * Cherche des billets (POST /scan/search_ticket/).
 * / Searches tickets.
 *
 * @param {string} texteCherche
 */
async function chercherDesBillets(texteCherche) {
  const configuration = lireLaConfigurationDeLAppareil();
  if (!configuration.eventUuid) {
    afficherLaListeVide(phraseDuCode("app_no_event_selected"));
    return;
  }

  numeroDeLaDerniereRequeteDeListe = numeroDeLaDerniereRequeteDeListe + 1;
  const numeroDeCetteRequete = numeroDeLaDerniereRequeteDeListe;
  marquerLeChargement(true);

  const reponse = await envoyerUneRequete(
    "post",
    configuration.apiBaseUrl + "/scan/search_ticket/",
    { search: texteCherche, event_uuid: configuration.eventUuid },
    true
  );
  await lireLesBilletsEnAttente();

  if (numeroDeCetteRequete !== numeroDeLaDerniereRequeteDeListe) {
    return;
  }
  marquerLeChargement(false);

  const donnees = reponse.donnees;
  const reponseLisible =
    reponse.statutHttp === 200 && donnees !== null && typeof donnees === "object" &&
    Array.isArray(donnees.results);
  if (!reponseLisible) {
    afficherLaPanneDeChargement(reponse.statutHttp);
    return;
  }
  poserUnBandeau("bandeau-liste", null);
  document.getElementById("load-more").hidden = true;
  afficherLesBillets(donnees.results, false);
  if (donnees.results.length === 0) {
    afficherLaListeVide("Aucun billet ne correspond à « " + texteCherche + " ».");
  }
}

/**
 * Montre que la liste se charge : le bouton « Afficher plus » tourne et attend.
 * / Shows the list is loading.
 *
 * @param {boolean} chargementEnCours
 */
function marquerLeChargement(chargementEnCours) {
  const boutonAfficherPlus = document.getElementById("load-more");
  boutonAfficherPlus.disabled = chargementEnCours;
  if (chargementEnCours) {
    boutonAfficherPlus.setAttribute("aria-busy", "true");
  } else {
    boutonAfficherPlus.removeAttribute("aria-busy");
  }
  document.getElementById("reservation-list").setAttribute("aria-busy", chargementEnCours ? "true" : "false");
}

// ---------------------------------------------------------------------------
// Lignes de la liste
// / List rows
// ---------------------------------------------------------------------------

/**
 * Affiche des billets dans la liste.
 * / Shows tickets in the list.
 *
 * @param {Array<Object>} billets - blocs « billet » du serveur
 * @param {boolean} ajouterALaSuite
 */
function afficherLesBillets(billets, ajouterALaSuite) {
  const liste = document.getElementById("reservation-list");
  if (!ajouterALaSuite) {
    liste.textContent = "";
    billetsAffichesParUuid = {};
  }
  afficherLaListeVide("");
  for (const billet of billets) {
    if (!billet || !billet.uuid) {
      continue;
    }
    const dejaAffiche = billetsAffichesParUuid[billet.uuid] !== undefined;
    if (dejaAffiche) {
      continue;
    }
    billetsAffichesParUuid[billet.uuid] = billet;
    liste.appendChild(fabriquerLaLigneDuBillet(billet));
  }

  // Court statut pour le lecteur d'écran, à la place d'annoncer toute la liste.
  // / Short status for screen readers instead of announcing the whole list.
  const nombreDeBilletsAffiches = Object.keys(billetsAffichesParUuid).length;
  let statut = nombreDeBilletsAffiches + " billets affichés";
  if (nombreDeBilletsAffiches === 1) {
    statut = "1 billet affiché";
  }
  document.getElementById("statut-liste").textContent = statut;
}

/**
 * Nom à afficher d'un billet : prénom et nom, sinon l'e-mail.
 * / Display name of a ticket.
 *
 * @param {Object} billet
 * @returns {string}
 */
function nomDuBillet(billet) {
  const nomComplet = ((billet.first_name || "") + " " + (billet.last_name || "")).trim();
  if (nomComplet) {
    return nomComplet;
  }
  return billet.email || "(Nom inconnu)";
}

/**
 * Fabrique le badge d'état d'un billet.
 * / Builds a ticket's state badge.
 *
 * @param {Object} billet
 * @param {string} etat - not_scanned, scanned, canceled, not_valid ou en_attente
 * @returns {HTMLElement}
 */
function fabriquerLeBadgeDEtat(billet, etat) {
  const badge = document.createElement("span");
  badge.setAttribute("data-testid", "billet-" + billet.uuid + "-etat");

  if (etat === "scanned") {
    badge.className = "badge badge--scanne";
    badge.appendChild(fabriquerUneIcone("valide", true));
    const dateDuScan = lireUneDate(billet.scanned_at);
    if (dateDuScan) {
      badge.appendChild(document.createTextNode("Scanné à "));
      badge.appendChild(fabriquerUneHeure(dateDuScan));
    } else {
      badge.appendChild(document.createTextNode("Scanné"));
    }
  } else if (etat === "canceled") {
    badge.className = "badge badge--annule";
    badge.appendChild(fabriquerUneIcone("refuse", true));
    badge.appendChild(document.createTextNode("Annulé"));
  } else if (etat === "not_valid") {
    badge.className = "badge badge--non-paye";
    badge.appendChild(fabriquerUneIcone("attente", true));
    badge.appendChild(document.createTextNode("Non payé"));
  } else if (etat === "en_attente") {
    badge.className = "badge badge--en-attente";
    badge.appendChild(fabriquerUneIcone("attente", true));
    badge.appendChild(document.createTextNode("En attente d'envoi"));
  } else {
    badge.className = "badge badge--non-scanne";
    badge.appendChild(fabriquerUneIcone("non-scanne", true));
    badge.appendChild(document.createTextNode("Non scanné"));
  }
  return badge;
}

/**
 * Fabrique les textes d'un billet : nom, tarif, e-mail, numéro, formulaire.
 * / Builds a ticket's texts: name, price, email, number, form answers.
 *
 * @param {Object} billet
 * @returns {HTMLElement}
 */
function fabriquerLesTextesDuBillet(billet) {
  const textes = document.createElement("div");
  textes.className = "billet__textes";

  const nom = document.createElement("p");
  nom.className = "billet__nom";
  nom.textContent = nomDuBillet(billet);
  textes.appendChild(nom);

  const morceauxDuDetail = [];
  if (billet.price) {
    morceauxDuDetail.push(String(billet.price));
  }
  if (billet.email) {
    morceauxDuDetail.push(String(billet.email));
  }
  if (billet.number) {
    morceauxDuDetail.push("N° " + billet.number);
  }
  if (morceauxDuDetail.length > 0) {
    const detail = document.createElement("p");
    detail.className = "billet__detail";
    detail.textContent = morceauxDuDetail.join(" · ");
    textes.appendChild(detail);
  }

  // Réponses du formulaire de réservation : liste [{label, value}], objet ou texte.
  // / Booking form answers: list, object or text.
  const reponsesDuFormulaire = [];
  const formulaire = billet.custom_form;
  if (Array.isArray(formulaire)) {
    for (const champ of formulaire) {
      if (champ && champ.value) {
        reponsesDuFormulaire.push(String(champ.label || champ.slug || "") + " : " + String(champ.value));
      }
    }
  } else if (formulaire && typeof formulaire === "object") {
    for (const cle of Object.keys(formulaire)) {
      reponsesDuFormulaire.push(cle + " : " + String(formulaire[cle]));
    }
  } else if (typeof formulaire === "string" && formulaire !== "") {
    reponsesDuFormulaire.push(formulaire);
  }
  for (const reponse of reponsesDuFormulaire) {
    const ligneDuFormulaire = document.createElement("p");
    ligneDuFormulaire.className = "billet__detail";
    ligneDuFormulaire.textContent = reponse;
    textes.appendChild(ligneDuFormulaire);
  }
  return textes;
}

/**
 * Fabrique la ligne d'un billet.
 * / Builds a ticket row.
 *
 * @param {Object} billet
 * @returns {HTMLLIElement}
 */
function fabriquerLaLigneDuBillet(billet) {
  let etat = etatDuBilletDeLaListe(billet);
  if (etat === "not_scanned" && uuidsDesBilletsEnAttente.indexOf(billet.uuid) !== -1) {
    etat = "en_attente";
  }

  const ligne = document.createElement("li");
  ligne.className = "billet";
  ligne.setAttribute("data-testid", "billet-" + billet.uuid);
  ligne.setAttribute("data-uuid", billet.uuid);
  ligne.setAttribute("data-etat", etat);
  ligne.appendChild(fabriquerLesTextesDuBillet(billet));

  const zoneDeLEtat = document.createElement("div");
  zoneDeLEtat.className = "billet__etat";
  zoneDeLEtat.appendChild(fabriquerLeBadgeDEtat(billet, etat));
  if (etat === "not_scanned") {
    const boutonValider = document.createElement("button");
    boutonValider.type = "button";
    boutonValider.className = "bouton bouton--secondaire bouton--compact";
    boutonValider.setAttribute("data-testid", "billet-" + billet.uuid + "-valider");
    boutonValider.textContent = "Valider";
    boutonValider.addEventListener("click", function () {
      ouvrirLaConfirmation(ligne, billet, zoneDeLEtat);
    });
    zoneDeLEtat.appendChild(boutonValider);
  }
  ligne.appendChild(zoneDeLEtat);
  return ligne;
}

/**
 * Retrouve la ligne affichée d'un billet, par son uuid.
 * / Finds the displayed row of a ticket, by its uuid.
 *
 * On relit la liste à chaque fois : pendant une validation, la liste a pu être
 * rechargée (recherche, « Afficher plus ») et l'ancienne ligne n'est plus à l'écran.
 * / The list may have been reloaded during a validation: look the row up again.
 *
 * @param {string} uuidDuBillet
 * @returns {HTMLLIElement|null}
 */
function trouverLaLigneDuBillet(uuidDuBillet) {
  const lignes = document.getElementById("reservation-list").children;
  for (const ligne of lignes) {
    if (ligne.getAttribute("data-uuid") === uuidDuBillet) {
      return ligne;
    }
  }
  return null;
}

/**
 * Remplace la ligne d'un billet par sa nouvelle version, puis y met le focus.
 * / Replaces a ticket row by its new version, then focuses it.
 *
 * Le focus va sur le bouton « Valider » de la nouvelle ligne s'il existe, sinon sur
 * la ligne elle-même : le clavier et le lecteur d'écran ne sont pas perdus.
 * / Focus goes to the new "Valider" button, else to the row itself.
 *
 * @param {Object} billet
 * @returns {HTMLLIElement|null} la nouvelle ligne, ou null si le billet n'est plus affiché
 */
function remplacerLaLigne(billet) {
  const ancienneLigne = trouverLaLigneDuBillet(billet.uuid);
  if (ancienneLigne === null) {
    return null;
  }
  billetsAffichesParUuid[billet.uuid] = billet;
  const nouvelleLigne = fabriquerLaLigneDuBillet(billet);
  ancienneLigne.replaceWith(nouvelleLigne);

  const boutonValider = nouvelleLigne.querySelector(".bouton--compact");
  if (boutonValider) {
    boutonValider.focus();
  } else {
    nouvelleLigne.setAttribute("tabindex", "-1");
    nouvelleLigne.focus();
  }
  return nouvelleLigne;
}

// ---------------------------------------------------------------------------
// Validation depuis la liste, avec confirmation dans la ligne (U4)
// / Validation from the list, with in-row confirmation
// ---------------------------------------------------------------------------

/**
 * Remplace le bouton « Valider » par la question « Faire entrer X ? ».
 * / Replaces "Valider" with the "Let X in?" question.
 *
 * @param {HTMLLIElement} ligne
 * @param {Object} billet
 * @param {HTMLElement} zoneDeLEtat
 */
function ouvrirLaConfirmation(ligne, billet, zoneDeLEtat) {
  const identifiantDeLaQuestion = "billet-" + billet.uuid + "-question";

  const confirmation = document.createElement("div");
  confirmation.className = "billet__confirmation";
  confirmation.setAttribute("role", "group");
  confirmation.setAttribute("aria-labelledby", identifiantDeLaQuestion);

  const question = document.createElement("p");
  question.className = "billet__question";
  question.id = identifiantDeLaQuestion;
  question.setAttribute("data-testid", identifiantDeLaQuestion);
  question.textContent = "Faire entrer " + nomDuBillet(billet) + " ?";
  confirmation.appendChild(question);

  const groupe = document.createElement("div");
  groupe.className = "groupe-boutons";
  const boutonOui = document.createElement("button");
  boutonOui.type = "button";
  boutonOui.className = "bouton bouton--principal bouton--compact";
  boutonOui.setAttribute("data-testid", "billet-" + billet.uuid + "-confirmer");
  boutonOui.textContent = "Oui, valider";
  const boutonNon = document.createElement("button");
  boutonNon.type = "button";
  boutonNon.className = "bouton bouton--secondaire bouton--compact";
  boutonNon.setAttribute("data-testid", "billet-" + billet.uuid + "-annuler");
  boutonNon.textContent = "Non";
  groupe.appendChild(boutonOui);
  groupe.appendChild(boutonNon);
  confirmation.appendChild(groupe);

  boutonNon.addEventListener("click", function () {
    remplacerLaLigne(billet);
  });
  boutonOui.addEventListener("click", function () {
    boutonOui.disabled = true;
    boutonNon.disabled = true;
    boutonOui.setAttribute("aria-busy", "true");
    validerLeBillet(billet);
  });

  ligne.classList.add("billet--confirmation");
  zoneDeLEtat.replaceWith(confirmation);
  boutonOui.focus();
}

/**
 * Envoie la validation d'un billet et met à jour sa seule ligne.
 * / Sends a ticket validation and updates its row only.
 *
 * Serveur 1.2 : POST /scan/validate_ticket/ (par uuid). Ancien serveur :
 * POST /scan/ticket/ avec le QR du billet reçu dans la liste.
 * / 1.2 server: validate_ticket by uuid. Old server: /scan/ticket/ with the QR.
 *
 * @param {Object} billet
 */
async function validerLeBillet(billet) {
  const configuration = lireLaConfigurationDeLAppareil();
  const nom = nomDuBillet(billet);

  let reponse = null;
  if (leServeurEstEnVersion12()) {
    reponse = await envoyerUneRequete(
      "post",
      configuration.apiBaseUrl + "/scan/validate_ticket/",
      { ticket_uuid: billet.uuid, event_uuid: configuration.eventUuid },
      true
    );
  } else if (billet.qrcode_data) {
    reponse = await envoyerUneRequete(
      "post",
      configuration.apiBaseUrl + "/scan/ticket/",
      { qrcode_data: billet.qrcode_data, event_uuid: configuration.eventUuid },
      true
    );
  } else {
    remplacerLaLigne(billet);
    poserUnBandeau("bandeau-liste", fabriquerUnBandeau({
      type: "erreur",
      titre: "Validation impossible",
      texte: "Le serveur n'a pas envoyé le QR de ce billet : il faut le mettre à jour.",
      fermable: true,
    }));
    return;
  }

  const resultat = classerLaReponseDuScanEnLigne(reponse.statutHttp, reponse.donnees);
  const billetRecu = resultat.billet;

  // Billet à jour : celui du serveur s'il l'a renvoyé, sinon l'ancien.
  // / Updated ticket: the server's one if sent, else the old one.
  let billetAJour = billet;
  if (billetRecu && billetRecu.uuid) {
    billetAJour = Object.assign({}, billet, billetRecu);
  }

  if (leCodeRendLeBilletVu(resultat.code)) {
    try {
      await marquerLeBilletCommeVu(billet.uuid, configuration.eventUuid);
    } catch (erreurDeLaBaseLocale) {
      console.error("Registre « déjà vu » non mis à jour :", erreurDeLaBaseLocale);
    }
  }

  if (resultat.issue === "valide" || resultat.issue === "instruction") {
    if (!billetRecu || !billetRecu.state) {
      billetAJour = Object.assign({}, billetAJour, {
        state: "scanned",
        is_scanned: true,
        scanned_at: billetAJour.scanned_at || new Date().toISOString(),
      });
    }
    remplacerLaLigne(billetAJour);
    if (resultat.issue === "instruction") {
      poserUnBandeau("bandeau-liste", fabriquerUnBandeau({
        type: "alerte",
        titre: "Billet de " + nom + " validé : à vérifier",
        texte: "Consigne : " + billetRecu.scan_instruction,
        fermable: true,
      }));
    } else {
      poserUnBandeau("bandeau-liste", fabriquerUnBandeau({
        type: "succes",
        titre: "Billet de " + nom + " validé",
        texte: "Il peut entrer.",
        fermable: true,
      }));
    }
    rafraichirLeCompteur();
    return;
  }

  if (resultat.issue === "cle_refusee") {
    remplacerLaLigne(billet);
    poserUnBandeau("bandeau-liste", fabriquerLeMessageCleRefusee("list"));
    return;
  }

  // Refus, erreur ou panne : la ligne reprend l'état connu, le bandeau dit pourquoi.
  // / Refusal, error or outage: the row shows the known state, the banner says why.
  if (resultat.issue === "refuse" && resultat.code === "ticket_already_scanned" && (!billetRecu || !billetRecu.state)) {
    billetAJour = Object.assign({}, billetAJour, { state: "scanned", is_scanned: true });
  }
  remplacerLaLigne(billetAJour);
  let texteDuRefus = phraseDuCode(resultat.code);
  if (resultat.code === "ticket_already_scanned" && billetRecu && billetRecu.scanned_by_name) {
    texteDuRefus = texteDuRefus + " Par " + billetRecu.scanned_by_name + ".";
  }
  poserUnBandeau("bandeau-liste", fabriquerUnBandeau({
    type: "erreur",
    titre: "Billet de " + nom + " non validé",
    texte: texteDuRefus,
    fermable: true,
  }));
}
