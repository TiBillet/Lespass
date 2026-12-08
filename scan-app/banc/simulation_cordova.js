/**
 * SIMULATION DE CORDOVA POUR LE BANC DE TEST NAVIGATEUR
 * / Cordova simulation for the browser test bench
 *
 * LOCALISATION : scan-app/banc/simulation_cordova.js
 *
 * Ce fichier n'est JAMAIS dans l'APK : il vit hors de www/.
 * Le serveur du banc (scan-app/banc/serveur_banc.py) le sert à l'adresse /cordova.js.
 * Sur le téléphone, c'est Cordova qui fournit ce fichier. Dans Chromium, c'est celui-ci.
 * Une page qui oublie <script src="cordova.js"> n'a donc pas Cordova, ni sur le
 * téléphone, ni sur le banc.
 * / Never shipped in the APK. Served as /cordova.js by the bench server.
 *
 * CE QUE CE FICHIER SIMULE (d'après les sources des plugins, dans scan-app/scan-app/plugins/) :
 * 1. `cordova.plugin.http` (cordova-plugin-advanced-http, version Android) :
 *    chaque requête part vers le relais du banc (/__relais__/...), sur la même origine :
 *    il n'y a pas de CORS. Le relais la transmet au vrai serveur Lespass.
 *    - succès (statut 2xx) : { status, url, headers, data } (data est une chaîne) ;
 *    - réponse 3xx à 5xx : { status, url, headers, error } (error = corps de la réponse) ;
 *    - panne réseau : { status, error } seulement, statut négatif :
 *      -1 erreur générale, -2 TLS, -3 hôte introuvable, -4 délai dépassé.
 *    - délai : comme le plugin, `timeout` est ignoré. Seuls `connectTimeout` et
 *      `readTimeout` comptent (setRequestTimeout règle les deux).
 * 2. `QRScanner` (cordova-plugin-qrscanner, version Android) : pas de caméra.
 *    Un test, ou un humain dans la console, « présente » un QR.
 * 3. L'événement `deviceready`. Comme dans Cordova, `cordova.plugin.http` et
 *    `window.QRScanner` n'existent qu'à partir de ce moment.
 *
 * OUTILS DE LA CONSOLE (et des tests) :
 *   simulerScanQr("contenu")             présente un QR (false si personne n'attend)
 *   simulerQrEnContinu("contenu", 10)    le QR reste devant la caméra pendant 10 s
 *   simulerAnnulationScan()              annule le scan en cours (SCAN_CANCELED)
 *   simulerModeAvion(true|false)         plus aucun réseau : navigator.onLine faux,
 *                                        événement offline, requêtes en échec (-3)
 *   simulerCameraRefusee(true|false)     permission caméra refusée (CAMERA_ACCESS_DENIED)
 *   simulerCameraIndisponible(true|false) caméra indisponible (CAMERA_UNAVAILABLE)
 *   bancScanEnAttente()                  true si l'app attend un QR
 *   bancJournalQrScanner()               appels faits au scanner, sur toute la session
 *   window.__journalHttp                 requêtes de la page, avec leur statut
 * Les réglages (mode avion, caméra) et le journal du scanner vivent dans le
 * sessionStorage de l'onglet : ils restent quand l'app change de page.
 *
 * COMMUNICATION :
 * Appelle : serveur_banc.py, routes /__relais__/<url encodée>
 * Lu par : tests/e2e/outils_banc_scan_app.py (Playwright)
 */
(function () {
  "use strict";

  // =========================================================================
  // 1. Réglages de l'onglet et journaux
  // / Tab settings and logs
  // =========================================================================

  const CLE_MODE_AVION = "banc.modeAvion";
  const CLE_ETAT_DE_LA_CAMERA = "banc.camera";
  const CLE_JOURNAL_DU_SCANNER = "banc.journalQrScanner";

  function lireLeReglage(cle, valeurParDefaut) {
    const valeur = sessionStorage.getItem(cle);
    if (valeur === null) {
      return valeurParDefaut;
    }
    return valeur;
  }

  function leModeAvionEstActif() {
    return lireLeReglage(CLE_MODE_AVION, "0") === "1";
  }

  // "ok", "refusee" ou "indisponible".
  function etatDeLaCamera() {
    return lireLeReglage(CLE_ETAT_DE_LA_CAMERA, "ok");
  }

  window.__journalHttp = [];

  function lireLeJournalDuScanner() {
    return JSON.parse(lireLeReglage(CLE_JOURNAL_DU_SCANNER, "[]"));
  }

  function noterDansLeJournalDuScanner(action, details) {
    const journal = lireLeJournalDuScanner();
    const entree = Object.assign(
      { action: action, instant: Date.now(), page: location.pathname },
      details || {}
    );
    journal.push(entree);
    sessionStorage.setItem(CLE_JOURNAL_DU_SCANNER, JSON.stringify(journal));
  }

  window.bancJournalQrScanner = lireLeJournalDuScanner;

  // =========================================================================
  // 2. navigator.onLine et le mode avion
  // / navigator.onLine and airplane mode
  // =========================================================================

  // navigator.onLine suit le mode avion du banc, et non le réseau réel du PC.
  // Les pages de l'app se chargent quand même : sur le téléphone, ce sont des
  // fichiers locaux.
  // / navigator.onLine follows the bench's airplane mode; pages still load.
  Object.defineProperty(navigator, "onLine", {
    configurable: true,
    get: function () {
      return !leModeAvionEstActif();
    },
  });

  window.simulerModeAvion = function (actif) {
    sessionStorage.setItem(CLE_MODE_AVION, actif ? "1" : "0");
    window.dispatchEvent(new Event(actif ? "offline" : "online"));
    console.info("[banc] Mode avion : " + (actif ? "activé" : "désactivé"));
  };

  // =========================================================================
  // 3. Faux cordova.plugin.http
  // / Fake cordova.plugin.http
  // =========================================================================

  // Codes d'erreur du plugin (www/error-codes.js du plugin).
  // / Plugin error codes.
  const CODES_D_ERREUR_DU_PLUGIN = {
    GENERIC: -1,
    SSL_EXCEPTION: -2,
    SERVER_NOT_FOUND: -3,
    TIMEOUT: -4,
    UNSUPPORTED_URL: -5,
    NOT_CONNECTED: -6,
    POST_PROCESSING_FAILED: -7,
    ABORTED: -8,
  };

  // Début du message d'erreur Android pour chaque code de panne (CordovaHttpBase.java).
  // / Android error message prefix for each outage code.
  const MESSAGES_DE_PANNE_ANDROID = {
    "-1": "There was an error with the request: ",
    "-2": "TLS connection could not be established: ",
    "-3": "Host could not be resolved: ",
    "-4": "Request timed out: ",
  };

  // Messages d'erreur du plugin, copiés de www/messages.js.
  // / Plugin error messages, copied from www/messages.js.
  const MESSAGE_ENTETES_INVALIDES =
    'advanced-http: "headers" option needs to be an dictionary style object with string values, <headers: {[key: string]: string}>';
  const MESSAGE_VALEUR_D_ENTETE_INVALIDE =
    "advanced-http: invalid header value, needs to be a string or null, <header: string | null>";
  const MESSAGE_COOKIE_INTERDIT =
    'advanced-http: "setHeader" does not support adding cookies, please use "setCookie" function instead';
  const MESSAGE_PARAMETRES_INVALIDES =
    'advanced-http: "params" option needs to be an dictionary style object, <params: {[key: string]: string | string[]}>';
  const MESSAGE_DONNEES_INVALIDES =
    'advanced-http: "data" option is configured to support only following data types:';
  const MESSAGE_SERIALISEUR_INVALIDE =
    "advanced-http: invalid serializer, supported serializers are:";
  const MESSAGE_DELAI_INVALIDE =
    "advanced-http: invalid timeout value, needs to be a positive numeric value, <timeout: number>";
  const MESSAGE_RAPPEL_SUCCES_MANQUANT =
    'advanced-http: missing mandatory "onSuccess" callback function';
  const MESSAGE_RAPPEL_ECHEC_MANQUANT =
    'advanced-http: missing mandatory "onFail" callback function';

  // Réglages globaux, avec les valeurs par défaut du plugin (www/global-configs.js).
  // `entetesParHote` : { "*": {...}, "lespass.tibillet.localhost": {...} }.
  // / Global settings, with the plugin's defaults.
  const reglagesGlobauxDuPlugin = {
    serialiseur: "urlencoded",
    delaiDeConnexionEnSecondes: 60.0,
    delaiDeLectureEnSecondes: 60.0,
    entetesParHote: {},
  };

  // Types de données acceptés par chaque sérialiseur (helpers.js du plugin).
  // / Data types accepted by each serializer.
  const TYPES_ACCEPTES_PAR_SERIALISEUR = {
    utf8: ["String"],
    urlencoded: ["Object"],
    json: ["Array", "Object"],
  };

  let numeroDeLaDerniereRequete = 0;

  /**
   * Donne le type d'une valeur comme le plugin le lit : "String", "Object", "Array"…
   * / Returns the type name the way the plugin reads it.
   */
  function typeDeLaValeur(valeur) {
    return Object.prototype.toString.call(valeur).slice(8, -1);
  }

  function verifierLeDelai(delaiEnSecondes) {
    if (typeDeLaValeur(delaiEnSecondes) !== "Number" || delaiEnSecondes < 0) {
      throw new Error(MESSAGE_DELAI_INVALIDE);
    }
    return delaiEnSecondes;
  }

  /**
   * Vérifie les en-têtes comme le plugin : un objet dont chaque valeur est une chaîne.
   * Le plugin lève une erreur sinon. On fait pareil, pour voir le bug sur le banc.
   * / Checks headers like the plugin: string values only, throws otherwise.
   */
  function verifierLesEntetes(entetes) {
    if (typeDeLaValeur(entetes) !== "Object") {
      throw new Error(MESSAGE_ENTETES_INVALIDES);
    }
    for (const nom of Object.keys(entetes)) {
      if (typeDeLaValeur(entetes[nom]) !== "String") {
        throw new Error(MESSAGE_ENTETES_INVALIDES);
      }
    }
    return entetes;
  }

  /**
   * Complète `entetesLocaux` avec les en-têtes de `entetesGlobaux` qu'il n'a pas déjà
   * (mergeHeaders du plugin : le local gagne).
   * / Like the plugin's mergeHeaders: local headers win.
   */
  function completerLesEntetes(entetesGlobaux, entetesLocaux) {
    for (const nom of Object.keys(entetesGlobaux)) {
      if (!Object.prototype.hasOwnProperty.call(entetesLocaux, nom)) {
        entetesLocaux[nom] = entetesGlobaux[nom];
      }
    }
    return entetesLocaux;
  }

  /**
   * En-têtes envoyés, comme getMergedHeaders du plugin : ceux de l'hôte "*", puis ceux
   * de l'hôte de l'adresse (nom:port tel qu'écrit dans l'adresse), puis ceux de la requête.
   * / Like the plugin's getMergedHeaders: "*" headers, host headers, then request headers.
   */
  function entetesFusionnes(url, entetesDeLaRequete) {
    const correspondance = url.match(/^https?:\/\/([^/?#]+)(?:[/?#]|$)/i);
    const hote = correspondance && correspondance[1];
    const entetesDeTousLesHotes = reglagesGlobauxDuPlugin.entetesParHote["*"] || {};
    const entetesDeCetHote = Object.assign({}, reglagesGlobauxDuPlugin.entetesParHote[hote] || {});
    const fusion = completerLesEntetes(entetesDeTousLesHotes, entetesDeCetHote);
    return completerLesEntetes(fusion, Object.assign({}, entetesDeLaRequete));
  }

  /**
   * Transforme les paramètres d'une requête en chaîne de requête.
   * Une valeur peut être une chaîne, ou une liste de chaînes (écrite cle[]=valeur).
   * / Turns params into a query string, like the plugin (arrays as key[]=value).
   */
  function parametresEnChaineDeRequete(parametres) {
    if (typeDeLaValeur(parametres) !== "Object") {
      throw new Error(MESSAGE_PARAMETRES_INVALIDES);
    }
    const morceaux = [];
    for (const cle of Object.keys(parametres)) {
      const valeur = parametres[cle];
      if (typeDeLaValeur(valeur) === "Array") {
        for (const element of valeur) {
          morceaux.push(encodeURIComponent(cle) + "[]=" + encodeURIComponent(element));
        }
      } else if (typeDeLaValeur(valeur) === "String") {
        morceaux.push(encodeURIComponent(cle) + "=" + encodeURIComponent(valeur));
      } else {
        throw new Error(MESSAGE_PARAMETRES_INVALIDES);
      }
    }
    return morceaux.join("&");
  }

  function ajouterLaChaineDeRequete(url, chaineDeRequete) {
    if (chaineDeRequete === "") {
      return url;
    }
    if (url.includes("?")) {
      return url + "&" + chaineDeRequete;
    }
    return url + "?" + chaineDeRequete;
  }

  /**
   * Prépare le corps d'une requête POST/PUT/PATCH selon le sérialiseur.
   * Rend { corps, typeDeContenu }. Lève la même erreur que le plugin si le type est faux.
   * / Builds the request body for the serializer; throws like the plugin on a wrong type.
   */
  function preparerLeCorps(donnees, serialiseur) {
    const typesAcceptes = TYPES_ACCEPTES_PAR_SERIALISEUR[serialiseur];
    if (!typesAcceptes) {
      throw new Error(MESSAGE_SERIALISEUR_INVALIDE + " urlencoded, json, utf8");
    }
    // Le plugin refuse aussi `null` et `undefined` (type "Null" / "Undefined").
    // / The plugin also refuses null and undefined.
    if (!typesAcceptes.includes(typeDeLaValeur(donnees))) {
      throw new Error(MESSAGE_DONNEES_INVALIDES + " " + typesAcceptes.join(", "));
    }

    if (serialiseur === "json") {
      return { corps: JSON.stringify(donnees), typeDeContenu: "application/json; charset=UTF-8" };
    }
    if (serialiseur === "utf8") {
      return { corps: donnees, typeDeContenu: "text/plain; charset=UTF-8" };
    }
    // urlencoded : objet à plat, cle=valeur&cle2=valeur2.
    // / urlencoded: flat object.
    const formulaire = new URLSearchParams();
    for (const cle of Object.keys(donnees)) {
      formulaire.append(cle, String(donnees[cle]));
    }
    return {
      corps: formulaire.toString(),
      typeDeContenu: "application/x-www-form-urlencoded; charset=UTF-8",
    };
  }

  /**
   * Envoie une requête au vrai serveur, à travers le relais du banc.
   * Même signature que cordova.plugin.http.sendRequest.
   * / Sends a request to the real server through the bench relay.
   *
   * FLUX :
   * 1. Vérifie les arguments comme le plugin (erreur levée tout de suite si faux).
   * 2. Mode avion : échec -3 tout de suite, sans rien envoyer (le téléphone n'a pas
   *    de réseau, il ne trouve pas le serveur).
   * 3. fetch("/__relais__/<url encodée>") : même origine, pas de CORS.
   *    Les en-têtes voulus par l'app partent dans l'en-tête X-Banc-Entetes (JSON) :
   *    le relais transmet ceux-là, et pas ceux que Chromium ajoute (Origin, Cookie…).
   * 4. Statut 2xx → rappelSucces({status, url, headers, data}).
   *    Autre statut → rappelEchec({status, url, headers, error}).
   *    Panne simulée par le relais → rappelEchec({status: code négatif, error}).
   *    Délai de lecture dépassé → rappelEchec({status: -4, error}).
   */
  function envoyerUneRequete(url, options, rappelSucces, rappelEchec) {
    if (typeof rappelSucces !== "function") {
      throw new Error(MESSAGE_RAPPEL_SUCCES_MANQUANT);
    }
    if (typeof rappelEchec !== "function") {
      throw new Error(MESSAGE_RAPPEL_ECHEC_MANQUANT);
    }

    const optionsRecues = options || {};
    const methode = (optionsRecues.method || "get").toUpperCase();
    const serialiseur = optionsRecues.serializer || reglagesGlobauxDuPlugin.serialiseur;
    const typeDeReponse = optionsRecues.responseType || "text";

    // Comme handleMissingOptions du plugin. `timeout` est vérifié mais jamais transmis
    // au code natif : seuls les délais de connexion et de lecture comptent.
    // / Like the plugin: `timeout` is checked but never used; connect and read timeouts are.
    verifierLeDelai(optionsRecues.timeout || 60.0);
    const delaiDeConnexionEnSecondes = verifierLeDelai(
      optionsRecues.connectTimeout || reglagesGlobauxDuPlugin.delaiDeConnexionEnSecondes
    );
    const delaiDeLectureEnSecondes = verifierLeDelai(
      optionsRecues.readTimeout || reglagesGlobauxDuPlugin.delaiDeLectureEnSecondes
    );
    const entetesDeLaRequete = verifierLesEntetes(optionsRecues.headers || {});

    // Les paramètres vont dans l'adresse, pour toutes les méthodes (comme le plugin).
    // / Params go into the URL, for every method (like the plugin).
    const urlComplete = ajouterLaChaineDeRequete(
      url,
      parametresEnChaineDeRequete(optionsRecues.params || {})
    );
    const entetesEnvoyes = entetesFusionnes(urlComplete, entetesDeLaRequete);

    let corpsEnvoye = undefined;
    const methodeAvecCorps = methode === "POST" || methode === "PUT" || methode === "PATCH";
    if (methodeAvecCorps) {
      const corpsPrepare = preparerLeCorps(optionsRecues.data, serialiseur);
      corpsEnvoye = corpsPrepare.corps;
      // Comme sur Android : le type du sérialiseur d'abord, l'app peut le remplacer.
      // / Like Android: serializer content type first, the app may override it.
      const typeDejaDonne = Object.keys(entetesEnvoyes).some(function (nom) {
        return nom.toLowerCase() === "content-type";
      });
      if (!typeDejaDonne) {
        entetesEnvoyes["Content-Type"] = corpsPrepare.typeDeContenu;
      }
    }

    numeroDeLaDerniereRequete = numeroDeLaDerniereRequete + 1;
    const numeroDeCetteRequete = numeroDeLaDerniereRequete;

    const ligneDuJournal = { methode: methode, url: urlComplete, statut: null };
    window.__journalHttp.push(ligneDuJournal);

    // Panne réseau : Android ne connaît ni l'adresse finale ni les en-têtes. La réponse
    // n'a que `status` et `error` (CordovaHttpResponse.toJSON).
    // / Network outage: only status and error, like Android.
    function repondreParUnePanne(codeNegatif, detail) {
      ligneDuJournal.statut = codeNegatif;
      rappelEchec({
        status: codeNegatif,
        error: MESSAGES_DE_PANNE_ANDROID[String(codeNegatif)] + detail,
      });
    }

    function repondreParUneErreurHttp(statut, texteDuCorps, urlFinale, entetesDeReponse) {
      ligneDuJournal.statut = statut;
      rappelEchec({ status: statut, url: urlFinale, headers: entetesDeReponse, error: texteDuCorps });
    }

    // Le plugin rappelle toujours plus tard, jamais pendant l'appel.
    // / The plugin always calls back later, never during the call.
    if (leModeAvionEstActif()) {
      setTimeout(function () {
        repondreParUnePanne(CODES_D_ERREUR_DU_PLUGIN.SERVER_NOT_FOUND, "mode avion du banc");
      }, 0);
      return numeroDeCetteRequete;
    }

    // Délai de lecture : le serveur a accepté la connexion (le relais répond toujours),
    // mais tarde à répondre. Compté ici, dans la page, comme sur le téléphone.
    // / Read timeout, counted in the page like on the phone.
    const controleurDAnnulation = new AbortController();
    const minuterieDuDelaiDeLecture = setTimeout(function () {
      controleurDAnnulation.abort();
    }, delaiDeLectureEnSecondes * 1000);

    fetch("/__relais__/" + encodeURIComponent(urlComplete), {
      method: methode,
      headers: { "X-Banc-Entetes": JSON.stringify(entetesEnvoyes) },
      body: corpsEnvoye,
      signal: controleurDAnnulation.signal,
      cache: "no-store",
    })
      .then(function (reponseDuRelais) {
        return reponseDuRelais.text().then(function (texteDeLaReponse) {
          clearTimeout(minuterieDuDelaiDeLecture);

          // Le banc refuse cette adresse (hôte non autorisé) : erreur du plugin.
          // / The bench refuses this address: plugin error.
          if (reponseDuRelais.headers.get("X-Banc-Refus")) {
            console.error("[banc] " + texteDeLaReponse);
            repondreParUnePanne(CODES_D_ERREUR_DU_PLUGIN.GENERIC, texteDeLaReponse);
            return;
          }

          // Panne simulée par le banc, ou serveur cible injoignable.
          // Pour -4, le téléphone attend la fin du délai de connexion avant d'abandonner.
          // / Simulated outage. For -4 the phone waits for the connect timeout first.
          if (reponseDuRelais.headers.get("X-Banc-Panne")) {
            const codeDePanne = Number(reponseDuRelais.headers.get("X-Banc-Panne-Code") || "-3");
            if (codeDePanne === CODES_D_ERREUR_DU_PLUGIN.TIMEOUT) {
              setTimeout(function () {
                repondreParUnePanne(codeDePanne, "connect timed out");
              }, delaiDeConnexionEnSecondes * 1000);
              return;
            }
            repondreParUnePanne(codeDePanne, texteDeLaReponse);
            return;
          }

          let entetesDeReponse = {};
          const entetesEnJson = reponseDuRelais.headers.get("X-Banc-Entetes-Reponse");
          if (entetesEnJson) {
            entetesDeReponse = JSON.parse(entetesEnJson);
          }
          const statut = reponseDuRelais.status;
          const urlFinale = decodeURI(reponseDuRelais.headers.get("X-Banc-Url-Finale") || urlComplete);

          if (statut >= 200 && statut < 300) {
            let donnees = texteDeLaReponse;
            if (typeDeReponse === "json") {
              try {
                donnees = texteDeLaReponse === "" ? undefined : JSON.parse(texteDeLaReponse);
              } catch (erreurDeLecture) {
                repondreParUneErreurHttp(
                  CODES_D_ERREUR_DU_PLUGIN.POST_PROCESSING_FAILED,
                  "advanced-http: an error occured during post processing response: " +
                    erreurDeLecture.message,
                  urlFinale,
                  entetesDeReponse
                );
                return;
              }
            }
            ligneDuJournal.statut = statut;
            rappelSucces({ status: statut, url: urlFinale, headers: entetesDeReponse, data: donnees });
            return;
          }

          repondreParUneErreurHttp(statut, texteDeLaReponse, urlFinale, entetesDeReponse);
        });
      })
      .catch(function (erreur) {
        clearTimeout(minuterieDuDelaiDeLecture);
        if (erreur && erreur.name === "AbortError") {
          repondreParUnePanne(CODES_D_ERREUR_DU_PLUGIN.TIMEOUT, "Read timed out");
          return;
        }
        // Le serveur du banc lui-même ne répond pas (arrêté ?).
        // / The bench server itself does not answer.
        console.error("[banc] Le serveur du banc ne répond pas :", erreur);
        repondreParUnePanne(CODES_D_ERREUR_DU_PLUGIN.GENERIC, String(erreur && erreur.message));
      });

    return numeroDeCetteRequete;
  }

  const fauxPluginHttp = {
    sendRequest: envoyerUneRequete,

    get: function (url, parametres, entetes, rappelSucces, rappelEchec) {
      return envoyerUneRequete(
        url, { method: "get", params: parametres, headers: entetes }, rappelSucces, rappelEchec
      );
    },
    delete: function (url, parametres, entetes, rappelSucces, rappelEchec) {
      return envoyerUneRequete(
        url, { method: "delete", params: parametres, headers: entetes }, rappelSucces, rappelEchec
      );
    },
    head: function (url, parametres, entetes, rappelSucces, rappelEchec) {
      return envoyerUneRequete(
        url, { method: "head", params: parametres, headers: entetes }, rappelSucces, rappelEchec
      );
    },
    post: function (url, donnees, entetes, rappelSucces, rappelEchec) {
      return envoyerUneRequete(
        url, { method: "post", data: donnees, headers: entetes }, rappelSucces, rappelEchec
      );
    },
    put: function (url, donnees, entetes, rappelSucces, rappelEchec) {
      return envoyerUneRequete(
        url, { method: "put", data: donnees, headers: entetes }, rappelSucces, rappelEchec
      );
    },
    patch: function (url, donnees, entetes, rappelSucces, rappelEchec) {
      return envoyerUneRequete(
        url, { method: "patch", data: donnees, headers: entetes }, rappelSucces, rappelEchec
      );
    },

    setDataSerializer: function (serialiseur) {
      if (!TYPES_ACCEPTES_PAR_SERIALISEUR[serialiseur]) {
        throw new Error(MESSAGE_SERIALISEUR_INVALIDE + " urlencoded, json, utf8");
      }
      reglagesGlobauxDuPlugin.serialiseur = serialiseur;
    },
    getDataSerializer: function () {
      return reglagesGlobauxDuPlugin.serialiseur;
    },

    // setRequestTimeout règle les délais de connexion et de lecture (plugin).
    // / setRequestTimeout sets both connect and read timeouts.
    setRequestTimeout: function (delaiEnSecondes) {
      verifierLeDelai(delaiEnSecondes);
      reglagesGlobauxDuPlugin.delaiDeConnexionEnSecondes = delaiEnSecondes;
      reglagesGlobauxDuPlugin.delaiDeLectureEnSecondes = delaiEnSecondes;
    },
    getRequestTimeout: function () {
      return reglagesGlobauxDuPlugin.delaiDeLectureEnSecondes;
    },
    setConnectTimeout: function (delaiEnSecondes) {
      reglagesGlobauxDuPlugin.delaiDeConnexionEnSecondes = verifierLeDelai(delaiEnSecondes);
    },
    getConnectTimeout: function () {
      return reglagesGlobauxDuPlugin.delaiDeConnexionEnSecondes;
    },
    setReadTimeout: function (delaiEnSecondes) {
      reglagesGlobauxDuPlugin.delaiDeLectureEnSecondes = verifierLeDelai(delaiEnSecondes);
    },
    getReadTimeout: function () {
      return reglagesGlobauxDuPlugin.delaiDeLectureEnSecondes;
    },

    // Comme le plugin : setHeader(nom, valeur) ou setHeader(hote, nom, valeur).
    // « Cookie » est refusé, une valeur null retire l'en-tête.
    // / Like the plugin: Cookie refused, null value removes the header.
    setHeader: function () {
      let hote = "*";
      let nom = arguments[0];
      let valeur = arguments[1];
      if (arguments.length === 3) {
        hote = arguments[0];
        nom = arguments[1];
        valeur = arguments[2];
      }
      if (String(nom).toLowerCase() === "cookie") {
        throw new Error(MESSAGE_COOKIE_INTERDIT);
      }
      const typeDeLaValeurDonnee = typeDeLaValeur(valeur);
      if (typeDeLaValeurDonnee !== "String" && typeDeLaValeurDonnee !== "Null") {
        throw new Error(MESSAGE_VALEUR_D_ENTETE_INVALIDE);
      }
      reglagesGlobauxDuPlugin.entetesParHote[hote] = reglagesGlobauxDuPlugin.entetesParHote[hote] || {};
      if (valeur === null) {
        delete reglagesGlobauxDuPlugin.entetesParHote[hote][nom];
      } else {
        reglagesGlobauxDuPlugin.entetesParHote[hote][nom] = valeur;
      }
    },
    // Le plugin rend null quand l'hôte n'a aucun en-tête.
    // / The plugin returns null when the host has no header.
    getHeaders: function (hote) {
      return reglagesGlobauxDuPlugin.entetesParHote[hote || "*"] || null;
    },

    // Le relais du banc ignore déjà les certificats auto-signés du Lespass de dev.
    // / The bench relay already ignores self-signed dev certificates.
    setServerTrustMode: function (mode, rappelSucces) {
      if (typeof rappelSucces === "function") {
        setTimeout(rappelSucces, 0);
      }
    },
    setFollowRedirect: function () {},
    clearCookies: function () {},

    ErrorCode: CODES_D_ERREUR_DU_PLUGIN,
  };

  // =========================================================================
  // 4. Faux QRScanner
  // / Fake QRScanner
  // =========================================================================

  // Le rappel du `scan` en cours. Un seul à la fois, comme sur Android : un QR
  // présenté quand personne n'attend est ignoré.
  // / The pending scan callback. One at a time, like Android.
  let rappelDuScanEnAttente = null;

  const etatDuScanner = {
    prepare: false,
    affiche: false,
    apercuEnPause: false,
  };

  // Erreurs du plugin (errorCallback dans www.min.js du plugin).
  // / Plugin errors.
  const ERREUR_ACCES_CAMERA_REFUSE = {
    name: "CAMERA_ACCESS_DENIED",
    code: 1,
    _message: "The user denied camera access.",
  };
  const ERREUR_CAMERA_INDISPONIBLE = {
    name: "CAMERA_UNAVAILABLE",
    code: 5,
    _message: "The camera is unavailable.",
  };
  const ERREUR_SCAN_ANNULE = { name: "SCAN_CANCELED", code: 6, _message: "Scan was canceled." };
  const ERREUR_LAMPE_INDISPONIBLE = {
    name: "LIGHT_UNAVAILABLE",
    code: 7,
    _message: "The device light is unavailable.",
  };

  // Rend l'erreur de caméra simulée, ou null si la caméra marche.
  // / Returns the simulated camera error, or null.
  function erreurDeCameraSimulee() {
    if (etatDeLaCamera() === "refusee") {
      return ERREUR_ACCES_CAMERA_REFUSE;
    }
    if (etatDeLaCamera() === "indisponible") {
      return ERREUR_CAMERA_INDISPONIBLE;
    }
    return null;
  }

  // Forme du statut rendu par le plugin (convertStatus dans www.min.js du plugin).
  // / Status shape returned by the plugin.
  function statutDuScanner() {
    const cameraRefusee = etatDeLaCamera() === "refusee";
    return {
      authorized: !cameraRefusee,
      denied: cameraRefusee,
      restricted: false,
      prepared: etatDuScanner.prepare,
      scanning: rappelDuScanEnAttente !== null,
      previewing: etatDuScanner.prepare && !etatDuScanner.apercuEnPause,
      showing: etatDuScanner.affiche,
      lightEnabled: false,
      canOpenSettings: false,
      canEnableLight: false,
      canChangeCamera: false,
      currentCamera: 0,
    };
  }

  // Le plugin rappelle toujours plus tard, jamais pendant l'appel. On fait pareil.
  // / The plugin always calls back later, never during the call.
  function rappelerPlusTard(rappel, premierArgument, secondArgument) {
    if (typeof rappel !== "function") {
      return;
    }
    setTimeout(function () {
      rappel(premierArgument, secondArgument);
    }, 0);
  }

  const fauxQRScanner = {
    prepare: function (rappel) {
      noterDansLeJournalDuScanner("prepare");
      const erreurDeCamera = erreurDeCameraSimulee();
      if (erreurDeCamera) {
        rappelerPlusTard(rappel, erreurDeCamera);
        return;
      }
      etatDuScanner.prepare = true;
      rappelerPlusTard(rappel, null, statutDuScanner());
    },

    scan: function (rappel) {
      if (!rappel) {
        throw new Error("No callback provided to scan method.");
      }
      noterDansLeJournalDuScanner("scan");
      // Sur Android, scan() prépare la caméra si besoin : une caméra refusée ou
      // indisponible fait échouer le scan.
      // / On Android scan() prepares the camera: a denied camera fails the scan.
      const erreurDeCamera = erreurDeCameraSimulee();
      if (erreurDeCamera) {
        rappelerPlusTard(rappel, erreurDeCamera);
        return;
      }
      etatDuScanner.prepare = true;
      rappelDuScanEnAttente = rappel;
      console.info("[banc] Le scanner attend un QR. Console : simulerScanQr('contenu du QR')");
    },

    // Sur Android, cancelScan n'appelle JAMAIS son propre rappel. Seul le scan en
    // cours reçoit SCAN_CANCELED.
    // / On Android cancelScan never calls its own callback; the pending scan gets SCAN_CANCELED.
    cancelScan: function () {
      noterDansLeJournalDuScanner("cancelScan");
      const rappelAnnule = rappelDuScanEnAttente;
      rappelDuScanEnAttente = null;
      if (rappelAnnule) {
        rappelerPlusTard(rappelAnnule, ERREUR_SCAN_ANNULE);
      }
    },

    // destroy() oublie le scan en cours SANS l'appeler (comme Android).
    // / destroy() drops the pending scan WITHOUT calling it (like Android).
    destroy: function (rappel) {
      noterDansLeJournalDuScanner("destroy");
      rappelDuScanEnAttente = null;
      etatDuScanner.prepare = false;
      etatDuScanner.affiche = false;
      etatDuScanner.apercuEnPause = false;
      rappelerPlusTard(rappel, statutDuScanner());
    },

    show: function (rappel) {
      noterDansLeJournalDuScanner("show");
      etatDuScanner.affiche = true;
      rappelerPlusTard(rappel, statutDuScanner());
    },
    hide: function (rappel) {
      noterDansLeJournalDuScanner("hide");
      etatDuScanner.affiche = false;
      rappelerPlusTard(rappel, statutDuScanner());
    },
    pausePreview: function (rappel) {
      noterDansLeJournalDuScanner("pausePreview");
      etatDuScanner.apercuEnPause = true;
      rappelerPlusTard(rappel, statutDuScanner());
    },
    resumePreview: function (rappel) {
      noterDansLeJournalDuScanner("resumePreview");
      etatDuScanner.apercuEnPause = false;
      rappelerPlusTard(rappel, statutDuScanner());
    },
    getStatus: function (rappel) {
      if (!rappel) {
        throw new Error("No callback provided to getStatus method.");
      }
      rappelerPlusTard(rappel, statutDuScanner());
    },
    enableLight: function (rappel) {
      noterDansLeJournalDuScanner("enableLight");
      rappelerPlusTard(rappel, ERREUR_LAMPE_INDISPONIBLE);
    },
    disableLight: function (rappel) {
      noterDansLeJournalDuScanner("disableLight");
      rappelerPlusTard(rappel, ERREUR_LAMPE_INDISPONIBLE);
    },
    useCamera: function (indexDeLaCamera, rappel) {
      noterDansLeJournalDuScanner("useCamera", { camera: indexDeLaCamera });
      rappelerPlusTard(rappel, null, statutDuScanner());
    },
    useBackCamera: function (rappel) {
      noterDansLeJournalDuScanner("useCamera", { camera: 0 });
      rappelerPlusTard(rappel, null, statutDuScanner());
    },
    useFrontCamera: function (rappel) {
      noterDansLeJournalDuScanner("useCamera", { camera: 1 });
      rappelerPlusTard(rappel, null, statutDuScanner());
    },
    openSettings: function (rappel) {
      noterDansLeJournalDuScanner("openSettings");
      rappelerPlusTard(rappel, null, statutDuScanner());
    },
  };

  /**
   * Présente un QR au scanner, comme si la caméra le lisait.
   * Rend true si l'app attendait un QR, false sinon (le QR est alors ignoré).
   * / Presents a QR to the scanner. Returns false (QR ignored) if no scan is pending.
   *
   * @param {string} contenuDuQr - le texte du QR (URL d'appairage, contenu d'un billet…)
   */
  window.simulerScanQr = function (contenuDuQr) {
    if (rappelDuScanEnAttente === null) {
      noterDansLeJournalDuScanner("qr-ignore", { contenu: contenuDuQr });
      console.warn("[banc] QR ignoré : l'app n'attend pas de QR (aucun scan en cours).");
      return false;
    }
    const rappel = rappelDuScanEnAttente;
    rappelDuScanEnAttente = null;
    noterDansLeJournalDuScanner("qr-presente", { contenu: contenuDuQr });
    rappelerPlusTard(rappel, null, contenuDuQr);
    return true;
  };

  /**
   * Le QR reste devant la caméra pendant `secondes` : comme le décodeur ZXing, il est
   * lu de nouveau à chaque fois que l'app relance un scan.
   * Rend une promesse du nombre de lectures.
   * / The QR stays in front of the camera; it is read again on every new scan (like ZXing).
   */
  window.simulerQrEnContinu = function (contenuDuQr, secondes) {
    return new Promise(function (resoudre) {
      let nombreDeLectures = 0;
      const finEnMillisecondes = Date.now() + secondes * 1000;
      const minuterie = setInterval(function () {
        if (Date.now() >= finEnMillisecondes) {
          clearInterval(minuterie);
          resoudre(nombreDeLectures);
          return;
        }
        if (rappelDuScanEnAttente !== null) {
          window.simulerScanQr(contenuDuQr);
          nombreDeLectures = nombreDeLectures + 1;
        }
      }, 100);
    });
  };

  // Comme le bouton « retour » pendant un scan : le scan en cours reçoit SCAN_CANCELED.
  // / Like cancelling the scan: the pending scan gets SCAN_CANCELED.
  window.simulerAnnulationScan = function () {
    fauxQRScanner.cancelScan();
  };

  window.simulerCameraRefusee = function (actif) {
    const refusee = actif === undefined ? true : actif;
    sessionStorage.setItem(CLE_ETAT_DE_LA_CAMERA, refusee ? "refusee" : "ok");
  };

  window.simulerCameraIndisponible = function (actif) {
    const indisponible = actif === undefined ? true : actif;
    sessionStorage.setItem(CLE_ETAT_DE_LA_CAMERA, indisponible ? "indisponible" : "ok");
  };

  window.bancScanEnAttente = function () {
    return rappelDuScanEnAttente !== null;
  };

  // =========================================================================
  // 5. window.cordova et l'événement deviceready
  // / window.cordova and the deviceready event
  // =========================================================================

  // `cordova` existe dès le chargement de cordova.js. Les plugins, eux, sont branchés
  // juste avant deviceready : un script qui lit QRScanner trop tôt le voit absent,
  // comme sur le téléphone.
  // / `cordova` exists at load; plugins are attached just before deviceready.
  window.cordova = {
    platformId: "android",
    version: "banc-de-test",
    plugin: {},
  };

  // Cordova garde `deviceready` « collant » : un écouteur ajouté après l'envoi est
  // appelé quand même. Sans ça, un script chargé tard ne démarrerait jamais.
  // / Cordova keeps deviceready "sticky": late listeners still get called.
  let devicereadyDejaEnvoye = false;
  const ajouterUnEcouteurDOrigine = document.addEventListener.bind(document);
  document.addEventListener = function (typeDEvenement, ecouteur, options) {
    ajouterUnEcouteurDOrigine(typeDEvenement, ecouteur, options);
    if (typeDEvenement === "deviceready" && devicereadyDejaEnvoye) {
      setTimeout(function () {
        if (typeof ecouteur === "function") {
          ecouteur(new Event("deviceready"));
        } else if (ecouteur && typeof ecouteur.handleEvent === "function") {
          ecouteur.handleEvent(new Event("deviceready"));
        }
      }, 0);
    }
  };

  // Comme Cordova : deviceready part après le chargement du DOM, donc après les
  // scripts de la page.
  // / Like Cordova: deviceready fires after the DOM is loaded, after page scripts.
  function brancherLesPluginsPuisEnvoyerDeviceready() {
    setTimeout(function () {
      window.cordova.plugin.http = fauxPluginHttp;
      window.QRScanner = fauxQRScanner;
      devicereadyDejaEnvoye = true;
      document.dispatchEvent(new Event("deviceready"));
    }, 0);
  }
  if (document.readyState === "loading") {
    ajouterUnEcouteurDOrigine("DOMContentLoaded", brancherLesPluginsPuisEnvoyerDeviceready);
  } else {
    brancherLesPluginsPuisEnvoyerDeviceready();
  }
})();
