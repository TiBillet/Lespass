# Caisse : les autres caisses se rechargent par WebSocket, quand elles sont libres / POS: other terminals reload through the WebSocket when free

**Date :** 2026-12-13
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/modifier-la-caisse-depuis-la-caisse (section « Les autres caisses suivent »)
**Spec :** `TECH_DOC/SESSIONS/MODE_EDITION_CAISSE/CHANTIER-05-rechargement-par-websocket.md`

## Résumé / Summary
**Quoi / What :** quand un gérant modifie les articles depuis une caisse (ordre, catégorie, couleur, tarif, ajout au point de vente…), toutes les autres caisses du lieu reçoivent un message WebSocket. Chacune recharge sa grille et son menu **dès qu'elle est libre** : panier vide, aucune popup, pas de choix de tarif ouvert, panneau fermé, pas en mode édition, WebSocket ouvert. Une caisse en pleine vente attend la fin de la vente (ou VIDER). Les messages rapprochés sont regroupés : 5 s de silence plus 0 à 3 s au hasard. Jamais de rechargement de la page entière. Après une coupure du WebSocket, la caisse se recharge aussi au prochain moment libre (un message a pu être manqué). / Other terminals reload their grid once free; messages are coalesced; never a full page reload.

**Pourquoi / Why :** les autres caisses ne voyaient les changements qu'après un rechargement manuel. / Other terminals only saw changes after a manual reload.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `wsocket/broadcast.py` | `prevenir_les_caisses_que_les_articles_ont_change()` : groupe `laboutik-jauges-<schéma>`, `on_commit`, erreur journalisée |
| `wsocket/consumers.py` | `LaboutikConsumer.articles_modifies()` |
| `laboutik/templates/laboutik/partial/hx_articles_modifies.html` | **Nouveau** : marqueur hors bande `data-en-attente="true"` |
| `laboutik/templates/laboutik/views/common_user_interface.html` | marqueur (sans attente) et annonce `aria-live` |
| `laboutik/views.py` | 5 appels : réponse commune du panneau article, ordre des articles, ordre des catégories, ajout au point de vente, crayon de la catégorie |
| `laboutik/static/js/articles.js` | minuteur unique (relancé à chaque message, revérification toutes les 5 s), `laCaisseEstLibre()`, attente retirée au début de `rechargerLaGrilleDArticles()`, coupure du WebSocket |
| `tests/pytest/test_caisse_articles_modifies_websocket.py` | **Nouveau** : 13 tests |
| `tests/e2e/test_mode_edition_caisse.py` | +3 tests à deux onglets |

Nouvelle chaîne à traduire (msgid FR) : « Articles de la caisse mis à jour. »

**Déploiement :** Daphne ne recharge pas les consumers à chaud : redémarrer (`supervisorctl restart daphne`, en dev `rsp`).


### Documentation

Section « Les autres caisses suivent » : les autres caisses se mettent à jour seules, dès qu'elles sont libres.
/ Section on other terminals updating themselves when free.

---

## Comment tester (à la main) / Manual test

### Test 1 — panier vide
1. Ouvrir la caisse « Bar » dans deux onglets (A et B).
2. A : « Modifier », crayon de « Snacks », une autre couleur, « Enregistrer ».
3. B, sans rien toucher : entre 5 et 8 s plus tard, le liseré de Snacks change. La page n'a pas clignoté.

### Test 2 — vente en cours
1. B : ajouter un Coca au panier.
2. A : changer encore la couleur. B ne bouge pas.
3. B : VIDER (deux appuis) : la couleur arrive dans les 5 s.

### Test 3 — second gérant en mode édition
1. B : « Modifier ». A change la couleur : B ne bouge pas.
2. B : « Terminer » : la couleur arrive dans les 5 s.

### Tests automatiques
- `tests/pytest/test_caisse_articles_modifies_websocket.py`
- `tests/e2e/test_mode_edition_caisse.py -k autre_caisse`
