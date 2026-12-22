import { addAllMenuItems } from './modules/menuPlugins/addAllMenuPlugins.js'
import { renderConfigError } from "./modules/renderHtml.js"
import { getDevicesStatus, managedPinCode, readConfFile, setGeneralStatus, deleteServer, managedServerPinCode, clearFieldMessage } from "./modules/utils.js"

// Ouvrir/fermer le menu burger / Toggle burger menu
function toggleClassMenuBurger(event) {
  // console.log('-> toggleClassMenuBurger')
  const menuContainer = document.querySelector('.menu-burger-container')
  menuContainer.classList.toggle('menu-burger-show')
}

function hideMenu(event) {
  const classEle = event.target.classList
  if (classEle.contains('menu-burger-container') || classEle.contains('menu-burger-item-touch')) {
    toggleClassMenuBurger()
  }
}

function hideContentInput() {
  document.querySelector('.content-input').style.display = 'none'
}

function hideConfirmDeleteServer() {
  document.querySelector('.confirm-container').style.display = 'none'
}

document.addEventListener('DOMContentLoaded', () => {
  // add method on icon menu burger
  document.querySelector('.header-menu > svg').addEventListener('click', toggleClassMenuBurger)

  // hide menu burger
  document.querySelector('.menu-burger-container').addEventListener('click', hideMenu)

  // Validation du code PIN et de l'adresse du serveur.
  // « submit » couvre le bouton et la touche Entrée du clavier virtuel.
  // / "submit" covers both the button and the virtual keyboard's Enter key.
  document.querySelector('#form-pin-code').addEventListener('submit', managedPinCode)
  document.querySelector('#form-server-pin-code').addEventListener('submit', managedServerPinCode)

  // un message disparaît dès que l'on corrige le champ
  // / a message goes away as soon as the field is edited
  document.querySelector('#pin-code').addEventListener('input', () => clearFieldMessage('#pin-code', '#pin-code-message'))
  document.querySelector('#update-server-pin-code').addEventListener('input', () => clearFieldMessage('#update-server-pin-code', '#retour-server-pin-code'))

  // gestion bouton return
  document.querySelector('.bt-input-return').addEventListener('click', hideContentInput)

  // hide window confirm delete server, bt cancel
  document.querySelector('.bt-delete-cancel').addEventListener('click', hideConfirmDeleteServer)

  // validate delete server
  document.querySelector('.bt-delete-validate').addEventListener('click', deleteServer)
})

/**
 * wait cordova (devices activation)
 */
document.addEventListener('deviceready', async () => {
  // init menu plugins
  addAllMenuItems()

  window.state = {}
  const confFile = await readConfFile()
  // console.log('deviceready - confFile =', confFile);

  // null : fichier impossible à créer. undefined : fichier abîmé (JSON illisible).
  // / null: file cannot be created. undefined: damaged file (unreadable JSON).
  if (confFile === null || confFile === undefined) {
    setGeneralStatus('error')
    renderConfigError()
    return
  }

  // étape 1/init - affectation des propriétées de state 
  for (const key in confFile) {
    state[key] = confFile[key]
  }
  state['step'] = 'init'

  // étape 2 - listen devices status 
  await getDevicesStatus()
})
