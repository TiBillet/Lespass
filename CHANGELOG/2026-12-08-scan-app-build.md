# App Scan : build sans la clé et signature hors réseau / Scan app: keyless build and offline signing

**Date :** 2026-12-08
**Migration :** Non

## Résumé / Summary
**Quoi / What :** la release de l'app Scan se fait en deux étapes. `./buildAndroidRelease`
compile un APK release **non signé**, sans la clé, avec `npm ci` puis `cordova prepare`
(versions figées par `package-lock.json`). Le nouveau script `./signerApkRelease` signe l'APK
avec `zipalign` et `apksigner`, dans un conteneur lancé avec `--network none`, seul à voir le
dossier de la clé. Le projet y est monté en lecture seule ; l'APK signé est écrit dans un
dossier de sortie séparé (`scan-app/scan-app/sortie-release/`, ignoré par git). Le mot de passe
est lu dans un fichier (`--ks-pass file:`). Le script compare l'empreinte du certificat à celle
de la clé release et s'arrête en erreur si elle diffère. Entre les deux étapes, le README
impose un `git status` vide. Chaque script refuse de tourner dans le mauvais contexte (clé
montée ou fichier de signature présent pendant la compilation, réseau ouvert pendant la
signature). `./buildAndroid` (debug) utilise aussi `npm ci` + `cordova prepare`.
Le `.gitignore` ignore les fichiers de signature et les APK. Le `PATH` de l'image pointe vers
`build-tools/35.0.0`. `package.json` porte l'identité de l'app (`coop.tibillet.scanqrcode`,
« TiBillet Scan », 1.2.0, AGPL-3.0-or-later). Le `docker-compose.yml` de dev est nettoyé (plus
de `privileged`, de `container_name` ni de `ports`). `db.json` et `start.sh`, restes inutilisés,
sont supprimés. Le README décrit la nouvelle procédure (vérification du certificat, SHA-256 de
l'APK dans les notes, tag sur le SHA compilé, `--prerelease` pour une bêta).
/ The Scan app release now has two steps: an unsigned release build without the key
(`npm ci` + `cordova prepare`, pinned by the lockfile), then offline signing with `zipalign` +
`apksigner` in a `--network none` container that alone mounts the key, with the project
read-only and a separate output folder; the password is read from a file and the certificate
fingerprint is checked. Both scripts refuse the wrong context. Debug build also uses `npm ci`. Signing
files and APKs are git-ignored, the image PATH is fixed, `package.json` identity is aligned,
the dev compose file is cleaned, dead files are removed and the README is updated.

**Pourquoi / Why :** pendant `npm install` et `cordova plugin add`, des scripts tiers tournent
avec le réseau ouvert : la clé de signature et son mot de passe y étaient exposés (revue S7).
Une release doit aussi être reproductible : mêmes dépendances pour un même commit, tag posé
sur ce commit (B1). Corrige aussi S8, B3, B4, B6 de
`TECH_DOC/SESSIONS/SCAN_APP/REVIEW-2026-12-08.md`.
/ Third-party scripts ran with network access while the signing key was mounted (S7). Releases
must be reproducible (B1). Also fixes S8, B3, B4, B6.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `scan-app/scan-app/buildAndroidRelease` | Compile l'APK release non signé, sans la clé ; refuse si `/signature` est monté ou si un fichier de signature traîne dans le projet |
| `scan-app/scan-app/signerApkRelease` | Nouveau : `zipalign` + `apksigner sign` (sans v4) + `verify` ; lit `/scan-app` en lecture seule, écrit dans `/sortie` ; refuse si le conteneur a du réseau ; vérifie l'empreinte du certificat |
| `scan-app/scan-app/buildAndroid` | Debug : `npm ci` + `cordova prepare` + `cordova build` (plus de `platform remove/add`) |
| `scan-app/scan-app/package.json` | Nom, nom affiché, version 1.2.0, description, auteur, licence AGPL ; `main` retiré |
| `scan-app/scan-app/package-lock.json` | Nom, version et licence du paquet racine (dépendances inchangées) |
| `scan-app/scan-app/.gitignore` | Ignore `build.json`, `*.p12`, `*.keystore`, `*.jks`, `mot_de_passe*`, `*.apk` et `/sortie-release/` |
| `scan-app/scan-app/db.json`, `start.sh` | Supprimés (json-server et script de démarrage inutilisés) |
| `scan-app/docker/CordovaDockerFile/Dockerfile` | `PATH` vers `build-tools/35.0.0` ; TODO pour figer l'image (B2) |
| `scan-app/docker/docker-compose.yml` | Image `scan-cordova-build`, accès USB par règle cgroup au lieu de `privileged`, sans `container_name` ni `ports` |
| `scan-app/README.md` | Développement (où lancer chaque commande) et release en deux étapes ; TODO plugins (B5) |

---

## Comment tester (à la main) / Manual test

Toutes les commandes : sur la machine, depuis le dossier `scan-app/` du dépôt.

### Test 1 — release complète (scénario nominal)
1. `docker build -t scan-cordova-build docker/CordovaDockerFile`
2. Étape 4 du README (compilation sans la clé) : le build se termine par
   `APK non signe : platforms/android/app/build/outputs/apk/release/app-release-unsigned.apk`.
3. Étape 5 du README : `git status --short .` n'affiche rien (la compilation ne modifie aucun
   fichier suivi, ni `package.json` ni `package-lock.json`).
4. Étape 6 du README (signature, `--network none`, projet et clé en lecture seule) : la sortie
   affiche `Empreinte du certificat conforme : 6a68ee4cf804a768e510f78b4d2ec00423629472b29242d72033c73560664858`,
   et `scan-app/sortie-release/app-release.apk` existe.
5. Installer l'APK sur un téléphone qui a déjà la 1.1.2 release : la mise à jour passe sans
   désinstaller (même clé), l'appairage est conservé, le scan d'un QR fonctionne (caméra).

### Test 2 — garde-fous
1. Lancer `./buildAndroidRelease` avec un dossier quelconque monté sur `/signature` :
   message `ERREUR : le dossier /signature est monte`, code de sortie 1.
2. Lancer `./signerApkRelease` **sans** `--network none` : message
   `ERREUR : le conteneur a acces au reseau (interface eth0)`, code de sortie 1.
3. Créer un fichier vide `scan-app/essai.p12`, puis lancer l'étape 4 : message
   `ERREUR : fichier(s) de signature dans le projet`, code 1. Supprimer le fichier.
4. Copier `signerApkRelease` hors du dépôt, y remplacer `EMPREINTE_SHA256_ATTENDUE` par une
   autre valeur, et le lancer comme à l'étape 6 : message `ERREUR : empreinte du certificat
   inattendue`, code 1, aucun APK dans le dossier de sortie.
5. `git check-ignore -v scan-app/build.json scan-app/x.p12 scan-app/mot_de_passe.txt scan-app/sortie-release/app-release.apk` :
   chaque fichier est ignoré.

### Test 3 — dev
1. Dans `scan-app/docker/` : `docker compose up -d`, puis `docker compose exec cordova bash`.
2. Dans le conteneur : `./buildAndroid` produit `app-debug.apk`.
3. Brancher un téléphone (débogage USB activé), puis `./runAndroid` : l'app s'installe et se
   lance. Si `adb` ne voit pas le téléphone, remettre `privileged: true` dans
   `docker-compose.yml` et le signaler.

### Vérifié pendant le chantier (2026-12-08)
- Image reconstruite avec le nouveau `PATH` : `zipalign` et `apksigner` sont trouvés.
- Compilation release sans clé : OK ; `package.json` et `package-lock.json` non modifiés ;
  versions installées identiques au lock (cordova-android 14.0.0, advanced-http 3.3.1,
  file 8.1.3, qrscanner 3.0.2 au commit 58fed73).
- Signature hors réseau, `/scan-app` en lecture seule, sortie dans `sortie-release/` : OK,
  empreinte conforme, schémas v2 et v3 valides, alignement 16 Ko vérifié (`zipalign -c -P 16 4`).
- Les quatre garde-fous refusent bien (code 1) : `/signature` monté à la compilation, fichier
  `.p12` dans le projet, réseau ouvert à la signature, empreinte différente (mutation de la
  constante : l'APK est effacé).
- Le `git status` avant/après compilation ne montre que les fichiers modifiés en même temps
  par l'agent « App » (`www/`, `config.xml`) : la compilation elle-même ne touche aucun fichier
  suivi. L'APK de test porte `versionName 1.1.2` : `config.xml` est passé en 1.2.0 après le build.
- `./buildAndroid` (debug) : OK.
- **Non vérifié :** installation sur téléphone, et `./runAndroid` par USB sans `privileged`.
