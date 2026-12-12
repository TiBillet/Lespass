import { putLog } from './utils.js'
import { goServer, confirmDeleteServer } from "./utils.js"

function showInputPinCode() {
  // putLog('info', '-> showInputPinCode')
  // efface un ancien contenu de pin-code
  document.querySelector('#pin-code').value = ''
  // affiche l'interface "add palce"
  document.querySelector('.content-input').style.display = 'flex'
  // actualise le serveur discovery en cours
  document.querySelector('#label-server-pin-code').innerText = state.server_pin_code
  // insert dans le input permettant l'édition du serveur discovery le serveur en cours
  document.querySelector('#update-server-pin-code').value = state.server_pin_code
   // efface les élément permetant l'édition du serveur discovery
  document.querySelector('.input-server-pin-code').style.display = 'none'
  // supprime un ancien message de pin-code erroné
  document.querySelector('#pin-code-message').innerText = ''
  // supprime un ancien message de serveur discovery erroné
  document.querySelector('#retour-server-pin-code').innerText = ''
  // affiche l'ui serveur dicovery
  document.querySelector('.infos-server-pin-code').style.display = 'flex'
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

export function renderHtml(state) {
  let content = '', manage = ''
  const devicesStatusOk = state.networkStatus === 'available' && state.nfcStatus === 'available'
  // state.launchAnyway est vrai après un clic sur « Lancer quand même »
  // / state.launchAnyway is true after a click on "Lancer quand même"
  if (devicesStatusOk === false && state.launchAnyway !== true) {
    manage = 'devicesStatus'
    content += '<div class="status-body">'
    // network disable
    if (state.networkStatus !== 'available') {
      content += `
    <div class="status-item">
      <div class="status-messages">
        <div class="status-messages-icon">
          <img src="http://localhost/assets/images/no-network.svg" />
        </div>
        <div class="status-messages-info">
          <div class="BF-ligne">- No connection.</div>
          <div class="BF-ligne">Activate wifi, xG network.</div>
        </div>
      </div>
      <div class="status-action">
        <div class="bt" onclick="ConnectivityPlugin.openWifiSettings()">Settings network</div>
      </div>
    </div>`
    }

    // no nfc
    if (state.nfcStatus !== 'available') {
      content += `
    <div class="status-item">
      <div class="status-messages">
        <div class="status-messages-icon">
          <img src="http://localhost/assets/images/no-nfc.svg" />
        </div>`
      // NFC désactivé : le plugin nfc-reader renvoie 'disable'
      // / NFC disabled: the nfc-reader plugin returns 'disable'
      if (state.nfcStatus === 'disable') {
        content += `
        <div class="status-messages-info">
          <div class="BF-ligne">NFC disabled</div>
          <div class="BF-ligne">Activate NFC</div>
        </div>
      </div>
      <div class="status-action">
        <div class="bt" onclick="ConnectivityPlugin.openNfcSettings()">Settings NFC</div>
      </div>
    </div>`
      } else {
        // no nfc on devices
        content += `
        <div class="status-messages-info">
          <div>No NFC on this device</div>
        </div>
      </div>
      <div class="status-action">
        <div class="bt" onclick="navigator.app.exitApp();">Exit app</div>
      </div>
    </div>`
      }
    }

    // Bouton pour ignorer les vérifications et ouvrir la liste des lieux
    // / Button to ignore the checks and open the places list
    content += `
    <div class="status-item">
      <div class="status-action">
        <div class="bt bt-launch-anyway" data-testid="bt-launch-anyway">Lancer quand même</div>
      </div>
    </div>`
    content += '</div>'
  } else {
    manage = 'servers'
    content += `
    <div class="main-content">
      <div class="main-content-servers">`
    if (state.servers) {
      // show servers list
      for (const item of state.servers) {
        const name = item.device_name
        const hostname = (new URL(item.server_url)).hostname
        content += `
        <div class="servers-list-item">
          <div class="bt bt-go-server" data-name="${name}">${hostname} - ${name}</div>
          <div class="bt bt-delete-server" data-name="${name}" data-hostname="${hostname}">Delete</div> 
        </div>`
      }
    }
    content += `
      </div>
      <div class="main-content-footer">
        <div class="bt no-select">Add place</div>
      </div>
    </div>`
  }
  document.querySelector('main').innerHTML = content

  if (manage === 'devicesStatus') {
    // listen bt 'Lancer quand même'
    document.querySelector('.bt-launch-anyway').addEventListener('click', launchAnyway)
  }

  if (manage === 'servers') {
    // listen bt 'add place'
    document.querySelector('.main-content-footer .bt').addEventListener('click', showInputPinCode)

    // listen all .bt-go-server elements
    document.querySelectorAll('.bt-go-server').forEach((element) => {
      element.addEventListener('click', goServer)
    })

    // listen all .bt-delete-server elements
    document.querySelectorAll('.bt-delete-server').forEach((element) => {
      element.addEventListener('click', confirmDeleteServer)
    })
  }
}
