---
apply: always
---

# 🧪 Guide des Tests — Lespass (TiBillet) / Tests Guide

Ce document explique comment lancer les tests et où écrire les nouveaux.
Il est écrit pour être facile à comprendre, même si vous débutez.
*This document explains how to run the tests and where to write new ones.*

**À lire avant d'écrire un test : [`tests/PIEGES.md`](PIEGES.md)** (~80 pièges documentés).

Dernière mise à jour : 2026-07-12.

---

## 🤖 Skill agent IA — `TECH_DOC/SKILLS/tibillet-test/`

Le skill qui apprend à un agent (Claude Code) à **lancer et diagnostiquer** les tests de
ce projet vit dans **`TECH_DOC/SKILLS/tibillet-test/`**, avec tous les autres skills du
projet (voir `TECH_DOC/SKILLS/README.md`). Il porte l'arbre de décision des échecs typiques
(schémas `test_*` périmés, fuite de schéma multi-tenant, classes fragmentées par le tri de
collecte, `502` quand le serveur live est down) et la procédure de purge à froid.

**Si tu découvres un nouveau piège d'infra de test, mets `PIEGES.md` ET le skill à jour
dans le même commit.**

`.claude/` n'est jamais committé (outillage local). Chaque dev crée donc le lien une
fois, depuis la racine du dépôt :

```bash
mkdir -p .claude/skills
ln -sfn "$(pwd)/TECH_DOC/SKILLS/tibillet-test" .claude/skills/tibillet-test
```

Le lien doit être **absolu** (`$(pwd)/...`) : un lien relatif n'est pas résolu de façon
fiable par le chargeur de skills. Relancer Claude Code après création du lien.

---

## 🗺️ Les deux suites / The two suites

| Suite | Dossier | Outil | Durée | Rôle |
|---|---|---|---|---|
| **Backend DB-only** | `tests/pytest/` **et `booking/tests/`** | pytest | ~10 min à chaud, ~15 min à froid | Modèles, vues, API, validations serveur, moteur de réservation, **Stripe mocké** |
| **E2E navigateur** | `tests/e2e/` | Playwright **Python** | ~9 à 12 min | Validations JS, HTMX, admin Unfold, parcours complets, **Stripe réel** et **Fedow réel** |

**Durées mesurées le 2026-10-05 (3423 tests) :** à chaud (schémas `test_*` déjà là)
10 min 22 ; à froid (schémas `test_*` purgés, `test_modele` absent) 15 min 31. Avant le
clonage des schémas de test, le froid prenait ~50 min : chaque schéma dédié d'un
`FastTenantTestCase` rejouait toutes les migrations (~55 s). Il est maintenant copié depuis
le schéma modèle `test_modele` (`tests/pytest/schemas_clones.py`, PIEGES 14.1 à 14.4).
/ Measured: warm 10m22, cold 15m31 (was ~50 min before test schemas were cloned).

`make test` lance les deux dossiers de la suite backend. `booking/tests/` (moteur de
créneaux, fuseaux, validation d'une réservation) y a été ajouté le 2026-09-22 : hors de la
suite, il avait cassé sans que personne le voie (pièges 13.23).

**Tests du dépôt qui ne sont lancés par AUCUNE cible `make`** — c'est voulu ou à décider,
mais il faut le savoir :

| Dossier | Contenu | Pourquoi |
|---|---|---|
| `onboard/tests/` | ~74 tests du tunnel de création de lieu (conftest propre, base de dev réutilisée) | Ils consomment des lieux du pool `WAITING_CONFIG` : à lancer à la main, base au repos (`make test ARGS="onboard/tests/"`) |
| `tests/django_test/` | 4 tests en `django.test.TestCase` (commandes de gestion, API de ventes) | Écrits pour `manage.py test` : sous pytest, ils créeraient une base de test complète (migrations rejouées) |
| `controlvanne/Pi/tests/` | Tests matériels de la tireuse (lecteur NFC, débitmètre) | Tournent sur le Raspberry Pi, pas dans le conteneur |
| `fedow_connect/tests.py` | 1 test `TestCase` hérité | Même raison que `tests/django_test/` |

`BaseBillet/test_error_views.py` n'est PAS un fichier de tests : ce sont deux vues qui
lèvent une 404 et une 500 pour voir les gabarits d'erreur. Leurs noms commencent par
`test_`, donc pytest les collecterait si on lançait `pytest` à la racine du projet. Une
raison de plus de passer par `make`. Les autres `tests.py` d'applications
(`api_v2`, `crowds`, `controlvanne`, `MetaBillet`, `fedow_public`, `booking`) sont les
fichiers vides créés par Django.

> Pas de compteur de tests dans ce document : il change à chaque session et
> devient faux plus vite qu'on ne le corrige. Pour le nombre du jour :
> `pytest tests/pytest/ --collect-only -q | tail -1`.

L'ancienne suite TypeScript (`tests/playwright/`) a été **entièrement migrée
en Python puis supprimée le 2026-06-11** (42 specs → 0, dossier et outillage
Node/yarn retirés du projet).

Règle de décision / Decision rule:

- Ça teste du **Python / de la logique serveur** ? → `tests/pytest/` (50× plus rapide).
- Ça teste du **JS / HTMX / rendu navigateur** ? → `tests/e2e/` (Playwright Python).

---

## 🚀 Lancer les tests / Running the tests

Deux suites, via `make` : **Python et E2E, toujours avec Stripe réel**. Aucun test
n'est ignoré : ce qui ne peut pas tourner **échoue**. La logique (serveur live, clé API
de test, `stripe listen`) vit dans `scripts/lancer_tests.sh`.

```bash
make test          # PYTHON (~10 min à chaud, ~15 min à froid), Stripe réel compris
make e2e           # E2E (~14 min), parcours à webhook Stripe compris — `stripe listen` dans byobu
make e2e-visible   # E2E à SUIVRE DES YEUX : Chromium visible sur l'écran, ralenti, journal lisible
make help          # toutes les commandes, et la liste des familles E2E

# Cibler un fichier, un test, un marqueur (tout ARGS est passé à pytest) :
make test ARGS="tests/pytest/test_stripe_refund.py -k panier"
make test ARGS="tests/ --last-failed"          # seuls les échecs précédents
make test ARGS="tests/pytest/ -m integration"  # API v2 seulement
```

**Les tests Stripe tournent à chaque lancement.** Deux marqueurs :

| Marqueur | Suite | Ce qu'il exige | Sans lui |
|---|---|---|---|
| `stripe_reel` | `tests/pytest/` | l'API Stripe en mode test (réseau, clé `sk_test_`) | échec (clé refusée, réseau) |
| `stripe_listen` | `tests/e2e/` | en plus, `stripe listen` pour le webhook de confirmation | échec immédiat, qui nomme la cause |

**Tous les modes exigent le serveur live** : une partie des tests pytest l'appelle en
HTTP. Le script le vérifie avant de lancer (un `502` = runserver mort dans byobu).

**Ordre conseillé : les E2E AVANT pytest.** Les E2E créent de vraies ventes dans
le tenant de développement ; un test pytest qui compte largement peut en être
pollué. C'est déjà arrivé.

### Familles E2E : `make e2e-visible adhesion`

Chaque test E2E appartient à une ou plusieurs **familles** de fonctionnalités : `adhesion`,
`validation-manuelle`, `billetterie`, `panier`, `qrcode`, `caisse`, `caisse-composants`,
`monnaie`, `admin`, `crowds`, `explorer`, `site`. `make help` les liste avec leur description.

```bash
make e2e-visible adhesion            # toutes les façons d'adhérer, à suivre des yeux
make e2e-visible adhesion qrcode     # plusieurs familles : leurs tests s'additionnent
make e2e caisse                      # aussi en headless
```

- Les familles sont des **marqueurs pytest**, déclarés dans `pytest.ini` avec une
  description qui commence par « famille E2E — ». Le nom tapé prend des tirets, le
  marqueur des soulignés (`caisse-composants` → `caisse_composants`).
- Un test peut appartenir à plusieurs familles : une adhésion payée puis dépensée par QR
  code sort avec `adhesion` ET avec `qrcode`. `validation-manuelle` est incluse dans `adhesion`.
- `caisse` = la vraie caisse. `caisse-composants` = le JavaScript de la caisse sur une page
  fabriquée, sans serveur ni habillage (rapide, beaucoup de cas limites).
- **Tout nouveau test E2E porte au moins une famille** : `pytestmark = [pytest.mark.<famille>]`
  en tête du fichier, ou `@pytest.mark.<famille>` sur le test. Sinon la collecte s'arrête
  en erreur (`tests/e2e/conftest.py`, `pytest_collection_modifyitems`) et nomme les tests
  sans famille. Une faute de frappe dans un marqueur arrête aussi la collecte (`--strict-markers`).
- Nouvelle famille : une ligne dans `pytest.ini`. `make help` et `make e2e-visible <famille>`
  la prennent tout de suite.
- Un mot inconnu (`make e2e-visible adhesio`) arrête `make` avant de lancer quoi que ce soit.

### Familles pytest : `make test impression`

Une famille pytest se lance avec `make test`. Son journal s'affiche en direct.

```bash
make test impression    # tous les tickets et les commandes, de la vente au papier
```

- Chaque scénario s'annonce (« ▶ SCÉNARIO 7 — Burger en cuisine, bière au bar »), puis les
  tickets sortent en texte, encadrés, avec le nom de l'imprimante (imprimante Mock).
- Nouvelle famille : un marqueur dans `pytest.ini`, dont la description commence par
  « famille pytest — », et `pytestmark = pytest.mark.<famille>` en tête des fichiers.

### Suivre les E2E des yeux : `make e2e-visible`

Les tests tournent toujours dans le conteneur, mais pilotent une fenêtre Chromium
**visible sur l'écran de l'hôte**, ralentie pour qu'un humain suive. Le journal donne,
pour chaque test, les pages visitées, les envois (POST, HTMX), les réponses en erreur
et les erreurs JavaScript ; il est aussi écrit dans `tests/e2e/artefacts/supervision.log`.

```bash
make e2e-visible adhesion                               # une famille (voir make help)
make e2e-visible ARGS="tests/e2e/test_panier_flow.py"   # un fichier
make e2e-visible LENTEUR=1500 ARGS="-k adhesion"        # plus lent (ms par action, 800 par défaut)
```

```
▶ tests/e2e/test_membership_manual_validation.py::…::test_request_and_approve_membership
  → page     /memberships/
  → GET      /memberships/<uuid>/ (htmx)
  → POST     /memberships/ (htmx)
  ⚠ erreur JS  Cannot read properties of null (reading 'addEventListener')
✔ PASSED (30 s)
```

Comment : le script lance sur l'hôte `npx playwright@1.65.1 run-server` (même version que le
conteneur), à l'écoute de l'adresse Docker de l'hôte seulement (`172.17.0.1:3999`), et
l'arrête à la fin. La fixture `browser` (`tests/e2e/conftest.py`) s'y connecte au lieu de
lancer un Chromium headless. Premier lancement, sur l'hôte :

```bash
npx -y playwright@1.65.1 install chromium
# Ubuntu 26.04, pas encore reconnu par Playwright (le script pose la même variable) :
PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=ubuntu24.04-x64 npx -y playwright@1.65.1 install chromium
```

Seule la page de la fixture `page` est journalisée : un test qui ouvre lui-même un autre
contexte navigateur s'affiche à l'écran, mais n'écrit rien dans le journal.

### Prérequis E2E / E2E prerequisites

1. Le serveur Django tourne (Traefik, `https://lespass.tibillet.localhost/`).
   Diagnostic en 5 secondes s'il y a un doute — un `502` veut dire qu'il est mort
   et que les échecs ne viennent pas de vous (cf. `PIEGES.md` 9.111) :
   ```bash
   curl -sk -o /dev/null -w "%{http_code}\n" https://lespass.tibillet.localhost/
   ```
2. `.env` contient `ADMIN_EMAIL` et `E2E_TEST_TOKEN` (déjà le cas en dev).
3. Chromium Playwright est **dans l'image de dev** (`dockerfile`, argument
   `AVEC_LE_DEV=1`) : rien à installer, même après un `docker compose down` / `up`.
   S'il manque, l'image est ancienne : `docker compose build lespass_django`.
4. Celery tourne, sous supervisor dans `lespass_django` (`start_dev.sh`) : les
   récompenses en monnaie partent par `.delay()`. Sans worker, elles ne sont **jamais**
   versées — et rien ne le dit. Vérifier :
   `docker exec lespass_django supervisorctl -c /DjangoFiles/supervisor/supervisord_dev.conf status`.

### Les tests Stripe réel en détail

Les marqueurs `stripe_reel` et `stripe_listen` sont déclarés dans `pytest.ini`
(**pas** dans `pyproject.toml` — un marqueur déclaré là y est inerte).

- `stripe_reel` (pytest) : paiements et remboursements réels en mode test, sans
  navigateur. Outils : `tests/stripe_reel.py` (clé de test obligatoire, paiement par
  carte de test, lecture des remboursements) et `tests/pytest/fabriques_reservation.py`
  (réservation payée avec ou sans panier, `compte_stripe_reel=`). Voir `PIEGES.md` 12.18.
- `stripe_listen` (E2E) : parcours qui ne s'achèvent que sur un webhook Stripe —
  recharge en monnaie fédérée, validation manuelle d'adhésion, renouvellement
  d'abonnement. `stripe listen` tourne sur l'hôte, dans byobu.

Deux choses à savoir :

- **`make e2e` regarde si `stripe listen` tourne, au lancement.** Le conteneur ne voit
  pas les processus de l'hôte : le script le vérifie, et le dit aux tests par
  `STRIPE_LISTEN=1` ou `0`. S'il manque, le run continue, mais chaque test
  `stripe_listen` **échoue** dès sa préparation avec la vraie cause
  (`pytest_runtest_setup`, `tests/e2e/conftest.py`). Vérification :
  ```bash
  pgrep -af "stripe listen.*/api/webhook_stripe/"   # rien = CLI mort
  ```
- **Un processus vivant ne prouve pas qu'il écoute.** Un `stripe listen` relancé peut
  tourner sans plus rien transmettre (vu le 2026-09-26 : aucun événement reçu après sa
  relance). Le volet byobu doit afficher des lignes `-->` / `<--` pendant les tests ;
  sinon, relancer le CLI, voire `stripe login` (ses clés expirent).

### Faire passer un mois : les horloges de test Stripe

`test_renouvellement_adhesion_recurrente.py` vérifie qu'une adhésion mensuelle
reverse bien sa récompense **à chaque échéance**. Pour ne pas attendre un mois,
le client Stripe est rattaché à une `TestClock` que le test avance de 35 jours (la facture de renouvellement reste 72 h en brouillon) :

```python
horloge = stripe.test_helpers.TestClock.create(frozen_time=int(time.time()), ...)
client  = stripe.Customer.create(email=..., test_clock=horloge.id, ...)
# ... puis, plus tard :
stripe.test_helpers.TestClock.advance(horloge.id,
                                      frozen_time=h.frozen_time + 35 * 24 * 3600, ...)
```

Stripe émet alors une **vraie** facture, prélève **vraiment** la carte de test et
envoie un **vrai** `invoice.paid` — rien n'est simulé côté Lespass.

Trois pièges, tous payés :

1. **Un client sans moyen de paiement par défaut** fait échouer chaque échéance
   (`invoice.payment_failed` en boucle, puis suppression de l'abonnement).
   Attacher `pm_card_visa` **et** le désigner dans `invoice_settings`.
2. **La première facture ne déclenche rien** : elle porte
   `billing_reason='subscription_create'`, que le webhook ignore volontairement.
   Seul le deuxième cycle est un renouvellement.
3. **`advance` est asynchrone.** Attendre que l'horloge repasse `ready` avant de
   conclure, sinon on conclut sur un cycle qui n'a pas encore eu lieu.

Le teardown supprime l'horloge, ce qui emporte le client et l'abonnement.

### Carte Stripe de test / Stripe test card

`4242 4242 4242 4242`, nom `Douglas Adams`, date `12/42`, code `424`.

---

## 🔑 Le login instantané E2E / Instant E2E login

Les tests E2E Python ne passent **pas** par le formulaire de connexion.
La fixture `login_as(page, email)` appelle l'endpoint de test
`POST /api/user/__test_only__/force_login/` qui pose un cookie de session
en ~100 ms (au lieu de ~5 s par le flow UI).

Sécurité — triple garde-fou (voir `AuthBillet/views_test_only.py`) :

1. `settings.DEBUG` doit valoir `True` ;
2. la variable d'env `E2E_TEST_TOKEN` doit être définie côté serveur ;
3. le header `X-Test-Token` doit correspondre (comparaison constant-time).

Sinon : réponse 404 silencieuse. L'endpoint n'est **jamais** monté en production.

---

## 🎭 Politique Stripe / Stripe policy

Même politique que la V2 (`lespass-main`) :

- **La logique de paiement se teste en pytest avec `mock_stripe`**
  (fixture du `tests/pytest/conftest.py`) : adhésions, réservations, crowds,
  prix libre, validation manuelle, tokens SSA — zéro réseau.
- **Quelques parcours E2E réels** vérifient qu'un vrai `checkout.stripe.com`
  aboutit : les smoke (`test_stripe_smoke.py`), et les parcours marqués
  `stripe_listen` qui vont jusqu'au webhook de confirmation.
- On n'ajoute **pas** de nouveau parcours Stripe réel sans bonne raison :
  chaque checkout réel coûte ~30 s à chaque run.

**Ce qu'un mock ne peut pas prouver.** Un service simulé accepte ce qu'on lui
envoie ; il ne dit rien du contrat réel. C'est le Fedow **réel** qui a révélé
qu'une recharge exige `ligne_article_uuid` dans ses métadonnées — un contrat que
personne n'avait écrit ailleurs que dans le code d'un appelant. Même logique côté
Stripe : les mocks couvrent la logique métier, les parcours réels couvrent le
contrat.

Flow mock en 3 étapes (voir PIEGES.md 9.19) :
POST formulaire → vérifier `mock_stripe.mock_create.called` → simuler le
retour avec `paiement.update_checkout_status()`.

### Ce qui parle aux services RÉELS

| Fichier | Service réel | Marqueur |
|---|---|---|
| `test_parcours_fedow_reel.py` | Fedow (+ Stripe pour la recharge fédérée) | partiel |
| `test_recharge_pos_puis_qrcode.py` | Fedow | — |
| `test_recompense_au_scan_puis_qrcode.py` | Fedow | — |
| `test_adhesion_recompense_puis_qrcode.py` | Fedow | — |
| `test_renouvellement_adhesion_recurrente.py` | Fedow + Stripe (horloge de test) | `stripe_listen` |
| `test_stripe_smoke.py` | Stripe | — |
| `test_membership_manual_validation_stripe.py` | Stripe (webhook) | `stripe_listen` |

**Ces tests ne s'annulent pas.** Une vente débite un vrai portefeuille, une remise
en banque vide celui du lieu, une récompense émet de la monnaie. Le Fedow n'a pas
de marche arrière : à lancer sur un environnement de développement dont on accepte
qu'il soit remué.

---

## ✍️ Écrire un nouveau test / Writing a new test

Règles d'or / Golden rules:

1. **Atomique** — un test vérifie une seule chose.
2. **Noms verbeux** — pas d'abréviations.
3. **Commentaires bilingues FR/EN** (FALC).
4. **DB dev partagée, pas de rollback** : noms suffixés (`uuid4().hex[:8]`),
   assertions en **delta** (jamais de total absolu — piège 9.60),
   nettoyage en fin de test quand c'est possible.
5. **`data-testid`** sur tout élément ciblé par un test E2E.
6. Deux `conftest.py` séparés (`tests/pytest/` et `tests/e2e/`) —
   ne pas créer de conftest racine.

Fixtures déjà disponibles / Available fixtures:

- `tests/pytest/conftest.py` : `api_client`, `auth_headers`, `admin_user`,
  `admin_client`, `tenant`, `mock_stripe`.
- `tests/e2e/conftest.py` : `page`, `login_as`, `login_as_admin`,
  `login_as_admin_on_subdomain`, `create_event`, `create_product`,
  `django_shell`, `setup_test_data`, `fill_stripe_card`.

---

## 🔄 Migration TypeScript → Python (TERMINÉE le 2026-06-11)

L'ancienne suite `tests/playwright/` (TypeScript, 42 specs) a été entièrement
remplacée par `tests/e2e/` (Python), sur le modèle de la V2, puis supprimée.
Table de correspondance (pour retrouver un ancien spec dans l'historique git) :

| Ancien spec TS | Remplacé par |
|---|---|
| 18-reservation-validations | `tests/e2e/test_reservation_validations.py` |
| 20-membership-validations | `tests/e2e/test_membership_validations.py` |
| 28-numeric-overflow-validation | `tests/e2e/test_numeric_overflow_validation.py` |
| 08, 12 (adhésion + form dynamique) | fusionnés dans le spec TS 27 + pytest mock |
| 09, 10 (réservations Stripe) | `test_stripe_reservation.py` (mock) + smoke E2E |
| 11, 13, 15, 42 (adhésions Stripe) | `test_stripe_membership_*.py` (mock) + smoke E2E |
| 44 (crowds Stripe) | `test_stripe_crowds.py` (mock) |
| 01-login | `tests/e2e/test_login.py` |
| 02-admin-configuration | `tests/e2e/test_admin_configuration.py` |
| 16-user-account-summary | `tests/e2e/test_user_account_summary.py` |
| 19-reservation-limits | `tests/e2e/test_reservation_limits.py` |
| 21-membership-account-states | `tests/e2e/test_membership_account_states.py` |
| 23-crowds-participation | `tests/e2e/test_crowds_participation.py` |
| 24-crowds-summary | `tests/e2e/test_crowds_summary.py` |
| 99-theme_language | `tests/e2e/test_theme_language.py` |
| 26, 32, 33, 34, 35 (admin adhésions) | `test_admin_membership_custom_form_edit.py`, `test_admin_credit_note.py`, `test_admin_ajouter_paiement.py`, `test_admin_cancel_membership.py`, `test_admin_membership_list_status.py` |
| 37, 38 (adhésions obligatoires) | `test_admin_adhesions_obligatoires_m2m.py`, `test_event_adhesion_obligatoire_check.py` |
| 39-admin-reservation-cancel | `test_admin_reservation_cancel.py` |
| 03-07, 14 (produits adhésion admin) | `test_memberships_admin_create.py`, `test_membership_recurring_create.py`, `test_membership_validation_product.py`, `test_membership_amap.py`, `test_membership_fix_solidaire.py`, `test_membership_manual_validation.py` |
| 17, 22, 27, 36, 43 (parcours adhésion) | `test_membership_free_price_multi.py`, `test_membership_recurring_cancel.py`, `test_membership_dynamic_form_full_cycle.py`, `test_sepa_duplicate_protection.py`, `test_membership_manual_validation_stripe.py` |

| 25-product-duplication-complex | `test_product_duplication_complex.py` |
| 29-event-quick-create-duplicate | `test_event_quick_create_duplicate.py` |
| 40-explorer-markers-per-pa | `test_explorer_markers_per_pa.py` |

Historique complet de la migration : `TECH_DOC/SESSIONS/TESTS/` (CHANTIER-01 à 05).

---

## 📁 Dossiers annexes / Other folders

| Dossier | Contenu |
|---|---|
| `tests/scripts/` | `setup_test_data.py` — utilisé par la fixture `setup_test_data` du conftest e2e |
| `tests/stress/` | Tests de charge ponctuels, hors suite |
| `tests/django_test/` | ⚠️ Legacy, partiellement rouge, à vider (voir PLAN_SIMPLIFICATION.md) |
| `tests/PIEGES.md` | ~80 pièges documentés — **à lire avant d'écrire un test** |
