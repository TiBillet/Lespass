# Scan
L'appli mobile de scan de billet, de gestion d'évènement et d'adhésion pour TiBillet




## Installation 




## Développement

Pour compiler l'application, il faut avoir installé Docker.

1. **Lancer le conteneur de dev**, depuis le dossier `scan-app/docker/` du dépôt :
   ```bash
   docker compose up -d
   ```
   La première fois, Docker construit l'image `scan-cordova-build` (plusieurs Go à télécharger).
2. **Entrer dans le conteneur**, toujours depuis `scan-app/docker/` :
   ```bash
   docker compose exec cordova bash
   ```
3. **Dans le conteneur** (dossier `/scan-app`) :
   - `./buildAndroid` : compile un APK **debug**
     (`platforms/android/app/build/outputs/apk/debug/app-debug.apk`) ;
   - `./runAndroid` : installe et lance l'app sur un téléphone branché en USB
     (débogage USB activé sur le téléphone) ;
   - `./reset_projet` : efface `platforms/`, `plugins/` et `node_modules/` pour repartir de zéro.

`./buildAndroid` produit un APK **debug**, signé avec la clé debug de la machine qui compile.
Il sert aux tests. Pour distribuer l'application, suivre « Publier une release » ci-dessous.

Les versions des dépendances (plateforme Android, plugins) sont figées dans `package-lock.json`.
Les scripts les installent avec `npm ci`, puis `cordova prepare` crée la plateforme et les
plugins listés dans `package.json`. Pour changer une version : modifier `package.json`, lancer
`npm install` dans le conteneur, et commiter `package.json` **et** `package-lock.json`.

Le conteneur de dev accède au téléphone sans le mode `privileged` (règle USB dans
`docker-compose.yml`). Si `./runAndroid` ne voit pas le téléphone, remettre
`privileged: true` dans `docker-compose.yml`.

TODO : les plugins vieillissent (scanner QR forké, `cordova-plugin-advanced-http` de 2022,
`cordova-android` 14 alors que la 15 existe). À mettre à jour dans un chantier dédié.


## Publier une release

Une release GitHub contient l'APK signé avec la **clé release** de la coopérative.

La release se fait en **deux étapes séparées** :
1. **Compiler sans la clé.** `npm` et les plugins Cordova lancent des scripts et accèdent au
   réseau : la clé n'est jamais montée dans ce conteneur.
2. **Signer hors réseau.** Un second conteneur, lancé avec `--network none`, est le seul à voir
   la clé. Le projet y est monté en lecture seule. Il ne lance que `zipalign` et `apksigner`.
   Le mot de passe est lu dans un fichier
   (`--ks-pass file:`) : il n'apparaît ni dans la liste des processus, ni dans l'historique du
   terminal, ni dans les logs.

### La clé release

- Elle est rangée dans le dossier interne des secrets de la coopérative : `Secrets/Scan-apk/`.
  Ce dossier contient trois fichiers :
  - `scan-tibillet-release.p12` : la clé (keystore PKCS12, alias `scan-tibillet`) ;
  - `mot_de_passe.txt` : son mot de passe ;
  - `build.json` : l'ancienne configuration de signature de Cordova (plus utilisée par les scripts).
- Empreinte SHA-256 du certificat :
  `6A:68:EE:4C:F8:04:A7:68:E5:10:F7:8B:4D:2E:C0:04:23:62:94:72:B2:92:42:D7:20:33:C7:35:60:66:48:58`
  (`apksigner` l'affiche sans les deux-points, en minuscules :
  `6a68ee4cf804a768e510f78b4d2ec00423629472b29242d72033c73560664858`).
- **Ne jamais versionner ce dossier.** Le perdre, c'est ne plus pouvoir mettre à jour
  l'application : Android refuse une mise à jour signée avec une autre clé.
  Le `.gitignore` de `scan-app/scan-app/` ignore `build.json`, `*.p12`, `*.keystore`, `*.jks`,
  `mot_de_passe*`, `*.apk` et le dossier `sortie-release/`, au cas où un fichier serait copié dans le dépôt par erreur.
- Un téléphone qui a une version signée avec une autre clé (APK debug) doit désinstaller
  l'application avant d'installer la release, puis refaire l'appairage. Après, les mises à jour
  passent sans désinstaller.

### Étapes

Toutes les commandes se lancent **sur la machine**, depuis le dossier `scan-app/` du dépôt
Lespass (pas dans le conteneur de dev).

1. **Monter la version** dans `scan-app/config.xml` (`version="X.Y.Z"`), et la même dans
   `scan-app/package.json` (`"version"`). `config.xml` fait foi : c'est lui qu'Android lit.
   Android compare le numéro de version : une version plus petite ou égale ne s'installe pas
   par-dessus.
2. **Commiter et pousser** sur la branche de Lespass qui porte la release. Noter le SHA du
   commit compilé, et vérifier que rien n'est modifié dans `scan-app/` :
   ```bash
   git rev-parse HEAD
   git status --short .
   ```
   `git status` ne doit rien afficher : l'APK doit venir exactement de ce commit.
3. **Construire l'image de build** (une fois par machine, plusieurs Go à télécharger) :
   ```bash
   docker build -t scan-cordova-build docker/CordovaDockerFile
   ```
4. **Compiler l'APK non signé, sans la clé** :
   ```bash
   docker run --rm \
     -v "$PWD/scan-app:/scan-app" \
     scan-cordova-build \
     bash -c "./buildAndroidRelease; code=\$?; chown -R $(id -u):$(id -g) /scan-app; exit \$code"
   ```
   Le conteneur tourne en root : le `chown` final rend les fichiers produits à ton utilisateur.
   La commande garde le code de sortie du build : un échec reste visible.
   Le script refuse de tourner si un dossier est monté sur `/signature`, ou si un fichier de
   signature (`*.p12`, `*.jks`, `*.keystore`, `build.json`, `mot_de_passe*`) traîne dans le projet.
   Fichier produit : `scan-app/platforms/android/app/build/outputs/apk/release/app-release-unsigned.apk`.
5. **Contrôler que la compilation n'a rien modifié** dans les fichiers suivis par git :
   ```bash
   git status --short .
   ```
   La commande ne doit **rien** afficher. Si un fichier apparaît, **arrêter** : un script lancé
   pendant la compilation (npm, plugin Cordova) a pu le modifier, par exemple
   `signerApkRelease`, qui tourne ensuite avec la clé.
6. **Signer l'APK, hors réseau**. Remplacer `<dossier de la clé>` par le chemin du dossier
   `Secrets/Scan-apk` sur ta machine :
   ```bash
   mkdir -p scan-app/sortie-release
   docker run --rm --network none \
     -v "$PWD/scan-app:/scan-app:ro" \
     -v "$PWD/scan-app/sortie-release:/sortie" \
     -v "<dossier de la clé>:/signature:ro" \
     scan-cordova-build \
     bash -c "/scan-app/signerApkRelease; code=\$?; chown -R $(id -u):$(id -g) /sortie; exit \$code"
   ```
   - `/scan-app` est monté en **lecture seule** : rien ne peut y être modifié pendant la signature.
   - `/sortie` est le seul dossier en écriture. Il reçoit l'APK signé. Il est ignoré par git.
   - Le script refuse de tourner si le conteneur a accès au réseau.
   - Il compare l'empreinte du certificat à celle de la clé release. Si elle diffère, il efface
     l'APK et s'arrête en erreur.

   Fichier produit : `scan-app/sortie-release/app-release.apk`.
7. **Vérifier la signature**. Le script de l'étape 6 affiche déjà le certificat. Pour le
   revérifier à part :
   ```bash
   docker run --rm --network none -v "$PWD/scan-app/sortie-release:/sortie:ro" scan-cordova-build \
     apksigner verify --print-certs /sortie/app-release.apk
   ```
   La ligne `Signer #1 certificate SHA-256 digest` doit afficher
   `6a68ee4cf804a768e510f78b4d2ec00423629472b29242d72033c73560664858`.
   Si l'empreinte est différente, **ne pas publier**.
8. **Calculer l'empreinte de l'APK**, à publier dans les notes de la release :
   ```bash
   cp scan-app/sortie-release/app-release.apk tibillet-scan-X.Y.Z.apk
   sha256sum tibillet-scan-X.Y.Z.apk
   ```
9. **Créer la release** sur GitHub (dépôt Lespass). Le tag commence par `scan-` pour ne pas se
   mélanger aux versions de Lespass. `--target` reçoit le **SHA noté à l'étape 2**, pas un nom
   de branche : le tag pointe ainsi sur le commit compilé, même si la branche a avancé.
   ```bash
   gh release create scan-vX.Y.Z tibillet-scan-X.Y.Z.apk \
     --target <SHA du commit compilé> \
     --title "Scan vX.Y.Z" \
     --notes "SHA-256 de l'APK : <empreinte de l'étape 8>
   Certificat de signature (SHA-256) : 6a68ee4cf804a768e510f78b4d2ec00423629472b29242d72033c73560664858
   ..."
   ```
   Pour une **pré-version** (bêta), le tag porte le suffixe et on ajoute `--prerelease` :
   ```bash
   gh release create scan-v1.2.0-beta.1 tibillet-scan-1.2.0-beta.1.apk \
     --target <SHA du commit compilé> --prerelease \
     --title "Scan v1.2.0-beta.1" --notes "..."
   ```
   Une pré-version ne devient pas la « dernière release » sur GitHub.
10. **Mettre à jour le lien de téléchargement** du bouton et du QR code de l'admin Lespass
   (page « Scan App ») : `Administration/templates/admin/scanapp/list_before.html`, variable
   `lien_de_telechargement_de_l_apk`. Elle pointe vers l'APK de la release :
   `https://github.com/TiBillet/Lespass/releases/download/scan-vX.Y.Z/tibillet-scan-X.Y.Z.apk`
11. **Supprimer les copies locales** `tibillet-scan-X.Y.Z.apk` et `scan-app/sortie-release/`
    une fois la release publiée.
