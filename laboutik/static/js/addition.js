/**
 * ADDITION.JS - GESTION DU PANIER/ADDITION
 * / Shopping cart management
 * 
 * LOCALISATION : laboutik/static/js/addition.js
 * 
 * Gère la logique du panier :
 * - Ajout/suppression d'articles
 * - Calcul du total
 * - Préparation du formulaire de paiement
 * 
 * COMMUNICATION :
 * Reçoit : 'additionInsertArticle', 'additionReset', 'additionDisplayPaymentTypes', 'additionManageForm'
 *          'longpress' (longpress.js) sur un bouton « moins » -> additionSupprimerLigne()
 * Émet : 'additionTotalChange' (vers #addition), 'additionRemoveArticle' (vers #products)
 * 
 * Voir tibilletUtils.js pour le système d'événements.
 */

/**
 * Calcule le montant total du panier en centimes
 * / Calculates cart total in cents
 * 
 * Parcourt les inputs 'repid-*' du formulaire, récupère les quantités et prix,
 * puis calcule le total.
 * 
 * @returns {Number} Total en centimes
 */
function calculateTotal() {
	let total = 0
	document.querySelectorAll('#addition-form input').forEach(input => {
		if (input.name.startsWith('repid-')) {
			const lineId = input.name.substring(6) // uuid ou uuid--priceUuid
			const number = parseInt(input.value)

			// Cherche le prix unitaire dans la ligne d'affichage du panier
			// (data-unit-price est set par additionInsertArticle, gère le prix libre)
			// / Gets unit price from cart display line
			// (data-unit-price is set by additionInsertArticle, handles free price)
			const additionLine = document.querySelector(`#addition-line-${lineId}`)
			if (additionLine) {
				const unitPrice = parseInt(additionLine.dataset.unitPrice)
				total = total + (number * unitPrice)
			} else {
				// Fallback : lire depuis la tuile article (ancien format, uuid seul)
				// / Fallback: read from article tile (old format, uuid only)
				const productUuid = lineId.split('--')[0]
				const article = document.querySelector(`#products div[data-uuid="${productUuid}"]`)
				if (article) {
					const price = parseInt(article.dataset.price)
					total = total + (number * price)
				}
			}
		}
	})
	return total
}

/**
 * Met a jour l'en-tete et le bas du ticket
 * / Updates the ticket header and footer
 *
 * En-tete : pastille de comptage + bouton VIDER.
 * Bas : total affiche + bouton VALIDER actif ou non.
 * / Header: count pill + EMPTY button. Footer: displayed total + VALIDATE
 * button enabled or not.
 *
 * Le nombre affiche est la somme des quantites des lignes du panier, lue sur
 * les inputs repid-* du formulaire (meme source que calculateTotal).
 * Panier vide : la pastille retombe sur "—" et le bouton VIDER est desactive.
 *
 * Gardes null partout : l'en-tete n'existe que sur l'interface de vente, pas
 * sur les vues ou #addition est absent (ventes, tables...).
 *
 * / The displayed number is the sum of the cart line quantities, read from the
 * form's repid-* inputs (same source as calculateTotal).
 * Empty cart: the pill falls back to "—" and the EMPTY button is disabled.
 * Null-guarded: the header only exists on the sales interface.
 */
function additionMajEntete() {
	let nombreArticles = 0
	document.querySelectorAll('#addition-form input').forEach(input => {
		if (input.name.startsWith('repid-')) {
			nombreArticles += Number(input.value) || 0
		}
	})

	const eleCompteurs = document.querySelectorAll('.addition-count')
	if (eleCompteurs) {
		// Libelles traduits poses par le template (cotton/addition.html)
		// / Translated labels set by the template
		eleCompteurs.forEach(elem=>{
			const libelleUn = elem.dataset.labelUn || 'article'
			const libellePlusieurs = elem.dataset.labelPlusieurs || 'articles'
			const libelle = nombreArticles > 1 ? libellePlusieurs : libelleUn
			elem.textContent = nombreArticles > 0 ? `${nombreArticles} ${libelle}` : '\u2014'
		})
	}

	// « Mettre en pause » suit « Vider » : rien a mettre de cote panier vide
	// / "Pause" follows "Empty": nothing to put aside with an empty cart
	const elePause = document.querySelector('#addition-pause')
	if (elePause) {
		elePause.disabled = nombreArticles === 0
	}

	const eleVider = document.querySelector('#addition-vider')
	if (eleVider) {
		eleVider.disabled = nombreArticles === 0
		// Panier vide = plus rien a confirmer, on desarme
		// / Empty cart = nothing left to confirm, disarm
		if (nombreArticles === 0) { additionDesarmerVider() }
	}

	// Le total affiche, lui, est ecrit par additionMajTotal() (handler de
	// l'evenement additionTotalChange) : un seul ecrivain par element.
	// / The displayed total is written by additionMajTotal(), the
	// additionTotalChange handler: one writer per element.
	const eleValider = document.querySelector('#addition-bt-valider')
	if (eleValider) {
		eleValider.disabled = nombreArticles === 0
	}

	// Mode restaurant : le bas du ticket n'a qu'UN bouton principal.
	// Panier en cours -> « Ajouter et envoyer » (#addition-bt-valider).
	// Panier vide et la table doit quelque chose -> « Encaisser » (#addition-table-encaisser),
	// au meme endroit. Tout ce qui est sur l'addition a deja ete envoye : il n'y a
	// rien a attendre avant d'encaisser.
	// Les deux boutons sont rendus par cotton/addition_footer.html ; « Encaisser »
	// vient de partial/_encaisser_la_table.html, remplace hors bande apres chaque ajout.
	// / Restaurant mode: one primary button. Cart in progress -> add and send;
	// empty cart and a bill -> pay, at the same place.
	const eleEncaisserLaTable = document.querySelector('#addition-table-encaisser')
	if (eleEncaisserLaTable && eleValider) {
		const panierVide = nombreArticles === 0
		eleValider.hidden = panierVide
		eleEncaisserLaTable.hidden = !panierVide
	} else if (eleValider) {
		eleValider.hidden = false
	}
}

/**
 * Ecrit un montant avec son unite : « 5.00€ » ou « 300.00 Points fidélité ».
 * / Writes an amount with its unit.
 *
 * LOCALISATION : laboutik/static/js/addition.js
 *
 * Un symbole d'un caractere (€) reste colle au nombre. Un nom de monnaie
 * (points, temps) est separe par une espace.
 * / A one-character symbol stays glued; a currency name gets a space.
 *
 * @param {Number} centimes - Montant en centimes (ou centiemes de points)
 * @param {String} unite - Symbole ou nom de la monnaie
 * @returns {String}
 */
function montantAvecUnite(centimes, unite) {
	const uniteDuMontant = unite || ''
	const separateur = uniteDuMontant.length > 1 ? ' ' : ''
	return `${(centimes / 100).toFixed(2)}${separateur}${uniteDuMontant}`
}

/**
 * Met a jour une ligne du ticket : quantite affichee et total de la ligne
 * / Updates a ticket row: displayed quantity and row total
 *
 * Le total de la ligne est recalcule depuis data-unit-price, qui porte deja le
 * prix unitaire reel (prix libre et vente au poids compris).
 * / The row total is recomputed from data-unit-price, which already carries the
 * real unit price (free price and weight-based sales included).
 *
 * @param {String} lineId - Identifiant de la ligne panier
 * @param {Number} quantity - Nouvelle quantite
 */
function additionMajLigne(lineId, quantity) {
	const ligne = document.querySelector(`#addition-line-${lineId}`)
	if (!ligne) { return }

	ligne.dataset.quantity = quantity

	const eleQuantite = document.querySelector(`#addition-quantity-${lineId}`)
	if (eleQuantite) { eleQuantite.innerHTML = `&times; ${quantity}` }

	const eleTotalLigne = document.querySelector(`#addition-price-${lineId}`)
	if (eleTotalLigne) {
		const prixUnitaire = Number(ligne.dataset.unitPrice) || 0
		const monnaie = eleTotalLigne.dataset.currency || ''
		eleTotalLigne.textContent = montantAvecUnite(prixUnitaire * quantity, monnaie)
	}
}

/**
 * Ecrit le total dans le bas du ticket
 * / Writes the total at the bottom of the ticket
 *
 * Handler de 'additionTotalChange' (table switches de tibilletUtils.js), emis
 * par additionInsertArticle(), additionRemoveArticle() et additionReset().
 * Reprend mot pour mot ce que faisait footer.js:updateSumOfValidateButton()
 * sur #bt-valider-total, quand le footer pleine largeur existait encore.
 * / Handler of 'additionTotalChange', emitted by the three cart functions.
 * Does exactly what footer.js:updateSumOfValidateButton() used to do.
 *
 * @param {Event} event - event.detail.totalAddition, total en centimes
 */
function additionMajTotal(event) {
	const eleTotal = document.querySelector('#addition-total-affiche')
	if (!eleTotal) { return }

	const totalCentimes = Number(event.detail.totalAddition) || 0
	// L'unite du total suit la 1re ligne du panier : un panier ne contient qu'une
	// monnaie (le serveur refuse un panier melange). Panier vide : le symbole €.
	// / The total's unit follows the first cart line (one currency per cart).
	// Une ligne retiree reste 600 ms dans le DOM (animation, classe is-removing) :
	// elle ne compte pas. / A line being removed (is-removing) does not count.
	const premiereLigne = document.querySelector(
		'#addition-list .addition-line-grid:not(.is-removing) .addition-col-price[data-currency]'
	)
	let monnaie = eleTotal.dataset.currency || ''
	if (premiereLigne) {
		monnaie = premiereLigne.dataset.currency
	}
	eleTotal.textContent = `${(totalCentimes / 100).toFixed(2)} ${monnaie}`.trim()
}

/**
 * Rejoue une classe d'animation sur un element
 * / Replays an animation class on an element
 *
 * Le retrait + reflow force est indispensable : sans lui, une classe deja
 * posee ne relancerait pas son animation. La classe est retiree a la fin.
 * / The remove + forced reflow is required: an already-present class would not
 * restart its animation. The class is removed once the animation ends.
 *
 * @param {HTMLElement} element - Element a animer
 * @param {String} classe - Classe d'animation (is-new, is-removed...)
 */
function additionRejouerAnimation(element, classe) {
	element.classList.remove(classe)
	void element.offsetWidth  // reflow force / forced reflow
	element.classList.add(classe)
	element.addEventListener('animationend', () => element.classList.remove(classe), { once: true })
}

/**
 * Flash vert sur la ligne qui vient d'etre ajoutee ou incrementee
 * / Green flash on the line that was just added or incremented
 *
 * @param {String} lineId - Identifiant de la ligne panier
 */
function additionFlashAjout(lineId) {
	const ligne = document.querySelector(`#addition-line-${lineId}`)
	if (ligne) { additionRejouerAnimation(ligne, 'is-new') }
}

/**
 * Flash rouge sur la ligne qui vient d'etre decrementee
 * / Red flash on the line that was just decremented
 *
 * @param {String} lineId - Identifiant de la ligne panier
 */
function additionFlashRetrait(lineId) {
	const ligne = document.querySelector(`#addition-line-${lineId}`)
	if (ligne) { additionRejouerAnimation(ligne, 'is-removed') }
}

/**
 * Fait disparaitre une ligne dont la quantite est tombee a zero
 * / Fades out a line whose quantity dropped to zero
 *
 * La ligne reste a l'ecran le temps de l'animation rouge, mais ses id sont
 * retires immediatement : si le meme article est re-ajoute dans la foulee, les
 * selecteurs ne doivent plus tomber sur la ligne en train de disparaitre.
 * Le pointer-events:none du CSS empeche un second clic sur son bouton moins.
 * Le setTimeout est un filet de securite si animationend ne part pas
 * (animations desactivees par le systeme).
 *
 * / The row stays on screen for the length of the red animation, but its ids
 * are stripped at once: if the same article is re-added right away, selectors
 * must not find the vanishing row. The CSS pointer-events:none blocks a second
 * click on its minus button. The setTimeout is a safety net in case
 * animationend never fires (system-disabled animations).
 *
 * @param {String} lineId - Identifiant de la ligne panier
 */
function additionRetirerLigneAnimee(lineId) {
	const ligne = document.querySelector(`#addition-line-${lineId}`)
	if (!ligne) { return }

	const eleQuantite = ligne.querySelector(`#addition-quantity-${lineId}`)
	if (eleQuantite) { eleQuantite.removeAttribute('id') }
	const eleTotalLigne = ligne.querySelector(`#addition-price-${lineId}`)
	if (eleTotalLigne) { eleTotalLigne.removeAttribute('id') }
	ligne.removeAttribute('id')

	ligne.classList.add('is-removing')
	ligne.addEventListener('animationend', () => ligne.remove(), { once: true })
	setTimeout(() => ligne.remove(), 600)
}

/**
 * Bouton VIDER du ticket — confirmation en deux temps
 * / Ticket EMPTY button — two-step confirmation
 *
 * Premier appui : le bouton s'arme (rouge, libelle "Confirmer") et se desarme
 * tout seul apres 2,6 s. Deuxieme appui : emet 'resetArticles', le meme
 * evenement que le bouton RESET du footer (footer.js:manageReset), qui vide a
 * la fois l'addition et les quantites des tuiles.
 * / First tap arms the button (red, "Confirm" label), auto-disarming after
 * 2.6s. Second tap emits 'resetArticles' — the same event as the footer RESET
 * button — which clears both the cart and the tile quantities.
 *
 * Appele par l'attribut onclick du bouton (cotton/addition.html).
 */
let additionViderTimer = null

let additionSuppressionTableTimer = null

/**
 * Confirme en deux temps la suppression de la table choisie
 * / Two-step confirmation of the chosen table's deletion
 *
 * LOCALISATION : laboutik/static/js/addition.js
 *
 * 1er appui : le libelle devient « Confirmer », pendant 2,6 secondes.
 * 2e appui : emet l'evenement 'confirme', qui declenche le hx-post du bouton
 * (partial/_addition_de_table.html -> CommandeViewSet.supprimer_table).
 *
 * COMMUNICATION :
 * Emet : 'confirme' sur #addition-table-supprimer (hx-trigger)
 */
function additionDesarmerSuppressionTable() {
	const bouton = document.querySelector('#addition-table-supprimer')
	if (!bouton || !bouton.classList.contains('is-armed')) { return }
	bouton.classList.remove('is-armed')
	bouton.querySelector('.addition-table-supprimer-label').textContent = bouton.dataset.labelDepart
}

function additionArmerSuppressionTable() {
	const bouton = document.querySelector('#addition-table-supprimer')
	if (!bouton) { return }
	const libelle = bouton.querySelector('.addition-table-supprimer-label')

	if (!bouton.classList.contains('is-armed')) {
		bouton.dataset.labelDepart = libelle.textContent
		bouton.classList.add('is-armed')
		libelle.textContent = bouton.dataset.labelConfirmer
		additionSuppressionTableTimer = setTimeout(additionDesarmerSuppressionTable, 2600)
		return
	}

	// Apres la reponse, le bouton repart de zero : un refus du serveur ne doit pas
	// laisser un appui suivant supprimer la table sans nouvelle confirmation.
	// / After the answer, disarm: a refusal must not skip the next confirmation.
	clearTimeout(additionSuppressionTableTimer)
	bouton.addEventListener('htmx:afterRequest', additionDesarmerSuppressionTable, { once: true })
	htmx.trigger(bouton, 'confirme')
}

function additionArmerVider() {
	const bouton = document.querySelector('#addition-vider')
	if (!bouton || bouton.disabled) { return }

	if (!bouton.classList.contains('is-armed')) {
		bouton.classList.add('is-armed')
		bouton.querySelector('.addition-vider-label').textContent = bouton.dataset.labelConfirmer
		additionViderTimer = setTimeout(additionDesarmerVider, 2600)
		return
	}

	additionDesarmerVider()
	sendEvent('organizerMsg', '#event-organizer', {
		src: { file: 'addition.js', method: 'additionArmerVider' },
		msg: 'resetArticles',
		data: {}
	})
}

/**
 * Affiche ou cache le détail des articles dans le panier quand on est en mode responsive
 */
function toggleAdditionResponsive(force_close=false){
	let addition = document.querySelector('#addition')
	let chevron = document.querySelector(".addition-chevron")
	// Bande cliquable (cotton/addition.html) : son aria-expanded suit l'etat
	// / Clickable strip: its aria-expanded follows the state
	let bandeCliquable = document.querySelector(".addition-head-responsive")
	if (force_close===true || addition.classList.contains("opened")){
		addition.classList.remove("opened")
		chevron.classList.remove("reverse")
		if (bandeCliquable) bandeCliquable.setAttribute("aria-expanded", "false")
	}else{
		addition.classList.add("opened")
		chevron.classList.add("reverse")
		if (bandeCliquable) bandeCliquable.setAttribute("aria-expanded", "true")
	}
}

/**
 * Remet le bouton VIDER dans son etat de repos
 * / Puts the EMPTY button back to its resting state
 */
function additionDesarmerVider() {
	clearTimeout(additionViderTimer)
	const bouton = document.querySelector('#addition-vider')
	if (!bouton) { return }
	bouton.classList.remove('is-armed')
	bouton.querySelector('.addition-vider-label').textContent = bouton.dataset.labelVider
}

/**
 * Ajoute un article au panier
 * / Adds item to cart
 * 
 * Handler de 'additionInsertArticle'. Appelé via le flux :
 * clic article → articles.js:addArticle → 'articlesAdd' → tibilletUtils.js → CETTE FONCTION
 * 
 * Actions :
 * - Crée input caché 'repid-{uuid}' dans le formulaire
 * - Crée ligne d'affichage dans #addition-list
 * - Recalcule le total et émet 'additionTotalChange'
 * 
 * @param {Object} param0 - event.detail contenant uuid, price, quantity, name, currency
 */
function additionInsertArticle({ detail }) {
	const { uuid, price, quantity, name, currency } = detail
	// priceUuid et customAmount sont optionnels (absents pour les articles mono-tarif)
	// / priceUuid and customAmount are optional (absent for single-rate articles)
	const priceUuid = detail.priceUuid || null
	const customAmount = detail.customAmount || null
	const weightAmount = detail.weightAmount || null
	const weightUnit = detail.weightUnit || null

	// lineId : identifiant unique de la ligne panier.
	// Pour les tarifs fixes : uuid--priceUuid (partage entre clics, qty incremente).
	// Pour les montants variables (prix libre, poids/mesure) : uuid--priceUuid--N (unique par saisie).
	// Si lineId est fourni par tarif.js, on l'utilise. Sinon on le construit (mono-tarif classique).
	// / lineId: unique cart line identifier.
	// Fixed prices: uuid--priceUuid (shared, qty increments).
	// Variable amounts (free, weight): uuid--priceUuid--N (unique per entry).
	const lineId = detail.lineId || (priceUuid ? `${uuid}--${priceUuid}` : uuid)
	const inputKey = `repid-${lineId}`

	// Supprime le placeholder "Panier vide" si le panier etait vide
	// / Removes "Empty cart" placeholder if cart was empty
	const emptyPlaceholder = document.querySelector('#addition-empty')
	if (emptyPlaceholder) { emptyPlaceholder.remove() }

	const input = document.querySelector(`#addition-form [name="${inputKey}"]`)

	// Prix affiché : le customAmount (prix libre) ou le prix standard
	// / Displayed price: customAmount (free price) or standard price
	const prixAffiche = customAmount || price

	if (input === null) {
		// Nouvel article : création input + ligne d'affichage
		const formEl = document.querySelector('#addition-form')
		formEl.insertAdjacentHTML('beforeend', `
			<input type="number" name="${inputKey}" value="1" />
		`)

		// Si prix libre ou poids/mesure, ajouter un input cache pour le montant custom.
		// La cle utilise le meme lineId que le repid (avec suffixe --N si variable).
		// / If free price or weight-based, add hidden input for custom amount.
		// Key uses the same lineId as repid (with --N suffix if variable).
		if (customAmount) {
			formEl.insertAdjacentHTML('beforeend', `
				<input type="hidden" name="custom-${lineId}" value="${customAmount}" />
			`)
		}

		// Si vente au poids/mesure, ajouter un input cache pour la quantite saisie
		// / If weight-based sale, add hidden input for entered quantity
		if (weightAmount) {
			formEl.insertAdjacentHTML('beforeend', `
				<input type="hidden" name="weight-${lineId}" value="${weightAmount}" />
			`)
		}

		// Ligne du ticket, composition de la maquette (.tk-line) :
		// bouton moins | nom + prix unitaire | quantite + total de la ligne.
		// / Ticket row, mockup composition (.tk-line):
		// minus button | name + unit price | quantity + row total.
		const additionLine = `
			<div id="addition-line-${lineId}" data-quantity="${quantity}" data-price="${lineId}" data-unit-price="${prixAffiche}" class="addition-line-grid">
				<div class="addition-col-bt">
					<button type="button" class="addition-remove-btn" data-line-id="${lineId}" data-testid="addition-remove-btn" onclick="additionRemoveArticle('${lineId}');" title="Enlever un article (appui long : enlever toute la ligne)" aria-label="Enlever ${escapeHtml(name)}">
						<span class="material-symbols-outlined" aria-hidden="true">remove</span>
					</button>
				</div>
				<div class="addition-col-info">
					<div class="addition-col-name">${escapeHtml(name)}</div>
					<div class="addition-col-unit">${escapeHtml(montantAvecUnite(prixAffiche, currency))}</div>
				</div>
				<div class="addition-col-right">
					<span id="addition-quantity-${lineId}" class="addition-col-quantity">&times; ${quantity}</span>
					<span id="addition-price-${lineId}" class="addition-col-price" data-currency="${escapeHtml(currency)}">${escapeHtml(montantAvecUnite(prixAffiche * quantity, currency))}</span>
				</div>
			</div>
		`
		document.querySelector('#addition-list').insertAdjacentHTML('beforeend', additionLine)
	} else {
		// Article existant : mise à jour quantité (et total de la ligne)
		// / Existing item: quantity update (and row total)
		input.value = Number(quantity)
		additionMajLigne(lineId, quantity)
	}

	// Flash vert sur la ligne touchée — nouvelle comme mise à jour
	// / Green flash on the touched line — new or updated
	additionFlashAjout(lineId)

	const totalAddition = calculateTotal()

	// Met à jour le bouton VALIDER
	sendEventOrganizer({
		src: { file: 'addition.js', method: 'additionInsertArticle' },
		msg: 'additionTotalChange',
		data: { totalAddition }
	})

	document.querySelector('#addition-total').value = totalAddition
	additionMajEntete()
}

/**
 * Retire un article du panier (décrémente)
 * / Removes item from cart (decrements)
 * 
 * Appelée par onclick sur le bouton "-" dans la ligne du panier (clic court).
 * Enleve UN article. La ligne disparait si la quantite tombe a 0.
 * / Called by the "-" button's onclick (short tap). Removes ONE item.
 *
 * @param {String} lineId - Identifiant de la ligne panier
 */
function additionRemoveArticle(lineId) {
	// Ligne deja en train de disparaitre (ses id ont ete retires) : on ignore.
	// Le pointer-events:none de .is-removing bloque deja le clic, ceci couvre
	// le cas ou le CSS n'aurait pas ete applique.
	// / Row already vanishing (its ids were stripped): ignore. The CSS
	// pointer-events:none already blocks the click; this covers the case where
	// the stylesheet did not apply.
	const eleQuantity = document.querySelector(`#addition-quantity-${lineId}`)
	if (!eleQuantity) { return }

	const quantiteActuelle = Number(eleQuantity.textContent.replace('×', '').trim())
	const nouvelleQuantite = quantiteActuelle - 1

	additionAppliquerNouvelleQuantite(lineId, nouvelleQuantite)
}

/**
 * Enleve toute une ligne du panier, quelle que soit sa quantite
 * / Removes a whole cart line, whatever its quantity
 *
 * LOCALISATION : laboutik/static/js/addition.js
 *
 * FLUX :
 * 1. Le caissier garde le doigt 1 seconde sur le bouton "-" d'une ligne.
 * 2. longpress.js:initLongPress() emet 'longpress' sur ce bouton.
 * 3. L'ecouteur pose dans le DOMContentLoaded (bas de ce fichier) lit
 *    data-line-id et appelle CETTE FONCTION.
 * 4. longpress.js avale le clic qui suit : le -1 du onclick ne part pas.
 * / Long press (1 s) on "-" -> 'longpress' -> this function. The following
 * click is swallowed by longpress.js, so no extra -1.
 *
 * @param {String} lineId - Identifiant de la ligne panier
 */
function additionSupprimerLigne(lineId) {
	// Ligne absente ou deja en train de disparaitre : rien a faire
	// / Line missing or already vanishing: nothing to do
	const eleQuantity = document.querySelector(`#addition-quantity-${lineId}`)
	if (!eleQuantity) { return }

	additionAppliquerNouvelleQuantite(lineId, 0)
}

/**
 * Applique une nouvelle quantite (plus petite) a une ligne du panier
 * / Applies a new (lower) quantity to a cart line
 *
 * Partagee par additionRemoveArticle() (-1) et additionSupprimerLigne() (-> 0).
 *
 * Actions :
 * - Met a jour la ligne affichee et l'input 'repid-{lineId}' du formulaire
 * - A 0 : fondu rouge de la ligne, suppression des inputs repid-/custom-/weight-
 * - Sinon : flash rouge sur la ligne
 * - Emet 'additionRemoveArticle' (tuile article) et 'additionTotalChange'
 *
 * @param {String} lineId - "uuid", "uuid--priceUuid" ou "uuid--priceUuid--N"
 * @param {Number} quantity - Nouvelle quantite (0 = la ligne disparait)
 */
function additionAppliquerNouvelleQuantite(lineId, quantity) {
	// La tuile article se retrouve avec l'uuid produit (1re partie du lineId)
	// / The article tile is found with the product uuid (1st part of lineId)
	const productUuid = lineId.split('--')[0]

	additionMajLigne(lineId, quantity)
	document.querySelector(`#addition-form [name="repid-${lineId}"]`).value = Number(quantity)

	if (quantity === 0) {
		// La ligne part en fondu rouge ; les inputs, eux, disparaissent tout de
		// suite pour que le total et le compteur soient justes immediatement.
		// / The row fades out in red; the inputs are removed at once so the
		// total and the counter are correct straight away.
		additionRetirerLigneAnimee(lineId)
		document.querySelector(`#addition-form [name="repid-${lineId}"]`).remove()
		// Supprimer aussi l'input custom si présent (prix libre)
		// / Also remove custom input if present (free price)
		const customInput = document.querySelector(`#addition-form [name="custom-${lineId}"]`)
		if (customInput) { customInput.remove() }
		// Supprimer aussi l'input weight si present (vente au poids).
		// Sinon il reste dans le formulaire : la garde stock de tarif.js
		// compterait encore cette pesee retiree du panier.
		// / Also remove weight input (weight sale), otherwise the tarif.js
		// stock guard would still count this removed weighing.
		const weightInput = document.querySelector(`#addition-form [name="weight-${lineId}"]`)
		if (weightInput) { weightInput.remove() }
	} else {
		// Flash rouge sur la ligne décrémentée
		// / Red flash on the decremented line
		additionFlashRetrait(lineId)
	}

	// Met à jour la tuile article (utilise le productUuid pour trouver la tuile)
	// / Updates article tile (uses productUuid to find the tile)
	sendEvent('organizerMsg', '#event-organizer', {
		src: { file: 'addition.js', method: 'additionAppliquerNouvelleQuantite' },
		msg: 'additionRemoveArticle',
		data: { uuid: productUuid, quantity }
	})

	const totalAddition = calculateTotal()

	sendEvent('organizerMsg', '#event-organizer', {
		src: { file: 'addition.js', method: 'additionAppliquerNouvelleQuantite' },
		msg: 'additionTotalChange',
		data: { totalAddition }
	})

	document.querySelector('#addition-total').value = totalAddition
	additionMajEntete()
}

/**
 * Champs du client ranges dans #addition-form pendant un paiement.
 * Ils sont ajoutes par hx_display_type_payment.html (client identifie) et par
 * hx_formulaire_identification_client.html (saisie email / nom).
 * / Client fields stored in #addition-form during a payment.
 */
const CHAMPS_DU_CLIENT = ['email_adhesion', 'prenom_adhesion', 'nom_adhesion', 'newsletter_adhesion']

/**
 * Contexte du panier range dans #addition-form pour identifier_client()
 * (ajoute par hx_display_type_payment.html et hx_lire_nfc_client.html).
 * / Cart context stored in #addition-form for identifier_client().
 */
const CHAMPS_DU_CONTEXTE_DU_PANIER = ['panier_a_recharges', 'panier_a_adhesions', 'panier_a_billets', 'moyens_paiement']

/**
 * Oublie le client de la vente precedente
 * / Forgets the previous sale's client
 *
 * LOCALISATION : laboutik/static/js/addition.js
 *
 * POURQUOI : l'email, le prenom, le nom et la carte lue restent dans
 * #addition-form apres une vente. A la vente suivante, avec une carte
 * ANONYME, le serveur n'a pas de proprietaire de carte : il se rabat sur
 * l'email du formulaire (identifier_client, _creer_billets...). Avec un email
 * perime, c'etait le client d'avant qui recevait les billets.
 * On efface donc ces champs :
 * - a la remise a zero du panier (additionReset) ;
 * - au debut de chaque identification (hx_display_type_payment.html).
 * / WHY: with a stale email, an anonymous card's tickets went to the previous
 *   client. Cleared on cart reset and at the start of every identification.
 *
 * Retire : email_adhesion, prenom_adhesion, nom_adhesion, newsletter_adhesion.
 * Vide : tag_id (#nfc-tag-id, champ permanent du formulaire), et les recharges
 * ajoutees au client (#addition-recharges-du-client) : elles appartiennent a
 * l'ecran « client identifie » de ce client seulement.
 */
function additionOublierLeClient() {
	const form = document.querySelector('#addition-form')
	for (const nomDuChamp of CHAMPS_DU_CLIENT) {
		const champ = form.querySelector(`input[name="${nomDuChamp}"]`)
		if (champ) {
			champ.remove()
		}
	}
	const champCarteLue = form.querySelector('#nfc-tag-id')
	if (champCarteLue) {
		champCarteLue.value = ''
	}
	// Recharges ajoutees a l'ecran « client identifie » (hx_display_type_payment.html)
	// / Top-ups added on the identified-client screen
	const conteneurDesRechargesDuClient = form.querySelector('#addition-recharges-du-client')
	if (conteneurDesRechargesDuClient) {
		conteneurDesRechargesDuClient.innerHTML = ''
	}
}

/**
 * Réinitialise le panier
 * / Resets cart
 * 
 * Handler de 'additionReset'. Vide tout :
 * - Supprime les inputs 'repid-*'
 * - Vide #addition-list
 * - Réinitialise les champs du formulaire
 * 
 * Déclenché par clic sur RESET → 'resetArticles' → tibilletUtils.js → CETTE FONCTION
 */
function additionReset() {
	const allInputs = document.querySelectorAll('#addition-form input')
	allInputs.forEach((input) => {
		const inputName = input.getAttribute('name')
		// Supprime les inputs repid-*, custom-* (prix libre) et weight-* (vente au poids)
		// / Removes repid-*, custom-* (free price) and weight-* (weight sale) inputs
		if (inputName.startsWith('repid-') || inputName.startsWith('custom-') || inputName.startsWith('weight-')) {
			input.remove()
		}
	})

	// Remet le placeholder "Panier vide" (le texte traduit est dans data-empty-text)
	// / Restores "Empty cart" placeholder (translated text is in data-empty-text)
	const additionList = document.querySelector('#addition-list')
	const emptyText = additionList.dataset.emptyText || 'Panier vide'
	additionList.innerHTML = `
		<div id="addition-empty" class="BF-col addition-placeholder" data-testid="addition-empty-placeholder">
			<span class="material-symbols-outlined" aria-hidden="true">shopping_basket</span>
			<span>${emptyText}</span>
		</div>
	`
	document.querySelector('#addition-comportement').value = ''
	document.querySelector('#addition-total').value = ''
	document.querySelector('#addition-moyen-paiement').value = ''
	document.querySelector('#addition-uuid-transaction').value = ''
	document.querySelector('#addition-given-sum').value = ''
	// Le client suivant n'herite pas du prenom ou du bipper (commentaire.js)
	// / The next customer does not inherit the comment
	commentaireEcrire('')
	// Vente terminee : on oublie sa cle d'idempotence. La vente suivante
	// recevra une nouvelle cle en passant par moyens_paiement.
	// / Sale finished: forget its idempotency key (next sale gets a new one).
	const champCleIdempotence = document.querySelector('#addition-cle-idempotence')
	if (champCleIdempotence) {
		champCleIdempotence.value = ''
	}

	// Oublier le client et le contexte du panier de la vente qui se termine :
	// sinon la vente suivante (carte anonyme) reprendrait ce client.
	// / Forget the finished sale's client and cart context.
	additionOublierLeClient()
	for (const nomDuChamp of CHAMPS_DU_CONTEXTE_DU_PANIER) {
		const champ = document.querySelector(`#addition-form input[name="${nomDuChamp}"]`)
		if (champ) {
			champ.remove()
		}
	}

	// Réinitialise l'URL et le trigger HTMX du formulaire.
	// additionDisplayPaymentTypes() change hx-trigger vers 'click',
	// additionManageForm('postUrl') change hx-post vers /payer/.
	// Sans ce reset, le 2ème paiement envoie directement à /payer/ sans passer par /moyens_paiement/.
	// / Reset the form's HTMX URL and trigger.
	// Without this, the 2nd payment posts directly to /payer/ skipping /moyens_paiement/.
	const form = document.querySelector('#addition-form')
	const urlInitiale = form.getAttribute('data-url-reset')
	if (urlInitiale) {
		form.setAttribute('hx-post', urlInitiale)
	}
	form.setAttribute('hx-trigger', 'validerPaiement')
	htmx.process(form)

	const totalAddition = calculateTotal()

	sendEvent('organizerMsg', '#event-organizer', {
		src: { file: 'addition.js', method: 'additionReset' },
		msg: 'additionTotalChange',
		data: { totalAddition }
	})

	document.querySelector('#addition-total').value = totalAddition
	additionMajEntete()
}

/**
 * Affiche les types de paiement
 * / Displays payment types
 *
 * Handler de 'additionDisplayPaymentTypes'. Appelé par clic sur VALIDER.
 *
 * Logique :
 * - Si panier vide : affiche #message-no-article
 * - Si articles présents : déclenche le formulaire HTMX pour charger les options de paiement
 *
 * IMPORTANT - GESTION DE L'URL :
 * L'URL de l'endpoint est définie dans le template addition.html via hx-post.
 * NE PAS utiliser form.setAttribute('hx-post', ...) ici car cela écraserait l'URL
 * correcte par une chaîne littérale (cause du bug 404 précédent).
 *
 * Déclenché par clic VALIDER → 'additionDisplayPaymentTypes' → tibilletUtils.js → CETTE FONCTION
 */
function additionDisplayPaymentTypes() {
	let nbArticles = 0
	const form = document.querySelector('#addition-form')

	// Fermer l'overlay tarif s'il est encore ouvert (vrac/multi-tarif).
	// Sans ca, #products contient toujours l'overlay numpad au moment du paiement
	// et le broadcast WebSocket post-vente ne trouve pas les badges stock cibles
	// (htmx:oobErrorNoTarget). Cf. Session 35 §10.2.
	// / Close the rate overlay if still open. Without this, #products holds the
	// numpad overlay during payment and the post-sale WS broadcast can't find
	// the stock badge targets (htmx:oobErrorNoTarget).
	if (typeof tarifClose === 'function') {
		tarifClose()
	}

	// Compte les articles (inputs repid-*)
	form.querySelectorAll('input').forEach(ele => {
		const name = ele.getAttribute('name')
		if (name.includes('repid-')) {
			nbArticles++
		}
	})

	// Mode restaurant : une table qui a une addition se paie meme panier vide,
	// meme a 0 €. Le nombre d'articles vient du bandeau de table
	// (partial/_addition_de_table.html, data-addition-articles).
	// / Restaurant mode: a table with a bill can be paid with an empty cart, even
	// at 0 €. The article count comes from the table banner.
	const bandeauDeTable = document.querySelector('#addition-table')
	const articlesDeLAddition = bandeauDeTable ? Number(bandeauDeTable.dataset.additionArticles) || 0 : 0

	if (nbArticles <= 0 && articlesDeLAddition <= 0) {
		document.querySelector('#message-no-article').classList.remove('hide')
	} else {
		/**
		 * CORRECTION DU BUG 404 :
		 * ------------------------
		 * L'URL est déjà définie dans le template addition.html via :
		 * hx-post="{% url 'laboutik-paiement-moyens_paiement' %}"
		 * 
		 * Ancien code (supprimé) :
		 * form.setAttribute('hx-post', 'hx_display_type_payment')
		 * → Cette ligne écrasait l'URL correcte par une chaîne littérale,
		 *   causant une requête vers /hx_display_type_payment (404)
		 * 
		 * SOLUTION : On ne touche PAS à hx-post, l'URL est déjà bonne dans le HTML.
		 * On configure seulement hx-trigger='click' pour déclencher la requête.
		 */

		// Active le déclenchement au clic
		form.setAttribute('hx-trigger', 'click')

		// Processe HTMX pour prendre en compte le nouvel attribut hx-trigger
		htmx.process(form)

		// Déclenche le formulaire pour charger partial/hx_display_type_payment.html
		form.click()
	}
}

/**
 * Modifie dynamiquement le formulaire
 * / Dynamically modifies form
 * 
 * Handler de 'additionManageForm'. Permet aux partials HTMX de modifier le formulaire.
 * 
 * Actions supportées (actionType) :
 * - 'updateInput' : Met à jour valeur d'un input (selector, value)
 * - 'postUrl' : Change l'URL HTMX (value)
 * - 'submit' : Soumet le formulaire
 * 
 * Appelée depuis les partials via askAdditionManageForm() dans tibilletUtils.js
 * 
 * @param {Object} event - Événement avec event.detail contenant actionType, selector, value
 */
function additionManageForm(event) {
	console.log('-> additionManageForm - event.detail =', event.detail)
	try {
		const data = event.detail
		const form = document.querySelector('#addition-form')

		// create,populate or update an input value from is attribute name
		// data {actionType: 'createAndPopInput', name: 'panier_type', value: 'xxx'}
		if (data.actionType === 'createAndPopInput') {
			let input = form.querySelector(`input[name="${data.name}"]`)
			if (!input) {
				input = document.createElement('input')
				input.name = data.name
				form.appendChild(input)
			}
			input.value = data.value
		}

		if (data.actionType === 'updateInput') {
			form.querySelector(data.selector).value = data.value
		}

		// Debut d'une identification : oublier le client precedent
		// data {actionType: 'oublierLeClient'}
		// / Start of an identification: forget the previous client
		if (data.actionType === 'oublierLeClient') {
			additionOublierLeClient()
		}

		if (data.actionType === 'postUrl') {
			form.setAttribute('hx-post', data.value)
			htmx.process(form)
		}

		if (data.actionType === 'submit') {
			form.setAttribute('hx-trigger', 'click')
			htmx.process(form)
			form.click()
		}

	} catch (error) {
		console.log('-> addition.js - additionManageForm,', error)
	}
}

/**
 * INITIALISATION - Attache les handlers sur #addition
 * / Initialization - Attaches handlers on #addition
 */
/**
 * Remet dans le panier les lignes d'une vente en pause qu'on reprend
 * / Puts back into the cart the lines of a resumed paused sale
 *
 * LOCALISATION : laboutik/static/js/addition.js
 *
 * Les lignes viennent du serveur, dans <template id="vente-a-reprendre">
 * (partial/_reprendre_la_vente.html), une balise par ligne avec ses data-*.
 * Chaque ligne passe par additionInsertArticle, la fonction qu'appelle un clic
 * sur une tuile. On l'appelle directement : l'aiguilleur d'evenements
 * (tibilletUtils.js) n'est peut-etre pas encore pret au chargement. Le serveur
 * recalcule tout a l'encaissement, comme pour n'importe quel panier.
 *
 * additionInsertArticle cree l'input repid-* a 1 : on y remet la vraie quantite.
 * Le badge de la tuile (#article-quantity-number-<produit>) est mis a jour aussi.
 *
 * COMMUNICATION :
 * Appelle : additionInsertArticle (une fois par ligne)
 * Appelle : additionMajTotal (le total, une fois les quantites remises)
 */
function additionReprendreLaVente() {
	const modele = document.querySelector('#vente-a-reprendre')
	if (!modele) {
		return
	}
	const devise = modele.dataset.devise || ''
	const lignes = modele.content.querySelectorAll('[data-line-id]')
	lignes.forEach((ligne) => {
		const quantite = Number(ligne.dataset.quantite) || 0
		if (quantite <= 0) {
			return
		}
		const ligneAUnSeulTarif = ligne.dataset.unSeulTarif === 'oui'
		additionInsertArticle({
			detail: {
				uuid: ligne.dataset.uuid,
				price: Number(ligne.dataset.prix),
				quantity: quantite,
				name: ligne.dataset.nom,
				currency: devise,
				priceUuid: ligneAUnSeulTarif ? null : ligne.dataset.priceUuid,
				lineId: ligne.dataset.lineId
			}
		})

		// La vraie quantite dans l'input poste / The real quantity in the posted input
		const champ = document.querySelector(`#addition-form [name="repid-${ligne.dataset.lineId}"]`)
		if (champ) {
			champ.value = quantite
		}

		// Le badge de la tuile du produit / The product tile badge
		const badge = document.querySelector(`#article-quantity-number-${ligne.dataset.uuid}`)
		if (badge) {
			badge.innerText = (Number(badge.innerText) || 0) + quantite
			if (typeof afficherBadgeQuantite === 'function') {
				afficherBadgeQuantite(badge)
			}
		}
	})

	// Le commentaire saisi avant la pause (commentaire.js)
	// / The comment typed before the pause
	commentaireEcrire(modele.dataset.commentaire)

	// Le total, recalcule avec les vraies quantites
	// / The total, recomputed with the real quantities
	const totalAddition = calculateTotal()
	additionMajTotal({ detail: { totalAddition } })
	document.querySelector('#addition-total').value = totalAddition
	additionMajEntete()
	modele.remove()
}

document.addEventListener('DOMContentLoaded', () => {
	document.querySelector('#addition').addEventListener('additionInsertArticle', additionInsertArticle)
	document.querySelector('#addition').addEventListener('additionMajTotal', additionMajTotal)
	document.querySelector('#addition').addEventListener('additionReset', additionReset)
	document.querySelector('#addition').addEventListener('additionDisplayPaymentTypes', additionDisplayPaymentTypes)
	document.querySelector('#addition').addEventListener('additionManageForm', additionManageForm)

	// Appui long (1 s) sur un bouton "-" du ticket : enleve toute la ligne.
	// Le conteneur est #addition : il n'est jamais remplace, alors que le contenu
	// de #addition-list est vide par additionReset(). longpress.js est charge par
	// la page (common_user_interface.html) ; la garde
	// typeof laisse le ticket fonctionner (clic court) si une page l'oublie.
	// / Long press (1 s) on a ticket "-" button removes the whole line.
	if (typeof initLongPress === 'function') {
		initLongPress({
			container: document.querySelector('#addition'),
			selector: '.addition-remove-btn',
			delay: 1000,
			moveThreshold: 10
		})
		document.querySelector('#addition').addEventListener('longpress', (event) => {
			const boutonMoins = event.detail.element
			if (!boutonMoins.classList.contains('addition-remove-btn')) { return }
			additionSupprimerLigne(boutonMoins.dataset.lineId)
		})
	}

	// Apres chaque reponse htmx (ajout a la table, paiement...), le bandeau de table
	// et le bouton « Encaisser » ont pu etre remplaces hors bande : on recalcule quel
	// bouton principal montrer. afterSettle part de l'element qui a fait la requete,
	// toujours dans la page, et remonte jusqu'a body.
	// / After each htmx answer the table banner and pay button may have been swapped
	// out of band: recompute which primary button shows.
	document.body.addEventListener('htmx:afterSettle', () => {
		if (document.querySelector('#addition-table-encaisser-zone')) {
			additionMajEntete()
		}
	})

	// Vente en pause reprise depuis l'ecran Ventes : ses lignes reviennent
	// / Paused sale resumed from the Sales screen: its lines come back
	additionReprendreLaVente()
})
