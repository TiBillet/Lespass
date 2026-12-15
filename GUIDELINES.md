# Guidelines TIBILLET

## Projet

**Lespass** est un moteur de billetterie, d'adhesion et de gestion de budget contributif. 
C'est une brique de l'ecosysteme TiBillet (avec LaBoutik pour la caisse/cashless et Fedow pour le portefeuille federe). 
Fabrique par la Cooperative Code Commun, licence AGPLv3.

Stack : Django 4.2, Python 3.11, Django REST Framework, PostgreSQL 13, Redis, Memcached, Celery, Poetry, Docker.

## A lire d'abord — humains et agents IA

Ce fichier est **le point d'entree unique** du projet, pour les humains comme pour les agents IA.
Il n'y a pas de `AGENTS.md` ni de `CLAUDE.md` : tout est ici, ou dans les fichiers vers lesquels
il renvoie.

| Besoin | Ou regarder |
|---|---|
| Conventions de code, architecture, commandes | ce fichier |
| API v2 (schema.org / JSON-LD) | `api_v2/GUIDELINES.md` |
| Budget contributif (`crowds`) | `crowds/README.md` |
| Lancer les tests | `tests/README.md` |
| Mettre a jour la production | [Mettre a jour la production](#mettre-a-jour-la-production) |
| Ecrire un test | `tests/PIEGES.md` — lire son sommaire, puis chercher par mot-cle |
| Specs et plans des chantiers | `TECH_DOC/SESSIONS/` — voir [Specs et plans](#specs-et-plans--tech_docsessions) |
| Journal des changements | `CHANGELOG/` — voir [CHANGELOG](#changelog--un-fichier-par-chantier) |
| Skills pour agents IA | `TECH_DOC/SKILLS/` — voir [Agents IA](#agents-ia) |

## Agents IA

### Git — regle absolue

> **Tu es un agent IA : ne realise jamais d'operation git sans poser la question a ton
> superviseur humain.**
>
> **Surtout, jamais de `Co-Authored-By`**, ni aucune mention d'un agent ou d'une IA, dans un
> commit ou une pull request. **On ne veut voir que des humains dans les contributeurs !**

### Skills

Le depot fournit des skills (format `SKILL.md`) dans `TECH_DOC/SKILLS/` :

| Skill | Quand l'utiliser |
|---|---|
| `djc` | Avant d'ecrire du code applicatif : Django + HTMX, FALC, ViewSets, serializers, i18n, accessibilite, CHANGELOG |
| `unfold` | Avant de toucher a l'admin (`Administration/`) |
| `tibillet-test` | Pour lancer les tests et diagnostiquer un echec |
| `tibillet-api` | Pour creer des ressources par l'API v2 |
| `i18n-translate` | Pour les traductions `.po` |

Installation (liens symboliques, une fois par poste) : `TECH_DOC/SKILLS/README.md`.
Si ton agent ne sait pas charger un skill, **lis directement `TECH_DOC/SKILLS/djc/SKILL.md`**
avant d'ecrire du code.

### Conteneur et worktrees

- `poetry`, `ruff` et `pytest` se lancent **toujours dans le conteneur**
  (`docker exec lespass_django poetry run ...`). Voir la section Linter : depuis l'hote, ils
  detruisent l'environnement du conteneur.
- Le conteneur monte le **dossier principal** du depot. Dans un worktree git,
  `docker exec ... pytest` teste le code du dossier principal, pas celui du worktree :
  des tests verts y sont trompeurs.

## FALC — Principe fondamental

**FALC = Facile A Lire et Comprendre.** C'est LA regle numero un du projet.

Ce projet est un commun numerique cooperatif. Le code doit etre lisible par des developpeurs non-experts. Concretement :

- **Noms de variables explicites et verbeux.** La longueur n'est pas un probleme.
- **Commentaires bilingues FR/EN** qui expliquent le *pourquoi*, pas le *quoi*.
- **Preferer les boucles `for` simples** aux comprehensions complexes. Le verbeux > le malin.
- **Phrases courtes, mots simples** dans les commentaires et les docstrings.
- **Pas de sucre syntaxique qui masque la logique.** On veut voir ce qui se passe. Eviter les abstractions magiques, les decorateurs complexes, les metaclasses. Le code doit se lire de haut en bas sans devoir aller fouiller dans 5 fichiers.

## Architecture — Choix deliberes

### Controleurs : `viewsets.ViewSet` (pas ModelViewSet)

On utilise `viewsets.ViewSet` de DRF comme controleur, y compris pour les vues qui rendent du HTML.
**Pas de `ModelViewSet`** : c'est trop de magie cachee. On ecrit explicitement `list()`, `retrieve()`, `create()`, etc.
Si besoin de route supplémentaire, on utilise les actions `@action()`.

Les ViewSets retournent soit :
- Des **templates Django** (pages completes ou partiels HTMX) pour l'UI
- Du **JSON** uniquement pour l'API v2 (`api_v2/`)

Exemple type (module `crowds`) :
```python
class InitiativeViewSet(viewsets.ViewSet):
    authentication_classes = [SessionAuthentication]
    permission_classes = [permissions.AllowAny]

    def list(self, request):
        # ... queryset explicite, pas de get_queryset() magique
        return render(request, "crowds/views/list.html", context)

    def retrieve(self, request, pk=None):
        initiative = get_object_or_404(Initiative, uuid=pk)
        return render(request, "crowds/views/detail.html", context)

    @action(detail=True, methods=["POST"])
    def vote(self, request, pk=None):
        # ... retourne un partiel HTMX
        return render(request, "crowds/partial/votes_badge.html", context)
```

### Validation : `serializers.Serializer` (pas de Django Forms)

**On n'utilise pas les forms Django.** Chaque input est valide par un `serializers.Serializer` de DRF.
Pas de `ModelSerializer` sauf dans `api_v2/` pour les endpoints JSON semantiques.

### Frontend : HTMX + Bootstrap 5

- **Rendu cote serveur uniquement.** Les vues retournent du HTML (pages completes ou partiels). Pas de JSON pour l'UI.
- **HTMX** pour les interactions dynamiques : `hx-get`, `hx-post`, `hx-target`, `hx-swap`, `hx-push-url`.
- **Bootstrap 5** pour le style et la grille.
- **Minimal JavaScript.** JS seulement pour les toasts SweetAlert2 et les petites interactions.
- **Anti-blink** : navigation liste/detail via `hx-target="body"` + `hx-swap="innerHTML"` pour ne pas recharger le `<head>`.
- **Toujours conserver `href`/`action`** pour le repli sans JS.
- **CSRF** : `hx-headers='{"X-CSRFToken": "{{ csrf_token }}"}'` sur le `<body>`.
- **i18n** : `{% translate %}` / `gettext` pour tout texte visible. **Texte source en français par defaut** : le libelle ecrit dans `{% translate "..." %}` / `_()` est en FR ; la traduction EN est generee *depuis* le FR (jamais l'inverse). Ne plus creer de nouveaux msgid en anglais. (Du code ancien a encore des msgid EN : ne pas les convertir hors session.)

### Loading overlay (extension `loading-states`)

L'extension HTMX `loading-states` gere l'overlay de chargement pendant les navigations.
Active sur `<body>` via `hx-ext="loading-states"`.

**Principe :** un overlay frosted glass (flou gaussien + voile sombre) apparait uniquement si la requete dure plus de `loading_delay` ms (defaut : 400ms). Les requetes rapides ne declenchent rien.

- **Overlay** : `reunion/loading.html` — inclus dans `base.html` et `headless.html`
- **Delai configurable** : variable `loading_delay` dans `get_context()` (views.py), injectee via `{{ loading_delay|default:'400' }}`
- **Declenchement** : attribut `data-loading-target="#tibillet-spinner"` sur le conteneur parent des liens de navigation
- **Scope** : ne jamais mettre `data-loading-target` sur un conteneur qui contient des formulaires (`hx-post`). Scoper au plus pres des liens de navigation.

Attributs utilises :
- `data-loading-class="active"` — sur le spinner, ajoute une classe CSS (permet les transitions)
- `data-loading-delay="{{ loading_delay|default:'400' }}"` — debounce, pas de blink si requete rapide
- `data-loading-target="#tibillet-spinner"` — sur les conteneurs de liens, pointe vers l'overlay
- `data-loading-disable` — desactive un bouton pendant la requete (utile pour les formulaires)

```html
<!-- Conteneur de liens de navigation — scope du spinner -->
<nav data-loading-target="#tibillet-spinner" data-loading-delay="{{ loading_delay|default:'400' }}">
    <a href="/event/" hx-get="/event/" hx-target="body" hx-push-url="true">Agenda</a>
</nav>

<!-- NE PAS faire : data-loading-target sur un conteneur avec des formulaires -->
<div data-loading-target="#tibillet-spinner">  <!-- MAUVAIS -->
    <form hx-post="/save/">...</form>  <!-- Le spinner va se declencher ici aussi -->
</div>
```

Regle CSS requise (deja dans `loading.html`) :
```css
[data-loading] { display: none; }
```

Pattern HTMX pour les toasts (reponses partielles) :
```python
# Cote controleur : utiliser HX-Trigger + django.messages
messages.add_message(request, messages.SUCCESS, _("Action reussie !"))
payload = [{"level": m.level_tag, "text": str(m)} for m in get_messages(request)]
response = render(request, "mon/partial.html", context)
response["HX-Trigger"] = json.dumps({"toast": {"items": payload}})
return response
```

### Templates

- Etendre la base du skin (`reunion/base.html`, `faire_festival/base.html`, etc.)
- Factoriser en partiels (`partial/*.html`) pour les blocs HTMX reutilisables.
- Multi-skin : chaque skin est un dossier dans `BaseBillet/templates/<skin_name>/`.

## Multi-Tenancy (django-tenants)

Base PostgreSQL unique avec isolation par schema. Chaque lieu/organisation a son propre schema.

- **Apps partagees** (schema public) : `Customers`, `AuthBillet`, `Administration`
- **Apps tenant** (schema par tenant) : `BaseBillet`, `ApiBillet`, `api_v2`, `PaiementStripe`, `fedow_connect`, `crowds`...
- Routage URL : `TiBillet/urls_public.py` (domaine racine) vs `TiBillet/urls_tenants.py` (sous-domaines)
- Cache tenant-aware via `django_tenants.cache.make_key`
- Migrations : `python manage.py migrate_schemas --executor=multiprocessing`

## Modules principaux

| Module | Role |
|--------|------|
| `BaseBillet` | Coeur : modeles Event, Product, Offering, Reservation, Membership, Sale + vues templates |
| `Administration` | Admin Django (django-unfold). Fichier principal : `admin_tenant.py` |
| `AuthBillet` | Modele User custom (TibilletUser), auth, OAuth2/SSO |
| `seo` | **SHARED_APPS.** Cache cross-tenant pour landing publique, explorer, sitemap-index. Source unique pour le widget Leaflet (JS+CSS+widget+data builder) partage entre `/explorer/` public et `/federation/` tenant. |
| `api_v2` | API semantique schema.org/JSON-LD (voir `api_v2/GUIDELINES.md`) |
| `ApiBillet` | API REST legacy (v1) |
| `PaiementStripe` | Webhooks Stripe, paiements, abonnements, remboursements |
| `fedow_connect` | Client API Fedow (tokens SSA, monnaie locale/temps) |
| `crowds` | Financement participatif avec contribution adaptive/cascade (voir `crowds/README.md`) |
| `Customers` | Modeles Client/Domain pour django-tenants |
| `wsocket` | Django Channels / WebSocket |

### Couplage seo ↔ BaseBillet

`seo` (SHARED_APPS) et `BaseBillet` (TENANT_APPS) s'importent mutuellement (imports
locaux pour eviter les cycles au load). Pattern bidirectionnel assume :

- `BaseBillet.views::FederationViewset` importe `seo.services`, `seo.models`,
  `seo.views_common` (pour acceder au SEOCache cross-tenant).
- `seo.services::build_tenant_config_data` importe `BaseBillet.models.Configuration`
  (pour lire la config singleton de chaque tenant).
- `seo.views_common::humans_txt` importe `BaseBillet.views_humans` (reuse du
  parseur de fichier VERSION).

Les imports sont LOCAUX (dans la methode, pas au load time du module) pour
eviter les ImportError au demarrage. Si `seo/` doit etre extrait en
microservice un jour, ces 3 imports sont les points a casser.

### App `seo/` — points cles techniques

- **SEOCache** est une table dans le schema `public`. Lecture depuis n'importe
  quel tenant. Rafraichi par le Celery task `seo.tasks.refresh_seo_cache`
  toutes les 4h.
- **Cache 2 niveaux** : Memcached L1 (TTL 4h) + DB L2 fallback via
  `seo.views_common::get_seo_cache(cache_type, tenant_uuid=None)`.
- **Widget explorer** (carte Leaflet + liste filtree) : source unique dans
  `seo/templates/seo/partials/explorer_widget.html` + `seo/static/seo/explorer.{js,css}`,
  utilisee par `/explorer/` public ET `/federation/` tenant via 2 wrappers
  triviaux.
- **JS IIFE encapsule** : `seo/static/seo/explorer.js` n'expose rien sur
  `window`. Event delegation, garde-fous `try/catch`, i18n via `data-i18n-*`
  sur `#explorer-root`.
- **Vendor Leaflet** : `seo/static/seo/vendor/leaflet/` (plus de CDN externe
  en prod, pour la stabilite et la confidentialite).

### JSON-LD dans les templates — utiliser `json_for_html()`

**Pattern obligatoire pour tout JSON injecte dans `<script type="application/ld+json">`** :

```python
from seo.views_common import json_for_html
context = {"my_json_ld": json_for_html(my_json_ld_dict)}
```

```django
<script type="application/ld+json">{{ my_json_ld|safe }}</script>
```

`json_for_html()` translate `<`, `>`, `&` en sequences unicode (`<>&`).
Equivalent semantique pour un parser JSON, mais ne casse pas le HTML parent. Cas
d'usage : si un admin tenant met `</script>` dans son nom d'organisation,
le JSON-LD passe par le SEOCache et se retrouve dans la page des voisins. Sans
echappement, le `</script>` interieur ferme prematurement la balise script
→ vecteur XSS.

**Pour les donnees JSON cote JavaScript** (consommees par `JSON.parse()` ou
`fetch`), utiliser `{{ data|json_script:"my-id" }}` qui fait le meme job
nativement et expose les donnees via `document.getElementById('my-id').textContent`.

### Reverse proxy HTTPS — `SECURE_PROXY_SSL_HEADER`

Le projet tourne derriere Traefik qui termine TLS et forwarde en HTTP au
container Django. Sans `SECURE_PROXY_SSL_HEADER`, `request.scheme = 'http'`
et tous les `request.build_absolute_uri()` retournent `http://...`. Le
reglage `SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')`
permet a Django de detecter HTTPS via le header forwarded par Traefik
(active par defaut en mode HTTPS auto).

**Consequence** : canonical URLs, JSON-LD, et tous les liens generes avec
`request.build_absolute_uri()` sont en `https://`. Important pour le SEO.

## API v2 (api_v2/)

Vocabulaire schema.org avec champs JSON-LD. Voir `api_v2/GUIDELINES.md` pour le mapping complet.

- Auth : header `Authorization: Api-Key <key>`
- Endpoints : `/api/v2/events/`, `/api/v2/postal-addresses/`, `/api/v2/products/`, etc.
- OpenAPI maintenu manuellement dans `api_v2/openapi-schema.yaml`
- Ici on utilise `viewsets.ViewSet` aussi, mais les reponses sont du JSON semantique.

## Commandes de developpement

**Lancer le serveur en arriere-plan depuis un terminal :**

```bash
# Lance dans le terminal actuel ET garde un trace dans un fichier de log : 
docker exec lespass_django poetry run python /DjangoFiles/manage.py runserver 0.0.0.0:8002 2>&1 | tee /DjangoFiles/logs/runserver.log
```

Les logs du serveur (tracebacks, requetes) sont ecrits dans un fichier temporaire :

**Pour que le mainteneur suive les logs en temps reel dans un terminal PyCharm :**
```bash
tail -f logs/runserver.log
```


```bash
# Demarrer la stack
docker compose up -d

# Commandes Django dans le conteneur
docker exec lespass_django poetry run python manage.py <commande>

# Migrations multi-tenant
docker exec lespass_django poetry run python manage.py migrate_schemas --executor=multiprocessing

# Collectstatic
docker exec lespass_django poetry run python manage.py collectstatic --no-input

# i18n
docker exec lespass_django poetry run django-admin makemessages -l fr
docker exec lespass_django poetry run django-admin makemessages -l en
docker exec lespass_django poetry run django-admin compilemessages

# Celery (lance via docker-compose, commande pour reference)
poetry run celery -A TiBillet worker -l INFO -B --concurrency=6
```

## Tests

**Source de verite : `tests/README.md`** (suites, commandes, politique Stripe,
migration TS→Python).

**Pieges : `tests/PIEGES.md` — a lire avant d'ecrire un test.** Le fichier est long (plusieurs
milliers de lignes) : ne pas le lire d'une traite. Lire son **sommaire** (en tete du fichier),
puis chercher par mot-cle et ne lire que la section utile :

```bash
grep -n '^### ' tests/PIEGES.md            # tous les titres de section
grep -n -i 'schema_context' tests/PIEGES.md  # un mot-cle
```

Un piege nouveau se documente dans `tests/PIEGES.md` **et** s'ajoute a son sommaire.

### Lancer les suites : `make`

La suite se lance via `make` (logique : `scripts/lancer_tests.sh`) ; `make help` liste
toutes les commandes et les familles E2E. Les tests qui appellent le vrai Stripe (mode
test) tournent a chaque fois : aucun test n'est ignore, ce qui ne peut pas tourner ECHOUE.

```bash
make test          # Python — modeles, vues, API, paiements Stripe reels compris
make e2e           # E2E navigateur — Playwright, exige `stripe listen`
make e2e-visible adhesion   # une famille E2E, dans un Chromium visible (liste : make help)
make coverage      # pytest + couverture du code (total + rapport HTML dans htmlcov/)

make test ARGS="tests/pytest/test_stripe_refund.py -k panier"   # cibler
make e2e-visible LENTEUR=1500 ARGS="tests/e2e/test_panier_flow.py"   # suivre pas a pas (ms entre deux actions)
make coverage FICHIERS="BaseBillet/services_panier.py"   # detail ligne a ligne de ces fichiers
```

Les deux suites exigent le serveur live (le script le verifie) : une partie des
tests l'appelle en HTTP.

**Prerequis de `make e2e` et `make e2e-visible`** : le serveur Django tourne derriere Traefik
(alias `rsp` — `manage.py runserver` en mode daphne, requis
pour les WebSockets), et Chromium est installe dans le conteneur :

```bash
# Le venv Poetry n'est pas /DjangoFiles/.venv : on demande son chemin a Poetry.
VENV=$(docker exec lespass_django poetry env info -p)
docker exec -u root lespass_django "$VENV/bin/playwright" install-deps chromium
docker exec lespass_django poetry run playwright install chromium
```

**Ordre conseille** : lancer les E2E **avant** pytest. Les E2E creent de vraies
ventes dans le tenant de developpement, qu'un test pytest comptant large peut
ramasser.

Un seul fichier, sans `make` :

```bash
docker exec lespass_django poetry run pytest tests/pytest/test_events_list.py -qs
```

Carte Stripe test : `4242 4242 4242 4242`, nom : Douglas Adams, exp : 12/42, CVC : 424.

### Regles d'ecriture des tests

1. **Atomique** : un test = un comportement precis.
2. **Verbeux** : noms de fonctions longs et clairs.
3. **Bilingue** : commentaires FR + EN.
4. **FALC** : mots simples.
5. **Incremental** : d'abord comprendre la structure (curl), ensuite ecrire le test.

## Linter (ruff) — les deux commandes sont dangereuses, pour des raisons differentes

**Toujours dans le conteneur.** Le projet est bind-monte et le `.venv` est PARTAGE entre l'hote
et le conteneur : lancer `poetry` / `ruff` / `pytest` **depuis l'hote** fait recreer le
virtualenv par Poetry et **detruit l'environnement du conteneur** (Django disparait, le serveur
tombe).

```bash
docker exec lespass_django poetry run ruff check --fix /DjangoFiles/<fichier>.py
docker exec lespass_django poetry run ruff format /DjangoFiles/<fichier>.py
```

### `ruff format` : JAMAIS sur un fichier pre-existant

Il reformate le fichier **entier** — indentation, guillemets, sauts de ligne — sur des milliers
de lignes que personne n'a ecrites dans la session. Reserve aux fichiers **neufs**.

### `ruff check --fix` : il SUPPRIME les imports a effet de bord

> ⚠️ **Cette regle disait longtemps que `--fix` etait « sans danger ». C'etait FAUX**, et ca a
> casse le projet le 2026-07-13.

Un **import a effet de bord** est un import dont le seul but est d'**executer** le module :

```python
from Administration.admin import (products, prices)   # lance les @admin.register(...)
```

Le nom importe n'est jamais reference. Ruff le voit donc comme mort (**F401**) et `--fix` le
supprime. **L'enregistrement disparait, en silence.**

**Ce qui s'est passe :** `--fix` a supprime cet import de `Administration/admin_tenant.py`.
`ProductAdmin` n'etait plus enregistre → `admin.E039` → **Django refuse de demarrer**, le serveur
tombe, et **319 tests partent en erreur** — non pas parce qu'ils testaient l'admin, mais parce
que la fixture `conftest.py` appelle `manage.py test_api_key`, qui ne bootait plus. Le symptome
etait a des kilometres de la cause.

**Ne jamais compter sur le `# noqa: F401`** : rien ne garantit que tous les imports a effet de
bord soient proteges. A l'audit, le projet avait **141 imports F401 « fixables »** et **aucune
configuration ruff**.

**Les deux parades, en place depuis :**

1. **`pyproject.toml`** — `[tool.ruff.lint.per-file-ignores]` : F401 est ignore sur
   `admin*.py`, `admin/*.py`, `apps.py`, `signals.py`, `triggers.py`, `settings.py`,
   `__init__.py`. **Ruff ne peut plus y toucher.**
2. **`tests/pytest/test_django_system_checks.py`** — la suite echoue **immediatement** si un
   enregistrement d'admin disparait. C'est le filet : il transforme une panne silencieuse en
   test rouge.

**La regle qui reste, malgre ces parades :** apres **tout** `ruff --fix`, lancer
`manage.py check` **et la suite complete** — pas seulement les tests du domaine touche. Et si un
`--fix` produit un diff qui deborde de la session : **le signaler**, ne jamais rollback avec git.

## Accessibilite et themes

- `aria-label` pour les groupes d'info, `visually-hidden` pour decrire les valeurs.
- Ne pas encoder de texte dans les icones; elles sont decoratives (`aria-hidden="true"`).
- Utiliser les classes Bootstrap (`text-body`, `text-muted`, `bg-body-tertiary`, etc.) pour respecter clair/sombre.

## Anti-patterns (a eviter)

- **Reponses JSON pour piloter l'UI** — preferer HTML + `HX-Trigger` pour les toasts.
- **Swapper `html`/`head`** — provoque des clignotements et recharge les assets.
- **JS volumineux** pour des comportements que HTMX gere nativement.
- **ModelViewSet / ModelSerializer** pour les vues templates — trop de magie cachee.
- **Django Forms** — on utilise les serializers DRF.
- **Comprehensions complexes et one-liners** — preferer le code verbeux et lisible.
- **Decorateurs/metaclasses qui cachent la logique** — le code doit se lire lineairement.
- **`json.dumps()` dans un template `<script type="application/ld+json">`** —
  caracteres `< > &` non echappes, vecteur XSS si l'input vient de la DB.
  Utiliser `seo.views_common.json_for_html()` ou `{{ data|json_script:"id" }}`
  (voir section "JSON-LD dans les templates" plus haut).
- **CDN externes pour assets prod** (unpkg.com, cdnjs, jsDelivr, etc.) —
  fragile (dependance externe), tracking tiers possible. Vendoré dans
  `*/static/*/vendor/*/` (ex: `seo/static/seo/vendor/leaflet/`).
- **Globals JavaScript** (`var foo = ...` au top-level d'un fichier JS) — pollue
  `window`, conflit possible avec d'autres scripts. Encapsuler dans une IIFE
  `(function(){ 'use strict'; ... })();` (pattern utilise dans
  `seo/static/seo/explorer.js`).
- **Inline `onclick="..."`** dans des strings construits cote JS — fragile,
  casse avec CSP stricte, dur a tester. Utiliser event delegation sur un
  conteneur parent.
- **`setTimeout(..., N)` avec un delai magique** pour attendre un event
  (animations, transitions) — flaky en CI lent. Preferer les events natifs
  (`animationend`, `transitionend`, etc.) avec fallback timer reduit.

## CHANGELOG — un fichier par chantier

Chaque fonctionnalite, correction ou changement notable produit **un fichier** dans `CHANGELOG/`.
Ce fichier sert deux lecteurs : le resume de ce qui a change, et la fiche « comment verifier a
la main ».

- **Nom :** `CHANGELOG/AAAA-MM-JJ-slug.md` — date du jour + slug court et parlant
  (`newsletter-sommaire-ancres`). Un chantier sur plusieurs jours : on **edite le meme
  fichier**, on ne le renomme pas.
- **Quand :** en meme temps que le code, pas apres.
- **Bilingue FR/EN** pour l'entete (titre, Quoi, Pourquoi). Les tests manuels peuvent rester
  en francais.
- **Migration :** toujours renseigner Oui ou Non.
- **Refactoring sans impact utilisateur :** creer quand meme le fichier, avec la mention
  « Refactoring interne / Internal refactoring ».
- **Capture d'ecran :** tout changement visible a sa capture, rangee dans
  `CHANGELOG/images/AAAA-MM-JJ-slug/` et affichee dans le fichier en chemin relatif. Donnees
  personnelles floutees.
- **Documentation :** l'entete pointe la page de doc concernee, sur
  `https://doc.tibillet.coop/` (EmDash), et une section `### Documentation` dit en une ou deux
  phrases ce qui y a change (premier paragraphe, en francais). La page est mise a jour si le
  changement la rend fausse ou incomplete. `make release` reprend ces lignes, la ligne « Quoi »
  et la premiere capture dans les notes GitHub et l'annonce Discord (`make check-release` pour
  voir le resultat). Detail (acces MCP/CLI, edition sans casser la page) : skill `djc`, section
  « CHANGELOG Workflow ».
- Pas de gros `CHANGELOG.md` unique : l'ordre chronologique vient du prefixe date et de
  `git log`.

Format :

```markdown
# Titre FR / Title EN

**Date :** 2026-07-15
**Migration :** Non   (si Oui : nom de la migration + commande)
**Documentation :** https://doc.tibillet.coop/docs/<slug-de-la-page>

## Resume / Summary
**Quoi / What :** description courte de ce qui a change.
**Pourquoi / Why :** raison du changement.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `module/file.py` | Description courte |

---

## Comment tester (a la main) / Manual test
### Test 1 — scenario nominal
1. Etape 1
2. Verification attendue

### Test 2 — cas limites
...
```

Le `---` separe les deux publics : au-dessus le resume, en dessous la verification a la main.

## Specs et plans — `TECH_DOC/SESSIONS/`

Les specs et plans d'implementation vivent dans `TECH_DOC/SESSIONS/<SUJET>/`.

- **Un dossier par app Django ou par sujet transverse**, nom en MAJUSCULES
  (`COMPTABILITE/`, `BOOKING/`, `MODE_EDITION_CAISSE/`).
- C'est un **hub permanent** : il garde tous les chantiers passes et futurs du sujet. On ne
  le jette pas a la fin d'une session.
- **Avant de travailler sur un sujet, lire son `INDEX.md`** : il donne l'etat des chantiers,
  les decisions prises et les liens vers les specs.

Contenu d'un hub :

| Fichier | Role |
|---|---|
| `INDEX.md` | Point d'entree : decisions, tableau des chantiers (numero, statut, spec) |
| `SPEC.md` | Spec du chantier 01 (premier chantier du sujet) |
| `CHANTIER-NN-slug.md` | Spec des chantiers suivants (`CHANTIER-02-imports-fec.md`) |

Nouveau sujet : creer le dossier avec `INDEX.md` et `SPEC.md`. Nouveau chantier sur un sujet
existant : ajouter `CHANTIER-NN-slug.md` et une ligne dans le tableau de l'`INDEX.md`.

## Mettre a jour la production

Le code arrive en production en deux temps : une **release** (l'image Docker du commit,
construite sur la machine du mainteneur et poussee sur Docker Hub), puis la **mise a jour**
du serveur, sans coupure : migration dans un conteneur jetable pendant que l'ancien code
sert, puis workers gunicorn remplaces un par un. Sans migration a faire, `make update` prend
la voie courte : pas besoin de release, une a deux minutes.

```bash
# Machine du mainteneur : main pousse, VERSION incremente sur main (docker login fait)
make release                 # construit origin/main, quelle que soit la branche courante, et pousse :latest et :$VERSION
REFAIRE_LA_BASE=1 make release   # idem en reconstruisant tout (systeme, venv)

# Nouveau serveur, une fois : .env (secrets generes, valeurs A_REMPLIR), dossiers, controles
make env                     # relancable : ne remplace jamais un .env existant, refait les controles

# Serveur de production, dans byobu, a toute heure (attend la fin d'une sauvegarde en cours)
make update                  # met la prod a jour sur le dernier commit pousse
make update MIGRER=1         # force la migration (MIGRER=0 la saute ; EXECUTEUR=standard : un lieu apres l'autre)
make update COMPLET=1        # sans migration, passe quand meme par l'image de la release
make update_nuit             # programme make update a 02:05 avec at, cible figee maintenant (memes variables)
```

`make update` s'arrete avant de toucher a quoi que ce soit si les dependances, le
`dockerfile`, le compose, supervisor ou nginx ont change : c'est alors une « grosse mise
a jour », avec une coupure planifiee. Le journal de chaque passage est dans
`logs/mise_a_jour_*.journal`. Detail (verrou avec la sauvegarde, grosse mise a jour, retour en
arriere) : `TECH_DOC/SESSIONS/DEPLOIEMENT/SPEC.md`.

## Docker

| Conteneur | Role | Port |
|-----------|------|------|
| `lespass_django` | Django : `runserver` lancé à la main (`rsp`) en dev, Gunicorn + Daphne en prod ; Celery worker + Beat sous supervisor (dev et prod) | 8002 |
| `lespass_postgres` | PostgreSQL 13 | 5432 (interne) |
| `lespass_redis` | Redis 7.2 (broker) | — |
| `lespass_memcached` | Memcached 1.6 (cache) | — |
| `lespass_nginx` | Nginx reverse proxy | 80 |

Reseau externe `frontend` (pour Traefik). Acces : `https://lespass.tibillet.localhost`. Auto-login admin quand `DEBUG=1` et `TEST=1`.

## Stripe en dev

```bash
stripe listen --forward-to https://tibillet.localhost/api/webhook_stripe/ --skip-verify
```

## Git

- **Humains :** avant d'ouvrir une pull request, venez en parler sur
  [Discord](https://discord.gg/ecb5jtP7vY) : on construit ensemble.
- **Agents IA :** voir [Git — regle absolue](#git--regle-absolue). Ne realise jamais
  d'operation git sans poser la question a ton superviseur humain, et **jamais de
  `Co-Authored-By`**.

## Check‑list avant merge

- [ ] Toutes les interactions renvoient du HTML (partials) — pas de JSON UI.
- [ ] Pas de « blink »: navigations `body` et swaps ciblés.
- [ ] Recherche/pagination/tag OK, URLs mises à jour (`hx-push-url`).
- [ ] FALC: libellés simples, pictos, contrastes, aides d’accessibilité.
- [ ] i18n: tous les labels dans `{% translate %}`.
- [ ] Sécurité: droits des actions, CSRF OK.
- [ ] Admin: URLs fonctionnelles dans Unfold.
