/**
 * Écran des tireuses — mise à jour en direct via WebSocket
 * / Tap screens — live updates via WebSocket
 *
 * LOCALISATION : controlvanne/static/controlvanne/js/ecran_tireuse.js
 *
 * Chargé par kiosk_detail.html (une tireuse) et kiosk_list.html (toutes).
 * Remplace l'ancien panel_kiosk.js.
 * / Loaded by kiosk_detail.html and kiosk_list.html. Replaces panel_kiosk.js.
 *
 * CE SCRIPT FAIT SEULEMENT 3 CHOSES :
 * 1. Il pose l'attribut data-etat sur la racine de la tireuse.
 *    C'est tireuse.css qui montre la bonne étape.
 * 2. Il écrit du texte dans les éléments [data-champ="..."].
 * 3. Il pose la variable CSS --niveau-fut (jauge du fût, page liste).
 * / Only 3 jobs: set data-etat, write [data-champ] texts, set --niveau-fut.
 *
 * COMMUNICATION :
 * Reçoit : messages JSON de PanelConsumer (controlvanne/consumers.py).
 *          Format décrit dans controlvanne/ws_payloads.py.
 * Canal  : /ws/rfid/all/ (liste) ou /ws/rfid/<uuid>/ (détail),
 *          lu dans data-slug-focus de #cards-grid.
 * Racine d'une tireuse : [data-tireuse-uuid][data-etat] (tireuse_ecran.html
 *          ou tireuse_vignette.html).
 */
(function () {
  "use strict";

  // Temps d'affichage avant le retour en veille (millisecondes)
  // / Display time before going back to idle (milliseconds)
  // Pas de délai pour un refus : l'écran reste affiché tant que la carte
  // est posée. Le Pi envoie card_removed au retrait, même sans session
  // (Pi/controllers/tibeer_controller.py, _handle_card_removal) ; le serveur
  // pousse alors present=false, ce qui ramène en veille.
  // / No delay for a refusal: the screen stays while the card is present.
  // The Pi sends card_removed on removal, even without a session.
  var DELAI_RETOUR_APRES_FIN_MS = 6000;

  var langue_de_la_page = document.documentElement.lang || "fr";


  // ──────────────────────────────────────────────────────────────────
  // Petites fonctions d'affichage
  // / Small display helpers
  // ──────────────────────────────────────────────────────────────────

  // Écrit un texte dans tous les [data-champ="nom"] d'une tireuse
  // / Writes a text into every [data-champ="name"] of a tap
  function ecrireChamp(racine, nom_du_champ, texte) {
    var elements = racine.querySelectorAll('[data-champ="' + nom_du_champ + '"]');
    for (var i = 0; i < elements.length; i++) {
      elements[i].textContent = texte;
    }
  }

  // 125 ml → « 12,5 » (en centilitres, une décimale)
  // / 125 ml → "12,5" (centiliters, one decimal)
  function formaterCentilitres(volume_ml) {
    return (Number(volume_ml) / 10).toLocaleString(langue_de_la_page, {
      maximumFractionDigits: 1,
    });
  }


  // ──────────────────────────────────────────────────────────────────
  // Choix de l'état à partir du message reçu
  // / Picks the state from the received message
  // ──────────────────────────────────────────────────────────────────

  /**
   * Renvoie le nom de l'état à poser dans data-etat.
   * / Returns the state name to put in data-etat.
   *
   * On regarde le volume et pas vanne_ouverte pour « tirage » :
   * authorize() envoie déjà vanne_ouverte=true au moment du badge.
   * / We check the volume, not vanne_ouverte: authorize() already
   * sends vanne_ouverte=true when the card is badged.
   *
   * @param {Object} payload — message WebSocket
   * ORDRE (le premier qui correspond gagne) :
   * 1. refus : la carte posée est refusée ;
   * 2. carte posée, selon le mode de la session (payload.mode) :
   *    étalonnage, rinçage, sinon service / tirage (client ou offert) ;
   * 3. retirer : le Pi a fermé la vanne carte encore posée (5 min sans débit) ;
   * 4. fin de session : étalonnage (saisie), rinçage (volume rincé), ou
   *    « Santé » si de la bière a été servie ;
   * 5. sinon « repos » : l'écran de repos dépend de l'état de la tireuse
   *    (voir etatDeRepos).
   * Une session ouverte garde donc son écran même si l'admin change l'état
   * de la tireuse : le changement ne vaut qu'au badge suivant.
   * / Order: refusal, card present (by session mode), remove card, end of
   * session, else rest. An open session keeps its screen.
   *
   * @param {Object} payload — message WebSocket
   * @return {string} refus | etalonnage | rincage | service | tirage |
   *                  retirer | fin | repos
   */
  function choisirEtat(payload) {
    if (payload.present && payload.authorized === false) return "refus";
    if (payload.present) {
      if (payload.mode === "ETALONNAGE") return "etalonnage";
      if (payload.mode === "RINCAGE") return "rincage";
      if (Number(payload.volume_ml) > 0) return "tirage";
      return "service";
    }
    if (payload.carte_a_retirer) return "retirer";
    if (payload.session_done) {
      if (payload.mode === "ETALONNAGE") return "etalonnage";
      if (payload.mode === "RINCAGE") return "rincage";
      // « Santé » et bilan dès que la session se termine avec de la bière
      // servie : carte retirée, ou plafond atteint carte encore posée.
      // / "Cheers" and summary as soon as the session ends with beer served.
      if (Number(payload.volume_ml) > 0) return "fin";
    }
    return "repos";
  }

  /**
   * Écran de repos d'une tireuse, sans carte posée.
   * / Resting screen of a tap, no card present.
   *
   * - un étalonnage en cours (attente d'une carte, ou saisie du volume lu) ;
   * - sinon selon le sélecteur de l'admin : veille (en service), rinçage,
   *   maintenance.
   *
   * @param {Object} tireuse — mémoire de la tireuse
   * @return {string} etalonnage | rincage | maintenance | veille
   */
  function etatDeRepos(tireuse) {
    if (tireuse.etalonnage) return "etalonnage";
    if (tireuse.etat_tireuse === "RINCAGE") return "rincage";
    if (tireuse.etat_tireuse === "MAINTENANCE") return "maintenance";
    return "veille";
  }


  // ──────────────────────────────────────────────────────────────────
  // Mémoire de chaque tireuse de la page, indexée par UUID
  // / Memory of each tap on the page, indexed by UUID
  // ──────────────────────────────────────────────────────────────────

  // On cherche [data-tireuse-uuid][data-etat] et pas seulement
  // [data-tireuse-uuid] : le panneau du simulateur (mode DEMO) porte
  // aussi data-tireuse-uuid, mais ce n'est pas un écran de tireuse.
  // / We need data-etat too: the DEMO simulator panel also has
  // data-tireuse-uuid, but it is not a tap screen.
  var tireuses_de_la_page = {};
  var racines = document.querySelectorAll("[data-tireuse-uuid][data-etat]");
  for (var i = 0; i < racines.length; i++) {
    var racine = racines[i];
    tireuses_de_la_page[racine.dataset.tireuseUuid] = {
      racine: racine,
      // État du sélecteur de l'admin : EN_SERVICE, RINCAGE ou MAINTENANCE
      // / Admin selector state
      etat_tireuse: racine.dataset.etatTireuse || "EN_SERVICE",
      // Étalonnage en cours : "attente", "service", "saisie" ou null
      // / Current calibration step, or null
      etalonnage: racine.dataset.etalonnage || null,
      minuteur_retour: null,
    };
  }

  // Remet une tireuse en attente et efface les valeurs de la carte
  // / Puts a tap back to idle and clears the card values
  function revenirAuRepos(tireuse) {
    tireuse.minuteur_retour = null;
    var etat_de_repos = etatDeRepos(tireuse);
    tireuse.racine.dataset.etat = etat_de_repos;
    tireuse.racine.dataset.mode = "";
    ecrireChamp(tireuse.racine, "prenom", "");
    ecrireChamp(tireuse.racine, "carte", "");
    ecrireChamp(tireuse.racine, "solde-depart", "—");
    ecrireChamp(tireuse.racine, "solde", "—");
    ecrireChamp(tireuse.racine, "volume-cl", "0");
    ecrireChamp(tireuse.racine, "prix-servi", "—");
    ecrireChamp(tireuse.racine, "message", "");
  }

  /**
   * Garde en mémoire l'état de la tireuse et l'étalonnage portés par le message.
   * / Keeps in memory the tap state and calibration carried by the message.
   *
   * Seuls les messages complets portent etat_tireuse (viewsets.py,
   * etat_ecran.py) : un refus ne le porte pas, et ne change rien.
   * Dans un message complet, « etalonnage » absent veut dire « aucun ».
   *
   * COMMUNICATION :
   * Émet « tireuse-panneau » sur la racine de la tireuse quand le Pi fait
   * avancer l'étalonnage (vers "service" ou "saisie") ou quand l'état de la
   * tireuse change. Le panneau de contrôle de /controlvanne/kiosk/
   * (partial/panneau_gerant.html) l'écoute et se recharge par HTMX.
   * Pas d'événement quand l'étalonnage se vide : la réponse de la validation
   * affiche le résultat (ancien → nouveau facteur), un rechargement l'effacerait.
   * / Emits "tireuse-panneau" when the Pi moves the calibration on, or the
   * state changes. Not when the calibration ends (the result would be erased).
   */
  function memoriserEtatDeLaTireuse(tireuse, payload) {
    if (!payload.etat_tireuse) return;

    var etat_avant = tireuse.etat_tireuse;
    var etalonnage_avant = tireuse.etalonnage;
    tireuse.etat_tireuse = payload.etat_tireuse;
    tireuse.etalonnage = payload.etalonnage || null;
    tireuse.racine.dataset.etalonnage = tireuse.etalonnage || "";

    if (payload.dose_ml !== undefined) {
      ecrireChamp(tireuse.racine, "etalonnage-dose-cl", formaterCentilitres(payload.dose_ml));
    }
    if (payload.volume_mesure_ml !== undefined) {
      ecrireChamp(tireuse.racine, "etalonnage-volume-mesure-cl", formaterCentilitres(payload.volume_mesure_ml));
    }

    var le_pi_a_avance = tireuse.etalonnage !== etalonnage_avant
      && (tireuse.etalonnage === "service" || tireuse.etalonnage === "saisie");
    var l_etat_a_change = tireuse.etat_tireuse !== etat_avant;
    if (le_pi_a_avance || l_etat_a_change) {
      tireuse.racine.dispatchEvent(new CustomEvent("tireuse-panneau"));
    }
  }


  // ──────────────────────────────────────────────────────────────────
  // Application d'un message à une tireuse
  // / Applies a message to one tap
  // ──────────────────────────────────────────────────────────────────

  function appliquerMessage(tireuse, payload) {
    var racine = tireuse.racine;
    memoriserEtatDeLaTireuse(tireuse, payload);
    var etat = choisirEtat(payload);

    // Le bilan (« Santé », fin de rinçage) reste affiché jusqu'à la fin de son
    // minuteur. Le Pi envoie souvent un « carte retirée » juste après : on
    // l'ignore. Une nouvelle carte posée, elle, passe tout de suite.
    // / The summary stays until its timer ends. A new card goes through.
    var bilan_en_cours = Boolean(tireuse.minuteur_retour);
    if (bilan_en_cours && etat === "repos") {
      return;
    }

    // Un seul minuteur par tireuse / One timer per tap
    if (tireuse.minuteur_retour) {
      clearTimeout(tireuse.minuteur_retour);
      tireuse.minuteur_retour = null;
    }

    // --- Niveau du fût (vignettes de la liste) ---
    if (payload.reservoir_ml !== undefined && payload.reservoir_max_ml > 0) {
      var pourcentage = Math.max(0, Math.min(payload.reservoir_ml / payload.reservoir_max_ml * 100, 100));
      racine.style.setProperty("--niveau-fut", pourcentage.toFixed(1) + "%");
      ecrireChamp(racine, "niveau-fut", Math.round(pourcentage) + " %");
    }

    // Au repos : écran de repos, valeurs de la carte effacées. Rien d'autre.
    // / At rest: resting screen, card values cleared. Nothing else.
    if (etat === "repos") {
      revenirAuRepos(tireuse);
      return;
    }
    racine.dataset.etat = etat;
    // Mode de la session (CLIENT, OFFERT…) : tireuse.css montre « Service
    // gérant — offert » quand il vaut OFFERT. / Session mode, for the CSS.
    if (payload.mode !== undefined) {
      racine.dataset.mode = payload.mode;
    }

    // --- Carte : prénom et 4 derniers caractères de l'UID ---
    if (payload.prenom !== undefined) {
      ecrireChamp(racine, "prenom", payload.prenom || "");
    }
    if (payload.uid) {
      ecrireChamp(racine, "carte", String(payload.uid).slice(-4).toUpperCase());
    }

    // --- Solde de départ (pose de la carte) et solde restant ---
    // Calculés et formatés par le serveur (_construire_payload_session,
    // viewsets.py), avec les mêmes formules que la facture : le JS ne fait
    // qu'écrire. Un champ absent du message garde sa valeur.
    // / Computed and formatted server-side: the JS only writes them.
    if (payload.solde_depart_affiche) {
      ecrireChamp(racine, "solde-depart", payload.solde_depart_affiche);
    }
    if (payload.solde_affiche) {
      ecrireChamp(racine, "solde", payload.solde_affiche);
    }

    // --- Volume servi (ou rincé) ---
    // / Served (or rinsed) volume
    if (payload.volume_ml !== undefined) {
      var volume_ml = Number(payload.volume_ml) || 0;
      ecrireChamp(racine, "volume-cl", formaterCentilitres(volume_ml));
    }

    // --- Prix du volume servi : calculé par le serveur (même formule que la
    // facture ; en fin de service, c'est le montant réellement débité)
    // / Price of the served volume: server-computed (actual billed amount at the end)
    if (payload.prix_servi_affiche) {
      ecrireChamp(racine, "prix-servi", payload.prix_servi_affiche);
    }

    // --- Message du serveur (refus, rinçage, liste) ---
    if (payload.message !== undefined) {
      ecrireChamp(racine, "message", payload.message);
    }

    // --- Retour automatique au repos (écran non tactile) ---
    // « Santé », et fin de rinçage (le volume rincé reste affiché un moment).
    // L'étalonnage et « Retirez la carte » restent jusqu'au message suivant.
    // / "Cheers" and end of rinse go back to rest after a delay.
    var fin_de_rincage = etat === "rincage" && payload.session_done;
    if (etat === "fin" || fin_de_rincage) {
      tireuse.minuteur_retour = setTimeout(function () { revenirAuRepos(tireuse); }, DELAI_RETOUR_APRES_FIN_MS);
    }
  }


  // ──────────────────────────────────────────────────────────────────
  // Réception d'un message WebSocket
  // / WebSocket message handling
  // ──────────────────────────────────────────────────────────────────

  function traiterMessageWs(evenement) {
    var donnees;
    try {
      donnees = JSON.parse(evenement.data);
    } catch (erreur) {
      console.error("Message WS illisible :", erreur);
      return;
    }
    var payload = donnees.payload || donnees;

    // Le fût a changé (ou a été modifié) dans l'admin : la fiche de la bière
    // est rendue par le serveur, on recharge donc la page entière.
    // Envoyé par demander_rechargement_des_kiosks (controlvanne/signals.py).
    // / The keg changed in the admin: the beer sheet is server-rendered,
    // so the whole page is reloaded.
    if (payload.kiosk_reload) {
      window.location.reload();
      return;
    }

    // Quelles tireuses sont concernées ? / Which taps are concerned?
    var uuid_cible = payload.tireuse_bec_uuid || "";
    if (uuid_cible === "all") {
      for (var uuid in tireuses_de_la_page) {
        appliquerMessage(tireuses_de_la_page[uuid], payload);
      }
      return;
    }
    var tireuse = tireuses_de_la_page[uuid_cible];
    if (!tireuse) {
      // Page détail : un seul écran, le message est pour lui
      // / Detail page: a single screen, the message is for it
      var liste_des_uuid = Object.keys(tireuses_de_la_page);
      if (liste_des_uuid.length !== 1 || uuid_cible) return;
      tireuse = tireuses_de_la_page[liste_des_uuid[0]];
    }
    appliquerMessage(tireuse, payload);
  }


  // ──────────────────────────────────────────────────────────────────
  // Connexion WebSocket avec reconnexion automatique
  // Le kiosk tourne 24h/24 : après une coupure (redémarrage de daphne,
  // réseau), on se reconnecte. Délai 1 s, doublé à chaque échec, 30 s max.
  // Un bandeau est affiché pendant la coupure.
  // / WebSocket with auto-reconnect: 1s backoff doubling up to 30s,
  // banner shown while disconnected.
  // ──────────────────────────────────────────────────────────────────

  var conteneur = document.getElementById("cards-grid");
  var slug_focus = (conteneur && conteneur.dataset.slugFocus) || "all";
  var protocole_ws = location.protocol === "https:" ? "wss" : "ws";
  var chemin_ws = slug_focus === "all" ? "/ws/rfid/all/" : "/ws/rfid/" + slug_focus + "/";
  var bandeau = document.getElementById("ws-status-banner");
  var delai_reconnexion_ms = 1000;

  function connecterWebSocket() {
    var ws = new WebSocket(protocole_ws + "://" + location.host + chemin_ws);

    ws.onopen = function () {
      delai_reconnexion_ms = 1000;
      if (bandeau) bandeau.hidden = true;
    };

    ws.onmessage = traiterMessageWs;

    ws.onclose = function () {
      if (bandeau) bandeau.hidden = false;
      setTimeout(connecterWebSocket, delai_reconnexion_ms);
      delai_reconnexion_ms = Math.min(delai_reconnexion_ms * 2, 30000);
    };

    // onerror est toujours suivi de onclose : on ferme pour reconnecter
    // / onerror is always followed by onclose: close to reconnect
    ws.onerror = function () { ws.close(); };
  }

  connecterWebSocket();
})();
