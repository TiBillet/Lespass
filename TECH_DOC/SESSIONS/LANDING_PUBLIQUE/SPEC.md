# CHANTIER 01 — La landing devient un lieu comme les autres

**Date :** 2026-12-22 (remplace l'étude du 2026-11-29, visible dans l'historique git)
**Statut :** Architecture validée par le mainteneur le 2026-12-22. Relecture Fable en cours. Rien n'est codé.
**Branche de référence :** `main`, commit `b7bda154b`.

---

## 1. Objet

Aujourd'hui, `tibillet.coop` est servi par le schéma `public`. Ce schéma n'est pas un lieu : pas
de `Configuration`, pas de CMS, pas d'admin, pas d'adhésion ni de vente.

Demain, `tibillet.coop` est servi par un vrai lieu, « la landing ». Le projet TiBillet peut y
utiliser ses propres outils : pages CMS, adhésions, panier, agenda, bénévolat, financement.

Le schéma `public` et la ligne `Client.ROOT` restent : les tables partagées y vivent et
`fedow_connect/validators.py:66` lit ROOT. `public` ne sert plus que le guichet de connexion.

## 2. Décisions du mainteneur (2026-12-22)

| # | Décision |
|---|---|
| V1 | La landing est un tenant comme les autres, avec TOUTES les routes d'un lieu. |
| V2 | Le guichet SSO part sur `auth.<DOMAIN>`, toujours servi par le tenant `public`. |
| V3 | L'accueil, les fiches de fonctionnalités et les pages légales passent dans le CMS (app `pages`). |
| V4 | « Nos lieux vivants » et « Prochains évènements » du réseau deviennent deux sources du bloc `LISTE`, réservées à la landing. |
| V5 | Sur la landing, `/federation/` montre tout le réseau : c'est l'explorer. Les autres lieux gardent la carte de leurs voisins. |
| V6 | `/sitemap.xml` de la landing reste l'index des sitemaps du réseau. |
| V7 | La landing est comptée comme un lieu (explorer, `stats_globales`, observatoire). |

## 3. Architecture cible

| Domaine | Tenant | URLconf |
|---|---|---|
| `tibillet.coop` (principal), `www`, `tibillet.org`, `tibillet.re` | landing (catégorie `L`) | `urls_tenants`, comme tous les lieux |
| `auth.tibillet.coop` (principal) | `public` (catégorie `R`) | `urls_public`, réduit au guichet |

Pas d'urlconf propre à la landing, pas de sous-classe de `TenantMainMiddleware`.

### 3.1 Catégorie `Client.LANDING = 'L'`

Elle sert à **reconnaître** la landing, pas à l'exclure. Lue par :
- la vue fédération (§3.4), le sitemap (§3.5), l'appairage (§3.6) ;
- le formulaire du bloc `LISTE` (§3.3) ;
- `CATEGORIES_JAMAIS_SUPPRIMEES` (`Administration/nettoyage_des_lieux.py:47`) : obligatoire.

Les filtres par inclusion qui oublieraient la landing doivent recevoir `L` :
`ApiBillet/views.py:200`, `:213` ; `BaseBillet/views.py:1360`.
`BaseBillet/views.py:843` se replie déjà sur le premier `SALLE_SPECTACLE`.

### 3.2 Guichet SSO

- `AuthBillet/sso.py:62` lit le domaine principal de `public` : il rendra `auth.<DOMAIN>` sans
  changement de code. `trouver_le_lieu_du_domaine()` (`:77`) exclut `public` : la landing reçoit
  un ticket comme tout lieu.
- Gain de sécurité : le guichet n'a plus la même origine qu'un site modifiable (CMS, widgets, admin).
- La session du guichet est un cookie par hôte. Après la bascule, chacun retape un code à sa
  prochaine connexion. Les sessions ouvertes sur les lieux ne changent pas.
- Le mot `auth` est réservé comme sous-domaine dans le wizard, sur TOUS les suffixes
  (sinon `auth.tibillet.re` pourrait imiter le guichet).
- `CanonicalDomainRedirectMiddleware` garde le domaine principal en cache
  (`canonical_primary_domain:<schema>`). La bascule doit vider cette clé pour `public` ET pour la
  landing. Sinon `auth.` redirige vers `tibillet.coop`, et plus personne ne se connecte.

### 3.3 CMS : accueil, fiches, pages légales, deux sources

- Bloc `LISTE`, sources `LIEUX_DU_RESEAU` et `EVENEMENTS_DU_RESEAU`. Elles lisent
  `SEOCache.AGGREGATE_LIEUX` et `AGGREGATE_EVENTS` par `get_seo_cache()`. Rendu : les bandeaux
  défilants de `seo/templates/seo/landing.html`, accessibles et arrêtés si
  `prefers-reduced-motion`. L'admin ne propose ces sources que sur la landing.
- Fiches : pages CMS enfants de la page `features`. Le CMS sert `/<slug>/`, à plat. Une route
  `/features/<slug>/` redirige en 301 vers la page de même slug.
- Pages légales : mêmes adresses (`/mentions-legales/`, `/cgu/`, `/confidentialite/`). Le texte
  source reste versionné dans git et une commande le charge, sur le modèle de `pages/fixtures/`.
  Règle : ne pas les modifier dans l'admin, git reste la preuve du texte en ligne.
- `/recherche/` redirige en 301 vers `/federation/?q=…`.

### 3.4 Explorer = fédération de la landing

`FederationViewset.list` : si `connection.tenant.categorie == Client.LANDING`, les données
viennent de `build_explorer_data()` (tout le réseau). Sinon, rien ne change.
`/explorer/` redirige vers `/federation/` en gardant la query string (`?q=`, filtres partagés).
Le slug `explorer` est ajouté à `SLUGS_RESERVES`. Vérifier avant qu'aucun lieu ne l'utilise.
Le JSON-LD `SearchAction` de l'accueil doit suivre la nouvelle adresse.

### 3.5 Sitemap et robots

- `/sitemap.xml` sur la landing : l'index du réseau. Sur un lieu : son sitemap, inchangé.
- `/sitemap-root.xml` : le sitemap ordinaire de la landing (évènements, pages CMS, plannings).
- L'index ne se liste pas lui-même : la landing est retirée de `SITEMAP_INDEX` (`seo/tasks.py`).
- `robots.txt` de `auth.<DOMAIN>` : `noindex` / `Disallow`.
- Pendant la préparation sur l'adresse provisoire, la landing est en `noindex`. `should_noindex()`
  (`TiBillet/seo_indexing.py`) est global à l'instance : prévoir une règle par tenant.

### 3.6 Appairage

`POST /api/discovery/claim/` est ajouté à `urls_tenants`, mais ne répond que sur `public` et sur
la landing (404 ailleurs). La limite « 10 par minute » est comptée dans le cache, préfixé par
schéma : ouverte partout, elle multiplierait par le nombre de lieux les essais de PIN.

### 3.7 Wizard

Une seule fonction rend le tenant qui possède le domaine `<DOMAIN>` (table `Domain`) : `public`
avant la bascule, la landing après. Elle remplace le test de schéma (`onboard/views.py:776`) et
la recherche de ROOT (`:789`). `base_wizard.html` étend `seo/base.html`, qui utilise
des liens bruts (`/features/`, `/explorer/`, `/cgu/`…) : ils restent valables par les pages CMS et
les redirections. Ce gabarit reste donc après le ménage, avec un lien `/recherche/` à retirer.

### 3.8 Création de la landing

Une commande de gestion réutilise la chaîne d'un nouveau lieu
(`TenantCreateValidator.create_tenant`, pool d'emplacements) : Fedow, premier admin, réservation
gratuite. Puis elle pose la catégorie `L`. Moteur de monnaie `v2`, comme un nouveau lieu.
Stripe Connect : relié ensuite depuis l'admin de la landing.
`install.py` fait de même pour une base neuve.

### 3.9 Mails

`BaseBillet/tasks.py:95` et `:324` testent le schéma `public`. Le wizard tournera sur la landing :
ses mails prendront l'habillage et le Reply-To de la `Configuration` de la landing (« TiBillet »).

## 4. Étapes

1. **Code**, sans effet visible en prod : §3.1 à §3.9, tests.
2. **Contenu** : création de la landing sur une adresse provisoire (`nouveau.<DOMAIN>`), `noindex`.
   Accueil, fiches (dont les manquantes : réservation de ressources, financement participatif,
   bénévolat, newsletter, réseaux sociaux, inventaire, borne, tireuse, groupes et
   reconnaissances, restaurant), pages légales.
3. **Bascule** : une commande, dans une transaction, avec passage à blanc et retour arrière.
   Elle change le `tenant` des lignes `Domain` de la racine, pose `auth.<DOMAIN>` principal sur
   `public`, vide les caches de domaine, relance le cache SEO. Heure creuse : les codes de
   connexion en cours sont perdus (10 minutes au plus).
4. **Ménage** : retirer landing, fiches, recherche, explorer et pages légales de l'app `seo`, et
   leurs routes de `urls_public`. `auth.<DOMAIN>/` redirige vers la landing. Restent `seo/services.py`,
   `tasks.py`, `models.py`, `observatoire.py`. Attention : `charger_site_codecommun.py:811`
   importe `CONTRIBUTEURS` depuis `seo.views`.

## 5. Adresses à ne pas casser

`/`, `/features/`, `/features/<slug>/`, `/explorer/?q=`, `/recherche/?q=`, `/mentions-legales/`,
`/cgu/`, `/confidentialite/`, `/sitemap.xml`, `/sitemap-root.xml`, `/robots.txt`, `/humans.txt`,
`/favicon.ico`, `/onboard/*`, `POST /api/discovery/claim/` (en dur dans l'app Android et les Pi),
`POST /api/webhook_stripe/` (déclaré chez Stripe), `/api/user/*`, `/i18n/`.

## 6. Doit rester tel quel

- `BaseBillet/views.py:170` (pages d'erreur sur `public`) : un hôte inconnu tombe sur ce schéma.
- `Customers/models.py:131` : `public` est toujours fermé aux modules V2.
- Les `schema_context("public")` des caches SEO et du wizard.
- `schema_context("meta")` du wizard : nettoyage hors périmètre.

## 7. Conformité

Skill `djc` : FALC bilingue, noms verbeux, `ViewSet` explicites, serializers DRF, msgid en
français, `aria-*`, `data-testid`, `CHANGELOG/` avec captures et page de documentation. Skill
`unfold` pour l'admin, `tibillet-ui` pour les deux bandeaux V2. Droits d'admin :
`is_superuser or is_current_tenant_admin()`. Un test est vu échouer sur une mutation avant livraison.

## 8. À vérifier en prod avant la bascule

- Domaines réels du tenant `public`, et valeur de `DOMAIN` (au 2026-10-19, le domaine principal
  de `public` n'était pas `$DOMAIN`). Le §3.7 suppose que `<DOMAIN>` appartient à la racine.
- DNS, `DOMAIN_REGEX` et certificat wildcard pour `auth.tibillet.coop`.
- Aucun lieu n'a déjà `auth.*`, ni une page CMS de slug `explorer`.
- Restriction de domaine de la clé MapTiler ; webhook Stripe ; Search Console.
