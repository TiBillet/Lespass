/**
 * Le commentaire de la vente en cours : un prenom, un bipper, une consigne.
 * / The current sale's comment: a first name, a pager, an instruction.
 *
 * LOCALISATION : laboutik/static/js/commentaire.js
 * CHARGE PAR : views/common_user_interface.html
 *
 * La valeur vit dans un seul endroit : le champ cache #addition-commentaire de
 * #addition-form (cotton/addition.html). Il part avec le panier. Ecrire, changer ou
 * effacer ne fait aucune requete.
 * / The value lives in one hidden field of #addition-form. No request here.
 *
 * COMMUNICATION :
 * Appele par : cotton/bouton_commentaire.html (commentaireOuvrir), la fenetre
 * partial/_fenetre_commentaire.html, addition.js (commentaireEcrire, a la remise a
 * zero du panier et a la reprise d'une vente en pause).
 */

// L'element qui avait le focus avant l'ouverture : il le retrouve a la fermeture.
// / The element focused before opening: it gets the focus back on close.
let commentaireElementAvantOuverture = null

/**
 * Ecrit le commentaire dans le formulaire, puis sur tous les boutons de la page.
 * / Writes the comment in the form, then on every button of the page.
 *
 * textContent et value, jamais innerHTML : le texte vient du caissier, il peut contenir
 * « < » ou des guillemets.
 *
 * @param {string} texte - le commentaire, '' pour l'oublier
 */
function commentaireEcrire(texte) {
	const commentaire = texte.trim()
	document.querySelector('#addition-commentaire').value = commentaire
	document.querySelectorAll('[data-commentaire-affiche]').forEach((zone) => {
		zone.textContent = commentaire === '' ? zone.dataset.texteVide : commentaire
	})
}

/** Ouvre la fenetre, avec le commentaire en cours. / Opens the window. */
function commentaireOuvrir() {
	commentaireElementAvantOuverture = document.activeElement
	const champ = document.querySelector('#commentaire-champ')
	champ.value = document.querySelector('#addition-commentaire').value
	document.querySelector('#fenetre-commentaire').hidden = false
	champ.focus()
}

/** Ferme la fenetre sans rien changer. / Closes the window, changes nothing. */
function commentaireFermer() {
	document.querySelector('#fenetre-commentaire').hidden = true
	commentaireElementAvantOuverture.focus()
}

/** Garde le texte saisi, puis ferme. / Keeps the typed text, then closes. */
function commentaireValider() {
	commentaireEcrire(document.querySelector('#commentaire-champ').value)
	commentaireFermer()
}

/** Oublie le commentaire, puis ferme. / Forgets the comment, then closes. */
function commentaireEffacer() {
	commentaireEcrire('')
	commentaireFermer()
}

document.querySelector('#fenetre-commentaire').addEventListener('keydown', (event) => {
	if (event.key === 'Escape') {
		commentaireFermer()
	}
	// Entree sur un bouton garde son effet normal : seul le champ valide.
	// / Enter on a button keeps its normal effect: only the field confirms.
	if (event.key === 'Enter' && event.target.id === 'commentaire-champ') {
		event.preventDefault()
		commentaireValider()
	}
})
