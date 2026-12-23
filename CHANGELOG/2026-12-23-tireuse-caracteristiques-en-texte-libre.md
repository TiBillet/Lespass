# Tireuse : des textes libres à la place des tags / Tap: free texts instead of tags

**Date :** 2026-12-23
**Migration :** Oui — `controlvanne/0007_caracteristiquedufut` (`manage.py migrate_schemas`)
**Documentation :** Aucune page : la fiche d'un fût n'est pas encore décrite sur doc.tibillet.coop

## Resume / Summary
**Quoi / What :** la fiche d'un fût a un tableau « Caractéristiques de la boisson ». Chaque ligne est un texte libre (« Blanche », « 4,4° », « IBU 25 »), affiché en pastille sur l'écran de la tireuse. L'ordre se règle par glisser-déposer, et la première pastille est en couleur. L'aspect de l'écran ne change pas.
/ The keg form has a table of free texts, shown as chips on the tap screen. Rows are sorted by drag and drop.

**Pourquoi / Why :** les pastilles étaient des tags, communs avec l'agenda et triés par ordre alphabétique.
/ Chips used to be tags, shared with the event calendar and sorted alphabetically.

**À faire après la mise à jour / After the update :** ressaisir les textes de chaque fût. Les tags des fûts ne sont plus affichés et ne sont pas repris. Ils restent en base.
/ Type the texts again for each keg. Keg tags are no longer shown nor converted. They stay in the database.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `controlvanne/models.py` | Nouveau modèle `CaracteristiqueDuFut` |
| `controlvanne/migrations/0007_caracteristiquedufut.py` | Création de la table |
| `Administration/admin/products.py` | Tableau dans la fiche du fût, champ tag retiré, copie des textes à la duplication |
| `controlvanne/templates/controlvanne/partial/biere_pastilles.html` | Lit les textes du fût |
| `controlvanne/viewsets.py` | Préchargement des textes à la place des tags |
| `controlvanne/signals.py`, `etapes/veille.html`, `controlvanne/README.md`, `BaseBillet/models.py` | Commentaires seulement |
| `tests/pytest/test_controlvanne_ecran_calibration.py` | Pastilles, fiche du fût, duplication |
| `tests/pytest/test_admin_verbose_name.py` | Tolérance `FutProduct.tag` retirée |

### Captures / Screenshots
![Tableau des caractéristiques dans la fiche du fût](images/2026-12-23-tireuse-caracteristiques-en-texte-libre/01-fiche-du-fut.jpg)
![Pastilles sur l'écran de la tireuse](images/2026-12-23-tireuse-caracteristiques-en-texte-libre/02-kiosk.jpg)

---

## Comment tester (a la main) / Manual test
### Test 1 — saisie et ordre
1. Ouvrir l'écran d'une tireuse qui a un fût branché.
2. Dans l'admin, ouvrir ce fût. Ajouter « Blanche », « 4,4° », « Bio », puis enregistrer.
3. L'écran se recharge seul et affiche les pastilles dans cet ordre.
4. Glisser « Bio » en première ligne, puis enregistrer : « Bio » passe en tête, en couleur.

### Test 2 — cas limites
1. Supprimer une ligne : sa pastille disparaît.
2. Un fût sans texte n'affiche aucune pastille, même s'il a encore des tags.
3. Ajouter 8 textes : l'écran d'attente passe à la ligne. L'écran de service reste sur une seule ligne et coupe la fin.
4. Dupliquer le fût depuis la liste : la copie a les mêmes textes.
