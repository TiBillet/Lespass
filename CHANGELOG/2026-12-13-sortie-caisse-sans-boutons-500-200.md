# Sortie de caisse : pas de boutons −/+ pour 500 € et 200 € / Cash withdrawal: no −/+ buttons for 500 € and 200 € notes

**Date :** 2026-12-13
**Migration :** Non

## Resume / Summary
**Quoi / What :** dans l'écran « Sortie de caisse » de la caisse (laboutik), les lignes des billets de 500 € et de 200 € n'ont plus de boutons − et +. Le nombre se tape au clavier. Le champ reste aligné avec ceux des autres lignes.
/ The 500 € and 200 € note rows of the cash withdrawal screen no longer have − and + buttons. The count is typed in.
**Pourquoi / Why :** ces billets sortent rarement de la caisse : les boutons prenaient de la place pour rien.
/ These notes rarely leave the till: the buttons were wasted space.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/templates/laboutik/partial/_sortie_coupure_input.html` | Boutons − et + affichés seulement sous 200 € |
| `laboutik/static/css/sortie_de_caisse.css` | Classe `denom-stepper-sans-boutons` : réserve la place du bouton + pour aligner le champ |

---

## Comment tester (a la main) / Manual test
### Test 1 — écran large
1. Ouvrir la caisse, zone Ventes, « Sortie de caisse ».
2. Lignes 500 € et 200 € : pas de bouton − ni +. Le champ est aligné avec celui des lignes 100 €, 50 €, etc.
3. Taper 1 dans le champ 500 € : le total passe à 500,00 €.
4. Les autres lignes gardent leurs boutons − et +.

### Test 2 — terminal de poche (largeur < 600 px)
1. Même écran en fenêtre étroite.
2. Le champ des lignes 500 € et 200 € reste aligné avec les autres.
