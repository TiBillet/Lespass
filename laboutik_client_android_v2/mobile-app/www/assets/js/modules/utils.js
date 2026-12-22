import { renderHtml } from './renderHtml.js'
import { env } from '../../../env.js'

export function putLog(typeMsg, msg, options) {
  let msgFinal = ''
  if (options !== undefined) {
    if (typeof (options) === 'string') {
      msgFinal = msg + ' ' + options
    }
    if (typeof (options) === 'object') {
      msgFinal = msg + ' ' + JSON.stringify(options, null, 2)
    }
    console.log(msg, options)
  } else {
    msgFinal = msg
    console.log(msg)
  }

  document.querySelector('.logs-content').insertAdjacentHTML('beforeend', `<div style="color: var(--${typeMsg});">${msgFinal}</div>`)
}

export function showLogs() {
  const logs = document.querySelector('.logs-content')
  logs.classList.toggle('showasblock')
  const showasblockExist = logs.classList.contains('showasblock')
  if (showasblockExist) {
    logs.style.display = 'block'
  } else {
    logs.style.display = 'none'
  }
}

function showSpinner() {
  const spinner = document.querySelector('.spinner')
  spinner.style.display = "flex"
}

function hideSpinner() {
  const spinner = document.querySelector('.spinner')
  spinner.style.display = "none"
}

/**
 * Vérifie le parse
 * @param {string} content 
 * @returns 
 */
function ParseStringToObject(content) {
  try {
    return JSON.parse(content)
  } catch (error) {
    putLog('error', '-> ParseStringToObject,', error)
  }
}

/**
 * read file
 * @returns {string} string content file
 */
async function cordovaReadFile(pathFile) {
  // console.log('-> readFile')
  showSpinner()
  return await new Promise((resolve) => {
    window.resolveLocalFileSystemURL(pathFile, function (fileEntry) {
      fileEntry.file(function (file) {
        const reader = new FileReader()
        reader.onloadend = function () {
          hideSpinner()
          resolve(this.result)
        }
        reader.readAsText(file)
      }, () => {
        hideSpinner()
        resolve(null)
      })
    }, () => {
      hideSpinner()
      resolve(null)
    })
  })
}

/**
 * Retourne le fichier de configuration si il existe, sinon env
 * @returns {object|null} The configuration object | null
 */
export async function readConfFile() {
  // console.log('-> readConfFile')
  try {
    let configFile
    const pathFile = cordova.file.dataDirectory + 'configLaboutik.json'
    const confFile = await cordovaReadFile(pathFile)

    if (confFile !== null) {
      configFile = ParseStringToObject(confFile)
    } else {
      configFile = env
      configFile['version'] = env.version
      // création du fichier de configuration
      const result = await writeConfigFile(configFile)
      if (result === false) {
        throw new Error('update/create file - backup error.')
      }
    }
    return configFile
  } catch (error) {
    putLog('error', 'readConfigFile,', error)
    return null
  }
}

/**
 * Write configuration file
 * @param {object} config file
 * @returns {boolean}
 */
async function writeConfigFile(confFile) {
  // console.log('2 -> writeConfigFile, confFile =', confFile)
  const data = JSON.stringify(confFile)
  return await new Promise((resolve) => {
    window.resolveLocalFileSystemURL(cordova.file.dataDirectory, function (directoryEntry) {
      directoryEntry.getFile('configLaboutik.json', { create: true },
        function (fileEntry) {
          fileEntry.createWriter(function (fileWriter) {
            fileWriter.onwriteend = function () {
              // file write ok
              resolve(true)
            }
            fileWriter.onerror = function (e) {
              // you could hook this up with our global error handler, or pass in an error callback
              resolve(false)
            }
            const blob = new Blob([data], { type: 'text/plain' })
            fileWriter.write(blob)
          }, () => { resolve(false) })
        }, () => { resolve(false) })
    }, () => { resolve(false) })
  })
}

/**
 * Test dicovery server
 * @param {*} url 
 * @param {*} timeoutMs 
 * @returns 
 */
async function testDiscoveryServer(url, timeoutMs = 5000) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs)
  try {
    await fetch(url, {
      mode: 'no-cors',
      cache: 'no-store',
      signal: controller.signal
    });
    return 'available'
  } catch (error) {
    return 'disable'
  } finally {
    clearTimeout(timeoutId)
  }
}

/**
 * Affiche un message sous un champ de l'écran d'appairage.
 * / Shows a message below a field of the pairing screen.
 * @param {string} fieldSelector
 * @param {string} messageSelector
 * @param {string} message
 * @param {string} type - erreur|succes
 */
function showFieldMessage(fieldSelector, messageSelector, message, type) {
  const messageElement = document.querySelector(messageSelector)
  messageElement.innerText = message
  messageElement.classList.toggle('champ__message--erreur', type === 'erreur')
  messageElement.classList.toggle('champ__message--succes', type === 'succes')
  document.querySelector(fieldSelector).setAttribute('aria-invalid', type === 'erreur' ? 'true' : 'false')
}

/**
 * Efface le message d'un champ.
 * / Clears a field's message.
 */
export function clearFieldMessage(fieldSelector, messageSelector) {
  document.querySelector(messageSelector).innerText = ''
  document.querySelector(fieldSelector).setAttribute('aria-invalid', 'false')
}

/**
 * Nettoie l'adresse saisie : « monserveur.coop/ » devient « https://monserveur.coop ».
 * / Cleans the typed address.
 *
 * Le protocole est indispensable : sans lui, fetch() lit l'adresse comme un fichier de
 * l'application (http://localhost/monserveur.coop) et le test de connexion réussit à tort.
 * / Without a protocol, fetch() reads the address as a file of the app itself.
 *
 * @param {string} typedAddress
 * @returns {string} protocole + domaine + port, sans « / » final
 */
function normalizeServerUrl(typedAddress) {
  let address = typedAddress.trim()
  if (/^https?:\/\//i.test(address) === false) {
    address = 'https://' + address
  }

  let url
  try {
    url = new URL(address)
  } catch (error) {
    throw new Error("Cette adresse n'est pas valide. Exemple : https://tibillet.coop")
  }
  // new URL() accepte un espace dans le domaine (« mon serveur.fr » devient « mon%20serveur.fr »)
  // / new URL() accepts a space in the domain
  const domainIsValid = /^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(url.hostname)
  if (domainIsValid === false) {
    throw new Error("Cette adresse n'est pas valide. Exemple : https://tibillet.coop")
  }
  return url.origin
}

/**
 * Vérifie puis enregistre l'adresse du serveur saisie dans les réglages avancés.
 * / Checks then saves the server address typed in the advanced settings.
 *
 * Appelée par managedServerPinCode (bouton « Enregistrer l'adresse ») et par
 * managedPinCode (adresse modifiée, puis code PIN validé directement).
 * Affiche le résultat sous le champ.
 *
 * @returns {boolean} true si l'adresse est enregistrée
 */
async function saveServerUrl() {
  const input = document.querySelector('#update-server-pin-code')
  const oldUrl = state.server_pin_code
  showSpinner()
  try {
    const url = normalizeServerUrl(input.value)

    const serverStatus = await testDiscoveryServer(url)
    if (serverStatus !== 'available') {
      throw new Error('Ce serveur ne répond pas. Vérifiez l\'adresse et la connexion internet.')
    }

    state.server_pin_code = url
    const fileSaved = await writeConfigFile(state)
    if (fileSaved === false) {
      state.server_pin_code = oldUrl
      throw new Error("L'adresse n'a pas été enregistrée. Réessayez.")
    }

    input.value = url
    showFieldMessage('#update-server-pin-code', '#retour-server-pin-code', 'Adresse enregistrée.', 'succes')
    return true
  } catch (error) {
    putLog('error', '-> saveServerUrl :', error.message)
    showFieldMessage('#update-server-pin-code', '#retour-server-pin-code', error.message, 'erreur')
    return false
  } finally {
    hideSpinner()
  }
}

/**
 * Formulaire « Adresse du serveur » : bouton ou touche Entrée.
 * / "Server address" form: button or Enter key.
 * @param {object} event - submit
 */
export async function managedServerPinCode(event) {
  event.preventDefault()
  const button = event.target.querySelector('button[type="submit"]')
  // ferme le clavier virtuel : il cacherait le message
  // / closes the virtual keyboard, which would hide the message
  document.activeElement.blur()
  button.disabled = true
  await saveServerUrl()
  button.disabled = false
}


/**
 * Change background color of general status
 * @param {string} status - error|success|info|warning
 */
export function setGeneralStatus(status) {
  document.querySelector('.header-status').style.backgroundColor = `var(--${status})`
}

export async function testNetworkStatus(timeoutMs = 5000) {
  // 1. Premier filtre rapide
  if (navigator.onLine === false) {
    return 'disable'
  }

  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs)

  try {
    await fetch('https://detectportal.firefox.com/canonical.html', {
      mode: 'no-cors',
      cache: 'no-store',
      signal: controller.signal
    });
    return 'available'
  } catch (error) {
    return 'disable'
  } finally {
    clearTimeout(timeoutId)
  }
}

/**
 * Vérifie le NFC et le réseau, puis affiche l'écran qui convient (renderHtml).
 * / Checks NFC and network, then shows the matching screen.
 *
 * Appelée au démarrage, par « Vérifier à nouveau », et avant un appairage.
 */
export async function getDevicesStatus() {
  showSpinner()

  // NFC : 'available', 'disable', 'no nfc', ou 'error' si le plugin ne répond pas
  try {
    state['nfcStatus'] = await nfcPlugin.available()
  } catch (error) {
    putLog('error', 'getDevicesStatus, nfc :', String(error))
    state['nfcStatus'] = 'error'
  }

  // réseau : 'available' ou 'disable'
  state['networkStatus'] = await testNetworkStatus()

  // la pastille n'est verte que si TOUT marche
  // / the dot is green only when EVERYTHING works
  if (state.nfcStatus === 'available' && state.networkStatus === 'available') {
    setGeneralStatus('success')
  } else {
    putLog('error', 'nfcStatus = ' + state.nfcStatus + ', networkStatus = ' + state.networkStatus)
    setGeneralStatus('error')
  }

  hideSpinner()
  renderHtml(state)
}


/**
 * Post le pinCode au serveur discovery pour récupérer
 * @param {string} pinCode - 6 chiffres
 * @returns {object} { error: false, server } ou { error: true, message }
 */
async function getServerInfos(pinCode) {
  // putLog('info', '-> getServerInfos  -- type pinCode =', pinCode, typeof (pinCode))
  try {
    // requête à l'app django discovery
    showSpinner()
    const response = await fetch(state.server_pin_code + '/api/discovery/claim/', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/x-www-form-urlencoded',
      },
      body: new URLSearchParams({
        pin_code: pinCode
      })
    })
    hideSpinner()
    if (response.status === 200) {
      const server = await response.json()
      return { error: false, server: server }
    }
    return { error: true, message: pairingErrorMessage(response.status) }
  } catch (error) {
    hideSpinner()
    putLog('error', 'getServerInfos :', error.message)
    return { error: true, message: 'Le serveur ne répond pas. Vérifiez la connexion internet, puis réessayez.' }
  }
}

/**
 * Dit pourquoi l'appairage a échoué, et quoi faire.
 * / Says why the pairing failed and what to do.
 *
 * On n'affiche pas le texte du serveur : il dépend de sa langue et de sa version.
 * / The server's own text is not shown: it depends on its language and version.
 *
 * @param {int} httpStatus - réponse de /api/discovery/claim/
 * @returns {string}
 */
function pairingErrorMessage(httpStatus) {
  if (httpStatus === 400) {
    return 'Ce code PIN ne marche pas. Il est faux, déjà utilisé ou trop ancien. Demandez un nouveau code PIN.'
  }
  if (httpStatus === 429) {
    return 'Trop d\'essais. Attendez une minute, puis réessayez.'
  }
  if (httpStatus === 404) {
    return "Ce serveur n'est pas un serveur TiBillet. Vérifiez l'adresse dans « Réglages avancés »."
  }
  return 'Le serveur a un problème. Attendez un peu, puis réessayez.'
}

/**
 * Ouvre un lieu : envoie sa clé, le serveur redirige vers la caisse.
 * / Opens a place: posts its key, the server redirects to the POS.
 *
 * On vérifie d'abord que le serveur répond. Sinon la WebView quitterait l'application pour
 * une page d'erreur Android, en anglais et sans bouton de retour.
 * / First check that the server answers: otherwise the WebView leaves the app for an
 * Android error page with no way back.
 *
 * @param {object} event - clic sur « Ouvrir »
 */
export async function goServer(event) {
  const button = event.currentTarget
  const message = button.parentElement.querySelector('.lieu__message')
  const data = state.servers[Number(button.getAttribute('data-index'))]

  message.innerText = ''
  button.disabled = true
  button.innerText = 'Ouverture…'
  showSpinner()
  const serverStatus = await testDiscoveryServer(data.server_url, 10000)
  if (serverStatus !== 'available') {
    hideSpinner()
    button.disabled = false
    button.innerText = 'Ouvrir'
    message.innerText = 'Le lieu ne répond pas. Vérifiez la connexion internet, puis réessayez.'
    return
  }

  // Soumission POST via formulaire natif pour éviter les restrictions CORS/fetch
  // et garantir la transmission du cookie session sur la redirection Django
  const form = document.createElement('form')
  form.method = 'POST'
  form.action = data.server_url + '/laboutik/auth/bridge/'

  const input = document.createElement('input')
  input.type = 'hidden'
  input.name = 'api_key'
  input.value = data.api_key

  const input2 = document.createElement('input')
  input2.type = 'hidden'
  input2.name = 'type_app'
  input2.value = state.type_app

  form.appendChild(input)
  form.appendChild(input2)
  document.body.appendChild(form)
  form.submit()
}

/**
 * Demande confirmation avant de supprimer un lieu de l'appareil.
 * / Asks for confirmation before removing a place from the device.
 * @param {object} event - clic sur « Supprimer »
 */
export function confirmDeleteServer(event) {
  const index = event.currentTarget.getAttribute('data-index')
  const server = state.servers[Number(index)]

  document.querySelector('#confirm-nom').textContent = server.device_name
  document.querySelector('#confirm-adresse').textContent = new URL(server.server_url).hostname
  document.querySelector('#confirm-message').innerText = ''
  // le bouton « Oui » retient la position du lieu à supprimer
  // / the "yes" button remembers which place to remove
  document.querySelector('.bt-delete-validate').setAttribute('data-index', index)
  document.querySelector('.confirm-container').style.display = 'flex'
  // le focus va sur « Non » : la touche Entrée ne supprime rien par erreur
  // / focus goes to "no": Enter never deletes by mistake
  document.querySelector('.bt-delete-cancel').focus()
}

/**
 * Supprime le lieu de l'appareil. Rien n'est supprimé sur le serveur.
 * / Removes the place from the device. Nothing is removed on the server.
 * @param {object} event - clic sur « Oui, supprimer de cet appareil »
 */
export async function deleteServer(event) {
  const button = event.currentTarget
  const index = Number(button.getAttribute('data-index'))

  // le bouton est bloqué : un double appui supprimerait aussi le lieu suivant
  // / locked: a double tap would also remove the next place
  button.disabled = true
  const removedServer = state.servers.splice(index, 1)[0]
  const fileSaved = await writeConfigFile(state)
  button.disabled = false

  if (fileSaved === false) {
    state.servers.splice(index, 0, removedServer)
    document.querySelector('#confirm-message').innerText = "Le lieu n'a pas été supprimé. Réessayez."
    return
  }

  document.querySelector('.confirm-container').style.display = 'none'
  renderHtml(state)
}

/**
 * Formulaire « Code PIN » : bouton « Valider » ou touche Entrée.
 * / "PIN code" form: "Valider" button or Enter key.
 *
 * FLUX :
 * 1. Vérifie que le code a 6 chiffres
 * 2. Enregistre l'adresse du serveur si elle a été modifiée sans être enregistrée
 * 3. Demande le lieu au serveur discovery
 * 4. Ajoute le lieu à la liste et l'enregistre dans le fichier de configuration
 *
 * @param {object} event - submit
 */
export async function managedPinCode(event) {
  event.preventDefault()
  const button = event.target.querySelector('button[type="submit"]')
  const pinCode = document.querySelector('#pin-code').value.trim()

  if (/^[0-9]{6}$/.test(pinCode) === false) {
    showFieldMessage('#pin-code', '#pin-code-message', 'Le code PIN doit avoir 6 chiffres.', 'erreur')
    return
  }

  // ferme le clavier virtuel : il cacherait le message
  // / closes the virtual keyboard, which would hide the message
  document.activeElement.blur()

  // Un code PIN ne sert qu'une fois : le bouton est bloqué pendant la demande, sinon un
  // double appui enverrait un code déjà utilisé.
  // / A PIN works only once: the button is locked to prevent a double submit.
  button.disabled = true
  await pairDevice(pinCode)
  button.disabled = false
}

/**
 * Appaire l'appareil avec un code PIN déjà vérifié. Appelée par managedPinCode.
 * / Pairs the device with an already checked PIN. Called by managedPinCode.
 * @param {string} pinCode - 6 chiffres
 */
async function pairDevice(pinCode) {
  // Adresse modifiée mais pas enregistrée : le code PIN partirait vers l'ancien serveur.
  // / Address edited but not saved: the PIN would go to the old server.
  const typedServerUrl = document.querySelector('#update-server-pin-code').value
  if (typedServerUrl !== state.server_pin_code) {
    const serverSaved = await saveServerUrl()
    if (serverSaved === false) {
      // l'erreur est écrite dans les réglages avancés : on les ouvre
      // / the error is written in the advanced settings: open them
      document.querySelector('.reglages-avances').open = true
      return
    }
  }

  // les devices sont ok ?
  await getDevicesStatus()

  const result = await getServerInfos(pinCode)
  if (result.error === true) {
    showFieldMessage('#pin-code', '#pin-code-message', result.message, 'erreur')
    return
  }

  state.servers.push(result.server)
  const fileSaved = await writeConfigFile(state)
  if (fileSaved === false) {
    state.servers.pop()
    showFieldMessage('#pin-code', '#pin-code-message', "Le lieu n'a pas été ajouté. Demandez un nouveau code PIN, puis réessayez.", 'erreur')
    return
  }

  document.querySelector('.content-input').style.display = 'none'
  renderHtml(state)
}
