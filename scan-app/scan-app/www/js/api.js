/**
 * REQUÊTES VERS LE SERVEUR LESPASS
 * / Requests to the Lespass server
 *
 * LOCALISATION : scan-app/scan-app/www/js/api.js
 *
 * Toutes les requêtes de l'application passent par envoyerUneRequete().
 * Elle utilise le plugin cordova.plugin.http (code natif Android) :
 * - pas de CORS (la requête ne part pas de la WebView) ;
 * - un délai maximum de 8 secondes, pour ne jamais attendre sans fin ;
 * - le JSON est lu sans jamais planter (lireJsonSansPlanter, decisions.js).
 * / Every request goes through the native HTTP plugin, with an 8 s timeout.
 *
 * DÉPENDANCES : decisions.js (lireJsonSansPlanter, phraseDuCode), chargé avant.
 * Utilisé par : events.js, list.js, pairing.js, scanner.js, synchro.js, compteur.js,
 * changer-lieu.js (fabriquerLeMessageCleRefusee : events.js, list.js, scanner.js).
 */

/**
 * Délai maximum d'une requête, en secondes (unité du plugin cordova.plugin.http).
 * / Maximum duration of a request, in seconds (the plugin's unit).
 */
const DELAI_MAXIMUM_DES_REQUETES_EN_SECONDES = 8;

/**
 * Envoie une requête au serveur et attend sa réponse.
 * / Sends a request to the server and waits for its answer.
 *
 * Ne lève jamais d'erreur. La réponse a toujours la même forme :
 * - statutHttp : le statut HTTP, ou un nombre négatif si la requête n'est pas
 *   arrivée (-4 = délai dépassé, -6 = pas connecté…) ;
 * - donnees : le JSON lu, ou null s'il est illisible (portail wifi, page HTML).
 * / Never throws. Always returns {statutHttp, donnees}.
 *
 * @param {string} methode - "get" ou "post"
 * @param {string} url - adresse complète
 * @param {Object|null} corps - corps JSON d'un POST (null pour un GET)
 * @param {boolean} avecLaCleDeLAppareil - ajoute "Authorization: Api-Key <clé>"
 * @returns {Promise<{statutHttp: number, donnees: (Object|Array|null)}>}
 */
function envoyerUneRequete(methode, url, corps, avecLaCleDeLAppareil) {
  return new Promise(function (resoudre) {
    const pluginHttpDisponible =
      window.cordova && window.cordova.plugin && window.cordova.plugin.http;
    if (!pluginHttpDisponible) {
      console.error("cordova.plugin.http absent : lancez l'application sur un téléphone.");
      resoudre({ statutHttp: -1, donnees: null });
      return;
    }

    // Une requête ne répond qu'une fois : la première réponse gagne (celle du
    // serveur, ou celle de notre minuterie de 8 s).
    // / A request answers once: the first answer wins (server or our 8 s timer).
    let laReponseEstDejaDonnee = false;
    let numeroDeLaRequeteDuPlugin = null;
    let minuterieDuDelaiMaximum = null;

    function repondreUneSeuleFois(reponse) {
      if (laReponseEstDejaDonnee) {
        return;
      }
      laReponseEstDejaDonnee = true;
      clearTimeout(minuterieDuDelaiMaximum);
      resoudre(reponse);
    }

    const enTetes = { Accept: "application/json" };
    if (avecLaCleDeLAppareil) {
      enTetes.Authorization = "Api-Key " + (localStorage.getItem("apiKey") || "");
    }

    const optionsDeLaRequete = {
      method: methode,
      headers: enTetes,
      serializer: "json",
      timeout: DELAI_MAXIMUM_DES_REQUETES_EN_SECONDES,
      connectTimeout: DELAI_MAXIMUM_DES_REQUETES_EN_SECONDES,
      readTimeout: DELAI_MAXIMUM_DES_REQUETES_EN_SECONDES,
    };
    if (methode === "post") {
      optionsDeLaRequete.data = corps || {};
    }

    // Réponse 2xx : le corps est dans response.data.
    // / 2xx answer: the body is in response.data.
    function quandLaReponseArrive(reponse) {
      repondreUneSeuleFois({
        statutHttp: reponse.status,
        donnees: lireJsonSansPlanter(reponse.data),
      });
    }

    // Réponse 4xx/5xx : le corps est dans erreur.error.
    // Pas de réponse : statut négatif, erreur.error contient la raison.
    // / 4xx/5xx: body in error.error. No answer: negative status.
    function quandLaRequeteEchoue(erreur) {
      let statutHttp = -1;
      if (erreur && typeof erreur.status === "number") {
        statutHttp = erreur.status;
      }
      let corpsDeLErreur = null;
      if (erreur && typeof erreur.error === "string") {
        corpsDeLErreur = erreur.error;
      }
      repondreUneSeuleFois({
        statutHttp: statutHttp,
        donnees: lireJsonSansPlanter(corpsDeLErreur),
      });
    }

    // Minuterie de 8 s comptée ici, en JavaScript. INDISPENSABLE : le plugin Android
    // ne transmet au code natif que les délais de connexion et de lecture. Un serveur
    // qui envoie sa réponse goutte à goutte ne déclenche aucun des deux, et la requête
    // pourrait attendre sans fin. À 8 s, on répond « délai dépassé » (-4, comme le
    // plugin) et on demande au plugin d'abandonner la requête s'il sait le faire.
    // / JS 8 s timer: the plugin only applies connect/read timeouts natively.
    minuterieDuDelaiMaximum = setTimeout(function () {
      const lePluginSaitAbandonner =
        typeof window.cordova.plugin.http.abort === "function" &&
        numeroDeLaRequeteDuPlugin !== null &&
        numeroDeLaRequeteDuPlugin !== undefined;
      if (lePluginSaitAbandonner) {
        try {
          window.cordova.plugin.http.abort(numeroDeLaRequeteDuPlugin, function () {}, function () {});
        } catch (erreurDAbandon) {
          console.warn("Abandon de la requête impossible :", erreurDAbandon);
        }
      }
      repondreUneSeuleFois({ statutHttp: -4, donnees: null });
    }, DELAI_MAXIMUM_DES_REQUETES_EN_SECONDES * 1000);

    try {
      numeroDeLaRequeteDuPlugin = window.cordova.plugin.http.sendRequest(
        url,
        optionsDeLaRequete,
        quandLaReponseArrive,
        quandLaRequeteEchoue
      );
    } catch (erreurDuPlugin) {
      // Le plugin refuse une option ou une adresse mal formée.
      // / The plugin rejects an option or a malformed URL.
      console.error("Requête refusée par le plugin HTTP :", erreurDuPlugin);
      repondreUneSeuleFois({ statutHttp: -1, donnees: null });
    }
  });
}

/**
 * Lit l'adresse du serveur, la clé et l'événement choisi.
 * / Reads the server address, the key and the chosen event.
 *
 * @returns {{apiBaseUrl: string|null, apiKey: string|null, eventUuid: string|null}}
 */
function lireLaConfigurationDeLAppareil() {
  return {
    apiBaseUrl: localStorage.getItem("apiBaseUrl"),
    apiKey: localStorage.getItem("apiKey"),
    eventUuid: localStorage.getItem("selectedEventUuid"),
  };
}

/**
 * Dit si le serveur de ce lieu a les routes de la version 1.2.
 * / Tells whether this venue's server has the 1.2 routes.
 *
 * events.js écrit "serveurScanV12" = apiBaseUrl quand GET /scan/events/ répond 200,
 * et l'efface quand la route répond 404. La valeur est liée à l'adresse : après un
 * appairage dans un autre lieu, il faut recharger la liste pour savoir.
 * / Set by events.js when /scan/events/ answers 200; tied to apiBaseUrl.
 *
 * @returns {boolean}
 */
function leServeurEstEnVersion12() {
  const apiBaseUrl = localStorage.getItem("apiBaseUrl");
  return apiBaseUrl !== null && localStorage.getItem("serveurScanV12") === apiBaseUrl;
}

/**
 * Fabrique le bandeau « clé refusée » avec un bouton pour refaire l'appairage.
 * / Builds the "key refused" banner with a button to pair again.
 *
 * Affiché quand une route /scan/* répond 403. On n'efface JAMAIS la clé ni les
 * billets en attente d'office : un pare-feu peut aussi répondre 403.
 * La clé n'est remplacée qu'après un nouvel appairage réussi (pairing.js).
 * / Shown on a 403; the key and pending tickets are never wiped automatically.
 *
 * DÉPENDANCE : fabriquerUnBandeau (index.js).
 *
 * @param {string} prefixeDataTestid - ex. "scanner", "events", "list"
 * @returns {HTMLElement}
 */
function fabriquerLeMessageCleRefusee(prefixeDataTestid) {
  return fabriquerUnBandeau({
    type: "erreur",
    titre: "Clé de l'appareil refusée",
    texte: phraseDuCode("app_api_key_refused"),
    testid: prefixeDataTestid + "-cle-refusee",
    action: {
      texte: "Refaire l'appairage",
      icone: "scan",
      testid: prefixeDataTestid + "-btn-refaire-appairage",
      quandOnClique: function () {
        window.location.href = "pairing.html";
      },
    },
  });
}
