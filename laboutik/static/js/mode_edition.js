/**
 * MODE_EDITION.JS — Mode édition de la caisse (mode gérant)
 * / POS edit mode (manager mode)
 *
 * LOCALISATION : laboutik/static/js/mode_edition.js
 * CHARGÉ PAR : laboutik/templates/laboutik/views/common_user_interface.html,
 *   seulement en mode gérant, après ext/Sortable.min.js.
 * STYLE : laboutik/static/css/mode_edition.css
 * SPEC : TECH_DOC/SESSIONS/MODE_EDITION_CAISSE/SPEC.md
 *
 * ÉTAT : une seule source, la classe « mode-edition » sur <body>.
 * Pas de variable globale pour l'état. Le mode n'est pas mémorisé : un
 * rechargement de la page revient en vente.
 *
 * EN MODE ÉDITION :
 * - toucher une tuile ouvre le panneau article (articles.js:manageKey) ;
 * - appuyer puis glisser une tuile ou une catégorie change sa place ;
 * - glisser directement fait défiler la grille ;
 * - le bandeau (#bandeau-mode-edition) recouvre les boutons VALIDER.
 *
 * FLUX D'UN GLISSÉ :
 * 1. SortableJS appelle quandUnGlisseCommence() puis quandUnGlisseFinit().
 * 2. On coupe les deux instances (le rechargement remplacerait une tuile en
 *    plein geste), on lit les uuid dans l'ordre du DOM.
 * 3. POST vers ModeEditionViewSet (laboutik/views.py). Le serveur décide des
 *    places : ce fichier n'a aucune logique métier.
 * 4. Dans tous les cas (succès ou erreur), articles.js:rechargerLaGrilleDArticles()
 *    recharge grille et menu, puis on réactive SortableJS.
 *
 * COMMUNICATION :
 * Appelé par : boutons « Modifier » (cotton/header.html) et « Terminer » (bandeau)
 * Appelle : rechargerLaGrilleDArticles(), lireLaCategorieActive() (articles.js)
 */

// Les deux instances SortableJS, créées une fois au chargement de la page.
// #products et #categories ne sont jamais remplacés (seulement leur contenu),
// donc les instances survivent aux rechargements de la grille.
// / The two SortableJS instances, created once. Containers are never replaced.
let instanceSortableDesArticles = null
let instanceSortableDesCategories = null

/**
 * Réglages SortableJS communs aux tuiles et aux catégories
 * / SortableJS settings shared by tiles and categories
 *
 * Choix pour le tactile (téléphone Android, WebView Sunmi, écran tactile) :
 * - forceFallback : SortableJS dessine lui-même le fantôme. Même rendu partout.
 * - delay + delayOnTouchOnly : au doigt, il faut un appui court avant de
 *   glisser. Un glissé direct fait défiler la grille. À la souris, pas de délai.
 * - touchStartThreshold : pendant le délai, un mouvement plus grand annule le
 *   glissé et laisse le navigateur faire défiler.
 * - fallbackTolerance : un mouvement de moins de 5 px reste un toucher (il ouvre
 *   le panneau article au lieu de lancer un glissé).
 * - supportPointer: false : SortableJS écoute touchmove (écouteur non passif)
 *   au lieu de pointermove, et appelle preventDefault() pendant le glissé
 *   (Sortable.js 1.15.6, _onTouchMove). C'est ce qui bloque le défilement de la
 *   grille sous le doigt. Sur un pointermove, preventDefault() ne bloque pas le
 *   défilement : le navigateur pourrait annuler le glissé (pointercancel).
 *   L'émulation Android de Chromium (tests E2E) passe avec les deux réglages :
 *   ce choix vaut pour les vrais appareils et reste à confirmer sur un Sunmi.
 *   Il ne change rien à la souris.
 * / Touch tuning: hold before drag, swipe scrolls, small moves stay taps,
 *   touch events (not pointer events) so the page does not steal the drag.
 */
function reglagesSortableCommuns(selecteurDesElementsDeplacables, fonctionDeFin) {
	return {
		draggable: selecteurDesElementsDeplacables,
		disabled: true,
		animation: 150,
		forceFallback: true,
		fallbackTolerance: 5,
		delay: 250,
		delayOnTouchOnly: true,
		touchStartThreshold: 8,
		supportPointer: false,
		onStart: quandUnGlisseCommence,
		onEnd: fonctionDeFin,
	}
}

/**
 * Le mode édition est-il actif ?
 * / Is edit mode active?
 */
function modeEditionEstActif() {
	return document.body.classList.contains('mode-edition')
}

/**
 * Active ou coupe les deux instances SortableJS
 * / Enables or disables both SortableJS instances
 */
function activerLeGlisse(actif) {
	if (instanceSortableDesArticles) {
		instanceSortableDesArticles.option('disabled', !actif)
	}
	if (instanceSortableDesCategories) {
		instanceSortableDesCategories.option('disabled', !actif)
	}
}

/**
 * Met à jour aria-pressed sur les boutons « Modifier » (grand et petit écran)
 * / Updates aria-pressed on both "Modifier" buttons
 */
function mettreAJourLesBoutonsModifier(actif) {
	for (const bouton of document.querySelectorAll('.bouton-mode-edition')) {
		bouton.setAttribute('aria-pressed', actif ? 'true' : 'false')
	}
}

/**
 * Passe la caisse en mode édition
 * / Switches the POS to edit mode
 */
function entrerEnModeEdition() {
	document.body.classList.add('mode-edition')
	mettreAJourLesBoutonsModifier(true)
	activerLeGlisse(true)
	mettreAJourLaTuileAjouter()
}

/**
 * Ramène la caisse en vente
 * / Back to sales mode
 */
function sortirDuModeEdition() {
	document.body.classList.remove('mode-edition')
	document.body.classList.remove('glisse-en-cours')
	mettreAJourLesBoutonsModifier(false)
	activerLeGlisse(false)
}

/**
 * Bouton « Modifier » : entre ou sort du mode édition
 * / "Modifier" button: toggles edit mode
 */
function basculerLeModeEdition() {
	if (modeEditionEstActif()) {
		sortirDuModeEdition()
	} else {
		entrerEnModeEdition()
	}
}

/**
 * Début d'un glissé : coupe le tremblement des tuiles (mode_edition.css).
 * Sans ça, l'animation CSS sur transform l'emporte sur le transform posé par
 * SortableJS, et le fantôme ne suit plus le doigt.
 * / Drag start: stops the wiggle, which would override SortableJS's transform.
 */
function quandUnGlisseCommence() {
	document.body.classList.add('glisse-en-cours')
}

// Durée pendant laquelle un clic qui suit un lâcher est ignoré.
// / How long a click following a drop is ignored.
const DUREE_SANS_CLIC_APRES_UN_LACHER_MS = 400

/**
 * Avale le clic qui suit un lâcher
 * / Swallows the click that follows a drop
 *
 * Selon le navigateur et le geste, un « click » peut arriver juste après le
 * lâcher, sur la tuile ou la catégorie déposée. SortableJS ne l'avale que si
 * l'élément n'a PAS changé de place, et jamais sous Chrome Android
 * (Sortable.js 1.15.6, ignoreNextClick). Sans ce filet, ce clic ouvrirait le
 * panneau article (articles.js:manageKey) ou sélectionnerait la catégorie
 * (categories.html:manageCategories).
 * Appelée seulement à la fin d'un VRAI glissé (onEnd) : un toucher normal
 * n'est jamais avalé.
 * / A click may follow the drop; SortableJS only swallows it when the item did
 * not move. Called only at the end of a real drag.
 */
function avalerLeClicQuiSuitLeLacher() {
	function avalerLeClic(evenement) {
		evenement.stopPropagation()
		evenement.preventDefault()
	}
	// Phase de capture sur window : avant tous les écouteurs de la page.
	// / Capture phase on window: before every page listener.
	window.addEventListener('click', avalerLeClic, { capture: true, once: true })
	setTimeout(() => {
		window.removeEventListener('click', avalerLeClic, { capture: true })
	}, DUREE_SANS_CLIC_APRES_UN_LACHER_MS)
}

/**
 * Envoie une liste d'uuid au serveur, puis recharge grille et menu
 * / Sends a uuid list to the server, then reloads grid and menu
 *
 * target #messages + swap outerHTML : une erreur (400) arrive avec
 * laboutik/partial/hx_messages.html, qui porte son propre <div id="messages">.
 * Jamais sans target : base.html swappe les 400, une erreur remplacerait toute
 * la page (panier compris).
 * / Errors land in #messages, never in the whole <body>.
 *
 * @param {string} url - URL de ModeEditionViewSet
 * @param {string} nomDuChamp - « produits » ou « categories »
 * @param {string[]} listeDUuid - les uuid, dans le nouvel ordre
 */
function envoyerLOrdreEtRecharger(url, nomDuChamp, listeDUuid) {
	const valeursEnvoyees = {}
	valeursEnvoyees[nomDuChamp] = listeDUuid

	htmx.ajax('POST', url, {
		target: '#messages',
		swap: 'outerHTML',
		values: valeursEnvoyees,
	})
		.then(rechargerLaGrilleDArticles)
		.finally(() => {
			document.body.classList.remove('glisse-en-cours')
			if (modeEditionEstActif()) {
				activerLeGlisse(true)
			}
		})
}

/**
 * Fin d'un glissé de tuile : envoie le nouvel ordre des tuiles
 * / End of a tile drag: sends the new tile order
 *
 * Vue « Tous » : toutes les tuiles déplaçables, dans l'ordre du DOM.
 * Vue d'une catégorie : seulement ses tuiles visibles (les autres sont cachées
 * par articlesDisplayCategory). Le serveur leur redistribue leurs propres places.
 * / "All" view: every draggable tile. Category view: only its visible tiles.
 */
function quandUnGlisseDArticleFinit(evenement) {
	avalerLeClicQuiSuitLeLacher()
	if (evenement.oldIndex === evenement.newIndex) {
		document.body.classList.remove('glisse-en-cours')
		return
	}
	activerLeGlisse(false)

	const categorieActive = lireLaCategorieActive()
	const uuidsDansLOrdre = []
	for (const tuile of document.querySelectorAll('#products .article-deplacable')) {
		const tuileEstVisible = tuile.style.display !== 'none'
		const tuileEstDeLaCategorieActive = categorieActive === 'cat-all' || tuile.classList.contains(categorieActive)
		if (tuileEstVisible && tuileEstDeLaCategorieActive) {
			uuidsDansLOrdre.push(tuile.dataset.uuid)
		}
	}

	envoyerLOrdreEtRecharger('/laboutik/mode-edition/ordre-des-articles/', 'produits', uuidsDansLOrdre)
}

/**
 * Fin d'un glissé de catégorie : envoie le nouvel ordre du menu
 * / End of a category drag: sends the new menu order
 *
 * data-sel vaut « cat-<uuid> » : on retire le préfixe « cat- ».
 */
function quandUnGlisseDeCategorieFinit(evenement) {
	avalerLeClicQuiSuitLeLacher()
	if (evenement.oldIndex === evenement.newIndex) {
		document.body.classList.remove('glisse-en-cours')
		return
	}
	activerLeGlisse(false)

	const uuidsDansLOrdre = []
	for (const categorie of document.querySelectorAll('#categories .category-item-deplacable')) {
		const selecteurDeLaCategorie = categorie.getAttribute('data-sel')
		uuidsDansLOrdre.push(selecteurDeLaCategorie.replace('cat-', ''))
	}

	envoyerLOrdreEtRecharger('/laboutik/mode-edition/ordre-des-categories/', 'categories', uuidsDansLOrdre)
}

/**
 * Montre ou cache la tuile « + » (ajouter un article au point de vente)
 * / Shows or hides the "+" tile (add an article to the point of sale)
 *
 * La tuile (#tuile-ajouter-article, cotton/articles.html) n'apparaît que dans la
 * vue « Tous » : on ajoute un article au POINT DE VENTE, jamais à une catégorie
 * (l'article garde la sienne). Sa visibilité dépend aussi de body.mode-edition (CSS).
 *
 * Appelée : en entrant dans le mode, après un toucher dans le menu, et après
 * chaque rechargement de la grille (évènement « grilleRechargee », articles.js).
 * / Only in the "All" view. Called on entering edit mode, menu taps, reloads.
 */
function mettreAJourLaTuileAjouter() {
	const tuileAjouter = document.querySelector('#tuile-ajouter-article')
	if (!tuileAjouter) {
		return
	}
	const laVueTousEstAffichee = lireLaCategorieActive() === 'cat-all'
	tuileAjouter.classList.toggle('tuile-ajouter-article-visible', laVueTousEstAffichee)
}

/**
 * Ouvre l'écran « Ajouter un article » du point de vente dans #article-panel
 * / Opens the point of sale's "Add an article" screen in #article-panel
 *
 * Le point de vente est celui de la caisse (#addition-form, uuid_pv). Le serveur
 * le valide : un point de vente que le responsable peut ouvrir, pas Billetterie.
 * Appelée par la tuile « + » de la vue « Tous ».
 * / The POS comes from #addition-form; the server validates it.
 */
function ouvrirLAjoutDArticle() {
	const uuidDuPointDeVente = document.querySelector('#addition-form input[name="uuid_pv"]').value
	const parametres = new URLSearchParams({ uuid_pv: uuidDuPointDeVente })
	htmx.ajax('GET', '/laboutik/mode-edition/articles/?' + parametres.toString(), {
		target: '#article-panel',
		swap: 'innerHTML',
	})
}

document.addEventListener('DOMContentLoaded', () => {
	// La catégorie active change au toucher dans le menu (categories.html, écouteur
	// posé avant celui-ci : la classe active est déjà à jour), ou au rechargement.
	// / Active category changes on a menu tap (listener registered earlier) or a reload.
	const menuDesCategories = document.querySelector('#categories')
	if (menuDesCategories) {
		menuDesCategories.addEventListener('click', mettreAJourLaTuileAjouter)
	}
	document.body.addEventListener('grilleRechargee', mettreAJourLaTuileAjouter)

	const conteneurDesArticles = document.querySelector('#products')
	const conteneurDesCategories = document.querySelector('#categories')

	if (conteneurDesArticles) {
		instanceSortableDesArticles = new Sortable(
			conteneurDesArticles,
			reglagesSortableCommuns('.article-deplacable', quandUnGlisseDArticleFinit)
		)
	}
	if (conteneurDesCategories) {
		instanceSortableDesCategories = new Sortable(
			conteneurDesCategories,
			reglagesSortableCommuns('.category-item-deplacable', quandUnGlisseDeCategorieFinit)
		)
	}
})
