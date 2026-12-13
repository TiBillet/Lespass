# Chantier 05 — Les autres caisses se rechargent par WebSocket, quand le panier est vide

**Hub :** [INDEX.md](INDEX.md). **Prérequis :** chantiers 01 à 04.
**Migration :** Non. **Dépendance ajoutée :** aucune.
**Statut :** codé le 2026-12-13 (non commité), décisions D19 à D24 validées par le
mainteneur, corrections du §7 appliquées. Voir §8 « Ce qui a été codé ».
`CHANGELOG/2026-12-13-caisse-rechargement-websocket.md`.

/ Chantier 05 — Other POS terminals reload through the WebSocket, once their cart is empty.

## Demande du mainteneur (2026-12-13)

> « Lance un chantier sur une info websocket pour dire "rechargez-vous dès que c'est
> possible", c'est-à-dire lorsqu'un panier est vide. »

Aujourd'hui, la caisse qui fait une modification recharge sa grille (`HX-Trigger:
articleModifieDepuisLePanneau`, ou `mode_edition.js` après un glissé). Les **autres**
caisses ne voient rien avant un rechargement manuel de la page. Le commentaire « FLUX D'UNE
MODIFICATION » de `ArticlePanelViewSet` le dit : « Les autres caisses voient le changement à
leur prochain chargement ».

/ Today only the terminal that made the change reloads; the others need a manual reload.

## Décisions (validées le 2026-12-13) — voir aussi §7, relecture Fable

| # | Décision |
|---|---|
| D19 | Un seul message, **pour tout le lieu**, dans le groupe déjà rejoint par toutes les caisses (`laboutik-jauges-<schéma>`). Pas de ciblage par point de vente. |
| D20 | Le message est **du HTML rendu par le serveur** : un marqueur caché remplacé hors bande. Pas de JSON. |
| D21 | Une caisse se recharge **seulement quand elle est libre** : panier vide, aucune popup, pas en mode édition. Sinon elle attend. |
| D22 | Le rechargement est celui qui existe : `rechargerLaGrilleDArticles()` (grille et menu, catégorie active gardée). Jamais la page entière. |
| D23 | Une caisse en **mode édition** ne se recharge jamais sur un message : elle se recharge déjà seule après chaque modification. |
| D24 | Après une **coupure** du WebSocket, la caisse se recharge au prochain moment libre : elle a pu manquer un message. |

## 1. Le serveur prévient les caisses

### Le groupe (D19)
`LaboutikConsumer.connect()` (`wsocket/consumers.py`) fait rejoindre deux groupes à chaque
caisse : `laboutik-pv-<uuid du PV>` et `laboutik-jauges-<schéma du lieu>`. Le second sert déjà
aux jauges et aux badges de stock (`broadcast_jauge_event`, `broadcast_stock_update`). On
l'utilise tel quel.

Pourquoi tout le lieu : l'ordre des tuiles et des catégories est global (D3) ; la couleur,
l'icône et la TVA d'une catégorie touchent tous les points de vente ; un article est souvent
dans plusieurs points de vente. Calculer la liste exacte des PV concernés ferait deux chemins
de code pour un gain faible : une caisse non concernée fait une requête GET de trop, à un
moment où elle ne vend pas.

Isolation des lieux : le nom du groupe porte `connection.schema_name`, lu dans la requête
HTTP du gérant. Un message ne sort donc jamais de son lieu.

Écartés :
- groupe `laboutik-pv-<uuid>` seulement : rate les changements globaux (ordre, catégorie) ;
- un nouveau groupe `laboutik-caisses-<schéma>` : plus clair à lire, mais il faut toucher
  `connect()` et `disconnect()` pour le même public. Renommer le groupe des jauges est hors
  périmètre.

/ One tenant-wide message in the existing tenant group; no per-POS targeting.

### Le helper (un seul point d'envoi)
Nouvelle fonction dans `wsocket/broadcast.py` :
`prevenir_les_caisses_que_les_articles_ont_change()`.

1. Elle lit `connection.schema_name` et construit `laboutik-jauges-<schéma>`.
2. Elle programme l'envoi avec `transaction.on_commit()` : rien ne part si la transaction
   est annulée. Hors transaction, `on_commit` exécute tout de suite.
3. L'envoi appelle `broadcast_html(groupe, "laboutik/partial/hx_articles_modifies.html", {},
   message_type="articles_modifies")`.
4. Une erreur (Redis absent) est **journalisée, pas levée** : la modification est déjà
   enregistrée, le gérant ne doit pas voir une erreur 500. Même règle que
   `broadcast_etat_stock()`.

Consumer : ajouter la méthode `LaboutikConsumer.articles_modifies(self, event)`, qui envoie
`event["html"]`, comme `stock_update`. Mettre à jour la liste du docstring du module.
Daphne ne recharge pas les consumers à chaud (`tests/PIEGES.md`, piège 63) : relancer le
serveur (`rsp`) après ce changement.

### Où l'appeler (5 endroits)
Règle simple : **si la caisse du gérant recharge sa grille, les autres doivent le savoir.**

| Endroit (`laboutik/views.py`) | Couvre |
|---|---|
| `ArticlePanelViewSet._repondre_avec_rechargement_de_la_grille()` | suivi du stock (arrêter, reprendre, commencer), catégorie (choisir, nouvelle), point de vente (basculer), tarifs (modifier, créer), apparence (couleur, icône) |
| `ModeEditionViewSet.ordre_des_articles()` | chemin 204 seulement |
| `ModeEditionViewSet.ordre_des_categories()` | chemin 204 seulement |
| `ModeEditionViewSet.ajout_article()` | ajout réussi seulement |
| `ModeEditionViewSet.categorie_modifier()` | enregistrement réussi seulement |

À vérifier en codant : chaque appel de `_repondre_avec_rechargement_de_la_grille()` suit bien
un enregistrement réussi (à la lecture, les erreurs passent par `render()` direct).

Pas de message pour :
- `stock_action`, `toggle_bloquant` : les badges de stock partent déjà par WebSocket
  (`broadcast_stock_update`, `StockService`) ;
- `point_de_vente_nouveau` : aucune caisse n'affiche encore ce point de vente.

Mettre à jour le commentaire « FLUX D'UNE MODIFICATION » de `ArticlePanelViewSet` (étape 3).

## 2. Le format du message (D20)

Nouveau gabarit `laboutik/partial/hx_articles_modifies.html`, une seule balise :

```html
<div id="caisse-articles-modifies" hx-swap-oob="outerHTML" data-en-attente="true" hidden data-testid="caisse-articles-modifies"></div>
```

L'écran de vente (`common_user_interface.html`) rend le même marqueur, **sans**
`data-en-attente`, hors de `#products` (le rechargement de la grille ne doit pas le toucher).
L'extension ws de htmx remplace le marqueur (`api.oobSwap`, `ext/ws.js`), puis émet
`htmx:wsAfterMessage` sur `<body>`. Le JS lit alors l'attribut.

Pourquoi : l'**état « rechargement en attente » vit dans le DOM**, posé par le serveur. Pas de
variable globale, pas de lecture de texte, pas de JSON. Même méthode que
`syncStockBloquantApresWebSocket()` (lire le DOM après chaque message). Et si la page est
remplacée en entier, le marqueur neuf repart sans attente.

Le message ne porte aucune donnée : un abonné indésirable n'apprend rien.

Écartés : JSON lu par le JS (règle du projet) ; `HX-Trigger` (n'existe pas sur un WebSocket) ;
`<script>` dans le message (htmx ne l'exécute pas, piège 60) ; scrutation `every 60s`
(charge inutile sur toutes les caisses).

/ Server-rendered OOB marker; the "reload pending" state lives in the DOM.

## 3. Ce que fait la caisse (D21, D22, D23)

### Le moment libre
Nouvelle fonction dans `laboutik/static/js/articles.js` :
`rechargerLaGrilleSiLaCaisseEstLibre()`. Elle ne fait rien si l'une de ces conditions manque :

1. le marqueur porte `data-en-attente="true"` ;
2. c'est l'écran de vente : `#products` et `[data-testid="caisse-pv-interface"]` existent ;
3. pas de mode édition : `<body>` n'a pas la classe `mode-edition` ;
4. panier vide : aucun `#addition-form input[name^="repid-"]` (même source que
   `additionMajEntete()` ; le total ne suffit pas, un article peut valoir 0 €) ;
5. aucune popup : `#messages` n'a pas d'enfant (paiement, succès, fonds insuffisants) ;
6. pas de choix de tarif ouvert : pas de `#tarif-overlay` (il vit dans `#products`, le
   rechargement l'effacerait) ;
7. panneau article fermé : `#article-panel` vide.

### Quand on vérifie
- après chaque message WebSocket (`htmx:wsAfterMessage`) ;
- quand le panier devient vide : `addition.js:additionMajEntete()` émet un nouvel évènement
  `panierVide` sur `<body>` quand le nombre d'articles vaut 0. Cela couvre la fin d'une vente
  (« OK » de l'écran de succès → `manageReset()` → `additionReset()`), le bouton VIDER et la
  dernière ligne retirée ;
- en sortant du mode édition : `mode_edition.js:sortirDuModeEdition()` l'appelle ;
- à la réouverture du WebSocket (`htmx:wsOpen`), voir §4.

### Regrouper les messages proches
Un glissé, puis trois couleurs : quatre messages en quelques secondes. Quand le moment est
libre, la fonction **programme** le rechargement dans 2 s, plus un délai au hasard de 0 à 3 s
(vingt caisses ne demandent pas la page à la même milliseconde). Une vérification qui arrive
pendant l'attente ne relance pas de minuteur. Au bout du délai, on **revérifie** les
conditions : le caissier a pu commencer une vente entre-temps. Dans ce cas, rien ne se passe,
l'attente reste posée.

### Le rechargement
`rechargerLaGrilleDArticles()` retire `data-en-attente` **au début**. Toute demande qui part
après ce moment lit la base à jour. Un message reçu pendant le rechargement repose l'attente :
un nouveau tour aura lieu. Le panier n'est jamais touché (c'est déjà le cas), et il est vide.
Rien à faire pour les prix : le serveur relit les tarifs en base au paiement
(`_extraire_articles_du_panier`).

Page entière écartée : elle relance NFC, Cordova et le WebSocket, fait clignoter l'écran et
perd l'état de la page.

### La caisse qui a fait la modification
Elle est en mode édition : la condition 3 l'empêche de se recharger sur le message. Elle se
recharge déjà seule (`HX-Trigger` ou `mode_edition.js`). Le message part au commit, donc
avant la réponse HTTP : en pratique, il arrive avant le début de son propre rechargement,
qui efface l'attente. Si, rarement, il arrive après, l'attente reste posée : un rechargement
de plus en sortant du mode édition. C'est sans risque. On n'ajoute pas d'identifiant
d'émetteur (en-tête, uuid d'onglet) pour ce cas.

Un **deuxième gérant** en mode édition sur une autre caisse garde l'attente jusqu'à
« Terminer », puis se recharge.

### Annonce pour les lecteurs d'écran
Après un rechargement venu d'un message, un `<span class="visually-hidden" aria-live="polite"
data-testid="caisse-annonce-articles-mis-a-jour">` de l'écran de vente reçoit le texte
« Articles de la caisse mis à jour. » (`{% translate %}`, rangé dans un `data-*` du span,
écrit par le JS). Rien d'annoncé à la réception du message : on ne dérange pas une vente.
Pas de badge visible dans ce chantier.

/ The client reloads the grid only when the cart is empty and nothing is open; messages are coalesced.

## 4. Cas limites

| Cas | Comportement |
|---|---|
| WebSocket coupé puis rouvert | `htmx:wsClose` pose `data-en-attente="true"` sur le marqueur ; `htmx:wsOpen` vérifie. Un message manqué pendant la coupure est ainsi rattrapé. Coût : un rechargement après chaque coupure, au moment libre. |
| Hors ligne | Pas de WebSocket : rien ne se passe. À la reconnexion, ligne ci-dessus. |
| Requête de rechargement en échec | L'attente a déjà été retirée : la grille reste ancienne jusqu'au message ou à la coupure suivante. Accepté. |
| Point de vente Billetterie | Même comportement. Le rechargement est sans risque ; `ajout_article` y est déjà refusé. |
| Écran restaurant / tables | Pas de marqueur : htmx signale `htmx:oobErrorNoTarget`, comme pour les badges de stock aujourd'hui. Rien d'autre. |
| Choix de tarif ouvert, puis fermé sans choix | L'attente reste jusqu'au prochain message ou au prochain panier vidé. Accepté. |
| Toucher une tuile pendant le rechargement (~200 ms) | L'article entre au panier ; `remettreLesBadgesDuPanier()` refait les badges. Mécanisme existant. |
| Écouteurs posés deux fois | Poser les écouteurs de `<body>` une seule fois, avec un drapeau, comme `hx_ws_indicator.html` (le `<body>` survit aux swaps). |

## 5. Tests

### pytest — `tests/pytest/test_caisse_articles_modifies_websocket.py`
Les tests sont en `django_db` : utiliser `django_capture_on_commit_callbacks(execute=True)`
pour exécuter `on_commit`. Patcher `wsocket.broadcast.broadcast_html`.
- le helper envoie au groupe `laboutik-jauges-<schéma du lieu>`, type `articles_modifies`,
  gabarit `hx_articles_modifies.html` ;
- rien n'est envoyé si la transaction est annulée ;
- une erreur de `broadcast_html` ne remonte pas ;
- un tarif créé envoie un message ; un tarif refusé (montant illisible) n'en envoie pas ;
- `ordre_des_articles` (204) et `categorie_modifier` envoient un message ;
- `ajout_article` réussi en envoie un ; un article déjà présent n'en envoie pas ;
- le gabarit rendu porte `id="caisse-articles-modifies"`, `hx-swap-oob` et
  `data-en-attente="true"` ;
- l'écran de vente rend le marqueur **sans** `data-en-attente`, et le span d'annonce ;
- consumer : `WebsocketCommunicator` + `InMemoryChannelLayer` (modèle :
  `test_controlvanne_ws.py`, pièges 9.43 et 9.44), un `group_send` de type
  `articles_modifies` arrive au navigateur.

### E2E — `tests/e2e/test_caisse_rechargement_websocket.py`
Deux onglets du même contexte (même session) : `page` ouvre la caisse « Bar » (`pos_page`),
`page_b = page.context.new_page()` va à la même URL. Attendre `#ws-indicator.ws-connected`
sur les deux. Restaurer la catégorie avec la fixture `snacks_restauree` (à remonter dans
`conftest.py` ou à copier). Poser `window.sentinelle = 1` sur B : elle doit survivre (pas de
rechargement de la page entière).
1. **Panier vide** : A change la couleur de « Snacks » au crayon. B montre la nouvelle couleur
   en moins de 10 s ; `window.sentinelle` existe encore.
2. **Panier plein** : B ajoute un Coca. A change la couleur. Après 6 s, B a l'ancienne
   couleur. B vide le panier : la nouvelle couleur arrive en moins de 10 s.
3. **L'émetteur** : en mode édition, A fait une modification ; on compte ses GET de la page
   du point de vente : exactement 1 tant qu'il reste en mode édition.

Mutations à voir échouer : sans l'appel du helper (1), sans `panierVide` (2), sans la
condition « mode édition » (3), sans la condition « panier vide » (2).

## 6. i18n, `data-testid`, accessibilité
- Une chaîne nouvelle : « Articles de la caisse mis à jour. » Le mainteneur lance le workflow
  i18n.
- `data-testid` : `caisse-articles-modifies` (marqueur), `caisse-annonce-articles-mis-a-jour`
  (annonce).
- Le marqueur est `hidden` : invisible pour tous. L'annonce est `aria-live="polite"`.

## 7. Relecture Fable du 2026-12-13 — corrections retenues

Verdict de la relecture : pas de bloquant de conception, six points importants. Les
corrections ci-dessous **prévalent sur les §1 à §5** là où elles les contredisent. Les faits
vérifiés justes : groupe et isolation par schéma, chaîne htmx `oobSwap` → `wsAfterMessage`,
`on_commit` (pas d'`ATOMIC_REQUESTS` : l'envoi part avant la réponse HTTP), les 5 points
d'appel, les exclusions (`stock_action`, `toggle_bloquant`, `point_de_vente_nouveau`).
/ Fable review: no design blocker; six important fixes below override §1-§5.

- **I1 — Un rechargement fait 2 GET**, pas 1 : `rechargerLaGrilleDArticles` appelle deux
  fois `remplacerLeContenuEtAttendre` (`#products`, `#categories`). Corriger les comptes des
  tests et le coût annoncé.
- **I2 — Test de la condition « mode édition »** : le test 3 ne la rend pas observable. Le
  remplacer par : B en mode édition, A modifie ; après 6 s B garde l'ancienne couleur ;
  B touche « Terminer », la nouvelle arrive. Garder le test 3 comme compteur de GET, après
  plus de 5 s d'attente.
- **I3 — Un seul mécanisme côté caisse : un minuteur local réarmé.** Tant que l'attente est
  posée et que la caisse n'est pas libre, réarmer un minuteur de 5 s (aucun appel réseau).
  Il couvre toutes les fermetures (popup de `#messages`, choix de tarif, panneau, fin de
  vente, mode édition). L'évènement `panierVide` dans addition.js, l'appel dans
  `sortirDuModeEdition()` et la vérification sur `wsOpen` deviennent inutiles. Un seul
  fichier JS touché. Adapter les mutations du §5.
- **I4 — Vrai regroupement** : chaque message RELANCE le minuteur (5 s de silence + 0 à 3 s
  au hasard). Le drapeau « minuteur posé » est retiré quand le minuteur sonne, AVANT la
  revérification. Sinon 30 glissés donnent un rechargement toutes les 2 à 5 s sur chaque
  caisse.
- **I5 — Coupure du WebSocket (D24)** : ajouter la condition « WebSocket ouvert »
  (`window.wsPublicInterface !== null`, posé par `hx_ws_indicator.html`). Sinon une caisse
  hors ligne tente le rechargement, échoue, et perd l'attente. Existant non réparé ici :
  `ext/ws.js` ne se reconnecte que sur les codes 1006, 1012, 1013.
- **I6 — Ne rien verrouiller sur la promesse de `rechargerLaGrilleDArticles()`** : elle peut
  ne jamais se résoudre (GET en échec : `htmx:afterRequest` est émis sur la source, `<body>`,
  donc ignoré par le test `evenement.target !== conteneur` ; file « last » partagée par les
  `htmx.ajax` partis de `<body>`). L'attente est effacée AU DÉBUT du rechargement, jamais à
  la fin. Correctif minimal possible de l'existant : tester `evenement.detail.target`.

Mineurs retenus : garde `null` sur le marqueur (après le swap du `<body>` par « Ventes ») et
présence du marqueur comme seule condition d'écran (M1) ; `#confirm` (lecture NFC) dans les
conditions (M2) ; écouteurs posés dans le `DOMContentLoaded` existant d'articles.js, sans
drapeau (M3) ; annonce `aria-live` posée sans attendre la promesse, ou retirée (M4) ;
`HX-Redirect` vers l'écran d'ouverture si la session n'a plus de responsable, à écrire (M5) ;
tarif multi-tarif ouvert pendant le swap (M6) ; pytest : `ordre_des_categories`, chemin 400,
`toggle_bloquant` et `stock_action` sans message, filtrer `broadcast_html` par `message_type`
(M7) ; E2E : coupure (`context.set_offline`), popup ouverte, regroupement, catégorie active
gardée (M8) ; citer la section « WebSocket et Django Channels » de `tests/PIEGES.md` (M9) ;
coût de D24 : 2 pages par caisse à chaque coupure (M10).

## 8. Ce qui a été codé (2026-12-13)

- Serveur conforme aux §1-§2 : `prevenir_les_caisses_que_les_articles_ont_change()`, 5
  appels, `LaboutikConsumer.articles_modifies()`, marqueur hors bande.
- Caisse conforme au §7 : UN minuteur dans `articles.js`. Un NOUVEAU marqueur (l'extension
  ws remplace l'élément à chaque message ; on compare au dernier vu) relance le minuteur
  (5 s + 0 à 3 s). Quand il sonne : caisse libre → annonce puis `rechargerLaGrilleDArticles()`,
  sinon revérification dans 5 s. Pas d'évènement `panierVide`, rien dans `mode_edition.js`.
  Conditions de `laCaisseEstLibre()` : WebSocket ouvert (`window.wsPublicInterface`), pas en
  mode édition, aucun `repid-`, `#messages` et `#confirm` vides, pas de `#tarif-overlay`,
  `#article-panel` vide.
- `htmx:wsClose` pose l'attente et programme la revérification (D24).
- Écarts avec le §5 : les 3 tests E2E sont dans `tests/e2e/test_mode_edition_caisse.py`
  (fixtures `snacks_restauree` et `ordre_du_lieu_restaure` déjà là) ; pas de test E2E de la
  coupure du WebSocket ni du compte de GET ; le correctif de `remplacerLeContenuEtAttendre`
  (I6, `evenement.detail.target`) n'est pas fait : rien n'attend plus la promesse pour ce
  chantier.
- Mutations vues échouer : `on_commit`, l'erreur journalisée, l'appel dans l'ordre des
  articles, la méthode du consumer, l'attente du marqueur ; côté caisse, l'écouteur
  `wsAfterMessage`, la condition « panier vide », la condition « mode édition ».

## Fichiers touchés (tels que codés)

| Fichier | Changement |
|---|---|
| `wsocket/broadcast.py` | + `prevenir_les_caisses_que_les_articles_ont_change()` |
| `wsocket/consumers.py` | + `LaboutikConsumer.articles_modifies()`, docstring |
| `laboutik/templates/laboutik/partial/hx_articles_modifies.html` | nouveau : le marqueur hors bande |
| `laboutik/templates/laboutik/views/common_user_interface.html` | marqueur + span d'annonce |
| `laboutik/views.py` | 5 appels de l'aide ; commentaire « FLUX D'UNE MODIFICATION » |
| `laboutik/static/js/articles.js` | `laCaisseEstLibre()`, `quandUnMessageWebSocketArrive()`, `verifierEtRechargerSiLaCaisseEstLibre()`, `quandLeWebSocketSeCoupe()`, retrait de l'attente au début de `rechargerLaGrilleDArticles()`, annonce |
| `tests/pytest/test_caisse_articles_modifies_websocket.py` | nouveau (13 tests) |
| `tests/e2e/test_mode_edition_caisse.py` | + 3 tests à deux onglets (dont un second message) |
| `CHANGELOG/2026-12-13-caisse-rechargement-websocket.md` | nouveau |
| `TECH_DOC/SESSIONS/MODE_EDITION_CAISSE/INDEX.md` | ligne du chantier 05, décisions D19 à D24 |

Pas touchés (§7, I3) : `addition.js`, `mode_edition.js`.

## 9. Relecture Fable du code (2026-12-13)

Verdict : prêt à commiter, aucun bloquant. Vérifié juste : un message crée bien un NOUVEL
élément (`oobSwap` : `cloneNode` + swap `outerHTML`, pas de morph), ordre des écouteurs
`wsClose` sans effet, reconnexion, marqueur absent, popups, 5 appels après succès,
isolation du lieu. Suites données : test d'un second message (réarmement) ajouté ;
annonce vidée puis reposée ; table ci-dessus alignée. Non couvert par un test, assumé :
coupure du WebSocket (D24), conditions `#messages`, `#confirm`, `#tarif-overlay`,
`#article-panel`, regroupement. À surveiller en production : chaque coupure du WebSocket
coûte 2 GET par caisse libre ; après une fermeture hors codes 1006/1012/1013, pas de
reconnexion (existant).

## Hors périmètre
- Les modifications faites **dans l'administration** (Unfold) : le même helper pourra être
  appelé depuis `ProductAdmin.save_model` et voisins, dans un autre chantier.
- Un badge visible « Mise à jour en attente » dans l'en-tête.
- Renommer le groupe `laboutik-jauges-<schéma>`.
- **Remarque de sécurité, existante :** `LaboutikConsumer.connect()` ne vérifie ni
  l'utilisateur ni que le PV appartient au lieu, et `laboutik-pv-<uuid>` ne porte pas le
  schéma. Ce chantier n'envoie aucune donnée ; à traiter à part.
- **Risque connu, existant :** un panier commencé avant un changement est payé au tarif en
  base, et une ligne dont l'article a quitté le point de vente est ignorée au paiement
  (`_extraire_articles_du_panier` : `continue` avec un avertissement dans les journaux).
  Ce chantier réduit la fenêtre, il ne la ferme pas.
