# TiBillet API v2 — Semantic Open Data Guidelines

These guidelines define how to build the v2 API with a strong focus on semantic, standards-based open data.

- Django REST Framework using ViewSets
  - Use plain `viewsets.ViewSet` (NOT ModelViewSet / ReadOnlyModelViewSet: too much hidden magic, see root `GUIDELINES.md`). Write `list()`, `retrieve()`, `create()`… explicitly, and use `@action()` for extra routes. Expose only necessary actions.
  - Validation: prefer `serializers.Serializer`; `ModelSerializer` is tolerated in `api_v2/` only (root `GUIDELINES.md`).
  - Use routers to build URLs.
- REST philosophy
  - Resources-centered; nouns for endpoints; HTTP verbs for actions.
  - Use proper HTTP status codes and content negotiation.
  - Immutable identifiers; representations may evolve.
- Semantic variable names only
  - Choose domain names that map to schema.org types/properties where possible (e.g., name, description, startDate, endDate, location).
- API keys and permissions (granular)
  - Authentication by API key sent in header: `Authorization: Api-Key <key>`.
  - Granular authorization per resource/action with custom DRF permission classes defined in this folder.
  - Keys must be manageable from Django admin.
  - Most permissions are booleans on `ExternalApiKey` mapped by basename in `api_permissions()`. Exception — the wallet-refill route: `api_permissions()["walletrefill"] = bool(self.gift_asset_id)`. The `gift_asset` FK (limited to the non-fiat categories in `AssetFedowPublic.REFILLABLE_CATEGORIES`: `TNF`/`TIM`/`FID`/`BDG`) acts as BOTH the on/off switch and the per-key asset restriction. The view re-checks that the requested asset is in a refillable category and equals the key's `gift_asset`.
  - Payment requests: both addresses (`/api/v2/payment-requests/` and `/api/v2/payment-requests/<key>/key/`) share the basename `paymentrequest`, mapped to the `payment_request` boolean. The address with the key in the URL uses `CleApiDansLAdresse` (`api_v2/permissions.py`), which calls the same `verify_api_key` (`ApiBillet/permissions.py`) as the header: key exists in the venue, IP if the key sets one, right.
- Testing strategy
  - Use Poetry to run tests: `poetry install` then `poetry run pytest`.
  - Example: `poetry run pytest -q tests/pytest/test_events_list.py`.
  - Unit/integration tests run with plain pytest (not Django `manage.py test`).
  - Prefer black-box HTTP calls against a dev hostname like `lespass.tibillet.localhost`.
  - Keep tests in standalone Python scripts under `tests/` or project-level `tests/` executed by `pytest`.
- Documentation
  - Keep Markdown documentation in this `api_v2` folder close to the code (this file plus additional docs as needed).
  - OpenAPI doc is maintained manually in `api_v2/openapi-schema.yaml` (drf-spectacular is not used).
  - Update the YAML when endpoints or payloads change.

Image uploads (security)
- For Event and PostalAddress create endpoints, image uploads are accepted via multipart/form-data using fields `img` and `sticker_img`.
- The serializers perform strict validation using Pillow (`api_v2/serializers.py:_validate_uploaded_image`, shared by events, postal addresses and page blocks): only `image/*` content-types are accepted, the real format must be JPEG, PNG, GIF or WebP, the image must be ≤ 10 MB and ≤ 50 megapixels, and it must open/verify as an image. Anything else is rejected with 400.
- The API never downloads an image from a URL: images are always uploaded as files.
- Example (multipart): see `openapi-schema.yaml` for `POST /api/v2/events/` and `POST /api/v2/postal-addresses/`.

PostalAddress endpoints (schema.org/PostalAddress)
- Base path: /api/v2/postal-addresses/
- Authentication: header `Authorization: Api-Key <your_key>` (same permission toggle as `event`)
- Representations use schema.org names (streetAddress, addressLocality, etc.).

Endpoints
- GET /api/v2/postal-addresses/ → list addresses (wrapped in `{ "results": [...] }` when not paginated)
- GET /api/v2/postal-addresses/{id}/ → retrieve one address by numeric id
- POST /api/v2/postal-addresses/ → create a new address
- DELETE /api/v2/postal-addresses/{id}/ → delete an address

Example create payload
```json
{
  "@type": "PostalAddress",
  "name": "Test Address",
  "streetAddress": "123 Rue de Test",
  "addressLocality": "Testville",
  "addressRegion": "TV",
  "postalCode": "99999",
  "addressCountry": "FR",
  "geo": {"latitude": 43.7, "longitude": 7.25}
}
```

Linking an address to an Event
- POST /api/v2/events/{uuid}/link-address/
  - Body options:
    - `{ "postalAddressId": 123 }` to link an existing address; or
    - a schema.org/PostalAddress object (same as above) to create & link in one call.
  - Response: updated Event (schema.org/Event) with `location.address` populated.

Notes
- The PostalAddress representation carries its numeric id in `identifier`: it is the `{id}` of `/api/v2/postal-addresses/{id}/` and the `postalAddressId` of `link-address`.
- Semantic output
  - Represent data using schema.org types/terms whenever possible (JSON-LD or schema.org-like JSON fields).
  - For `Event` use https://schema.org/Event (e.g., `@context`, `@type`, `name`, `description`, `startDate`, `endDate`, `location`, `offers`).

Schema.org mapping (Event)
- Incoming (POST /api/v2/events/) and outgoing (list/retrieve) use schema.org names:
  - @type (schema.org subtype, e.g., MusicEvent) → internal category mapping
  - additionalType (human-readable label, e.g., Concert, Festival, Volunteering) → internal category mapping
  - Rule: when the resolved category is ACTION (Volunteering), superEvent (UUID of parent) is required
  - maximumAttendeeCapacity ↔︎ Event.jauge_max
  - offers.eligibleQuantity.maxValue ↔︎ Event.max_per_user
  - disambiguatingDescription ↔︎ Event.short_description
  - description ↔︎ Event.long_description
  - sameAs (canonical external URL) and/or url ↔︎ Event.full_url (presence of `sameAs` implies external)
  - eventStatus: `https://schema.org/EventScheduled` when published; `https://schema.org/EventCancelled` when unpublished
  - audience: `{ "@type": "Audience", "audienceType": "private" }` when private; omitted when public
  - keywords: array of strings ↔︎ Tag names (created if missing)
  - image: array of URLs (main and sticker) — accepted but currently ignored at creation time
  - offers.returnPolicy.merchantReturnDays ↔︎ Event.refund_deadline
  - additionalProperty (PropertyValue[]):
    - `{ name: "optionsRadio", value: ["OptionName", ...] }` ↔︎ link `options_radio` by name
    - `{ name: "optionsCheckbox", value: ["OptionName", ...] }` ↔︎ link `options_checkbox` by name
    - `{ name: "customConfirmationMessage", value: "..." }` ↔︎ Event.custom_confirmation_message
    - `{ name: "blockedResource", value: <id> }` ↔︎ Event.ressource_bloquee (id of `/booking/<id>/resource/`, endDate required). Returned when set.
  - description is sanitized with `clean_html` (nh3) on create and on PATCH, like the admin does.
  - name + startDate is unique (Event.unique_together): a duplicate returns 400 on `name`.

Examples
- Minimal create:
```json
{
  "@context": "https://schema.org",
  "@type": "Event",
  "name": "API v2 — Test create",
  "startDate": "2025-11-12T18:00:00Z"
}
```
- Extended create:
```json
{
  "@context": "https://schema.org",
  "@type": "Event",
  "name": "Concert",
  "startDate": "2025-12-20T19:00:00Z",
  "maximumAttendeeCapacity": 250,
  "disambiguatingDescription": "Soirée funk",
  "description": "Une soirée funk mémorable",
  "eventStatus": "https://schema.org/EventScheduled",
  "audience": {"@type":"Audience","audienceType":"private"},
  "keywords": ["Funk","Live"],
  "sameAs": "https://example.org/external-event",
  "offers": {
    "eligibleQuantity": {"maxValue": 4},
    "returnPolicy": {"merchantReturnDays": 7}
  },
  "additionalProperty": [
    {"@type":"PropertyValue","name":"optionsRadio","value":["Salle"]},
    {"@type":"PropertyValue","name":"customConfirmationMessage","value":"Merci pour votre réservation !"}
  ]
}
```

Usage notes
- Endpoints
  - GET /api/v2/events/ → returns a list wrapped as `{ "results": [Event, ...] }` when not paginated.
  - GET /api/v2/events/{uuid}/ → retrieve a single event by its UUID.
  - POST /api/v2/events/ → create a new Event with a minimal schema.org/Event payload (see examples above). Response 201 with the schema.org/Event representation (including `identifier`).
  - PATCH /api/v2/events/{uuid or slug}/ → partial update: only the sent fields change. Response 200 with the updated Event.
    - Fields and rules: see `openapi-schema.yaml` (`patchEvent`) and `EventPatchSerializer`.
    - `keywords`, `optionsRadio`, `optionsCheckbox` REPLACE the whole list. `blockedResource: null` releases the resource.
    - `@type` is ignored: the category changes through `additionalType` (a client often sends "Event" by habit).
    - Creation rules apply to the FINAL values (stored + patch): end after start, endDate required when a resource is blocked, name + start date free.
    - Files (`img`, `sticker_img`) go in multipart; nested objects (`audience`, `offers`) go in JSON. In multipart, DRF receives them empty: they are rejected with 400, never silently ignored.
    - Changing the name or the start date changes the slug, hence the public URL (Event.save recomputes it).
  - DELETE /api/v2/events/{uuid}/ → delete an Event by UUID. Response 204 on success.
- Authentication
  - Send header: `Authorization: Api-Key <your_key>`
- Running tests (Poetry)
  - `poetry install`
  - `poetry run pytest -qs tests/pytest`
  - Tests are ordered to run in the following sequence for Event CRUD: create → list → retrieve → delete. A `conftest.py` hook enforces this order.
  - The create test also stores the created `identifier` and `name` in pytest cache; subsequent tests read from this cache to make assertions independent of demo data.

Réservations gratuites (POST /api/v2/reservations/)
- Une réservation gratuite créée par l'API n'est jamais `F` (FREERES) : elle passe tout de suite en `FA` (FREERES_USERACTIV), même quand le compte de l'email n'est pas activé. Les billets partent aussitôt par mail. La clé API appartient au lieu : on lui fait confiance (`BaseBillet/validators.py`, `TicketCreator`).
  / A free reservation created through the API is never `F`: it is `FA` at once, even for a non-activated account, and the tickets are mailed at once.
- Le statut `F` ne concerne que d'anciennes réservations encore en base. Le filtre `FREERES (F)` de `openapi-schema.yaml` les retrouve.
- `F` et `FA` sont rendues `https://schema.org/ReservationPending`, jusqu'au statut `V` posé par l'envoi du mail.



---

## Payment requests (schema.org/Invoice)

An outside tool (first one: CoopCircuit, an OpenFoodNetwork instance) asks the venue to collect an amount from a
customer. Lespass stores a `DemandeDePaiement` and answers with the payment link.

Permission
- `ExternalApiKey.payment_request` ("Demandes de paiement" in the admin), basename `paymentrequest`.

Endpoints (POST only; a GET gets 405)
- `POST /api/v2/payment-requests/` — key in the header `Authorization: Api-Key <key>`. The normal address.
- `POST /api/v2/payment-requests/<key>/key/` — key in the URL. **Temporary**: OFN webhooks cannot send a header
  yet. Same work, same answers. A key with a dot (`prefix.secret`) is accepted.

Two body formats, sorted by the shape of the content (one serializer per request,
`api_v2/serializers_payment_requests.py`)
- A body with `event` or `data.payment_method` is an OFN `order.balance_due` webhook (adapter).
- Any other body is the generic format, a schema.org `Invoice`:
```json
{
  "identifier": "FACT-2026-0042",
  "description": "Votre commande chez TEST Enterprise",
  "totalPaymentDue": { "price": "20.00", "priceCurrency": "EUR" },
  "customer": { "email": "test@example.com" },
  "sendEmail": true
}
```

Schema.org mapping (generic format → `DemandeDePaiement`)
- `identifier` ↔ `reference` (max 50, unique in the venue: the duplicate key)
- `description` ↔ `libelle` (max 255)
- `totalPaymentDue.price` ↔ `montant` (> 0, ≤ 9999.99, two decimals at most)
- `totalPaymentDue.priceCurrency` — not stored; must equal `Configuration.currency_code`
- `customer.email` ↔ `email`
- `paymentStatus` ↔ `statut`, as is (schema.org PaymentStatusType values: `PaymentDue`, `PaymentComplete`)
- `sendEmail` — Lespass option, not schema.org, not stored. Default `false`: the tool passes the link on itself.
  `true`: Lespass also e-mails it. OFN requests are always e-mailed.
- `@context` / `@type` are accepted and ignored.
- OFN: reference = `data.order.number` (not the webhook `id`), amount = `data.order.outstanding_balance`,
  label = "Votre commande chez " + `data.enterprise.name`. Only `data.payment_method.name == "TiBillet"` (exact
  case) is handled.

Answers
- 201 + `Invoice` (what was stored, plus `paymentStatus` and `url`, the payment link).
- 200 + the same `Invoice` for a duplicate (same `identifier`): nothing changes, no new e-mail.
- 200 with an empty body for an OFN webhook that does not concern Lespass (another `event`, another payment
  method), even if the rest is invalid: OFN resends any non-2xx answer.
- 400 for invalid content; 403 for a missing, wrong or unauthorized key.

E-mail and customer account
- The view only stores the request and queues `envoyer_la_demande_de_paiement(str(uuid))`
  (`BaseBillet/tasks.py`) with `transaction.on_commit`. The task finds or creates the customer account, attaches
  it, sends the e-mail, and fills `date_envoi` (a retried task sends nothing twice).

Payment (TiBillet wallet, through the existing QR payment flow)
- `url` is a QR payment link: `https://<venue>/qrcodescanpay/<uuid hex>/process_qrcode/`
  (`DemandeDePaiement.lien_de_paiement()`). There is no payment page of our own.
- A new request gets a QR payment `LigneArticle` (CREATED, `sale_origin` `QRCODE_MA`) with **the same uuid**, in
  the same transaction (`creer_la_ligne_de_paiement_qrcode()`, `BaseBillet/services_vente.py`, shared with
  `QrCodeScanPay.generate_qrcode`). A duplicate creates no second line. No extra field: the request is always
  found by `DemandeDePaiement.objects.filter(uuid=ligne.uuid)`.
- `QrCodeScanPay.process_qrcode` and `valid_payment` refuse an account whose e-mail is not the request's
  (case ignored); the error page does not show the request's address. A plain QR code (no request) is unchanged.
- `_ecrire_la_vente_payee` sets the request to `PaymentComplete` and attaches the payer, in the same transaction
  as the sale.
- Limit: `QrCodeScanPay` only debits the legacy Fedow. Requests can be paid in a legacy venue, not in a V2 venue,
  until CHANTIER-01 of `TECH_DOC/SESSIONS/BASCULE_V2/` (QR payment in V2) is done.

Design notes: `CONCEPTION_DEV.md` (repo root, until the branch is merged).
Tests: `tests/pytest/test_api_v2_payment_requests.py`, `tests/pytest/test_qrcode_demande_de_paiement.py`.

---

## Running tests with Poetry and API key

You can pass the API key (and optionally the base URL) directly via pytest CLI flags.

Examples:

- `poetry run pytest -qs tests/pytest --api-key <YOUR_KEY>`
- `poetry run pytest -qs tests/pytest --api-key <YOUR_KEY> --api-base-url https://lespass.tibillet.localhost`

Notes:
- The `--api-key` and `--api-base-url` flags are injected into environment variables `API_KEY` and `API_BASE_URL` by a session fixture in `tests/pytest/conftest.py`.
- Tests also honor pre-set environment variables if you prefer `export API_KEY=...`.

---

## Skill agent IA — `TECH_DOC/SKILLS/tibillet-api/`

Le skill qui apprend a un agent (Claude Code) a piloter cette API vit dans
**`TECH_DOC/SKILLS/tibillet-api/`**, avec tous les autres skills du projet
(voir `TECH_DOC/SKILLS/README.md`).

**Le skill est loin du code qu'il decrit : c'est a toi d'y penser. Si tu modifies le
mapping semantique, les permissions ou le catalogue de blocs, mets le skill a jour dans
le MEME commit.** Un skill qui ment est pire que pas de skill : l'agent le croit.

`.claude/` n'est jamais committe (outillage local). Chaque dev cree donc le lien une
fois, depuis la racine du depot :

```bash
mkdir -p .claude/skills
ln -sfn "$(pwd)/TECH_DOC/SKILLS/tibillet-api" .claude/skills/tibillet-api
```

Le lien doit etre **absolu** (`$(pwd)/...`) : un lien relatif n'est pas resolu de facon
fiable par le chargeur de skills. Relancer Claude Code apres creation du lien.

**Jamais de cle API en clair** dans ce dossier : il est versionne. Les scripts lisent
la cle depuis l'environnement (`$TIBILLET_API_KEY`). Pour obtenir une cle de dev :
`python TECH_DOC/SKILLS/tibillet-api/scripts/creer_cle_api.py --tenant lespass --perms page`.

---

## Pages API (schema.org/WebPage)

### Permission

La clé API (`ExternalApiKey`) doit avoir le booléen **`page`** coché dans l'admin.
Ce droit ouvre à la fois les routes `/api/v2/pages/` et `/api/v2/blocs/`.
Sans ce droit : 403.

_The API key (`ExternalApiKey`) must have the `page` boolean enabled in the admin.
This single permission covers both `/api/v2/pages/` and `/api/v2/blocs/` routes._

### Endpoints

| Méthode | URL | Rôle | Réponse |
|---|---|---|---|
| GET | `/api/v2/pages/` | Liste des pages du tenant | 200 `{"results":[WebPage,...]}` |
| POST | `/api/v2/pages/` | Crée une page + ses blocs (nested `hasPart`), **atomique** | 201 WebPage |
| GET | `/api/v2/pages/block-types/` | **Catalogue** des types de blocs et champs autorisés | 200 `{"blockTypes":[...]}` |
| GET | `/api/v2/pages/{uuid}/` | Détail (lookup par **uuid OU slug**) | 200 WebPage / 404 |
| PATCH | `/api/v2/pages/{uuid}/` | Édite les **méta** de la page (titre, slug, publie, SEO…) ; **uuid OU slug** | 200 WebPage / 404 |
| DELETE | `/api/v2/pages/{uuid}/` | Supprime la page (cascade blocs) ; **uuid OU slug** | 204 / 404 |
| POST | `/api/v2/pages/{uuid}/blocs/` | Ajoute **un** bloc (JSON ou multipart) ; **uuid OU slug** | 201 WebPageElement / 404 |
| PATCH | `/api/v2/blocs/{uuid}/` | Édite un bloc (JSON ou multipart ; images en multipart uniquement) | 200 WebPageElement |
| DELETE | `/api/v2/blocs/{uuid}/` | Supprime un bloc | 204 |

### Mapping Page → WebPage (schema.org)

```
@context  = "https://schema.org"
@type     = "WebPage"
identifier = uuid
name       = titre
url        = "/<slug>/"
description = meta_description
isPartOf   = WebPage minimal {identifier, url, name} si la page a un parent ; absent sinon
hasPart    = [WebPageElement, ...]
additionalProperty = PropertyValue[] : slug, position, publie,
                     est_accueil, noindex, meta_title
```

#### Sous-pages (champ `isPartOf`)

`isPartOf` expose la page parente en **sortie** (objet WebPage minimal : `@type`, `identifier`, `url`, `name`).
En **entrée** (POST / PATCH), `isPartOf` accepte un **uuid ou slug** de la page parente.

Règles (validées par `Page.clean()` via `full_clean()`) :
- Un seul niveau de hiérarchie (la page parente ne peut pas elle-même avoir un parent).
- La page d'accueil (`est_accueil=True`) ne peut pas être sous-page.
- Une page ayant des enfants ne peut pas devenir sous-page.

Violation → **400** avec le message d'erreur du modèle.

**En PATCH** : `isPartOf: ""` (chaîne vide) ou `isPartOf: null` retire le parent (la page redevient top-level).

Exemple création avec parent :
```json
POST /api/v2/pages/
{
  "name": "Sous-page",
  "isPartOf": "slug-du-parent",
  "additionalProperty": [{"@type": "PropertyValue", "name": "slug", "value": "ma-sous-page"}],
  "hasPart": []
}
```

Exemple sortie avec parent :
```json
{
  "@type": "WebPage",
  "identifier": "...",
  "name": "Sous-page",
  "isPartOf": {
    "@type": "WebPage",
    "identifier": "...",
    "url": "/slug-du-parent/",
    "name": "Page parente"
  }
}
```

### Mapping Bloc → WebPageElement (schema.org)

```
@type              = "WebPageElement"
identifier         = uuid
additionalType     = type_bloc   ← champ pivot (ex: "SECTION", "IMAGES"…)
headline           = titre
alternativeHeadline = sous_titre
text               = texte : markdown pour TEXTE (gardé tel quel), HTML nettoyé par nh3 sinon
image              = en écriture : jamais une URL (cf. § Images) ; en lecture : URL ou ImageObject[]
position           = ordre dans la page
additionalProperty = PropertyValue[] pour tout le reste (voir ci-dessous)
```

Champs portés par `additionalProperty` (PropertyValue[]) :
`affichage`, `source`, `badge`, `bouton_label`, `bouton_url`, `bouton2_label`, `bouton2_url`,
`auteur_nom`, `auteur_role`, `points_gps`, `donnees_carte_figee`, `contenu`, `nombre_max`,
`embed_url`, `hauteur_px`. (`image_secondaire` et `auteur_photo` sont des fichiers : en
multipart seulement, cf. § Images.)
(`video` n'est PAS settable via l'API — cf. § Vidéo. Un `video` en additionalProperty
est silencieusement ignoré.)

Format PropertyValue : `{"@type":"PropertyValue","name":"<clé>","value":<valeur>}`.
`value` accepte string, nombre, booléen, liste ou objet JSON.

### Les types de blocs (additionalType)

8 types, organisés par intention ; la variation visuelle est portée par `affichage`
(dans `additionalProperty`), validé contre le type (`pages/blocs_catalogue.py:AFFICHAGES_PAR_TYPE`) :

| Type | Affichages |
|---|---|
| `SECTION` | `BANNIERE`, `TEXTE_IMAGE_GAUCHE`, `TEXTE_IMAGE_DROITE`, `TEXTE_VIDEO`, `MEDIA_ET_CARTES`, `CARTE`, `APPEL_ACTION`, `CITATION`, `EQUIPE`, `FRISE`, `RESSOURCES` |
| `TEXTE` | — (markdown) |
| `IMAGES` | `PLEINE_LARGEUR`, `VIGNETTE_TITRE`, `GRILLE`, `BANDE_LOGOS` |
| `INTEGRATION` | `VIDEO`, `WIDGET`, `NEWSLETTER` |
| `LIEU` | `VERTICAL`, `HORIZONTAL` |
| `FAQ`, `CARTE_FIGEE` | — |
| `LISTE` | — (`source` = `SOUS_PAGES`, `EVENEMENTS`, `COUPS_DE_MAIN`, `LIEUX_DU_RESEAU` ou `EVENEMENTS_DU_RESEAU`) |

- **`INTEGRATION` en `WIDGET`** : contenu intégré libre. `embed_url` (rendu seulement si
  l'hôte est autorisé par le superadmin ROOT) + `hauteur_px`.
- **`INTEGRATION` en `NEWSLETTER`** : formulaire d'inscription Ghost. `embed_url` =
  instance Ghost (data-site), `headline`/`alternativeHeadline` = titre/description.
- **`IMAGES` en `BANDE_LOGOS`** : bande de logos (images envoyées par
  `POST /api/v2/blocs/{uuid}/images/`, cf. § Images).

Les anciens types (HERO, PARAGRAPHE, GALERIE, IFRAME, etc., avant juillet 2026) sont
refusés : « Type de bloc inconnu ».

Les champs autorisés par type sont donnés par `GET /api/v2/pages/block-types/`
(source unique : `pages/blocs_catalogue.py`) — **toujours** interroger cet endpoint
plutôt que coder la liste en dur.

### Images

**Le serveur ne télécharge aucune URL.** Une image s'envoie toujours **en fichier**
(multipart). Toute autre forme (URL, liste d'ImageObject avec `contentUrl`, dict, texte à
la place du fichier) renvoie un **400** qui dit quoi faire. Spec :
`TECH_DOC/SESSIONS/PAGES/CHANTIER-09-images-sans-telechargement.md`.

**Image simple** (`image`, `image_secondaire`, `auteur_photo`) : en `multipart/form-data`
sur `POST /api/v2/pages/{uuid}/blocs/`, ou ensuite par `PATCH /api/v2/blocs/{uuid}/`.

**Galerie, Équipe, Ressources, images d'un article** : créer le bloc (JSON), puis envoyer
chaque image par **`POST /api/v2/blocs/{uuid}/images/`** (multipart : `image`, `caption`,
`url`, `keywords`). Blocs acceptés : IMAGES en `GRILLE` ou `BANDE_LOGOS`, SECTION en
`EQUIPE` ou `RESSOURCES`, TEXTE. L'image s'ajoute à la fin. Pour une bande de logos,
`url` rend le logo cliquable (schéma dangereux vidé). La réponse porte
`galerieReference` (`galerie:N`), à écrire dans le markdown d'un bloc TEXTE :
`![légende](galerie:N)`. Les images externes d'un markdown (`![x](https://…)`) ne sont
pas importées : elles restent servies par le site d'origine.

**Équipe et Ressources en JSON** : une SECTION en affichage `EQUIPE` ou `RESSOURCES`
reçoit ses éléments dans `image`, **sans `contentUrl`** :
`[{"@type":"ImageObject","caption":"Awa Diallo","keywords":"Coordination"}]`. Les photos
s'ajoutent ensuite par l'endpoint ci-dessus.

**Fichier accepté** : JPEG, PNG, GIF ou WebP, ≤ 10 Mo, ≤ 50 mégapixels. Le serveur lui
donne un nom aléatoire avec l'extension de son format réel.

**Vidéo** : utiliser le bloc **`INTEGRATION` en `VIDEO`** (`embed_url` = URL YouTube/Vimeo/PeerTube, rendu en iframe).
L'upload de fichier vidéo n'est **pas exposé** par l'API pour éviter d'héberger des fichiers lourds.
Le champ modèle `video` reste accessible via l'admin Django.

### Sécurité

- **Aucun téléchargement** : le serveur ne contacte jamais une URL fournie par le
  client (pas de SSRF possible par ce chemin). Les images arrivent en fichier.
- **Fichiers image** : format réel vérifié (JPEG, PNG, GIF, WebP), ≤ 50 mégapixels,
  nom choisi par le serveur (le nom et l'extension du client ne sont jamais gardés).
- **Neutralisation des champs lien** (`bouton_url`, `bouton2_url`, `embed_url`) :
  les schémas dangereux (`javascript:`, `data:`, `vbscript:`) sont vidés
  silencieusement à la création/édition (pas d'erreur, champ vide).
- **Sanitisation HTML** : `text` (WYSIWYG) est nettoyé par nh3 (whitelist de balises),
  rendu sûr côté serveur.
- **Slug réservé** : `admin`, `event`, `api`, etc. sont refusés à la création/édition (400).
- **Création atomique** : une erreur dans un bloc (image envoyée autrement qu'en
  fichier, slug réservé) annule toute la création — pas d'enregistrement partiel.
- **Isolation multi-tenant** : chaque clé ne voit que les pages de son propre tenant.

### Exemple de payload — création nested

```json
POST /api/v2/pages/
{
  "@context": "https://schema.org",
  "@type": "WebPage",
  "name": "Accueil",
  "additionalProperty": [
    {"@type": "PropertyValue", "name": "slug",   "value": "accueil"},
    {"@type": "PropertyValue", "name": "publie", "value": true}
  ],
  "hasPart": [
    {
      "additionalType": "SECTION",
      "headline": "Bienvenue",
      "alternativeHeadline": "Un lieu culturel coopératif",
      "additionalProperty": [
        {"@type": "PropertyValue", "name": "affichage", "value": "BANNIERE"}
      ]
    },
    {
      "additionalType": "TEXTE",
      "headline": "À propos",
      "text": "Un lieu culturel **coopératif**."
    },
    {
      "additionalType": "SECTION",
      "headline": "Venez nous voir",
      "additionalProperty": [
        {"@type": "PropertyValue", "name": "affichage",    "value": "APPEL_ACTION"},
        {"@type": "PropertyValue", "name": "bouton_label", "value": "Voir l'agenda"},
        {"@type": "PropertyValue", "name": "bouton_url",   "value": "/event/"}
      ]
    }
  ]
}
```

### Tests automatisés

```bash
docker exec -e API_KEY=dummy lespass_django poetry run pytest tests/pytest/test_pages_api.py -v
```

Tests (`tests/pytest/test_pages_api.py`) : CRUD page, catalogue block-types, ajout/édition/
suppression bloc, refus des images par URL, upload multipart, endpoint images de galerie,
validation des fichiers image (format, pixels, nom serveur), neutralisation XSS dans les
champs lien, isolation tenant, slug réservé, atomicité, et création des blocs
INTEGRATION (WIDGET avec hauteur_px, NEWSLETTER avec embed_url) et IMAGES en bande de
logos (logos cliquables `url`).

Comptabilité — closures, entries, chart of accounts (spec `TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-06-connecteurs-comptables/CHANTIER-06-A-api-comptable.md`)
- Read by an accounting software (Dolibarr, Paheko…) every night. Read-only (`GET` only).
- Permission: `ExternalApiKey.comptabilite` ("Comptabilité (lecture)"), mapped on basenames `closure` and `account`. The key alone is enough (`SemanticApiKeyPermission`, no "creator is still admin" check): the software runs at night without a human.
- **Exception to schema.org (deliberate)**: schema.org has no type for an accounting entry. Entries use the **French FEC column names** (`JournalCode`, `EcritureNum`, `CompteNum`, `Debit`, `Credit`…), the standard every French accounting software knows. Envelope fields are simple English camelCase.
- Amounts are **whole cents** (integers). Dates are ISO. No `ValidDate` in the JSON: entries arrive unlocked in the software (Dolibarr locks an entry whose ValidDate is filled).
- Entries are recomputed at every call with the venue's current chart of accounts: the software must import each closure **once** (keep its `uuid`).

Endpoints
- `GET /api/v2/closures/?after_number=<n>` → `{"results": [...]}`: the daily (J) closures to import, with sales, without the "reprise" J, numbered above `n`, by number. Not paginated. Cursor = the `number` of the last imported closure (never a date: the automatic J can be created late but dated earlier). `after_number` not a non-negative integer → 400.
- `GET /api/v2/closures/{uuid}/entries/` → `{"closure", "number", "accountingDate", "currency": "EUR", "amountUnit": "cent", "entries": [{"JournalCode", "JournalLib", "EcritureNum", "EcritureDate", "PieceRef", "PieceDate", "EcritureLib", "lines": [{"CompteNum", "CompteLib", "Debit", "Credit"}]}]}`.
- `GET /api/v2/closures/{uuid}/fec/` → the FEC file (`text/plain`, attachment), byte for byte the admin "FEC" button.
- `GET /api/v2/closures/{uuid}/sales/?after_number=<n>&limit=<m>` → `{"closure", "number", "accountingDate", "currency", "amountUnit", "results", "nextAfterNumber"}` (spec `CHANTIER-06-D-ventes.md`): the J's settled euro sales, split by TiBillet (`comptabilite/ventes_a_facturer.py`) into `orderedItem` (invoice lines at the sold price, `priceIdentifier` = the Dolibarr product's `ref_ext`), `invoicePayments`, `transfers` (top-ups, card emptyings) and `variousPayments` (offered top-ups, gift tokens taken back, payment gaps). Per account it equals the FEC. The key needs `comptabilite` **and** `sale` (`CleAvecLeDroitDesVentes`): `customer` publishes the buyer's uuid and **e-mail only**. Cursor = sale number; `limit` 1 to 1000 (default 500); `nextAfterNumber` null on the last page. Sales with nothing to write are skipped. 409 `unbalanced_entry` when a sale's payments do not cover its items.
- `GET /api/v2/accounts/` → `{"results": [{"accountNumber", "name", "active"}]}`: every account of the venue (inactive ones too: still used by exports), by number. Loads the default chart if the venue has none.

Refusals: `{"detail": sentence, "code": code}`
- 404 `not_exportable`: unknown uuid, weekly/monthly/yearly closure, J without sales, "reprise" J (same go-live rule as the admin FEC button, `comptabilite.tasks.refus_du_fec_avant_la_mise_en_service`). The software forgets it.
- 409 `missing_account` (an account or a journal is missing in the chart) or 409 `unbalanced_entry` (data altered after settlement; logged as an exception). The software retries later.

Tests: `tests/pytest/test_api_v2_comptabilite.py`, `tests/pytest/test_api_v2_ventes_comptables.py`, `tests/pytest/test_ventes_a_facturer.py` (dedicated schemas).

Catalogue for an accounting software — `GET /api/v2/products/?accounting=true` (spec `TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-06-connecteurs-comptables/CHANTIER-06-C-catalogue.md`)
- Read every night by Dolibarr in "items and sales" mode (TiBillet is only a sales front; Dolibarr keeps the books from its own invoices). No new route: the products route, its permission unchanged (`product` right). Dolibarr's key has the `product` AND `comptabilite` rights.
- Every product (published or not, archived or not), every price (archived included), sorted by name then uuid, **rendered in French** whatever `Accept-Language` (the ETag must not depend on the client).
- Accounting properties in `additionalProperty` (schema.org `PropertyValue`): `productType`, `posCategory`, `vatRate` / `vatRateError`, `accountingAccount` / `accountingAccountError`, `forAccountingSync`, `archived`; per offer `archived`, `soldByWeightOrVolume`. The rules live in `laboutik/plan_comptable.py` (`taux_de_tva_du_produit`, `compte_pour_produit`, `est_une_vente_pour_la_comptabilite`), shared with the register and the FEC — never copied here.
- `ETag` = sha256 of the rendered JSON; `If-None-Match` equal (weak `W/` accepted) → 304 without body.

Tests: `tests/pytest/test_api_v2_catalogue_comptable.py` (dedicated schema).

Bénévolat — tasks, plannings, needs, sign-ups (spec `TECH_DOC/SESSIONS/TODO/BENEVOLAT-planning-besoins.md` §6 bis, light version)
- Permission: `ExternalApiKey.volunteering` ("Bénévolat"), mapped on the four basenames `volunteertask`, `volunteerplanning`, `volunteerneed`, `volunteersignup`. Without it: 403. Code: `api_v2/views_benevolat.py`, `api_v2/serializers_benevolat.py`.
- `identifier` = the uuid, everywhere. A planning is also found by its slug (`/api/v2/volunteer-plannings/bar-novembre/`), like pages.
- Mapping:
  - `TacheBenevole` → `DefinedTerm` (`name`, `description`). DELETE of a task still used by a need → 409.
  - `PlanningBenevole` → `EventSeries`. Writable: `name`, `description`, and in `additionalProperty`: `slug`, `published`, `delaiDesinscriptionHeures`. `published` is the admin's "Actif" switch: it drives the public page AND, for a weekly planning (set in the admin), the automatic creation of needs. **Read-only** (set in the admin): `requiredMembershipPlans` (uuids of membership products), `closingCalendar` (Calendar id). Counters `placesCouvertes`, `placesSouhaitees`, `renforts`, `creneauxVides` (upcoming needs). `subEvent` (its needs) on retrieve only. Reserved slugs: `besoin`, `desistement`.
  - `BesoinBenevole` → `Event` with `additionalType: "Volunteering"`, `superEvent` (planning), `about` (task), `remainingAttendeeCapacity`, `attendee` (first names only), `additionalProperty`: `nombreSouhaite`, `nombreInscrits`, `renforts`, `fermeture` (closure label or null).
  - `InscriptionBenevole` → `RsvpAction` with `object` (the need), `agent` (`email`, `givenName`, `familyName`: the key belongs to the venue team), `startTime`, `additionalProperty`: `inscritPar`, `rappelEnvoyeLe`.
- Dates of a need: the model stores day + local hours without timezone. `startDate` = a date only (whole day, no `endDate`) or a datetime (`endDate` required). No offset = venue local time; with an offset = converted to the venue timezone. The end is the same day (after the start) or the next day (before the start, e.g. 21:00 → 00:00); otherwise 400. Output carries the venue offset (`2026-11-06T21:00:00+01:00`). A need on a closed day is accepted, with `fermeture` filled.
- Sign-up creation = the team sign-up rules: account created if missing (inactive, attached to the venue, no login mail), first/last name written only if empty; missing in the account AND in the request → 400 and nothing is created; planning published and need not past, else 400; no membership check; `inscritPar` = the key's user. **201** when created, **200** with the existing sign-up when replayed. On creation the person gets "L'équipe vous a inscrit·e" with the signed "Je ne peux plus venir" link. DELETE: anytime, no mail. No PATCH.
- Lists are wrapped in `{"results": [...]}`, not paginated. Needs: `?planning=`, `?task=`, `?dateFrom=`, `?dateTo=` (past needs included). Sign-ups: `?need=`, `?planning=`.
- Not in the API (light version, D24): repeating needs (admin only), sign-up filters by email or date, writing memberships or closing calendar.

Tests: `tests/pytest/test_benevolat_api.py`.
