# Pieges documentes — Lespass (TiBillet)

**A lire AVANT d'ecrire un nouveau test.** Lecons apprises pendant le developpement.
Chaque piege a ete rencontre en situation reelle et documente pour eviter de le repeter.

Source : extraits de `tests/README.md` + ajouts session cascade multi-asset (2026-04-08).

---

## Sommaire

**Ce fichier est long : ne le lisez pas d'une traite.** Reperez le theme ci-dessous, puis lisez
seulement la section utile. Pour chercher un mot-cle :

```bash
grep -n '^### ' tests/PIEGES.md              # tous les titres de section, avec leur ligne
grep -n -i 'schema_context' tests/PIEGES.md  # un mot-cle
```

Le fichier est range par date d'ajout, pas par theme : un meme theme a des sections a plusieurs
endroits. **Un nouveau piege s'ajoute en fin de fichier ET dans ce sommaire, sous son theme.**

#### Multi-tenant, schemas de test, isolation entre tests
- [Django multi-tenant](#django-multi-tenant) — `schema_context` vs `tenant_context`, FakeTenant
- [Piege 68 : signal post_save Asset et schema public](#piege-68--signal-post_save-asset-et-schema-public--undefinedtable)
- [Baseline tests verts + fixes proxys](#session-baseline-tests-verts--fixes-proxys-2026-06-11)
- [Un merge de branches peut reveler une fuite de schema](#piege--un-merge-de-branches-peut-reveler-une-fuite-de-schema-sans-rien-casser-lui-meme)
- [Un teardown qui echoue en silence](#piege--un-teardown-qui-echoue-en-silence-et-le-test-qui-casse-six-mois-plus-tard)
- [Schemas de test clones](#schémas-de-test-clonés-2026-10-05)
- [Schema de connexion perime apres une annulation](#schéma-de-connexion-périmé-après-une-annulation-2026-10-06)
- [Une vente de test restee dans `lespass` bloque la vraie journee](#une-vente-de-test-restée-dans-lespass-bloque-la-vraie-journée-2026-10-16)

#### Modeles, signaux, serializers, cache
- [Modeles et signaux](#modeles-et-signaux)
- [Serializers et vues](#serializers-et-vues)
- [Piege 62 : `stock.save()` apres `ajuster_inventaire()` ecrase la quantite](#piege-62--stocksave-apres-stockserviceajuster_inventaire-ecrase-la-quantite)
- [Le cache d'un SingletonModel et un champ neuf](#le-cache-dun-singletonmodel-et-un-champ-neuf--ce-qui-se-passe-vraiment)
- [Webhooks : tester un envoi HTTP](#webhooks--tester-un-envoi-http-2026-12-28)

#### Stripe, panier, remboursements
- [Mock Stripe](#mock-stripe)
- [Panier multi-events](#panier-multi-events-sessions-01-06-2026-04-17)
- [Piege 66 : lignes panier a montant variable](#piege-66--lignes-panier-a-montant-variable--suffixe---n-obligatoire)
- [Piege 67 : `custom_amount` rejete si `free_price=False`](#piege-67--custom_amount-rejete-si-free_pricefalse--aussi-valide-pour-poids_mesure)
- [Remboursements et Stripe reel](#remboursements-et-stripe-reel-2026-09-21)
- [Panier : tests et parite avec / sans panier](#panier--tests-et-parité-avec--sans-panier-2026-09-21)

#### Monnaie, Fedow, cartes NFC
- [Cascade multi-asset NFC](#cascade-multi-asset-nfc-session-29-2026-04-08)
- [Piege 74 : `Asset.federated_with` vs `Federation.tenants`](#piege-74--assetfederated_with-vs-federationtenants--3-chemins-dacceptation)
- [Chantier Cartes NFC admin](#pieges-chantier-cartes-nfc-admin-sessions-2026-04-1314)
- [Recharge FED V2](#session-31--recharge-fed-v2-2026-04-20)
- [Visualisation tirelire V2](#session-32--visualisation-tirelire-v2-2026-04-20)
- [Historique des transactions V2](#session-33--visualisation-historique-transactions-v2-2026-04-20)
- [Scan QR carte V2](#session-34--scan-qr-carte-v2-2026-04-21)
- [Deux moteurs de monnaie qui ne se voient pas](#deux-moteurs-de-monnaie-qui-ne-se-voient-pas-e2e-argent-2026-07-22)
- [Rapatriement des cartes depuis l'ancien Fedow](#rapatriement-des-cartes-depuis-lancien-fedow-2026-10-12)

#### Caisse LaBoutik, clotures, impression, tireuses
- [Flow identification client unifie](#flow-identification-client-unifie-session-05)
- [Billetterie POS](#billetterie-pos-session-07)
- [Impression](#pieges-impression-sessions-10-11-12)
- [Chainage HMAC et integrite LNE](#chainage-hmac-et-integrite-lne-session-12)
- [Clotures enrichies](#clotures-enrichies-session-13)
- [Mentions legales et tracabilite des impressions](#mentions-legales-et-tracabilite-impressions-session-14)
- [Menu Ventes — Ticket X + liste](#menu-ventes--ticket-x--liste-session-16)
- [Fond de caisse, sortie de caisse](#corrections-fond-de-caisse-sortie-de-caisse-session-17)
- [Piege 61 : dedupliquer les broadcasts du panier](#piege-61--dedupliquer-les-broadcasts-quand-le-panier-a-n-fois-le-meme-article)
- [Piege 64 : `#articles-zone` n'existe pas](#piege-64--articles-zone-nexiste-pas--le-conteneur-est-products)
- [Controlvanne / tireuses connectees](#controlvanne--tireuses-connectees-session-controlvanne-avril-2026)

#### Authentification
- [Auth hardware TermUser](#auth-hardware-termuser-session-30-avril-2026)
- [Connexion par code et guichet commun](#connexion-par-code-et-guichet-commun-chantier-auth-2026-10-20)

#### HTMX, WebSocket, JavaScript, templates
- [WebSocket et Django Channels](#websocket-et-django-channels)
- [Float Django dans les attributs CSS style (`USE_L10N`)](#float-django-dans-les-attributs-css-style--piege-use_l10n)
- [Piege 58 : HTMX double submit](#piege-58--htmx-double-submit--boutons-dans-un-form-avec-hx-target)
- [Piege 59 : OOB swap `innerHTML` vs `outerHTML`](#piege-59--oob-swap-innerhtml-vs-outerhtml--les-attributs-ne-sont-pas-mis-a-jour)
- [Piege 60 : HTMX WebSocket n'execute pas les `<script>`](#piege-60--htmx-websocket-nexecute-pas-les-script-dans-les-messages)
- [Piege 63 : Daphne ne hot-reload pas les consumers WebSocket](#piege-63--daphne-ne-hot-reload-pas-les-consumers-websocket)
- [Piege 71 : locale francaise et DecimalField dans le JS](#piege-71--locale-francaise-et-decimalfield-dans-les-templates-js)
- [Piege 72 : `safe` + `escapejs` dans les templates email](#piege-72---safe--escapejs-dans-les-templates-email)
- [Piege 73 : spinner JS manuel vs loading-states HTMX](#piege-73--spinner-js-manuel-vs-loading-states-htmx)
- [Piege 75 : animer `max-height` avec `scrollHeight`](#piege-75--animer-max-height-avec-scrollheight-en-js--hack-fragile)
- [Piege 76 : commentaires Django multi-ligne](#piege-76--commentaires-django----multi-ligne--dom-fantome-avec-id-parasites)
- [Widget carte adresse + leaflet-geosearch](#widget-carte-adresse--leaflet-geosearch-onboard-wizard-mai-2026)

#### Admin Unfold
- [Piege 56 : `AutocompleteSelect` dans un formulaire custom](#piege-56--autocompleteselect-dans-un-formulaire-custom-unfold)
- [Piege 57 : `@display(label=...)` avec label complet](#piege-57--unfold-displaylabel-avec-label-complet)
- [Piege 65 : `conditional_fields` ne fonctionne pas dans les inlines](#piege-65--conditional_fields-unfold-ne-fonctionne-pas-dans-les-inlines)
- [Rien ne s'affiche au clic dans un panneau d'admin](#piege--rien-ne-saffiche-au-clic-dans-un-panneau-dadmin--regardez-la-console-pas-htmx)
- [Les `django.messages` ne s'affichent pas sur la page de modification](#piege--les-djangomessages-ne-saffichent-pas-sur-la-page-de-modification-de-ladmin)
- [Un `<form>` dans un `change_form_before_template` soumet le formulaire de l'admin](#piege--un-form-dans-un-change_form_before_template-soumet-le-formulaire-de-ladmin)

#### E2E Playwright, onboarding
- [E2E Playwright](#e2e-playwright)
- [Onboarding wizard + cron pool](#onboarding-wizard--cron-pool-session-2026-05-17)

---

### Django multi-tenant

**9.1 — `schema_context` vs `tenant_context` (FakeTenant).**
`schema_context('lespass')` met un `FakeTenant` sur `connection.tenant`. Les modeles qui appellent `connection.tenant.get_primary_domain()` ou `.uuid` crashent. Utiliser `tenant_context(tenant)` pour `Event.objects.create()` et tout appel qui accede a `connection.tenant`.

```python
# ❌ Crash sur Event.save()
with schema_context('lespass'):
    Event.objects.create(name='Test', ...)

# ✅ OK
tenant = Client.objects.get(schema_name='lespass')
with tenant_context(tenant):
    Event.objects.create(name='Test', ...)
```

**9.1b — `connection.tenant` dans un signal post_save + FK vers Client.**
Si un signal `post_save` cree un objet avec une FK vers `Client` (ex: `PairingDevice.tenant`), il faut verifier que `connection.tenant` est un vrai `Client` et pas un `FakeTenant`. En contexte de test (`schema_context`), `isinstance(connection.tenant, Client)` retourne `False`. Solution : garder la creation avec `isinstance` et skipper si FakeTenant.

```python
# ❌ Crash en test : FakeTenant n'est pas une instance de Client
PairingDevice.objects.create(tenant=connection.tenant, ...)

# ✅ OK : on verifie avant de creer
from Customers.models import Client
if isinstance(connection.tenant, Client):
    PairingDevice.objects.create(tenant=connection.tenant, ...)
```

**9.1c — `get_or_create` obligatoire si le signal cree un objet avec unique constraint.**
Les tests controlvanne n'ont pas de rollback DB (fixtures `scope="session"` + `schema_context`). Si le signal utilise `create()` sur un modele avec `unique` (ex: `PointDeVente.name`), le 2e run crash avec `IntegrityError`. Utiliser `get_or_create`.

**9.5 — Routes publiques et `HTTP_HOST`.**
Les routes `/api/discovery/` et les vues SEO ROOT (`/`, `/lieux/`, `/evenements/`, `/adhesions/`, `/recherche/`) sont dans `urls_public.py`. Utiliser `HTTP_HOST='tibillet.localhost'` (schema public), pas `lespass.tibillet.localhost` (tenant). Les tests SEO ROOT utilisent un `root_client` avec `HTTP_HOST='www.tibillet.localhost'`.

**9.6 — Templatetags custom et restart serveur.**
Les templatetags d'une nouvelle app Django (ex: `seo/templatetags/seo_tags.py`) ne sont decouvertes qu'au demarrage du serveur. Si `TemplateSyntaxError: 'xxx_tags' is not a registered tag library` apparait apres creation de templatetags, redemarrer le serveur Django (pas juste attendre le hot-reload).

### Modeles et signaux

**9.2 — `ProductSold` n'a pas de champ `name`.**
Creation minimale : `ProductSold.objects.create(product=product)`. Idem pour `PriceSold`.

**9.3 — Signal `send_membership_product_to_fedow` cree des tarifs auto.**
Apres `Product.objects.create(categorie_article=ADHESION)`, le signal peut creer un "Tarif gratuit" supplementaire. Utiliser `assert count >= 3` (pas `== 3`), ou filtrer par nom.

**9.6 — Duplication produit et signaux.**
`_duplicate_product()` declenche les signaux → le duplicata peut avoir plus de tarifs. Verifier par nom, pas par comptage exact.

**9.20 — `Membership.custom_form` (pas `custom_field`).**
Les reponses aux champs dynamiques sont dans `custom_form` (JSONField). Toujours verifier le nom exact : `[f.name for f in Model._meta.get_fields()]`.

**9.22 — Options reservation = UUID (pas noms en clair).**
Le champ `options` dans `ReservationValidator` attend des UUID `OptionGenerale`. Le champ M2M s'appelle `options_radio` et `options_checkbox` (pas `option_generale_*`).

### Serializers et vues

**9.4 — `admin_clean_html(None)` crashe.**
Toujours envoyer `long_description=''` (pas `None`) dans les POST vers `simple_create_event`.

**9.16 — `newsletter` boolean dans MembershipValidator.**
Envoyer `"false"` (pas `""`) dans les donnees POST. Le formulaire HTML envoie `""` pour une checkbox non cochee, mais le serializer attend un boolean.

**9.17 — Header `Referer` requis par MembershipMVT.create().**
En cas d'erreur, la vue fait `request.headers['Referer']`. Ajouter `HTTP_REFERER="https://..."` au POST du test client Django.

**9.21 — `sale_origin="LP"` (LESPASS) pour les crowds.**
Les contributions crowds creent des LigneArticle avec `sale_origin="LP"`, pas `"LS"`.

### Mock Stripe

**9.18 — `tenant_context` requis pour `get_checkout_stripe()`.**
Cette methode accede a `connection.tenant.uuid` pour les metadata Stripe. Meme piege que 9.1.

**9.19 — Flow de test mock Stripe en 3 etapes.**
```python
# 1. POST formulaire → Paiement_stripe.PENDING + Session.create (mock)
resp = api_client.post("/memberships/", data=post_data, HTTP_REFERER="...")

# 2. Verifier que Session.create a ete appele
assert mock_stripe.mock_create.called

# 3. Simuler retour Stripe
paiement = Paiement_stripe.objects.filter(
    checkout_session_id_stripe="cs_test_mock_session"
).first()
paiement.update_checkout_status()  # mock retrieve retourne paid
```

### E2E Playwright

**9.7 — Dual-mode container/host dans conftest.py.**
Les tests E2E tournent dans le container ou `docker` n'existe pas. Detection automatique via `shutil.which("docker") is None`. Les commandes sont adaptees (docker exec vs direct).

**9.8 — Template membership : partiel sans HTMX.**
`/memberships/<uuid>/` rend `form.html` — un template PARTIEL sans `{% extends %}`, sans `<html>`, sans HTMX. Le formulaire se soumet en GET natif au lieu d'un POST HTMX. Pour tester le flow complet (soumission → Stripe), naviguer vers `/memberships/` (page liste avec base template + HTMX), trouver le produit, et cliquer Subscribe pour charger le formulaire dans l'offcanvas. Pour tester les validations client-side uniquement, `/memberships/<uuid>/` est acceptable car les scripts inline et la validation HTML5 fonctionnent sans HTMX.

**9.9 — Fixture `ensure_pos_data` pour donnees POS garanties.**
La fixture session-scoped `ensure_pos_data` (conftest.py) lance `create_test_pos_data` une fois par session. Les tests POS qui utilisent `pos_page` en dependent automatiquement. Utiliser `pytest.fail()` (pas `pytest.skip()`) quand un produit cree par la fixture est introuvable — un skip masque le vrai probleme. Utiliser `data-name="Biere"` (attribut) au lieu de `has_text=re.compile(r"^Biere$")` — le regex sans `re.MULTILINE` ne matche pas quand la tuile contient aussi le prix et le badge quantite.

**9.10 — `select_for_update` dans django_shell.**
`WalletService.crediter()` utilise `select_for_update()`. Wrapper dans `with db_transaction.atomic():` en code multi-ligne (`\n`), pas en one-liner (`;`).

**9.11 — Ordre des tests NFC adhesion.**
Chemin 2 (carte anonyme) doit passer AVANT chemin 4 (qui associe un user a la carte). Les noms de tests controlent l'ordre.

**9.12 — `scope="module"` pour setups lourds.**
Le setup NFC (asset + wallet + credit) prend ~2s. `scope="module"` evite de le repeter a chaque test.

**9.13 — Login cross-tenant : URLs absolues.**
`login_as_admin(page)` resout vers `base_url` (Lespass). Pour Chantefrein, reproduire le flow avec des URLs absolues. Les cookies sont per-subdomain.

**9.14 — Pagination changelist admin.**
Toujours filtrer par nom (`?q=...`) pour eviter qu'un asset soit invisible a cause de la pagination.

**9.23 — Proxy models sans manager filtre (TicketProduct, POSProduct, etc.).**
`TicketProduct.objects.first()` retourne N'IMPORTE QUEL Product (pas forcement un billet). Les proxy models n'ont pas de manager custom filtre — le filtrage est dans l'admin (`get_queryset`). Dans les tests, filtrer explicitement comme le fait l'admin :
```python
# ❌ Retourne une adhesion, pas un billet
product = TicketProduct.objects.first()

# ✅ Filtrer comme l'admin
product = Product.objects.filter(
    categorie_article__in=[Product.BILLET, Product.FREERES]
).first()
```

**9.15 — `django_shell` parametre `schema`.**
Parametre optionnel pour executer du code sur un autre tenant : `django_shell("...", schema="chantefrein")`.

**9.23 — HTMX `HX-Redirect` et Playwright.**
Les formulaires HTMX retournent un header `HX-Redirect` et HTMX fait `window.location.href = url`. Playwright detecte cette navigation si HTMX est charge sur la page. Le piege : certains templates sont des PARTIELS sans base template (cf. 9.8) — sans HTMX, la soumission se fait en GET natif. Solution : toujours passer par la page parente (liste, event) qui charge le formulaire via HTMX dans un offcanvas/panel.

**9.28 — `networkidle` ne resout jamais sur les pages Stripe.**
Stripe Checkout maintient des connexions persistantes (analytics, SSE). Utiliser `domcontentloaded` (pas `networkidle`) apres `wait_for_url("checkout.stripe.com")`. `networkidle` est OK pour les pages TiBillet internes.

**9.29 — `wait_for_url` callback recoit une string (pas un objet URL).**
En Playwright Python, le callback de `page.wait_for_url(lambda url: ...)` recoit une string. Utiliser `"tibillet.localhost" in url` (pas `url.host` ni `url.hostname`). En Playwright JS, le callback recoit un objet URL avec `.hostname`.

**9.24 — `DJANGO_SETTINGS_MODULE` est redondant.**
Deja configure dans `pyproject.toml`. Ne pas ajouter `os.environ.setdefault(...)` dans les nouveaux tests.

**9.25 — Deux conftest.py separes, pas de racine.**
`tests/pytest/conftest.py` (fixtures DB) et `tests/e2e/conftest.py` (fixtures navigateur) sont independants. Ne pas creer de conftest racine.

**9.26 — `pytest.skip` pour elements UI optionnels.**
Verifier la visibilite avant d'interagir avec des elements qui peuvent ne pas exister selon la config du tenant.

**9.27 — Verifier l'inventaire complet apres migration.**
Toujours comparer fichier par fichier, pas seulement par comptage global.

**9.115 — L'autocompletion M2M d'Unfold 0.89 est le select2 de l'admin Django, pas Tom Select (2026-10-06).**
Un champ `autocomplete_fields` (ex. `pending_invitations` des assets `fedow_core` et
`fedow_public`) est rendu par le widget de l'admin Django : un `<select multiple>` cache
(`select2-hidden-accessible`) et un `<span class="select2 ...">`. L'ancien test Playwright
(et des notes plus anciennes) parlaient de Tom Select : c'est perime. Selecteurs fiables :
```python
champ = page.locator(".field-pending_invitations .select2-search__field")
champ.click()
with page.expect_response(lambda r: "/admin/autocomplete/" in r.url and "term=Coeur" in r.url):
    champ.press_sequentially("Coeur", delay=30)
page.locator(".select2-results__option:not(.loading-results)", has_text="Le Coeur en or").first.click()
```
`page.get_by_role("searchbox")` marche aussi (le champ porte `role="searchbox"`), mais la page
en compte plusieurs : cibler la classe du champ (`.field-<nom>`). Pour verifier qu'un lieu
n'est PAS propose, lire le JSON de la reponse `/admin/autocomplete/` (`results[].text`) : une
liste deroulante vide peut aussi vouloir dire « reponse pas encore arrivee ».
Exemple : `tests/e2e/test_federation_asset_fedow_core.py`, etape 2.

**9.116 — Le Fedow de dev a un cache PAR PROCESSUS : une federation neuve est ignoree jusqu'a 120 s (2026-10-06).**
Le conteneur `fedow_django` tourne avec `TEST=1` : `fedowallet_django/settings.py` passe alors
le cache en `LocMemCache`, propre a chacun des 5 processus gunicorn. Or le Fedow garde 120 s
la liste des monnaies acceptees par un lieu (`Place.cached_federated_with`, cle
`federated_with_<uuid>`) et 30 s la ventilation d'un asset (`total_by_place_with_uuid`).
`Federation.save()` fait `cache.clear()`, mais seulement dans le processus qui cree la
federation. Symptome reel : apres l'acceptation chez `festival`, `get_accepted_assets()`
renvoie l'asset une fois sur deux, et le paiement par QR code chez `festival` est refuse
par le Fedow : `{'amount': ['Amount cannot exceed the total amount']}` (log du serveur :
« debit Fedow incertain ») ; l'adherent voit « Erreur lors du paiement ». Cote Lespass, le
solde affiche est pourtant bon (il est calcule avec la base de Lespass).
**Parade dans un E2E** : relire `get_accepted_assets()` jusqu'a 125 s, et ne payer
qu'apres 125 s depuis l'acceptation ; recharger la fiche d'un asset jusqu'a ~45 s pour lire
la ventilation. En production (memcached partage), `cache.clear()` vaut pour tous les
processus : le probleme ne se pose pas. Exemple :
`tests/e2e/test_federation_asset_legacy_inter_lieux.py` (`DELAI_DU_CACHE_DES_FEDERATIONS_DU_FEDOW`).

### Flow identification client unifie (session 05)

**9.30 — `CarteCashless` est en SHARED_APPS : pas de FastTenantTestCase.**
`CarteCashless` vit dans le schema `public`. En `FastTenantTestCase` (schema isole),
`CarteCashless.objects.get_or_create(tag_id=...)` echoue car la table n'existe pas
dans le schema de test. Utiliser `schema_context('lespass')` + `APIClient` pour les
tests qui touchent aux cartes NFC.

**9.31 — `tag_id` et `number` sur CarteCashless : max 8 caracteres.**
Les champs `tag_id` et `number` ont `max_length=8`. Utiliser des codes courts
(ex: `IDNFC001`) et pas de noms longs (`IDENT001N` → trop long pour `number`).

**9.32 — `create_test_pos_data` prend le premier tenant, pas forcement `lespass`.**
La commande fait `Client.objects.exclude(schema_name="public").first()`.
Si la DB contient des tenants "waiting" (UUID), ils passent avant `lespass`
alphabetiquement. Forcer le schema avec `--schema=lespass` :
```bash
docker exec lespass_django poetry run python manage.py tenant_command create_test_pos_data --schema=lespass
```

**9.33 — Le NFC reader soumet `#addition-form`, pas les hidden fields du partial.**
Le composant `<c-read-nfc>` appelle `sendEvent('additionManageForm', ... submit)`.
Ca soumet `#addition-form` — pas les `<input hidden>` dans le slot du composant.
Pour propager des flags via le flow NFC, il faut les injecter dans `#addition-form`
avec du JS au chargement du partial (pas en hidden fields dans le slot).

**9.34 — `{% translate %}` peut changer le texte attendu dans les assertions.**
`{% translate "Adhesion" %}` peut rendre "Membership" selon la langue active.
Tester avec `assert 'Adhesion' in contenu or 'Membership' in contenu`.

**9.35 — Le formulaire email ne fait plus de `hx-post` separe.**
Le bouton VALIDER dans `hx_formulaire_identification_client.html` appelle
`soumettreIdentificationEmail()` (JS inline) qui injecte les champs dans
`#addition-form` puis soumet. Les `repid-*` arrivent dans le POST car ils
sont deja dans `#addition-form`. Si on recree un `<form hx-post>` separe,
les articles du panier seront perdus.

### Billetterie POS (session 07)

**9.36 — `_, _created = get_or_create()` masque `_()` (gettext).**
Dans une fonction qui utilise `_("texte")` pour les traductions, ne jamais
ecrire `product_sold, _ = ProductSold.objects.get_or_create(...)`.
Python traite `_` comme variable locale dans toute la fonction → `_("texte")`
leve `UnboundLocalError`. Utiliser `_created` comme nom de variable.
Meme piege avec `for _ in range()` → utiliser `for _i in range()`.

**9.37 — `PointDeVente.objects.first()` depend de `poid_liste`.**
Les fixtures d'autres tests utilisent `PointDeVente.objects.first()` pour
trouver le premier PV (ex: "Bar"). Si un PV de test a un `poid_liste` bas
(ou un nom alphabetiquement premier), il sera retourne a la place.
Toujours mettre `poid_liste=9999` sur les PV de test pour qu'ils soient en
fin de liste (`ordering = ('poid_liste', 'name')`).

**9.38 — Apres identification client, c'est la popup de paiement normale.**
`identifier_client()` rend `hx_display_type_payment.html` en mode
`client_identifie` (l'ancien `hx_recapitulatif_client.html` n'existe plus).
Les tuiles sont celles d'une vente normale (`paiement-btn-*`) :
especes / CB / cheque passent par l'ecran `paiement-confirmation`.
CASHLESS avec une carte deja scannee et VALIDER (panier a 0 €,
`paiement-btn-gratuit`) soumettent directement vers `payer()`.

**9.39 — `#bt-retour-layer1` existe en double dans le DOM.**
Deux elements ont l'ID `bt-retour-layer1` : un dans `#message-no-article`
et un dans `[data-testid="paiement-succes"]`. Toujours scoper :
`page.locator('[data-testid="paiement-succes"] #bt-retour-layer1')`.

**9.40 — Playwright `install-deps` necessite root dans Docker.**
`playwright install --with-deps chromium` echoue car `su` n'a pas de mot de passe.
Utiliser `-u root` avec le chemin complet du virtualenv, demande a Poetry
(`/DjangoFiles/.venv` n'existe pas : le venv vit dans le cache Poetry du conteneur) :
```bash
# Le venv Poetry n'est pas /DjangoFiles/.venv : on demande son chemin a Poetry.
VENV=$(docker exec lespass_django poetry env info -p)
docker exec -u root lespass_django "$VENV/bin/playwright" install-deps chromium
docker exec lespass_django poetry run playwright install chromium
```

**9.41 — `Reservation.objects.create(status=VALID)` ne declenche PAS les signaux.**
La machine a etat `pre_save_signal_status` ignore les `_state.adding=True`.
Creer directement en VALID saute `reservation_paid()` (webhook + email).
Appeler `_envoyer_billets_par_email()` explicitement APRES le bloc atomic.

**9.42 — `LigneArticle.user_email()` ne couvrait pas les billets POS.**
L'ancienne version ne regardait que `membership.user.email` et
`paiement_stripe.user.email`. Les billets POS passent par
`reservation.user_commande.email`. Ajouter cette branche.

### WebSocket et Django Channels

**9.43 — `pytest-asyncio` obligatoire pour les tests consumer.**
Les tests `WebsocketCommunicator` sont des coroutines (`async def`). `pytest` ne les
execute pas sans `pytest-asyncio`. Installer : `poetry add --group dev pytest-asyncio`.
Decorer chaque test async avec `@pytest.mark.asyncio`. Ne pas mixer avec `unittest.TestCase`.

**9.44 — `WebsocketCommunicator` ne passe pas par le URLRouter.**
Le `scope["url_route"]` doit etre fourni manuellement dans le test. Le consumer
ne trouvera pas `self.scope["url_route"]["kwargs"]["pv_uuid"]` sans ca.
```python
communicator.scope["url_route"] = {"kwargs": {"pv_uuid": "aaaa-bbbb-..."}}
communicator.scope["tenant"] = mock_tenant  # MagicMock suffit
```

**9.45 — `on_commit` et les tests : pas de rollback = fire automatique.**
Notre setup de test (`django_db_setup = pass`, pas de `TransactionTestCase`) n'utilise
pas de transaction wrapper. `transaction.on_commit()` fire immediatement apres le `save()`.
Pas besoin de mocker `on_commit` — mocker directement `_safe_broadcast_jauge` suffit.
Attention : si le setup change pour utiliser des transactions, `on_commit` ne firera plus
et il faudra le mocker avec `side_effect=lambda fn: fn()`.

**9.46 — `broadcast_html` ne doit PAS etre appele dans un `atomic()`.**
Le signal `post_save` Ticket utilise `on_commit()` pour differer le broadcast.
Si on cree un Ticket a l'interieur d'un `db_transaction.atomic()`, le broadcast
ne partira qu'au commit de la transaction englobante. C'est voulu : si rollback,
pas de broadcast avec des donnees incoherentes.

**9.47 — ID HTML avec `__` (double underscore) invalide en selecteur CSS `#`.**
Les tuiles billet ont des IDs composites `billet-jauge-{event_uuid}__{price_uuid}`.
Le selecteur `#billet-jauge-xxx__yyy` est invalide en CSS (les `__` ne sont pas
escapes). Utiliser l'attribut : `[id="billet-jauge-xxx__yyy"]` ou
`page.locator(f'[id="billet-jauge-{event_uuid}__{price_uuid}"]')` en Playwright.

**9.48 — `hx-swap-oob` avec selecteur de classe (pas d'ID).**
HTMX 2 supporte `hx-swap-oob="innerHTML:.ma-classe"` pour cibler par classe CSS.
Utilise pour la sidebar jauge (`.sidebar-jauge-event-{uuid}`) car il n'y a qu'un
element par event. Pour les tuiles, on utilise des IDs uniques (1 par Price).

**9.49 — `Price.objects.filter(product__events=event)` ne marche pas.**
La relation M2M est `Event.products` (Event → Product), pas `Product.events`.
Le filtre correct : `Price.objects.filter(product__in=event.products.all())`.
Sinon : `Cannot query "Event": Must be "Product" instance.`

### Pieges impression (sessions 10-11-12)

**9.50 — Celery autodiscover ne scanne pas les sous-modules.**
`laboutik/printing/tasks.py` n'est PAS decouvert par `app.autodiscover_tasks()`.
Celery ne scanne que `<app>/tasks.py`, pas `<app>/sous_module/tasks.py`.
Solution : importer les taches dans `laboutik/tasks.py` :
```python
from laboutik.printing.tasks import imprimer_async, imprimer_commande  # noqa: F401
```
Symptome : `Received unregistered task of type 'laboutik.printing.tasks.imprimer_async'`
dans les logs Celery. Le message est ignore et l'impression ne se fait pas.

**9.51 — `point_de_vente` n'est pas dans le scope des sous-fonctions de paiement.**
`_payer_par_carte_ou_cheque()` et `_payer_en_especes()` recoivent `donnees_paiement`
mais PAS `point_de_vente` en parametre. Pour acceder au PV (et a son imprimante),
il faut le recuperer depuis `donnees_paiement["uuid_pv"]` :
```python
uuid_pv = donnees_paiement.get("uuid_pv", "")
point_de_vente = PointDeVente.objects.select_related('printer').get(uuid=uuid_pv)
```
Symptome : `NameError: name 'point_de_vente' is not defined` dans les vues de paiement.

**9.52 — Le SunmiCloudPrinter exige app_id/app_key/printer_sn dans __init__.**
Pour utiliser `SunmiCloudPrinter` comme builder ESC/POS pur (sans envoyer),
il faut passer des valeurs bidon :
```python
builder = SunmiCloudPrinter(
    dots_per_line=576,
    app_id="builder_only",
    app_key="builder_only",
    printer_sn="builder_only",
)
```
C'est accepte car on n'appelle pas `httpPost()` — on recupere juste `.orderData`.

**9.53 — Tests impression : fixtures avec `schema_context` + cleanup obligatoire.**
Les modeles `Printer`, `PointDeVente` sont dans TENANT_APPS. Les fixtures doivent :
1. Creer dans `schema_context('lespass')`
2. Yield l'objet
3. Supprimer dans `schema_context('lespass')` en teardown
Sinon : `ProgrammingError: relation "laboutik_printer" does not exist`

**9.54 — `imprimer_async.delay()` ne peut pas etre mocke via `laboutik.printing.tasks.imprimer`.**
Le mock doit cibler `laboutik.printing.imprimer` (le module `__init__.py`),
pas `laboutik.printing.tasks.imprimer` (l'import local dans la tache).
Symptome : `AttributeError: module does not have the attribute 'imprimer'`

**9.55 — Restart Celery obligatoire apres ajout de nouvelles taches.**
Celery charge les taches au demarrage. Si on ajoute `laboutik/printing/tasks.py`
sans restart, le worker ignore les messages. `rsc` dans `lespass_django` suffit (ou `rsp`, qui
relance Celery au lancement).

### Chainage HMAC et integrite LNE (session 12)

**9.56 — `Decimal` vs `float` vs `str` dans le HMAC : normaliser avant de hasher.**
`LigneArticle.qty` est un `DecimalField(max_digits=12, decimal_places=6)`.
Au moment du `create()`, `qty=1` (int en memoire). Apres le `save()` et re-read
depuis la DB, `qty=Decimal('1.000000')`. Si on utilise `str()` directement,
le hash change entre creation et verification (`'1'` vs `'1.000000'`).
Solution : normaliser avec un format fixe : `f"{float(ligne.qty):.6f}"`.
Meme chose pour `vat` : `f"{float(ligne.vat):.2f}"`.

**9.57 — Isolation des tests HMAC : utiliser `uuid_transaction`.**
Les tests pytest ne font pas de rollback (pas de `TransactionTestCase` avec
django-tenants). Si un test cree des `LigneArticle` avec HMAC, le suivant les
verra dans ses queries. Filtrer par `uuid_transaction` unique par test :
```python
import uuid as uuid_module
test_uuid = uuid_module.uuid4()
ligne.uuid_transaction = test_uuid
# ... plus tard :
lignes = LigneArticle.objects.filter(uuid_transaction=test_uuid)
```

**9.58 — L'empreinte par ligne (`obtenir_previous_hmac()`) trie par `(datetime, pk)`.**
`obtenir_previous_hmac()` cherche la derniere LigneArticle chainee par
`(-datetime, -pk)`. Les lignes avec le meme `datetime` (creees dans la meme
seconde) doivent toujours etre departagees par `pk` (auto-increment), jamais
par `uuid` (aleatoire). La verification de l'ancienne chaine par ligne
(`verifier_chaine`) est retiree : l'integrite se verifie sur la chaine des
VENTES (`verifier_chaine_ventes`, triee par numero).

**9.59 — `Ticket` non importe dans `laboutik/views.py` (bug pre-existant).**
Le modele `Ticket` est utilise a 6 endroits dans `views.py` mais n'etait pas
importe. Corrige : ajoute dans `from BaseBillet.models import ..., Ticket`.
Symptome : `NameError: name 'Ticket' is not defined` lors du paiement especes
en billetterie.

### Clotures enrichies (session 13)

**9.60 — `datetime_ouverture` auto : les tests ne peuvent pas utiliser de total absolu.**
`cloturer()` calcule `datetime_ouverture` = 1ere vente apres la derniere cloture J.
Si on supprime les clotures d'un PV (`ClotureCaisse.objects.filter(pv=pv).delete()`)
pour "repartir a zero", TOUTES les ventes passees (des tests precedents) sont
incluses dans la prochaine cloture. Les totaux absolus (`assert total == 5000`)
echouent systematiquement.
Solution : verifier les deltas (difference entre avant et apres), pas les absolus.
```python
perpetuel_avant = config.total_perpetuel
# ... cloturer ...
config.refresh_from_db()
delta = config.total_perpetuel - perpetuel_avant
assert delta == 5000
```

**9.61 — `cloturer()` retourne 400 sans vente : les tests "tables" et "commandes" cassent.**
Avant session 13, `cloturer()` acceptait toujours (meme sans vente).
Maintenant il retourne 400 "Aucune vente a cloturer" si `datetime_ouverture`
est `None` (pas de `LigneArticle` apres la derniere cloture).
Les tests qui ne creent que des tables ou des commandes (sans `LigneArticle`)
doivent ajouter au moins une vente pour que la cloture fonctionne :
```python
_creer_ligne_article_directe(produit, prix, 100, PaymentMethod.CASH)
```

**9.62 — `ClotureSerializer` n'a plus de `datetime_ouverture`.**
Les tests qui envoyaient `datetime_ouverture` dans le POST continuent de
fonctionner MAIS le champ est simplement ignore par le serializer (DRF ignore
les champs inconnus). Cependant, c'est trompeur — retirer le champ du payload.

**9.63 — Clotures J/H/M/A : `generer_cloture_pour_tenant()` est testable directement.**
Pas besoin de mocker Celery Beat pour tester une cloture. Les clotures sont des
`comptabilite.ClotureCaisse`, creees par `comptabilite/tasks.py` ; la tache est
appelable comme une fonction (bornes ISO facultatives, sinon la periode finie du
niveau). Schema dedie : une cloture lit TOUTES les ventes du lieu.
```python
import comptabilite.tasks
uuid_de_la_cloture = comptabilite.tasks.generer_cloture_pour_tenant(
    schema_name=self.tenant.schema_name,
    niveau=ClotureCaisse.NIVEAU_JOURNALIER,  # ou H / M / A
)
```

**9.64 — La cloture est GLOBALE au tenant, pas par PV.**
`ClotureCaisse.point_de_vente` est nullable et informatif (d'ou la cloture
a ete declenchee). Le numero sequentiel est par niveau (J/M/A), global au tenant.
Ne JAMAIS filtrer par `point_de_vente` pour retrouver des clotures dans les tests.
Utiliser `ClotureCaisse.objects.filter(niveau=ClotureCaisse.JOURNALIERE)`.
Pour nettoyer : `ClotureCaisse.objects.all().delete()` (pas `.filter(pv=pv)`).

**9.65 — Bug locale especes : `{{ total }}` rend une virgule en francais.**
`USE_L10N=True` fait que `{{ 5.0 }}` rend `5,0` dans un template Django.
Si cette valeur est passee dans un query param (`?total=5,0`), cote serveur
`floatformat("5,0")` echoue silencieusement (Python `float()` n'accepte pas
les virgules). Solution : utiliser `{{ total|unlocalize }}` dans les URLs
et `total_brut.replace(",", ".")` cote serveur.

### Mentions legales et tracabilite impressions (session 14)

**9.66 — `Price.vat` est un CharField avec des codes, pas un Decimal.**
`Price.vat` contient des codes TVA ('NA', 'DX', 'VG'...) definis dans `BaseBillet.models`.
`LigneArticle.vat` est un DecimalField (le taux numerique). La conversion se fait
dans `_creer_lignes_articles()` de `views.py`. Dans les tests, ne pas passer
`price.vat` directement a `LigneArticle.create()` — utiliser un mapping :
```python
CODES_TVA = {'NA': 0, 'DX': 10, 'VG': 20}
taux_tva = Decimal(str(CODES_TVA.get(str(price.vat), 0)))
```
Symptome : `InvalidOperation` ou `ValueError` en creant une LigneArticle de test.

**9.67 — `compteur_tickets` race condition : toujours utiliser `select_for_update()`.**
Le compteur sequentiel de tickets (sur `LaboutikConfiguration`) est incremente
atomiquement dans `formatter_ticket_vente()`. Sans `select_for_update()`, deux
workers Celery simultanees peuvent lire la meme valeur apres l'UPDATE :
```python
# BON : verrou sur la ligne pendant la transaction
from django.db import transaction
with transaction.atomic():
    LaboutikConfiguration.objects.select_for_update().filter(
        pk=config.pk,
    ).update(compteur_tickets=F('compteur_tickets') + 1)
    config.refresh_from_db()
```
Meme pattern que `numero_sequentiel` dans `cloturer()` (session 13).

**9.68 — Detection duplicata : garde quand `uuid_transaction` est `None`.**
Si `impression_meta` est fourni sans `uuid_transaction` ni `cloture_uuid`,
le filtre `ImpressionLog.objects.filter(type_justificatif=...)` remonte TOUTES
les impressions du type — faux positif systematique. Garde implementee :
```python
if not uuid_transaction and not cloture_uuid:
    est_duplicata = False  # Pas de reference → original par defaut
```

**9.69 — `ticket_data.pop("impression_meta")` dans `imprimer_async()`.**
Le `.pop()` retire la cle `impression_meta` du dict avant de le passer au
builder ESC/POS (qui ne connait pas cette cle). En contexte Celery serialise,
le dict est deserialisee independamment donc pas de side-effect. Mais si le
code est appele en synchrone (tests), le dict de l'appelant est modifie.
Pour les tests, passer une copie du dict ou ne pas re-utiliser `ticket_data`.

**9.70 — `detail_ventes` dans `rapport_json` est un dict, pas une liste.**
Le `RapportComptableService.calculer_detail_ventes()` retourne un dict
`{ "categorie_nom": { "articles": [...], "total_ttc": int } }`, pas une
liste plate d'items. Dans les templates admin, iterer avec
`{% for cat_nom, cat_data in section.items %}` puis
`{% for article in cat_data.articles %}`. Ne pas supposer une liste plate.

**9.71 — `actions_row` Unfold sur un admin read-only.**
`ClotureCaisseAdmin` a `has_change_permission = False`. Les `actions_row`
s'affichent quand meme (icone `more_horiz` a droite de chaque ligne).
Le pattern fonctionne tant que les actions retournent une `TemplateResponse`
ou `HttpResponse` directe (pas un redirect vers un formulaire de modification).

**9.72 — Filtre produit POS dans les tests : `methode_caisse` vs `categorie_article`.**
`Product.VENTE` est un choix de `methode_caisse`, pas de `categorie_article`.
Pour filtrer les produits de vente directe dans les tests, utiliser
`Product.objects.filter(methode_caisse=Product.VENTE)` et non
`Product.objects.filter(categorie_article=Product.VENTE)`.

**9.73 — `calculer_totaux_par_moyen()` retourne des cles non-numeriques.**
Apres enrichissement, le dict retourne par `calculer_totaux_par_moyen()` contient
`cashless_detail` (list) et `currency_code` (str) en plus des montants (int).
Les tests qui iterent sur les valeurs du dict pour verifier qu'elles sont toutes
des entiers doivent exclure ces cles :
```python
for cle, valeur in totaux.items():
    if cle in ('cashless_detail', 'currency_code'):
        continue
    assert isinstance(valeur, int)
```

**9.74 — `statistics.median()` leve `StatisticsError` sur liste vide.**
Le module `statistics` de Python leve `StatisticsError` si on passe une
liste vide a `median()`. Dans `calculer_habitus()`, toujours verifier
`if liste:` avant d'appeler `statistics.median(liste)`.

**9.75 — Soldes wallets via `fedow_core.Token` : wrap dans try/except.**
La query `Token.objects.filter(wallet__in=..., asset__category=Asset.TLF)`
peut echouer si fedow_core n'est pas encore peuple (pas d'asset TLF cree).
Toujours wraper dans `try/except` avec fallback a 0.

### Menu Ventes — Ticket X + liste (session 16)

**9.76 — `uuid_transaction` dans l'URL de `detail_vente` : valider le format UUID.**
Le `url_path` accepte toute chaine (`[^/.]+`). Si on passe `"pas-un-uuid"`,
Django leve `ValidationError` sur le filtre `uuid_transaction=...` (UUIDField).
La vue `detail_vente()` doit valider avec `uuid_module.UUID(str(uuid_transaction))`
dans un `try/except (ValueError, AttributeError)` avant le filtre ORM.

**9.77 — `page` en query param : toujours wrapper dans try/except.**
`int(request.GET.get("page", 1))` leve `ValueError` si `?page=abc`.
Pattern defensif :
```python
try:
    page = int(request.GET.get("page", 1))
except (ValueError, TypeError):
    page = 1
```

**9.78 — Bouton "Retour" dans les vues Ventes : pas de `hx-get` vers `point_de_vente`.**
Les vues du menu Ventes (Ticket X, liste, detail) sont chargees dans
`#products-container` par HTMX. La vue `point_de_vente()` a besoin de
`?uuid_pv=...&tag_id_cm=...` — ces params ne sont pas disponibles dans le
contexte des vues Ventes. Utiliser `window.location.reload()` pour revenir
a l'interface POS (recharge la page complete qui a les bons params dans l'URL).

**9.79 — `_calculer_datetime_ouverture_service()` est global au tenant, pas par PV.**
La fonction cherche la derniere `ClotureCaisse` journaliere tous PV confondus
(pas de filtre `point_de_vente`). C'est le meme comportement que `cloturer()`
(la cloture est globale au tenant, session 13). Ne jamais filtrer par PV.

**9.80 — Pagination SQL `Coalesce` + `Max` : les agrégats sont par transaction, pas par ligne.**
`liste_ventes` utilise `GROUP BY COALESCE(uuid_transaction, uuid)` cote SQL.
Les champs `moyen_paiement=Max('payment_method')` et `nom_pv=Max('point_de_vente__name')`
retournent la valeur la plus grande alphabetiquement. En pratique, toutes les
lignes d'une transaction ont le meme moyen et le meme PV, donc `Max` est correct.
Mais si un jour le split payment est implemente (2 moyens sur 1 transaction),
le `Max` retournera un seul moyen — celui qui gagne le tri alphabetique.

**9.81 — `detail_vente` : fallback uuid_transaction → uuid (pk).**
La vue `detail_vente` cherche d'abord par `uuid_transaction`, puis par `uuid`
(pk de `LigneArticle`). Ce fallback est necessaire car `Coalesce(uuid_transaction, uuid)`
dans la pagination peut retourner un uuid de ligne (quand `uuid_transaction` est `NULL`).
Sans ce fallback, le clic sur une vente sans `uuid_transaction` retourne 404.

**9.82 — Commentaires Django `{# #}` HORS d'un element HTML → texte brut dans les swaps HTMX.**
Quand un partial HTMX commence par un commentaire Django `{# TITRE ... #}` avant
le premier `<div>`, HTMX injecte le commentaire comme du texte brut visible dans
la page. Les commentaires de template dans un `<body>` ou `<td>` sont interpretes
comme du texte par le navigateur. Solution : utiliser des commentaires HTML
`<!-- ... -->` a l'interieur du premier element, ou supprimer les commentaires
du haut du fichier.

**9.83 — `stateJson` manquant dans les vues Ventes → `JSON.parse("")` crash.**
`base.html` ligne 32 fait `const state = JSON.parse("{{stateJson|escapejs}}")`.
Si `stateJson` n'est pas dans le contexte, Django rend une chaine vide et
`JSON.parse("")` leve `SyntaxError`. Ce crash empeche htmx de s'initialiser
(les `hx-*` ne fonctionnent plus). Solution : fournir un `stateJson` minimal
(via `_construire_state()`) dans le contexte de toutes les pages qui
etendent `base.html`.

**9.84 — Pattern collapse pour le detail de vente : `fetch()` + `insertAfter`.**
Le detail d'une vente dans la liste utilise un pattern collapse JS minimal :
`toggleDetailVente(ligneTr, url)` fait un `fetch()` pour charger le partial
et l'insere comme `<tr class="ventes-detail-row">` apres la ligne cliquee.
Re-clic = retire le `<tr>`. Ce n'est PAS du HTMX pur (pas de `hx-get`
sur le `<tr>`) car on a besoin du toggle et de la gestion de l'ancien
detail ouvert — trop complexe en attributs HTMX seuls.

**9.85 — `_rendre_vue_ventes()` : detection page complete vs partial.**
La fonction verifie `request.htmx.target == "body"` pour decider si elle
rend la page complete (avec header via `ventes.html`) ou juste le partial.
Les onglets HTMX ciblent `#ventes-zone` → partial seul.
Le scroll infini cible `this` (outerHTML sur le `<tr>` loader) → partial.
Seul le burger menu cible `body` → page complete.

### Corrections, fond de caisse, sortie de caisse (session 17)

**9.86 — `LaboutikConfiguration` : le cache de django-solo garde un objet que la base n'a pas.**
Cause reelle : `get_solo()` lit d'abord memcached (`SOLO_CACHE = 'default'`, 5 min,
partage avec le serveur de dev). Si la ligne du singleton est creee (ou modifiee par
`save()`) dans une transaction annulee ensuite (test `django_db`, vente en echec), la
base revient en arriere mais PAS le cache. Le cache rend alors un objet sans ligne en
base, ou avec une autre cle. Symptomes : `DatabaseError: Save with update_fields did
not affect any rows` (par centaines apres un `down -v`), ou des ventes chainees avec
une cle que la base n'a jamais eue (empreinte cassee a l'expiration du cache).
Correction faite dans le modele (05-H-1-ter) :
- `get_hmac_key()` et `get_or_create_hmac_key()` relisent `hmac_key` EN BASE, jamais
  l'attribut de l'objet venu du cache ;
- `get_or_create_hmac_key()` ecrit une ligne ou une cle manquante sous verrou
  (`select_for_update().get_or_create`, puis `update`), jamais par
  `save(update_fields=...)`, puis vide le cache (`clear_cache()`) ;
- la migration `laboutik/migrations/0016_cle_d_empreinte_toujours_en_base` cree la ligne
  et la cle dans chaque lieu (et a la creation d'un lieu).
Dans un test : un objet de singleton qu'on met en cache (par `save()` ou
`set_to_cache()`) survit au ROLLBACK. Vider le cache en fin de test
(`LaboutikConfiguration.clear_cache()`, voir `tests/pytest/test_cle_d_empreinte_du_lieu.py`).
Ne pas faire `save(update_fields=[...])` sur un objet rendu par `get_solo()`.

**9.87 — `ProductSold` n'a pas de champ `name` — ne pas passer `name=` au create.**
`ProductSold` a seulement `product` (FK) et `categorie_article`.
Le champ `name` n'existe pas. Utiliser `ProductSold.objects.create(product=produit)`.
Le nom est derive de `self.product.name` via `__str__()`.
De meme, `PriceSold.qty_solded` (et non `qty_sold`).

**9.88 — Fixture `admin_user` post-flush : user `is_active=False`.**
Apres un flush DB, le signal `pre_save_signal_status` peut mettre
`is_active=False` sur le user admin. La fixture `admin_client` dans
`conftest.py` fait `force_login()` mais l'admin Django refuse l'acces
aux users inactifs → redirect 302 vers login sur toutes les pages admin.
Fix : la fixture `admin_user` force `is_active=True` si necessaire :
```python
if not user.is_active:
    user.is_active = True
    user.save(update_fields=['is_active'])
```

**9.89 — Correction moyen de paiement : `transaction.atomic()` obligatoire.**
La creation de `CorrectionPaiement` et la modification de `ligne.payment_method`
doivent etre dans le meme `transaction.atomic()`. Si le `save()` echoue apres
le `create()`, on a une trace d'audit sans correction reelle (incoherence LNE).

**9.90 — Fond de caisse : conversion euros → centimes via `Decimal`, pas `float`.**
La regle projet (MEMORY.md) est "jamais via float". Utiliser
`Decimal(montant_brut)` puis `int(round(montant * 100))`. Attraper
`InvalidOperation` en plus de `ValueError`.

**9.91 — `fetch()` + `innerHTML` ne declenche PAS htmx : appeler `htmx.process()`.**
Le pattern collapse de `toggleDetailVente()` dans `hx_liste_ventes.html`
utilise `fetch()` + `td.innerHTML = html` pour injecter le detail sous la
ligne cliquee. Le contenu injecte par `fetch()` n'est PAS traite par htmx :
les attributs `hx-get`, `hx-post`, etc. sont **morts** dans le DOM.
Les boutons "Re-imprimer" et "Corriger moyen" ne fonctionnent pas.
Solution : ajouter `htmx.process(td)` apres `ligneTr.after(detailRow)`.
htmx scanne alors le nouveau contenu et active les attributs `hx-*`.
Regle generale : chaque fois qu'on injecte du HTML avec `hx-*` via JS
natif (pas via htmx), il faut appeler `htmx.process(element)`.

**9.92 — `hx-target="body"` envoie `HX-Target: contenu` a cause de `<body id="contenu">`.**
Le `<body>` dans `laboutik/base.html` a `id="contenu"`. Quand un element a
`hx-target="body"`, htmx resout le selecteur vers l'element `<body>` mais
envoie son **id** dans le header HTTP : `HX-Target: contenu` (pas `"body"`).
Cote serveur, `request.htmx.target == "body"` est **faux**.
Solution dans `_rendre_vue_ventes()` : verifier les deux valeurs :
```python
est_navigation_complete = (
    not request.htmx
    or request.htmx.target in ("body", "contenu")
)
```
Ce piege s'applique a toute logique serveur qui teste `request.htmx.target`.

**9.93 — RC/TM (recharges gratuites) utilisent `PaymentMethod.FREE`, pas le moyen de paiement du panier.**
Les recharges cadeau (RC) et temps (TM) sont gratuites : le `payment_method` de
leur `LigneArticle` est toujours `FREE` ("NA" en DB), meme si le panier contient
d'autres articles payes en especes ou CB. Ne pas tester `payment_method == 'CA'`
sur une LigneArticle de type RC/TM.

Le code d'interface pour `PaymentMethod.FREE` est `"gift"`, pas `"NA"`.
Le mapping est dans `MAPPING_CODES_PAIEMENT` : `"gift" → PaymentMethod.FREE`.
Passer `PaymentMethod.FREE` directement a `_creer_lignes_articles()` donne
`PaymentMethod.UNKNOWN` ("UK") car la fonction attend un code d'interface, pas
une valeur DB.

**9.94 — Carte anonyme + recharge seule (RE/RC/TM) : pas de formulaire email.**
Quand une carte NFC sans user est scannee et que le panier ne contient que des
recharges (pas d'adhesion, pas de billet), le flow court-circuite le formulaire
email. Pour les recharges euros (RE), on affiche le recapitulatif avec boutons
de paiement. Pour les recharges gratuites (RC/TM), le credit est immediat
(ecran de succes direct). Le formulaire email ne s'affiche que si le panier
contient un article qui necessite un user : adhesion (AD) ou billet.

---

### Float Django dans les attributs CSS style — piege `USE_L10N`

Quand on injecte un float Django dans un attribut `style=""` d'un template
(ex: `width: {{ pourcentage }}%`), et que `USE_L10N=True`, Django formate
le nombre avec la virgule francaise : `width: 84,6%` au lieu de `width: 84.6%`.

Le CSS est invalide — le navigateur ignore la propriete et applique le defaut
(souvent `width: auto` ou `100%`).

**Solution** : utiliser `|unlocalize` sur les nombres injectes dans du CSS.

```html
{% load l10n %}
{# BON — le point decimal est force #}
<div style="width: {{ pourcentage|unlocalize }}%;"></div>

{# MAUVAIS — la virgule casse le CSS en locale FR #}
<div style="width: {{ pourcentage }}%;"></div>
```

Ce piege affecte toutes les progress bars et tout element avec une dimension
calculee depuis une variable Django. Decouvert sur les progress bars du bilan
billetterie (Session 05, avril 2026).

---

### Piege 56 : `AutocompleteSelect` dans un formulaire custom Unfold

`AutocompleteSelect(field, admin_site)` attend `field.remote_field` (la relation FK),
pas le field Django lui-meme. De plus, `autocomplete_fields` sur le ModelAdmin ne
s'applique PAS si `get_form()` retourne une classe de formulaire directement
(`return self.add_form`). Il faut passer par `kwargs["form"] = self.add_form` puis
`return super().get_form(request, obj, **kwargs)` pour que Django applique les widgets.

Pour retirer le lien "+" (add related) d'un autocomplete, le faire dans `get_form()`
(pas dans `formfield_for_foreignkey` — `autocomplete_fields` ecrase le widget apres).

```python
def get_form(self, request, obj=None, **kwargs):
    form = super().get_form(request, obj, **kwargs)
    if "product" in form.base_fields:
        form.base_fields["product"].widget.can_add_related = False
    return form
```

Decouvert sur StockAdmin (Session 25, avril 2026).

---

### Piege 57 : Unfold `@display(label=...)` avec label complet

Pour afficher un label complet (ex: "Reception") avec une couleur de badge,
la fonction display doit retourner un **tuple `(cle, texte)`**. La cle est matchee
contre le dict `label`, le texte est affiche.

```python
LABELS = {TypeMouvement.RE: "success", TypeMouvement.PE: "danger"}

@display(description=_("Type"), label=LABELS)
def display_type(obj):
    # Tuple (cle, texte) : cle pour la couleur, texte pour l'affichage
    return obj.type_mouvement, obj.get_type_mouvement_display()
```

Si on retourne juste une string, Unfold l'utilise comme cle ET comme texte.
Retourner `get_type_mouvement_display()` seul ne matche pas les cles du dict
(qui sont les codes courts VE, RE, etc.).

Decouvert sur MouvementStockAdmin (Session 25, avril 2026).

---

### Piege 58 : HTMX double submit — boutons dans un form avec hx-target

Des boutons avec `hx-post` dans un `<form hx-target="...">` declenchent DEUX
requetes HTMX : une du bouton, une du form (heritage). Le partial se retrouve
imbrique dans lui-meme.

Solution : pas de `<form>`, des boutons `type="button"` autonomes avec
`hx-post`, `hx-vals`, `hx-include`, `hx-target` et `hx-headers` pour le CSRF.

```html
<!-- BON : bouton autonome, pas de form -->
<button type="button"
        hx-post="/action/"
        hx-vals='{"type": "RE"}'
        hx-include="#input-qty, #input-motif"
        hx-target="#container"
        hx-swap="innerHTML"
        hx-headers='{"X-CSRFToken": "{{ csrf_token }}"}'>
    Reception
</button>
```

Decouvert sur stock_actions_partial.html (Session 25, avril 2026).

---

### Piege 59 : OOB swap `innerHTML` vs `outerHTML` — les attributs ne sont PAS mis a jour

`hx-swap-oob="innerHTML"` remplace uniquement le **contenu interieur** du div cible.
Les attributs du div lui-meme (`data-*`, `class`, `aria-*`) ne sont **pas** modifies.

Si on a besoin de mettre a jour un `data-stock-bloquant` sur le div badge via OOB,
il faut `hx-swap-oob="outerHTML"` pour remplacer le div entier (tag + attributs + contenu).

```html
<!-- MAUVAIS : innerHTML ne met PAS a jour data-stock-bloquant sur le div -->
<div id="stock-badge-xxx" hx-swap-oob="innerHTML" data-stock-bloquant="true">
    <span>Epuise</span>
</div>

<!-- BON : outerHTML remplace tout le div, attributs inclus -->
<div id="stock-badge-xxx" hx-swap-oob="outerHTML" data-stock-bloquant="true">
    <span>Epuise</span>
</div>
```

Attention avec `outerHTML` : le nouveau div doit avoir le meme `id` pour que
les swaps suivants (ou le JS) puissent le retrouver.

Decouvert sur hx_stock_badge.html (Session 25, avril 2026).

---

### Piege 60 : HTMX WebSocket n'execute PAS les `<script>` dans les messages

Les `<script>` inclus dans du HTML recu via l'extension HTMX ws (`hx-ext="ws"`)
ne sont **jamais executes**. C'est une decision de securite de HTMX.

Si on a besoin de modifier le DOM au-dela de l'OOB swap (ex: propager un attribut
d'un badge vers un container parent), utiliser un listener JS sur `htmx:wsAfterMessage`
qui lit le DOM apres le swap et propage les changements.

```javascript
// Le script inline dans le HTML WebSocket ne s'execute PAS :
// <script>document.querySelector(...).classList.add('bloquant')</script>

// Solution : listener global qui s'execute apres chaque message WebSocket
document.body.addEventListener('htmx:wsAfterMessage', function() {
    // Lire le badge et propager l'etat vers le container parent
    var badges = document.querySelectorAll('[id^="stock-badge-"]');
    badges.forEach(function(badge) {
        var uuid = badge.id.replace('stock-badge-', '');
        var container = document.querySelector('[data-uuid="' + uuid + '"]');
        if (!container) return;
        if (badge.dataset.stockBloquant === 'true') {
            container.classList.add('article-bloquant');
            container.dataset.stockBloquant = 'true';
        } else {
            container.classList.remove('article-bloquant');
            delete container.dataset.stockBloquant;
        }
    });
});
```

Decouvert sur le broadcast stock WebSocket (Session 25, avril 2026).

---

### Piege 61 : Dedupliquer les broadcasts quand le panier a N fois le meme article

Quand le panier contient 5x Biere, `_creer_lignes_articles()` boucle 5 fois
sur le meme produit. Chaque iteration decremente le stock et collecte les donnees
pour le broadcast. Sans deduplication, le broadcast envoie 5 divs OOB avec le meme
`id` — le resultat depend de l'ordre d'iteration de HTMX sur `fragment.children`.

Solution : dedupliquer par `product_uuid` et ne garder que le dernier etat (stock final).

```python
# MAUVAIS : 5 entrees pour le meme produit
donnees_a_broadcaster = list(produits_stock_mis_a_jour)

# BON : deduplication par product_uuid, seul l'etat final compte
donnees_par_produit = {}
for donnee in produits_stock_mis_a_jour:
    donnees_par_produit[donnee["product_uuid"]] = donnee
donnees_a_broadcaster = list(donnees_par_produit.values())
```

Decouvert via le test E2E WebSocket multi-onglet (Session 25, avril 2026).

---

### Piege 62 : `stock.save()` apres `StockService.ajuster_inventaire()` ecrase la quantite

`StockService.ajuster_inventaire()` utilise `F()` pour un update atomique de la quantite.
L'instance Python en memoire garde l'ancienne valeur. Si on fait `stock.save()` apres
(pour modifier un autre champ comme `autoriser_vente_hors_stock`), Django ecrase
la quantite en DB avec l'ancienne valeur en memoire.

```python
# MAUVAIS : stock.save() ecrase la quantite ajustee par F()
stock.autoriser_vente_hors_stock = True
stock.save()
StockService.ajuster_inventaire(stock=stock, stock_reel=10)  # DB: qty=10
stock.autoriser_vente_hors_stock = False
stock.save()  # DB: qty=100 (ancienne valeur en memoire !)

# BON : utiliser update() pour modifier uniquement le champ voulu
StockService.ajuster_inventaire(stock=stock, stock_reel=10)
stock.refresh_from_db()
Stock.objects.filter(pk=stock.pk).update(autoriser_vente_hors_stock=False)
```

Ce piege affecte tout code qui appelle `save()` sur une instance dont un champ
a ete modifie par `F()` ou `update()` sans `refresh_from_db()` entre les deux.

Decouvert dans le setup du test E2E WebSocket (Session 25, avril 2026).

---

### Piege 63 : Daphne ne hot-reload PAS les consumers WebSocket

Contrairement a `runserver` qui recharge le code Python a chaque modification,
Daphne charge les consumers au demarrage et ne les recharge jamais.

Si on ajoute une methode `stock_update()` sur `LaboutikConsumer`, les messages
`type: "stock_update"` sont **silencieusement ignores** tant que Daphne n'est pas
redemarre. Les logs montrent le broadcast mais rien n'arrive aux navigateurs.

```bash
# Apres modification de wsocket/consumers.py, toujours redemarrer Daphne
# Le serveur HTTP hot-reload (views, templates) mais PAS les consumers ASGI
```

Decouvert lors du debug WebSocket (Session 25, avril 2026).

### Piege 64 : `#articles-zone` n'existe pas — le conteneur est `#products`

L'element qui contient la grille d'articles POS s'appelle `#products`
(defini dans `cotton/articles.html`). Il n'y a pas de `#articles-zone` dans le DOM.
Si un subagent ou un dev utilise `document.querySelector('#articles-zone')`, il obtient
`null` et le `dispatchEvent` qui suit crash avec `Cannot read properties of null`.

Toujours verifier les IDs reels dans les templates avant de les utiliser dans le JS.

Decouvert en session 28 (avril 2026) — refonte overlay tarif.

### Piege 65 : `conditional_fields` Unfold ne fonctionne PAS dans les inlines

L'attribut `conditional_fields` d'Unfold (Alpine.js) est reserve au `ModelAdmin` principal.
Les templates inline (`stacked.html`, `tabular.html`) n'ont pas de support `x-show`.
Pour des champs conditionnels dans un inline, utiliser le mecanisme custom
`inline_conditional_fields` + `inline_conditional_fields.js` (cree en session 26).

Pour reagir a une ligne ajoutee par « Ajouter un autre », ecouter l'evenement
`formset:added` (emis par `inlines.js` de Django, `bubbles: true`, prefixe dans
`detail.formsetName`). Un `MutationObserver` en `subtree: false` sur `#<prefixe>-group`
ne voit RIEN : Unfold insere la ligne plusieurs niveaux plus bas
(`#<prefixe>-group > fieldset > ... > #<prefixe>-data`). Symptome : regles appliquees
aux tarifs existants, mais pas aux tarifs ajoutes — donc jamais sur une page de
creation (issue #408). Test : `tests/e2e/test_admin_tarif_champs_conditionnels_creation.py`.

Decouvert en session 26 (avril 2026) — refactoring PriceInline.

### Piege 66 : lignes panier a montant variable — suffixe `--N` obligatoire

Les tarifs a montant variable (prix libre, poids/mesure) doivent creer une ligne panier
unique a chaque saisie : `repid-{uuid}--{priceUuid}--{N}`. Sans le suffixe `--N`,
la 2e saisie ecrase la 1re (meme cle = increment qty au lieu de nouvelle ligne).
Le backend (`extraire_articles_du_post`) ignore le 3e segment `--N` lors du parsing.
Les tarifs fixes n'ont PAS de suffixe (clic = increment qty sur la meme ligne).

Decouvert en session 28 (avril 2026) — overlay multi-clic.

### Piege 67 : `custom_amount` rejete si `free_price=False` — aussi valide pour `poids_mesure`

Le backend (`_extraire_articles_du_panier`) rejetait le `custom_amount_centimes`
quand `prix_obj.free_price` etait False. Mais pour les tarifs `poids_mesure`, le JS
envoie aussi un `custom_amount` (le prix calcule : quantite x prix unitaire).
Il faut accepter le `custom_amount` quand `prix_obj.poids_mesure` est True.

```python
# MAUVAIS : rejette le custom_amount pour les tarifs poids/mesure
if not prix_obj.free_price:
    custom_amount_centimes = None

# BON : accepter aussi pour poids_mesure
if prix_obj.poids_mesure:
    pass  # accepter le montant calcule par le JS
elif prix_obj.free_price:
    # verifier minimum
else:
    custom_amount_centimes = None  # rejeter
```

Decouvert par le test E2E test_09 (session 28, avril 2026).

---

### Piege 68 : Signal post_save Asset et schema public — `UndefinedTable`

Le signal `fedow_core.signals.creer_ou_mettre_a_jour_product_recharge` se declenche
a chaque `Asset.objects.create()`. Il tente de creer un `CategorieProduct` et un
`Product` — qui sont des TENANT_APPS. Si le code tourne dans le schema `public`
(ex: tests `test_fedow_core.py` qui creent des Assets sans `tenant_context`),
la table `BaseBillet_categorieproduct` n'existe pas → `UndefinedTable`.

**Solution** : le signal verifie `connection.schema_name` en tout debut et retourne
immediatement si on est dans le schema `public` :

```python
schema_courant = connection.schema_name
if schema_courant == "public":
    return
```

**Consequence pour les tests** : les tests qui creent un Asset en `schema_context('lespass')`
declenchent le signal normalement. Les tests qui creent un Asset sans schema tenant
(ex: `test_fedow_core.py`) ne declenchent PAS le signal (pas de Product cree).

Decouvert lors de l'implementation Asset-first recharge products (avril 2026).

---

### Controlvanne / Tireuses connectees (session controlvanne, avril 2026)

**9.40 — Fixtures controlvanne : `get_or_create` obligatoire pour Product.**
Product a une contrainte unique `(categorie_article, name)`. Les fixtures session-scoped ne nettoient pas la DB (dev DB partagee). Utiliser `get_or_create` au lieu de `create`, sinon `UniqueViolation` au 2e run.

**9.41 — `PointDeVente` de test : toujours `hidden=True`.**
Les tests `test_menu_ventes` cherchent le premier PV visible (`hidden=False, order_by poid_liste`). Un PV de test sans produits POS casse ces tests si son `poid_liste` est bas. Toujours creer les PV de test avec `hidden=True`.

**9.42 — `Price.archived` n'existe pas.**
Le champ `archived` est sur `Product` et `Event`, pas sur `Price`. Les filtres `prices.filter(poids_mesure=True, archived=False)` levent un `FieldError`. Utiliser `prices.filter(poids_mesure=True)`.

**9.43 — `TireuseAPIKey` vs `LaBoutikAPIKey` : isolation des cles.**
`HasTireuseAccess` n'accepte que `TireuseAPIKey`. Un test avec `auth_headers` (LaBoutikAPIKey du conftest) recevra un 403 sur les endpoints controlvanne. Creer une fixture dediee `tireuse_api_key`.

**9.44 — Authorize controlvanne necessite un asset TLF + wallet + token.**
Depuis la Phase 3, `authorize` verifie le solde wallet. Une carte sans wallet ou un tenant sans asset TLF → `authorized: False`. Les fixtures de test doivent creer le wallet ephemere, l'asset TLF, et un Token avec du solde.

---

### Cascade multi-asset NFC (session 29, 2026-04-08)

**9.95 — `yield` dans une fixture sort du `schema_context` : le teardown crashe.**
Les fixtures pytest avec `yield` sortent du context manager avant le teardown.
Si la fixture cree un objet dans `schema_context(tenant)` et le supprime apres `yield`,
le DELETE s'execute en schema public → `UndefinedTable`.
Solution : wrapper le teardown dans un `schema_context` separe.
```python
# MAUVAIS : yield sort du with, delete() crashe en schema public
@pytest.fixture(scope="session")
def ma_fixture(tenant):
    with schema_context(tenant.schema_name):
        obj, key = Model.objects.create_key(name="test")
        yield key
        obj.delete()  # <- UndefinedTable !

# BON : teardown dans son propre schema_context
@pytest.fixture(scope="session")
def ma_fixture(tenant):
    with schema_context(tenant.schema_name):
        obj, key = Model.objects.create_key(name="test")
    yield key
    with schema_context(tenant.schema_name):
        try:
            obj.delete()
        except Exception:
            pass
```
Decouvert sur `tireuse_api_key_billing` (session 29, avril 2026). L'erreur
laisse la connexion DB en "broken transaction", ce qui fait echouer TOUS
les tests suivants dans la suite — pas juste le teardown.

**9.96 — Signal `post_save` Asset + `UniqueViolation` dans les fixtures de test.**
`AssetService.creer_asset()` declenche le signal `creer_ou_mettre_a_jour_product_recharge`
qui cree un Product "Recharge {name}". Si ce Product existe deja d'un run precedent
(la DB dev n'est pas reinitialisee), le signal leve `UniqueViolation`.
Solution : reutiliser l'asset existant avec `get_or_create` au lieu de toujours creer.
```python
# MAUVAIS : UniqueViolation si le Product existe deja
asset = AssetService.creer_asset(tenant=t, name='TestCoin', ...)

# BON : reutiliser s'il existe
asset = Asset.objects.filter(tenant_origin=t, name='TestCoin', category=Asset.TLF).first()
if asset:
    asset.active = True
    asset.save(update_fields=['active'])
else:
    asset = AssetService.creer_asset(tenant=t, name='TestCoin', ...)
```
Decouvert sur `test_paiement_cashless.py` fixture `asset_tlf` (session 29).

**9.97 — `.first()` sans `order_by` sur Asset : resultats non-deterministes.**
Extension du piege 9.37. `Asset.objects.filter(category=Asset.TNF).first()` retourne
un asset aleatoire quand il y en a plusieurs (ordre par UUID). La cascade NFC utilise
`AssetService.obtenir_assets_accessibles()` qui est `order_by('name')`.
Si le test configure le solde sur un asset different de celui que la cascade utilise,
le solde semble toujours a 0.
Solution : utiliser le meme queryset que le code de production.
```python
# MAUVAIS : peut retourner un asset different de celui que la cascade utilise
asset = Asset.objects.filter(tenant_origin=t, category=Asset.TNF).first()

# BON : meme queryset que la cascade
asset = AssetService.obtenir_assets_accessibles(t).filter(category=Asset.TNF).first()
```

**9.98 — Products de recharge sans `product.asset` FK ne s'affichent pas dans la grille POS.**
Depuis le refactoring "Asset-first" (session recharge products), `_construire_donnees_articles()`
filtre les produits de recharge par `product.asset`. Si `product.asset is None`, le produit
est ignore — pas de tuile dans la grille, pas d'erreur.
Les tests qui creent des produits de recharge manuellement (sans passer par le signal Asset)
doivent lier le product a l'asset : `product.asset = asset_tlf; product.save()`.

**9.99 — Soldes residuels entre tests : utiliser `_reset_tous_les_soldes_fiduciaires()`.**
Les tests pytest ne font pas de rollback (DB dev partagee). Un test qui laisse 18000 centimes
TLF fait echouer le test suivant qui attend un solde insuffisant.
Toujours remettre a zero les soldes fiduciaires (TNF, TLF, FED) au debut d'un test
de cascade avant de configurer les soldes souhaites.
```python
def _reset_tous_les_soldes_fiduciaires(wallet):
    Token.objects.filter(
        wallet=wallet,
        asset__category__in=[Asset.TNF, Asset.TLF, Asset.FED],
    ).update(value=0)
```

**9.100 — `database_sync_to_async` (Channels) ne herite pas de `connection.tenant`.**
Les workers threads crees par `database_sync_to_async` partent du schema `public`.
Toute requete sur une TENANT_APP (TireuseBec, RfidSession, etc.) leve
`ProgrammingError: relation "xxx" does not exist`.
Solution : recuperer `scope["tenant"]` (mis par `WebSocketTenantMiddleware`)
et appeler `connection.set_tenant(tenant)` en debut de methode sync.
```python
@database_sync_to_async
def _ma_methode_sync(self, ...):
    tenant = self.scope.get("tenant")
    if tenant:
        from django.db import connection as db_connection
        db_connection.set_tenant(tenant)
    # Maintenant les queries TENANT_APPS fonctionnent
    TireuseBec.objects.filter(...)
```

**9.101 — `docker exec` ignore les changements de `.env` tant que le container n'est pas redemarre.**
Le fichier `.env` est charge par `docker compose` au demarrage du container
(`env_file: .env`). Ajouter une variable dans `.env` ne la rend PAS disponible
dans le process du runserver ni dans les `docker exec` tant que le container
tourne. Pour debloquer une session sans faire `docker compose restart` :

```bash
# Passer la variable explicitement au docker exec
docker exec -e E2E_TEST_TOKEN='<valeur>' lespass_django ...
```

Et pour le runserver : le relancer avec la variable exportee dans le pane byobu.
Sinon, redemarrage propre via `docker compose restart lespass_django`.

**9.102 — `django_db_blocker.unblock()` pour une fixture E2E qui lit la DB.**
Les tests E2E ne peuvent pas utiliser `@pytest.mark.django_db` (rollback
incompatible avec un serveur Django reel derriere Traefik). Pytest-django
bloque alors toutes les queries ORM par defaut — meme read-only. Une fixture
session-scoped qui lit juste des slugs/UUIDs (ex: `e2e_slugs`) doit ouvrir
le blocker avant la query :

```python
@pytest.fixture(scope="session")
def e2e_slugs(django_db_blocker):
    with django_db_blocker.unblock():
        tenant = TenantClient.objects.get(schema_name="lespass")
        with tenant_context(tenant):
            event = Event.objects.get(name="E2E Test — Event gratuit")
            return {"slug": event.slug}
```

`unblock()` est **read-only** : pas de rollback, pas de transaction wrapper
— ce qui convient exactement au besoin de lire des donnees seedees.

**9.103 — `Event.save()` regenere le slug a chaque appel → impossible de forcer un slug fixe en seed.**
`Event.save()` fait `self.slug = slugify(f"{name} {datetime-fmt} {pk.hex[:8]}")`.
Les 8 derniers caracteres viennent de `pk.hex[:8]` — genere par la DB a la
premiere insertion. Donc pour des fixtures seedees via `get_or_create` :

- Le slug est **stable** entre 2 runs (pk inchange sur les reads) ✓
- Mais **imprevisible** sans lire la DB une fois ✗

Pour un test E2E, ne pas tenter de deviner le slug — le recuperer via une
fixture `e2e_slugs` qui query la DB (cf. 9.102).

**9.104 — `/panier/` n'a PAS de champs `first_name` / `last_name` si `user.is_authenticated`.**
Le template `panier_content.html` (ligne ~95) affiche juste l'email de l'user
et un bouton `[data-testid="panier-checkout"]`. Les firstname/lastname sont
collectes au niveau du booking_form (event) ou membership_form (adhesion),
puis stockes sur les items panier — PAS saisis au moment du checkout.

Les tests E2E qui tentent `page.fill("input[name='first_name']", ...)` sur
`/panier/` timeout (element inexistant). Pour un user authenticated, cliquer
directement `[data-testid="panier-checkout"]`.

**9.105 — `booking-add-and-pay` n'apparait que si `panier.count > 0`.**
Dans `booking_form.html` (ligne 498+), le template rend :
- Panier vide : `booking-submit` (Pay now) + `booking-add-to-cart`
- Panier non-vide : `booking-add-to-cart` + `booking-add-and-pay`

Pour tester le chainage "Add to cart and pay" sans fragilite, **pre-remplir
le panier** avec un item avant de naviguer vers l'event cible :

```python
# Pre-fill : add billet gratuit → badge = 1
page.goto(f"/event/{gratuit_slug}/")
# ... click booking-add-to-cart

# Maintenant sur event payant, booking-add-and-pay est visible
page.goto(f"/event/{payant_slug}/")
# ... click booking-add-and-pay → redirect Stripe
```

**9.106 — `page.wait_for_url` en Playwright Python passe une `str` au callback.**
Contrairement a Playwright JS qui passe un objet `URL`, la version Python
passe directement une string. Pour matcher un domaine :

```python
# ✅ Correct
page.wait_for_url(
    lambda url: "checkout.stripe.com" in url,
    timeout=15_000,
    wait_until="domcontentloaded",  # PIEGES 9.28 : Stripe n'atteint jamais networkidle
)

# ❌ Incorrect (AttributeError: 'str' object has no attribute 'hostname')
page.wait_for_url(lambda url: url.hostname == "checkout.stripe.com")
```

**9.107 — `runserver_plus` (Werkzeug) ne gere pas les WebSockets.**
Le dev lance souvent `runserver_plus` pour le debugger Werkzeug (pin, PDB inline).
Mais Werkzeug n'est pas ASGI — il repond 404 sur les routes `/ws/...` et ne
gere aucun upgrade WebSocket. Pour les tests qui verifient un flow WebSocket
(stock realtime, chat, notifications) :

- **Lancer le serveur en mode ASGI** : `manage.py runserver` (Django 4+ bascule
  automatiquement en ASGI si `daphne` est dans INSTALLED_APPS avant `django.contrib.staticfiles`).
  Alias `rsp` defini dans `.bashrc` du container : `poetry run python manage.py runserver 0.0.0.0:8002`.
- **Detection automatique cote test** : pattern `page.evaluate` qui tente une
  vraie connexion WS et renvoie bool. Exemple :

```python
def _websocket_endpoint_available(page):
    page.goto("/")
    return bool(page.evaluate("""
        () => new Promise((resolve) => {
            try {
                const ws = new WebSocket('wss://' + location.host + '/ws/rfid/all/');
                ws.onopen = () => { ws.close(); resolve(true); };
                ws.onerror = () => resolve(false);
                ws.onclose = () => resolve(false);
                setTimeout(() => resolve(false), 3000);
            } catch { resolve(false); }
        })
    """))

# Puis dans le test
if not _websocket_endpoint_available(page):
    pytest.skip("Serveur non-ASGI (runserver_plus probable).")
```

**9.108 — `runserver`/`runserver_plus` auto-reload perd les env vars inline.**
Quand le serveur detecte un changement de fichier et se redemarre (StatReloader),
il forke un nouveau process qui HERITE de l'env du parent — donc les variables
exportees AVANT le lancement sont conservees. MAIS si la variable est passee
inline au lancement (`E2E_TEST_TOKEN='...' manage.py runserver ...`), elle est
dans l'env du shell au moment du fork → persiste au reload.

Le piege : si tu lances via `docker exec` avec `-e E2E_TEST_TOKEN=...`, la
variable est dans l'env du process `docker exec`. Un kill/restart du container
ou un reload via `docker compose restart` perd cette variable (non dans `.env`
tant qu'on n'a pas fait `docker compose up` ou equivalent).

**Solution en dev :**
- Ajouter la variable dans `.env` (charge via `env_file` dans docker-compose)
- OU lancer toujours avec `-e VAR=value` sur le `docker exec`

**9.109 — Admin de test `admin@admin.com` seede uniquement sur Lespass.**
`demo_data_v2` cree `admin@admin.com` comme `client_admin` uniquement du
tenant Lespass (cf. commande ligne ~1914). Pour les tests cross-tenant
(ex: federation Lespass ↔ Chantefrein), il faut explicitement grant l'admin
sur le 2e tenant via une fixture setup/teardown :

```python
@pytest.fixture
def _grant_admin_on_chantefrein(admin_email, django_shell):
    django_shell(
        "from AuthBillet.models import TibilletUser\n"
        "from django.db import connection\n"
        f"u = TibilletUser.objects.get(email='{admin_email}')\n"
        "u.client_admin.add(connection.tenant)\n"
        "u.save()",
        schema="chantefrein",
    )
    yield
    # Teardown : retirer pour ne pas casser test_admin_permissions
    # qui asserts client_admin_count=1.
    django_shell(
        "u.client_admin.remove(connection.tenant)\n...",
        schema="chantefrein",
    )
```

**9.110 — Teardown filter wide-match qui touche les seeds partages.**
Un teardown `Product.objects.filter(name__icontains='E2E ')` (wide match) va
matcher les seeds `E2E Test —` crees par `demo_data_v2._seed_e2e_fixtures`.
Si un autre test a cree un `PriceSold` sur ces produits (flow panier), le
teardown leve `ProtectedError` sur `Price.delete()`.

**Regle :** les teardowns qui suppriment par nom doivent **exclure** les
prefixes de seeds stables :
```python
prods_a_nettoyer = (
    Product.objects.filter(name__icontains='E2E ')
    .exclude(name__startswith='E2E Test —')  # preserve seeds panier
)
```

**9.111 — `test_demarrer_skin.py` TUE le serveur de dev, et 6 tests HTTP tombent en 502.**
Symptome : on lance la suite complete, elle finit avec ~6 echecs sans rapport entre
eux (`test_event_images`, `test_membership_create`, `test_postal_address_*`,
`test_reservation_create`, `test_event_create_extended`), dont un `502 <html>`. On
cherche la regression dans son propre code : elle n'existe pas.

Cause : `test_demarrer_skin.py` cree un dossier de gabarits
`pages/templates/pages/pytest-skin-jetable/` (via `call_command("demarrer_skin", ...)`)
puis le supprime avec `shutil.rmtree`. Pendant ce temps, le `StatReloader` du serveur
de dev fait un `glob` sur l'arborescence des templates : il voit le dossier
apparaitre, l'ajoute a sa liste de surveillance, le dossier disparait, et le reloader
leve une `FileNotFoundError` **non rattrapee** :

```
File "django/utils/autoreload.py", line 410, in snapshot_files
FileNotFoundError: [Errno 2] No such file or directory:
    '/DjangoFiles/pages/templates/pages/pytest-skin-jetable'
```

**Le serveur meurt.** `test_demarrer_skin` passant avant `test_event_*` dans l'ordre
alphabetique, tous les tests qui tapent le serveur en HTTP reel echouent ensuite.

**Diagnostic en 5 secondes** — avant de chercher quoi que ce soit dans son code :
```bash
curl -sk -o /dev/null -w "%{http_code}\n" https://<tenant>.tibillet.localhost/
# 502 -> le serveur est mort, les echecs ne viennent pas de toi
```
Puis lire le pane du serveur : `tmux capture-pane -t 0.1 -p | tail -40`.

**Regle :** relancer le serveur (`rsp` dans le shell du conteneur) et rejouer les
tests echoues avant de conclure a une regression. Les tests qui creent ou suppriment
des **dossiers** sous `pages/templates/` sont incompatibles avec un serveur en
auto-reload tournant en parallele.

**9.113 — Migration qui mele DDL et DML : « pending trigger events », et application PARTIELLE en multi-tenant.**
Une migration qui ajoute des colonnes (DDL) **puis** convertit les donnees avec un
`RunPython` (DML) **puis** supprime des colonnes (DDL) echoue sous Postgres :

```
OperationalError: cannot ALTER TABLE "pages_bloc" because it has pending trigger events
OperationalError: cannot CREATE INDEX "pages_bloc" because it has pending trigger events
```

Postgres refuse un `ALTER`/`CREATE INDEX` sur une table qui vient de recevoir des
`UPDATE`/`DELETE` dans la **meme transaction**.

**Le piege multi-tenant, bien plus couteux :** `migrate_schemas` traite les schemas
un par un. La migration **reussit** sur tous les schemas **vides** (le `RunPython`
n'y fait rien, donc aucun trigger event) et **echoue** sur ceux qui portent des
donnees. On se retrouve avec une base **a moitie migree** : ici, 31 schemas passes
a l'etat final et 5 restes en arriere — dont les 3 seuls qui contenaient des blocs.

**La regle en trois points :**

1. **`atomic = False`** sur la migration qui mele DDL et DML — Django enchaine alors
   chaque operation dans sa propre transaction.
2. **Les suppressions de colonnes dans une migration SEPAREE**, jamais dans celle qui
   convertit les donnees. Et attention : `makemigrations` place les `RemoveField`
   **en premier**, donc il detruit les colonnes AVANT que le `RunPython` puisse les
   lire — l'ordre genere est a corriger a la main.
3. **Toujours relire l'etat de TOUS les schemas apres un echec**, pas seulement de
   celui qu'on regarde :

```python
c.execute("SELECT column_name FROM information_schema.columns "
          "WHERE table_schema=%s AND table_name='pages_bloc'", [schema])
c.execute('SELECT name FROM "' + schema + '".django_migrations WHERE app=%s', ['pages'])
```

Les schemas deja arrives a l'etat final se rattrapent avec
`migrate_schemas --schema=<nom> --fake pages <numero>` — **apres avoir verifie qu'ils
sont bien vides**, sinon on marque comme faite une conversion qui n'a jamais eu lieu.

**9.112 — Un test qui pose une valeur unique se heurte aux donnees reelles de la base de dev.**
`test_kiosk_models::test_le_formulaire_enregistre_le_lecteur_chez_stripe` utilisait
le code Stripe `"simulated-wpe"`. Or `TPEBancaireForm` refuse un code deja porte par
un autre lecteur, et la base de dev contient un vrai lecteur de demonstration
(`TPE Démo (simulé)`, tenant `lespass`) qui utilise exactement ce code. Le test passe
sur une base fraiche et echoue des qu'une demo existe — echec **intermittent** selon
la machine.

La fixture `clean_kiosk` ne rattrape pas le cas : elle nettoie par
`name__startswith="TEST_"`, alors que le conflit porte sur `registration_code`.

**Regle :** sur base de dev partagee (pattern du projet : pas de rollback), tout
champ **unique** pose par un test doit porter un prefixe de test
(`TEST_code-enregistrement-accepte`), jamais une valeur « realiste » qu'un humain
pourrait avoir saisie dans l'admin. Et ne jamais supprimer la donnee reelle qui gene :
c'est celle du mainteneur.

**9.114 — Un objet sorti d'un `tenant_context` est en LECTURE SEULE. Une methode appelee depuis le template ECRIT sur le mauvais schema.**

Le pattern « je parcours les lieux, j'empile les objets, j'affiche la liste » est
partout dans `/my_account/`. Il est sur tant qu'on ne touche que des champs **deja
charges**. Il devient corrupteur des qu'on appelle, **apres** la sortie du `with`,
une methode qui retourne en base.

```python
# ❌ Les objets sont deracines : la connexion est revenue au lieu courant
memberships = []
for tenant in user.client_achat.exclude(schema_name='public'):
    with tenant_context(tenant):
        for membership in Membership.objects.filter(user=user):
            memberships.append(membership)
    # <- sortie du with : connexion de retour sur le lieu de la page

# ✅ Tout ce qui peut requeter ou sauver est evalue DANS le with
memberships = []
for tenant in user.client_achat.exclude(schema_name='public'):
    with tenant_context(tenant):
        for membership in Membership.objects.filter(user=user):
            membership.est_valide = membership.is_valid()   # calcule ici
            memberships.append(membership)
```

```django
{# ❌ appels de methode au rendu, donc HORS tenant_context #}
{% if membership.is_valid %}
{{ membership.get_deadline|naturaltime }}

{# ✅ lecture d'un attribut calcule dans la boucle, et du champ concret #}
{% if membership.est_valide %}
{{ membership.deadline|naturaltime }}
```

**`get_deadline` est le meme piege que `is_valid`**, et il est plus facile a rater :
il ressemble a un getter inoffensif, mais il appelle `set_deadline()` — donc
`save()` — des que `deadline` est vide. Les cartes d'adhesion V2 et classic en
contenaient quatre chacune. Apres le calcul dans la boucle, `membership.deadline`
porte deja la bonne valeur : le champ concret suffit, et il ne requete rien.

**Pourquoi c'est une corruption silencieuse.** `is_valid()` appelle `get_deadline()`,
qui appelle `set_deadline()` si `deadline` est vide — et `set_deadline()` se termine
par `self.save()`. Or `Membership.uuid` n'est **pas** `primary_key=True` : la PK est
l'`id` auto-incremente, et les `id` sont sequentiels **par schema**. Le `save()`
produit donc :

```sql
UPDATE "BaseBillet_membership" SET deadline = '...' WHERE id = 42;
```

…sur le schema du lieu **affiche**, pas celui d'origine. L'adhesion n°42 du Cafe A
ecrase l'adhesion n°42 de la Salle B, qui appartient a quelqu'un d'autre. Si l'`id`
n'existe pas dans le schema courant, Django enchaine sur un `INSERT`. Selon les
donnees, cet INSERT cree une adhesion fantome **en silence**, ou echoue en
`IntegrityError` sur la FK `price_id` (le Price vient de l'autre schema) — donc un
500 dans les logs. Corruption muette ou crash inexplique : les deux sont couteux,
et aucun test ne rougit.

Effet secondaire plus discret : `set_deadline()` lit `Configuration.get_solo().get_tzinfo()`,
donc le fuseau du **mauvais** lieu. La Reunion / metropole = plusieurs heures d'ecart
sur une fin d'adhesion.

**Comment le reperer en relecture.** Dans un template alimente par une boucle
`tenant_context`, tout `{{ obj.methode }}` ou `{% if obj.methode %}` est suspect :
Django appelle la methode au rendu. Seuls sont surs les champs concrets et les
relations couvertes par `select_related` / `prefetch_related`.

**Le gabarit compte autant que la vue.** `MyAccount.membership` appelait bien
`is_valid()` dans le `with` — mais la carte classic rappelait `is_valid` et
`get_deadline` au rendu, hors `with`. Quand `set_deadline()` renvoie `None`
(adhesion sans `price`), `deadline` reste vide et **chaque** rendu refait un
`save()` sur le mauvais schema. Corriger la vue sans corriger le gabarit ne
suffit donc pas : il a fallu traiter les deux.

**Le meme piege, en plus discret : `get_iteration_end_date`.** Il ressemble a un
getter inoffensif, mais il lit `Configuration.get_solo().get_tzinfo()` : appele
au rendu, il prend le fuseau du **mauvais** lieu pour les echeances CAL_MONTH /
CIVIL / SCHOLAR — une fin d'engagement peut basculer d'un jour. Il ne sauve pas,
donc pas de corruption, mais le resultat est faux.
Traite le 2026-09-21 : les vues posent `date_fin_engagement` dans le `with` (un
appel au lieu de trois par carte), et `tests/pytest/test_membership_gabarits_attributs.py`
interdit desormais par test statique tout appel de methode sur `membership` dans
les gabarits de carte.

Rencontre sur `/my_account/` skin V2 (`BaseBillet/views.py`, boucle memberships) en
relisant le pull du 2026-09-18.

---

### Piege 71 : Locale francaise et DecimalField dans les templates JS

Django avec `USE_L10N=True` rend les nombres decimaux avec une **virgule** en locale
francaise : `43,5769` au lieu de `43.5769`. Si on injecte un `DecimalField` (latitude,
longitude, prix) directement dans un `<script>` via `{{ valeur }}`, le JS recoit
`var lat = 43,5769` qui est interprete comme deux valeurs separees → `SyntaxError`.

**Solution** : utiliser `{% localize off %}...{% endlocalize %}` autour des valeurs
numeriques injectees dans du JavaScript.

```html
{% load l10n %}
<script>
var lat = {% localize off %}{{ config.postal_address.latitude }}{% endlocalize %};
</script>
```

Rencontre sur : `infos_pratiques.html` (coordonnees GPS pour Leaflet), session 2026-04-10.

---

### Piege 72 : `| safe | escapejs` dans les templates email

Le filtre `escapejs` encode les caracteres HTML en sequences unicode (`\u003C` pour `<`).
Si on chaine `| safe | escapejs`, le HTML marque comme "sur" est re-encode et rendu
illisible dans le mail. `| safe` seul suffit. Sanitiser le contenu **avant** le template
avec `clean_html()` de `Administration/utils.py`.

Rencontre sur : `email_generique.html`, session 2026-04-10.

---

### Piege 73 : Spinner JS manuel vs loading-states HTMX

Le CSS `[data-loading] { display: none }` cache le spinner par defaut. L'extension
`loading-states` gere le `display` quand elle ajoute `.active`. Mais si du JS ajoute
`.active` manuellement (`form-spinner.mjs`), `display: none` reste → spinner invisible.

**Solution** : `display: flex !important` dans `.tibillet-overlay.active`.
Et utiliser `classList.add('active')` au lieu de `style.display = 'block'`.

Rencontre sur : spinner avant redirection Stripe, session 2026-04-10.

---

### Piege 74 : `Asset.federated_with` vs `Federation.tenants` — 3 chemins d'acceptation

Dans `fedow_core/models.py`, un `Asset` peut etre accepte par un `Client` (tenant)
via **3 mecanismes differents** :

1. `Asset.tenant_origin` — le tenant createur de la monnaie
2. `Asset.federated_with` — M2M **directe** Asset↔Client (flow invitation 1-to-1)
3. `Federation.assets` + `Federation.tenants` — M2M via le groupe Federation

Quand on calcule "qui accepte cette monnaie", il faut **unir les 3**. Un SQL qui ne
regarde qu'un seul chemin donnera un resultat incomplet.

Piege supplementaire : `fedow_core_asset_federated_with` a les colonnes
`(asset_id, client_id)` — **pas** `federation_id`. C'est une M2M directe vers Client.
Ne pas confondre avec `fedow_core_federation_tenants` qui lui a `(federation_id, client_id)`.

Voir `seo/services.py:get_all_assets()` pour une requete CTE qui fait les 3 unions.

Rencontre sur : enrichissement du cache SEO pour la page `/explorer/`, session 2026-04-12.

---

### Piege 75 : Animer `max-height` avec `scrollHeight` en JS — hack fragile

Le pattern courant pour animer l'ouverture d'un accordeon :
```js
panel.style.maxHeight = panel.scrollHeight + 'px';  // ouverture
panel.style.maxHeight = null;  // fermeture
```
Ca marche mais : si le contenu change apres ouverture la hauteur reste figee, il
faut recalculer scrollHeight a chaque toggle, et le `null` ne redevient pas
exactement `0` instantanement.

**Meilleure technique : `grid-template-rows: 0fr → 1fr`** (pas de JS, anime
n'importe quelle hauteur) :

```css
.accordion-panel {
    display: grid;
    grid-template-rows: 0fr;
    transition: grid-template-rows 280ms cubic-bezier(0.4, 0, 0.2, 1);
}
.accordion-panel > .panel-inner {
    overflow: hidden;
    min-height: 0;
}
.accordion-panel.open {
    grid-template-rows: 1fr;
}
```

Le JS devient trivial : `panel.classList.toggle('open')`. Requiere un wrapper
`.panel-inner` avec `overflow: hidden` et `min-height: 0`.

Rencontre sur : accordeon des cards lieu et monnaies de `/explorer/`, session 2026-04-12.

---

### Piege 76 : commentaires Django `{# ... #}` multi-ligne — DOM fantome avec id parasites

**Symptome** : un `<div id="confirm">` (ou autre id strategique) apparait dans le DOM
sans qu'aucun template ne l'ait declare. Les fonctions `document.querySelector('#confirm')`
ciblent le mauvais element. Bug HTMX `targetError` ou des appels comme
`hideAndEmptyElement('#confirm')` ne nettoient pas l'element visible attendu.

**Cause** : Django ne supporte les commentaires `{# ... #}` **que sur une seule ligne**.
Un commentaire `{# ... #}` qui s'etend sur plusieurs lignes n'est PAS interprete comme
un commentaire — son contenu est **rendu litteralement** dans le HTML final. Si le
commentaire mentionne du HTML (par exemple `<div id="confirm">` pour expliquer pourquoi
on cible cet id), le navigateur interprete ce texte comme un VRAI element et l'ajoute
au DOM. Resultat : un id parasite, doublon non visible mais qui casse les selecteurs JS.

```django
{# ❌ MULTI-LIGNE INVALIDE — rendu en texte brut, le <div id=confirm> devient un vrai element DOM
   Cibler #messages car le retour n'a pas de <div id="confirm"> en racine,
   un swap outerHTML sur #confirm ferait disparaitre l'overlay. #}

{# ✅ Single-line OK — Django interprete bien comme commentaire #}

{% comment %}
✅ Multi-ligne OK — c'est la SEULE syntaxe valide pour un commentaire multi-ligne.
On peut meme citer du HTML comme <div id="confirm"> sans risque, car le contenu est
completement supprime du HTML final.
{% endcomment %}
```

**Symptomes observes** (session 36, 2026-04-28) :
- 2 a 4 `<div id="confirm">` dans le DOM apres quelques cycles HTMX
- `hideAndEmptyElement('#confirm')` ne cachait QUE le doublon parasite (vide), laissant
  l'overlay reel visible et bloquant l'affichage de `#messages`
- Tres difficile a diagnostiquer car le commentaire s'affiche parfois litteralement
  en haut de l'ecran (texte brut visible) — signal qu'il est rendu, pas commente

**Regle** : pour TOUT commentaire Django de plus d'une ligne, utiliser
`{% comment %}{% endcomment %}`. Le `{# ... #}` est reserve aux notes inline une ligne.

**Bonus** : meme dans un `{% comment %}{% endcomment %}`, eviter de citer des `<div id="...">`
litteraux. Reformuler en prose ("div id confirm" sans angles) pour eviter qu'un parser
mal aligne ne ressuscite le bug. Defense en profondeur.

Rencontre sur : `hx_complement_paiement.html`, session 36 (refonte UI ecrans paiement POS, 2026-04-28).

---

### Pieges chantier Cartes NFC admin (sessions 2026-04-13/14)

#### `tag_id_cm` est le nom canonique du tag caissier au POS, pas `tag_id_primary`

Le tag NFC du caissier (carte primaire) est propage dans tout le POS sous le nom
`tag_id_cm` (tag id carte manager). On le trouve :
- En URL query param : `?uuid_pv=X&tag_id_cm=Y` entre toutes les pages POS
- En hidden field dans `#addition-form` (`addition.html:31`) : `<input name="tag_id_cm">`
- Disponible dans tous les templates POS via `{{ card.tag_id }}`

Ne pas inventer `tag_id_primary` ou autre — utiliser `tag_id_cm`.

#### `StaffAdminSite.get_urls()` override : custom AVANT super

Pour ajouter des URLs custom au scope `/admin/` :

```python
def get_urls(self):
    custom_urls = [path('mon-truc/', view, name='mon_truc'), ...]
    return custom_urls + super().get_urls()  # custom AVANT super
```

Si on inverse l'ordre, les URLs Django Admin captureront `mon-truc/` en 404 si
le format ressemble a un app_label.

#### Tile POS et `data-methode-caisse`

Le template `cotton/articles.html` rend les tiles POS avec `data-uuid`, `data-name`,
`data-price`, `data-group` mais PAS `data-methode-caisse` par defaut. Pour qu'un
JS handler puisse intercepter les clics par categorie metier (ex: `methode_caisse=VC`),
il faut ajouter cet attribut au template.

C'est fait depuis Phase 3 du chantier Cartes NFC : `data-methode-caisse="{{ article.methode_caisse }}"`
sur la `<div data-uuid=...>` ligne 18.

#### `_check_superuser` qui `raise PermissionDenied` dans une DRF ViewSet → JSON brut

Dans une vue HTML, il faut renvoyer un `HttpResponse` avec un template d'erreur,
PAS lever `PermissionDenied` qui est interceptee par DRF Browsable API et rendue
en JSON brut "HTTP 403 Forbidden".

```python
# MAUVAIS — affiche le rendu DRF JSON 403 brut
def _check_superuser(request):
    if not request.user.is_superuser:
        raise PermissionDenied(_('...'))

# BON — render un partial HTML d'erreur
def _check_superuser(request):
    if request.user.is_superuser:
        return None
    return render(request, 'partial/hx_messages.html', {...}, status=403)

# Caller :
forbidden = _check_superuser(request)
if forbidden is not None:
    return forbidden
```

Decouvert sur `Administration/views_bank_transfers.py` (Phase 2 chantier Cartes NFC).

#### Signal `send_membership_product_to_fedow` cree un Product a chaque Asset

Quand `AssetService.creer_asset(...)` est appele, un signal `post_save` cree
automatiquement un Product `Recharge {asset.name}` (categorie_article=NONE,
methode_caisse=RE). Ce Product a une contrainte unique sur (categorie_article, name).

**Consequences pour les tests** : si plusieurs fichiers de tests creent des Assets
avec des noms qui pourraient se chevaucher, ou si les Products ne sont pas nettoyes
dans le teardown, le 2e run du test cross-file echoue avec `IntegrityError` sur
`BaseBillet_product_categorie_article_name_fa9da1c7_uniq`.

**Workaround** : 
- Lancer chaque fichier de test en isolation (pas en suite combinee).
- Ou ajouter un cleanup explicit dans la fixture autouse de teardown.

**Fixture pretes a copier dans ton `conftest.py`** :

```python
import pytest
from django_tenants.utils import tenant_context
from BaseBillet.models import Product
from Customers.models import Client


@pytest.fixture(autouse=True)
def _cleanup_recharge_products_pollution():
    """
    Purge les Products 'Recharge *' crees par le signal post_save d'Asset
    (send_membership_product_to_fedow). Evite les collisions cross-file.
    Cleans up 'Recharge *' Products created by Asset post_save signal.
    """
    yield
    # Preferer un prefixe de test pour limiter le rayon d'action :
    # Prefer a test-specific prefix to limit blast radius:
    tenant = Client.objects.get(schema_name='lespass')  # adapter si besoin
    with tenant_context(tenant):
        Product.objects.filter(name__startswith='Recharge TEST_').delete()
```

**Bonne pratique** : prefixer les noms d'Asset de test par `TEST_` (ex. `Asset.objects.create(name='TEST_TLF_run42')`) pour que le cleanup ne touche jamais un Product metier legitime cree par un autre test ou un fixture durable.

**Pourquoi pas un `delete()` global sans prefixe ?** Risque de casser un fixture session-scope qui aurait cree un Asset legitime (donc un Product `Recharge X` metier). Le prefixe `TEST_` garantit que le cleanup reste localise.

Pre-existant — pollue depuis la creation du signal Asset post_save. Fix structurel
(desactivation conditionnelle du signal en test) hors scope Phase 1.5.

#### `page.request.post` Playwright + DRF ViewSet : besoin du X-CSRFToken header

Pour POST une form via `page.request.post(url, form={...})` apres un `login_as_admin`,
DRF exige le header CSRF. Le cookie `csrftoken` est defini apres `page.goto('/')`,
mais `page.request.post` ne le passe pas automatiquement.

```python
# Recuperer le token apres login + visite d'une page Django
page.goto('/laboutik/caisse/')
cookies = page.context.cookies()
csrf = next((c['value'] for c in cookies if c['name'] == 'csrftoken'), None)

response = page.request.post('/laboutik/paiement/vider_carte/',
    form={'tag_id': 'X', ...},
    headers={'X-CSRFToken': csrf, 'Referer': 'https://lespass.tibillet.localhost/'},
)
```

Decouvert sur `tests/e2e/test_pos_vider_carte.py` (Phase 3 chantier Cartes NFC).

#### Order de delete pour cleanup avec FK PROTECTED

`Transaction.primary_card` (FK PROTECTED) et `Token.asset` (FK PROTECTED) imposent
un ordre strict de cleanup en fin de test :

```
Transactions → Tokens → Cartes → Assets → Wallets
```

Si on supprime un Wallet ou un Asset avant les Transactions/Tokens qui les referencent,
django leve `ProtectedError`. Le `try/except Exception: pass` qui enrobe le cleanup
masque parfois ce probleme — preferer un ordre explicite.

#### `Asset.objects.get(category=Asset.FED)` peut lever MultipleObjectsReturned

Convention "1 seul FED dans le systeme" non enforced en DB. Si plusieurs FED ont ete
crees par accident (ex: tests successifs sans cleanup), l'appel `.get()` echoue.

Preferer :
```python
fed_asset = Asset.objects.filter(category=Asset.FED).first()
if fed_asset is None:
    raise RuntimeError('Aucun asset FED dans le systeme')
```

Decouvert sur `WalletService.rembourser_en_especes()` (Phase 1 chantier Cartes NFC).

#### `messages.success` apres `redirect()` depuis vue wrappee `admin_site.admin_view()`

Les messages Django flash (`messages.success`, `messages.warning`) ne sont PAS rendus
sur la page admin de redirect quand la vue source est wrappee par `admin_site.admin_view()`.

Symptomes :
- Le message est ajoute en session (vu via `request.session['_messages']`).
- La page de redirect (admin /change/) ne le rend pas.

Cause probable : Unfold ne rend pas le bloc messages dans son base template, ou le
contexte n'est pas peuple par le message middleware sur les vues custom.

**Workaround temporaire** : afficher le succes via le contenu du template render
(pas via `messages` framework). Ou utiliser un toast HTMX via `HX-Trigger` header.

A investiguer pour Phase 1.5 du chantier Cartes NFC. Touche les flows refund admin
et bank-transfers.

---

### Auth hardware TermUser (session 30, avril 2026)

**9.95 — `TermUser.save()` force `espece=TE` systematiquement.**
Si un test passe `espece='HU'` a `TermUser.objects.create(...)`, la valeur est
ecrasee par `TYPE_TERM`. Pour tester un user humain, utiliser `HumanUser` ou
`TibilletUser` directement, pas le proxy `TermUser`.

**9.96 — `TermUser.save()` detecte la creation via `_state.adding`, pas `not self.pk`.**
`TibilletUser.id` est un `UUIDField(default=uuid4)`, donc `self.pk` est toujours
truthy meme pour un nouvel objet. `_state.adding` est le pattern Django canonique
et est utilise dans `TermUser.save()` pour remplir `client_source` uniquement
a la creation. Le meme bug silencieux existe dans `HumanUser.save()` — a
corriger dans un futur ticket.

**9.97 — `LaBoutikAPIKey.user` est `OneToOneField` : un user = une cle max.**
Deux `LaBoutikAPIKey.objects.create_key(user=same_user)` levent `IntegrityError`
sur la contrainte unique. En test, toujours creer un user dedie par cle.

**9.98 — `client.force_login(term_user)` ne pose PAS `set_expiry(12h)`.**
La fixture `terminal_client` utilise `force_login` pour la rapidite, mais
cela ne simule pas exactement le bridge. Pour tester l'expiration de session,
faire un vrai POST sur `/laboutik/auth/bridge/`.
*Corrigé le 2026-10-20 :* le projet n'a **qu'un** backend d'authentification
(`AUTHENTICATION_BACKENDS` n'est pas défini : Django garde `ModelBackend`). Le
`backend=` de `force_login()` ou de `login()` est donc facultatif. L'écrire
(`backend="django.contrib.auth.backends.ModelBackend"`) évite seulement une erreur
le jour où l'on en ajoute un deuxième.

**9.99 — `/laboutik/auth/bridge/` a un throttle AnonRateThrottle 10/min.**
`BridgeThrottle` (`laboutik/views.py`) compte par adresse IP. Sa clé de cache est
`throttle_laboutik_auth_bridge_<ip>`, sur le cache par défaut, préfixée par le schéma du
lieu. *Corrigé le 2026-10-20 :* **ne pas** faire `cache.clear()` avant chaque appel
(voir « Ne PAS utiliser `cache.clear()` » plus bas : c'est un `flush_all` de memcached,
tous lieux confondus, partagé avec le serveur de dev). À la place :
- donner une IP unique à chaque test : `Client(HTTP_HOST=..., REMOTE_ADDR="10.9.x.y")`
  (pas d'en-tête `X-Forwarded-For` : avec `NUM_PROXIES = 1`, DRF lirait celui-ci) ;
- ou effacer la seule clé du compteur, dans le contexte du lieu :
  `with tenant_context(lespass): cache.delete(f"throttle_laboutik_auth_bridge_{ip}")`.
`test_hardware_auth_bridge.py` et `test_discovery_claim_creates_termuser.py` font
encore `cache.clear()` : à reprendre.

---

### Panier multi-events (sessions 01-06, 2026-04-17)

**10.1 — `django-stdimage` bug au cleanup `.delete()` sur `Product`/`Event`.**
La lib `django-stdimage` a un `post_delete_callback` qui plante sur `img=None`
(courant en test quand on cree un Product sans image). Consequence : un
`product.delete()` au teardown de fixture leve une exception non bloquante.

Solution : ne PAS appeler `.delete()` sur `Product`/`Event` dans les tests pytest.
Compter sur le rollback transactionnel de `@pytest.mark.django_db`. Si le projet
n'a pas de rollback (DB dev partagee), envelopper le teardown dans `try/except`.

```python
# Dans la fixture user_acheteur
yield user
try:
    # cleanup cross-FK
    LigneArticle.objects.filter(...).delete()
    user.delete()
except Exception:
    pass  # stdimage ou FK PROTECT — rollback prend le relais
```

**10.2 — `django.test.RequestFactory` ne pose pas `request.user` par defaut.**
Les vues `PanierSession` testent `self.request.user.is_authenticated`. Sans user,
AttributeError. Il faut poser `AnonymousUser()` manuellement :

```python
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.middleware import SessionMiddleware
factory = RequestFactory()
request = factory.get('/')
middleware = SessionMiddleware(lambda r: None)
middleware.process_request(request)
request.session.save()
request.user = AnonymousUser()  # <-- OBLIGATOIRE
```

**10.3 — `RequestFactory` ne pose pas `request.data`, utilise par DRF.**
Si le validator fait `self.context.get('request').data`, le test plante.
Solution : utiliser `SimpleNamespace` qui permet de poser data librement :

```python
from types import SimpleNamespace
from django.http import QueryDict
qd = QueryDict('', mutable=True)
qd.update({'email': '...', 'event': str(event.uuid)})
request = SimpleNamespace(user=user, data=qd)
validator = ReservationValidator(data=qd, context={'request': request})
```

**10.4 — `Configuration.save()` declenche validation Stripe sur `stripe_accept_sepa`.**
En env test, le compte Stripe n'a pas SEPA → `ValidationError`. Pour bypasser
lors de tests :

```python
# ❌ ValidationError en test
config.stripe_accept_sepa = True
config.save()

# ✅ Bypasse le save() custom
Configuration.objects.filter(pk=config.pk).update(stripe_accept_sepa=True)
```

**10.5 — Les signaux Django `activate(lang)` sans `deactivate()` fuient le locale.**
`Reservation/Membership.save()` lance `activate(config.language)` (FR par defaut)
dans un signal. Si un test pytest attend un message `match="Invalid"` (EN), le
message est traduit en FR et le match echoue. Workaround : fixture autouse :

```python
@pytest.fixture(autouse=True)
def _reset_translation_after_test():
    from django.utils import translation
    yield
    translation.deactivate()
```

**10.6 — `RouterDefault` DRF avec `@action(detail=True, url_path='X')` genere `/<pk>/<X>/`, pas `/<X>/<pk>/`.**
Le plan papier utilisait `/panier/remove/<pk>/` mais l'URL reelle est `/panier/<pk>/remove/`.
Toujours verifier avec `manage.py show_urls | grep <basename>` avant d'ecrire les tests.

**10.7 — `Reservation.uuid_8()` n'existe pas (seuls `Commande`, `Paiement_stripe`, `LigneArticle` l'ont).**
Fallback : `str(reservation.uuid)[:8]` dans les logs.

**10.8 — La vraie page event vit dans `reunion/views/event/retrieve.html`.**
Elle inclut `reunion/views/event/partial/booking_form.html`. Le skin `faire_festival`
fait pareil via `{% include 'reunion/views/event/partial/booking_form.html' %}`. Pour
toute modif visible en prod, viser `booking_form.html`.
(Note : l'ancien skin `htmx/` a ete supprime — il etait entierement mort.)

**10.9 — DRF router `url_path='promo_code'` genere `/panier/promo_code/`, pas `/panier/promo-code/`.**
Le trailing slash et les underscores vs hyphens dependent de la chaine exacte
passee a `url_path`. Utiliser `show_urls` pour verifier.

**10.10 — Playwright Chromium n'est pas installe dans le container `lespass_django`.**
Les tests `tests/e2e/*.py` doivent etre lances depuis l'hote ou dans un container
dedie avec `playwright install chromium`. Tester la syntaxe via `--collect-only`
est possible dans le container.

### Session 31 — Recharge FED V2 (2026-04-20)

**11.1 — `PriceSold.get_id_price_stripe()` cree automatiquement un Stripe Connect account pour le tenant courant.**
Ce piege est **critique** pour tout flow de paiement qui doit utiliser le compte
Stripe central (root) et non un Connect account de lieu. La methode
`get_id_price_stripe()` passe `stripe_account=Configuration.get_solo().get_stripe_connect_account()`
au `stripe.Price.create()`, et `get_stripe_connect_account()` **cree un Connect
account si aucun n'existe** pour le tenant courant.

Consequence en prod : si on utilise `pricesold.get_id_price_stripe()` sans
explicitement `stripe_account=None` avant la `stripe.checkout.Session.create()`,
le Price Stripe est scoped sur un Connect account different du compte de
paiement → erreur Stripe "No such price" au moment du checkout.

Solution (utilisee par `PaiementStripe/refill_federation.py`) : utiliser
`price_data` inline dans les `line_items` au lieu d'un `price_id` pre-cree.

```python
# MAL : cree un Connect account pour federation_fed
line_items = [{
    "price": ligne.pricesold.get_id_price_stripe(),  # cree Connect
    "quantity": 1,
}]

# BIEN : price_data inline, pas de Connect cree
line_items = [{
    "price_data": {
        "currency": "eur",
        "unit_amount": ligne.amount,  # centimes int
        "product_data": {"name": ligne.pricesold.productsold.product.name},
    },
    "quantity": int(ligne.qty),
}]
```

Reference Stripe : https://stripe.com/docs/api/checkout/sessions/create#create_checkout_session-line_items-price_data

**11.2 — `Client.objects.exclude(schema_name__in=[...]).first()` peut tomber sur un tenant au schema non migre.**
Les tests qui cherchent un tenant "quelconque" pour simuler un comportement
V1/V2 doivent **cibler un tenant connu** (ex: `chantefrein` dans ce projet)
plutot que de prendre le premier venu. Sinon, un tenant de test laisse par
un autre run peut etre selectionne → `ProgrammingError: relation "BaseBillet_configuration" does not exist`
au premier appel a `Configuration.get_solo()` dans le `tenant_context()`.

```python
# MAL : peut tomber sur un tenant orphelin au schema partiel
tenant_legacy = Client.objects.exclude(
    schema_name__in=["public", "federation_fed", "lespass"]
).first()

# BIEN : tenant de fixture connu avec schema migre
try:
    tenant_legacy = Client.objects.get(schema_name="chantefrein")
except Client.DoesNotExist:
    pytest.skip("Tenant 'chantefrein' introuvable")
```

**11.3 — `Paiement_stripe.total()` retourne un `Decimal` (via `dround`), pas un `int` centimes.**
Pour comparer au `stripe.amount_total` (int centimes Stripe), conversion
explicite obligatoire :

```python
# MAL : comparaison Decimal vs int → faux positifs possibles
if stripe_amount_cents != paiement.total():  # Decimal '15.00' != 1500 ???
    return Response("tampering", status=400)

# BIEN : conversion explicite
stripe_amount_cents = payload["data"]["object"]["amount_total"]  # int
paiement_amount_cents = int(paiement.total() * 100)  # Decimal→int
if stripe_amount_cents != paiement_amount_cents:
    return Response("tampering", status=400)
```

Alternative propre (a ajouter dans une session ulterieure) : methode
`Paiement_stripe.total_cents() -> int` sur le modele.

**11.4 — Helper `peut_recharger_v2(user)` sans parametre `tenant_courant`.**
Le helper utilise `Configuration.get_solo()` qui lit `connection.tenant`.
Ajouter un parametre `tenant_courant` est tentant mais inutile et source de
confusion (l'appelant pourrait passer un tenant different de celui de la
requete). Garder la signature minimale : `peut_recharger_v2(user)`.

```python
def peut_recharger_v2(user):
    config = Configuration.get_solo()  # lit connection.tenant
    if not config.module_monnaie_locale:
        return False, "feature_desactivee"
    # ...
```

**11.5 — Creation de Wallet dans `tenant_context(federation_fed)` : piege a eviter.**
`AuthBillet.Wallet` est en SHARED_APPS (schema public). Le bloc
`with tenant_context(tenant_federation):` est **inutile** pour creer un Wallet.
Entrer dans ce context avant la creation du wallet est trompeur (donne
l'impression que le wallet est "dans" federation_fed, alors qu'il est
dans public avec `origin=federation_fed`). Creer les Wallets en dehors
du tenant_context, et n'entrer dans le context que pour les TENANT_APPS
(Paiement_stripe, LigneArticle, Product, Price).

**11.6 — `{% endcomment %}` dans le TEXTE d'un commentaire Django casse le parser.**
Django parse le premier `{% endcomment %}` rencontre pour fermer le bloc.
Si le TEXTE du commentaire contient la sequence litterale `{% endcomment %}`
(meme comme exemple), le bloc est ferme prematurement, et le vrai
`{% endcomment %}` final devient orphelin → `TemplateSyntaxError: Invalid
block tag on line X: 'endcomment'`.

```django
{# MAL — le commentaire contient la sequence fermante en exemple #}
{% comment %}
NB : multi-ligne via {% comment %} ... {% endcomment %}.
                                        ^^^^^^^^^^^^^^ ← ferme ici !
{% endcomment %}
                      ← devient orphelin → erreur
```

Solution : ne jamais ecrire la sequence `{% endcomment %}` (avec les `%`)
dans le texte d'un commentaire. Paraphraser ("balise de fin de commentaire")
ou utiliser `{# #}` single-line si le commentaire est court.

**Bonus — Daphne/ASGI + `cached.Loader` : les modifications de templates
ne sont PAS hot-reloaded.** Il faut relancer le daphne (Ctrl+C puis `rsp`)
pour qu'une modification de template soit prise en compte. Le StatReloader
watch les .py mais le cache de templates est en memoire.

**11.7 — Pattern "webhook + retour user" : meme fonction metier appelee
depuis les deux chemins, idempotente via `select_for_update`.**

C'est le pattern utilise par billetterie (Paiement_stripe.update_checkout_status)
et repris pour la recharge FED V2 (ApiBillet.views.traiter_paiement_cashless_refill).
Indispensable quand :
- L'user peut revenir sur la vue de retour AVANT que le webhook Stripe n'arrive
- On veut que le paiement soit traite dans les deux cas (user voit immediatement
  le resultat, pas un "Payment in progress please refresh")

Squelette de la fonction commune :

```python
def traiter_paiement_xxx(paiement, request):
    # 1. Early return sans lock : deja traite = no-op (cas idempotence triviale)
    if paiement.status == Paiement_stripe.PAID:
        return paiement

    # 2. Appel Stripe HORS verrou (peut prendre 1-3s)
    stripe_session = stripe.checkout.Session.retrieve(paiement.checkout_session_id_stripe)
    if stripe_session.payment_status != "paid":
        return paiement  # pas encore paye, on reessayera

    # 3. Section critique courte : lock + re-check + traitement
    with transaction.atomic():
        paiement_lock = Paiement_stripe.objects.select_for_update().get(uuid=paiement.uuid)
        if paiement_lock.status == Paiement_stripe.PAID:
            return paiement_lock  # traite par requete concurrente pendant qu'on attendait Stripe
        # ... traitement metier (RefillService, creation ticket, etc.)
        paiement_lock.status = Paiement_stripe.PAID
        paiement_lock.save(update_fields=['status'])
    return paiement_lock
```

**Pieges a eviter :**

- **Ne JAMAIS mettre l'appel Stripe DANS le `with transaction.atomic()`.**
  Le lock DB serait tenu pendant 1-3s (latence reseau Stripe), bloquant
  les autres requetes sur la meme ligne + consommant une connexion DB du
  pool. Appel Stripe HORS atomic, verrou HORS appel Stripe.

- **`select_for_update` row-level, pas table-level.** Un `SELECT FOR UPDATE
  WHERE uuid=X` verrouille SEULEMENT cette ligne. Les autres paiements
  (uuid=Y, uuid=Z) restent libres. 1000 users en parallele = 1000 locks sur
  1000 lignes differentes = zero contention. Pour verifier en prod : requete
  `SELECT locktype, relation, mode FROM pg_locks`.

- **Re-check du status APRES le lock.** Entre le early return prelim et le lock,
  une autre requete concurrente peut avoir traite le paiement. Il faut
  revalider `if paiement_lock.status == PAID: return` apres le SFU.

- **Tests : simuler le scenario "webhook puis retour user" avec 2 appels
  successifs.** Entre les 2, `refresh_from_db()` pour simuler un nouveau
  chargement depuis une nouvelle requete HTTP — sinon l'objet Python est
  stale (status=PENDING alors que DB a status=PAID) et l'early return prelim
  ne matche pas.

- **Tests mocks : `stripe.checkout.Session.retrieve` doit etre patch.**
  La fixture `mock_stripe` du projet le fait. Configurer avant chaque test :
  `mock_stripe.session.payment_status = "paid"` + `mock_stripe.session.amount_total = X`.

**11.8 — `HTTP_X_FORWARDED_FOR` contient une LISTE d'IPs derriere une chaine
de proxies, pas une seule.**

Stack typique : user → Traefik → Docker → Daphne. Chaque proxy ajoute
son IP au header, separees par `", "`. Exemple reel :
`request.META['HTTP_X_FORWARDED_FOR'] = "172.21.0.1, 172.21.0.2"`

Si on passe ca brut a un `GenericIPAddressField` Django :
```
ValueError: '172.21.0.1, 172.21.0.2' does not appear to be an IPv4 or IPv6 address
```

Solution : extraire la premiere IP (IP du client original selon la
convention X-Forwarded-For).

```python
# MAUVAIS : passe la liste brute
ip = request.META.get('HTTP_X_FORWARDED_FOR') or request.META.get('REMOTE_ADDR', '0.0.0.0')

# BON : parse la premiere IP
xff = request.META.get('HTTP_X_FORWARDED_FOR', '')
if xff:
    ip = xff.split(',')[0].strip()
else:
    ip = request.META.get('REMOTE_ADDR', '0.0.0.0')
```

**Securite :** ne jamais utiliser X-Forwarded-For pour de l'auth ou du
rate-limiting sans verifier le `REMOTE_ADDR` est bien un proxy de confiance.
Un client peut forger ce header. Pour l'audit simple (logger l'IP dans
Transaction), c'est OK.

**Test regression :** `tests/pytest/test_traiter_paiement_cashless_refill.py::test_traiter_xff_multi_ip_derriere_chaine_proxies`.

### Session 32 — Visualisation tirelire V2 (2026-04-20)

**11.9 — `Asset.delete()` / `Wallet.delete()` en cascade cross-schema :
besoin de `tenant_context` dans le cleanup de fixture.**

Quand un test cree un `fedow_core.Asset` ou `AuthBillet.Wallet` (SHARED_APPS)
et le supprime en fin de test, la cascade atteint des modeles en TENANT_APPS :
- `Asset.uuid` -> `BaseBillet.Product.asset` (cascade)
- `Wallet` -> `BaseBillet.LigneArticle.wallet` (cascade)

Sans `tenant_context(tenant)`, le `DELETE` emis par Django tente un
`UPDATE/DELETE` sur une table TENANT (ex: `BaseBillet_product`,
`BaseBillet_lignearticle`) qui n'existe PAS dans le schema `public`,
provoquant : `ProgrammingError: relation "BaseBillet_product" does not exist`.

```python
# MAL : cleanup sans tenant_context
@pytest.fixture
def asset_tlf(tenant_lespass):
    asset = Asset.objects.create(..., tenant_origin=tenant_lespass)
    yield asset
    asset.delete()  # ERREUR : cascade BaseBillet_product

# BON : cleanup dans tenant_context
@pytest.fixture
def asset_tlf(tenant_lespass):
    asset = Asset.objects.create(..., tenant_origin=tenant_lespass)
    yield asset
    with tenant_context(tenant_lespass):
        asset.delete()
```

Si plusieurs objets ont des cascades cross-schema (Asset + Wallet), tous
les `delete()` doivent etre dans le `tenant_context` du tenant qui possede
les tables TENANT referencees.

Rencontre dans la Session 32 (Task 3 fixture `asset_tlf_avec_federation` et
Task 5 test split FED+TIM).

### Session 33 — Visualisation historique transactions V2 (2026-04-20)

**11.10 — `CarteCashless.number` ET `tag_id` ont chacun une contrainte unique DB.**

Les fixtures qui creent une `CarteCashless` dans les tests doivent utiliser
des valeurs **uniques par run** (UUID hex) pour les DEUX champs, pas juste
le `tag_id`. `CarteCashless.number` est aussi `unique=True` et les fixtures
de test n'ont pas de teardown DB automatique (models en SHARED_APPS, donc
pas de rollback au niveau tests pytest).

```python
# MAL : number hardcode -> IntegrityError au 2e run du test
carte = CarteCashless.objects.create(
    tag_id=uuid.uuid4().hex[:8].upper(),
    number="ABCD1234",  # ERREUR : contrainte unique sur number aussi
)

# BON : number et tag_id uniques par run
number_unique = uuid.uuid4().hex[:8].upper()
carte = CarteCashless.objects.create(
    tag_id=uuid.uuid4().hex[:8].upper(),
    number=number_unique,
)
tx = Transaction.objects.create(..., card=carte)
structure = _structure_pour_transaction(tx, ...)
assert structure == f"Carte #{number_unique}"  # reference le number dynamique
```

Rencontre dans Task 2 Session 33 (`test_structure_pour_transaction_fusion_retourne_carte_number`).

**11.11 — Markers `#, fuzzy` dans les `.po` apres `makemessages` : Django ignore silencieusement la traduction.**

Apres un `django-admin makemessages`, Django essaye de proposer des traductions
pour les nouvelles entrees en se basant sur des entrees existantes similaires
(machine translation). Il colle un marker `#, fuzzy` au-dessus pour signaler
"je ne suis pas sur, a verifier". **Si on ne retire pas ce marker**, Django
ignore completement la traduction au runtime — le `msgstr` n'est pas utilise.

```
#: BaseBillet/templates/reunion/partials/account/transaction_history_v2.html:20
#, fuzzy
#| msgid "Last transaction"
msgid "No transaction yet."
msgstr "Derniere transaction"  # IGNORE par Django a cause du fuzzy

# BON : retirer la ligne "#, fuzzy" + corriger msgstr
msgid "No transaction yet."
msgstr "Aucune transaction pour l'instant."  # OK, utilise au runtime
```

En Session 33, **3 markers fuzzy** avaient propose des traductions erronees :
- `"No transaction yet."` → `"Derniere transaction"` (aurait affiche "Derniere transaction" en FR au lieu du message vide)
- `"Pagination historique transactions"` → `"Afficher les dernieres transactions"`
- `"Page %(current)s / %(total)s"` → avec mauvais placeholder python-format

**Toujours relire les .po apres makemessages et retirer tous les `#, fuzzy`
sur les entrees qu'on a ajoutees.** Les autres fuzzy (sur strings tierces)
peuvent etre laisses si non dans le scope.

Autre piege lie : Django convertit les variables `{% blocktranslate %}` en
format `%(nom)s` dans le `.po`. `{{ current }}` → `%(current)s`. Ne pas se
tromper en copiant la chaine depuis le template.

**11.12 — `floatformat:2` affiche `,` ou `.` selon la locale active + `USE_L10N`.**

Le filtre Django `|floatformat:2` produit un separateur decimal :
- `.` si `USE_L10N=False` ou pas de locale active
- `,` si `USE_L10N=True` ET locale FR active

En test pytest (sans client HTTP ni middleware), aucune locale n'est activee,
donc `|floatformat:2` produit `10.00`. Au runtime browser avec middleware
locale `fr`, on obtient `10,00`.

**Les tests qui assertent le format du montant dans le HTML doivent utiliser
`10.00` (point), pas `10,00` (virgule) :**

```python
# test_transactions_table_v2_tri_chronologique_desc
pos_10_00 = html.find("10.00")  # point, pas virgule
assert pos_10_00 < pos_10_01 < pos_10_02
```

Si on veut tester le format user-facing (virgule), il faut un vrai client HTTP
(`django.test.Client`) avec `LANGUAGE_CODE=fr` explicite, pas juste
`RequestFactory`.

Rencontre en Task 6 Session 33 : l'implementeur a du adapter les assertions
de `"10,00"` a `"10.00"` car `RequestFactory` bypasse la locale middleware.

---

### Session 34 — Scan QR carte V2 (2026-04-21)

**12.1 — `select_for_update()` + `select_related()` : incompatible sur FK nullable.**

PostgreSQL refuse `FOR UPDATE` sur le cote nullable d'un OUTER JOIN. Les FK
nullable (`CarteCashless.user`, `CarteCashless.wallet_ephemere`) generent un
OUTER JOIN quand utilisees avec `select_related`, ce qui plante :

```
django.db.utils.NotSupportedError: FOR UPDATE cannot be applied to the
nullable side of an outer join
```

**MAL** (plante au runtime) :
```python
carte = CarteCashless.objects.select_for_update().select_related(
    "detail__origine", "user", "wallet_ephemere",
).get(uuid=qrcode_uuid)
```

**BON** (select_related retire, FK chargees paresseusement apres lock) :
```python
carte = CarteCashless.objects.select_for_update().get(uuid=qrcode_uuid)
# carte.user, carte.wallet_ephemere se chargent a la demande
```

Rencontre en Task 3 Session 34 : `CarteService.lier_a_user` avait
`select_related("detail__origine", "user", "wallet_ephemere")`. Le test
`test_lier_carte_avec_tokens_cree_transaction_fusion` a fait planter avec
NotSupportedError.

---

**12.2 — `User.objects.create_user()` lit `connection.tenant` en fixture.**

`TibilletManager._create_user` pose `user.client_source = connection.tenant`.
Si on appelle depuis un `schema_context('lespass')` (FakeTenant), ca crashe :
```
ValueError: Cannot assign FakeTenant: Must be a Customers.Client instance
```

**MAL** :
```python
@pytest.fixture
def user_tout_neuf(db):
    return User.objects.create_user(email="u@t.local", password="p")
    # plante si connection.tenant est FakeTenant
```

**BON** — wrap en `tenant_context(tenant_reel)` :
```python
@pytest.fixture
def user_tout_neuf(db, tenant_origine):
    with tenant_context(tenant_origine):
        return User.objects.create_user(email="u@t.local", password="p")
```

Pattern standard dans le projet (cf. `test_billetterie_pos.py`).

---

**12.3 — Teardown manuel de fixture inutile avec `db` fixture.**

La fixture pytest-django `db` utilise `transaction.atomic` + rollback
automatique a la fin de chaque test. Toutes les ecritures (CarteCashless,
Wallet, Token, Transaction, Detail) sont annulees. Le teardown manuel est :
1. Redondant (deja annule par le rollback)
2. Fragile (FK PROTECT peut raise, cascade imprevisible)

**MAL** — teardown manuel fragile :
```python
@pytest.fixture
def detail_cartes(db, tenant_origine):
    ...
    yield detail
    Transaction.objects.filter(card=carte).delete()  # peut raise PROTECT
    carte.delete()
    Detail.objects.filter(...).delete()
```

**BON** — se reposer sur le rollback `db` :
```python
@pytest.fixture
def detail_cartes(db, tenant_origine):
    with tenant_context(tenant_origine):
        detail, _ = Detail.objects.get_or_create(...)
        yield detail
        # Pas de teardown : `db` rollback tout
```

Exception : tests qui utilisent `@pytest.mark.django_db(transaction=True)`
n'ont pas de rollback → teardown manuel necessaire. Mais c'est rare.

---

**12.4 — E2E Playwright + `.delete()` queryset peut vider la DB.**

Les tests E2E ne beneficient PAS du rollback (ils passent par un vrai serveur
Django via Traefik, processus separe). Les teardowns doivent etre ultra-cibles.
Un `TibilletUser.objects.filter(email__startswith='e2e-').delete()` peut
cascader de facon imprevue et vider des tables partagees (FK CASCADE sur
Wallet, Reservation, Membership...).

**Regles E2E sur DB reelle** :
1. Pas de `.filter(X__startswith=...).delete()` sur des modeles riches en FK
   (TibilletUser, Wallet). Utiliser match exact (`email="e2e-test@..."`).
2. Pas de queryset `.delete()` — iterer et supprimer un par un avec try/except.
3. **Ou mieux : pas de teardown du tout**. Setup idempotent via
   `get_or_create` + reset explicite des champs mutables (`user=None`,
   `wallet_ephemere=None`). La DB dev est legerement polluee mais personne
   ne risque de perdre de donnees.

Incident en Session 34 : un teardown E2E a vide `Configuration` via cascade
apres un `test_users.delete()`. Le mainteneur a du restart la DB. Fix
applique : Task 8 (E2E) reportee, 19 scenarios documentes dans
`TECH DOC/Laboutik sessions/Session 34 - Scan QR carte V2/TESTS_E2E_A_FAIRE.md`
avec la regle "zero teardown agressif".

---

**12.5 — `Customers.Client` orphelin bloque FastTenantTestCase.**

Si on `DROP SCHEMA test_X CASCADE` manuellement (debug, cleanup), le
`Customers.Client` correspondant reste en DB. Au run suivant,
`FastTenantTestCase.setUpClass` echoue avec :
```
django.db.utils.IntegrityError: duplicate key value violates unique
constraint "Customers_client_schema_name_key"
DETAIL:  Key (schema_name)=(test_X) already exists.
```

Et tenter de nettoyer via Django shell (`Client.objects.filter(schema_name='test_X').delete()`)
plante avec :
```
ProgrammingError: relation "BaseBillet_configuration_federated_with" does not exist
```
…parce que la cascade tenant essaie d'acceder a des tables dans le schema dropped.

**Fix** : SQL direct sur public pour casser la dependance.
```sql
DELETE FROM "Customers_domain"
  WHERE tenant_id IN (SELECT uuid FROM "Customers_client" WHERE schema_name LIKE 'test_X%');
DELETE FROM "Customers_client" WHERE schema_name LIKE 'test_X%';
```

Apres, FastTenantTestCase recree proprement le schema avec toutes les migrations.

Decouvert Session 37 (bug 8 stock vrac) en debuguant un schema test partiellement migre.

---

**12.5.bis — « Chaque fichier passe seul, la suite complete rend ~90 ERROR. »
Deux causes distinctes, et un effet de bord qui cache les deux.**

Symptome : `pytest tests/pytest/` rend des dizaines d'`ERROR` sur les
`FastTenantTestCase`, alors que **chaque fichier passe quand on le lance seul** :
```
django.db.utils.ProgrammingError:
column BaseBillet_configuration.module_billetterie does not exist
Exception: Can't create tenant outside the public schema. Current schema is lespass.
```

Contexte indispensable : `tests/pytest/conftest.py` **neutralise `django_db_setup`** —
il n'y a **pas de base de test**. Les tests tournent sur la base de **dev**, et les
`FastTenantTestCase` y creent leurs schemas `test_*`.

---

**CAUSE A — la connexion reste « collee » sur un tenant.**

django-tenants pose `connection.set_tenant(...)` sans jamais le decoller. Deux colleurs :
le middleware (des qu'un test tape le client de test Django sur
`lespass.tibillet.localhost`) et les `setUp()` des `FastTenantTestCase`.

Le seul decolleur, `FastTenantTestCase.tearDownClass()`, n'agit qu'en **fin de classe** :
il ne rattrape pas un test-fonction qui vient de coller `lespass` juste avant la classe
suivante. C'est ce trou qui fait tomber le `setUpClass` suivant.

Or `FastTenantTestCase.setUpClass` doit **creer** son tenant quand le schema n'existe
pas encore, et `TenantMixin.save()` l'interdit hors du schema public → `Exception:
Can't create tenant outside the public schema`. Le premier test qui colle `lespass` fait
donc tomber tous les `FastTenantTestCase` dont le schema manque.

*Fix applique* : fixture autouse **class-scoped** dans le conftest, qui remet `public`
**en setup**, et **uniquement pour les classes `FastTenantTestCase`**.
- **Pas en teardown de test** : les finalizers des fixtures de portee superieure
  (class/module/session) s'executent APRES, et tomberaient sur `public` en nettoyant des
  objets tenant (`relation "BaseBillet_ticket" does not exist`).
- **Pas pour les classes ordinaires** : elles ne reposent aucun tenant ; leur imposer
  `public` casse le nettoyage de leurs fixtures.

---

**CAUSE B — un tri de collecte qui coupe les classes en deux.**

Le `pytest_collection_modifyitems` rangeait **chaque test du projet** selon une
sous-chaine de son NOM, pour ordonner le flow API v2 Event :
```python
if "list" in name: return (1, path)   # <-- le coupable
```
Le mot **francais « liste » contient la sous-chaine anglaise « list »**. Le test
`test_retourne_liste_vide_si_stock_reste_positif` partait donc au rang 1, loin de son
frere `test_retourne_tuple_...` reste au rang 10 → leur classe commune se retrouvait
**coupee en deux blocs non contigus**, et `setUpClass`/`tearDownClass` etaient rejoues au
milieu. (Meme piege potentiel avec `create`, `link`, `retrieve` caches dans des mots FR.)

*Fix applique* : on ne reordonne QUE des **fichiers entiers**, jamais des tests isoles —
whitelist `ORDRE_DU_FLOW_API_V2_EVENT`, cle `(rang_du_fichier, chemin_du_fichier)`. Tous
les tests d'un fichier partagent la meme cle et le tri Python est **stable** : l'ordre de
collecte est preserve, aucune classe ne peut plus etre fragmentee.

**Regle : ne JAMAIS trier des tests par sous-chaine de leur NOM.** Un projet FALC ecrit
ses tests en francais ; les mots-cles anglais se cachent dans les mots francais.

*Detection* (doit renvoyer « AUCUN ») :
```bash
docker exec lespass_django poetry run pytest tests/pytest/ --collect-only -q \
  | grep "::" | sed 's/::[^:]*$//' | awk '
  { if ($0 != prev) { blocs[$0]++; prev=$0 } }
  END { n=0; for (c in blocs) if (blocs[c] > 1) { print blocs[c] " blocs -> " c; n++ }
        if (n==0) print "AUCUN" }'
```

---

**CE QUI CACHE LES DEUX (et fait perdre des heures).**

`FastTenantTestCase.tearDownClass()` fait **uniquement** `connection.set_schema_to_public()`
— **il ne supprime RIEN** (verifie dans la source, django-tenants 3.10.1). C'est
`TenantTestCase` (la variante non-Fast, **inutilisee** ici) qui droppe le schema.
Et `setUpClass` **reutilise** un schema existant sans **jamais** rejouer les migrations.

Trois consequences :

1. **Un fichier lance seul cree son schema, qui PERSISTE** en base de dev. Au run
   suivant, il n'y a plus rien a creer : le fichier passe **meme si le bug est toujours
   la**. Ne JAMAIS conclure « c'est repare » sur un run qui a beneficie de schemas
   pre-existants. Reproduire a froid (voir purge ci-dessous).
2. **Chaque nouvelle migration perime silencieusement tous les schemas `test_*`
   existants** : ils ne sont jamais re-migres → `column ... does not exist`. Purger les
   schemas `test_*` apres toute migration qui touche une TENANT_APP.
3. Un `docker compose down -v` efface ces schemas et fait donc **reapparaitre** des
   erreurs qu'on croyait corrigees.

**Purge des schemas de test** (etat a froid). Le `DELETE` ORM echoue (cascade tenant, cf.
12.5) et le `DELETE` SQL bute sur les FK modernes (`seo_seocache`, `fedow_*`,
`discovery_pairingdevice`...). Il faut vider les tables referencantes AVANT :
```python
# docker exec lespass_django poetry run python /DjangoFiles/manage.py shell
from django.db import connection
connection.set_schema_to_public()
FILTRE = r'test\_%'          # filet de securite : uniquement les schemas test_*
with connection.cursor() as c:
    c.execute('select uuid, schema_name from "Customers_client" where schema_name like %s', [FILTRE])
    tenants = c.fetchall()
    c.execute('''select distinct tc.table_name, kcu.column_name
        from information_schema.table_constraints tc
        join information_schema.key_column_usage kcu on tc.constraint_name = kcu.constraint_name
        join information_schema.constraint_column_usage ccu on tc.constraint_name = ccu.constraint_name
        where tc.constraint_type='FOREIGN KEY' and ccu.table_name='Customers_client'
          and tc.table_schema='public' ''')
    for table, colonne in c.fetchall():
        c.execute(f'DELETE FROM "{table}" WHERE "{colonne}" IN '
                  f'(SELECT uuid FROM "Customers_client" WHERE schema_name LIKE %s)', [FILTRE])
    c.execute('DELETE FROM "Customers_client" WHERE schema_name LIKE %s', [FILTRE])
    for _uuid, nom in tenants:
        c.execute(f'DROP SCHEMA IF EXISTS "{nom}" CASCADE')
```

Decouvert 2026-07-12 en debuguant l'issue #446 (controlvanne) : on cherchait si un fix
d'admin avait casse la suite. Il ne l'avait pas cassee — les deux pieges preexistaient.
Relecture par un agent Fable, qui a corrige un diagnostic initial faux (« tearDownClass
droppe le schema » : non, il ne droppe rien).

---

**12.6 — `except Exception: pass` qui mange une exception metier.**

Pattern dangereux dans `_creer_lignes_articles` (Session 37, bug 8 Antoine) :
```python
try:
    stock = produit.stock_inventaire
    StockService.decrementer_pour_vente(...)  # peut lever StockInsuffisant
    # ... 50 lignes de logique metier
except Exception:
    # "Pas de stock géré pour ce produit"
    pass
```

L'intention etait d'attraper `Stock.DoesNotExist` (produit sans stock).
Mais `Exception` avale aussi toutes les autres exceptions, y compris
les exceptions metier importantes. Resultat : le flag
`autoriser_vente_hors_stock=False` etait silencieusement contourne,
et des "ventes fantomes" etaient creees en DB (stock non decremente).

**Regle** : `except` doit toujours cibler la classe d'exception attendue.
Pour un acces FK reverse OneToOne, c'est `Model.DoesNotExist`.
Si plusieurs classes attendues, les lister explicitement, pas `Exception`.

```python
# BON
try:
    stock = produit.stock_inventaire
except Stock.DoesNotExist:
    stock = None

# MAUVAIS
try:
    stock = produit.stock_inventaire
except Exception:
    stock = None
```

Fix Session 37 : remplacement par `except Stock.DoesNotExist`, plus
deux fonctions amont `_valider_stock_panier()` et `_formater_erreurs_stock()`
pour bloquer en amont avec un partial 400 ou afficher une alerte sur
l'ecran de validation.

---

**12.7 — htmx 2.0 ignore les reponses 4xx/5xx par defaut.**

Le serveur peut renvoyer un partial d'erreur (`hx_messages.html`) avec
status 400 / 422, mais htmx 2.0.6 a cette config par defaut :
```js
responseHandling: [
    { code: "[23]..", swap: true },
    { code: "[45]..", swap: false, error: true }
]
```

Resultat : aucun swap, l'utilisateur voit "rien ne se passe" + une erreur
dans la console nav. C'est le piege qui a fait ressembler le bug 1 (sortie
de caisse 0€ → 400 silencieux) a un "404" pour Antoine.

**Fix global** : ajouter dans la base laboutik (`base.html`) :
```js
document.addEventListener('htmx:beforeSwap', function (event) {
    const status = event.detail.xhr.status
    if (status === 400 || status === 422) {
        event.detail.shouldSwap = true
        event.detail.isError = false
    }
})
```

Vaut pour tout partial d'erreur du POS (sortie de caisse, validation amont
stock, etc.). Ne pas inventer un nouveau pattern par vue — utiliser ce
listener global.

Decouvert Session 37, bug 1 + bug 8 Antoine.

---

**12.8 — Broadcast WebSocket OOB swap qui ne trouve pas sa cible.**

Apres une vente, `transaction.on_commit()` lance `broadcast_stock_update()`
qui envoie un partial avec `<div hx-swap-oob="outerHTML" id="stock-badge-{uuid}">`
a toutes les caisses du tenant via WebSocket.

Si l'utilisateur a un overlay tarif/numpad encore ouvert au moment du
paiement, `#products.innerHTML` a ete remplace par l'overlay (cf. tarif.js)
et les `#stock-badge-{uuid}` n'existent plus dans le DOM. htmx leve
`htmx:oobErrorNoTarget` dans la console.

**Fix** : appeler `tarifClose()` au debut de `additionDisplayPaymentTypes()`
(addition.js), pour fermer l'overlay avant le submit. Les badges sont
restaures avant l'arrivee du broadcast WS.

Plus largement : tout WebSocket OOB swap doit s'assurer que les cibles
existent dans le DOM courant. Si elles peuvent etre absentes (overlay,
modal), prevoir un guard cote front (fermeture forcee) ou cote serveur
(skip OOB si non pertinent).

Decouvert Session 37, lie au bug 8.

---

### Widget carte adresse + leaflet-geosearch (onboard wizard, mai 2026)

Pieges decouverts en integrant le widget reutilisable
`templates/widgets/widget_carte_adresse.html` dans la step 2 "Votre lieu"
du wizard d'onboard. La lib leaflet-geosearch (v4.4.0) est puissante mais
piegeuse a integrer dans un formulaire — quatre bugs UX/securite consecutifs.

**P.WIDGET.1 — `<form>` HTML5 imbrique : boucle infinie au submit.**

leaflet-geosearch en `style: "bar"` cree son propre `<form>` autour de
l'input de recherche. Si le widget est inclus dans un `<form>` parent
(cas wizard onboard), HTML5 INTERDIT l'imbrication des forms.
Les navigateurs gerent l'ambiguite differemment :
- Chromium : ferme le form externe prematurement au tag `<form>` interne.
- Firefox : ignore le form interne, l'input se retrouve dans le form externe.

Consequence : `champ_recherche.closest("form")` depuis l'input search
remonte au form ONBOARD au lieu du form leaflet-geosearch interne. Si on
appelle `form.requestSubmit()` dessus pour declencher la recherche
(pattern naturel), on soumet en realite le wizard onboard avec lat/lng
vides → 422 → HTMX swap re-rend la page → init du widget → re-submit →
**boucle infinie**.

**Fix** : ne JAMAIS appeler `requestSubmit()` sur le form interne. A la
place, fetch direct vers Nominatim (`/search?q=...&addressdetails=1`) et
appeler les handlers de placement de marqueur en interne.
Pour intercepter la touche Entree, `preventDefault()` + `stopPropagation()`
sur le keydown — sans ca, le browser cherche le form ancetre et soumet
le wizard.

Pour les boutons injectes dans le form leaflet : TOUJOURS `type="button"`.
Un `<button>` sans `type` est `type="submit"` par defaut → soumet le form
ancetre (le wizard).

**P.WIDGET.2 — Double instance `.leaflet-control-geosearch` qui decale le zoom.**

La lib cree DEUX nodes `.leaflet-control-geosearch` meme en mode "bar" :
1. Un placeholder vide `.pending` ajoute dans `.leaflet-top.leaflet-left`
   (meme conteneur que le zoom Leaflet par defaut). Invisible mais OCCUPE
   l'espace → pousse le zoom vers le bas.
2. La vraie search bar (avec form + input) ajoutee directement a
   `.leaflet-control-container`.

Sans intervention, le zoom est cache derriere le placeholder vide.

**Fix** :
1. CSS : `.leaflet-control-geosearch.pending { display: none !important; }`
2. JS : deplacer le zoom en topright pour ne pas dependre du fix CSS —
   `map.zoomControl.setPosition("topright")` apres creation de la map.

**P.WIDGET.3 — Bouton reset (`×`) en `position: absolute` qui chevauche tout.**

leaflet-geosearch ajoute un bouton `.reset` (croix pour vider l'input)
positionne en `position: absolute` au coin droit du form. Si on injecte
un bouton submit a droite (notre cas : icone loupe), la croix vient se
superposer dessus des que l'input est focus + non-vide.

**Fix** : cacher totalement la croix via CSS
`.leaflet-control-geosearch .reset { display: none !important; }`.
L'utilisateur peut vider l'input avec Ctrl+A + Delete (raccourcis natifs).

**P.WIDGET.4 — `autoComplete: true` par defaut viole la politique Nominatim.**

`GeoSearchControl({ autoComplete: true })` (defaut leaflet-geosearch v4)
declenche une requete Nominatim a CHAQUE frappe utilisateur, apres 250ms
de debounce. La politique d'usage Nominatim INTERDIT explicitement
l'autocomplete client-side
(https://operations.osmfoundation.org/policies/nominatim/ : "Auto-complete
search ... must not implement such a service on the client side using
the API"). Risque : bannissement de l'IP du serveur ou de l'utilisateur.

**Fix** : `autoComplete: false` dans la config GeoSearchControl. La
recherche se declenche uniquement au submit explicite (Entree ou clic
sur le bouton search).

Decouverts session widget onboard, 2026-05-16. Cf. `static/widgets/widget_carte_adresse.js`
+ `static/widgets/widget_carte_adresse.css`.

**P.WIDGET.5 — `map.removeLayer(couche)` dans le handler `load` de cette couche → `TypeError`.**

Dans Leaflet 1.9.4, `GridLayer._tileReady` fait `this.fire("load")` puis lit
IMMEDIATEMENT `this._map._fadeAnimated`. Si un handler `load` a retire la couche
(`removeLayer` met `this._map = null`), on obtient un `TypeError` non capture.
Cas reel : le repli MapTiler → OSM HOT, qui veut changer de fond a la fin du premier
affichage. Retirer la couche dans `tileerror` ne pose pas de probleme (l'evenement est
emis en tete de `_tileReady`).

Autres faits utiles : une tuile en erreur est aussi marquee `loaded`, donc `load` part
meme si TOUTES les tuiles ont echoue. Et `loading` n'est emis qu'au debut d'un lot :
apres le premier ecran, un petit deplacement peut former un lot d'UNE seule tuile.

**Fix** : lever le flag de bascule tout de suite, puis differer le swap :
`setTimeout(function () { map.removeLayer(couche); nouvelle.addTo(map); }, 0)`.
Verification : Playwright avec `page.on("pageerror")`. Une assertion « une seule
couche dans le DOM » passe meme quand le `TypeError` est leve.

Decouvert 2026-09-26 (relecture Fable de la spec `WIDGET_GEO/04`).

---

### Onboarding wizard + cron pool (session 2026-05-17)

**P.ONBOARD.1 — `DecimalField` pour coordonnees GPS : max_digits - decimal_places >= 3.**

`PostalAddress.latitude/longitude` etaient `DecimalField(max_digits=18, decimal_places=16)`.
Le calcul `18 - 16 = 2` donne deux chiffres avant la virgule, donc maximum
absolu `99.999...` → **toute longitude hors [-99, +99] crashe** avec
`NumericValueOutOfRange: numeric field overflow` (Pekin 116°, Tokyo 139°,
New York -74°, ...). Symptome remonte par Sentry en prod sur un tenant
chinois.

**Fix** : `DecimalField(max_digits=9, decimal_places=6)` (precision ~11 cm,
range +/-999.999999, standard schema.org). Migration `BaseBillet/0207_fix_postaladdress_latlng_precision.py`
(2 AlterField, no-data-migration, troncature precision uniquement).

**Regle** : pour des coordonnees GPS, vérifier `max_digits - decimal_places >= 3`
(latitude max 90, longitude max 180, donc 3 chiffres avant la virgule).

**P.ONBOARD.2 — Polling HTMX double-couche : parent + child trigger.**

Pattern bugue dans `onboard/templates/onboard/steps/06_launch.html` :
```html
<!-- BUG : double polling -->
<div id="status" hx-get="..." hx-trigger="load, every 2s" hx-swap="innerHTML">
    {% include "partials/status_progress.html" %}  <!-- contient aussi hx-trigger="every 2s" -->
</div>
```

`hx-swap="innerHTML"` remplace le contenu mais **PAS les attributs** du
parent. Quand le partial enfant est swap vers `status_error.html` (sans
`hx-trigger`), le polling **continue indefiniment** parce que les
attributs `hx-trigger="every 2s"` du parent restent intacts.

**Symptome** : utilisateur voit l'erreur s'afficher, mais le serveur recoit
`GET /onboard/launch/status/` toutes les 2s pendant des heures (jusqu'a
fermeture de l'onglet).

**Fix** : retirer `hx-get/hx-trigger/hx-swap` du parent, laisser le partial
enfant porter son propre polling. Quand on swap vers un partial sans
`hx-trigger`, le polling stop naturellement.

**Regle** : un `<div>` avec `hx-swap="innerHTML"` est un CONTAINER passif.
Le polling doit etre porte par le CONTENU enfant (qui est swap, donc qui
peut etre remplace par un contenu sans trigger pour arreter).

**P.ONBOARD.3 — `login()` peut perdre les clefs de session custom.**

Django `login()` appelle `request.session.cycle_key()` (anonyme → authentifie)
ou `request.session.flush()` (changement d'user). En theorie cycle_key()
preserve les donnees. **En pratique** observe avec
`SESSION_SAVE_EVERY_REQUEST=True` : la clef `onboard_wc_uuid` ecrite avant
le login() peut etre perdue apres.

**Symptome** : POST verify OK → `login(request, user)` → `redirect("onboard-venue")`
→ `_get_or_none_wc()` retourne None → redirect identity → user revoit son
formulaire 1 avec email pre-rempli mais prenom/nom vides (un user fraichement
cree n'a pas first_name/last_name).

**Fix defensif** : reecrire la clef custom dans la session APRES `login()` :
```python
login(request, user, backend="...")
request.session["onboard_wc_uuid"] = str(wc.uuid)  # no-op si survecu, restaure sinon
request.session.modified = True
```

**Regle** : si une vue depend d'une clef session custom et appelle `login()`
dans la meme requete, **toujours re-ecrire la clef apres le login**.

**P.ONBOARD.4 — `wc.create_tenant()` ne transfere PAS automatiquement les champs metier wizard.**

La chaine `BaseBillet/validators.py::TenantCreateValidator.create_tenant()`
date du flow legacy `/tenant/new/` (supprime 2026-05-16) qui n'avait que :
email, nom, dns_choice. Les champs ajoutes par le wizard onboard
(`long_description`, `logo`, `street_address`, etc., `first_name`,
`last_name`) **ne sont PAS transferes** vers le tenant nouvellement cree.

**Solution** : faire le transfert APRES `wc.create_tenant()` dans
`onboard/tasks.py::create_tenant_from_draft`, **chaque bloc protege par
try/except sans re-raise** (cf. piege #23 : autoretry Celery + idempotence).

Champs a transferer manuellement :
- `wc.street_address/postal_code/...` → `PostalAddress` (bloc "3bis")
- `wc.long_description` → `Configuration.long_description` (bloc "3ter")
- `wc.logo` → `Configuration.img` via `default_storage.open()` + `config.img.save(...)`
- `wc.first_name/last_name` → `TibilletUser.first_name/last_name` (dans `_finalize_otp_success`, defensif : ne pas ecraser un user existant)

**P.ONBOARD.5 — gettext dans tasks Celery sans `LocaleMiddleware`.**

Les workers Celery ne passent pas par `LocaleMiddleware` (pas de request).
Du coup, `gettext` (`_()`) tombe sur `settings.LANGUAGE_CODE` (typiquement
`'en'` dans ce projet) au lieu de la locale UI choisie par le user.

**Symptome** : sujet mail OTP `"%(code)s – your TiBillet verification code"`
en anglais alors que l'utilisateur a navigue tout le wizard en francais.

**Solution structurelle** :
1. Snapshot de la langue UI dans le modele :
   ```python
   # views.py POST identity
   from django.utils.translation import get_language
   wc.language = get_language() or "fr"
   ```
2. Activation dans la task Celery :
   ```python
   # tasks.py
   from django.utils import translation
   with translation.override(wc.language or "fr"):
       subject = _("Your TiBillet space is ready!")
       text_body = render_to_string("emails/...", context)
       mail.send()
   ```

**Regle** : toute task Celery qui rend du texte traduit doit **activer
explicitement la locale** via `translation.override()`. Sinon fallback
silencieux sur `settings.LANGUAGE_CODE`.

**P.ONBOARD.6 — `cron_morning` : `raise` global laisse le pool WAITING_CONFIG dans un etat hybride.**

`Administration/management/commands/cron_morning.py::run_waiting_migrations`
itere sur les nouveaux schemas crees et lance `migrate_schemas --schema <X>`
en subprocess. Si UN seul subprocess echoue, `raise e` global stoppe la
boucle → **les schemas suivants restent vides** (0 tables, CREATE SCHEMA OK
mais migrate jamais applique).

**Symptome** : pool de 20 slots WAITING_CONFIG dont 4 a `0 tables`. Quand
`wc.create_tenant()` consomme un de ces slots, ca plante avec
`relation "BaseBillet_configuration" does not exist`.

**Diagnostic** :
```python
from django.db import connection
from Customers.models import Client
for tenant in Client.objects.filter(categorie='W'):
    with connection.cursor() as c:
        c.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema=%s", [tenant.schema_name])
        print(tenant.schema_name, c.fetchone()[0], 'tables')
```

**Fix propose** (a appliquer) : remplacer le `raise e` global par un
`try/except` par schema + accumulateur :
```python
schemas_failed = []
for schema_name in new_schema_names:
    try:
        subprocess.run(..., check=True)
    except subprocess.CalledProcessError as e:
        logger.error("Migration failed for schema %s: %s", schema_name, e)
        schemas_failed.append(schema_name)
        # On continue avec les autres
if schemas_failed:
    logger.error("cron_morning: %d schemas failed: %s", len(schemas_failed), schemas_failed)
```

**Fix immediat** : drop des slots vides + recreer via `create_empty_tenant --count N`.

**P.ONBOARD.7 — Migration fantome : `.pyc` ou `django_migrations` orphelins apres switch de branche.**

`django-tenants` stocke `django_migrations` **par schema** (pas seulement
sur public). Si une migration a ete appliquee sur la branche A (ex:
`main-compta` avec `0207_configuration_rapport_emails_and_more`) puis qu'on
checkout sur la branche B (`main` qui n'a pas ce fichier `.py`), la base
locale garde :
- La colonne `rapport_emails NOT NULL` dans chaque schema
- L'entree dans `django_migrations` de chaque schema

**Symptome** : `IntegrityError: null value in column "rapport_emails"` au
prochain `Configuration.get_solo()`. Le code Python n'inclut pas le champ
dans l'INSERT (puisqu'il n'existe pas dans le modele de la branche B), donc
PostgreSQL refuse.

**Diagnostic** :
```python
# Verifier les migrations BD vs sources
with connection.cursor() as c:
    c.execute("SELECT name FROM django_migrations WHERE app='BaseBillet' AND name LIKE '%rapport%'")
    print(c.fetchall())
# Verifier la colonne
c.execute("SELECT column_name FROM information_schema.columns WHERE table_name='BaseBillet_configuration' AND column_name LIKE 'rapport%'")
```

**Fix** : rollback manuel cote BD (DROP COLUMN + DELETE FROM django_migrations
sur chaque schema tenant). PAS de fichier `.py` a recreer cote code (puisque
la branche B ne veut PAS ce champ).

**Piege bonus** : les `__pycache__/*.pyc` de la branche A peuvent rester sur
le disque local apres checkout B. Ils ne sont pas executes par Django
(qui se fie aux `.py`), mais peuvent semer la confusion en grep.
`find . -name "__pycache__" -exec rm -rf {} +` au besoin.

Decouverts session onboard hotfix prod, 2026-05-17. Cf. `TECH_DOC/SESSIONS/ONBOARD/03-session-recap.md`
section 10 pour le contexte complet.

---

### Session baseline tests verts + fixes proxys (2026-06-11)

**Signaux muets sur les proxy models — `sender=Product` ne couvre PAS les proxys.**
Django emet les signaux de modele avec la classe EXACTE utilisee au `save()` :
sauver via `TicketProduct` (proxy) n'emet PAS les signaux connectes a
`sender=Product`. Symptome observe : tarif gratuit FREERES non auto-cree via
l'admin proxy billetterie, notification LaBoutik (`trigger_product_update`)
muette, asset Fedow jamais archive. Fix : liste `PROXYS_PRODUCT`
(BaseBillet/models.py) + boucles `connect()` (models.py et signals.py).
Garde-fou : `tests/pytest/test_signaux_proxys_product.py` scanne
`Product.__subclasses__()` et echoue si un nouveau proxy n'est pas connecte.

**Tenants `waiting_config` (categorie W) sans Domain : `.exclude(public).first()` finit par les ramasser.**
Les tests E2E d'onboarding creent des tenants W (schema_name hexadecimal,
AUCUN domaine) qui s'accumulent dans la DB de dev. Des qu'un schema commence
par un chiffre, il passe premier dans l'ordre alphabetique → tout fixture en
`Client.objects.exclude(schema_name="public").first()` recupere un tenant
sans `get_primary_domain()` → `AttributeError: 'NoneType' ... 'domain'` au
setup, voire dans `Event.save()` (full_url). TOUJOURS cibler explicitement :
`Client.objects.get(schema_name="lespass")`. Corrige dans
test_comptabilite_exports.py et test_event_is_proposal_field.py.

**Chromium `--host-resolver-rules` : `MAP *.domaine` ne couvre PAS le domaine nu.**
La regle wildcard ne matche que les SOUS-domaines. Les pages ROOT
(`/explorer/` sur `tibillet.localhost`) restent resolues en 127.0.0.1 par la
convention `.localhost` → `ERR_CONNECTION_REFUSED` dans le conteneur. Ajouter
la regle apex : `MAP *.{DOMAIN} {GW}, MAP {DOMAIN} {GW}` (tests/e2e/conftest.py).
Et le Traefik de dev ne route pas `www.{DOMAIN}` (404 text/plain avant Django).

**Le cache pytest (`.pytest_cache`) survit a `docker compose down -v`.**
Un test qui met en cache un uuid d'objet (ex. initiative crowd) le reutilise
apres recreation de la DB → 404. Toujours verifier l'existence de l'objet
cache avant de le reutiliser (cf. test_crowd_budget_item_flow.py).

**pymemcache sous concurrence : `AttributeError: 'NoneType' object has no attribute 'recv'`.**
Lancer pytest PENDANT la suite Playwright (meme serveur, meme memcached)
provoque des courses sur le socket pymemcache via `get_solo()` (django-solo)
→ 500 intermittents (vu sur `/api/v2/memberships/`, chemin
`RootConfiguration.get_stripe_api`). Deja note dans fedow_api.py:524. Regle :
ne PAS lancer les deux suites en parallele pour un run de validation.

**Assertions E2E : l'admin et le front sont rendus en ANGLAIS par Playwright.**
Toute assertion sur un texte FR doit etre bilingue :
`toContainText(/Payé en ligne|Paid online/)`. Verifier la traduction EXACTE
dans `locale/en/LC_MESSAGES/django.po` (ex. « Mark as completed », pas
« Mark completed »).

---

### Piege : rien ne s'affiche au clic dans un panneau d'admin ? Regardez la CONSOLE, pas htmx

**htmx ne fait AUCUN swap si la reponse est en 4xx ou 5xx.** Il n'affiche rien, ne previent
pas, et l'erreur n'apparait QUE dans la console du navigateur :

```
[ERROR] htmx.js — Response Status Error Code 500 from /mon/endpoint/
```

Vecu (juillet 2026, panneau Newsletter) : la vue renvoyait 500 a cause d'un objet
`Configuration` perime en cache (voir le piege du SingletonModel plus bas). Cote navigateur :
un clic, et RIEN. J'ai soupconne htmx, le CSRF, les permissions, le double chargement de
htmx... pendant des heures. **La console le disait des la premiere seconde.**

**Le reflexe :** au moindre « je clique et il ne se passe rien », ouvrir la console AVANT de
toucher au JS. Et verifier l'endpoint en direct :

```bash
docker exec lespass_django poetry run python manage.py shell -c "..."  # doit renvoyer 200
```

Voir aussi la Quirk htmx n°2 du skill `djc` : les erreurs HTTP ne declenchent pas de swap.

---

### Piege : les `django.messages` ne s'affichent PAS sur la page de modification de l'admin

Complement au piege deja documente plus haut. **Verifie en vrai** sur
`GhostConfigAdmin` : un `messages.warning(request, ...)` depuis une vue custom part bien en
session (`get_messages(request)` le retrouve), mais la page `/admin/<app>/<model>/` ne
l'affiche **jamais**. Le gestionnaire clique, et **il ne se passe RIEN a l'ecran**.

Les toasts qu'on croit voir marcher apparaissent en fait sur le **dashboard**, apres une
redirection — pas sur la page de modification.

**Solution retenue** : ne pas dependre de `django.messages` dans un panneau d'admin. La vue
renvoie un **partial HTML**, et HTMX l'injecte dans une zone de reponse du panneau. Le retour
apparait la ou l'utilisateur vient de cliquer — c'est meilleur de toute facon.

```html
<button type="button"
        hx-post="{% url '...' %}"
        hx-target="#ma-zone-de-reponse"
        hx-swap="innerHTML">Agir</button>

<div id="ma-zone-de-reponse" aria-live="polite"></div>
```

---

### Piege : un `<form>` dans un `change_form_before_template` soumet le formulaire de l'ADMIN

Un `change_form_before_template` est rendu **A L'INTERIEUR** du `<form>` de l'admin Django.
Un `<form>` imbrique est du **HTML invalide** : le navigateur ignore l'interne et soumet
l'**externe**.

Cliquer sur un bouton de votre panneau **ENREGISTRE la configuration** au lieu de lancer
votre action. (Constate en vrai : « GhostConfig object (1) was changed successfully ».)

Meme piege avec un `<button>` sans `type` : dans un `<form>`, il vaut `type="submit"`.

```html
<!-- MAL : form imbrique + button sans type -->
<form method="post" action="{% url '...' %}">
    <button>Agir</button>          <!-- = submit -> enregistre l'admin -->
</form>

<!-- BON : pas de form, bouton autonome en hx-post -->
<div hx-headers='{"X-CSRFToken": "{{ csrf_token }}"}'>
    <button type="button" hx-post="{% url '...' %}" hx-target="#zone">Agir</button>
</div>
```

Voir aussi le Piege 58 (double submit HTMX).

---

### Le cache d'un SingletonModel et un champ neuf : ce qui se passe VRAIMENT

> **Ce piege disait exactement le contraire jusqu'au 2026-07-14.** Il affirmait qu'ajouter un
> champ a `Configuration` faisait repondre **500 a tout l'admin** tant qu'on n'avait pas purge le
> cache, avec pour symptome `AttributeError: 'Configuration' object has no attribute
> 'module_newsletter'`. **C'est faux** — verifie dans le code de Django et reproduit sur le vrai
> memcached. La consigne « purge le cache » envoyait le prochain incident sur une fausse piste.

**Les premisses etaient justes :** `SOLO_CACHE = 'default'` → django-solo **pickle l'instance**
et la met dans memcached (TTL **300 s** par defaut ; cle **par schema** grace a
`django_tenants.cache.make_key`). Le cache est **externe au process** : il survit a un
redemarrage de Django. Et `get_sidebar_navigation()` lit bien `Configuration.get_solo()` sur
**chaque** page d'admin — donc si elle cassait, tout l'admin casserait.

**Mais l'objet perime ne casse pas. Il se repare tout seul.** Django ne pickle que le
`__dict__` de l'instance (`Model.__getstate__`) — **jamais la classe**. Or c'est la **classe** qui
porte, pour chaque champ concret, un descripteur `DeferredAttribute` (`Field.contribute_to_class`).
Quand on lit un attribut absent du `__dict__`, le descripteur prend la main et appelle
`refresh_from_db(fields=[le_champ])` : Django fait un **SELECT cible** et rend la bonne valeur.

Reproduit sur le vrai memcached, avec un objet fabrique a l'identique du cas reel :

```
module_newsletter dans le __dict__ apres unpickle ? False
ACCES -> valeur = False  (type bool)
AttributeError ? NON
Requetes SQL declenchees par l'acces : 1
   SELECT "BaseBillet_configuration"."id", "BaseBillet_configuration"."module_newsletter" FROM ...
```

**Cout reel : un SELECT de plus par requete, pendant au plus 5 minutes.** Une degradation, pas une
panne. (`refresh_from_db` corrige l'instance en memoire mais **ne reecrit pas le cache** :
`set_to_cache()` n'est appele que dans `save()`.)

**Le symptome cite etait meme incompatible avec la cause invoquee.** `AttributeError: ... has no
attribute 'module_newsletter'` exige que **la classe Python n'ait pas le champ** (sans descripteur,
pas de repli). C'est un `models.py` sans le champ — un etat que le cache est **incapable** de
produire, puisqu'il ne transporte pas la classe.

**Donc : si l'admin tombe en 500 apres une migration de `SingletonModel`, ce n'est PAS le cache.**
Cherchez un `ProgrammingError` :

```
django.db.utils.ProgrammingError: column "module_newsletter" does not exist
django.db.utils.ProgrammingError: relation "BaseBillet_configuration" does not exist
```

→ `migrate_schemas` n'est pas passe sur **tous** les tenants. Purger le cache n'y changera **rien**.

**Le seul cas ou la purge est OBLIGATOIRE : une valeur modifiee sans passer par `save()`**
(`queryset.update()`, UPDATE SQL, data migration). Le cache n'est reecrit que dans `save()` : la
valeur perimee est alors servie jusqu'a expiration du TTL. Et dans ce cas, **purge ciblee, par
tenant** — la cle de cache est par schema :

```python
from django_tenants.utils import tenant_context
from Customers.models import Client
from BaseBillet.models import Configuration

for tenant in Client.objects.all():
    with tenant_context(tenant):
        Configuration.clear_cache()   # cache.delete(cle_du_schema_courant)
```

**Ne PAS utiliser `cache.clear()`** : sur memcached c'est un `flush_all`. Ca vide **tout**, **tous
tenants confondus**, y compris le cache SEO et la carte du reseau — dont la reconstruction coute
cher. Le marteau-pilon pour un probleme qui, la plupart du temps, n'existe pas.

Corrige le 2026-07-14 (merge `main` → `main-fedow-import`), apres verification dans les sources de
Django 4.2 et de django-solo 2.5.1, et reproduction dans le conteneur. Relecture par un agent
Fable, qui a **refute** le diagnostic initial.

---

### Piege : un merge de branches peut REVELER une fuite de schema, sans rien casser lui-meme

Un fichier de test qui **colle** la connexion sur un tenant, et un fichier de test qui
**exige** le schema `public`, peuvent coexister des mois sans incident : il suffit qu'ils
soient sur deux branches differentes. Le jour du merge, ils se retrouvent dans la meme
suite — et l'ordre de collecte (alphabetique) decide qui casse.

**Le cas reel (merge `main` → `main-fedow-import`, 2026-07-14) :**

- `test_federation_tags_semantique.py` (branche `main`) fabrique un `DjangoClient(HTTP_HOST=…)`.
  Le middleware django-tenants fait `connection.set_tenant(lespass)` et **ne le decolle jamais**.
- `test_fedow_core.py` (branche `main-fedow-import`) teste des modeles de **SHARED_APPS**
  (`Asset`, `Wallet`, `Token`) : leurs tables sont dans `public`, et le fichier ne pose
  **aucun** contexte de schema — il suppose `public`.
- Les deux fichiers passent **seuls**. Aucune des deux branches n'avait de probleme : sur
  `main`, le pollueur n'avait **aucune victime** (`test_fedow_core.py` n'y existe pas).
- Apres le merge, l'ordre alphabetique met `test_federation_tags_semantique.py` **juste avant**
  `test_fedow_core.py` (« fede… » < « fedo… »). Le signal `post_save` d'`Asset` se croit alors
  sur un tenant, cherche `BaseBillet_categorieproduct`, et leve :
  `ProgrammingError: relation "BaseBillet_categorieproduct" does not exist` — **8 tests rouges**.

**La regle de diagnostic :** apres un merge, un test rouge dans un fichier que **personne n'a
touche** n'est presque jamais une regression du code. C'est une **rencontre** entre un pollueur
et une victime qui ne s'etaient jamais croises. Le reflexe : relancer le fichier **seul**. S'il
passe, chercher le fichier collecte **juste avant** (`pytest --collect-only -q`), et le
confirmer par un run a deux fichiers.

**Le correctif : c'est la VICTIME qui se protege, en SETUP.** Tout fichier qui teste des
SHARED_APPS doit poser `public` lui-meme, sans dependre de la proprete de ses predecesseurs :

```python
@pytest.fixture(autouse=True, scope="module")
def _connexion_sur_le_schema_public():
    from django.db import connection
    connection.set_schema_to_public()
    yield          # <- AUCUN teardown : voir ci-dessous
```

Le `scope="module"` est **indispensable** : une fixture `function`-scoped s'executerait **apres**
les fixtures `module`-scoped du fichier (pytest instancie les portees les plus larges d'abord),
qui auraient deja tourne sur le mauvais schema.

**Et surtout : jamais de restauration en teardown.** Les finalizers des fixtures de portee
superieure s'executent APRES ceux de portee test : ils tomberaient sur `public` en nettoyant des
objets de tenant (`relation "BaseBillet_ticket" does not exist`). C'est exactement la regle que
suit deja la fixture `FastTenantTestCase` du conftest — cf. 12.5.bis.

**Ne PAS « corriger » le pollueur en lui ajoutant un `set_schema_to_public()` en teardown :** ca
deplace le probleme sur ses propres fixtures, pour la raison ci-dessus.

---

### Piege : un teardown qui echoue en SILENCE, et le test qui casse six mois plus tard

Le piege 11.9 (`Asset.delete()` / `Wallet.delete()` demandent un `tenant_context`) est deja
documente plus haut **pour le code**. Applique a un **teardown de fixture**, il ne fait aucun
bruit — et c'est ce silence qui coute cher.

**Le motif exact :**

```python
@pytest.fixture(scope="module", autouse=True)
def cleanup_test_data():
    yield
    try:
        Transaction.objects.filter(asset__in=assets_de_test).delete()
        Token.objects.filter(asset__in=assets_de_test).delete()
        assets_de_test.delete()      # <- leve : cascade vers BaseBillet_product
        wallets_de_test.delete()     # <- JAMAIS ATTEINT
    except Exception:
        pass                         # <- et personne ne le saura
```

`assets_de_test.delete()` cascade vers `BaseBillet.Product.asset`, une table de TENANT_APPS
absente du schema public. La suppression leve `ProgrammingError`, le `except` l'avale, et
**tout ce qui suit dans le teardown n'est jamais execute**.

**Ce qu'on observe — et pourquoi c'est trompeur :**

1. Le test passe. Vert. Aucun avertissement.
2. Les objets s'accumulent dans la base de dev, un jeu par run. (Constate en juillet 2026 :
   **22 assets** `[test_verify]` empiles par `test_verify_transactions.py`.)
3. Des semaines plus tard, un test **d'un autre fichier** commence a echouer en suite
   complete, tout en passant seul. On cherche la regression dans le dernier commit : elle
   n'y est pas. La cause a des mois.

**Le reflexe de diagnostic.** Quand un test casse en suite mais passe seul, avant de
soupconner un pollueur voisin (cf. 12.5.bis), compter ce que la base a accumule :

```python
# docker exec lespass_django poetry run python /DjangoFiles/manage.py shell
from fedow_core.models import Asset
print(Asset.objects.filter(name__startswith='[mon_prefixe]').count())   # doit valoir 0
```

Un compteur qui monte a chaque run, c'est un teardown qui ment.

**La regle, en trois points :**

1. **Tout `delete()` d'un modele de SHARED_APPS dont la cascade touche une TENANT_APP va
   dans un `tenant_context`** — `Asset` (vers `BaseBillet.Product`), `Wallet` (vers
   `BaseBillet.LigneArticle`), `AssetFedowPublic` (vers `Configuration.fedow_reward_asset`).
2. **`except Exception: pass` dans un teardown est un choix a justifier**, pas un reflexe.
   S'il protege un `delete()` qui peut echouer sur une FK PROTECT, cibler l'exception
   attendue (cf. 12.6). Sinon, le supprimer : mieux vaut un teardown rouge qu'une base qui
   se remplit.
3. **Verifier le teardown, pas seulement le test.** Lancer le fichier deux fois de suite et
   compter les objets restants apres chaque passage : le nombre doit etre le meme.

Le teardown fautif est repare (juillet 2026), mais **le motif existe probablement ailleurs**
— chercher les `except Exception: pass` autour d'un `.delete()` dans `tests/pytest/`.

Rencontre sur `test_verify_transactions.py`, en ajoutant les tests de la page solde
(session garde anti-FED-local, 2026-07-22). Symptome : `test_verify_clean` rouge en suite
complete, vert en isolation, sans aucun rapport avec le code de la session.

---

### Deux moteurs de monnaie qui ne se voient pas (E2E argent, 2026-07-22)

**12.9 — La recharge au point de vente et le paiement par QR code ne parlent pas a la meme
monnaie.**

C'est le piege le plus couteux de ce domaine, parce que tout a l'air de fonctionner : la
recharge reussit, le solde monte, et le paiement en ligne refuse quand meme.

| | Recharge au comptoir | Paiement par QR code |
|---|---|---|
| Vue | `_executer_recharges` (`laboutik/views.py`) | `valid_payment` (`BaseBillet/views.py`) |
| Moteur | `fedow_core` — **local** | `fedow_connect` — Fedow **distant** |
| Monnaie du tenant | `fedow_core.Asset` « Monnaie locale » | `AssetFedowPublic` « MonaLocalim » |

Le **portefeuille** est commun (meme uuid des deux cotes, `_obtenir_ou_creer_wallet` rend
`carte.user.wallet`, miroir du portefeuille Fedow). Ce sont les **monnaies** qui different :
`Product.asset` est une FK vers `fedow_core.Asset`, **jamais** vers `AssetFedowPublic`.

Le point de vente sait **debiter** le Fedow distant (`_debiter_legacy`, cascade). Il n'a
aucun chemin pour le **crediter**.

**Consequence pour un test :** ne jamais ecrire « je recharge au comptoir, donc l'adherent
peut payer en ligne ». Choisir le moteur selon la porte d'entree testee :

```python
# Solde vu par le POS (moteur local)
Token.objects.filter(wallet=user.wallet, asset=produit.asset)   # fedow_core

# Solde vu par le paiement en ligne (Fedow distant)
FedowAPI().wallet.get_total_fiducial_and_all_federated_token(user, use_cache=False)
```

`use_cache=False` est obligatoire quand on veut observer une operation qui vient d'avoir
lieu : sinon on relit la valeur memorisee **avant** elle.

Mesure par `tests/e2e/test_recharge_pos_puis_qrcode.py`.

**12.10 — `LigneArticle.CREATED` vaut `'O'`, pas `'C'` — `'C'` est `CANCELED`.**

```python
CANCELED, REFUNDED, CREATED = 'C', 'R', 'O'
```

Un test qui assert `status == 'C'` en croyant lire « en attente » lit en realite
« annulee ». Toujours comparer a la constante, jamais a la lettre :

```python
# ❌ 'C' est CANCELED, pas CREATED
assert ligne.status == 'C'

# ✅
assert ligne.status == LigneArticle.CREATED
```

**12.11 — `reward_on_ticket_scanned` exige TROIS champs ensemble, sinon il est inerte EN
SILENCE.**

`BaseBillet/tasks.py` teste
`price.reward_on_ticket_scanned and price.fedow_reward_asset and price.fedow_reward_amount`.
Un tarif dont la case est cochee mais dont `fedow_reward_asset` est `None` ne verse
**jamais** rien, et **rien ne le signale** : ni erreur, ni log d'avertissement, ni billet en
anomalie. C'est l'etat de trois tarifs « Inscription bénévolat » de la base de dev.

Deux couches avalent en plus leurs exceptions (`check_reward` dans `signals.py`, et la tache
elle-meme) : un versement refuse par le Fedow est invisible partout ailleurs que dans les
logs de Celery (`logs/celery.logs`). **Un test de ce mecanisme DOIT relire le solde sur le Fedow** —
verifier que le billet est passe « scanne » ne prouve rien.

Corollaire : la monnaie de recompense doit etre de categorie `FED` ou `TLF`. `valid_payment`
ne sait traduire que ces deux-la en moyen de paiement ; une recompense en `TIM` ou `TNF`
serait debitee **sans qu'aucune vente ne soit enregistree en face**.

**12.12 — `TicketAdmin.scanner` redirige vers `HTTP_REFERER` sans valeur de repli.**

`/admin/BaseBillet/ticket/<pk>/scanner/` finit par
`return redirect(request.META["HTTP_REFERER"])`. Un `page.goto` ou un `page.request.get` sans
en-tete `Referer` leve une `KeyError` et repond 500 — alors que le scan lui-meme a bien eu
lieu, ce qui rend le diagnostic trompeur.

```python
page.request.get(f'{base}/admin/BaseBillet/ticket/{pk}/scanner/',
                 headers={'Referer': f'{base}/admin/BaseBillet/ticket/'})
```

**12.13.bis — Il y a PLUSIEURS produits de recharge euros dans la base de dev, et ils sont
rattaches au meme point de vente.**

Extension de 9.37 et 9.97, avec un declencheur nouveau : le signal `post_save` d'`Asset`
cree un produit « Recharge {nom} » **et le rattache au point de vente cashless**. Tout test
qui laisse derriere lui un asset TLF fabrique donc un second produit de recharge euros. Les
tests controlvanne en laissent un, `[vc_test] TLF`.

Consequence, avec le symptome le plus penible qui soit — **vert seul, rouge en suite** :

```python
# ❌ MultipleObjectsReturned en suite complete, OK quand le fichier est lance seul
Product.objects.get(methode_caisse=Product.RECHARGE_EUROS)

# ❌ Rend un produit different selon l'ordre de la base : aucun order_by
pv.products.filter(methode_caisse=Product.RECHARGE_EUROS).first()

# ✅ Nommer la monnaie visee
pv.products.filter(methode_caisse=Product.RECHARGE_EUROS,
                   asset__name='Monnaie locale').first()
```

**La regle :** un test d'argent designe la monnaie qu'il vise **par son nom ou son uuid**,
jamais par sa categorie ni par sa methode de caisse. Et il passe cet identifiant a ses
helpers plutot que de le redeviner a chaque appel.

Rencontre sur `test_recharge_pos_puis_qrcode.py` : vert en isolation pendant toute l'ecriture
du fichier, rouge au premier passage en suite E2E complete.

**12.13.ter — Un total exact sur le rapport comptable EN LIGNE est un piege : ses lignes
arrivent par webhook, donc en differe.**

Les deux rapports ne se valent pas face a la concurrence :

| Rapport | Source des lignes | Total exact assertable ? |
|---|---|---|
| caisse (`laboutik.reports`) | requetes HTTP synchrones du POS | **oui** |
| en ligne (`comptabilite.services`) | webhooks Stripe, **asynchrones** | **non** |

Le webhook d'un test peut tomber pendant le test **suivant** et gonfler son total sans
aucun rapport avec ce qu'il mesure. Constate : un renouvellement attendu a 100 relevait 200,
et un test voisin qui passait seul echouait en suite.

Ancrer la borne basse de la fenetre (cf. ci-dessous) ne suffit PAS : le probleme n'est pas
la fenetre qui glisse, c'est un evenement concurrent qui tombe dedans.

**La parade** : ne pas asserter un total, mais **situer la ligne visee** — est-elle dans le
queryset du rapport ? C'est deterministe, et c'est la vraie question metier (« cette vente
est-elle vue par un comptable, et par lequel ? »).

```python
# ❌ Fragile : un webhook voisin fausse le total
assert comptes["en_ligne"]["total"] == cotisation

# ✅ Deterministe : LA ligne est-elle dans le perimetre ?
assert RapportEnLigne(debut, fin).queryset.filter(uuid=uuid_vise).exists()
assert not RapportCaisse(None, debut, fin).lignes.filter(uuid=uuid_vise).exists()
```

Helper partage : `rapports_qui_voient_la_ligne` (`tests/e2e/conftest.py`).

**12.13.quater — Une fenetre comptable GLISSANTE rend tout delta faux.**

Mesurer avant, mesurer apres, soustraire — le reflexe naturel — est faux sur une fenetre
« les N dernieres heures ». Entre les deux mesures, la borne basse avance elle aussi : de
vieilles lignes sortent par la gauche pendant que la vente entree par la droite. Sur une base
de dev bien remplie, les deux mouvements **se compensent** et le delta vaut zero alors que la
vente est parfaitement comptabilisee.

Symptome vecu : `especes` bougeait correctement, `total_recharges` restait a 0 — le meme
run, deux resultats contradictoires, parce que les lignes qui sortaient n'etaient pas de la
meme nature que celle qui entrait.

**La parade** : ancrer la borne basse a un instant fixe, pris AVANT l'action
(`instant_serveur()` dans `tests/e2e/conftest.py`). La fenetre ne fait alors que s'agrandir
et ne contient QUE ce que le test produit — les montants deviennent **exacts** au lieu d'etre
des ecarts, ce qui est aussi plus severe.

Prendre l'heure **du serveur**, jamais du processus de test : un decalage de fuseau ferait
lire une fenetre vide sans qu'aucune assertion ne le signale.

**12.13.quinquies — `stripe listen` peut mourir en cours de session, et tout devient
ininterpretable.**

Le conteneur ne voit pas les process de l'hote. `make e2e` controle que `stripe listen`
tourne **au lancement** (`scripts/lancer_tests.sh`, variable `STRIPE_LISTEN`), mais si le CLI
meurt en cours de session — ou tourne sans plus rien transmettre, vu le 2026-09-26 apres une
relance —, les tests marques `stripe_listen` s'executent quand meme et echouent, pour une
raison qui n'a rien a voir avec le code.

**Le cas vicieux** : cela invalide silencieusement une **verification par mutation**. Une
mutation censee casser la recompense a fait echouer le test sur « aucune vente enregistree »
— soit la meme assertion que la mutation precedente. Sans le message d'erreur qui nommait la
cause possible, on aurait conclu que le test detectait la mutation. Il ne detectait que la
panne.

**La regle** : quand une mutation tombe sur une assertion **differente** de celle qu'elle
vise, ne pas conclure — verifier l'environnement d'abord.

```bash
pgrep -af "stripe listen.*/api/webhook_stripe/"   # rien = CLI mort (installe par npm, le CLI s'affiche « node » dans tmux)
```

Et faire porter aux assertions un message qui **nomme les causes d'environnement** : c'est ce
qui a permis le diagnostic en quelques secondes.

**12.14 — Le bouton « Pay » de Stripe Checkout ignore un `click()` Playwright, en silence.**

Symptome le plus trompeur de la serie : le formulaire est **entierement rempli** (capture
d'ecran a l'appui), le bouton est `enabled`, le clic lui donne bien le **focus** (contour
bleu visible)… et il ne se passe **rien**. Ni requete reseau, ni message d'erreur, ni entree
de console. Le test attend jusqu'a expiration et echoue sur un timeout de navigation, ce qui
oriente le diagnostic vers le mauvais endroit (l'URL de retour, le webhook, le Fedow).

Diagnostic qui tranche en un run — compter les requetes de paiement apres le clic :

```python
reponses = []
page.on("response", lambda r: reponses.append(r.url))
bouton.click()
page.wait_for_timeout(6_000)
print([u for u in reponses if "confirm" in u or "payment" in u])   # [] = rien n'est parti
```

**La parade** : reessayer, en alternant `click()` et `dispatch_event('click')`, jusqu'a ce
que la page quitte `checkout.stripe.com`. C'est `dispatch_event` qui finit par passer — meme
parade que pour l'accordeon des moyens de paiement dans `fill_stripe_card` (conftest).

```python
for _tentative in range(6):
    bouton_payer.click()
    page.wait_for_timeout(4_000)
    if 'checkout.stripe.com' not in page.url:
        break
    bouton_payer.dispatch_event('click')
    page.wait_for_timeout(4_000)
    if 'checkout.stripe.com' not in page.url:
        break
```

Un `dispatch_event` **seul** ne suffit pas : il faut le premier `click()` et l'attente qui
le suit. Le formulaire React a besoin de ce temps pour finir de se valider.

**Regle generale** : sur un front tiers qu'on ne maitrise pas, un clic qui ne produit
**aucune requete** n'est pas un probleme d'application — c'est le handler qui n'a pas ete
atteint. Chercher du cote de l'evenement, pas du cote du serveur.

Rencontre sur `test_recharge_federee_par_carte_bancaire` (2026-07-23) : le test passait
depuis la veille et s'est mis a echouer sans qu'aucun code de paiement n'ait bouge.

**12.15 — On ne peut PAS payer un Checkout Session hebergee par l'API : le PaymentIntent
n'existe pas encore.**

La tentation, pour eviter le front React : recuperer la session et confirmer son
`PaymentIntent` par l'API. Mesure faite :

```
SESSION_TROUVEE_SUR= compte_racine status=open montant=4377 pi=None mode=payment
```

`payment_intent` vaut **`None`** tant que le payeur n'a pas soumis le formulaire : Stripe le
cree A la soumission. Il n'y a donc rien a confirmer, et la voie est fermee pour les
paiements uniques passant par un Checkout heberge.

Deux consequences utiles :

- **Les ABONNEMENTS, eux, se pilotent entierement par l'API** — creation, horloge de test,
  echeances, prelevement. `test_renouvellement_adhesion_recurrente.py` ne touche jamais un
  navigateur. Quand un parcours de paiement peut etre exprime en abonnement, c'est la voie
  rapide et fiable.
- **Le checkout fabrique par Fedow vit sur le compte RACINE**, pas sur le compte Connect du
  lieu : `stripe.checkout.Session.retrieve(id, stripe_account=connect)` repond
  « No such checkout.session ». Le retrouver demande d'interroger le compte racine.

**12.13 — Verifier par mutation un chemin qui passe par Celery : redemarrer le worker.**

Une mutation dans `BaseBillet/tasks.py` n'a **aucun effet** tant que Celery n'est
pas redemarre (le worker charge les taches au demarrage, cf. 9.55). Sans redemarrage, le
test reste vert et on conclut a tort qu'il ne teste rien.

```bash
docker exec lespass_django supervisorctl -c /DjangoFiles/supervisor/supervisord_dev.conf restart celery && sleep 15
```

Le serveur HTTP, lui, recharge tout seul : une mutation dans `views.py` ou `signals.py` ne
demande qu'une poignee de secondes.

Rencontres en ecrivant les E2E recharge comptoir + recompense au scan (2026-07-22).

### Remboursements et Stripe reel (2026-09-21)

**12.16 — Un prix a 0 € en categorie « Ticket booking » appelle quand meme le catalogue Stripe.**

La categorie decide du parcours, pas le prix. « Ticket booking » (`BILLET`) passe par
`method_B`. Depuis le 2026-09-21, une reservation dont le total vaut 0 € n'ouvre plus de session
Checkout (decision C21, `TicketCreator.valider_une_reservation_a_zero_euro`) : lignes `V` en
« Offert », reservation au statut gratuit. **Mais** `method_B` cree toujours le `PriceSold`,
qui demande un price id au catalogue Stripe (`stripe.Product` / `stripe.Price`), meme a 0 €.
Un test sans `catalogue_stripe_simule()` (ou `mock_stripe`) appelle alors le **vrai** Stripe,
en silence.

Une reservation « Free booking » (`FREERES`) ne touche jamais Stripe. Par l'API v2, elle cree
une ligne au statut `FREERES` (0 €, « Offert »), jamais payee. Et l'admin refuse de vendre un
tarif gratuit autrement qu'en « Offert » (erreur de formulaire).

Garde-fou dans un test gratuit : `assert not mock_stripe.mock_create.called`.

**12.17 — `.update()` court-circuite la machine a etats : la reservation « payee » reste `U`.**

Un test qui simule un paiement par `.update()` (paiement `VALID`, lignes `VALID`) ne declenche
aucun signal : la reservation reste `U` (ou `R`) et ses billets `N`. Deux consequences :

- les billets doivent etre actives a la main (`K`), comme le fait `reservation_paid` ;
- la reservation doit recevoir un statut **realiste** (`V`, ou `P` si le mail n'est pas parti).
  Sinon les transitions testees ne sont pas celles de la production : `P → C` ecrivait
  `erreur_regression` et aucun test ne le voyait, parce que les tests partaient de `U`.

Voir `_simuler_paiement_valide()` dans `tests/pytest/fabriques_reservation.py`.

**12.18 — Rembourser un VRAI paiement Stripe sans navigateur.**

On ne peut pas payer une session Checkout par l'API (12.15). Pour tester un remboursement
reel, on paie donc directement un `PaymentIntent`, cote serveur, sur le compte Connect du
lieu :

```python
from tests.stripe_reel import preparer_stripe_mode_test, payer_avec_la_carte_de_test
compte = preparer_stripe_mode_test()          # refuse toute cle qui n'est pas sk_test_
pi = payer_avec_la_carte_de_test(3000, compte, "Lespass test")   # pm_card_visa, confirm=True
```

Puis on rattache `pi.id` au `Paiement_stripe`. Seule la session Checkout reste simulee :
`mock_stripe.session.payment_intent = pi.id`, exactement ce que renvoie une session payee en
production. Le remboursement (`stripe.Refund.create`) part **vraiment** chez Stripe.

Piege dans le piege : `mock_stripe` patche aussi `stripe.PaymentIntent.retrieve`. Pour
verifier cote Stripe, lire `stripe.Refund.list(payment_intent=…, stripe_account=compte)` —
c'est ce que fait `montants_rembourses_chez_stripe()`.

Ces tests portent le marqueur `stripe_reel` : ils tournent à chaque `make test`.

**12.19 — Stripe Checkout : tout le formulaire de paiement est dans un iframe.**

Sur `checkout.stripe.com`, la page principale n'affiche que le résumé de la commande (et le
champ du montant libre, `input#customUnitAmount`). L'e-mail Link, l'accordéon des moyens de
paiement, les champs de carte et le bouton « Pay » sont dans un iframe de `js.stripe.com`.
Un locator de la page (`page.locator("input#cardNumber")`) ne trouve rien, sans erreur claire.

Constaté le 2026-11-16 : les sélecteurs de la page principale (`input#cardNumber`,
`input#billingName`, `hosted-payment-submit-button`, `card-accordion-item-button`) avaient
tous disparu, et 18 E2E échouaient sur « Aucun champ de carte bancaire ».

Dans l'iframe :

| Élément | Sélecteur |
|---|---|
| E-mail (prérempli par `customer_email`) | `#linkAuthentication-emailInput` |
| Numéro, expiration, CVC, nom | `#payment-numberInput`, `#payment-expiryInput`, `#payment-cvcInput`, `#payment-nameInput` |
| Accordéon Carte / SEPA | `[data-testid="payment-accordion-wrapper"] [role="button"]`, texte « Card » |
| Bouton « Pay » | `[data-testid="payment-form-submit-button"]` |

**La parade** : toujours passer par `fill_stripe_card` et `soumettre_paiement_stripe`
(conftest E2E). Elles trouvent l'iframe avec `cadre_du_formulaire_de_paiement_stripe`, qui le
reconnaît à son bouton « Pay » et non à son nom de fichier
(`elements-inner-habanero-…`, qui change avec Stripe.js). Ne jamais écrire de sélecteur
Stripe dans un test : si Stripe change encore, une seule fonction est à corriger.

Pour regarder la page soi-même : `make e2e-visible ARGS="tests/e2e/test_stripe_smoke.py"`.

### Panier : tests et parité avec / sans panier (2026-09-21)

Chantier : `TECH_DOC/SESSIONS/PANIER/SPEC.md`. Fabriques : `tests/pytest/fabriques_panier.py`.

**13.1 — `@pytest.mark.django_db` DONNE un rollback, même sur la base de dev.**
Le conftest neutralise `django_db_setup` (pas de base de test), mais la marque enveloppe
quand même chaque test dans un `django.test.TestCase` : transaction annulée à la fin. Les
pièges 9.45, 9.57 et 9.99 (« pas de rollback ») ne valent que pour les tests SANS la marque.
Sous la marque, `transaction.on_commit` ne part plus : utiliser la fixture
`django_capture_on_commit_callbacks` si le comportement testé en dépend.
Preuve : un objet créé par un test marqué n'existe plus après le run.

**13.2 — Créer un `Product` adhésion sur un lieu avec LaBoutik V1 appelle Fedow en HTTP, hors de la transaction.**
Le signal `send_membership_product_to_fedow` crée l'asset chez Fedow : le rollback
ne l'annule pas. Il ne part que pour une adhésion, et seulement si `server_cashless` et `key_cashless`
sont remplis. Dans un test : `patch("BaseBillet.signals.AssetFedow")`, avec
`get_or_create_membership_asset.return_value = (MagicMock(), True)` pour que le signal ne
journalise pas d'erreur.

**13.3 — Le catalogue Stripe est appelé même pour une ligne à 0 €.**
`get_or_create_price_sold` → `PriceSold.get_id_price_stripe()` appelle `stripe.Product.*` et
`stripe.Price.create` pour toute ligne qui n'est pas une réservation gratuite (`FREERES`).
`mock_stripe` ne simule que la session de paiement : patcher aussi ces trois appels, et
asserter « aucun appel Stripe » sur `stripe.Price.create`, pas seulement sur `Session.create`.

**13.4 — Intercepter toutes les tâches Celery d'un test : `Task.apply_async` en autospec.**
`patch.object(celery.app.task.Task, "apply_async", autospec=True, side_effect=...)` attrape
tous les `.delay()` (la classe de tâche du projet ne redéfinit que `apply`). `autospec` garde
`self`, donc le nom de la tâche. Sans ce patch, le worker reçoit des tâches sur des objets
annulés par le rollback.

**13.5 — `Configuration` en cache : patcher `get_solo()`, jamais `save()` ni `update()`.**
Un `save()` met la valeur modifiée dans memcached pour le serveur live, et le rollback ne
l'annule pas ; modifier une instance ne sert à rien (chaque `get_solo()` en recrée une).
`patch.object(Configuration, "get_solo", return_value=<instance modifiée, jamais sauvée>)`.

**13.6 — Instance périmée : une ligne de vente garde l'objet adhésion de sa création.**
`_finaliser_gratuit()` passait l'adhésion à `ONCE`, puis la ligne à `PAID` ; `trigger_A`
sauvait alors l'objet adhésion porté par la ligne, resté « en attente de paiement » en
mémoire, et écrasait `ONCE`. Recharger (`refresh_from_db()`) avant de relancer la machine à
états.

**13.7 — Le client de test rend les messages en FRANÇAIS.**
`LANGUAGE_CODE='fr'` : après `translation.deactivate()`, les msgid anglais sont traduits.
Asserter le niveau du toast (`HX-Trigger` → `panierToast.level`) et l'état en base, jamais
le texte ; ou envoyer `HTTP_ACCEPT_LANGUAGE="en"`.

**13.8 — Poster les formulaires du front avec l'en-tête HTMX.**
Le front poste en `hx-post`. Sans `HTTP_HX_REQUEST="true"`, certaines vues prennent une
branche que le front n'utilise jamais (ex. `booking/views.py` rend alors
`booking/views/book.html`, gabarit qui n'existe pas → 500).

**13.9 — Un `xfail` passe dès que le test échoue, pour N'IMPORTE QUELLE raison.**
Un défaut « prouvé et noté » s'écrit `xfail(strict=True, reason="Cxx …")`, mais une erreur
dans le test lui-même le ferait aussi passer. Vérifier chaque cause avec `--runxfail` avant
de livrer, puis préciser l'exception attendue : `raises=AssertionError` (assertion),
`raises=pytest.fail.Exception` (`pytest.raises` qui n'a rien levé), ou l'exception du défaut
(ex. `TemplateDoesNotExist`). Une autre erreur fait alors échouer le test.

**13.10 — Les fixtures de session du conftest ne survivent pas au rollback.**
`admin_client` / `api_client` font `force_login` : la session est écrite en base, puis annulée
par le premier test marqué `django_db`. Créer un client et faire `force_login` dans chaque test.

**13.11 — Sous `schema_context`, `trigger_A` plante en silence.**
`user.client_achat.add(connection.tenant)` échoue avec un `FakeTenant`, et l'exception est
avalée : la ligne reste `P`, le paiement ne passe jamais `V`. Toujours `tenant_context` ou
le client de test pour un retour de paiement.

**13.12 — E2E, skin V2 : le badge du panier est dans `header[data-testid="user-bar"]`.**
Pas dans une `.navbar` (sélecteur des anciens E2E). Le toast SweetAlert2 v11 porte son niveau
sur lui-même : `.swal2-toast.swal2-icon-error`. Le formulaire de ressource ne présélectionne
pas un tarif unique : le cocher. `login_as` exige un utilisateur existant : le créer par
`django_shell` avec un email unique.

**13.13 — Mutation d'un E2E : attendre que le serveur live ait rechargé le code.**
Le serveur de byobu recharge le fichier muté (puis restauré). Lancer l'E2E pendant ce
rechargement donne des 502 : `lancer_tests.sh` s'arrête tôt et la mutation paraît
« détectée » alors que rien n'a été testé. Après chaque écriture de fichier, attendre une
réponse 200 (`curl` en boucle sur `https://lespass.tibillet.localhost/`) avant de lancer.

**13.14 — `trigger_A` et `trigger_B` lancent leurs tâches en `transaction.on_commit` : les capturer en test.**
La récompense monnaie et l'envoi à LaBoutik d'une adhésion partent après la validation en base
(sinon le worker peut ne pas trouver la ligne et la tâche échoue sans nouvel essai). Sous
`django_db`, la transaction n'est jamais validée : entourer l'action de
`django_capture_on_commit_callbacks(execute=True)` pour voir ces tâches demandées. Pour
exécuter la vraie tâche de récompense : `time.sleep` simulé (`executer_la_recompense`).

**13.15 — Un événement qui mélange « réservation gratuite » et billet payant : l'ordre compte.**
`TicketCreator` traite les produits dans l'ordre (celui des produits de l'événement en direct,
celui des articles au panier). Le statut gratuit d'une réservation active et envoie TOUS ses
billets : `method_F` ne le pose que si la réservation ne contient que des produits `FREERES`
(C27). Tout test d'une réservation mixte doit couvrir les DEUX ordres (paramètre
`produit_cree_en_premier`) : un seul ordre peut passer par chance.

**13.16 — Un filtre de date dans le `queryset` d'un champ de serializer est figé.**
`PrimaryKeyRelatedField(queryset=Event.objects.filter(datetime__gte=timezone.now() - ...))` :
`timezone.now()` est évalué UNE fois, au chargement du module. La limite dérive tant que le
serveur tourne, et un test lancé juste après le démarrage passe par chance. Contrôler les dates
dans `validate_<champ>()`, à chaque requête.

**13.17 — Quantité de formulaire : borner AVANT `int()`.**
`int(Decimal("1e999999999"))` calcule un entier géant (plus de 20 s de CPU) et
`int(Decimal("Infinity"))` lève `OverflowError`, que `except (ValueError, InvalidOperation)`
n'attrape pas. Vérifier `is_finite()` et un maximum DANS LES DEUX SENS
(`-QUANTITE_MAXIMUM_PAR_TARIF <= q <= QUANTITE_MAXIMUM_PAR_TARIF`) avant de convertir :
« -1e999999999 » est inférieur au maximum. Comparer, ne pas utiliser `abs()` : sur un `Decimal`
géant, `abs()` applique le contexte et lève `decimal.Overflow`. Un test de temps
(`time.monotonic()`, moins d'1 s) prouve la borne.

**13.18 — Réservation de ressource dans un test : le formulaire lit l'heure dans le fuseau du lieu.**
`reserver_une_ressource` envoie l'heure sans fuseau ; la vue la lit dans le fuseau du lieu
(10 h à Paris = 8 h UTC), alors que le test tourne en UTC. Un `Booking` fabriqué à la main sur
`debut_du_creneau` n'est donc PAS sur le même créneau. Pour un créneau concurrent, le faire
créer par le vrai formulaire au nom d'un autre utilisateur.

**13.19 — `Reservation.datetime` et `Membership.date_added` : dater par `update()`.**
`Reservation.datetime` est en `auto_now` (remis à maintenant à chaque `save()`),
`Membership.date_added` et `Booking.booked_at` en `auto_now_add`. Pour fabriquer un paiement
« en cours depuis 20 minutes », poser la date par `Model.objects.filter(pk=…).update(…)`
(voir `creer_un_billet_en_cours_de_paiement`).

**13.20 — `values_list()` ignore le `prefetch_related`.**
`instance.tag.values_list("name", flat=True)` refait une requête SQL même si la liste a
préchargé les tags : seul `.all()` lit le cache du préchargement. Pour prouver qu'une liste ne
fait pas de requêtes par élément, compter les requêtes (`CaptureQueriesContext`) avant et
après l'ajout d'éléments : le nombre doit rester le même
(`tests/pytest/test_api_v2_liste_des_evenements.py`).

**13.21 — Un test qui écrit sans `django_db` laisse ses données : la base de dev grossit.**
`test_stripe_refund.py` et `test_event_create.py` créent de vrais événements à chaque
exécution. 1 347 événements accumulés rendaient la liste de l'API trop lente pour les tests
qui passent par le serveur live. Nettoyer TOUT ce qu'on crée (événement, produit,
réservation, paiement), pas seulement les lignes de vente.

**13.22 — Ne jamais enregistrer la vraie `Configuration` dans un test : son cache est partagé avec le serveur live.**
`SOLO_CACHE = 'default'` : `Configuration.save()` écrit aussi dans memcached. Le rollback
de `django_db` annule la base, pas le cache. Une « remise en état » dans un `finally` ne
suffit pas : après une erreur SQL, la transaction refuse toute requête et la remise en
état échoue ; le serveur live garde alors la valeur du test (ici un fuseau Lagos ou Tokyo)
pendant la durée du cache. Parades : `configuration_modifiee()` (fabriques_panier.py,
`get_solo()` patché) ou un objet en mémoire (`Configuration(fuseau_horaire=…).get_tzinfo()`,
booking/tests/test_timezone_slots.py).

**13.23 — Un dossier de tests hors de `make test` casse sans bruit.**
`booking/tests/` ne tournait plus : trois changements du code (produit obligatoire sur une
ressource, signature de `validate_new_booking`, statut par défaut d'un booking) l'avaient
cassé sans que personne le voie. Tout dossier de tests doit être dans le lancement par
défaut (`scripts/lancer_tests.sh`).

**13.24 — Sous `django_db`, ne pas supprimer à la main un utilisateur, un wallet ou une carte.**
Ces objets vivent dans le schéma `public`, et une trentaine de tables de CHAQUE lieu pointent
vers eux. Un `delete()` fait vérifier ces clés dans tous les schémas (environ 2 000 pour 71
lieux), dans une seule transaction : chaque vérification prend un verrou, et le test tombe
en `out of shared memory` (`max_locks_per_transaction`). C'est lent, et c'est inutile : la
transaction du test est annulée à la fin (13.1), et les fixtures de portée « function »
s'ouvrent à l'intérieur. Une suppression qui échoue en base empoisonne en plus la
transaction : toute requête suivante du test lève une erreur, même sous `try/except`.
Règle : pas de teardown, un e-mail ou un nom unique (`uuid4`) à la place. Le nettoyage reste
nécessaire pour un test SANS la marque, avec `transaction=True`, une classe `unittest` non
marquée, une fixture de portée `module` ou `session`, ou une écriture faite par un autre
processus (serveur live, Fedow). Exemples : `test_balance_soldes_et_recharge.py`,
`test_demo_wallet_alignment.py`.

### Schémas de test clonés (2026-10-05)

Mécanisme : `tests/pytest/schemas_clones.py`, appelé par la fixture
`_schema_de_test_cree_par_clonage` de `tests/pytest/conftest.py`.

**14.1 — À froid, chaque schéma `test_*` coûtait ~55 s : les migrations étaient rejouées.**
Un `FastTenantTestCase` sans schéma le créait par `migrate_schemas` (388 migrations).
~40 schémas dédiés → ~40 min de plus après une purge ou une base neuve. Le schéma manquant
est maintenant copié depuis `test_modele` (~2,5 s sur une base peu chargée, 5 à 10 s en
suite complète : la copie interroge le catalogue PostgreSQL, qui grossit avec les schémas).
Suite complète à froid : 15 min 30 au lieu de ~50 min. `test_modele` est refait tout seul
quand la liste des migrations du code change ; il n'a pas de ligne `Client`.

**14.2 — `clone_schema` (django-tenants) ne garde pas tous les noms.**
Il recrée les contraintes UNIQUE sous le nom par défaut de PostgreSQL
(`BaseBillet_event_name_datetime_key` au lieu de `BaseBillet_event_name_datetime_0e242bcf_uniq`,
et même `unique_cloture_periode`, un nom choisi) : 35 contraintes sur 437. Il nomme aussi une
séquence d'après le nom actuel de sa table (`BaseBillet_externalapikey_id_seq`), alors qu'un
lieu migré garde l'ancien (`BaseBillet_apikey_id_seq`). `reprendre_les_noms_du_modele()`
remet les noms du modèle après chaque copie. Comparaison faite sur un schéma migré et un
schéma cloné : colonnes, contraintes (définition et nom), index, séquences, objets identiques.

**14.3 — Une copie « DATA » copie TOUTES les lignes du modèle, y compris la clé d'empreinte.**
La migration `laboutik 0002` écrit une clé d'empreinte (HMAC) dans le modèle. Copiée telle
quelle, tous les lieux de test auraient la même. Elle est vidée dans le modèle, et chaque
clone reçoit la sienne par `LaboutikConfiguration.get_or_create_hmac_key()`.
Ce qui reste partagé : les UUID des lignes écrites par les migrations (20 comptes, 6 taux
de TVA, la catégorie « Financement participatif », les correspondances de moyens et de
monnaie) sont les MÊMES dans le modèle et dans chaque clone. Un lieu migré tire les siens au
hasard. Ne pas écrire de test qui compte sur l'unicité de ces UUID d'un lieu de test à
l'autre.

**14.4 — Le modèle fige l'état du schéma `public` au moment de sa création.**
`laboutik 0002` relie les uuid du FED (lus dans `public`) au compte 467000. Si le FED de
`public` change (base refaite, `bootstrap_fed_asset`), le modèle garde les anciens uuid.
Remède : `DROP SCHEMA test_modele CASCADE` ; il est refait au prochain schéma manquant.

**Mises au point sur des pièges plus anciens :**
- 9.17 (`Referer` requis par `MembershipMVT.create`) est périmé : la vue fait
  `request.headers.get('Referer', '/')`.
- 9.26 (`pytest.skip` pour éléments UI optionnels) cède devant la règle du projet « zéro
  `pytest.skip` silencieux » : préférer `pytest.fail` avec un message clair.
- 9.41, 9.98 et 9.99 existent chacun en double (numérotation) : les citer par leur titre.

### Schéma de connexion périmé après une annulation (2026-10-06)

**15.1 — Après l'annulation d'une transaction, Postgres et django-tenants ne sont plus d'accord
sur le schéma courant.**
Un test fait une requête HTTP sur `lespass` (client de test) dans sa transaction : le
middleware pose le `search_path` sur `lespass`, et django-tenants note
`connection.schema_name = "lespass"`. À la fin du test, la transaction est annulée : Postgres
remet le `search_path` d'avant (`public`), mais django-tenants croit toujours être sur
`lespass` (il ne relit pas Postgres). Le fichier suivant crée un asset `fedow_core` TLF, TNF
ou TIM dans une fixture de portée `module` : le signal `post_save` d'`Asset`
(`fedow_core/signals.py`) lit `connection.schema_name`, se croit sur un lieu, et cherche
`BaseBillet_categorieproduct` dans `public` → `ProgrammingError: relation ... does not
exist`. Chaque fichier passe seul ; la paire casse (cas réel : `test_pos_vider_carte.py`
après `test_parcours_vente_fed_et_remise_en_banque.py`).
**Parade : créer l'objet dans un `schema_context(...)` explicite**, jamais dans « le schéma
où se trouve la connexion ». `schema_context(get_public_schema_name())` pour un asset qui ne
doit pas créer de produit de recharge (le signal ne fait rien dans `public`), ou
`tenant_context(lieu)` si le test a besoin de ce produit. Fixtures corrigées ainsi :
`test_pos_vider_carte.py` (`asset_tlf_vc`), `test_card_refund_service.py`
(`asset_tlf_lespass`), `test_remboursement_especes_trace_comptable.py`
(`asset_monnaie_locale`), `test_verify_transactions.py` (`asset_local`).
`test_fedow_core.py` se protège autrement : une fixture autouse de portée module pose
`public` avant ses fixtures.

### Rapatriement des cartes depuis l'ancien Fedow (2026-10-12)

Spec : `TECH_DOC/SESSIONS/QRCODECASHLESS/CHANTIER-02-rapatriement-cartes-fedow.md`.

**Une carte inconnue en local n'est plus « inconnue » sans appel réseau.** Aux points de
scan (caisse, borne, tireuse), `QrcodeCashless.services.trouver_ou_rapatrier_la_carte`
demande à l'ancien Fedow un tag **hexadécimal** absent de la base. Un test qui scanne un
tag hexadécimal inconnu, sur un lieu relié (`can_fedow()` vrai, comme `lespass` en dev),
fait donc un **vrai appel réseau**… sauf s'il simule
`patch.object(fedow_connect.fedow_api.NFCcardFedow, "retrieve", ...)`. Simuler
`laboutik.views.FedowAPI` ou `kiosk.carte.FedowAPI` **ne suffit pas** : le service ne
passe pas par eux. Ajouter aussi une garde autouse qui interdit `fedow_connect.fedow_api._get`
et `_post` (modèle : `tests/pytest/test_rapatriement_carte_fedow.py`).

**Des fixtures portent des tags NON hexadécimaux** (`RCTXXXXX`, `XYZINCON`…). Elles
doivent rester trouvées : le service cherche en local **avant** de contrôler le format.
Inverser l'ordre a cassé 23 tests existants pendant le chantier.

**Muter `laboutik/views.py` (727 Ko) pendant que runserver tourne** : le rechargement
automatique peut lire le fichier à moitié écrit et tomber (`ImportError`, 502 pour tous
les tests suivants). Écrire la mutation par fichier temporaire puis `os.replace`, et
attendre un 200 du serveur avant de lancer les tests.

---

### Une vente de test restée dans `lespass` bloque la vraie journée (2026-10-16)

Spec : `TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-06-connecteurs-comptables/CHANTIER-06-D-ventes.md`.

**Symptôme** : le FEC de la vraie J du lieu `lespass`, l'API `entries`/`sales` et
l'import Dolibarr sont refusés : « Le produit « TEST_vente Jus … » n'a pas de compte ».
« Plan complet ? » liste des dizaines de produits `TEST_vente`.

**Cause 1 — un fichier qui annonce `django_db` sans la marque.**
`test_admin_alignements_et_fiche_vente.py` disait « chaque test est marqué `django_db` »
dans sa docstring, sans aucune marque. Il réutilise les fabriques de
`test_admin_vente.py` : ses ventes étaient validées pour de vrai. Lancé seul,
`test_admin_vente.py` ne laisse rien ; c'est le fichier VOISIN qui fuit, d'où une
dichotomie (« fichiers 1 à 14 + le suspect », etc.) pour le trouver.
**Vérifier une fuite** : compter les ventes `TEST_vente` du lieu avant et après le
lancement d'un fichier.

**Cause 2 — des produits de test sans compte.** `creer_tarif_vendu()` créait un article
sans catégorie de caisse, donc sans compte. Elle donne maintenant, par défaut, la
catégorie « TEST_vente Caisse 707000 » à un produit qui n'a pas de compte
(`donner_un_compte_au_produit`) ; `avec_compte=False` pour un test qui veut le refus.
Les tests qui vendent pour de vrai sans annulation (E2E, tireuse C1) appellent la même
fonction depuis leur code shell (`sys.path.insert(0, '/DjangoFiles/tests/pytest')`).

**Débloquer une J déjà polluée** : relier les produits en cause à une catégorie de caisse
qui a un compte (« Plan complet ? » → « Régler »).

---

### Connexion par code et guichet commun (chantier AUTH, 2026-10-20)

Spec : `TECH_DOC/SESSIONS/OTP/CHANTIER-02-connexion-par-code-guichet.md`.

**16.1 — Un compte non activé est vu comme anonyme.**
`ModelBackend.get_user` refuse un compte `is_active=False`
(`user_can_authenticate`). Même après `client.force_login(user)`, la requête suivante
voit `AnonymousUser`. Conséquences :
- un test « connecté » doit utiliser un compte `is_active=True` ;
- dans un gabarit, une branche « connecté mais compte non activé » est du code mort.
(À ne pas confondre avec `email_valid=False` : un compte lié par carte QR est actif,
donc bien connecté, avec un email non vérifié.)

**16.2 — Un `get_permissions()` écrit en dur écrase le `permission_classes` des `@action`.**
`@action(permission_classes=[IsAuthenticated])` pose seulement l'attribut
`self.permission_classes`. Seul le `get_permissions()` **par défaut** de DRF le lit. Si la
vue surcharge `get_permissions()` et renvoie `AllowAny` sans lire cet attribut, la
permission de l'`@action` est **ignorée**, en silence. Cas réel : `EventMVT` laissait un
anonyme atteindre `action_reservation` (500). Parade : décider dans `get_permissions()`, par
le **nom** de l'action (`self.action in [...]`), jamais par la méthode HTTP
(`partial_list` est un POST public). Et ne rien poser sur l'`@action`.

**16.3 — Activer un compte sur le schéma `public` ne valide pas les anciennes `F` du lieu.**
La machine à états (`pre_save` de `TibilletUser`) lance `activator_free_reservation` au
passage `is_active` False → True. Mais cette fonction ne fait rien sur `public`
(`if connection.tenant.schema_name != "public"`, `BaseBillet/signals.py`). Le guichet
tourne sur `public` : la finalisation du compte (`get_or_create_user`, `user.save()`)
doit donc tourner dans `tenant_context(lieu)` (`AuthBillet/views_sso.py`). Même règle
pour le rattachement au lieu (`client_achat`). En test, `tenant_context`, pas
`schema_context` : `schema_context` pose un `FakeTenant`, et `get_or_create_user` lit
`connection.tenant`.

**16.4 — Un `cache.add()` qui sert de verrou ou d'usage unique passe par `caches["verrous"]`.**
Le cache par défaut a `ignore_exc=True` (`TiBillet/settings.py`). En panne de memcached,
`cache.add()` renvoie `False`, comme si la clé était déjà prise. Un verrou croirait
toujours qu'un autre le tient ; un ticket à usage unique serait toujours refusé comme
rejoué. Et rien n'arrive dans Sentry. L'alias `verrous` (même serveur, mêmes clés, sans
`ignore_exc`) lève une exception à la place. Usages : `onboard/views.py`,
`onboard/tasks.py`, `AuthBillet/sso.py` (ticket), `AuthBillet/connexion_par_code.py`
(délai entre deux envois). En test, effacer la clé par le même alias :
`caches["verrous"].delete(...)`.

**16.5 — `request.get_host()` garde le port, `request.tenant.domain_url` non.**
En dev, `lespass.tibillet.localhost:8080` est un hôte accepté, mais ce n'est pas une ligne
`Domain`. Le middleware de django-tenants retire le port et le `www.` avant de chercher le
`Domain` (`hostname_from_request`), puis pose `request.tenant.domain_url`. Pour comparer à
un `Domain` (domaine envoyé au guichet, domaine écrit dans un ticket), toujours
`request.tenant.domain_url`. `get_host()` sert seulement à contrôler une adresse de retour
(`url_has_allowed_host_and_scheme`).

### Webhooks : tester un envoi HTTP (2026-12-28)

**17.1 — Une fausse réponse incomplète fait croire qu'une redirection n'est pas suivie.**
Quand on remplace `requests.adapters.HTTPAdapter.send`, `requests` suit les redirections
comme en vrai. Il lit alors `reponse.request` et `reponse.url`. S'ils manquent, il lève une
erreur, que `appeler_un_webhook` attrape comme un appel raté : le test voit un seul appel et
passe, même sans protection. Parade : remplir ces deux champs (`reponse_http`,
`tests/pytest/test_webhooks_api.py`) et vérifier aussi qu'une redirection permise est suivie.

**17.2 — Une tâche Celery qui se relance (`self.retry`) ne se teste pas en l'appelant directement.**
`ma_tache(...)` et `ma_tache.apply(..., throw=True)` s'arrêtent au premier essai, avec
l'exception `Retry`. `ma_tache.apply(...)` fait tous les essais sur place, mais sans attendre
et sans montrer les erreurs. Parade : `ma_tache.apply(...).get()`, qui lève les erreurs, et un
test à part pour les attentes, où `retry` est remplacé
(`test_l_attente_avant_chaque_nouvel_essai`, `tests/pytest/test_webhooks_api.py`).

*Ce document est un commun numerique. Prenez-en soin !*
*This document is a digital common. Take care of it!*


