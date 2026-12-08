# Banc de test navigateur de l'application Scan

Ouvrir l'app Scan dans Chrome, sans téléphone. Ce dossier n'est **jamais** dans l'APK :
il est hors de `scan-app/scan-app/www/`.

| Fichier | Rôle |
|---|---|
| `serveur_banc.py` | Petit serveur Python (bibliothèque standard seulement). Sert les pages de l'app, sert la simulation à l'adresse `/cordova.js`, relaie les requêtes de l'app vers le Lespass de dev, simule les pannes et les réponses bizarres, note les requêtes relayées. |
| `simulation_cordova.js` | Remplace Cordova dans le navigateur : faux `cordova.plugin.http` (passe par le relais, mêmes réponses que le plugin Android), faux `QRScanner` (on « présente » un QR), mode avion, caméra refusée, événement `deviceready`. |

Ce qui tourne **pour de vrai** dans Chrome : les pages, localStorage, IndexedDB, WebCrypto
(vérification RSA-PSS hors ligne) et le vrai serveur Lespass de dev. Ce qui est
**simulé** : la caméra, le plugin HTTP natif et le réseau du téléphone. Ces trois-là
restent à tester sur un téléphone.

## Lancer le banc

Le serveur de dev Lespass doit tourner (`https://lespass.tibillet.localhost` répond 200).

```bash
python3 scan-app/banc/serveur_banc.py --port 8765
```

Puis ouvrir **http://localhost:8765/index.html** dans Chrome. Garder l'adresse
`localhost` : c'est l'origine de l'app sur le téléphone (`config.xml` : `http://localhost`),
WebCrypto n'existe que sur une origine sûre (`localhost` en est une), et le banc refuse
toute requête qui n'arrive pas par `localhost:<port>` ou `127.0.0.1:<port>`.

Options :
- `--www <dossier>` : servir un autre dossier de pages, par exemple une ancienne version
  extraite de git (`git archive <tag> scan-app/scan-app/www | tar -x -C /tmp/ancienne`).
- `--cible <hôte>` : autoriser un hôte cible en plus des `*.tibillet.localhost`
  (option répétable).
- `--passerelle 172.17.0.1` : seulement **dans le conteneur** `lespass_django` (les tests
  E2E le font tout seuls). Les noms en `.localhost` partent alors vers la passerelle Docker.

## Sécurité : ce n'est pas un proxy ouvert

- Le relais ne joint que les hôtes `*.tibillet.localhost` et ceux donnés par `--cible`.
  Une autre adresse reçoit un refus (403, en-tête `X-Banc-Refus`), que la simulation
  rend à l'app comme une erreur du plugin (statut `-1`).
- Une requête dont l'en-tête `Host` n'est pas `localhost:<port>` ou `127.0.0.1:<port>`
  est refusée (403) : une page Internet ne peut pas se servir du banc, même en faisant
  pointer son nom vers 127.0.0.1 (« DNS rebinding »).
- Une redirection n'est suivie que si elle garde le même schéma et un hôte autorisé.
- Le serveur écoute sur `127.0.0.1` : la machine seulement.

## Appairer et scanner depuis la console

1. Fabriquer une URL d'appairage. Dans l'admin du lieu, « Application de Scan » montre le
   QR ; ou dans le shell :

   ```bash
   docker exec -it lespass_django poetry run python manage.py tenant_command shell --schema=lespass
   ```
   ```python
   from django.core.signing import TimestampSigner
   from django.utils.http import urlsafe_base64_encode
   from BaseBillet.models import ScanApp
   appareil = ScanApp.objects.create(name="Banc Chrome")
   jeton = urlsafe_base64_encode(TimestampSigner().sign(str(appareil.uuid)).encode())
   print(f"https://lespass.tibillet.localhost/scan/{jeton}/pair")
   ```
   Le QR est valable 5 minutes.

2. Dans l'app : « Démarrer l'application », puis « Scanner le QR d'appairage ».
   Dans la console de Chrome (F12) :

   ```js
   simulerScanQr("https://lespass.tibillet.localhost/scan/<jeton>/pair")
   ```

3. Choisir l'événement, « Lancer le scan », puis présenter le QR d'un billet. Le contenu
   d'un QR de billet s'obtient dans le même shell :

   ```python
   from BaseBillet.models import Ticket
   print(Ticket.objects.filter(status="K").first().qrcode())
   ```
   ```js
   simulerScanQr("<contenu du QR>")
   ```

`simulerScanQr` rend `false` si l'app n'attend pas de QR (aucun scan en cours) : le QR est
alors ignoré, comme sur le téléphone. Autres outils de la console :

| Commande | Effet |
|---|---|
| `simulerQrEnContinu("<qr>", 10)` | Le QR reste 10 s devant la caméra : relu à chaque scan relancé, comme le décodeur ZXing. |
| `simulerAnnulationScan()` | Annule le scan en cours (l'app reçoit `SCAN_CANCELED`). |
| `simulerModeAvion(true)` / `(false)` | Plus aucun réseau : `navigator.onLine` faux, événement `offline`, chaque requête échoue (`-3`). Les pages se chargent quand même (fichiers locaux du téléphone). |
| `simulerCameraRefusee(true)` | Permission caméra refusée (`CAMERA_ACCESS_DENIED`, code 1). Recharger la page. |
| `simulerCameraIndisponible(true)` | Caméra indisponible (`CAMERA_UNAVAILABLE`, code 5). Recharger la page. |
| `bancScanEnAttente()` | `true` si l'app attend un QR. |
| `bancJournalQrScanner()` | Les appels faits au scanner (`prepare`, `scan`, `destroy`…), sur toutes les pages de l'onglet. |
| `__journalHttp` | Les requêtes de la page, avec leur statut. |

Le mode avion, l'état de la caméra et le journal du scanner vivent dans le
`sessionStorage` de l'onglet : ils restent quand l'app change de page, et disparaissent
avec l'onglet.

## Simuler une panne ou une réponse du serveur

Réglages du serveur du banc (à ouvrir dans un autre onglet) :

| Situation | Adresse |
|---|---|
| Serveur injoignable, téléphone connecté | `http://localhost:8765/__banc__/reseau?etat=coupe` (code `-3`), ou `&code=-1` (erreur), `-2` (TLS), `-4` (délai de connexion dépassé) |
| Retour du serveur | `http://localhost:8765/__banc__/reseau?etat=ok` |
| Serveur lent (10 s) | `http://localhost:8765/__banc__/reseau?delai_ms=10000` (retour : `delai_ms=0`) |
| Réponse imposée (500, 404, page wifi…) | `http://localhost:8765/__banc__/forcer?chemin=/scan/ticket/&statut=500&type=text/html&corps=...` |
| Plus de réponse imposée | `http://localhost:8765/__banc__/forcer?effacer=1` |
| Requêtes relayées | `http://localhost:8765/__banc__/journal` (`?effacer=1` pour vider) |
| Tout remettre à zéro | `http://localhost:8765/__banc__/reinitialiser` |
| État actuel | `http://localhost:8765/__banc__/reseau` |

Les délais suivent le plugin Android : l'option `timeout` est ignorée, seuls
`connectTimeout` et `readTimeout` comptent (`setRequestTimeout` règle les deux). Un
serveur lent fait échouer la requête au bout du délai de lecture (`-4`). Une panne réseau
rend `{status, error}` seulement, sans `url` ni `headers`, comme Android.

## Tests automatiques

Les tests E2E `tests/e2e/test_scan_app_*.py` (famille `scan`) lancent eux-mêmes ce
serveur, sur un port libre, dans le conteneur :

```bash
make e2e scan            # Chromium sans fenêtre
make e2e-visible scan    # Chromium visible, ralenti
```

Fixtures et gestes du portier : `tests/e2e/outils_banc_scan_app.py`. Pour jouer les tests
contre une autre version des pages : variable `BANC_SCAN_APP_WWW=<dossier www>` dans le
conteneur.

## Limites connues

- La caméra, le plugin HTTP natif et le vrai réseau du téléphone sont simulés : à
  tester sur un téléphone (et sur un Sunmi).
- Le faux plugin HTTP ne garde pas de cookies (l'app s'authentifie par clé API).
- Sérialiseurs pris en charge : `json`, `urlencoded` (objet à plat), `utf8`. Pas de
  `multipart`, ni de `raw`, ni de téléchargement de fichier, ni de `abort`.
- Le relais suit les redirections des GET seulement, sans changement de schéma.
- Un serveur « lent » est simulé par une attente AVANT l'envoi : le relais envoie quand
  même la requête ensuite. Le serveur peut donc traiter un scan que l'app a abandonné,
  comme avec un vrai réseau lent.
- Le mode avion est propre à l'onglet (sessionStorage) ; la coupure du serveur
  (`/__banc__/reseau`) vaut pour tous les onglets.
- En `make e2e-visible`, Chromium tourne sur l'hôte : les requêtes vers le banc passent
  par le processus de test (`page.context.route`). Un délai simulé y bloque le test
  pendant sa durée.
- Les pages ne sont pas servies en `https://localhost` comme sur un téléphone récent
  (`config.xml` demande `http://localhost`) : rien à faire tant que ce réglage reste.
