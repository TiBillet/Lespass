# CHANTIER 07 — Lenteur de l'écran, lecteur NFC et coupure de la vanne

**Statut :** EN COURS (2026-12-08). Code des étapes 1, 2, 4 et 5 fait en dev, non commité. Reste :
étapes 3 et 6 sur le Pi (section 6), et les points ouverts (section 7).
**Suite de :** [CHANTIER-05](./CHANTIER-05-fiabilite-client-pi.md) (fiabilité du client Pi).
**Tireuse de test :** « Test shrub », lieu `le-shrubbery.tibillet.coop`, Pi nommé `pi4tireusetest`.
**C'est un Raspberry Pi 3 Model B Plus**, pas un Pi 4 (journal du noyau : `Machine model`), en 32 bits.

---

## 1. Point de départ

Test grandeur nature (prod coop, Pi 4) : « l'actualisation de l'écran est très très longue, voire
parfois n'arrive pas ». La connexion était annoncée filaire sur la box.

## 2. Ce qu'on a ajouté pour mesurer

Commits `b1425c0c` et `73b4042d` (2026-12-08), voir `CHANGELOG/2026-12-08-tireuse-mesure-latence.md`
et `CHANGELOG/2026-12-08-tireuse-adresses-du-pi.md`.

| Outil | Où | Ce qu'il donne |
|---|---|---|
| Journal du Pi | `Pi/network/backend_client.py` (`send_event`) | `Event pour_update : HTTP 200 en N ms`, ou le type d'erreur (`ReadTimeout`, `ConnectTimeout`) |
| Journal du serveur | `viewsets.py` (`_journaliser_la_duree_de_l_event`) | `Event pour_update tireuse=… traite en N ms (dont envoi WebSocket N ms)` |
| Sonde de latence | `Pi/tests/sonde_latence_ecran.py` | Temps entre l'envoi d'un événement et sa réception sur le WebSocket de l'écran. `card_removed` avec un faux UID : aucun effet en base |
| Mesure du lecteur NFC | `Pi/tests/mesure_lecteur_nfc.py` (lit comme le contrôleur ; mode `une` = ancienne lecture) | Lectures ratées et « trous » entre deux lectures, carte posée |
| Adresses du Pi | `TireuseBec.ip_locale`, `ip_publique`, `dernier_ping` | Fiche de la tireuse dans l'admin |
| Supervision du Pi | agent `stack-service` (Vector 0.62.0 armhf) | Journal systemd du Pi, dont `tibeer`, dans OpenObserve (flux `systeme`, `hote = pi4tireusetest`) |

Côté serveur, OpenObserve a déjà le journal d'accès de Traefik (`acces_web`, champ `duree_ms`) et les
sorties des conteneurs (`conteneurs`, lignes `[gunicorn]`, `[daphne]`).

## 3. Ce qu'on a mesuré

### 3.1 La chaîne Pi → serveur → écran est rapide

Tirage réel du 2026-12-08 à 15:18, en Wi-Fi :

| Étape | Mesure |
|---|---|
| Badge → écran « carte acceptée » | 0,86 s (`authorize`, avec la lecture du solde) |
| `pour_update` vu par le Pi | 157 à 196 ms (un à 408 ms) |
| Traitement serveur (« traite en ») | 87 à 117 ms, dont 17 à 29 ms d'envoi WebSocket |
| Réseau Pi ↔ serveur (aller-retour) | environ 60 à 80 ms |
| Réception par un client WebSocket posé sur le Pi | ~10 ms AVANT la réponse HTTP (le serveur pousse avant de répondre) |
| Messages perdus | 0 sur 17 |

Le 2026-12-07, pendant un vrai tirage, Traefik voyait les `event` en 110 à 150 ms. Le mainteneur
confirme : « ça semblait bien se passer pendant le tirage ».

**La sonde** a donné une médiane de 511 ms le 2026-12-08 à 14:43, mais pendant la migration de
557 lieux (base très chargée). Traefik, nginx (`rt`/`urt`) et gunicorn (`%(M)`) mesuraient la même
durée : le temps se passait dans Django, pas dans une file d'attente. À refaire hors migration.

### 3.2 Ce qui explique encore une lenteur à l'écran

- **Cadence voulue :** le Pi envoie le volume au plus une fois par seconde. Avec l'appel réseau qui
  bloque la boucle, une mise à jour arrive toutes les 1,0 à 1,5 s.
- **Débitmètre :** deux fois, le volume n'a pas bougé d'un envoi à l'autre (107,69 → 107,69 ;
  466,67 → 466,67), puis a fait un grand saut. L'écran semble figé, le réseau n'y est pour rien.
  Débit réellement arrêté (mousse, manette) ou impulsions par paquets : à voir avec Mike.
- **Fin de service :** l'écran « Santé » attendait la grâce de 3 s, puis `pour_end` (facture et
  relecture du solde sur l'ancien Fedow).

### 3.3 Le WebSocket de l'écran se coupe toutes les ~17 minutes — OUVERT

Journal Traefik (`acces_web`, chemin `/ws/rfid/…`) du 2026-12-08 au matin : chaque connexion de
l'écran dure 1 009 à 1 088 s (plusieurs fois), puis l'écran se reconnecte. Entre deux connexions,
des trous de 33 s, 150 s et 189 s, pendant lesquels l'écran n'est abonné à rien et perd les
messages. C'est cohérent avec le « parfois n'arrive pas ». Cause non trouvée : nginx garde les
`/ws/` 86 400 s (`proxy_read_timeout`), daphne n'a pas de délai réglé. Pistes : Wi-Fi du Pi,
box, rechargement de page. À surveiller dans OpenObserve.

### 3.4 Le Pi n'était pas en filaire

`eth0` : lien détecté à 1000 Mb/s, mais « disconnected » pour NetworkManager, sans adresse IP. Tout
passe par le Wi-Fi (`wlan0`, profil `preconfigured`). Le profil `Wired connection 1` existe avec
connexion automatique, mais n'est pas actif. Décision du mainteneur : on teste en Wi-Fi.

### 3.5 Le lecteur NFC rate une lecture sur deux, à cause du protocole

`Pi/tests/mesure_lecteur_nfc.py`, carte posée sur son support (elle le sera toujours en usage) :

| | Une lecture par tour (code d'avant) | Double lecture |
|---|---|---|
| Lectures réussies | 112 / 224 : **alternance parfaite** | **181 / 181** |
| Trouvées par la 2ᵉ lecture | — | 180 : la 1ʳᵉ échoue toujours |
| Plus long trou entre deux lectures | 0,29 s | 0,19 s (un par tour) |
| Durée d'une lecture | ~58 ms | ~60 ms |

Explication (ISO 14443-3, hypothèse cohérente avec les mesures) : après `Request` puis `Anticoll`,
la carte reste « prête » et ne répond plus à `PICC_REQIDL`. Cette demande sans réponse la remet
« au repos », la suivante la trouve. **Ce n'est pas électrique**, contrairement à ce que disait le
commentaire de `_read_rc522`.

La bibliothèque `mfrc522` (pimylifeup) attend la réponse dans une boucle de 2000 lectures SPI dont
la condition est écrite avec `~` (non bit à bit) : le délai de 15 ms du RC522 est ignoré, et une
demande sans réponse coûte ~55 ms.

## 4. Diagnostic : la grâce de 3 s couvrait deux problèmes

Avis demandé à un agent Fable (lecture du code, 2026-12-08). La grâce de 3 s
(`CARD_GRACE_PERIOD_S`) couvrait :
1. le RC522 qui rate une lecture sur deux (0,29 s au plus) ;
2. **la boucle bloquée par le réseau** : `pour_update` jusqu'à 2 s (1 s pour se connecter, puis 1 s
   pour la réponse), `pour_start` jusqu'à 6 s, `authorize` jusqu'à 7 s, et 2,5 s de pause après un
   `authorize` raté. D'où des contournements : remise à l'heure de `last_seen_ts` après `authorize`.

Défauts relevés par l'agent (code d'avant ce chantier) :

| Gravité | Défaut |
|---|---|
| Important | Grâce en secondes, donc dépendante du réseau : une grâce sous ~2,3 s aurait créé de faux retraits |
| Important | Commentaire faux sur le RC522 (« pas un problème de protocole ») |
| Important | Carte retirée pendant `authorize` : la vanne s'ouvrait quand même 3 s, facturées à la carte partie |
| Important | `pour_start` bloquait la boucle jusqu'à 6 s juste après l'ouverture |
| Important | Aucun test sur le retrait de carte |
| Mineur | `session_id` jamais renvoyé ; erreurs du lecteur avalées ; `time.time()` (sauts NTP) ; `flow_meter.update()` mort (D19) |

Ce qui est bien fait : la vanne se ferme toujours avant un appel réseau, le plafond est vérifié à
chaque tour, une erreur réseau n'arrête jamais le programme, le serveur tient l'ordre et le
plancher D1.

## 5. Options comparées et décision

| | (a)/(c) Boucle unique + double lecture + grâce en tours | (b) Boucle locale + fil réseau (« double boucle », CHANTIER-05 §6) |
|---|---|---|
| Coupure au retrait | ~0,6 s (jusqu'à +2 s si un `pour_update` bloque à ce moment) | ~0,6 s toujours |
| Ordre des messages / D1 | Inchangé (synchrone) | File stricte obligatoire, la vider avant `authorize`, ajouter `session_id` |
| Tests | La fausse horloge suffit | À refaire (fils) |
| Coût | 2 fichiers, ~30 lignes | Contrôleur réécrit, 150 à 250 lignes, protocole touché |

En Wi-Fi, (b) ne gagne qu'environ 0,2 s au retrait et 10 ml au plafond. **Décision du mainteneur
(2026-12-08) : option (c), sans double boucle.** La double boucle reste en réserve pour une 4G
faible (même décision qu'au 2026-11-19).

## 6. Étapes

| # | Étape | État |
|---|---|---|
| 1 | Tests du retrait sur le code actuel : faux lecteur à scénario (`FauxLecteurAScenario`) | ✅ 2026-12-08 |
| 2 | Double lecture dans `Pi/hardware/rfid_reader.py` (`_read_rc522` → `_une_demande_rc522` ×2), commentaire corrigé | ✅ 2026-12-08 |
| 3 | Mesure longue sur le Pi pendant un vrai tirage (électrovanne qui commute) : `mesure_lecteur_nfc.py 600` | À faire |
| 4 | Grâce comptée en tours : `NOMBRE_DE_TOURS_SANS_CARTE_AVANT_RETRAIT = 3` (~0,6 s : un tour sans carte dure ~0,22 s), `last_seen_ts` et sa remise à l'heure supprimés | ✅ 2026-12-08 |
| 5 | `pour_start` au délai court (1 s) ; relecture de la carte après `authorize` accepté, avant `valve.open()` (absente → vanne non ouverte, `authorize` redemandé à la lecture suivante) | ✅ 2026-12-08 |
| 6 | Sur le Pi : délai réel de coupure, et aucun faux retrait sur 20 tirages carte posée | À faire |
| 7 | Seulement si la 4G pose problème : `session_id` dans les messages, puis version réduite de la double boucle | En réserve |

Tests : `tests/pytest/test_controlvanne_pi_controleur.py` (15 tests, chacun vu échouer sur une
mutation volontaire). Réserve : le chiffre de 3 tours est à confirmer par l'étape 3 ; un faux
retrait en plein service coupe le tirage (la facture reste juste).

## 7. Points ouverts

1. **Coupures du WebSocket toutes les ~17 min** (section 3.3).
2. **Débitmètre par paquets** (section 3.2), à voir avec Mike.
3. **Sonde à relancer hors migration** pour la durée de traitement « normale » d'un `event`.
4. **UID des cartes dans la supervision** : le journal de `tibeer` (`Nouveau badge detecte: <UID>`)
   part vers OpenObserve. Non tranché par le mainteneur.
5. **Câble `eth0` inactif** sur `pi4tireusetest` (section 3.4).

## 8. Notes d'exploitation apprises en route

- **Renommer un Pi bloque Chromium** (écran noir) : le profil est verrouillé par `SingletonLock`,
  qui porte l'ancien nom. Correction : `rm -f ~/.config/chromium-kiosk/Singleton{Lock,Cookie,Socket}`.
  Penser aussi à corriger la ligne `127.0.1.1` de `/etc/hosts` (sinon `sudo` avertit à chaque appel).
- **Le Pi de test est en 32 bits** (`armhf`, `armv7l`) : Vector publie bien un paquet `armhf`.
- **`make deploy` demande `sudo`** pour presque tout. Sans `sudo`, on peut relancer le programme de
  la tireuse (service `User=sysop`, `Restart=always`) : `pkill -TERM -f 'controlvanne/Pi/main.py'`.
- **Mesurer le lecteur** demande d'arrêter le service (`sudo systemctl stop tibeer`) : le RC522 ne
  sert qu'un programme à la fois. Copier le script hors du dépôt git du Pi (`/tmp`) : un fichier non
  suivi ferait échouer le `git pull` le jour où il serait commité.

## 9. Relecture Fable du code (2026-12-08)

Rien de bloquant : aucun enchaînement où la vanne coule sans session, où une carte paie pour une
autre, ni double facture. Corrigé après la relecture :
- trois trous dans les tests (seuil exact de 3 tours, nouvel `authorize` après une relecture ratée,
  autre carte posée pendant `authorize`), chacun vu échouer sur sa mutation ;
- durée réelle de la coupure : ~0,6 s (un tour sans carte dure ~0,22 s, pas 0,16 s) ;
- script de mesure : le mode par défaut lit comme le contrôleur (l'ancien mode « double » faisait
  jusqu'à 4 demandes par tour et pouvait cacher une panne) ;
- commentaires de `authorize_a_refaire`, schéma de boucle du README, simulateur DEMO (`simu_pi.js`).

Réserves gardées : si l'électrovanne brouille le lecteur 3 tours de suite à l'ouverture, la vanne
battrait et la limite de 30 `authorize` par minute pourrait tomber (réponse 429 traitée comme un
refus). C'est l'objet des étapes 3 et 6, à faire sur le Pi.

## 10. Premier test du nouveau code sur le Pi (2026-12-08, version `ea0741d9`)

- **Coupure au retrait :** retrait volontaire à 16:50:07, vanne coupée aussitôt, puis `pour_end` et
  `card_removed`.
- **Pas de faux retrait vanne ouverte :** carte posée, électrovanne alimentée, plus de 35 s sans
  aucune ligne « retire ». (Sans débit : l'étape 6, avec de vrais tirages, reste à faire.)
- **Deux `ReadTimeout` sur `pour_update`** (16:52:06 et 16:52:37, ~31 s d'écart). Le serveur a traité
  chacun de ces appels en 81 à 117 ms : la réponse s'est perdue ou attardée sur le Wi-Fi du Pi.
  Cause probable : **économie d'énergie du Wi-Fi activée** (noyau : `power save enabled`). Coupée sur
  le Pi (`iw`, et `wifi.powersave` du profil `preconfigured`), et ajoutée à `make deploy`
  (`CHANGELOG/2026-12-08-tireuse-wifi-sans-economie-energie.md`).
- **Réseau :** le Pi est sur le Wi-Fi partagé `ACI-Residents`, rabattu sur le 2,4 GHz après un refus
  en 5 GHz (`status_code=16`). Ce n'est pas la box de la tireuse.
- **Alimentation :** un faux contact a fait redémarrer le Pi. Après redémarrage,
  `vcgencmd get_throttled` → `0x0` (pas de sous-tension mesurée). Un Pi 3 B+ demande 5 V et 2,5 A.

## 11. Décrochages du Wi-Fi et DNS invalide : un appel bloqué 10,5 s (2026-12-08)

- **Constat :** toutes les ~31 s, un `pour_update` finissait en `ReadTimeout`. Le serveur avait traité
  l'appel en ~100 ms ; Traefik voyait la requête arriver en retard (statut 499 : le Pi avait déjà
  abandonné). Une fois, l'appel SUIVANT a duré **10 565 ms** : la boucle était bloquée (pas de lecture
  de carte, pas de plafond, écran figé). Un retrait de carte pendant ce blocage n'aurait été vu
  qu'à la fin : la bière pouvait couler ~10 s de plus.
- **Cause des 10 s :** après un `ReadTimeout`, `requests` jette la connexion et en rouvre une, en
  commençant par une résolution DNS, que ses délais ne bornent pas. Le routeur du Wi-Fi
  (`192.168.10.1`, réseau `ACI-Residents`) distribue par DHCP `8.8.8.8` et **`4.4.4.4`, qui n'est
  pas un serveur DNS** (sans doute une faute pour `8.8.4.4`). Requête perdue vers `8.8.8.8` : 5 s
  d'attente, puis `4.4.4.4` muet : 5 s de plus.
- **Ce n'était pas l'économie d'énergie du Wi-Fi :** les décrochages ont continué après `iw … off`.
  Le réglage reste dans `make deploy` (sans coût).
- **Corrigé sur ce Pi** (pas d'accès au routeur) :
  `nmcli connection modify preconfigured ipv4.ignore-auto-dns yes ipv4.dns "8.8.8.8 1.1.1.1"
  ipv4.dns-options "timeout:1,attempts:2"`, puis reconnexion du Wi-Fi (`nmcli connection up` lancé
  en `nohup` ; `device reapply` refusait à cause du réglage `powersave`). Pire cas DNS : ~1-2 s.
- **Après la reconnexion :** plus aucun `ReadTimeout` sur ~100 s d'observation (96 envois réussis),
  contre un toutes les ~31 s avant. Cause exacte des décrochages non établie (réseau partagé,
  association Wi-Fi). À surveiller dans OpenObserve.
- **Leçon pour toutes les tireuses :** on ne choisit pas le réseau des lieux. Un seul appel réseau
  peut bloquer la boucle — donc la vanne — plusieurs secondes. C'est l'argument concret pour la
  « boucle locale + fil réseau » (CHANTIER-05 §6, option (b) section 5), jusqu'ici gardée en réserve.
  À rouvrir avec une spec.

