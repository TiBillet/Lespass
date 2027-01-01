# Controlvanne — Tireuse a biere connectee

Module Django integre dans le mono-repo Lespass. Transforme une tireuse a biere en point de vente cashless connecte : badge NFC, debit en temps reel, facturation via fedow_core, interface kiosk sur ecran, administration Unfold.

Projet open source — licence AGPLv3 — [Cooperative Code Commun](https://codecommun.coop) / [TiBillet](https://tibillet.org).

---

## Architecture dans Lespass

`controlvanne` est une **TENANT_APP**. Chaque lieu (tenant) a ses propres tireuses, futs, historiques et sessions.

Le module reutilise les modeles existants de Lespass :

| Concept | Modele Lespass | Ancien modele (supprime) |
|---------|---------------|--------------------------|
| Carte NFC | `QrcodeCashless.CarteCashless` | `controlvanne.Card` |
| Fut de boisson | `BaseBillet.Product` (categorie `FUT`) | `controlvanne.Fut` |
| Solde client | `fedow_core.Token` (wallet) | `Card.balance` |
| Point de vente | `laboutik.PointDeVente` (type `TIREUSE`) | — |
| Stock fut | `inventaire.Stock` + `MouvementStock` | `Fut.quantite_stock` |
| Transaction | `fedow_core.Transaction` + `BaseBillet.LigneArticle` | debit `Card.balance` |

### Modeles propres a controlvanne

| Modele | Role |
|--------|------|
| `TireuseBec` | Une tireuse physique : etat (en service / rincage / maintenance), fut actif, debitmetre (modele et facteur), demande d'etalonnage, POS, pairing Pi |
| `RfidSession` | Session de service (pose a depose de la carte NFC), avec son mode (client / offert / rincage / etalonnage) |
| `TireuseAPIKey` | Cle API dediee aux Raspberry Pi des tireuses |
| 2 proxy `RfidSession` | `HistoriqueTireuse`, `HistoriqueCarte` |

---

## Fichiers du module

```
controlvanne/
  models.py           Modeles (voir tableau ci-dessus)
  viewsets.py          TireuseViewSet (ping, authorize, event) + AuthKioskView + KioskBridgeThrottle
  permissions.py       HasTireuseAccess (cle API tireuse OU session admin)
  serializers.py       PingSerializer, AuthorizeSerializer, EventSerializer
  billing.py           Facturation : wallet check, Transaction, LigneArticle, Stock
  urls.py              Router DRF + path auth-kiosk
  consumers.py         PanelConsumer WebSocket (Django Channels)
  routing.py           Routes WebSocket (ws/rfid/<slug>/)
  signals.py           pre_save (init reservoir) + post_save (push WS)
  admin.py             Admin Unfold (staff_admin_site)
  controles_tireuse_views.py  Panneau de /controlvanne/kiosk/ : etat et etalonnage (HTMX)
  etat_ecran.py        Etat affiche a l'ecran (selecteur, etalonnage), lu en base
  ws_payloads.py       TypedDict du payload WebSocket

  templates/
    controlvanne/base_tireuse.html     Base des ecrans kiosk (sans Bootstrap)
    controlvanne/kiosk_list.html       Kiosk : toutes les tireuses (vignettes, WS)
    controlvanne/kiosk_detail.html     Kiosk : une tireuse (+ simulateur si DEMO=1)
    controlvanne/partial/tireuse_ecran.html     Ecran d'une tireuse (conteneur des etapes)
    controlvanne/partial/etapes/*.html          Etapes : veille, service, fin, refus, rincage, maintenance, etalonnage, retirer
    controlvanne/partial/panneau_gerant.html    Panneau de controle d'une tireuse (admin du lieu)
    controlvanne/partial/tireuse_vignette.html  Vignette d'une tireuse (liste)
    controlvanne/partial/biere_pastilles.html   Pastilles de la biere (CaracteristiqueDuFut)
    controlvanne/partial/tireuse_pied.html      Mention legale + signature
    admin/date_range_filter.html    Filtre plage de dates admin

  static/controlvanne/
    css/bootstrap.min.css           Bootstrap 5.3 (local, page de calibration)
    js/bootstrap.bundle.min.js      Bootstrap 5.3 JS
    css/tireuse.css                 Style des ecrans kiosk (maquette sans contact)
    fonts/                          Luciole, Unbounded, Sonder Sans (locales, Pi hors-ligne)
    js/ecran_tireuse.js             JS du kiosk (WS + reconnexion auto, pose data-etat)
    js/simu_pi.js                   Simulateur Pi (panneau debug DEMO=1)

  Pi/                               Code embarque Raspberry Pi (chantier separe)
```

---

## API du Raspberry Pi

Tous les endpoints sont proteges par `HasTireuseAccess` : cle API `TireuseAPIKey` dans le header `Authorization: Api-Key <key>`, ou session admin tenant.

### Endpoints

| Methode | URL | Description |
|---------|-----|-------------|
| POST | `/controlvanne/api/tireuse/ping/` | Test de connectivite + config tireuse |
| POST | `/controlvanne/api/tireuse/authorize/` | Badge NFC → verification solde → autorisation |
| POST | `/controlvanne/api/tireuse/event/` | Evenement temps reel (pour_start, pour_update, pour_end, card_removed) |
| POST | `/controlvanne/auth-kiosk/` | Token API → cookie session Django (pour Chromium kiosk) |

### Flow de service (tirage de biere)

```
1. Pi: POST /authorize { tireuse_uuid, uid }
   Django: CarteCashless → wallet → WalletService.obtenir_solde()
           → calcule volume_max = solde / prix_litre
   Reponse: { authorized, allowed_ml, solde_centimes }

2. Pi: ouvre la vanne, le client se sert

3. Pi: POST /event { tireuse_uuid, uid, event_type: "pour_update", volume_ml }
   Django: met a jour RfidSession.volume_delta_ml (pas de facturation)

4. Pi: POST /event { tireuse_uuid, uid, event_type: "pour_end", volume_ml }
   Django: TransactionService.creer_vente() → debit wallet client
           LigneArticle + MouvementStock
   Reponse: { montant_centimes, transaction_id }
```

### Appairage du Pi

Le Raspberry Pi s'appaire par le systeme `discovery`, **exactement comme une caisse ou une
borne**. Les trois roles suivent le meme chemin ; seule la classe de la cle change.

**LA TIREUSE ET SON PI SONT DEUX CHOSES DIFFERENTES.** La tireuse est l'objet METIER : elle
porte le fut, le debitmetre, le prix, et tout l'historique des services. Le `Terminal` est le
MATERIEL : il est jetable. C'est le terminal qu'on appaire, pas la tireuse.

1. L'admin cree une `TireuseBec` dans Unfold.
2. Son signal `post_save` fabrique aussitot :
   - son **point de vente** (type TIREUSE) ;
   - son **`Terminal`** (role TI) — le Raspberry Pi qui la pilotera ;
   - le **code PIN a 6 chiffres** de ce terminal (un `PairingDevice`, dans le schema public).

   Le `PairingDevice` porte `cible_uuid` = l'identifiant du **Terminal** a remplir. Ce n'est
   **pas** une cle etrangere — `PairingDevice` vit dans le schema `public`, `Terminal` dans
   celui du lieu, et PostgreSQL ne saurait pas quelle table viser.
3. Le code PIN se lit **en ouvrant la tireuse** dans l'admin (pas dans la liste : il ne sert
   qu'au moment ou l'on installe le Pi).
4. **Le code PIN expire au bout d'une heure.** Passe ce delai : Admin → **Terminaux** →
   cocher → action « Generer un nouveau code PIN ».
5. Le Pi envoie le PIN via `POST /api/discovery/claim/` — **sur le domaine public**
   (`https://tibillet.org/...`), pas sur celui du lieu : l'appareil ne connait pas encore son
   lieu, c'est le serveur qui le lui apprend.
6. **Le claim ne cree pas le terminal — il le REMPLIT.** Dans le schema du lieu, il pose :
   - un **`TermUser`** — le compte de l'appareil ;
   - une **`TireuseAPIKey`** liee a ce compte (et non une `LaBoutikAPIKey` : les permissions de
     controlvanne s'appuient sur une classe de cle distincte) ;
   - puis `Terminal.term_user`, ce qui fait passer le terminal a l'etat « appaire ».
7. Le `PairingDevice` est alors **consomme** : son code PIN et sa cible sont vides.
8. Reponse : `{ server_url, api_key, tireuse_uuid, device_name }`
9. Le Pi stocke le token et l'UUID dans son `.env`.

**Le Pi crame ?** Admin → **Terminaux** → cocher → « **Generer un nouveau code PIN** ». L'ancien
appareil est coupe (compte **et** cle), le terminal repasse en attente avec un nouveau code, et
**la tireuse garde toute sa configuration et son historique**. On tape le code sur le Pi neuf.

**Revoquer une tireuse** : Admin → **Terminaux** → cocher → action « Revoquer le terminal ».
Elle coupe les **deux** acces — le compte (`is_active`) et la cle (`revoked`). Revoquer le
compte seul ne suffirait pas : la cle est stockee sur le Pi, il suffirait de reactiver le
compte pour qu'il se reconnecte.

---

## Tuto : brancher une tireuse pas a pas

### Prerequis

- Le module tireuse est active sur le tenant (Dashboard → carte "Connected taps" → switch ON)
- Un asset TLF (monnaie locale) est actif sur le tenant
- Le materiel est pret et cablé (Pi, lecteur RFID, electrovanne, debitmetre)

### Etape 1 : creer un article pour tireuse connectee

**Admin → Caisse & Restaurant → Articles pour tireuses connectées → Ajouter**

(Si le module de caisse est eteint, la page est dans le module Tireuses.)

(La categorie FUT n'est pas selectionnable depuis le formulaire produit generique :
passer obligatoirement par cette page, proxy `FutProduct`.)

| Champ | Valeur |
|-------|--------|
| Nom | `Blonde Pression` (nom affiche sur le kiosk) |
| Catégorie de produit | obligatoire, par exemple `Tireuse` (a creer avant) |
| Description longue | Brasseur, type, degre — affiches dans l'admin |

Puis ajouter un **Price** sur ce produit :

| Champ | Valeur |
|-------|--------|
| Nom | `Litre` |
| Prix | `5.00` (prix au litre en EUR) |
| Vente au poids/volume | **cocher** (obligatoire pour la tireuse) |

### Etape 2 : creer la tireuse

**Admin → Tireuses → Taps → Ajouter**

| Champ | Valeur |
|-------|--------|
| Nom tireuse (Tap name) | `Biere` (affiche sur le kiosk) |
| Article branché (Active item) | `Blonde Pression` (l'article cree a l'etape 1) |
| Debitmetre (Flow meter) | `YF-S201` (le modele du capteur de cette tireuse) |
| Facteur de calibration (Calibration factor) | `6.5` par defaut, a affiner avec la calibration (chaque capteur a son propre ecart) |
| En service | cocher |
| Reservoir illimite (Unlimited reservoir) | cocher (aucun suivi de volume) — ou decocher pour suivre le niveau du reservoir (`reservoir_ml`, rempli a l'activation) |

A la sauvegarde, un code PIN d'appairage et un `PointDeVente` de type TIREUSE sont crees automatiquement par signal.

### Etape 3 : installer le Pi

**Admin → Tireuses** — **ouvrir** la tireuse et noter son code PIN (il est dans la fiche, pas dans la liste : il ne sert qu'au moment ou l'on installe le Pi).

> ⚠️ **Le code PIN expire au bout d'une heure.** Si la colonne affiche « Code PIN expire »,
> le regenerer avant de lancer le script (action « Regenerer le code PIN »). Une fois la
> tireuse appairee, la colonne affiche « Appairee : \<nom du terminal\> ».

Puis sur le Raspberry Pi en SSH, lancer le script d'installation avec ce PIN :

```bash
wget https://raw.githubusercontent.com/TiBillet/Lespass/main/controlvanne/Pi/install_pi.sh \
  && chmod +x install_pi.sh && ./install_pi.sh
```

Le script demande l'URL publique TiBillet, le PIN et le type de lecteur RFID. Il appaire le Pi, configure les services systemd et redemarre. Une fois termine, l'ecran du Pi affiche le kiosk de la tireuse.

### Apres l'installation (optionnel)

#### La carte gerant

Pas de carte a part : la carte gerant est la carte d'un **responsable de caisse en
« Mode gerant »** (Admin → Caisse → Responsables de caisse, case « Mode gerant »).
Ce que fait la carte posee depend de l'etat de la tireuse (ci-dessous).

#### Etat de la tireuse : en service, rincage, maintenance

**Admin → Tireuses → Ecran des tireuses** (`/controlvanne/kiosk/`), ou le bouton
au-dessus de la liste des tireuses. Sous chaque tireuse, trois boutons :

| Etat | Carte client | Carte gerant | Ecran du Pi |
|---|---|---|---|
| En service | Service payant | Offert : vanne ouverte sans plafond, fut et stock decrementes, vente entierement offerte | Ecran normal |
| Rincage | Refusee | Vanne ouverte sans plafond, rien n'est compte | « Rincage » |
| Maintenance | Refusee | Refusee | « Tireuse en maintenance » |

Le changement vaut au badge suivant : une tiree en cours finit avec son mode.
Le meme reglage existe dans la liste des tireuses de l'admin (colonne « Etat »).

**Vanne ouverte sans debit pendant 5 minutes** : le Pi la ferme (elle chauffe),
l'ecran demande de retirer la carte. Vaut pour tous les services.

#### Etalonner le debitmetre (une tiree)

Sur `/controlvanne/kiosk/`, tireuse en service :

1. Cliquez 25, 33 ou 50 cl. L'ecran du Pi affiche « Posez votre carte gerant ».
2. Posez la carte gerant sur un verre doseur : le Pi sert la dose et coupe.
3. Retirez la carte. Le panneau affiche « Le Pi a mesure X cl ».
4. Lisez le verre, reglez « − volume + » et validez.

Le facteur est corrige tout de suite : `nouveau = facteur × volume mesure par le Pi /
volume lu`. Il part au Pi au badge suivant. La biere servie est decomptee du fut et
enregistree comme une vente offerte (motif « etalonnage »). Une demande non servie
expire apres 15 minutes. Pendant une demande, les cartes client sont refusees.

Les ventes apparaissent dans les historiques admin et dans la cloture de caisse.

---

## Kiosk (ecran du Pi)

L'ecran du Pi affiche le template `kiosk_detail.html` (une tireuse) ou `kiosk_list.html` (toutes).
L'ecran n'est pas tactile. Il enchaine des etapes (`partial/etapes/`) :
- veille : fiche de la biere (nom, pastilles, description, etiquette, prix) + « Presentez votre carte »
- service / tirage : prenom du client, solde, « soit N verres », mode d'emploi, verre qui se remplit
- fin : bilan (volume, prix, solde restant), retour en veille apres 6 s
- refus : message du serveur, affiche tant que la carte est posee
- rincage : tireuse en rincage (au repos, ou volume rince pendant le passage de la carte gerant)
- maintenance : tireuse verrouillee, toutes les cartes refusees
- etalonnage : attente de la carte gerant, dose qui coule, puis « Le Pi a mesure X cl »
- retirer : vanne fermee apres 5 min sans debit, « Retirez la carte »

Sur `/controlvanne/kiosk/`, l'admin du lieu a sous chaque tireuse un panneau HTMX
(`partial/panneau_gerant.html`) : etat et etalonnage. L'ecran, lui, reste pilote par
les messages JSON du WebSocket.

Le kiosk se connecte via WebSocket (`ws/rfid/<uuid>/`) et recoit les mises a jour en push.

Le JS (`controlvanne/static/controlvanne/js/ecran_tireuse.js`) pose seulement l'attribut
`data-etat` et quelques textes ; c'est `tireuse.css` qui montre la bonne etape.
Les polices sont locales (le Pi peut etre hors-ligne).

### Auth kiosk

Le Pi appelle `POST /controlvanne/auth-kiosk/` (cle API dans le header) et recoit un token a usage unique. Ce token est passe en parametre URL (`?kiosk_token=<token>`) au demarrage de Chromium. Django valide le token, ouvre une session, et redirige vers le kiosk authentifie.

**Protections de sécurité** :
- Throttle anti-brute-force : 10 requêtes/min par IP (classe `KioskBridgeThrottle`)
- Session 12h (`request.session.set_expiry`) — aligné avec `LaBoutikAuthBridgeView`
- `next_url` échappé avec `iri_to_uri` + `escape` pour parer le XSS reflectif
- Token UUID stocké en cache 5 min — nécessite un cache partagé (Redis) en multi-worker

---

## Installation du Raspberry Pi

### Prerequis

- Un Raspberry Pi (teste sur 3B+, tout modele avec GPIO)
- Le materiel connecte (lecteur RFID, debitmetre, electrovanne, ecran) — voir section cablage ci-dessous
- Une tireuse deja creee dans l'admin Django (etapes 1-4 du tuto ci-dessus)

### Flasher la carte SD avec Raspberry Pi Imager

Telecharger [Raspberry Pi Imager](https://www.raspberrypi.com/software/) puis :

1. **Choose Device** : votre modele de Pi (ex : Raspberry Pi 3)
2. **Choose OS** : `Raspberry Pi OS (other)` → **Raspberry Pi OS Lite (Legacy, 32-bit)**
   (pas de bureau — le kiosk Chromium est installe par le script)
3. **Choose Storage** : la carte SD
4. Cliquer **Suivant** → **Modifier les reglages** (la roue dentee) :
   - Nom d'utilisateur : **`sysop`** (obligatoire — les scripts et services systemd
     utilisent ce nom) + un mot de passe
   - Wi-Fi : SSID + mot de passe si pas de cable Ethernet
   - Onglet **Services** : activer **SSH**, de preference avec une cle publique
     (sinon par mot de passe)
5. Ecrire l'image, inserer la carte dans le Pi, brancher, attendre le demarrage
6. Trouver l'IP du Pi (box internet, ou `ping raspberrypi.local`) puis :
   `ssh sysop@<ip-du-pi>`

### Lancer l'installation

Connectez-vous en SSH au Pi puis executez :

```bash
wget https://raw.githubusercontent.com/TiBillet/Lespass/main/controlvanne/Pi/install_pi.sh \
  && chmod +x install_pi.sh && ./install_pi.sh
```

Le script est interactif. Il demande :

1. **URL publique TiBillet** — ex: `https://tibillet.mondomaine.tld` (le domaine racine, pas le sous-domaine tenant)
2. **PIN 6 chiffres** — visible dans Admin → Tireuses → Taps, colonne "PIN code"
3. **Type de lecteur RFID** — RC522 (SPI, defaut), VMA405 (serie USB), ou ACR122U (USB PC/SC)

Le script appelle automatiquement `/api/discovery/claim/` avec le PIN et recoit :
- `server_url` (URL du tenant)
- `api_key` (TireuseAPIKey unique)
- `tireuse_uuid` (UUID de la tireuse)

### Ce que le script fait automatiquement

- Mise a jour systeme + installation des dependances (pigpio, chromium, python3-venv)
- Clonage du depot + creation de l'environnement virtuel Python
- Generation du fichier `.env` avec les valeurs recues de discovery
  (certificat TLS du serveur verifie : la reponse contient la cle d'API ; en dev avec un
  certificat auto-signe, lancer `INSECURE=1 bash install_pi.sh`)
- Configuration du kiosk Chromium (Openbox + plein ecran sur `{server_url}/controlvanne/kiosk/{tireuse_uuid}/`)
- Activation des services systemd :
  - `pigpiod` — daemon GPIO
  - `tibeer.service` — boucle principale (RFID + vanne + debitmetre + API)
  - `kiosk.service` — Chromium plein ecran

### Le fichier .env genere

```env
# Adresse du TENANT (le lieu) — API + kiosk au quotidien
SERVER_URL=https://lespass.mondomaine.tld
# Adresse RACINE du serveur — uniquement pour (re)appairer (make claim)
CLAIM_SERVER_URL=https://mondomaine.tld
API_KEY=xxxxxxx.yyyyyyy
TIREUSE_UUID=abc123-def456-...
RFID_TYPE=RC522
GPIO_VANNE=18
GPIO_FLOW_SENSOR=17
FLOW_CALIBRATION_FACTOR=6.5
SYSTEMD_NOTIFY=True
```

`FLOW_CALIBRATION_FACTOR` ne sert qu'avant le premier contact avec le serveur. Ensuite, le Pi prend le facteur de la fiche de la tireuse (au demarrage et a chaque badge) : c'est la qu'il se regle, avec l'etalonnage de `/controlvanne/kiosk/`.

**Changer l'adresse du serveur ou du tenant** : editer ces deux lignes dans le
`.env` puis `sudo systemctl restart tibeer kiosk`. Le Makefile reprend aussi
ses valeurs par defaut (`CLAIM_SERVER_URL`, `RFID_TYPE`) depuis ce fichier : un `make claim PIN=<code>` sans argument
`SERVER=` re-appaire sur la meme adresse.

**Qui ecrit le `.env` ?** Seulement `make claim` (appele aussi par `make all` et
`install_pi.sh`). `make update`, `make install`, `make deploy` et le `git pull` n'y
touchent jamais. Au re-appairage, le `.env` est **garde** : `make claim` en fait une copie
datee (`.env.bak-AAAAMMJJ-HHMMSS`, `chmod 600`), puis ne remplace que `SERVER_URL`,
`CLAIM_SERVER_URL`, `API_KEY`, `TIREUSE_UUID` et `RFID_TYPE`. Les reglages faits a la main
(`VALVE_ACTIVE_HIGH`, GPIO, `SSL_VERIFY`…) restent.

### Commandes utiles sur le Pi

```bash
# Voir les logs en temps reel
sudo journalctl -u tibeer -f

# Redemarrer les services
sudo systemctl restart tibeer.service kiosk.service

# Arreter les services
sudo systemctl stop tibeer.service kiosk.service

# Editer la configuration
nano /home/sysop/tibeer/controlvanne/Pi/.env

# Re-appairer (nouveau PIN visible dans Admin → Tireuses → Taps)
# SERVER est optionnel : repris du .env (CLAIM_SERVER_URL) s'il existe
cd /home/sysop/tibeer/controlvanne/Pi
make claim PIN=<code> [SERVER=https://votre-domaine.tld]

# Mettre a jour le code Python (git pull + pip install + redemarrage de tibeer)
make update

# Apres une mise a jour qui touche config/ (services, xinitrc, policy Chromium...)
make deploy && sudo reboot
```

### Mise a jour du Pi

- **Automatique :** `tibeer.service` lance `git-update.sh` (un `git pull`) avant chaque
  demarrage : au boot, et apres chaque plantage (`Restart=always`). En cas d'echec (pas de
  reseau), le service demarre avec l'ancien code. La branche suivie est celle du clone.
- **A la main :** `make update` = `git pull` + `pip install -r requirements.txt` + redemarrage.
- **Ce que le `git pull` ne met PAS a jour :**
  - les dependances Python : une nouvelle ligne dans `requirements.txt` demande `make update`,
    sinon `main.py` plante en boucle ;
  - les fichiers **copies** par `make deploy` : `tibeer.service`, `kiosk.service`,
    `xinitrc.bash` (→ `~/.xinitrc`), la policy Chromium, `dpms.conf`, `xwrapper.conf`,
    l'override `pigpiod`, `config.txt`. Il faut `make deploy` puis `sudo reboot`, sur chaque Pi ;
  - le `.env`, jamais touche.
- **L'ecran** (HTML/JS/CSS du kiosk) vient du serveur : il change au deploiement du serveur.
  Chromium ne recharge la page qu'a son redemarrage, ou quand le fut change dans l'admin.

Detail : `Pi/README.md`, section « Mise à jour du code ».

### Demarrage automatique

Au demarrage du Pi, la sequence est :
1. `pigpiod` demarre (GPIO)
2. `tibeer.service` demarre :
   - `git pull` du code (`git-update.sh`, voir ci-dessus)
   - Ping serveur (verif connectivite + calibration)
   - Auth kiosk (token usage unique → `?kiosk_token=` dans URL Chromium → cookie session pose par Django)
   - Lance Chromium kiosk en arriere-plan
   - Boucle controleur (RFID + vanne + API)
3. `kiosk.service` demarre (X11 + Chromium plein ecran). Chromium affiche d'abord, 10 s,
   une **page d'etat** : mise a jour du code, serveur, ecran, IP locale, IP publique.
   Puis il ouvre la tireuse. Detail et lecture du diagnostic : `Pi/README.md`,
   section « Page d'état au démarrage ».

Si le serveur est injoignable au demarrage, le Pi continue — le kiosk affichera une page d'erreur et le controleur retentera les appels API.

---

## Materiel requis (Pi)

| Composant | Detail |
|---|---|
| Raspberry Pi | Teste sur Pi 3B+ (tout modele avec GPIO) |
| Lecteur RFID | Module RC522 (SPI) |
| Debitmetre | Capteur a effet Hall (ex : YF-S201, FS300A) |
| Electrovanne | 12V ou 24V pilotee via relais |
| Relais | Isolation circuit de puissance |
| Ecran | HDMI ou tactile |

### Cablage GPIO (BCM, valeurs par defaut)

| Composant | Pin BCM | Role |
|---|:---:|---|
| Electrovanne | GPIO 18 | Commande du relais |
| Debitmetre | GPIO 17 | Entree impulsions (IO17 sur la carte Freenove, broche physique 11) |
| RFID SDA | GPIO 8 (CE0) | SPI Chip Select |
| RFID SCK | GPIO 11 | SPI Clock |
| RFID MOSI | GPIO 10 | SPI MOSI |
| RFID MISO | GPIO 9 | SPI MISO |
| RFID RST | GPIO 25 | Reset RC522 |

---

## Documentation technique — comment ca fonctionne

### Vue d'ensemble

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         SERVEUR DJANGO (Lespass)                        │
│                                                                         │
│  ┌──────────────┐   ┌──────────────┐   ┌──────────────┐                │
│  │  TireuseViewSet  │   │  billing.py  │   │  fedow_core  │                │
│  │  (DRF API)    │──▶│  facturation │──▶│  WalletService │                │
│  │  ping         │   │              │   │  TransactionSvc│                │
│  │  authorize    │   └──────────────┘   └──────────────┘                │
│  │  event        │          │                   │                       │
│  └──────┬───────┘          │                   ▼                       │
│         │            ┌─────▼──────┐    ┌──────────────┐                │
│         │            │LigneArticle│    │    Token      │                │
│         │            │(comptable) │    │  (solde wallet)│                │
│         │            └────────────┘    └──────────────┘                │
│         │                                                               │
│  ┌──────▼───────┐   ┌──────────────┐                                   │
│  │   signals.py  │──▶│  WebSocket   │──────────────────────┐           │
│  │  (post_save)  │   │  Channels    │                      │           │
│  └──────────────┘   └──────────────┘                      │           │
│         │                                                  │           │
│  ┌──────▼───────┐                                         │           │
│  │  kiosk_view   │ GET /kiosk/<uuid>/                      │           │
│  │  (template)   │────────────────────────────┐           │           │
│  └──────────────┘                             │           │           │
└───────────────────────────────────────────────┼───────────┼───────────┘
                                                │           │
                          HTTPS / API           │    WSS    │
                                                │           │
┌───────────────────────────────────────────────┼───────────┼───────────┐
│                      RASPBERRY PI             │           │           │
│                                               │           │           │
│  ┌──────────────┐                    ┌────────▼───────────▼──────┐   │
│  │  main.py      │                    │      Chromium kiosk       │   │
│  │  (orchestrateur)                   │  kiosk_detail.html        │   │
│  └──────┬───────┘                    │  ← WebSocket push         │   │
│         │                            │  jauges SVG + prix + solde│   │
│  ┌──────▼───────┐                    └──────────────────────────┘   │
│  │ TibeerController                                                  │
│  │ (boucle 100ms)│                                                   │
│  │               │                                                   │
│  │  ┌─────────┐  │  ┌─────────────┐  ┌──────────────┐              │
│  │  │  RFID   │──┼──│ BackendClient│  │   Valve      │              │
│  │  │ Reader  │  │  │ (HTTP POST) │  │  (GPIO 18)   │              │
│  │  └─────────┘  │  └─────────────┘  └──────────────┘              │
│  │  ┌─────────┐  │                                                   │
│  │  │FlowMeter│  │                                                   │
│  │  │(GPIO 17)│  │                                                   │
│  │  └─────────┘  │                                                   │
│  └──────────────┘                                                    │
└──────────────────────────────────────────────────────────────────────┘
```

### Algorithme principal (boucle du Pi)

```
DEMARRAGE
│
├── Init hardware (RFID, vanne, debitmetre)
├── Ping serveur → recupere config tireuse (nom, prix, calibration)
├── Auth kiosk → obtient cookie session
├── Lance Chromium kiosk (plein ecran, pointe sur le serveur Django)
│
▼
BOUCLE (un tour toutes les ~0,16 a 0,22 s)
│   Les evenements « Envoyer event … » ci-dessous sont DEPOSES dans
│   l'envoyeur (network/envoyeur_d_evenements.py), qui les envoie au serveur
│   depuis son propre fil, dans l'ordre. La boucle ne les attend jamais :
│   un reseau lent ne retarde ni la lecture de la carte ni la vanne.
│   Seul authorize est attendu (vanne fermee), apres que l'envoyeur a vide
│   sa file. Voir TECH_DOC/SESSIONS/CONTROLVANNE/CHANTIER-08-…
│
├── Lire RFID → uid (ou None)
├── Mettre a jour debitmetre (compteur impulsions)
│
├── SI nouvelle carte detectee :
│   │
│   ├── POST /authorize { tireuse_uuid, uid }
│   │   Django repond :
│   │   ├── authorized: true → session_id, allowed_ml, solde_centimes
│   │   └── authorized: false → message (solde insuffisant, carte inconnue...)
│   │
│   ├── SI autorise :
│   │   ├── Relire la carte : absente ou autre carte → ne PAS ouvrir,
│   │   │   redemander authorize a la prochaine lecture
│   │   ├── Ouvrir la vanne (GPIO)
│   │   ├── Stocker allowed_ml (volume max autorise)
│   │   ├── Envoyer event "pour_start"
│   │   └── → passer en mode SERVICE
│   │
│   └── SI refuse :
│       └── Log + rien (le kiosk affiche le refus via WebSocket)
│
├── SI en mode SERVICE (meme carte, toutes les 1s) :
│   │
│   ├── Calculer volume_servi = debitmetre.volume - volume_au_debut_session
│   │
│   ├── SI volume_servi >= allowed_ml :
│   │   ├── FERMER LA VANNE (volume max atteint)
│   │   ├── Envoyer event "pour_end" { volume_ml }
│   │   │   Django repond : montant_centimes, transaction_id
│   │   │   (Transaction creee, wallet debite, LigneArticle creee)
│   │   └── → sortir du mode SERVICE
│   │
│   └── SINON :
│       └── Envoyer event "pour_update" { volume_ml }
│           (Django met a jour la session, pousse WebSocket → kiosk affiche volume)
│
├── SI carte retiree (3 tours de suite sans lecture, ~0,6 s,
│   NOMBRE_DE_TOURS_SANS_CARTE_AVANT_RETRAIT) :
│   │
│   ├── SI en mode SERVICE :
│   │   ├── FERMER LA VANNE
│   │   ├── Envoyer event "pour_end" { volume_final }
│   │   │   Django facture le volume reel servi
│   │   └── → sortir du mode SERVICE
│   │
│   ├── Envoyer event "card_removed"
│   │   (Django pousse popup "Bonne degustation" sur le kiosk via WebSocket)
│   │
│   └── → retour en ATTENTE
│
└── REPETER
```

### Circuit de facturation (cote Django)

```
authorize :
  CarteCashless (tag_id=uid)
  → Wallet (via carte.user.wallet ou carte.wallet_ephemere)
  → Asset TLF du tenant (monnaie locale)
  → WalletService.obtenir_solde(wallet, asset) → solde en centimes
  → allowed_ml = (solde / prix_litre) * 1000
  → min(allowed_ml, reservoir_disponible)
  → Creer RfidSession(authorized=True, allowed_ml_session)

pour_end :
  → montant_centimes = volume_ml * prix_litre / 1000 * 100
  → TransactionService.creer_vente(wallet_client → wallet_lieu, montant)
     (atomic : debit Token client + credit Token lieu + insert Transaction)
  → ProductSold + PriceSold (snapshots) + LigneArticle (comptable)
  → StockService.decrementer_pour_vente() si Stock existe
  → Session.ligne_article = ligne creee
  → La vente apparait dans la cloture de caisse comme n'importe quelle vente NFC
```

### Flux WebSocket (temps reel)

```
Django                          Kiosk (Chromium)
  │                                  │
  │  signal post_save TireuseBec     │
  ├─────────────────────────────────▶│  Mise a jour jauge fut
  │                                  │
  │  authorize → session creee       │
  ├─────────────────────────────────▶│  Badge vert + solde
  │                                  │
  │  pour_update (chaque seconde)    │
  ├─────────────────────────────────▶│  Volume servi en temps reel
  │                                  │
  │  pour_end → session fermee       │
  ├─────────────────────────────────▶│  Popup "Bonne degustation"
  │                                  │
  │  card_removed                    │
  ├─────────────────────────────────▶│  Retour ecran d'attente
  │                                  │
```

Le kiosk se connecte via `ws://<serveur>/ws/rfid/<uuid-tireuse>/`.
Le consumer `PanelConsumer` (Django Channels) dispatch les messages vers le groupe de la tireuse.
Les signaux Django (`signals.py`) poussent les mises a jour apres chaque modification de TireuseBec.

### Appairage (premiere installation)

```
Admin Unfold                    make claim (Pi, via SSH)
  │                                  │
  │  1. Creer TireuseBec             │
  │     → PairingDevice auto-cree    │
  │     → PIN 6 chiffres genere      │
  │                                  │
  │                                  │  2. make claim PIN=<code> SERVER=<url>
  │                                  │
  │                     POST /api/discovery/claim/ { pin_code }
  │◀─────────────────────────────────┤
  │                                  │
  │  Discovery detecte la tireuse    │
  │  liee au PairingDevice           │
  │  → Cree TireuseAPIKey            │
  │  → Retourne server_url,          │
  │    api_key, tireuse_uuid         │
  │─────────────────────────────────▶│
  │                                  │
  │                                  │  3. Genere .env
  │                                  │  4. Configure services systemd
  │                                  │  5. Redemarre tibeer
  │                                  │
  │  PIN consomme (usage unique)     │
```

### Principes techniques detailles

#### Lecture RFID — `hardware/rfid_reader.py`

Le lecteur NFC lit l'identifiant unique (UID, 4 octets) de la carte sans contact posee sur la tireuse. Trois types de lecteurs sont supportes, tous derriere la meme interface `read_uid() → str | None` :

- **RC522** (SPI) — le plus courant. Communique via le bus SPI du Pi (`/dev/spidev0.0`). La lecture est un cycle requete (`MFRC522_Request`) + anticollision (`MFRC522_Anticoll`). Le 5e octet (checksum XOR) est retire, on ne garde que les 4 octets de l'UID convertis en hex majuscule (ex: `"741ECC2A"`). Bibliotheque : `mfrc522-python`.

- **VMA405** (serie USB) — lecteur autonome connecte en USB. Envoie l'UID en texte sur le port serie (`/dev/ttyUSB0`, 9600 bauds). Lecture via `pyserial`, non bloquante.

- **ACR122U** (USB PC/SC) — lecteur de bureau. Utilise le protocole PC/SC via `pyscard`. Commande APDU standard `FF CA 00 00 00` (GET UID ISO 14443). Necessite le daemon `pcscd` actif.

La boucle principale appelle `read_uid()` toutes les 100ms. Si une carte est presente, la methode retourne son UID hex. Sinon, `None`. La detection de presence/absence se fait par comparaison avec l'UID precedent + un compteur de tours sans lecture (`NOMBRE_DE_TOURS_SANS_CARTE_AVANT_RETRAIT`, 3 par defaut, environ 0,6 s). Le RC522 lit une carte posee a chaque tour grace a la double lecture : sans elle, il la rate une fois sur deux (mesure du 2026-12-08). Le compteur ne bouge pas pendant un appel reseau : un appel lent ne ferme jamais la vanne. Apres un `authorize` accepte, la carte est relue avant d'ouvrir la vanne.

#### Debitmetre — `hardware/flow_meter.py`

Le debitmetre est un capteur a effet Hall qui genere des impulsions electriques proportionnelles au debit de liquide. Chaque rotation de la turbine interne produit un signal carre sur le GPIO.

**Principe physique :**
```
1 litre = facteur_calibration × 60 impulsions
```
Exemple avec un YF-S201 (facteur 6.5) : 1 litre = 6.5 × 60 = 390 impulsions.

**Comptage des impulsions** : on utilise `pigpio` (pas `RPi.GPIO`) car il offre des callbacks par interruption materielle (`FALLING_EDGE`) avec une precision a la microseconde. Chaque front descendant incremente un compteur atomique (`flow_count`).

**Calcul du debit** (methode `update()`, appelee toutes les ~100ms) :
```
frequence_hz = nombre_impulsions / delta_temps_secondes
debit_litres_par_minute = (frequence_hz / facteur_calibration) * 60
volume_ajoute_ml = (debit_litres_par_minute / 60) * delta_temps * 1000
```

**Calcul du volume total** (methode `volume_l()`) :
```
volume_litres = total_impulsions / (facteur_calibration * 60)
```

Le facteur de calibration vient du serveur Django : il est recu au demarrage (reponse `ping`), puis a chaque badge (reponse `authorize`). Une calibration appliquee dans l'admin compte donc des le badge suivant. La page de calibration admin permet d'affiner ce facteur en comparant le volume mesure par Django avec le volume reel verse dans un verre gradue.

#### Electrovanne — `hardware/valve.py`

L'electrovanne est une vanne pilotee electriquement qui ouvre ou ferme le passage du liquide. Elle est commandee via un etage de puissance (module relais, transistor...) connecte a un GPIO du Pi.

**Controle** : un seul GPIO, deux etats. Le niveau qui OUVRE depend du cablage, et
c'est `VALVE_ACTIVE_HIGH` (dans `.env`) qui le decrit :
- `VALVE_ACTIVE_HIGH=True` (actif-haut) : `write(pin, 1)` → vanne ouverte, `write(pin, 0)` → fermee
- `VALVE_ACTIVE_HIGH=False` (actif-bas, ex. module relais a entree inversee) : `write(pin, 0)` → ouverte, `write(pin, 1)` → fermee

Cette valeur n'est pas une preference : elle se **mesure** sur chaque Pi (service arrete,
vanne sans pression : `pigs w 18 1` puis `pigs w 18 0`, observer quel niveau ouvre).
Une valeur fausse **inverse** le comportement — la « fermeture de securite » du demarrage
ouvre alors la vanne. Un re-appairage (`make claim`) garde la valeur deja ecrite dans le
`.env`. Seul un **premier** appairage (pas de `.env`) pose la valeur par defaut (`False`) :
la mesurer apres l'installation. Voir `Pi/tireuses-FAQ.md`.

**Securite — ce que le code garantit** :
- vanne forcee fermee au demarrage (`close()` dans `__init__`) ;
- vanne refermee par `cleanup()` a tout arret normal du programme : fin de session,
  exception, Ctrl+C, et `systemctl stop` / reboot (SIGTERM est traite comme Ctrl+C).

**Securite — ce que le code ne garantit PAS** :
- **crash dur ou `kill -9`** : `pigpiod` conserve le dernier niveau ecrit sur le GPIO ;
  une vanne ouverte a cet instant le reste jusqu'a la relance du service ;
- **`VALVE_ACTIVE_HIGH` faux** : toutes les fermetures ci-dessus deviennent des ouvertures.

**Ce qui releve du materiel** : la vanne est normalement fermee (NC) — couper son
alimentation 24 V la ferme, quel que soit l'etat du Pi.
C'est le seul arret garanti « quoi qu'il arrive » ; un timeout de session ou un
watchdog materiel restent a ajouter pour couvrir le crash dur.

#### Gestion du wallet — `controlvanne/billing.py` + `fedow_core/services.py`

Le portefeuille (wallet) de chaque carte NFC est gere par le moteur `fedow_core` de Lespass. Chaque wallet contient des `Token` — des lignes de solde pour chaque type de monnaie (`Asset`).

**A l'authorize** (quand le client pose sa carte) :

1. **Trouver le wallet** : `CarteCashless` → `carte.user.wallet` (si utilisateur identifie) ou `carte.wallet_ephemere` (carte anonyme). Si aucun wallet n'existe, un wallet ephemere est cree automatiquement.

2. **Trouver l'asset TLF** : chaque tenant a un asset de type TLF (Token Local Fiduciaire, adosse a l'euro, 1 token = 1 centime). C'est la monnaie locale du lieu.

3. **Lire le solde** : `WalletService.obtenir_solde(wallet, asset_tlf)` retourne le solde en centimes (int). Pas de verrou a ce stade — c'est une lecture rapide.

4. **Calculer le volume autorise** : `solde_centimes / prix_centimes_par_litre * 1000` donne le nombre de ml que le client peut se servir. Ce volume est plafonne par le reservoir disponible de la tireuse.

**Au pour_end** (quand le service est termine) :

1. **Calculer le montant** : `volume_ml * prix_litre / 1000 * 100` → montant en centimes.

2. **Creer la transaction** : `TransactionService.creer_vente()` dans un bloc `transaction.atomic()`. Le Token du client est debite (`select_for_update()` pour eviter les race conditions), le Token du lieu est credite, et un enregistrement `Transaction` est insere.

3. **Creer la ligne comptable** : `LigneArticle` avec les snapshots produit/prix (`ProductSold`, `PriceSold`), le moyen de paiement (`LOCAL_EURO`), la carte, le wallet, le point de vente. Cette ligne est identique a celles creees par la caisse POS — elle apparait dans la cloture de caisse et les rapports de ventes.

4. **Decrementer le stock** : si le produit fut a un `Stock` inventaire, `StockService.decrementer_pour_vente()` retire le volume servi (en cl) du stock avec un `F()` expression atomique.

**Race condition** : si le solde change entre l'authorize et le pour_end (ex: le client utilise sa carte sur un autre terminal en meme temps), `WalletService.debiter()` leve `SoldeInsuffisant`. La biere est deja servie — le serveur log l'erreur mais ne bloque pas. C'est un risque accepte (la probabilite est faible et le montant est petit).

#### Authentification — `controlvanne/permissions.py`

Chaque Raspberry Pi a sa propre cle API (`TireuseAPIKey`), creee automatiquement lors de l'appairage via discovery. Cette cle est differente des cles `LaBoutikAPIKey` utilisees par les caisses — un Pi ne peut pas acceder aux endpoints de caisse, et inversement.

La permission `HasTireuseAccess` accepte deux chemins :
1. **Cle API** (header `Authorization: Api-Key xxx`) → le Raspberry Pi
2. **Session admin** (cookie `sessionid`) → un admin tenant connecte via navigateur (pour debug/tests)

Les cles sont tenant-isolees par `django-tenants` : une cle creee sur le tenant A n'existe pas dans le schema du tenant B.

#### WebSocket temps reel — `controlvanne/consumers.py` + `controlvanne/signals.py`

Le kiosk (Chromium sur le Pi) recoit les mises a jour en temps reel via WebSocket, sans polling.

**Cote serveur** : tous les envois passent par une seule fonction, `pousser_aux_kiosks` (`controlvanne/groupes_ws.py`) :
- `viewsets.py` (`_push_ws_kiosk`) : badge, versement, fin de service, refus ;
- `signals.py` : etat de la tireuse apres `post_save` (niveau du fut, activation), et `kiosk_reload` quand le fut change.

**Cote kiosk** : le JS (`ecran_tireuse.js`) ouvre une connexion WebSocket sur `wss://<serveur>/ws/rfid/<uuid>/` (ou `/ws/rfid/all/` pour la liste). A chaque message recu, il choisit l'etape a afficher (`data-etat`) et met a jour le volume servi, le solde et le verre.

**Groupes nommes PAR LIEU** (`controlvanne/groupes_ws.py`) — Redis est partage par tous les lieux, un groupe sans le lieu fuiterait d'un lieu a l'autre :
- `rfid_state.<uuid lieu>.<uuid tireuse>` — l'ecran du Pi d'une tireuse
- `rfid_state.<uuid lieu>.all` — la liste des tireuses du lieu

**Acces** (`controlvanne/acces.py`, `peut_voir_les_kiosks`) : meme regle pour la page et le WebSocket — session kiosk (`controlvanne_authenticated`, posee apres `AuthKioskView` / `?kiosk_token=`) ou admin du lieu. Sinon `PanelConsumer.connect()` refuse la connexion avant de l'accepter (handshake 403). Le slug doit etre `all` ou l'UUID d'une tireuse de ce lieu. Une session kiosk acceptee est re-enregistree a chaque connexion, pour prolonger sa duree de vie.

---

## Tests

```bash
# Tests pytest DB-only (36 tests, ~8s)
docker exec lespass_django poetry run pytest \
  tests/pytest/test_controlvanne_api.py \
  tests/pytest/test_controlvanne_billing.py \
  tests/pytest/test_controlvanne_models.py -v

# Tests d'appairage discovery (dont le flow tireuse TI)
docker exec lespass_django poetry run pytest \
  tests/pytest/test_discovery_claim_creates_termuser.py \
  tests/pytest/test_discovery_pin_pairing.py -v
```

Couverture :
- `test_controlvanne_api.py` (17 tests) : TireuseAPIKey, HasTireuseAccess, ping, authorize, event, auth-kiosk
- `test_controlvanne_billing.py` (7 tests) : calcul volume, facturation, Transaction, LigneArticle
- `test_controlvanne_models.py` (12 tests) : proprietes modeles, maintenance, events complementaires
- Tests E2E Playwright : non portes depuis lespass-main pour l'instant
  (`test_controlvanne_admin.py`, `test_controlvanne_kiosk.py`) — a porter dans un prochain lot
