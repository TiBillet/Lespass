/**
 * Imprime sur les imprimantes du reseau local, depuis la tablette.
 * / Prints on local network printers, from the tablet.
 *
 * LOCALISATION : laboutik/static/js/impressionReseauLocal.js
 * Charge par laboutik/templates/laboutik/base.html, sur tous les appareils.
 *
 * Seule l'application Android a le plugin qui imprime. Un autre appareil appaire (un
 * Raspberry Pi) ouvre quand meme le canal : il signale l'echec, et la caisse est alertee.
 * / Only the Android app can print. Other paired devices report the failure.
 *
 * FLUX :
 * serveur (laboutik/printing/reseau_local.py) -> WebSocket ws/impression-reseau/
 * -> file d'attente -> plugin Android ImprimanteReseauPlugin -> imprimante.
 * Un echec repart au serveur, qui affiche l'alerte sur les caisses.
 *
 * Le serveur prepare les octets exacts. Ce fichier ne connait aucun langage d'imprimante.
 * / The server builds the exact bytes; this file knows no printer language.
 */

const SECONDES_AVANT_RECONNEXION_IMPRESSION = 3
const NOMBRE_D_ESSAIS_IMPRESSION_RESEAU = 3
const SECONDES_ENTRE_DEUX_ESSAIS_IMPRESSION = 2

let socketImpressionReseau = null

// Les tickets sortent un par un : deux connexions en meme temps vers la meme imprimante
// melangeraient les tickets, ou la seconde serait refusee.
// / Tickets go one at a time: an ESC/POS printer takes a single connection.
let dernierTicketDeLaFile = Promise.resolve()

function attendreDesSecondes(secondes) {
  return new Promise((resolve) => setTimeout(resolve, secondes * 1000))
}

/**
 * Envoie un ticket a l'imprimante, avec plusieurs essais.
 * / Sends a ticket to the printer, with several attempts.
 *
 * On recommence SEULEMENT si la connexion n'a pas pu s'ouvrir (erreur « CONNEXION »).
 * Apres, des octets sont peut-etre deja partis : recommencer sortirait le ticket deux fois.
 * / Retry ONLY when the connection never opened: later, it could print twice.
 */
async function envoyerLeTicketALImprimante(travail) {
  if (typeof ImprimanteReseauPlugin === 'undefined') {
    throw new Error('Cet appareil ne sait pas imprimer sur le reseau local : plugin ImprimanteReseauPlugin absent')
  }
  for (let essai = 1; essai <= NOMBRE_D_ESSAIS_IMPRESSION_RESEAU; essai++) {
    try {
      await ImprimanteReseauPlugin.envoyerDesOctets(
        travail.adresse_ip,
        travail.port,
        travail.octets_en_base64,
        travail.attend_une_reponse_http
      )
      return
    } catch (erreur) {
      const connexionImpossible = String(erreur).startsWith('CONNEXION')
      const dernierEssai = essai === NOMBRE_D_ESSAIS_IMPRESSION_RESEAU
      if (!connexionImpossible || dernierEssai) {
        throw erreur
      }
      await attendreDesSecondes(SECONDES_ENTRE_DEUX_ESSAIS_IMPRESSION)
    }
  }
}

async function imprimerPuisSignalerUnEchec(travail) {
  try {
    await envoyerLeTicketALImprimante(travail)
  } catch (erreur) {
    console.error('-> impression reseau local,', erreur)
    const socketOuvert = socketImpressionReseau?.readyState === WebSocket.OPEN
    if (socketOuvert) {
      socketImpressionReseau.send(JSON.stringify({
        type: 'echec_d_impression',
        nom_de_l_imprimante: travail.nom_de_l_imprimante,
        nom_de_la_table: travail.nom_de_la_table,
        erreur: String(erreur)
      }))
    }
  }
}

function ouvrirLeCanalImpressionReseau() {
  socketImpressionReseau = new WebSocket(`wss://${window.location.host}/ws/impression-reseau/`)

  socketImpressionReseau.addEventListener('message', (event) => {
    const travail = JSON.parse(event.data)
    if (travail.action !== 'imprimer_sur_le_reseau') {
      return
    }
    dernierTicketDeLaFile = dernierTicketDeLaFile.then(() => imprimerPuisSignalerUnEchec(travail))
  })

  // « close » arrive aussi apres une erreur : une seule reconnexion, ici.
  // / "close" also fires after an error: reconnect only here.
  socketImpressionReseau.addEventListener('close', () => {
    setTimeout(ouvrirLeCanalImpressionReseau, SECONDES_AVANT_RECONNEXION_IMPRESSION * 1000)
  })
}

// `state` vient de base.html (laboutik/views.py:_construire_state).
// / `state` comes from base.html.
function ouvrirLeCanalSiCetAppareilEstUnTerminal() {
  if (state.imprime_sur_le_reseau_local === true) {
    ouvrirLeCanalImpressionReseau()
  }
}

// Dans l'application Android, les plugins n'existent qu'apres « deviceready ». Cordova
// n'envoie jamais cet evenement sur un autre appareil : on ouvre alors tout de suite.
// / Android plugins exist only after "deviceready", which never fires elsewhere.
if (state.typeApp === 'cordova') {
  document.addEventListener('deviceready', ouvrirLeCanalSiCetAppareilEstUnTerminal)
} else {
  ouvrirLeCanalSiCetAppareilEstUnTerminal()
}
