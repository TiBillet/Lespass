/**
 * ARTICLES.JS - GESTION DE LA GRILLE D'ARTICLES
 * / Article grid management
 *
 * LOCALISATION : laboutik/static/js/articles.js
 *
 * Gere l'affichage et la selection des articles :
 * - Detection des clics sur les articles
 * - Incrementation des quantites
 * - Filtrage par categorie
 *
 * COMMUNICATION :
 * Emet : 'articlesAdd' (vers #addition via tibilletUtils.js)
 * Recoit : 'articlesRemove', 'articlesReset', 'articlesDisplayCategory'
 *
 * NOTE : le verrouillage par groupe (data-group) a ete supprime.
 * Les paniers mixtes (VT + RE + AD) sont desormais autorises
 * grace au flow d'identification client unifie (session 05).
 * / NOTE: group-based locking (data-group) has been removed.
 * Mixed carts (VT + RE + AD) are now allowed
 * thanks to the unified client identification flow (session 05).
 */

/**
 * Affiche le badge de quantite et relance son rebond
 * / Shows the quantity badge and replays its pop
 *
 * La classe badge-visible est deja posee des le 2e ajout : sans retrait +
 * reflow force, l'animation qty-pop (articles.css) ne rejouerait jamais.
 * / badge-visible is already set from the 2nd add on: without removing it and
 * forcing a reflow, the qty-pop animation (articles.css) would never replay.
 *
 * @param {HTMLElement} eleQuantity - Le <span class="badge"> de la tuile
 */
function afficherBadgeQuantite(eleQuantity) {
	eleQuantity.classList.remove('badge-visible')
	void eleQuantity.offsetWidth  // reflow force / forced reflow
	eleQuantity.classList.add('badge-visible')
}

/**
 * Incrémente la quantité et émet l'événement d'ajout
 * / Increments quantity and emits add event
 * 
 * Appelée par manageKey() après un clic sur un article.
 * Met à jour l'affichage de la quantité sur la tuile et émet 'articlesAdd'
 * qui sera routé vers addition.js:additionInsertArticle().
 * 
 * @param {String} uuid - UUID de l'article
 * @param {String} price - Prix en centimes
 * @param {String} name - Nom de l'article
 * @param {String} currency - Symbole monétaire
 */
function addArticle(uuid, price, name, currency) {
	try {
		const eleQuantity = document.querySelector(`#article-quantity-number-${uuid}`)
		let quantity = Number(eleQuantity.innerText)
		quantity++
		eleQuantity.innerText = quantity

		// Rend le badge visible et relance le rebond
		// / Makes badge visible and replays the pop
		afficherBadgeQuantite(eleQuantity)

		// Envoie l'événement pour ajouter au panier
		sendEventOrganizer({
			src: { file: 'articles.js', method: 'addArticle' },
			msg: 'articlesAdd',
			data: { uuid, price, quantity, name, currency }
		})
	} catch (error) {
		console.log('-> article.js - addArticle,', error)
	}
}

/**
 * Contenance d'un tarif : quantite de stock retiree par unite vendue.
 * / Price contenance: stock quantity removed per unit sold.
 *
 * LOCALISATION : laboutik/static/js/articles.js
 *
 * Lue sur la tuile article (#products [data-uuid]) :
 * - avec priceUuid : dans data-tarifs (tarifs[].contenance) ;
 * - sans priceUuid (mono-tarif) : dans data-contenance.
 * Valeur par defaut : 1 (une piece).
 *
 * @param {String} productUuid - UUID du produit
 * @param {String|null} priceUuid - UUID du tarif, ou null pour le tarif principal
 * @returns {Number}
 */
function contenanceDuTarif(productUuid, priceUuid) {
	const tuile = document.querySelector(`#products [data-uuid="${productUuid}"]`)
	if (!tuile) {
		return 1
	}
	if (priceUuid) {
		const tarifsDeLaTuile = JSON.parse(tuile.dataset.tarifs || '[]')
		for (const tarif of tarifsDeLaTuile) {
			if (tarif.price_uuid === priceUuid) {
				return Number(tarif.contenance) || 1
			}
		}
	}
	return Number(tuile.dataset.contenance) || 1
}

/**
 * Quantite de stock deja demandee par le panier pour un produit.
 * / Stock quantity already requested by the cart for a product.
 *
 * LOCALISATION : laboutik/static/js/articles.js
 *
 * Meme calcul que le serveur (laboutik/views.py:_valider_stock_panier) :
 * - ligne au poids : la quantite pesee (input weight-<ligne>) ;
 * - autre ligne : quantite x contenance du tarif.
 * Les lignes du produit sont les inputs repid-<uuid> et repid-<uuid>--<tarif>[--N]
 * du formulaire #addition-form (crees par addition.js).
 *
 * @param {String} productUuid - UUID du produit
 * @returns {Number} quantite en unite de stock (pieces, g ou cl)
 */
function quantiteDuProduitDejaAuPanier(productUuid) {
	let quantiteTotale = 0
	const inputsDuPanier = document.querySelectorAll('#addition-form input[name^="repid-"]')

	for (const inputLigne of inputsDuPanier) {
		const lineId = inputLigne.name.replace('repid-', '')
		const morceauxDeLaLigne = lineId.split('--')
		// Le debut de la ligne doit etre exactement l'uuid du produit
		// / The line must start with exactly this product uuid
		if (morceauxDeLaLigne[0] !== productUuid) {
			continue
		}

		const inputPoids = document.querySelector(`#addition-form [name="weight-${lineId}"]`)
		if (inputPoids) {
			quantiteTotale += Number(inputPoids.value) || 0
			continue
		}

		const priceUuid = morceauxDeLaLigne[1] || null
		const quantiteDeLaLigne = Number(inputLigne.value) || 0
		quantiteTotale += quantiteDeLaLigne * contenanceDuTarif(productUuid, priceUuid)
	}
	return quantiteTotale
}

/**
 * Garde stock au clic : refuse un ajout qui depasserait le stock.
 * / Click stock guard: refuses an addition that would exceed the stock.
 *
 * LOCALISATION : laboutik/static/js/articles.js
 *
 * Ne bloque QUE si le produit gere un stock ET interdit la vente hors stock.
 * Les infos sont lues sur le badge de la tuile (#stock-badge-<uuid>),
 * que le WebSocket remplace apres chaque changement de stock (hx_stock_badge.html).
 * Le serveur refait le controle au clic VALIDER : il reste autoritaire.
 *
 * Si l'ajout est refuse : le clic est bloque TOUT DE SUITE (pas d'attente reseau),
 * puis on demande le message au serveur, qui relit le stock en base :
 * GET /laboutik/paiement/stock_insuffisant/ → popup standard hx_messages.html
 * dans #messages (meme swap que le formulaire du panier : outerHTML).
 *
 * Appelee par : manageKey() (tuile mono-tarif) et tarif.js:addArticleWithPrice().
 *
 * @param {String} productUuid - UUID du produit
 * @param {Number} quantiteAAjouter - quantite de stock que l'ajout va demander
 * @returns {Boolean} true si l'ajout est autorise
 */
function verifierStockAvantAjout(productUuid, quantiteAAjouter) {
	const badgeStock = document.querySelector(`#stock-badge-${productUuid}`)
	// Pas de badge ou pas de stock gere : rien a verifier
	// / No badge or no managed stock: nothing to check
	if (!badgeStock || badgeStock.dataset.stockQuantite === undefined) {
		return true
	}
	// Vente hors stock autorisee : on laisse passer
	// / Out-of-stock sale allowed: let it through
	if (badgeStock.dataset.autoriserHorsStock !== 'false') {
		return true
	}

	const stockDisponible = Number(badgeStock.dataset.stockQuantite)
	const quantiteDejaAuPanier = quantiteDuProduitDejaAuPanier(productUuid)
	const quantiteTotaleDemandee = quantiteDejaAuPanier + quantiteAAjouter
	if (quantiteTotaleDemandee <= stockDisponible) {
		return true
	}

	// Refus : le texte (traduit, quantites lisibles) est ecrit par le serveur.
	// / Refused: the (translated, readable) text is written by the server.
	const parametres = new URLSearchParams({
		product_uuid: productUuid,
		quantite_au_panier: quantiteDejaAuPanier,
		quantite_a_ajouter: quantiteAAjouter,
	})
	htmx.ajax('GET', '/laboutik/paiement/stock_insuffisant/?' + parametres.toString(), {
		target: '#messages',
		swap: 'outerHTML'
	})
	return false
}

/**
 * Gere la selection d'un article (clic)
 * / Manages article selection (click)
 *
 * Ecouteur principal attache a #products (delegation d'evenements).
 * Declenche a chaque clic sur une tuile article.
 *
 * Actions :
 * 1. Recupere les donnees de l'article (uuid, price, name, currency)
 * 2. Si multi-tarif → ouvre la selection de tarif
 * 3. Sinon → appelle addArticle() pour incrementer et emettre l'evenement
 *
 * @param {Object} event - Evenement clic
 */
function manageKey(event) {
	const ele = event.target.parentNode

	// Le clic peut venir d'un element deja retire de la page.
	// Exemple : toucher le voile de la popup tarif (tarif.js) la supprime,
	// puis le clic remonte jusqu'ici. Son parent vaut alors null.
	// / The click may come from an element already removed from the page
	// (e.g. the rate popup veil): its parent is then null.
	if (!ele) {
		return
	}

	if (ele.classList.contains('article-container')) {
		const methodeCaisse = ele?.dataset?.methodeCaisse
		// RE = recharge monnaie / RC = recharge cadeau / TM = recharge temps / VT = vente (service direct)

		// articles "ordinaires"
		if (methodeCaisse !== 'VC') {
			// Si le stock est bloquant (rupture + vente hors stock interdite),
			// on ignore le clic — l'article est grisé visuellement.
			// / If stock is blocking (out of stock + sales not allowed),
			// ignore the click — the article is visually greyed out.
			// L'attribut HTML est data-stock-bloquant : le navigateur le range
			// dans dataset.stockBloquant (tirets -> camelCase).
			// Ne pas ecrire dataset.stock_bloquant : ca lit data-stock_bloquant, qui n'existe pas.
			// / HTML attribute data-stock-bloquant maps to dataset.stockBloquant.
			if (ele.dataset.stockBloquant === 'true') {
				return
			}

			const articleUuid = ele.dataset.uuid
			const articlePrice = ele.dataset.price
			const articleName = ele.dataset.name
			const articleCurrency = ele.dataset.currency
			const multiTarif = ele.dataset.multiTarif === 'true'

			// Si l'article a plusieurs tarifs ou un prix libre → ouvrir la selection de tarif
			// au lieu d'ajouter directement au panier.
			// / If the article has multiple rates or free price → open rate selection
			// instead of adding directly to cart.
			if (multiTarif) {
				sendEvent('organizerMsg', '#event-organizer', {
					src: { file: 'articles.js', method: 'manageKey' },
					msg: 'tarifSelection',
					data: {
						uuid: articleUuid,
						name: articleName,
						tarifs: JSON.parse(ele.dataset.tarifs),
						currency: articleCurrency,
					}
				})
				return
			}

			// Garde stock : ce clic ajoute "contenance" au panier (1 piece, 50 cl...)
			// / Stock guard: this click adds "contenance" to the cart
			if (!verifierStockAvantAjout(articleUuid, contenanceDuTarif(articleUuid, null))) {
				return
			}

			addArticle(articleUuid, articlePrice, articleName, articleCurrency)
		} else {
			// remboursement carte
			// Recupere uuid_pv depuis #addition-form. Le responsable de caisse est
			// lu dans la session par le serveur.
			// / Retrieves uuid_pv from #addition-form. The manager comes from the session.
			const form = document.querySelector('#addition-form')
			const uuidPv = form.querySelector('input[name="uuid_pv"]').value
			const params = new URLSearchParams({ uuid_pv: uuidPv })
			htmx.ajax('GET', '/laboutik/paiement/vider_carte/overlay/?' + params.toString(), {
				target: '#messages',
				swap: 'innerHTML'
			})
		}
	}
}

/**
 * Met à jour la quantité sur la tuile (Handler)
 * / Updates quantity display on tile
 * 
 * Reçoit 'articlesRemove' depuis addition.js quand on retire un article du panier.
 * Synchronise l'affichage de la quantité sur la tuile avec le panier.
 * 
 * Flux : addition.js:additionRemoveArticle() → 'additionRemoveArticle' → 
 *        tibilletUtils.js → 'articlesRemove' → CETTE FONCTION
 * 
 * @param {Object} event - Événement avec event.detail.uuid et event.detail.quantity
 */
function articlesRemove(event) {
	const { uuid, quantity } = event.detail

	try {
		const article = document.querySelector(`#products div[data-uuid="${uuid}"]`)
		const eleQuantity = article.querySelector(`#article-quantity-number-${uuid}`)
		eleQuantity.innerText = quantity

		// Cache le badge quand la quantite revient a zero
		// / Hides badge when quantity returns to zero
		if (quantity <= 0) {
			eleQuantity.classList.remove('badge-visible')
		}
	} catch (error) {
		console.log('-> article.js - articlesRemove,', error)
	}
}

/**
 * Reinitialise l'affichage de tous les articles (Handler)
 * / Resets all articles display
 *
 * Recoit 'articlesReset' depuis common_user_interface.html (bouton RESET).
 * Reinitialise completement l'affichage des articles :
 * - Remet toutes les quantites a 0
 * - Cache les badges de quantite
 *
 * Flux : clic RESET → 'resetArticles' → tibilletUtils.js → 'articlesReset' → CETTE FONCTION
 */
function articlesReset() {
	try {
		document.querySelectorAll('#products .article-container').forEach(article => {
			const uuid = article.dataset.uuid
			const eleQuantity = document.querySelector(`#article-quantity-number-${uuid}`)
			eleQuantity.innerText = 0

			// Cache le badge (quantite remise a zero)
			// / Hides badge (quantity reset to zero)
			eleQuantity.classList.remove('badge-visible')
		})

	} catch (error) {
		console.log('-> article.js - articlesReset,', error)
	}
}

/**
 * Filtre l'affichage des articles par catégorie
 * / Filters article display by category
 *
 * LOCALISATION : laboutik/static/js/articles.js
 *
 * Reçoit l'événement 'articlesDisplayCategory' depuis categories.html.
 * Montre ou cache les articles selon leur classe CSS 'cat-<uuid>'.
 *
 * FLUX :
 * 1. Clic catégorie dans categories.html:manageCategories()
 * 2. Routage via tibilletUtils.js:eventsOrganizer()
 * 3. CETTE FONCTION filtre les articles visibles
 *
 * Si 'cat-all' : tous les articles sont visibles.
 * Sinon : seuls les articles qui ont la classe 'cat-<uuid>' sont visibles.
 *
 * @param {Object} event - Événement avec event.detail.category ('cat-all' ou 'cat-<uuid>')
 */
function articlesDisplayCategory(event) {
	const category = event.detail.category
	try {
		// Sélectionne tous les articles de la grille
		// / Selects all articles in the grid
		const tousLesArticles = document.querySelectorAll('#products .article-container')

		if (category === 'cat-all') {
			// Afficher tous les articles
			// / Show all articles
			for (const article of tousLesArticles) {
				article.style.display = ''
			}
		} else {
			// Afficher uniquement les articles de cette catégorie
			// / Show only articles of this category
			for (const article of tousLesArticles) {
				if (article.classList.contains(category)) {
					article.style.display = ''
				} else {
					article.style.display = 'none'
				}
			}
		}
	} catch (error) {
		console.log('-> article.js - articlesDisplayCategory,', error)
	}
}

/**
 * INITIALISATION - Attache les écouteurs sur #products
 * / Initialization - Attaches listeners on #products
 * 
 * Attache 4 écouteurs via délégation sur #products :
 * - 'click' → manageKey() : Détecte les clics sur les articles
 * - 'articlesRemove' → articlesRemove() : Maj quantité depuis panier
 * - 'articlesReset' → articlesReset() : Réinitialise tout (bouton RESET)
 * - 'articlesDisplayCategory' → articlesDisplayCategory() : Filtre par catégorie
 */
/**
 * Synchronise l'état bloquant de tous les badges stock vers les containers articles.
 * / Syncs blocking state from all stock badges to their article containers.
 *
 * LOCALISATION : laboutik/static/js/articles.js
 *
 * Appelée après chaque message WebSocket (htmx:wsAfterMessage).
 * Parcourt tous les badges stock et propage data-stock-bloquant
 * vers le container parent (.article-container).
 *
 * Les <script> dans du HTML WebSocket ne sont PAS exécutés par HTMX.
 * Cette fonction remplace les scripts inline du template OOB.
 *
 * COMMUNICATION :
 * Reçoit : 'htmx:wsAfterMessage' (HTMX ws extension — après réception message WebSocket)
 */
function syncStockBloquantApresWebSocket() {
	try {
		// Parcourir tous les badges stock présents dans le DOM
		// / Loop through all stock badges in the DOM
		const tousLesBadges = document.querySelectorAll('[id^="stock-badge-"]')

		for (const badgeDiv of tousLesBadges) {
			const productUuid = badgeDiv.id.replace('stock-badge-', '')
			const articleContainer = document.querySelector(`[data-uuid="${productUuid}"]`)
			if (!articleContainer) {
				continue
			}

			// Propager l'état bloquant du badge vers le container
			// / Propagate blocking state from badge to container
			// data-stock-bloquant (HTML) = dataset.stockBloquant (JS)
			// / data-stock-bloquant (HTML) = dataset.stockBloquant (JS)
			if (badgeDiv.dataset.stockBloquant === 'true') {
				articleContainer.classList.add('article-bloquant')
				articleContainer.dataset.stockBloquant = 'true'
			} else {
				articleContainer.classList.remove('article-bloquant')
				delete articleContainer.dataset.stockBloquant
			}
		}
	} catch (error) {
		console.log('-> articles.js - syncStockBloquantApresWebSocket,', error)
	}
}

/**
 * Ferme le panel contextuel article (vide son contenu).
 * Appelé par les boutons [✕] dans les partials du panel.
 * / Closes the article context panel (empties its content).
 * Called by [✕] buttons in panel partials.
 *
 * LOCALISATION : laboutik/static/js/articles.js
 */
function closeArticlePanel() {
	document.getElementById('article-panel').innerHTML = ''
}

/**
 * Recalcule les badges de quantité des tuiles depuis le panier
 * / Rebuilds the tiles' quantity badges from the cart
 *
 * LOCALISATION : laboutik/static/js/articles.js
 *
 * Appelée par rechargerLaGrilleDArticles(), après le remplacement des tuiles.
 * Le badge d'une tuile compte les ajouts de ce produit au panier : c'est la
 * somme des quantités de ses lignes (#addition-form input[name^="repid-"]).
 * Une ligne s'appelle repid-<uuid du produit>, ou repid-<uuid>--<uuid du tarif>...
 * Même règle que addArticle() (articles.js) et addArticleWithPrice() (tarif.js).
 * / Badge = sum of the product's cart line quantities.
 */
function remettreLesBadgesDuPanier() {
	const quantiteParProduit = {}
	const inputsDuPanier = document.querySelectorAll('#addition-form input[name^="repid-"]')
	for (const inputLigne of inputsDuPanier) {
		const uuidDuProduit = inputLigne.name.replace('repid-', '').split('--')[0]
		const quantiteDeLaLigne = Number(inputLigne.value) || 0
		const quantiteDejaComptee = quantiteParProduit[uuidDuProduit] || 0
		quantiteParProduit[uuidDuProduit] = quantiteDejaComptee + quantiteDeLaLigne
	}

	for (const uuidDuProduit in quantiteParProduit) {
		const eleQuantity = document.querySelector(`#article-quantity-number-${uuidDuProduit}`)
		// Pas de tuile : l'article vient d'être retiré de ce point de vente.
		// Sa ligne reste au panier. / No tile: article removed from this point of sale.
		if (!eleQuantity) {
			continue
		}
		eleQuantity.innerText = quantiteParProduit[uuidDuProduit]
		eleQuantity.classList.add('badge-visible')
	}
}

/**
 * Recharge les tuiles et les catégories de CETTE caisse
 * / Reloads this POS's tiles and categories
 *
 * LOCALISATION : laboutik/static/js/articles.js
 *
 * Handler de l'événement 'articleModifieDepuisLePanneau'.
 * FLUX : écran du mode gérant du panneau article (catégorie, points de vente,
 * tarifs, apparence) -> ArticlePanelViewSet (laboutik/views.py) -> en-tête
 * HX-Trigger -> htmx émet l'événement -> CETTE FONCTION.
 *
 * On redemande la page du point de vente (même URL), puis on ne garde que
 * l'INTÉRIEUR de #products et de #categories (option select de htmx).
 * Les conteneurs eux-mêmes restent en place : leurs écouteurs (clic, clic long,
 * catégories) sont posés sur eux, ils ne sont donc pas perdus.
 * Le panier (#addition) n'est pas touché : la vente en cours est gardée.
 * Les nouvelles tuiles arrivent avec un badge à 0 : remettreLesBadgesDuPanier()
 * les recalcule ensuite depuis le panier. INDISPENSABLE : addArticle() lit la
 * quantité sur le badge. Un badge à 0 ferait repasser une ligne de 3 à 1.
 * Le script de categories.html est hors de #categories : il n'est pas rejoué.
 * / Re-fetches the POS page and swaps only the children of #products and
 * #categories, so listeners and the current cart are kept. Badges are then
 * rebuilt from the cart, because addArticle() reads the quantity from the badge.
 */
function rechargerLaGrilleDArticles() {
	const urlDuPointDeVente = window.location.href
	htmx.ajax('GET', urlDuPointDeVente, {
		target: '#products',
		select: '#products > *',
		swap: 'innerHTML'
	}).then(remettreLesBadgesDuPanier)
	htmx.ajax('GET', urlDuPointDeVente, {
		target: '#categories',
		select: '#categories > *',
		swap: 'innerHTML'
	})
}

document.addEventListener('DOMContentLoaded', () => {
	document.querySelector('#products').addEventListener('click', manageKey)
	document.querySelector('#products').addEventListener('articlesRemove', articlesRemove)
	document.querySelector('#products').addEventListener('articlesReset', articlesReset)
	document.querySelector('#products').addEventListener('articlesDisplayCategory', articlesDisplayCategory)

	// Après chaque message WebSocket, synchroniser l'état bloquant
	// des badges stock vers les containers articles.
	// / After each WebSocket message, sync blocking state
	// from stock badges to article containers.
	document.body.addEventListener('htmx:wsAfterMessage', syncStockBloquantApresWebSocket)

	// Un écran du mode gérant (panneau article) a modifié l'article : on recharge
	// les tuiles de cette caisse. / A manager screen changed the article: reload tiles.
	document.body.addEventListener('articleModifieDepuisLePanneau', rechargerLaGrilleDArticles)

	// Long press sur un article → charger le panel contextuel via HTMX
	// / Long press on article → load contextual panel via HTMX
	document.querySelector('#products').addEventListener('longpress', function (e) {
		const uuid = e.detail.productUuid
		if (!uuid) return
		htmx.ajax('GET', '/laboutik/article-panel/' + uuid + '/panel/', {
			target: '#article-panel',
			swap: 'innerHTML'
		})
	})
})
