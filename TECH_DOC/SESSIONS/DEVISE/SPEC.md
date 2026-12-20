# Chantier 01 — Symbole de la devise du lieu à l'affichage — Plan d'implémentation

> **Pour les agents :** sous-skill requis : `superpowers:subagent-driven-development` (recommandé) ou `superpowers:executing-plans`. Les étapes utilisent des cases `- [ ]`.
> **Règle git :** aucun agent ne commit. L'étape « Commit » de chaque tâche = proposer le message dans le rapport, puis s'arrêter.

**But :** chaque montant affiché porte le symbole de la devise réglée dans l'admin du lieu
(`Configuration.currency_code`), au lieu du `€` écrit en dur.

**Architecture :** un petit module `BaseBillet/devise.py` donne le symbole à partir du code
(table courte, sinon le code lui-même). Les filtres de montant existants et une balise
`{% symbole_devise %}` l'utilisent. Ensuite, on remplace le `€` en dur, zone par zone.
Un test « garde-fou » empêche le retour d'un `€` en dur dans les gabarits et le JS.

**Stack :** Django 4 + django-tenants + django-solo (cache `default`, clés par tenant),
gabarits Django, HTMX, JS vanilla, pytest.

**Spec :** ce fichier (sections « Constat » et « Décisions »).

---

## Constat (2026-12-20)

- `Configuration.currency_code` (`BaseBillet/models.py:834`) : `CharField(max_length=3, default="EUR")`.
  **Vérifié dans le navigateur :** modifiable dans l'admin, **Paramètres → onglet Réglages →
  « Code devise\* »**. C'est un `<input type="text" maxlength="3">`, actif, pas en lecture seule.
  Texte libre : aucune liste, aucune validation ISO.
- Aujourd'hui, ce champ ne sert qu'à Stripe (`BaseBillet/models.py:3713`, `kiosk/models.py:228`).
- Le `€` est écrit en dur :
  - **155** fois dans 62 gabarits HTML (121 directement, 34 à l'intérieur de `{% translate %}`) ;
  - environ **200** lignes Python visibles (hors commentaires) ;
  - 4 fichiers JS ;
  - **32** msgid du `.po`.
- Filtres déjà en place : `|euros` (129 usages, 16 fichiers), `|cents_to_euros` (12),
  `|cents_to_asset` (7), `|montant_dans_la_monnaie` (15). Côté caisse : `CURRENCY_DATA`
  (25 usages, 2 fichiers), lu par les gabarits via `currency_data.symbol` (42 usages, 16 fichiers).
- Le cache de `get_solo()` est déjà propre à chaque tenant (`KEY_FUNCTION = django_tenants.cache.make_key`).
  Appeler `Configuration.get_solo()` à chaque montant ne coûte donc pas une requête SQL.

## Décisions

1. **Seul le symbole change.** Format des nombres inchangé : virgule décimale, espace insécable
   pour les milliers, symbole APRÈS le nombre (`12,50 $`, `1 200,00 UM`). Les calculs ne
   changent pas : toujours en centimes, toujours divisés par 100.
2. **Table de symboles courte** dans `BaseBillet/devise.py` :
   `EUR → €`, `USD → $`, `GBP → £`, `MRU → UM`, `XOF → FCFA`, `XAF → FCFA`, `XPF → F CFP`.
   Code absent de la table → on affiche le code lui-même (`CHF`, `CAD`…). Pas de Babel : il
   n'est pas installé, et la table suffit.
3. Le code saisi est **normalisé à la lecture** (`strip().upper()`) : `" usd"` affiche `$`.
   L'admin n'est pas modifié dans ce chantier (voir « Questions ouvertes »).
4. **Schéma `public`** (pas de lieu, pas de `Configuration`) → `EUR`. C'est la devise du réseau.
   Ce n'est pas un garde-fou : la règle s'applique au schéma public.
5. **Une monnaie Fedow garde SON code** (`asset.currency_code`). La monnaie fédérée `FED`
   (EUR) reste en `€` dans un lieu en `MRU`. Seuls les montants SANS monnaie (prix, ventes,
   espèces, CB) prennent la devise du lieu.
6. **Tickets imprimés :** on imprime le **code** (`MRU`), pas le symbole. Aujourd'hui, ils
   impriment déjà `"EUR"` en texte, parce que la page de codes de l'imprimante n'a pas tous
   les glyphes.
7. **Une seule balise** pour les gabarits : `{% symbole_devise %}` (simple_tag). Elle
   fonctionne avec ou sans `request`, donc aussi dans les mails rendus par Celery et dans les
   PDF. Pas de context processor : il ne tourne pas dans `render_to_string` sans `request`.
8. Les noms des filtres existants restent (`euros`, `cents_to_euros`) : les renommer toucherait
   150 lignes sans rien apporter à l'écran.
9. **Textes traduisibles** : `€` dans un msgid → variable (`%(symbole)s` en Python,
   `{{ symbole }}` en `{% blocktrans %}`). Les msgid changent : **le mainteneur lance le
   workflow i18n**. Aucun agent ne lance `makemessages` ni `compilemessages`.

## Hors périmètre

- Devises sans décimales (XOF côté Stripe, JPY) : les calculs restent en centièmes.
- Format des nombres selon la langue (`$1,234.50`).
- Données qui portent un code et non un affichage : FEC et exports comptables (`"EUR"`),
  `priceCurrency` du JSON-LD (`pages/templatetags/pages_tags.py:511`, `seo/views.py:266`),
  API v2 (`api_v2/serializers.py`, `api_v2/views.py`), Stripe.
- L'observatoire du réseau (`seo/static/seo/observatoire.js`, `seo/views_observatoire.py`) :
  ce sont des chiffres de tout le réseau, en euros.
- Le simulateur de tireuse `controlvanne/static/controlvanne/js/simu_pi.js` (outil de dev).
- Les commandes de données de démo et de test (`demo_data*.py`, `create_test_pos_data.py`,
  `create_booking_fixtures.py`) et les fichiers `.md`.

## Questions ouvertes (au mainteneur, avant la tâche 1)

- **Q1.** Faut-il transformer `currency_code` en liste de choix (EUR, USD, MRU…) dans l'admin ?
  Aujourd'hui, une faute de frappe (`EUO`) s'affiche telle quelle et casse Stripe. C'est un
  petit ajout, mais il sort de « l'affichage seul ».
- **Q2.** Les symboles de la table conviennent-ils (`UM` pour l'ouguiya, `FCFA`, `F CFP`) ?

## Global Constraints

- FALC : noms verbeux, commentaires bilingues FR puis `/ EN`, au présent (skill `djc`).
- Textes source en français ; pas de `makemessages` / `compilemessages`.
- Jamais `ruff format` sur un fichier existant ; `ruff check --fix` seulement sur `devise.py` (neuf).
- Tests : `ulimit -v 8000000; timeout 600 docker exec lespass_django poetry run pytest <fichier> -v`.
  Seulement les fichiers ciblés : la suite complète se lance avec l'accord du mainteneur.
- Toute modification de `<app>/static/` se fait dans l'app, jamais dans `www/static/`.

## Review Focus

1. **Mail envoyé par Celery** (pas de `request`) dans un lieu en `USD` → le mail montre `$`.
   Test en tâche 2 (rendu de `emails/buy_confirmation.html` par `render_to_string` sans request).
2. **Code saisi en minuscules avec des espaces** (`" usd "`) → `$`. Test en tâche 1.
3. **Rendu dans le schéma `public`** → `€`, sans `ProgrammingError`. Test en tâche 1.
4. **Lieu en `MRU`, carte avec de la monnaie fédérée `FED`** → le solde FED reste en `€`,
   un prix d'article s'affiche en `UM`. Test en tâche 2 (`cents_to_asset`).
5. **Panier vide à la caisse** → le total affiche le symbole du lieu, pas `€` (JS
   `additionMajTotal`). Vérification dans Chrome en tâche 3.

---

## Tâche 1 : module `BaseBillet/devise.py`

**Fichiers :**
- Créer : `BaseBillet/devise.py`
- Test : `tests/pytest/test_devise_affichage.py`

**Interfaces — produit :**
- `symbole_de_la_devise(code_devise: str) -> str` — table de la décision 2, normalisation
  `strip().upper()`, code inconnu → code normalisé, chaîne vide ou `None` → `"€"`.
- `code_devise_du_lieu() -> str` — `"EUR"` si `connection.schema_name == "public"`, sinon
  `Configuration.get_solo().currency_code.strip().upper()`.
- `symbole_devise_du_lieu() -> str` — `symbole_de_la_devise(code_devise_du_lieu())`.

- [ ] **Étape 1 : écrire les tests qui échouent**
  - `test_symbole_euro` : `symbole_de_la_devise("EUR") == "€"`
  - `test_symbole_dollar_et_ouguiya` : `"USD" → "$"`, `"MRU" → "UM"`, `"XOF" → "FCFA"`
  - `test_code_inconnu_affiche_le_code` : `"CHF" → "CHF"`
  - `test_code_normalise` : `" usd " → "$"`
  - `test_symbole_du_lieu_suit_la_configuration` : dans `tenant_context` (pas
    `schema_context`, cf. `tests/PIEGES.md`), `currency_code = "USD"` puis `save()` →
    `symbole_devise_du_lieu() == "$"`. Remettre `"EUR"` en fin de test (`try/finally`).
  - `test_schema_public_donne_euro` : dans `schema_context("public")` →
    `code_devise_du_lieu() == "EUR"`.
- [ ] **Étape 2 : lancer les tests, constater l'échec** (`ModuleNotFoundError: BaseBillet.devise`).
- [ ] **Étape 3 : écrire `BaseBillet/devise.py`** avec les trois fonctions. La table est un
  dict de module `SYMBOLES_DES_DEVISES`.
- [ ] **Étape 4 : relancer, tout passe.** Puis `ruff check --fix` et `ruff format` sur
  `BaseBillet/devise.py` uniquement (c'est un fichier neuf).
- [ ] **Étape 5 : vérifier par mutation.** Changer `"UM"` en `"XX"` → le test échoue ;
  remettre `"UM"`.
- [ ] **Étape 6 : proposer le message de commit** `feat(devise): symbole de la devise du lieu`.

## Tâche 2 : filtres de montant et balise `{% symbole_devise %}`

**Fichiers :**
- Modifier : `BaseBillet/templatetags/billet_filters.py` (`_SYMBOLES_DEVISE` supprimé,
  `cents_to_euros`, `cents_to_asset`)
- Modifier : `laboutik/templatetags/laboutik_filters.py` (`euros`, `montant_dans_la_monnaie`)
- Test : `tests/pytest/test_devise_affichage.py`

**Interfaces — consomme :** tâche 1. **Produit :**
- `{% symbole_devise %}`, simple_tag enregistré dans `billet_filters` **et** dans
  `laboutik_filters`. Les gabarits de caisse n'ont ainsi pas besoin d'un `{% load %}` de plus.
- `cents_to_euros(centimes)` et `euros(centimes)` → symbole du lieu.
- `cents_to_asset(centimes, asset)` → `symbole_de_la_devise(asset.currency_code)` ;
  `asset=None` → symbole du lieu.
- `montant_dans_la_monnaie(centimes, "")` → symbole du lieu ; avec un nom de monnaie → ce nom.

- [ ] **Étape 1 : tests qui échouent** (lieu réglé en `USD` dans chaque test, remis à `EUR` à la fin)
  - `test_filtre_cents_to_euros_en_dollars` : `cents_to_euros(12750) == "127,50 $"`
  - `test_filtre_euros_caisse_en_dollars` : même attente avec le filtre `euros` de laboutik
  - `test_cents_to_asset_garde_la_monnaie_de_l_asset` : lieu en `MRU`, asset `currency_code="EUR"`
    → `"…€"` ; `asset=None` → `"…UM"`
  - `test_balise_symbole_devise` : `Template("{% load billet_filters %}{% symbole_devise %}")`
    rendu sans request → `"$"`
  - `test_mail_sans_request_en_dollars` : `render_to_string("emails/buy_confirmation.html", contexte_minimal)`
    contient `$` et pas `€`. Ce test passe au rouge tant que la tâche 4 n'a pas traité ce
    gabarit : le marquer `xfail(strict=True)` ici, et retirer le `xfail` en tâche 4.
- [ ] **Étape 2 : lancer, constater l'échec.**
- [ ] **Étape 3 : modifier les filtres et ajouter la balise.**
- [ ] **Étape 4 : relancer ces tests, puis les tests existants des filtres**
  (`rg -l "billet_filters|laboutik_filters" tests/pytest`). Avec un lieu en `EUR`, ils
  doivent rester verts sans aucune modification.
- [ ] **Étape 5 : proposer le message** `feat(devise): les filtres de montant suivent la devise du lieu`.

## Tâche 3 : caisse LaBoutik

**Fichiers :**
- Modifier : `laboutik/views.py` (`CURRENCY_DATA` l.311 et ses 25 usages ; `_unite_du_tarif` l.~800 ;
  `_currency_data_du_panier` l.3394)
- Modifier : les gabarits `laboutik/templates/` qui contiennent `€` (`rg -l "€" laboutik/templates`)
- Modifier : `laboutik/static/js/addition.js` (symbole par défaut du panier vide)
- Modifier : `laboutik/printing/formatters.py` l.209-210, `escpos_builder.py`, `sunmi_inner.py`
  (unité par défaut `"EUR"` → `code_devise_du_lieu()`, décision 6)
- Modifier : `laboutik/affichage_des_ventes.py`, `laboutik/services_table.py`, `laboutik/reports.py`
  (chaînes visibles uniquement)
- Test : `tests/pytest/test_devise_affichage.py`

**Interfaces — produit :** `_currency_data_du_lieu() -> dict` dans `laboutik/views.py`, de même
forme que `CURRENCY_DATA` : `{"cc": code_devise_du_lieu(), "symbol": symbole_devise_du_lieu(),
"name": code}`. La constante disparaît : une constante de module serait figée au premier tenant.

- [ ] **Étape 1 : test qui échoue** — `test_point_de_vente_affiche_le_symbole_du_lieu` : lieu
  en `USD`, GET sur l'écran du point de vente avec le client de test admin existant (voir les
  fixtures de `tests/pytest/conftest.py`) → la réponse contient `$`.
- [ ] **Étape 2 : lancer, constater l'échec.**
- [ ] **Étape 3 : remplacer `CURRENCY_DATA`, les `€` des gabarits (`{% symbole_devise %}`),
  l'unité des tickets.** Côté JS : le symbole du panier vide est lu dans un `data-symbole-devise`
  posé par le gabarit sur `#addition-total-affiche`. Aucune logique en JS.
- [ ] **Étape 4 : relancer ce test, puis les tests pytest `laboutik`**
  (`rg -l laboutik tests/pytest`).
- [ ] **Étape 5 : vérifier dans Chrome** (`https://lespass.tibillet.localhost/`), lieu passé en
  `USD` dans l'admin : tuiles, panier vide (Review Focus 5), écran de paiement, clôture.
  Puis remettre `EUR`.
- [ ] **Étape 6 : proposer le message** `feat(laboutik): la caisse affiche la devise du lieu`.

## Tâche 4 : pages publiques, mails, PDF, borne, tireuse

**Fichiers :** tous les gabarits HTML avec `€` hors `laboutik/` et `Administration/` :
`BaseBillet/templates/` (dont `emails/`, `invoice/`), `ApiBillet/templates/ticket/`,
`pages/templates/`, `booking/templates/`, `crowds/`, `fedow_public/`, `kiosk/templates/`,
`controlvanne/templates/`. Plus :
- `kiosk/static/kiosk/js/main.js` l.241, 256 → lire `data-symbole-devise` posé par le gabarit ;
- `BaseBillet/templates/fonctionnel/qrcode_scan_pay/generator.html:198`
  (`currency:'EUR'` → code lu dans un `data-code-devise`) ;
- Python visible : `BaseBillet/tasks.py`, `BaseBillet/models.py`, `BaseBillet/views.py`,
  `BaseBillet/services_libelle_prix.py`, `BaseBillet/validators.py`, `booking/montants.py`,
  `booking/views.py`, `booking/tasks.py`, `crowds/models.py`, `crowds/tasks.py`,
  `newsletter/collecte.py`, `controlvanne/ws_payloads.py`, `controlvanne/billing.py`.
- Test : `tests/pytest/test_devise_affichage.py`

- [ ] **Étape 1 : retirer le `xfail` de `test_mail_sans_request_en_dollars`** et ajouter
  `test_page_evenement_en_dollars` : lieu en `USD`, GET d'une page d'évènement payant → `$` et
  pas `€`.
- [ ] **Étape 2 : lancer, constater l'échec.**
- [ ] **Étape 3 : remplacer.** Règles :
  - `{{ x }} €` → `{{ x }} {% symbole_devise %}` ;
  - `{% translate "… €" %}` → `{% symbole_devise as symbole %}{% blocktrans %}… {{ symbole }}{% endblocktrans %}` ;
  - Python : `_("… %(montant)s €")` → `_("… %(montant)s %(symbole)s")`, avec
    `symbole=symbole_devise_du_lieu()`.
- [ ] **Étape 4 : relancer ce fichier de test, puis les tests pytest des apps touchées.**
- [ ] **Étape 5 : vérifier dans Chrome** en `USD` : page évènement, panier, adhésion, Mon espace,
  borne (`/kiosk`). Puis remettre `EUR`.
- [ ] **Étape 6 : proposer le message** `feat(devise): pages publiques, mails et borne dans la devise du lieu`.

## Tâche 5 : admin et comptabilité affichée

**Fichiers :**
- Gabarits : `Administration/templates/` (`rg -l "€" Administration/templates`)
- Python : `Administration/admin_tenant.py`, `Administration/admin/products.py`,
  `Administration/admin/laboutik.py`, `Administration/admin/prices.py`,
  `Administration/admin/resources.py`, `Administration/admin/tableau_de_bord.py`,
  `Administration/recap_quotidien.py`, `fedow_core/admin.py`, `comptabilite/presentation.py`,
  `comptabilite/excel_export.py`, `comptabilite/csv_export.py`, `comptabilite/balance.py`,
  `comptabilite/rapport.py`, `comptabilite/ventes_a_facturer.py`
- JS : `Administration/static/admin/js/reservation_price_autofill.js:71` → `data-symbole-devise`
  sur le champ
- Charger le skill `unfold` avant de toucher l'admin.

- [ ] **Étape 1 : test qui échoue** — `test_rapport_de_cloture_en_dollars` : lieu en `USD`,
  rendu du rapport de clôture (`comptabilite/presentation.py`) → `$` et pas `€`.
- [ ] **Étape 2 : lancer, constater l'échec.**
- [ ] **Étape 3 : remplacer** (mêmes règles qu'en tâche 4). Les codes de données (`"EUR"` du
  FEC, comparaisons `unite != "EUR"` dans `admin_tenant.py:2719,2841`) ne changent pas.
- [ ] **Étape 4 : relancer, puis les tests pytest `comptabilite` et `Administration`.**
- [ ] **Étape 5 : vérifier dans Chrome** en `USD` : tableau de bord, liste des ventes, balance,
  formulaire de réservation admin. Puis remettre `EUR`.
- [ ] **Étape 6 : proposer le message** `feat(admin): l'admin affiche la devise du lieu`.

## Tâche 6 : test garde-fou, CHANGELOG, doc

**Fichiers :**
- Créer : `tests/pytest/test_pas_de_symbole_euro_en_dur.py`
- Créer : `CHANGELOG/2026-12-20-symbole-devise-du-lieu.md` + `CHANGELOG/images/2026-12-20-symbole-devise-du-lieu/`

- [ ] **Étape 1 : écrire le garde-fou** `test_aucun_euro_en_dur_dans_les_gabarits_et_le_js`.
  Il parcourt les `*.html` sous `*/templates/` et les `*.js` sous `*/static/`. Il exclut
  `www/`, `TECH_DOC/`, `node_modules/`, `*.min.js`, plus une liste d'exceptions nommée :
  `seo/static/seo/observatoire.js`, `controlvanne/static/controlvanne/js/simu_pi.js`. Il retire
  les commentaires (`<!-- -->`, `{# #}`, `{% comment %}`, `//`, `/* */`), puis échoue sur
  tout `€`, `&euro;` ou `\u20ac` restant. Le message d'échec liste `fichier:ligne`.
- [ ] **Étape 2 : le lancer.** Il doit passer après les tâches 3 à 5. S'il échoue, traiter les
  fichiers listés.
- [ ] **Étape 3 : mutation.** Ajouter un `€` dans un gabarit → le test échoue ; le retirer.
- [ ] **Étape 4 : CHANGELOG** au format du skill `djc` : migration « Non », captures en `USD`
  (page évènement + caisse), page de doc des réglages du lieu sur doc.tibillet.coop, avec la
  section `### Documentation`. Signaler : **N msgid modifiés, le workflow i18n est à lancer.**
- [ ] **Étape 5 : relecture Fable** de ce SPEC.md et du diff (consigne du mainteneur).
- [ ] **Étape 6 : proposer le message** `test(devise): garde-fou contre le symbole euro en dur`.
  Demander au mainteneur l'accord pour la suite complète.
