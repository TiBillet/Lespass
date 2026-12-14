# CHANTIER 01 — Ne plus servir de pages depuis le schéma `public` : le tenant LANDING

**Date :** 2026-11-29
**Statut :** Étude relue (relecture adversariale par un agent Fable 5.2). **À reprendre après la fusion du chantier OTP** (guichet SSO).
**Branche de référence :** `masto-insta`, commit `269a3a4a`. Les références `OTP:fichier:ligne` sont lues sur la branche `OTP`. Les numéros de ligne bougeront : les revérifier à la reprise.

---

## 1. Objet

Le domaine `tibillet.coop` est servi par le schéma `public` de django-tenants
(`PUBLIC_SCHEMA_URLCONF = 'TiBillet.urls_public'`). Ce schéma n'est pas un lieu : il n'a ni
`Configuration`, ni skin, ni app `pages` utilisable, ni admin. Le code contient donc des
contournements « si on est sur `public` ».

On étudie le déplacement de tout ce qui est servi sur la racine vers un **vrai tenant**,
d'une nouvelle catégorie `LANDING`.

## 2. Ce qu'on ne peut PAS supprimer

- **Le schéma `public`.** Toutes les tables des `SHARED_APPS` y vivent (`TiBillet/settings.py:300-353`) :
  utilisateurs, `Client`, `Domain`, `fedow_core`, cartes, `SEOCache`, `PairingDevice`,
  `RootConfiguration`, `MetaBillet` (dont `WaitingConfiguration`). django-tenants exige aussi
  le schéma public pour créer un tenant.
- **La ligne `Client.ROOT`.** Elle est lue par :
  - `fedow_connect/validators.py:66` : origine de l'asset fédéré `FED` ;
  - `Administration/management/commands/test_user.py:22` ;
  - `BaseBillet/views.py:3003` ;
  - `Administration/nettoyage_des_lieux.py:50` (jamais supprimée).
- `ApiBillet/permissions.py:186` (test `client_source.categorie == Client.ROOT`) est du **code
  mort** : il est dans une chaîne `"""`. La vraie permission root est `is_superuser`
  (`ApiBillet/permissions.py:69-71`).

Ce qu'on retire, c'est **l'exposition HTTP** du schéma `public` : son urlconf et ses lignes `Domain`.

## 3. Inventaire : ce qui n'existe que sur la racine

| # | Fonction | Fichiers | Dépendance réelle au schéma public |
|---|---|---|---|
| F1 | Landing `/`, `/features/`, `/features/<slug>/`, `/recherche/`, `/explorer/` | `seo/urls.py:22-56`, `seo/views.py` | Aucune. Lecture de `SEOCache` (table partagée). Les clés memcached L1 sont épinglées sur `public` (`seo/services.py:69`, `:79`), donc lisibles depuis tout tenant. Les URL sont construites par `request.build_absolute_uri`. |
| F2 | Pages légales du site racine | `seo/views_legal.py` | Aucune : gabarits versionnés. |
| F3 | `robots.txt`, `humans.txt`, `sitemap.xml` (index du réseau), `sitemap-root.xml`, `favicon.ico` | `seo/urls.py:41-56`, `seo/views_common.py` | Aucune. Conflit de nom avec les routes des lieux (`urls_tenants.py:34`, `BaseBillet/urls.py:52-56`) : sans objet si `urls_landing` n'inclut pas `BaseBillet.urls`. |
| F4 | Wizard d'onboarding `/onboard/*` | `onboard/` | Inclus aussi sur les lieux, mais il les renvoie vers ROOT avec un jeton SSO : `onboard/views.py:742` (`_redirect_to_root_if_tenant`), test de schéma `:775`, recherche de ROOT `:788`, `get_primary_domain()` `:805`. |
| F5 | Appairage des terminaux `POST /api/discovery/claim/` | `discovery/`, `TiBillet/urls_public.py:11` | La route n'existe que sur la racine. URL racine codée en dur dans l'app Android (`laboutik_client_android_v2/mobile-app/www/env-example.js:3`) et dans `kiosk/Pi/Makefile:43` (`SERVER ?= https://tibillet.coop`). Côté tireuse, `controlvanne/Pi/config/claim.sh:33` prend `${SERVER}`. |
| F6 | Guichet SSO `/sso/*` (**branche OTP**) | `OTP:AuthBillet/views_sso.py`, `OTP:AuthBillet/sso.py` | `domaine_du_guichet()` lit le domaine principal du tenant `public` (`OTP:AuthBillet/sso.py:61-73`). `trouver_le_lieu_du_domaine()` exclut `public` (`:93`). Le guichet fait `login()` sur son domaine (`OTP:AuthBillet/views_sso.py:565`). |
| F7 | Pages d'erreur 404/500 avec contexte spécial | `BaseBillet/views.py:150-170` | Voir §5.3 : ce contournement **doit rester**. |

Présent sur la racine mais **pas exclusif** :
- `api/webhook_stripe/` : il est aussi dans `urls_tenants.py:65`, et il route par `metadata.tenant`.
  Exception : `transfer.created` boucle sur tous les tenants (`ApiBillet/views.py:1377`).
- `api/user/`, `i18n/` : présents dans les deux urlconf.
- `CanonicalDomainRedirectMiddleware` suit le tenant courant (`Customers/middleware.py:150`) :
  `tibillet.org → tibillet.coop` continue de marcher sur n'importe quel tenant.
- Le retour OAuth Instagram n'est plus sur la racine (commit `4f3b8577`, `urls_tenants.py:118-121`).

## 4. Proposition

### 4.1 Une seule nouvelle catégorie

`Client.LANDING = 'L'` dans `Customers/models.py`. Un seul tenant de ce type porte la landing,
le wizard, le guichet SSO et l'appairage. Deux types (ONBOARD + LANDING) n'apportent rien :
le wizard renvoie déjà tout le monde vers un seul endroit.

Le tenant META (agenda) est **écarté** comme hôte :
- il reste en moteur legacy (`Customers/bascule_vers_v2.py:81`) ;
- il porte `m.<DOMAIN>` pour les scans de cartes (`install.py:144-149`) ;
- il est la cible du lien « Fédération » (`BaseBillet/views.py:334-337`).

### 4.2 Le tenant LANDING reprend les domaines de la racine

On **change le `tenant`** des lignes `Domain` existantes : `tibillet.coop` (principal), `www`,
`tibillet.org`, `tibillet.re` en prod. On ne les recrée pas, car `Domain.domain` est unique.

Conséquence : **aucune URL externe ne change**. Les points suivants restent intacts :
- le webhook déclaré chez Stripe ;
- la clé MapTiler restreinte par domaine (`TiBillet/maptiler.py:90-97`) ;
- l'app Android et le Makefile du kiosk ;
- la Search Console ;
- les liens en dur vers `https://tibillet.coop` (e-mails, pieds de page, `BaseBillet/views.py:3004`,
  `Administration/admin_tenant.py:1578`, `get_login_link.py:59`, `BaseBillet/tasks.py:851`,
  `pages/templates/pages/V2/partials/explorer_coquille.html:127`, `footer.html:52`).

Rien à faire non plus sur :
- `ALLOWED_HOSTS` et `CSRF_TRUSTED_ORIGINS` (calculés depuis `DOMAIN`, `settings.py:180-207`) ;
- le cookie de session (`SESSION_COOKIE_DOMAIN` désactivé, cookie par hôte ; les sessions sont
  en table partagée, donc les sessions du guichet survivent) ;
- Traefik (routage par hôte) ;
- le WebSocket (`wsocket/middlewares.py:21-33`, résolution par `Domain`) ;
- `TerminalSessionGuardMiddleware` (filtre par chemin, `AuthBillet/middleware.py:75-76`).

### 4.3 Le routage : sous-classer `TenantMainMiddleware`

django-tenants 3.10.1 (vérifié dans le venv) : sans `HAS_MULTI_TYPE_TENANTS`, la méthode
statique `setup_url_routing` pose seulement `request.urlconf = PUBLIC_SCHEMA_URLCONF` pour
le schéma public. Django lit `request.urlconf` à la résolution.

On remplace la première ligne de `MIDDLEWARE` (`settings.py:435`) par une sous-classe :

```python
class TenantMainMiddlewareAvecLanding(TenantMainMiddleware):
    @staticmethod
    def setup_url_routing(request, force_public=False):
        TenantMainMiddleware.setup_url_routing(request, force_public=force_public)
        tenant_de_la_requete = getattr(request, "tenant", None)
        categorie_du_tenant = getattr(tenant_de_la_requete, "categorie", None)
        if categorie_du_tenant == Client.LANDING:
            request.urlconf = "TiBillet.urls_landing"
```

Une seule classe, pas de question d'ordre des middlewares. `request.tenant` est le vrai `Client`.

**À ne pas faire :** le multi-type natif (`HAS_MULTI_TYPE_TENANTS`, `TENANT_TYPES`). Il exige
une entrée par valeur de `categorie` et change la façon dont `migrate_schemas` choisit les apps.
C'est trop invasif pour 500 schémas.

**Contraintes :**
- `urls_landing.py` doit déclarer `handler404` et `handler500`, comme `urls_public.py:48-49`.
- Un `reverse()` hors requête (tâche Celery, commande) utilise `ROOT_URLCONF = urls_tenants`.
  Les noms `seo:*` n'y existent pas. C'est déjà vrai aujourd'hui.

### 4.4 Une seule fonction « tenant qui porte la racine »

Le wizard et le guichet cherchent la racine aujourd'hui par schéma ou par `Client.ROOT`. On
écrit une seule fonction (par exemple dans `Customers/models.py`, à côté de
`lieu_en_moteur_legacy()`), qui rend le tenant `LANDING`. Elle sera lue par :
- `onboard/views.py:775`, `:788`, `:805` ;
- `OTP:AuthBillet/sso.py:71` (domaine du guichet) et `:93` (exclure LANDING des lieux qui
  reçoivent un ticket ; sinon un ticket peut partir vers `/connexion/retour/` du guichet lui-même).

## 5. Ce qu'il faut modifier, ce qui doit rester

### 5.1 À modifier (effet visible)

| Fichier:ligne | Pourquoi |
|---|---|
| `seo/services.py:153-154` | Sinon LANDING apparaît dans les listes du réseau et dans l'index des sitemaps (il se référence lui-même). |
| `seo/tasks.py:89`, `:400-401` | Même raison. `:89` est aussi le seul frein au signal `BaseBillet/signals.py:823-836`, qui planifie `refresh_tenant_seo_cache` à chaque sauvegarde. |
| `seo/observatoire.py:513-514` | Sinon LANDING est compté dans l'observatoire. |
| `ApiBillet/views.py:1377` | Boucle de `transfer.created`. |
| `Administration/admin_tenant.py:6590`, `:6607` | Sinon LANDING est invitable en fédération. |
| `fedow_core/admin.py:115` | Sinon LANDING est proposé pour les assets. |
| `Administration/management/commands/stats_globales.py:57`, `:87-88` | Statistiques du réseau. |
| `Administration/management/commands/export_tenants_addresses.py:90`, `:230-231` | Export des adresses. |
| **`Administration/nettoyage_des_lieux.py:47-51`** | **Obligatoire.** `CATEGORIES_JAMAIS_SUPPRIMEES` ne contient que W, M, R. Sans `L`, le tenant LANDING (sans événement ni vente) devient candidat à `supprimer_lieux_inactifs`. |
| `Administration/management/commands/install.py:91-122`, `:171` | Une base neuve doit créer le tenant LANDING et lui donner les domaines. |
| `Administration/management/commands/test_user.py:22` | Lit `Client.ROOT`. |
| `BaseBillet/tasks.py:87-88`, `:91`, `:315` | Mails envoyés depuis le schéma public : `get_primary_domain()` de public rendra `None` (§6.2). La branche « habillage TiBillet » ne joue que si `schema == "public"` (décision D8). |
| `tibrss/views.py:22`, `:35` | Tests `categorie != ROOT`. Au passage : coquille `base_url = "https://www.tibilet.coop"`. |
| `BaseBillet/views.py:3003`, `MetaBillet/views.py:13` | Redirections en dur vers `https://tibillet.coop/`. Elles restent justes si LANDING garde le domaine. |
| `AuthBillet/utils.py:138-140` (appelé par `onboard/views.py:358`) | Les comptes créés par le wizard auront `client_source = LANDING` et `client_achat` contiendra LANDING (décision D9). Le guichet n'est pas touché : il finalise le compte dans `tenant_context(lieu)` (`OTP:AuthBillet/views_sso.py:278`). |

### 5.2 Sans effet (LANDING s'y comporte comme META aujourd'hui : tables présentes et vides)

- Tâches : `booking/tasks.py:514`, `:642` ; `reseaux_sociaux/tasks.py:105`, `:191` ;
  `comptabilite/tasks.py:1136` ; `BaseBillet/tasks.py:2070` ; `QrcodeCashless/services.py:368`.
- Page « mon compte » : `BaseBillet/views.py:1483`, `:2016` (un `tenant_context` de plus pour
  les comptes nés du wizard).
- Commandes : `verify_clotures.py:56`, `generer_cloture.py:79`, `reprendre_les_ventes_existantes.py:195`,
  `rattraper_les_virements_recus.py:139`, `creer_la_cloture_de_reprise.py:77`, `verify_integrity.py:55`,
  `regenerer_variations_exif.py:106`, `normaliser_textes_riches.py:62`, `migrate_custom_form_keys.py:55`,
  `backfill_membership_payment_pending.py:76`, `set_user_name_if_missing_but_membership.py:35`.
- **Attention :** `pages/management/commands/depublier_toutes_les_pages.py:53` dépublierait les
  pages CMS de la landing.
- Filtres par inclusion, LANDING exclu d'office : `ApiBillet/views.py:200`, `:213` ;
  `BaseBillet/views.py:671`, `:1107`.

### 5.3 Doit rester tel quel

- **`BaseBillet/views.py:150-170` (pages d'erreur) et `:270` (skin).** Un hôte inconnu lève
  `Http404` dans `TenantMainMiddleware` alors que la connexion est sur `public`
  (`SHOW_PUBLIC_IF_NO_TENANT_FOUND` n'est pas défini). Le wildcard Traefik envoie tous les
  sous-domaines à Django : ce cas arrive à chaque sonde de robot. Le test
  `tests/pytest/test_handlers_erreur.py:100-112` verrouille « zéro requête SQL ».
- `Customers/models.py:131`, `Customers/bascule_vers_v2.py:196`, `Customers/views.py:38`.
- `pages/templatetags/pages_tags.py:993`, `fedow_core/signals.py:80`, `BaseBillet/signals.py:326`.
- Les `schema_context("public")` volontaires : caches (`seo/services.py:69`, `:79` ;
  `seo/tasks.py:197`, `:246`, `:369` ; `TiBillet/maptiler.py:136` ; `BaseBillet/views.py:1086`,
  `:1128`), `onboard/serializers.py:170`, `:200`, `fedow_connect/models.py:113`,
  `charger_site_lespass.py:106`, `cron_morning.py:33`, `:78`, et `BaseBillet/validators.py:1372`
  (`create_tenant` force le schéma public).

## 6. Points techniques

### 6.1 Celery

- Les tâches beat tournent en `public` (tenant-schemas-celery 2.2.0). Rien ne change pour
  `TiBillet/celery.py`.
- Une tâche lancée depuis une requête hérite du schéma de la requête. Les tâches du wizard
  tourneront donc dans le schéma LANDING. La création de tenant reste sûre : `create_tenant`
  force `schema_context('public')`.
- Les e-mails du wizard (`onboard/tasks.py:102-113`) partent hors du `schema_context("meta")`,
  donc dans le schéma de la requête. Sur LANDING, ils prennent la `Configuration` de LANDING,
  Reply-To compris (`BaseBillet/tasks.py:315`). Décision D8.

### 6.2 `get_primary_domain()` sur un public sans domaine

Après le déplacement des `Domain`, `get_primary_domain()` du tenant public rend `None`
(django-tenants `models.py:215-223`). Ces appels plantent alors en `AttributeError` :
- `OTP:AuthBillet/sso.py:72-73` : chaque clic « Se connecter » de chaque lieu ;
- `onboard/views.py:805` : seul `DoesNotExist` est attrapé (`:789`) ;
- `BaseBillet/tasks.py:87-88` : tout mail envoyé depuis le schéma public.

`tibrss/views.py:22-24` est protégé par un `except AttributeError`.

**Le code qui cherche la racine par catégorie (§4.4) et le déplacement des `Domain` doivent
donc partir dans le même déploiement.**

### 6.3 Clés de cache préfixées par schéma

Le cache `default` préfixe chaque clé par le schéma courant (`django_tenants.cache.make_key`).
Ces clés passent de `public:` à `<schéma landing>:` :
- claim de création de tenant (`onboard/tasks.py:358`, `onboard/views.py:2472`) ;
- jeton SSO du wizard (`onboard/views.py:640`) ;
- codes et plafonds du guichet (`OTP:AuthBillet/connexion_par_code.py:14-21`, `206-209`).

Effet : les codes, jetons et claims en vol au moment de la bascule sont perdus, pendant
10 minutes au plus. Faire la bascule en heure creuse.

### 6.4 Le schéma « meta » du wizard est une croyance fausse

Les commentaires d'`onboard/views.py:43-50` disent que `WaitingConfiguration` vit dans le
schéma `meta`. C'est faux : `MetaBillet` n'est que dans `SHARED_APPS`, la table est dans
`public` (la purge l'adresse en `public."MetaBillet_waitingconfiguration"`,
`supprimer_lieux_inactifs.py:617`). Les 26 `schema_context("meta")` du wizard ne changent que
le `search_path` et le préfixe des clés de cache. Ce n'est pas dans le périmètre, mais cette
spec ne s'appuie pas dessus. Non vérifié en base.

### 6.5 Sécurité : l'admin du tenant LANDING

- Un admin de LANDING n'a pas de privilège root. Les écrans root exigent `is_superuser`
  (`onboard/admin.py:86-95`, `:206-218`, `seo/views_observatoire.py:601`, `admin_tenant.py:1561`).
- Il a tout l'admin d'un lieu. `moteur_monnaie` vaut `v2` par défaut (`Customers/models.py:44-47`) :
  caisse, monnaie locale, kiosk et tireuse seraient ouvrables (décision D6).
- Il peut changer la `Configuration` (nom, logo, e-mail), donc l'habillage et le Reply-To des
  mails du wizard.
- Toute personne passée par le guichet aura une session sur le domaine LANDING. La seule
  barrière vers l'admin est alors `TenantAdminPermissionWithRequest`
  (`Administration/admin/site.py:49-50`).

## 7. Déploiement

1. **Créer le tenant LANDING par une commande de gestion, pas par une migration de données.**
   Dans une migration, le modèle historique n'a pas le `save()` de `TenantMixin` : le schéma ne
   serait pas créé. À vérifier à la reprise : le comportement de l'exécuteur de `migrate_schemas`
   sur un schéma absent.
2. Dans le **même** déploiement : le code du §4.4 et le changement de `tenant` des lignes
   `Domain` (apex principal, `www` non principal, `tibillet.org`, `tibillet.re`).
3. Ordre habituel ensuite : `supervisorctl restart gunicorn daphne celery`.
4. Faire la bascule en heure creuse (§6.3).

## 8. Décisions à trancher par le mainteneur

| # | Question |
|---|---|
| D1 | Faire ce chantier après la fusion d'OTP (recommandé) : confirmer. |
| D2 | Contenu de `urls_landing` : avec ou sans `admin/` ? Avec ou sans `pages.urls` (son attrape-tout `/<slug>/` entre en concurrence avec les routes seo) ? Sans admin, le gain « Configuration, skins, CMS » disparaît. |
| D3 | Connexion à l'admin LANDING. `StaffAdminSite.login` renvoie vers `/` (`Administration/admin/site.py:42-47`), qui serait la landing, sans panneau de connexion. Sur OTP, `/connexion/` renvoie au guichet, c'est-à-dire LANDING lui-même, exclu par `sso.py:93`. Il faut un chemin dédié. |
| D4 | Qui administre LANDING : les superusers seuls ? |
| D5 | Garder les pages seo codées en dur, ou les refaire avec le CMS `pages` ? (gros chantier séparé, à ne pas mélanger) |
| D6 | Moteur de monnaie de LANDING : le forcer en `legacy`, ou fermer les modules par catégorie ? |
| D7 | LANDING a-t-il besoin d'un lieu Fedow ? `BaseBillet/views.py:668-671` suppose que seuls les `SALLE_SPECTACLE` ont échangé avec Fedow. Non vérifié. |
| D8 | Habillage des mails du wizard : garder l'habillage « TiBillet » en testant la catégorie (`BaseBillet/tasks.py:91`, `:315`), ou prendre la `Configuration` de LANDING ? |
| D9 | `client_source` et `client_achat` = LANDING pour les comptes créés par le wizard : accepter ou neutraliser ? Les comptes existants gardent `client_source = ROOT`. |
| D10 | Nettoyer les `schema_context("meta")` du wizard (§6.4) : dans ce chantier ou plus tard ? |

## 9. Tests à adapter

- Urlconf public codé en dur : `tests/pytest/test_seo_pages_legales.py:44`,
  `test_discovery_pin_pairing.py:36`, `test_discovery_claim_creates_termuser.py:331`,
  `test_handlers_erreur.py:104`.
- Tenant public ou ROOT posé : `onboard/tests/conftest.py`, `onboard/tests/test_step_identity.py`,
  `tests/pytest/conftest.py`, `schemas_clones.py`, et une vingtaine de fichiers de
  `tests/pytest` (`test_observatoire`, `test_seo_maillage_sitemaps`, `test_timezone_middleware`,
  `test_verrou_moteur_legacy`, `test_fedow_core`…).
- Branche OTP (non lus) : `tests/pytest/test_sso_guichet.py`, `test_connexion_par_code.py`,
  `test_scan_qrcode_par_le_guichet.py`, `tests/e2e/test_connexion_par_code.py`.
- À écrire : un test qui échoue si `CATEGORIES_JAMAIS_SUPPRIMEES` perd `L` ; un test du
  routage (`tibillet.coop` → `urls_landing`, hôte inconnu → page d'erreur sans requête SQL).

## 10. Non vérifié

- L'état réel de la base : emplacement physique de `MetaBillet_waitingconfiguration`, domaines
  du tenant public en prod, valeur de `moteur_monnaie` de META.
- Les services externes : endpoints de webhook déclarés chez Stripe, restriction de domaine de
  la clé MapTiler, Search Console.
- Le contenu des tests SSO de la branche OTP et les gabarits `AuthBillet/templates/sso/`.
- L'exécuteur de migration de django-tenants sur un schéma absent.
- Les critères 2 et suivants de `supprimer_lieux_inactifs`.
- Le comportement de l'admin Unfold sur un tenant sans poignée de main Fedow.
- Aucun test ni serveur n'a été lancé pour cette étude.
