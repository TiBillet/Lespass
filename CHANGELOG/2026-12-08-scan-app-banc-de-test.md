# Banc de test navigateur de l'application Scan / Browser test bench for the Scan app

**Date :** 2026-12-08
**Migration :** Non

## Resume / Summary

**Quoi / What :** l'application mobile Scan (Cordova) s'ouvre maintenant dans Chrome, sans
téléphone. Le dossier `scan-app/banc/` contient :
- `simulation_cordova.js` : un faux `cordova.plugin.http` (requêtes par un relais sur la même
  origine, réponses de la forme Android, panne = `{status, error}` avec `-1`/`-2`/`-3`/`-4`,
  délais `connectTimeout`/`readTimeout` comme le plugin, `setHeader`/`getHeaders` fidèles) et un
  faux `QRScanner` (`simulerScanQr`, `simulerQrEnContinu` comme ZXing, `cancelScan` sans rappel,
  caméra refusée ou indisponible, journal dans le `sessionStorage`). Mode avion :
  `navigator.onLine` faux, événement `offline`, requêtes en échec, pages toujours chargées.
  Les plugins sont branchés au moment de `deviceready`, comme sur le téléphone ;
- `serveur_banc.py` (Python, bibliothèque standard) : sert les pages et la simulation
  (`/cordova.js`), relaie vers le Lespass de dev, simule pannes, lenteur et réponses imposées
  (500, 502, 404, page wifi), note les requêtes relayées. Ce n'est pas un proxy ouvert : hôtes
  cibles `*.tibillet.localhost` (et `--cible`), en-tête `Host` vérifié, redirections sans
  changement de schéma.
39 tests E2E Playwright (`tests/e2e/test_scan_app_*.py`, famille `scan`) s'appuient sur ce
banc : 4 tests de fumée et 35 tests du contrat 1.2 (écran de scan, hors ligne et synchro,
appairage et clé refusée, listes, #536, #538, #539, XSS). Ils créent leurs propres données
dans le lieu `lespass` et les suppriment à la fin, même après une création ratée.

/ The Cordova Scan app now runs in Chrome without a phone: a fake HTTP plugin going through a
same-origin relay (not an open proxy) to the dev Lespass, a fake QR scanner, airplane mode and
camera errors, and 39 Playwright E2E tests (family `scan`) that create and delete their data.

**Pourquoi / Why :** la V1.2 de l'app (spec `TECH_DOC/SESSIONS/SCAN_APP/SPEC-V1.2.md`, §5) doit
être vérifiée sans téléphone : la boucle de scan, le retour plein écran, le hors ligne
(IndexedDB, WebCrypto) et la sécurité (pas d'`innerHTML`) tournent pour de vrai dans Chromium.
Seuls la caméra et le plugin natif restent à tester sur un téléphone.
/ The 1.2 app must be checked without a phone; only the camera and the native plugin remain
for phone testing.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `scan-app/banc/simulation_cordova.js` | Nouveau : faux `cordova.plugin.http`, faux `QRScanner`, mode avion, caméra refusée, `deviceready` « collant ». Hors de `www/`, jamais dans l'APK. |
| `scan-app/banc/serveur_banc.py` | Nouveau : pages, relais `/__relais__/<url>` (hôtes autorisés seulement), réglages `/__banc__/reseau`, `/__banc__/forcer`, `/__banc__/journal`, `/__banc__/reinitialiser`, options `--port`, `--passerelle`, `--cible`, `--www`. |
| `scan-app/banc/README.md` | Nouveau : lancer le banc, appairer et scanner depuis la console, simuler une panne, sécurité, limites. |
| `tests/e2e/outils_banc_scan_app.py` | Nouveau : fixtures `serveur_du_banc`, `banc` (gestes du portier, réglages du banc), `billetterie_du_banc` (données créées puis supprimées). |
| `tests/e2e/test_scan_app_fumee.py` | Nouveau : 4 tests de fumée. |
| `tests/e2e/test_scan_app_contrat_v1_2.py` | Nouveau : 12 tests de l'écran de scan (U1, relance, billet tenu devant la caméra, 500, #538, #539, caméra, S1). |
| `tests/e2e/test_scan_app_hors_ligne.py` | Nouveau : 13 tests du hors ligne et de la synchro (lot D, §7). |
| `tests/e2e/test_scan_app_appairage.py` | Nouveau : 6 tests de l'appairage et de la clé révoquée. |
| `tests/e2e/test_scan_app_listes.py` | Nouveau : 4 tests des listes et de « Changer de lieu » (#536). |
| `pytest.ini` | Famille E2E `scan` (donc `make e2e scan`, `make e2e-visible scan`). |

---

## Comment tester (a la main) / Manual test

### Test 1 — ouvrir l'app dans Chrome
1. Le serveur de dev tourne : `https://lespass.tibillet.localhost/` répond.
2. `python3 scan-app/banc/serveur_banc.py --port 8765`
3. Ouvrir http://localhost:8765/index.html dans Chrome : la page d'accueil de l'app s'affiche.
4. Console (F12) : `cordova.plugin.http` et `QRScanner` existent.

### Test 2 — appairer, scanner
1. Fabriquer une URL d'appairage (bloc Python du `scan-app/banc/README.md`).
2. « Démarrer l'application », « Scanner le QR d'appairage », puis dans la console :
   `simulerScanQr("https://lespass.tibillet.localhost/scan/<jeton>/pair")`.
3. La liste des événements s'ouvre. Choisir un événement, « Lancer le scan ».
4. `simulerScanQr("<contenu du QR d'un billet>")` : écran vert « VALIDE ».

### Test 3 — panne
1. Ouvrir http://localhost:8765/__banc__/reseau?etat=coupe
2. Présenter un billet valide : « VALIDE (hors ligne) ».
3. http://localhost:8765/__banc__/reseau?etat=ok pour revenir.
4. Console : `simulerModeAvion(true)`, puis recharger `scanner.html` : la page se charge,
   le scan marche hors ligne. `simulerModeAvion(false)` : la synchro part.

### Test 4 — le banc n'est pas un proxy ouvert
1. `curl -H "Host: autre.example:8765" http://localhost:8765/index.html` → 403.
2. `curl "http://localhost:8765/__relais__/https%3A%2F%2Fexample.com%2F"` → 403 (`X-Banc-Refus`).

### Tests automatiques
```bash
make e2e scan
make e2e-visible scan
```
Contre une autre version des pages (par exemple la 1.1.2 extraite de git, pour voir les tests
du contrat échouer) : variable `BANC_SCAN_APP_WWW=<dossier www>` passée au conteneur.

### Verifs DB
Les tests nettoient leurs données. Pour vérifier qu'il ne reste rien :
```bash
docker exec lespass_django poetry run python manage.py tenant_command shell --schema=lespass -c "
from BaseBillet.models import Event, ScanApp
print(Event.objects.filter(name__startswith='E2E Scan banc').count(),
      ScanApp.objects.filter(name__startswith='E2E banc').count())"
```
