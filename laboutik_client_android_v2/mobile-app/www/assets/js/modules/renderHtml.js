import { goServer, confirmDeleteServer, clearFieldMessage, getDevicesStatus } from "./utils.js"

/**
 * Ouvre l'écran d'appairage, remis à neuf.
 * / Opens the pairing screen in a clean state.
 *
 * LOCALISATION : laboutik_client_android_v2/mobile-app/www/assets/js/modules/renderHtml.js
 *
 * Appelée par le bouton « Ajouter un lieu ».
 * L'adresse du serveur repart de la valeur enregistrée : une saisie abandonnée est oubliée.
 */
function showInputPinCode() {
  document.querySelector('#pin-code').value = ''
  document.querySelector('#update-server-pin-code').value = state.server_pin_code
  clearFieldMessage('#pin-code', '#pin-code-message')
  clearFieldMessage('#update-server-pin-code', '#retour-server-pin-code')
  // referme les réglages avancés
  // / closes the advanced settings
  document.querySelector('.reglages-avances').open = false
  document.querySelector('.content-input').style.display = 'flex'
}

/**
 * Passe l'écran des périphériques et affiche la liste des lieux.
 * / Skips the devices screen and shows the places list.
 *
 * LOCALISATION : laboutik_client_android_v2/mobile-app/www/assets/js/modules/renderHtml.js
 *
 * Appelée par le bouton « Lancer quand même » de l'écran des périphériques.
 * Le NFC n'est plus indispensable : une caisse peut s'ouvrir sans carte.
 * Le choix dure jusqu'à la fermeture de l'application. Il n'est pas enregistré.
 */
function launchAnyway() {
  state.launchAnyway = true
  renderHtml(state)
}

function exitApp() {
  navigator.app.exitApp()
}

/**
 * Ouvre une page des réglages Android. Si Android refuse, un message le dit.
 * / Opens an Android settings page. Shows a message if Android refuses.
 * @param {string} pluginMethod - openWifiSettings|openNfcSettings
 */
async function openAndroidSettings(pluginMethod) {
  const message = document.querySelector('#peripheriques-message')
  message.innerText = ''
  try {
    await ConnectivityPlugin[pluginMethod]()
  } catch (error) {
    message.innerText = "Les réglages ne s'ouvrent pas. Ouvrez vous-même les réglages Android."
  }
}

/**
 * Bloc « réseau » de l'écran des périphériques.
 * / Network block of the devices screen.
 */
function networkBlock() {
  return `
    <section class="bloc" data-testid="peripheriques-reseau">
      <span class="bloc__icone bloc__icone--reseau" aria-hidden="true"></span>
      <h2 class="bloc__titre">Pas de connexion internet</h2>
      <p class="bloc__texte">La caisse a besoin d'internet. Activez le Wi-Fi ou les données mobiles.</p>
      <button type="button" class="bouton bouton--secondaire bt-settings-network" data-testid="peripheriques-reglages-reseau">Ouvrir les réglages Wi-Fi</button>
    </section>`
}

/**
 * Bloc « NFC » de l'écran des périphériques.
 * / NFC block of the devices screen.
 * @param {string} nfcStatus - valeurs du plugin nfc-reader : 'disable', 'no nfc' ;
 * 'error' quand le plugin ne répond pas (utils.js : getDevicesStatus)
 */
function nfcBlock(nfcStatus) {
  if (nfcStatus === 'disable') {
    return `
    <section class="bloc" data-testid="peripheriques-nfc">
      <span class="bloc__icone bloc__icone--nfc" aria-hidden="true"></span>
      <h2 class="bloc__titre">Le NFC est éteint</h2>
      <p class="bloc__texte">Le NFC sert à lire les cartes. Allumez-le dans les réglages.</p>
      <button type="button" class="bouton bouton--secondaire bt-settings-nfc" data-testid="peripheriques-reglages-nfc">Ouvrir les réglages NFC</button>
    </section>`
  }
  if (nfcStatus === 'no nfc') {
    return `
    <section class="bloc" data-testid="peripheriques-nfc">
      <span class="bloc__icone bloc__icone--nfc" aria-hidden="true"></span>
      <h2 class="bloc__titre">Pas de lecteur de cartes</h2>
      <p class="bloc__texte">Cet appareil n'a pas de NFC. Il ne peut pas lire les cartes. Vous pouvez quand même ouvrir la caisse.</p>
    </section>`
  }
  return `
    <section class="bloc" data-testid="peripheriques-nfc">
      <span class="bloc__icone bloc__icone--nfc" aria-hidden="true"></span>
      <h2 class="bloc__titre">Le lecteur de cartes ne répond pas</h2>
      <p class="bloc__texte">Fermez l'application, puis ouvrez-la à nouveau.</p>
    </section>`
}

/**
 * Écran des périphériques : dit ce qui manque et comment le régler.
 * / Devices screen: says what is missing and how to fix it.
 */
function renderDevicesStatus(state) {
  let blocks = ''
  if (state.networkStatus !== 'available') {
    blocks += networkBlock()
  }
  if (state.nfcStatus !== 'available') {
    blocks += nfcBlock(state.nfcStatus)
  }

  document.querySelector('main').innerHTML = `
  <div class="ecran" data-testid="peripheriques-ecran">
    <h1 class="ecran__titre">L'appareil n'est pas prêt</h1>
    ${blocks}
    <p id="peripheriques-message" class="champ__message champ__message--erreur" role="alert"></p>
    <button type="button" class="bouton bouton--principal bt-check-again" data-testid="peripheriques-verifier">Vérifier à nouveau</button>
    <button type="button" class="bouton bouton--secondaire bt-launch-anyway" data-testid="bt-launch-anyway">Lancer quand même</button>
    <button type="button" class="bouton bouton--discret bt-exit-app" data-testid="peripheriques-quitter">Quitter l'application</button>
  </div>`

  document.querySelector('.bt-check-again').addEventListener('click', getDevicesStatus)
  document.querySelector('.bt-launch-anyway').addEventListener('click', launchAnyway)
  document.querySelector('.bt-exit-app').addEventListener('click', exitApp)

  // ces deux boutons n'existent que si le bloc correspondant est affiché
  // / these two buttons only exist when their block is shown
  const networkButton = document.querySelector('.bt-settings-network')
  if (networkButton !== null) {
    networkButton.addEventListener('click', () => openAndroidSettings('openWifiSettings'))
  }
  const nfcButton = document.querySelector('.bt-settings-nfc')
  if (nfcButton !== null) {
    nfcButton.addEventListener('click', () => openAndroidSettings('openNfcSettings'))
  }
}

/**
 * Liste des lieux reliés à cet appareil.
 * / List of the places linked to this device.
 *
 * Un lieu est désigné par sa position dans state.servers (data-index), jamais par son nom :
 * deux lieux peuvent avoir chacun un appareil nommé « Caisse 1 ».
 * / A place is identified by its position, never by its name: names are not unique.
 */
function renderServers(state) {
  let blocks = ''
  state.servers.forEach((server, index) => {
    blocks += `
    <section class="bloc lieu" data-testid="lieux-lieu">
      <h2 class="bloc__titre lieu__nom"></h2>
      <p class="bloc__texte lieu__adresse"></p>
      <p class="champ__message champ__message--erreur lieu__message" role="alert"></p>
      <button type="button" class="bouton bouton--principal bt-go-server" data-index="${index}" data-testid="lieux-ouvrir">Ouvrir</button>
      <button type="button" class="bouton bouton--discret bt-delete-server" data-index="${index}" data-testid="lieux-supprimer">Supprimer</button>
    </section>`
  })

  let addButtonStyle = 'bouton--secondaire'
  if (state.servers.length === 0) {
    addButtonStyle = 'bouton--principal'
    blocks = `
    <section class="bloc" data-testid="lieux-vide">
      <h2 class="bloc__titre">Aucun lieu pour le moment</h2>
      <p class="bloc__texte">Pour commencer, ajoutez un lieu. Il vous faut un code PIN à 6 chiffres.</p>
    </section>`
  }

  document.querySelector('main').innerHTML = `
  <div class="ecran" data-testid="lieux-ecran">
    <h1 class="ecran__titre">Vos lieux</h1>
    ${blocks}
    <button type="button" class="bouton ${addButtonStyle} bt-add-server" data-testid="lieux-ajouter">Ajouter un lieu</button>
  </div>`

  // Le nom et l'adresse viennent du serveur : textContent les écrit comme du texte, jamais
  // comme du HTML.
  // / Name and address come from the server: written as text, never as HTML.
  document.querySelectorAll('.lieu').forEach((element, index) => {
    const server = state.servers[index]
    const hostname = new URL(server.server_url).hostname
    element.querySelector('.lieu__nom').textContent = server.device_name
    element.querySelector('.lieu__adresse').textContent = hostname
    element.querySelector('.bt-go-server').setAttribute('aria-label', `Ouvrir ${server.device_name}, ${hostname}`)
    element.querySelector('.bt-delete-server').setAttribute('aria-label', `Supprimer ${server.device_name}, ${hostname}`)
    element.querySelector('.bt-go-server').addEventListener('click', goServer)
    element.querySelector('.bt-delete-server').addEventListener('click', confirmDeleteServer)
  })
  document.querySelector('.bt-add-server').addEventListener('click', showInputPinCode)
}

/**
 * Écran d'erreur : le fichier de réglages de l'application est illisible.
 * / Error screen: the app's settings file cannot be read.
 *
 * Appelée au démarrage par index.js. On n'affiche surtout pas une liste vide : ajouter un
 * lieu écraserait le fichier, donc les lieux déjà reliés.
 * / Never show an empty list here: adding a place would overwrite the file.
 */
export function renderConfigError() {
  document.querySelector('main').innerHTML = `
  <div class="ecran" data-testid="erreur-reglages">
    <h1 class="ecran__titre">L'application ne peut pas démarrer</h1>
    <section class="bloc">
      <p class="bloc__texte">L'application n'arrive pas à lire ses réglages.</p>
      <p class="bloc__texte">1. Fermez l'application, puis ouvrez-la à nouveau.</p>
      <p class="bloc__texte">2. Si le problème continue, désinstallez l'application, puis installez-la à nouveau. Il faudra un nouveau code PIN pour chaque lieu.</p>
    </section>
    <button type="button" class="bouton bouton--principal bt-exit-app" data-testid="erreur-quitter">Quitter l'application</button>
  </div>`
  document.querySelector('.bt-exit-app').addEventListener('click', exitApp)
}

/**
 * Affiche l'écran des périphériques s'il manque quelque chose, sinon la liste des lieux.
 * / Shows the devices screen if something is missing, otherwise the places list.
 */
export function renderHtml(state) {
  const devicesStatusOk = state.networkStatus === 'available' && state.nfcStatus === 'available'
  // state.launchAnyway est vrai après un clic sur « Lancer quand même »
  // / state.launchAnyway is true after a click on "Lancer quand même"
  if (devicesStatusOk === false && state.launchAnyway !== true) {
    renderDevicesStatus(state)
  } else {
    renderServers(state)
  }
}
