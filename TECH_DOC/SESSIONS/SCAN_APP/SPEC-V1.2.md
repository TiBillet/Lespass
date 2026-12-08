# App Scan V1.2 — spécification du chantier

**Date :** 2026-12-08
**Source :** [REVIEW-2026-12-08.md](REVIEW-2026-12-08.md) (les numéros S1, A1, J1… y renvoient).
**Objectif :** une V1.2 en bêta, testable sur téléphone dès le 2026-12-08.
**Décisions du mainteneur :**
- On garde l'API v1 et les routes `/scan/*` pour l'instant. La migration vers l'API v2 et le
  retrait de la v1 viendront plus tard.
- Le mode hors ligne est nécessaire : on le répare (on ne le retire pas).
- Ordre : lot A (sécurité et blocages), puis B (lisibilité), C (issues), D (hors ligne et UX).

## 1. Règles de compatibilité (non négociables)

**R1 — L'app 1.2 marche avec un serveur ancien ET avec un serveur à jour.** Le serveur de
production n'aura pas forcément ces changements le jour du test. Chaque nouvelle route a un
repli :

| Nouvelle route | Si le serveur répond 404 |
|---|---|
| `GET /scan/events/` | l'app lit `GET /api/events?only_futur=true` (comportement 1.1.2) |
| `POST /scan/validate_ticket/` | l'app envoie le QR à `POST /scan/ticket/` si `qrcode_data` est présent, sinon message « Mettre à jour le serveur » |
| `POST /scan/validate_reservation/` | le bouton « Valider les N billets » n'est pas affiché |
| `POST /scan/event_stats/` | le compteur n'est pas affiché |
| champ `code` absent d'une réponse | l'app se rabat sur le statut HTTP et le texte `message` / `error` |

**R2 — Le serveur à jour garde les apps ≤ 1.1.2 fonctionnelles.**
- Aucune clé JSON existante n'est retirée ni renommée. On n'en ajoute que.
- Le message `"Ticket already scanned"` reste identique (les anciennes apps le reconnaissent).
- `qrcode_data` reste dans la liste et la recherche (les anciennes apps valident avec).
  TODO dans le code : le retirer quand plus aucune app < 1.2 ne tourne (S2).
- La ligne CORS `http://localhost` de `TiBillet/settings.py` reste : le scan en ligne des
  apps ≤ 1.1.2 passe par `fetch()` depuis cette origine (A10).
- Seul changement de comportement accepté : un uuid invalide renvoie 400 (avant : 500).

## 2. Contrat de l'API (ajouts côté serveur)

Toutes les routes sont dans `BaseBillet/views_scan.py`, avec la permission `HasScanApi`
(en-tête `Authorization: Api-Key <clé>`), sauf indication contraire.

### 2.1 Champ `code` sur toutes les réponses de scan et d'erreur

Chaque réponse de `ticket`, `check_ticket`, `validate_ticket`, `validate_reservation`, et
chaque erreur 400/404/406 de ces routes, porte un `code` stable (en plus des clés actuelles) :

| `code` | Statut HTTP | Sens |
|---|---|---|
| `ticket_scanned` | 200 | billet valide, passé à « scanné » (`success: true`) |
| `ticket_already_scanned` | 200 | déjà scanné (`success: false`) |
| `ticket_canceled` | 200 | billet annulé |
| `ticket_not_valid` | 200 | billet non payé ou inactif |
| `missing_event_uuid` | 400 | `event_uuid` absent |
| `missing_qrcode` | 400 | `qrcode_data` absent |
| `invalid_qrcode` | 400 | QR mal formé (format, base64, JSON) |
| `invalid_uuid` | 400 | uuid du billet ou de l'événement mal formé |
| `invalid_signature` | 400 | signature du QR fausse |
| `ticket_not_found` | 404 | billet inconnu dans ce lieu |
| `wrong_event` | 406 | le billet appartient à un autre événement |

Une clé inconnue, révoquée ou d'une app archivée donne **403** (A2). L'app 1.2 propose alors
de refaire l'appairage.

### 2.2 Champ `state` sur chaque billet (liste, recherche, réponses de scan)

`"state"` vaut `"not_scanned"`, `"scanned"`, `"canceled"` ou `"not_valid"` (créé, non payé,
inactif). `is_scanned` reste.

### 2.3 `GET /scan/events/` (nouveau — #534, #537)

Événements du lieu à scanner, **publiés ou non**, non archivés, sans parent
(`parent__isnull=True`, comme la v1).

Fenêtre de temps : `datetime >= maintenant - 12 h` OU `end_datetime >= maintenant`.
Pourquoi 12 h : une soirée commencée la veille à 22 h doit rester visible à 2 h du matin,
même sans heure de fin ; un événement de la semaine dernière ne doit plus l'être.

Tri : `datetime` croissant. Réponse :
```json
{"success": true, "results": [
  {"uuid": "…", "name": "…", "datetime": "ISO 8601", "end_datetime": "ISO 8601 ou null",
   "published": true, "public_key_pem": "-----BEGIN PUBLIC KEY-----…"}
]}
```
`public_key_pem` sert à vérifier les billets hors ligne.

### 2.4 `POST /scan/validate_ticket/` (nouveau — S2, U4)

Corps : `{"ticket_uuid": "…", "event_uuid": "…"}`. Même traitement et même forme de réponse
que `POST /scan/ticket/`, sans signature (le serveur connaît déjà le billet). Sert au bouton
« Valider » de la liste.

### 2.5 `POST /scan/validate_reservation/` (nouveau — #539)

Corps : `{"ticket_uuid": "…", "event_uuid": "…"}`. Passe à « scanné » tous les billets
**non scannés et valides** de la réservation de ce billet (même événement). Réponse :
```json
{"success": true, "code": "reservation_validated", "validated_count": 3,
 "reservation": {"uuid": "…", "tickets_count": 4}}
```

### 2.6 `POST /scan/event_stats/` (nouveau — #538)

Corps : `{"event_uuid": "…"}`. Réponse : `{"success": true, "valid_tickets": 120,
"scanned_tickets": 47}`. Billet valide = état `not_scanned` ou `scanned`.

### 2.7 Corrections sans changement de contrat

- A1 : scan dans `transaction.atomic()` avec `select_for_update()`, puis
  `save(update_fields=[...])`. Pas de `.update()` (il contourne le `pre_save` qui verse la
  récompense). Même règle pour `validate_ticket` et `validate_reservation`.
- A2 : `HasScanApi` attrape `ScannerAPIKey.DoesNotExist` → 403.
- A3 : `order_by(ordering, "uuid")` dans `list_tickets`.
- A5, A6, S5 : validation par serializers ; plus de `assert` ; plus de `str(e)` renvoyé au
  client ; les erreurs inattendues remontent (Sentry).
- A8 : `select_related` dans `ticket` / `check_ticket`.
- A9 : `HTTP_REFERER` avec valeur par défaut dans `TicketAdmin.scanner`.
- A10 : commentaire CORS de `settings.py` corrigé (aucun changement de réglage).
- S3 : `Pair` avec `max_age=300` ; suppression du `logger.info` de l'URL d'appairage.

## 3. Côté app (version 1.2.0)

### Lot A — sécurité et blocages
S1 (plus d'`innerHTML` avec des données, CSP sur chaque page, script inline sorti en
fichier, `allow-navigation` retiré), S4, S6, J1, J6 (tout passe par `cordova.plugin.http`
avec un délai de 8 s), J9, J10, J11, 403 → proposition de refaire l'appairage.

### Lot B — lisibilité pour le portier
J7 (table `code` → phrase française), U2 (nom, tarif, heure et auteur du scan précédent),
A4/U5 (état « Annulé » / « Non payé » sans bouton, panne ≠ liste vide), J8, U7, U8, U9,
U10, U11, U13, U14.

### Lot C — issues
#534/#537 (`/scan/events/` avec repli), #536 (nom du lieu sur toutes les pages, entrée
« Changer de lieu » qui vide la clé, l'événement et les billets en attente après
confirmation), #538 (compteur « X / Y » sur l'écran de scan, rafraîchi après chaque scan et
toutes les 30 s), #539 (après un scan valide d'une réservation de N > 1 billets, bouton
« Valider les N − 1 autres billets »).

### Lot D — hors ligne et retour de scan
J2, J3 (RSA-PSS, sel 222 pour une clé 2048 bits), J4, J5, U1 (retour plein écran : vert
« VALIDE », rouge « REFUSÉ » jusqu'au toucher, orange avec l'instruction, son distinct),
U3 (bandeau au lieu des `alert()` du scan), U4 (confirmation dans la ligne, bouton de 48 px,
mise à jour de la seule ligne, via `validate_ticket`).

Hors ligne, un billet est accepté seulement si : la signature est valide pour la clé de
l'événement choisi, son uuid n'a pas déjà été vu par cet appareil (en ligne ou hors ligne).
Il est alors stocké « en attente ». La synchro est silencieuse (aucun écran, aucun son),
protégée par un verrou, et ne marque « synchronisé » qu'après `ticket_scanned`, ou après
`ticket_already_scanned` quand `ticket.scanned_by` vaut l'uuid de cet appareil
(`device_uuid` reçu à l'appairage). Une panne réseau pendant un scan en ligne bascule sur la
vérification locale.

### Build
S7 (compilation sans la clé, signature dans un conteneur sans réseau), S8, B1 (`npm ci`,
`cordova prepare`), B3, B4, B6. B2 et B5 : hors périmètre (noter en TODO).

## 4. Qui touche quoi (agents en parallèle)

| Agent | Fichiers (et seulement eux) |
|---|---|
| Serveur | `BaseBillet/views_scan.py`, `BaseBillet/permissions.py`, `BaseBillet/urls.py`, `Administration/admin_tenant.py` (Pair/QR et `TicketAdmin.scanner` seulement), `TiBillet/settings.py` (commentaire CORS seulement), `tests/pytest/test_scan_*.py` (nouveaux fichiers), `CHANGELOG/2026-12-08-scan-api-v1-2.md` |
| App | `scan-app/scan-app/www/**`, `scan-app/scan-app/config.xml`, `CHANGELOG/2026-12-08-scan-app-v1-2.md` |
| Build | `scan-app/docker/**`, `scan-app/scan-app/buildAndroid`, `buildAndroidRelease`, `package.json`, `.gitignore`, `reset_projet`, `runAndroid`, `start.sh`, `db.json`, `scan-app/README.md` |

Chaque livraison est relue par un agent Opus neuf avant d'être considérée comme faite.

## 5. Vérification

- Serveur : tests pytest ciblés (`tests/pytest/test_scan_*.py`), chaque nouveau test vu en
  échec sur une mutation volontaire.
- App : pas de téléphone pendant la nuit. Vérifications possibles : `node --check`, bancs
  Node sur la logique pure (relance, numéro de requête, file hors ligne), vérification
  RSA-PSS en Node WebCrypto sur un vrai QR de la base de dev, build de l'APK.
- Ce qui reste à tester sur téléphone est listé dans le CHANGELOG de l'app.
- **Banc de test navigateur** (demandé par le mainteneur le 2026-12-08) : `scan-app/banc/`
  (hors de `www/`, jamais dans l'APK). Une simulation de `cordova.plugin.http` (relayée vers
  le Lespass de dev par un petit serveur Python, sans CORS) et de `QRScanner` (le test
  « présente » un QR). IndexedDB, WebCrypto et le hors ligne tournent pour de vrai dans
  Chromium. Tests E2E Playwright dans `tests/e2e/test_scan_app_*.py`. Le même serveur sert
  à ouvrir l'app dans Chrome. Seuls la vraie caméra et le plugin natif restent à tester sur
  téléphone.

## 6. Release

Version `1.2.0` dans `config.xml`. APK signé avec la clé release. Release GitHub en
**pré-version** `scan-v1.2.0-beta.1` sur TiBillet/Lespass, publiée seulement après le commit
et le push du mainteneur. Les correctifs après test sortiront en 1.2.1.

## 7. Arbitrages après la relecture de la spec (2026-12-08, font foi sur les sections 1 à 6)

### Bloquants tranchés
- **Verrou du scan (A1).** `Ticket.objects.select_for_update(of=("self",))` : sans `of`,
  Postgres refuse le verrou à cause des jointures externes (`pricesold`, `scanned_by`,
  `scanned_by_user` sont nullables) et chaque scan tomberait en 500. Le statut se relit sur
  la ligne verrouillée. `validate_reservation` verrouille les billets triés par `uuid`, puis
  fait un `save(update_fields=["status", "scanned_by", "scanned_at"])` par billet, jamais
  `.update()`.
- **Détection du serveur à jour (R1).** Un seul signal : `GET /scan/events/` répond 200 ⇒ le
  serveur a toutes les routes 1.2. L'app le mémorise (`localStorage.serveurScanV12`, par
  `apiBaseUrl`) à chaque chargement de la liste des événements. Si 404 ⇒ comportement 1.1.2
  (v1, pas de compteur, pas de lot, « Valider » par le QR).
- **`validate_reservation` (#539).** La réponse contient `tickets` : la liste des billets
  validés, chacun avec le même bloc que la réponse de scan (`uuid`, `first_name`,
  `last_name`, `price`, `scan_instruction`, `state`…). Toutes les réponses de scan portent
  `reservation.remaining_count` (billets valides non scannés de la réservation). Le bouton
  « Valider les N autres billets » utilise `remaining_count`. Si un billet validé en lot
  porte une instruction, l'app affiche l'écran orange avec la liste des instructions. Rien à
  valider ⇒ `success: false`, `code: "nothing_to_validate"`. Erreurs : mêmes codes que
  `validate_ticket`. Plusieurs récompenses Fedow au même acheteur = normal (identique à N
  scans un par un), ne pas « corriger ».
- **États hors ligne.** Un billet stocké hors ligne est `en_attente`, `synchronise` ou
  `rejete` (avec le `code` reçu). Restent `en_attente` seulement : panne réseau, 5xx, 403
  (un 403 arrête la synchro). Tout autre refus du serveur ⇒ `rejete`, et le portier voit un
  compteur « N billets hors ligne refusés par le serveur ». Serveur ancien (pas de `code`) :
  se rabattre sur `message == "Ticket already scanned"` et `ticket.scanned_by`.
- **Uuid de l'appareil.** Lu dans `localStorage.deviceUuid`, sinon dans
  `JSON.parse(localStorage.lastPairingResponse).device_uuid` (apps appairées en 1.1.x).

### Précisions
- **Forme des erreurs 400/404/406 :** toujours `{"success": false, "error": "<texte>",
  "code": "<code>"}`. Pas de réponse de serializer brute. Le 406 garde le texte
  `"Event error"` (l'app 1.1.2 le teste) et ajoute `ticket_event` (`name`, `datetime`) pour
  aider le portier.
- **403 :** forme DRF `{"detail": "…"}`, sans `code`, pour : clé inconnue ou révoquée, app
  archivée, en-tête absent. Côté app : proposer de refaire l'appairage, ne jamais effacer la
  clé ni les billets en attente d'office (un pare-feu peut aussi répondre 403). Le serveur
  actuel répond 500 pour une clé révoquée : l'app le traite comme une erreur serveur.
- **Codes ajoutés :** `event_not_found` (`event_stats`, `list_tickets`, `search_ticket`,
  `validate_*`), et pour `Pair` : `pairing_expired`, `pairing_already_used`,
  `pairing_invalid` (avec `error`). L'admin affiche « QR valable 5 minutes : rechargez la
  page s'il a expiré » sous le QR d'appairage.
- **`/scan/events/` :** fenêtre **24 h** (et non 12 h) : `datetime >= maintenant - 24 h` OU
  `end_datetime >= maintenant`, comme la v1. `select_related("rsa_key")`, au plus 200
  événements. L'app garde l'événement déjà choisi même s'il sort de la liste.
  Correspondance avec la v1 pour le repli : `startDate` ↔ `datetime`, `publicKeyPem` ↔
  `public_key_pem`. L'app garde le nom et la date reçus de la liste (plus besoin de
  `/api/events/<uuid>/` si on les a). Les clés publiques de tous les événements listés sont
  enregistrées à chaque chargement réussi.
- **Panne réseau (bascule hors ligne) :** statut négatif ou nul de `cordova.plugin.http`,
  délai dépassé, ou 502/503/504. Un 500 n'est pas une panne réseau : message d'erreur.
- **`validate_ticket` :** `wrong_event` s'applique.
- **Tests :** les fichiers `tests/pytest/test_scan_*.py` existants peuvent être modifiés
  quand un statut change, et doivent tous passer.
- **Hors ligne, « déjà vu » :** `ticket_scanned` ou `ticket_already_scanned` reçus en ligne,
  validation depuis la liste ou en lot, accepté hors ligne. Un refus en ligne (annulé, non
  payé) n'est pas « vu ». Purge des entrées `synchronise` / `rejete` de plus de 3 jours.
  QR sans uuid ⇒ refusé. Pas de clé publique pour l'événement ⇒ refusé avec « Ouvrez la
  liste des événements une fois avec du réseau ». Écran : « VALIDE (hors ligne) » : hors
  ligne, l'app ne voit ni annulation, ni non-paiement, ni scan par un autre appareil.
- **« Changer de lieu » :** tente une synchro, affiche le nombre de billets en attente qui
  seraient perdus, demande confirmation.
- **Compteur #538 hors ligne :** affiché « non à jour ».

### Hors périmètre de la bêta (TODO notés)
- Récompense Fedow lancée par `.delay()` dans le `pre_save` : si la transaction est
  annulée, la tâche part quand même (`transaction.on_commit` à prévoir dans `signals.py`).
- `TicketAdmin.scanner` reste sans verrou. `Pair` : deux scans simultanés créent deux clés.
- Billets d'événements enfants (bénévolat) : non scannables, comme en v1.
- `scanned_at` d'un billet scanné hors ligne = heure de la synchro.
- U4 (confirmation dans la ligne), U8, U9, U10, U12, U13, U14 : en 1.2.1. U11 limité aux
  pages mortes et au script inline que la CSP impose de sortir. U1 en version minimale.

### Ordre imposé côté app
Lot A, puis lot D (J2 à J5), **point d'arrêt et relecture**, puis B, puis C. Si la nuit ne
suffit pas, la bêta sort avec A + D.
