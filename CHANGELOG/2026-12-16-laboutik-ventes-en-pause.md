# Ventes en pause à la caisse / Paused sales at the POS

**Date :** 2026-12-16
**Migration :** Oui — laboutik 0010 et BaseBillet (numéro à régénérer : la 0258 de la PR entre en conflit avec la 0258 de main ; le mainteneur supprime et relance makemigrations). Aucune migration propre aux ventes en pause : elles s'appuient sur `Vente` et `LigneArticle`.
**Documentation :** Aucune page : à écrire (mettre une vente en pause et la reprendre)

## Resume / Summary

**Quoi / What :** un bouton « Mettre en pause » dans l'en-tête du ticket met le panier de côté, au comptoir (service direct, ou point de vente en salle sans table choisie). Les ventes en pause apparaissent en haut de l'écran Ventes, dans un encadré repliable « N ventes en attente » : heure, point de vente, nombre d'articles, total, articles dépliables, boutons « Reprendre » et « Supprimer ». Reprendre rouvre la caisse avec les articles dans le panier. La clôture liste les ventes en pause avec les tables, et « Tout clôturer quand même » les efface.
/ A "Pause" button in the ticket header puts the cart aside. Paused sales are listed at the top of the Sales screen with Resume and Delete; the closure alert lists them and "close anyway" erases them.

**Pourquoi / Why :** servir quelqu'un d'autre sans perdre le panier (client qui cherche sa carte, commande à finir).
/ Serve someone else without losing the cart.

**Règles / Rules :**
- Une vente en pause est une `Vente` EN_ATTENTE sans table, avec ses `LigneArticle` au statut « créée », écrites au prix du moment. Rien n'est encaissé : pas de numéro, pas d'empreinte, pas de règlement. Le stock n'est pas sorti mais il est réservé : une autre caisse ne peut pas vendre ce qui est mis de côté. Un stock insuffisant refuse la pause, avec les mêmes messages qu'à l'encaissement.
- Une seule fonction reconnaît une pause, `ventes_en_pause_du_lieu()` : vente de caisse, nature VENTE, EN_ATTENTE, sans table, sans règlement, avec au moins une ligne. Une addition de table, un partage commencé au comptoir (il a un règlement), une vente en ligne et un vidage de carte ne sont pas des pauses.
- Refusés, avec la raison : points, retour de consigne, prix libre, poids ou volume, recharge, adhésion, billet. Pas de pause avec une table choisie (« la pause sert aux ventes sans table »).
- **Reprendre** : le lien ouvre la caisse avec `?reprendre=<uuid>`. Sous verrou, une seule caisse reçoit les lignes dans son panier, modifiable avec + et -. Les lignes et la vente en pause sont ensuite effacées. Le paiement écrit une nouvelle vente, aux prix du moment, avec tous les moyens. Deux lignes du même tarif reviennent en une seule ligne de panier. Un article qui n'est plus vendable sur ce point de vente est signalé. Une autre caisse (ou un rechargement) voit le bandeau « Cette vente en pause n'est plus disponible… ».
- **Reprise sur un point de vente en salle** : la caisse s'ouvre directement sur l'écran de vente, sans la grille des tables (une pause est toujours une vente au comptoir). Le bouton « Tables » de l'en-tête ramène la grille.
- **Supprimer** (deux clics) efface les lignes puis la vente, sous verrou : le stock réservé redevient disponible. Il vérifie que le responsable de la session a accès au point de vente de la vente. La clôture forcée fait de même, après avoir relu la règle sous verrou.
- Les partages commencés au comptoir apparaissent dans le même encadré sous « Partage commencé » (voir le CHANGELOG de l'addition partagée) et sont comptés dans « N ventes en attente ».
- Une pause plus ancienne que le délai de vérification apparaît dans le filtre admin « Ventes à vérifier » (vente EN_ATTENTE sans paiement Stripe) : c'est une vente en attente, ce n'est pas une anomalie.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/services_ventes_en_pause.py` | Nouveau : `ventes_en_pause_du_lieu`, `ouvrir_la_vente_en_pause`, `reprendre_la_vente_en_pause` et suppression sous verrou |
| `laboutik/views.py`, `laboutik/urls.py` | `VentesEnPauseViewSet` (route `pause/`, `mettre_en_pause`, `reprendre`, `supprimer`), `_ecrire_les_lignes_dans_la_vente`, écran Ventes, `point_de_vente` (`?reprendre=`, `afficher_la_grille_des_tables`), alerte de clôture |
| `laboutik/templates/cotton/addition.html` | Bouton « Mettre en pause » |
| `laboutik/templates/laboutik/partial/_ventes_en_pause.html`, `_reprendre_la_vente.html`, `hx_recap_en_cours.html`, `hx_cloture_tables_ouvertes.html` | Encadré de l'écran Ventes, reprise, bandeau « plus disponible », alerte de clôture |
| `laboutik/templates/laboutik/views/common_user_interface.html` | Grille des tables seulement si `afficher_la_grille_des_tables` |
| `laboutik/static/js/addition.js` | `additionReprendreLaVente`, état du bouton pause |
| `laboutik/static/css/ventes.css`, `addition.css`, `overlay.css` | Styles |
| `tests/pytest/test_ventes_en_pause.py`, `tests/e2e/test_caisse_ventes_en_pause.py` | Tests |

### Captures / Screenshots
À faire : capture du bouton « Mettre en pause » dans l'en-tête du ticket.
À faire : capture de l'écran Ventes avec l'encadré « N ventes en attente » déplié.

---

## Comment tester (a la main) / Manual test

### Test 1 — pause et reprise
1. Comptoir : 2 bières et 1 burger dans le panier, « Mettre en pause » : message, panier vidé.
2. Admin, Ventes : une vente « En attente », sans table, avec 3 articles au statut « créée ». Le stock de la bière n'a pas bougé.
3. Si la bière a un stock bloquant de 3 : mettre en pause 2 bières, puis tenter d'en vendre 2 sur une autre caisse : refus de stock.
4. Écran Ventes : « 1 vente en attente » replié. L'ouvrir : le total, et les articles en le dépliant.
5. « Reprendre » : la caisse s'ouvre avec les 3 articles (quantités et total justes, badges des tuiles). Modifier le panier, payer (espèces, CB ou carte NFC). Dans l'admin, la vente en pause a disparu et une nouvelle vente est réglée.
6. Recharger la page de reprise : bandeau « n'est plus disponible », panier vide.

### Test 2 — reprise sur un point de vente en salle
1. Point de vente en salle : « Continuer sans table », ajouter des articles, « Mettre en pause ».
2. Écran Ventes, « Reprendre » : l'écran de vente s'ouvre avec le panier, sans la grille. « Tables » dans l'en-tête ramène la grille.
3. Ouvrir ensuite le même point de vente depuis le menu : la grille s'affiche.
4. Ouvrir deux fois le lien de reprise (deux onglets) : le second affiche l'écran de vente avec le bandeau « plus disponible », sans grille.

### Test 3 — deux caisses
1. Mettre un panier en pause, ouvrir l'écran Ventes sur deux terminaux, cliquer « Reprendre » sur les deux : un seul reçoit les articles, l'autre affiche le bandeau.

### Test 4 — supprimer
1. Mettre en pause, écran Ventes, « Supprimer » puis « Confirmer » : l'encadré disparaît, la vente et ses lignes disparaissent de l'admin, le stock réservé est libéré.

### Test 5 — cas refusés
1. Avec une table choisie : la pause est refusée (message).
2. Un retour de consigne, un article au poids ou une recharge dans le panier : refus avec la raison. Panier vide : le bouton est grisé.

### Test 6 — clôture
1. Mettre une vente en pause, clôturer : l'alerte la liste. « Tout clôturer quand même » : le Z est fait, la vente en pause a disparu, son stock est libéré.
2. Un partage commencé au comptoir (une part payée, « Reprendre plus tard ») apparaît toujours comme « Partage commencé », jamais comme une pause.

### Verifs DB / Playwright
- `poetry run pytest tests/pytest/test_ventes_en_pause.py -q`
- `make e2e ARGS="tests/e2e/test_caisse_ventes_en_pause.py"`
