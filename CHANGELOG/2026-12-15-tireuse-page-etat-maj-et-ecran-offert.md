# Tireuse : code réparé au démarrage, bandeau de mise à jour, écran « offert » / Tap: self-repairing startup update, update banner, "free" screen

**Date :** 2026-12-15
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- Au démarrage, `git-update.sh` répare les fichiers de code abîmés, fait le `git pull`, force
  l'écriture sur la carte SD (`sync`), puis vérifie que le code est intact et identique au dépôt.
- La page d'état du démarrage affiche un bandeau vert « Code à jour » ou rouge « Code PAS à jour »,
  et un mode d'emploi pour mettre à jour.
- Écran de la tireuse, carte gérant en service offert : la case « Reste » affiche OFFERT et
  « Une vente sera comptabilisée avec un moyen de paiement offert. », sur un fond arc-en-ciel animé.
/ At startup, `git-update.sh` restores damaged code files, pulls, flushes to the SD card and checks
the code. The startup page shows a green/red update banner with instructions. On the tap screen, the
manager's free service shows OFFERT in the "Reste" cell over an animated rainbow background.

**Pourquoi / Why :** une coupure de courant juste après un pull a laissé 18 fichiers vides sur un Pi.
Le pull suivant répondait « Already up to date » et la tireuse ne démarrait plus. Le service offert
ne se distinguait pas assez d'un service client.
/ A power cut right after a pull left 18 empty files; the next pull said "Already up to date" and
the tap no longer started. The free service did not stand out enough.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `controlvanne/Pi/git-update.sh` | Réparation (`git checkout -- .`), `sync`, vérifications, fichier `/tmp/tibeer_maj_code.txt` |
| `controlvanne/Pi/config/xinitrc.bash` | Bandeau vert/rouge + mode d'emploi sur la page d'état |
| `controlvanne/templates/controlvanne/partial/etapes/service.html` | Case « Reste » : OFFERT + phrase |
| `controlvanne/static/controlvanne/css/tireuse.css` | Affichage OFFERT, fond arc-en-ciel, animation, mouvement réduit |
| `controlvanne/templates/controlvanne/base_tireuse.html` | `tireuse.css?v=13` (cache des kiosques) |
| `tests/pytest/test_controlvanne_ecran_service.py` | Vérifie la présence de `tireuse-reste-offert` |

**Déploiement sur les Pi :** `git-update.sh` est pris tout de suite (il tourne depuis le dépôt).
`xinitrc.bash` est COPIÉ dans `~/.xinitrc` par `make deploy` : sans `make deploy`, le bandeau
n'apparaît pas.
/ `git-update.sh` runs from the repo; `xinitrc.bash` needs `make deploy` on each Pi.

**i18n :** 2 nouvelles chaînes (« OFFERT », « Une vente sera comptabilisée avec un moyen de
paiement offert. »). Workflow i18n à lancer par le mainteneur.

---

## Comment tester (a la main) / Manual test

### Test 1 — code réparé au démarrage
1. Sur un Pi : `: > /home/sysop/tibeer/controlvanne/Pi/network/backend_client.py` (vide le fichier).
2. `sudo systemctl restart tibeer`.
3. `cat /tmp/tibeer_demarrage.txt` : « Code réparé : 1 fichier(s) abîmé(s) remis en état ».
4. `wc -l` du fichier : 272. La tireuse démarre.

### Test 2 — bandeau de la page d'état
1. Sur le Pi : `make deploy`, puis redémarrer.
2. Réseau OK : bandeau vert « Code à jour », puis le mode d'emploi sous les lignes d'état.
3. Wi-Fi coupé : bandeau rouge « Code PAS à jour », ligne « Mise à jour du code : ÉCHEC (…) ».

### Test 3 — écran offert
1. Tireuse en service, poser la carte gérant.
2. La case « Reste » affiche OFFERT (qui se dandine) et la phrase sur la vente offerte.
3. Le fond de la carte défile en arc-en-ciel.
4. Retirer la carte : retour à l'écran de repos, fond normal.
5. Poser une carte client : aucun arc-en-ciel, le solde s'affiche dans « Reste ».
6. Sur le vrai Pi : vérifier que l'animation ne rend pas l'écran lent (affichage sans GPU).
