# Documentation du matériel et de l'impression — inventaire, preuves, corrections

> **Publié le 2027-01-01, dans une version réécrite plus simplement : les pages en ligne font foi.**
> Le texte ci-dessous est la proposition d'origine.

> État au 2027-01-01, comparé au code du dossier de travail (chantier 07 non commité).
> **Rien n'a été modifié sur doc.tibillet.coop.** Aucun essai sur du matériel.
> Page comparative proposée : `DOC-07-page-choisir-un-appareil.md`.

## 1. Preuves du tableau comparatif

Les numéros de ligne de `laboutik/views.py` peuvent bouger : le nom de la fonction fait foi.
« NV » = non vérifié sur le matériel.

| Fonction | Navigateur | Android | Sunmi | Raspberry Pi |
|---|---|---|---|---|
| Ouvrir la caisse | Oui. Doc `ouvrir-la-caisse` | Oui. `mobile-app/www/assets/js/modules/utils.js:441` (`type_app`) | Oui. Même application | Oui, NV. `kiosk/README.md` §5 : même installation pour caisse et borne ; `laboutik_client_pi_desktop_v2/www/assets/js/modules/utils.js:256` |
| Code PIN | Non. Un humain n'a pas de `terminal` : `laboutik/views.py:10284` | Oui. `mobile-app/www/index.html` (`form-pin-code`) | Oui. Idem | Oui, NV jusqu'au bout. Route `/api/discovery/claim/` dans `nfcServer.js`. Tireuse : `make claim` |
| NFC | Non. `laboutik/static/js/nfc.js:242-246` : seuls `desktop`, `pi`, `cordova` lisent | Selon l'appareil. `NfcPlugin.kt`, action `available` | Oui. Même plugin ; les trois modèles sont donnés comme testés par la doc en ligne, pas par le code | Oui, RC522. `nfcServer.js:29-32`. Carte réelle lue sur un Pi 3B+ : `kiosk/README.md` §5.8 |
| Ticket de vente, Sunmi Cloud | Non. `imprimante_du_terminal` renvoie `None` : `laboutik/views.py:10317` | Oui, NV. `laboutik/printing/sunmi_cloud.py` : le serveur envoie | Oui, NV. Idem | Oui, NV. Idem : rien ne dépend de l'appareil |
| Ticket de vente, imprimante intégrée | Non. Même raison | Oui, sur la tablette hôte, NV. `laboutik/models.py:418` (`Printer.host`) | Oui, NV. `static/js/manageSunmiPrint.js`, `wsocket/consumers.py:214` | Oui, sur la tablette hôte, NV. `Terminal.printer` est indépendant de l'appareil |
| Ticket de vente, réseau local | Non. `laboutik/printing/reseau_local.py:57` | Prochain APK, NV. `impressionReseauLocal.js:41`, `ImprimanteReseauPlugin.kt` | Prochain APK, NV. Idem | **Non.** Voir ci-dessous |
| Commandes des tables | Oui, sauf réseau local. `laboutik/printing/tasks.py:193` (`imprimer_commande`) : l'imprimante vient de la catégorie et du point de vente | Oui, NV | Oui, NV | Oui, sauf réseau local, NV |
| Borne de recharge | Non. `kiosk/views.py:96` : rôle Kiosque exigé hors démo | **À confirmer.** Voir ci-dessous | **À confirmer.** Idem | À confirmer. `kiosk/README.md` §5.8 : appairage et paiement non vérifiés |
| Scanner les billets | Oui, sans caméra. `Administration/admin_tenant.py:6873` | Oui. `scan-app/scan-app/package.json` (`cordova-plugin-qrscanner`) | Oui. Doc de l'application de Scan | Non. L'application de Scan n'a que la plateforme Android : `scan-app/scan-app/config.xml:15` |
| Tireuse | Non | Non | Non | Oui. `controlvanne/Pi/`. Lecteurs RC522, VMA405, ACR122U : `controlvanne/Pi/hardware/rfid_reader.py:23-27` |

**Autres points**

- **Carte bancaire.** Le seul TPE géré est le Stripe BBPOS WisePOS E (`laboutik/models.py:751`). Seul `kiosk/views.py:559` lui envoie un paiement. À la caisse, le TPE est géré en dehors : `laboutik/views.py`, commentaire du paiement par carte ou chèque (vers la ligne 12389).
- **Afficheur client.** Aucun appel à `showDigital`, `LcdApi` ou `Presentation` dans le code. `TECH_DOC/SUNMI/` en parle, mais ce n'est pas codé.
- **Tiroir-caisse.** Le plugin Sunmi sait l'ouvrir (`SunmiPrinterPlugin.kt:98`). Rien ne l'appelle.
- **Scanner des terminaux Sunmi.** La caisse ne s'en sert pas. L'application de Scan utilise la caméra.
- **Ordinateur Linux + ACR122U.** Un client existe (`readme_laboutik_client_desktop_v2.md`). Il n'est pas dans le tableau : c'est une installation technique, NV.
- **ACR122U sur une caisse Pi.** Non : `nfcServer.js:31` charge toujours le RC522 quand `type_app` vaut `pi`, même avec `NFC=usb` dans `kiosk/Pi/Makefile`.

### Un Raspberry Pi peut-il imprimer en réseau local ? Non

- `base.html:38-42` ne charge `impressionReseauLocal.js` que si `type_app == "cordova"`.
- Le plugin qui ouvre la connexion est un plugin Android.
- Le client du Pi contient une fonction `print()` TCP (`modules/devices/thermalPrinterTcp.js`). `nfcServer.js:7` l'importe et ne l'appelle jamais.
- **Conséquence à connaître :** le serveur accepte le ticket, car le Pi est un terminal. Il le pousse à un canal que personne n'écoute. Corrigé le 2027-01-01 : le Pi reçoit le ticket, signale l'échec, et la caisse est alertée.

### Défauts trouvés, non corrigés

1. **NFC de la borne sur Android.** `kiosk/static/kiosk/js/nfc.js:51` appelle `nfc.addTagDiscoveredListener`. Cet objet `nfc` n'existe pas dans l'application actuelle : ni dans `package.json`, ni dans l'APK de debug du 2026-12-12, qui n'expose que `nfcPlugin`. D'après le code, la borne Android ne lit pas les cartes. À essayer sur un appareil. `kiosk/README.md` §3 annonce pourtant « Complet ».
2. **Câblage du RC522.** `readme_laboutik_client_pi_v2.md` donne « GPIO 24 (Pin 18) », etc. Le pilote utilise les numéros 24, 23, 19, 21, 22, et `rpio` compte par défaut en broches **physiques**. Le bon tableau est donc celui de `documentation_v2` : SDA 24, SCK 23, MOSI 19, MISO 21, RST 22. Le README du client est faux, et `kiosk/README.md` §5.5 conseille de le suivre.
3. **Schéma de la tireuse.** `controlvanne/Pi/asset/Cnx Pi.png` montre un bouton sur la broche 16 (GPIO 23) à la place du débitmètre. Le réglage par défaut est GPIO 17, broche 11 (`controlvanne/Pi/config/settings.py:40`).

## 2. Plans à fabriquer soi-même

Tout ce qui est « public » a répondu 200 sans connexion le 2027-01-01.

| Objet | État | Où |
|---|---|---|
| Boîtier de caisse 7 et 10 pouces (FreeCAD, DXF, SVG, PDF ; LightBurn en 7 pouces) | Public | https://github.com/TiBillet/DIY-point-of-sale-hardware |
| Support du Pi et entretoises (STL) | Public | https://github.com/TiBillet/DIY-point-of-sale-hardware/tree/main/3D-print-accessories |
| Liste du matériel, montage, câblage NFC | Public, en anglais, ancien site | https://tibillet.github.io/documentation_v2/docs/install/Raspberry%20Box/Hardware/Goal et `…/Hardware/wiring` |
| Installation du logiciel de la caisse et de la borne | Public | https://github.com/TiBillet/Lespass/blob/main/kiosk/README.md |
| Tireuse : installation et schéma | Public, schéma périmé pour le débitmètre | https://github.com/TiBillet/Lespass/blob/main/controlvanne/Pi/README.md et https://raw.githubusercontent.com/TiBillet/Lespass/main/controlvanne/Pi/asset/Cnx%20Pi.png |
| Borne de reprise de solde | Public, texte seul | https://github.com/TiBillet/Lespass/blob/main/controlvanne/Pi/reprise_solde/README.md |
| Boîtier OpenSCAD avec pieds (SCAD, STL, GCODE) | **Pas public** | Nextcloud interne, `3.Recherche et Développement/plans/boitier_openscad/` |

**Ce qui manque :** un boîtier pour la tireuse et pour la borne ; un schéma avec le vrai débitmètre, l'électrovanne et son alimentation ; un schéma de la borne de reprise ; une licence dans `DIY-point-of-sale-hardware`, qui porte encore la mention « Under construction ».
Le dernier déploiement GitHub Pages de `documentation_v2` est en erreur (`errored`) : le site répond encore, mais il ne se met plus à jour.

## 3. Inventaire de doc.tibillet.coop

173 pages lues. Il y a **déjà** une page matériel : `choisir-un-appareil-compatible-avec-laboutik`.

### Priorité 1 — faux dès la mise en production du chantier 07

| Page | Ce qu'elle couvre | Périmé ou faux | Manque |
|---|---|---|---|
| `imprimer-un-ticket` | Déclarer, brancher, tester une imprimante ; tickets X et Z | « Sunmi LAN » ; « Points par ligne », dont « 240 pour le 57 mm » ; imprimante intégrée à créer à la main ; V2S et D3 Mini donnés d'office en 57 mm ; matériel Sunmi seulement | Epson, tablette hôte, partage, commandes à préparer, copies, numéro du jour, alerte, navigateur. Textes en partie 4 |
| `appairer-un-appareil` | Code PIN, états, révocation | « choisissez son Imprimante » : sur un Sunmi, elle se crée seule | Le message « Est-ce la bonne largeur ? » et le lien **Vérifier** |
| `choisir-un-appareil-compatible-avec-laboutik` | Android, Sunmi, prix, achat | « un scanner » : la caisse ne s'en sert pas | Comparatif, Raspberry Pi, plans |

### Priorité 2 — faux dès aujourd'hui

| Page | Ce qu'elle couvre | Périmé ou faux | Manque |
|---|---|---|---|
| `prendre-des-commandes` | Commandes de l'ancienne caisse | L'en-tête dit que la caisse actuelle « ne gère pas encore les commandes par table ». Le type **Restaurant** existe, et `creer-un-point-de-vente` le décrit | Une page sur les commandes de la caisse actuelle |
| `ajouter-des-tables` | Tables de l'ancienne caisse | Même phrase : « ne gère pas encore les tables » | Idem |
| `le-mode-kiosk-un-tpe-stripe-pour-les-recharges-federee` | Borne et TPE | « choisissez si besoin son Imprimante » : la borne n'imprime rien (aucun appel d'impression dans `kiosk/`) | Quel appareil utiliser ; installation sur un Pi ; confirmer la lecture NFC sur Android |

### Priorité 3 — pages absentes

| Sujet | État |
|---|---|
| Prendre des commandes à table avec la caisse actuelle, et imprimer en cuisine | Aucune page |
| Tireuses connectées | Une ligne dans `configurer-les-modules-actives-pour-votre-espace`, aucune page |
| Fabriquer sa caisse avec un Raspberry Pi | Aucune page |
| Dépannage de l'impression | Une section dans `imprimer-un-ticket`, rien dans `depannage-bonnes-pratiques` |

### Pages relues sur ce sujet, rien à corriger

`installer-lapplication-laboutik` (à relire à la sortie du nouvel APK), `ouvrir-la-caisse`,
`encaisser-une-vente`, `cloture-automatique-et-manuelle`, `ouverture-fermeture-de-point-de-vente`,
`problemes-dappairage-des-appareils`, `problemes-de-connexion-materiel`,
`problemes-de-connexion-wi-fi-sur-sunmi-v2s`, `erreurs-humaines-critiques-en-caisse`,
`application-de-scan-telecharger-appairer-scanner`, `comment-fonctionne-l-application-de-scan`,
`scanner-les-billets-dans-l-administration`. Les passages sur le matériel ont été lus, pas
chaque page en entier, et les captures n'ont pas été contrôlées.

## 4. Corrections prêtes à coller pour `imprimer-un-ticket`

À publier **avec** la mise en production du chantier 07. Les parties non citées restent telles quelles.

### 4.1 Introduction (remplace les deux premiers paragraphes et la liste des modèles)

La caisse imprime des tickets de vente, des commandes pour la cuisine ou le bar, des tickets X (point en cours de journée) et des tickets Z (clôture). Quatre sortes d'imprimantes conviennent :

- l'**imprimante intégrée** d'un terminal Sunmi ;
- une imprimante **Sunmi Cloud** (NT311), reliée à internet, souvent posée en cuisine ou au bar ;
- une imprimante **Epson ou compatible** (ESC/POS), sur le réseau du lieu ;
- une imprimante **Sunmi**, sur le réseau du lieu.

⚠️ Les deux imprimantes du réseau local demandent la **prochaine version de l'application Android LaBoutik**. Elles ne marchent ni depuis un navigateur, ni depuis un Raspberry Pi. Pour comparer les appareils, voir [Choisir un appareil compatible avec Laboutik](/docs/choisir-un-appareil-compatible-avec-laboutik).

### 4.2 Le principe (remplace la section)

Deux réglages, à deux endroits :

- **Les tickets de vente** sortent sur l'imprimante choisie dans la fiche du **terminal** (un appareil appairé). Plusieurs terminaux peuvent partager la même imprimante.
- **Les commandes des tables** sortent sur l'imprimante réglée pour leur catégorie et leur point de vente, dans la fiche de l'**imprimante**.

Un terminal sans imprimante n'imprime pas de ticket de vente. Une caisse ouverte dans un navigateur non plus.

### 4.3 Étape 1 – Déclarer l'imprimante (remplace la section, captures à refaire)

**Sur un terminal Sunmi, il n'y a rien à déclarer.** Son imprimante intégrée se crée toute seule à l'appairage. L'administration demande alors : « Est-ce la bonne largeur ? ». Cliquez sur **Vérifier**, contrôlez la **Largeur du papier**, puis cliquez sur **Enregistrer**. Un terminal appairé avant cette version garde ses réglages.

Pour une autre imprimante :

1. Dans l'interface d'administration, ouvrez **MATÉRIEL** → **Terminaux matériels** → **Imprimantes**.
2. Cliquez sur le **+** en haut à droite.
3. Donnez un **Nom** à l'imprimante (ex. : Cuisine, Bar, Principale).
4. Choisissez le **Type d'imprimante** :
   - **Sunmi Cloud** : remplissez son **Numéro de série Sunmi**, écrit sur l'imprimante ;
   - **Sunmi Inner** : l'imprimante intégrée d'un terminal Sunmi. Choisissez la **Tablette qui porte l'imprimante** ;
   - **Réseau local : Sunmi** ou **Réseau local : ESC/POS (Epson et compatibles)** : remplissez son **Adresse IP**, par exemple 192.168.1.50.
5. Réglez la **Largeur du papier** : **57 ou 58 mm**, ou **80 mm**. Mesurez le rouleau en cas de doute.
6. Cliquez sur **Enregistrer**.

Pour une imprimante du réseau local, gardez toujours la même adresse IP : réglez-la dans votre box. L'appareil de caisse doit être sur le même réseau que l'imprimante.

Pour une imprimante **Sunmi Cloud**, saisissez une fois les identifiants Sunmi du lieu dans **LABOUTIK** → **Caisse & Restaurant** → **Paramètres de caisse**, bloc **Sunmi Cloud** : **Nouvel App ID** et **Nouvelle App Key**. Après l'enregistrement, **Identifiants enregistrés** est coché. Les valeurs ne s'affichent plus jamais.

### 4.4 Étape 3 – Tester (à ajouter à la fin du premier paragraphe)

Pour une imprimante du réseau local, le ticket passe par une caisse appairée. Le message donne son nom : elle doit être allumée, avec l'application ouverte.

### 4.5 Nouvelle section, après « Tester » : Imprimer les commandes en cuisine ou au bar

Pour un point de vente de type **Restaurant** :

1. Ouvrez la fiche de l'imprimante.
2. Dans **Commandes à préparer (mode restaurant)**, ajoutez une **Catégorie** et un **Point de vente**. Recommencez pour chaque catégorie.
3. Si besoin, changez **Copies des tickets de commande** (de 1 à 5).
4. Cliquez sur **Enregistrer**.

Une catégorie ne peut avoir qu'une imprimante par point de vente. Une catégorie sans imprimante ne part pas en préparation.

Chaque ticket porte un numéro de commande et le nom de la personne qui l'a prise. Le numéro repart à 1 chaque jour. Il ne change pas si vous réimprimez.

### 4.6 En cas de problème d'impression (à ajouter en tête de section)

Si un ticket ne sort pas, l'écran qui l'a demandé, appareil ou navigateur, affiche **Ticket non imprimé**, avec le nom de l'imprimante. Les autres écrans ne sont pas prévenus. L'alerte arrive après plusieurs essais.

À ajouter à la liste :

- pour une imprimante **Sunmi Inner** : vérifiez la **Tablette qui porte l'imprimante**. Elle doit être allumée, avec l'application ouverte ;
- pour une imprimante du réseau local : vérifiez l'**Adresse IP**, et que l'appareil est sur le même réseau ;
- si le message **Aucune imprimante configurée pour ce terminal** s'affiche : choisissez une **Imprimante** dans la fiche du terminal. Dans un navigateur, ce message est normal.

### 4.7 Captures à refaire

Liste des imprimantes, formulaire d'une imprimante (un par type utile), paramètres de caisse.

## 5. Corrections courtes pour les autres pages

- **`appairer-un-appareil`**, étape 1, ligne **Imprimante** : « Sur un terminal Sunmi, laissez vide : son imprimante intégrée se crée toute seule à l'appairage. Sur un autre appareil, choisissez une **Imprimante** si vous voulez des tickets (voir Imprimer un ticket). »
- **`prendre-des-commandes`** et **`ajouter-des-tables`**, en-tête : remplacer la phrase « Elle ne gère pas encore… » par « Dans la caisse actuelle, les tables se règlent avec un point de vente de type **Restaurant** : voir Créer un point de vente. »
- **`le-mode-kiosk-…`**, étape 1 : retirer « choisissez si besoin son **Imprimante** ».
