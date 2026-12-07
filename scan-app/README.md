# Scan
L'appli mobile de scan de billet, de gestion d'évènement et d'adhésion pour TiBillet




## Installation 




## Développement 
Pour compiler l'application, il faut avoir installé docker.

Lancer le container : `docker compose up`

Rentrer dans le container `docker exec -ti cordova bash`

Pour clean le projet avant de le recompiler : `./reset_projet` (une fois dans le container)

Pour build le projet : `./buildAndroid` -> Créer un fichier apk

Pour lancer le projet sur un téléphone connecté (avec le débogage USB activé !) : `./runAndroid` -> Install l'appli sur le téléphone et la lance

`./buildAndroid` produit un APK **debug**, signé avec la clé debug de la machine qui compile.
Il sert aux tests. Pour distribuer l'application, suivre « Publier une release » ci-dessous.


## Publier une release

Une release GitHub contient l'APK signé avec la **clé release** de la coopérative.

### La clé release

- Elle est rangée dans le dossier interne des secrets de la coopérative : `Secrets/Scan-apk/`.
  Ce dossier contient trois fichiers :
  - `scan-tibillet-release.p12` : la clé (keystore PKCS12, alias `scan-tibillet`) ;
  - `mot_de_passe.txt` : son mot de passe ;
  - `build.json` : la configuration de signature lue par Cordova.
- Empreinte SHA-256 du certificat :
  `6A:68:EE:4C:F8:04:A7:68:E5:10:F7:8B:4D:2E:C0:04:23:62:94:72:B2:92:42:D7:20:33:C7:35:60:66:48:58`
- **Ne jamais versionner ce dossier.** Le perdre, c'est ne plus pouvoir mettre à jour
  l'application : Android refuse une mise à jour signée avec une autre clé.
- Un téléphone qui a une version signée avec une autre clé (APK debug) doit désinstaller
  l'application avant d'installer la release, puis refaire l'appairage. Après, les mises à jour
  passent sans désinstaller.

### Étapes

Toutes les commandes se lancent depuis le dossier `scan-app/` du dépôt Lespass.

1. **Monter la version** dans `scan-app/config.xml` (`version="X.Y.Z"`). Android compare le
   numéro de version : une version plus petite ou égale ne s'installe pas par-dessus.
2. **Commiter et pousser** sur la branche de Lespass qui porte la release.
3. **Construire l'image de build** (une fois par machine, plusieurs Go à télécharger) :
   ```bash
   docker build -t scan-cordova-build docker/CordovaDockerFile
   ```
4. **Compiler l'APK signé**. Remplacer `<dossier de la clé>` par le
   chemin du dossier `Secrets/Scan-apk` sur ta machine :
   ```bash
   docker run --rm \
     -v "$PWD/scan-app:/scan-app" \
     -v "<dossier de la clé>:/signature:ro" \
     scan-cordova-build \
     bash -c "./buildAndroidRelease; code=\$?; chown -R $(id -u):$(id -g) /scan-app; exit \$code"
   ```
   Le conteneur tourne en root : le `chown` final rend les fichiers produits à ton utilisateur.
   La commande garde le code de sortie du build : un échec reste visible.
5. **Vérifier la signature** de l'APK produit :
   ```bash
   docker run --rm -v "$PWD/scan-app:/scan-app" scan-cordova-build \
     /usr/local/android-sdk-linux/build-tools/35.0.0/apksigner verify --print-certs \
     platforms/android/app/build/outputs/apk/release/app-release.apk
   ```
   L'empreinte SHA-256 affichée doit être celle de la clé release, plus haut.
6. **Créer la release** sur GitHub (dépôt Lespass), avec l'APK renommé. Le tag commence par
   `scan-` pour ne pas se mélanger aux versions de Lespass :
   ```bash
   cp scan-app/platforms/android/app/build/outputs/apk/release/app-release.apk tibillet-scan-X.Y.Z.apk
   gh release create scan-vX.Y.Z tibillet-scan-X.Y.Z.apk --target <branche> --title "Scan vX.Y.Z" --notes "..."
   ```
7. **Mettre à jour le lien de téléchargement** du bouton et du QR code de l'admin Lespass
   (page « Scan App ») : `Administration/templates/admin/scanapp/list_before.html`, variable
   `lien_de_telechargement_de_l_apk`. Elle pointe vers l'APK de la release :
   `https://github.com/TiBillet/Lespass/releases/download/scan-vX.Y.Z/tibillet-scan-X.Y.Z.apk`