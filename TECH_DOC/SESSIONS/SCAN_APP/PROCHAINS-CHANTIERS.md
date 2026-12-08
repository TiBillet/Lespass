# Application Scan — prochains chantiers

**Statut :** décidés « pour plus tard » par le mainteneur le 2026-12-08. Rien n'est planifié ni
codé. Ordre recommandé : chantier 02 (#531), puis 03 (#524) si on vise l'iPhone, puis 04 (#521)
seulement si un besoin réel apparaît.

Avant de commencer l'un d'eux : la V1.2 doit être fusionnée, déployée et passée en stable
(voir [INDEX.md](INDEX.md), chantier 01).

Les trois issues GitHub sont presque vides (un titre, une phrase au mieux, mars 2025, aucun
commentaire). L'analyse ci-dessous vient de la revue du 2026-12-08
([REVIEW-2026-12-08.md](REVIEW-2026-12-08.md)) et du code de la 1.2.

---

## Chantier 02 — Hors ligne complet (#531)

**Issue :** « Vérification et stockage billet Offline » : service worker et stockage des
données pour une application totalement fonctionnelle hors ligne.

**Déjà fait en 1.2 :** vérification de la signature RSA-PSS sur le téléphone, registre des
billets déjà vus sur l'appareil, envoi des billets au retour du réseau (synchro avec verrou,
états `en_attente` / `synchronise` / `rejete`).

**Ce qui manque :**
- **Refuser sans réseau un billet annulé, non payé ou déjà entré par un autre téléphone.**
  Il faut télécharger, avec du réseau, l'état de tous les billets de l'événement, puis le
  tenir à jour à chaque synchronisation. Bonus : nom et tarif affichés sans réseau.
- **La liste des billets sans réseau** : découle du point précédent.
- **Démarrer l'app sans réseau** : vérifier si l'écran de scan du dernier événement s'ouvre
  quand la liste des événements ne charge pas.

**Points d'attention :**
- Données personnelles (noms, e-mails) gardées sur le téléphone : durée de conservation et
  purge à définir. La doc utilisateur dit aujourd'hui que le téléphone n'en garde aucune
  (page Docs « Comment fonctionne l'application de Scan ») : la mettre à jour.
- Gros événements : taille et durée du téléchargement, pagination.
- Limite qui reste : deux téléphones sans réseau ne voient jamais les scans l'un de l'autre.
  Le téléchargement préalable réduit ce risque, il ne le supprime pas.
- Le service worker ne sert à rien dans Cordova (les fichiers sont dans l'APK ; `sw.js` a été
  supprimé en 1.2). Il ne concerne que la PWA (chantier 03).

**Coût :** moyen. **Valeur :** la plus forte des trois pour le terrain.

---

## Chantier 03 — PWA (#524)

**Issue :** « Créer une PWA » (sans description).

**Gain :** app installable depuis le navigateur, sans APK : iPhone, mises à jour instantanées,
plus d'autorisation « sources inconnues » sur Android.

**Ce qui bloque :**
- **`cordova.plugin.http`** contourne CORS. Une PWA servie depuis un autre domaine demanderait
  d'ouvrir CORS sur `/scan/*`. Piste simple : servir la PWA depuis le domaine du lieu
  (ex. `https://<lieu>/scan/app/`) : même origine, pas de CORS, appairage presque naturel.
- **`QRScanner`** : remplacer par `getUserMedia` + un décodeur de QR. `BarcodeDetector` existe
  sur Chrome Android, pas sur Safari iOS : il faut une bibliothèque JavaScript (jsQR, zxing).
- **Service worker** indispensable pour le cache et l'ouverture hors ligne.
- **Sécurité** : la clé de l'appareil vivrait dans le stockage du navigateur, plus exposé.

**Point d'appui :** le banc `scan-app/banc/` fait déjà tourner l'app 1.2 dans Chrome.
`simulation_cordova.js` remplace exactement ces deux plugins : c'est un brouillon de ce qu'il
faudrait écrire pour de vrai.

**Coût :** lourd. **Valeur :** stratégique (iPhone, plus d'APK). Choix de cap à faire par le
mainteneur avant de coder.

---

## Chantier 04 — Websocket des billets scannés (#521)

**Issue :** « Moteur websocket pour publier tous les billets scannés du même événement ».

**Gain :** compteur et états de la liste en temps réel ; registre « déjà vu » de chaque
téléphone tenu à jour par les autres.

**Pourquoi la valeur est faible aujourd'hui :**
- Avec du réseau, le serveur décide déjà, et le verrou (`select_for_update`) empêche la double
  entrée.
- Le compteur 1.2 (#538) se rafraîchit toutes les 30 secondes : il couvre le besoin terrain.
- Sans réseau, le websocket ne passe pas : il ne résout pas le cas à risque.

**Coût technique :** Lespass a déjà Daphne et channels, mais il faudrait :
- une authentification sans en-tête HTTP (un websocket de navigateur ne peut pas envoyer la
  clé API en en-tête) : jeton dans l'URL ou dans le premier message ;
- ouvrir `connect-src` dans la CSP de l'app ;
- gérer les reconnexions et l'app en arrière-plan.

**Coût :** lourd. **Valeur :** faible. Option : fermer l'issue en renvoyant au compteur (#538).

---

## Autres chantiers décidés, pas planifiés

- Migrer l'app vers l'API v2, puis retirer l'API v1 (`/api/events`).
- Retirer `qrcode_data` de la liste et de la recherche quand plus aucune app < 1.2 ne tourne.
- Image Docker de build figée (sommes de contrôle, versions), mise à jour des plugins Cordova.
