# Tireuse : code réparé au démarrage, bandeau de mise à jour, écran « offert » / Tap: self-repairing startup update, update banner, "free" screen

**Date :** 2026-12-15
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- Au démarrage, `git-update.sh` répare les fichiers de code abîmés, fait le `git pull`, force
  l'écriture sur la carte SD (`sync`), puis vérifie que le code est intact et identique au dépôt.
- La page d'état du démarrage affiche un bandeau vert « Code à jour » ou rouge « Code PAS à jour »,
  et un mode d'emploi pour mettre à jour.
- Écran de la tireuse, carte gérant en service offert : la case « Reste » affiche OFFERT,
  « Valeur offerte : x € » et « Une vente sera comptabilisée avec un moyen de paiement offert. ».
  La case « Servi » affiche aussi le prix du volume servi. Le fond de page passe en bandes
  arc-en-ciel franches (7 couleurs pures, sans dégradé) qui défilent. Une licorne rebondit sur
  tout l'écran, et des étincelles scintillent sur le volume et les euros pendant le tirage.
/ At startup, `git-update.sh` restores damaged code files, pulls, flushes to the SD card and checks
the code. The startup page shows a green/red update banner with instructions. On the tap screen, the
manager's free service shows OFFERT and the value given away; the page background turns into
moving hard-edged rainbow stripes, a unicorn bounces around and sparkles twinkle on the served
volume and euros while pouring.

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
| `controlvanne/viewsets.py` | `_construire_payload_session` : prix servi envoyé aussi en mode OFFERT |
| `controlvanne/templates/controlvanne/partial/etapes/service.html` | Case « Reste » : OFFERT + valeur offerte + phrase |
| `controlvanne/static/controlvanne/css/tireuse.css` | Affichage OFFERT, fond de page en bandes arc-en-ciel (hors page liste), pied lisible, licorne, étincelles, mouvement réduit |
| `controlvanne/templates/controlvanne/kiosk_detail.html` | Licorne du service offert (SVG décoratif, `aria-hidden`) |
| `controlvanne/templates/controlvanne/base_tireuse.html` | `tireuse.css?v=15` (cache des kiosques) |
| `tests/pytest/test_controlvanne_ecran_service.py` | Vérifie la présence de `tireuse-reste-offert` |
| `tests/pytest/test_controlvanne_carte_gerant.py` | `test_21` : en offert, l'écran reçoit la valeur servie |
| `tests/pytest/test_controlvanne_api.py` | `test_15_bis` : la page d'une tireuse contient la licorne |

**Déploiement sur les Pi :** `git-update.sh` est pris tout de suite (il tourne depuis le dépôt).
`xinitrc.bash` est COPIÉ dans `~/.xinitrc` par `make deploy` : sans `make deploy`, le bandeau
n'apparaît pas.
/ `git-update.sh` runs from the repo; `xinitrc.bash` needs `make deploy` on each Pi.

**i18n :** 3 nouvelles chaînes (« OFFERT », « Valeur offerte : », « Une vente sera comptabilisée
avec un moyen de paiement offert. »). Workflow i18n à lancer par le mainteneur.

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
2. La case « Reste » affiche OFFERT (qui se dandine), « Valeur offerte : x € » et la phrase.
3. Servir : « Servi » et « Valeur offerte » montent ensemble (fût à 5 €/L : 25 cl = 1,25 €).
4. Le fond de page défile en bandes arc-en-ciel ; la carte et la mention légale restent sombres.
   La licorne rebondit sur les bords et fait demi-tour. Pendant le tirage, des étincelles
   scintillent sur « Servi » (cl et €) et sur « Valeur offerte ».
5. Retirer la carte : retour à l'écran de repos, fond normal.
6. Poser une carte client : ni arc-en-ciel, ni licorne, ni étincelles ; le solde s'affiche dans « Reste ».
   Page liste des tireuses (`/controlvanne/kiosk/`) : jamais d'arc-en-ciel, même si une tireuse est en offert.
7. Sur le vrai Pi : vérifier que l'animation ne rend pas l'écran lent (affichage sans GPU).
