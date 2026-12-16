# Ticket de caisse : appui long sur « - » pour enlever toute la ligne / Cash register ticket: long press on "-" removes the whole line

**Date :** 2026-12-07
**Migration :** Non

## Resume / Summary
**Quoi / What :** dans le ticket (`#addition`), le bouton « - » de chaque ligne garde son clic court (enlever un article). Un appui long de 1 seconde enleve maintenant toute la ligne, quelle que soit sa quantite. Pendant l'appui, un voile sombre monte dans le bouton pour montrer le temps restant.
/ In the ticket, the "-" button keeps its short tap (remove one item). A 1-second long press now removes the whole line. A dark veil rises in the button while pressing.

**Pourquoi / Why :** vider une ligne a × 8 demandait 8 clics.
/ Emptying a × 8 line took 8 taps.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/static/js/addition.js` | Nouvelle `additionSupprimerLigne(lineId)`. La fin de `additionRemoveArticle()` passe dans `additionAppliquerNouvelleQuantite(lineId, quantity)`, partagee par les deux. `initLongPress` (longpress.js, delai 1000 ms) est branche sur `#addition` pour les `.addition-remove-btn`. Le bouton porte `data-line-id` et `data-testid="addition-remove-btn"`. |
| `laboutik/static/css/addition.css` | `.addition-remove-btn` : voile `.pressing::after` qui monte en 1 s (keyframes `addition-remove-hold`, coupe si `prefers-reduced-motion`), pas de menu contextuel ni de selection tactile. |
| `laboutik/static/js/longpress.js` | Le drapeau « appui long » est remis a zero a chaque appui dans le conteneur, et seul un clic sur un element surveille est avale. Sans ca, apres la suppression d'une ligne (bouton disparu, donc pas de clic), le clic suivant sur VALIDER etait avale : il fallait appuyer deux fois. Profite aussi aux tuiles articles. |
| `tests/e2e/test_caisse_vente_en_points.py` | 3 tests : clic court → × 2 ; appui long → ligne enlevee, total juste, badge de la tuile cache ; apres l'appui long, un seul clic sur VALIDER affiche les moyens de paiement. |

---

## Comment tester (a la main) / Manual test
### Test 1 — clic court inchange
1. Ecran de vente : toucher 5 fois le meme article.
2. Clic court sur « - » de la ligne → « × 4 », flash rouge.

### Test 2 — appui long
1. Ligne a × 4 : garder le doigt (ou la souris) sur « - ».
2. Le bouton devient rouge, un voile sombre monte pendant 1 s.
3. A 1 s : la ligne part en fondu, le total et le compteur du ticket sont justes, le badge de la tuile disparait.
4. Relacher : pas de -1 en plus sur une autre ligne.
5. Toucher une seule fois VALIDER : les moyens de paiement s'affichent du premier coup.

### Test 3 — cas limites
- Relacher avant 1 s → simple -1.
- Glisser le doigt de plus de 10 px pendant l'appui → rien ne se passe.
- Ligne prix libre / au poids : apres l'appui long, `#addition-form` ne contient plus les inputs `custom-…` / `weight-…` de cette ligne (devtools).
- Mode restaurant (table) : meme comportement.

### Verifs DB / Playwright
- `make e2e ARGS="tests/e2e/test_caisse_vente_en_points.py"`
