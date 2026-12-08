# Tireuse : page d'état au démarrage du Pi / Tap: Pi startup status page

**Date :** 2026-12-08
**Migration :** Non

## Resume / Summary
**Quoi / What :** au démarrage, l'écran de la tireuse affiche 10 secondes une page d'état, puis
s'ouvre sur la tireuse. La page montre : le résultat de la mise à jour du code (`git pull`) et la
version qui tourne, la réponse du serveur, l'authentification de l'écran, l'IP locale et l'IP publique.
/ At startup the tap screen shows a status page for 10 seconds (code update result and version,
server reply, screen auth, local and public IP), then opens the tap.

**Pourquoi / Why :** diagnostiquer une panne sans SSH. IP publique introuvable = le réseau du Pi.
IP publique trouvée mais serveur injoignable = côté serveur.
/ Diagnose a failure without SSH: no public IP = Pi network; public IP but no server = server side.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `controlvanne/Pi/git-update.sh` | Écrit le résultat du `pull` et la version dans `/tmp/tibeer_demarrage.txt` |
| `controlvanne/Pi/main.py` | `noter_etat_demarrage()` : ajoute les lignes appairage, serveur, écran |
| `controlvanne/Pi/config/xinitrc.bash` | Ajoute les IP (`hostname -I`, `api.ipify.org`), écrit la page HTML, ouvre Chromium dessus ; redirection `meta refresh` vers la tireuse |
| `controlvanne/Pi/README.md`, `controlvanne/README.md`, `controlvanne/Pi/tireuses-FAQ.md` | Page d'état et lecture du diagnostic |

### À savoir / Notes
- Chaque démarrage prend 10 secondes de plus.
- Le Pi contacte `https://api.ipify.org` à chaque démarrage (choix du mainteneur : l'IP publique
  doit s'afficher même quand le serveur est en panne).
- `xinitrc.bash` est **copié** par `make deploy` : sur un Pi déjà installé, la page n'apparaît
  qu'après `make deploy` puis `sudo reboot`. `git-update.sh` et `main.py` arrivent avec le `git pull`.

---

## Comment tester (a la main) / Manual test

### Test 1 — démarrage normal
1. Sur le Pi : `make deploy && sudo reboot`.
2. La page « Tireuse — démarrage » s'affiche : mise à jour OK, serveur OK avec le nom de la tireuse,
   écran authentifié, IP locale = `hostname -I`, IP publique = celle de la box.
3. Après 10 s, la tireuse s'ouvre, connectée (badge → service possible).

### Test 2 — Pi sans Internet
1. Couper la sortie Internet du Pi (débrancher la box côté WAN), redémarrer.
2. Attendu : mise à jour `ÉCHEC (…)`, serveur injoignable, IP publique introuvable.

### Test 3 — serveur en panne, réseau du Pi bon
1. Arrêter le serveur (ou mettre une `SERVER_URL` fausse dans `.env`), redémarrer le Pi.
2. Attendu : serveur injoignable, mais IP publique trouvée.

### Test 4 — après un plantage de Chromium
`pkill chromium` : Chromium repart directement sur la tireuse, sans la page d'état.

### Vérifié en session (sans Pi)
- `git-update.sh` sur un dépôt de test : ligne `OK` avec la version, puis ligne `ÉCHEC (…)` ; code de
  sortie 0 dans les deux cas (le service `tibeer` démarre toujours).
- Bloc de `xinitrc.bash` : page générée, caractères `< > &` neutralisés, IP locale et publique remplies.
- Chromium (headless) : la page s'affiche en 800×480 et la redirection `file://` → URL de la tireuse
  (avec `kiosk_token`) part bien.
