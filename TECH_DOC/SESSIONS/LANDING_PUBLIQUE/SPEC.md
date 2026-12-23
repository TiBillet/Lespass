# CHANTIER 01 — La landing devient un lieu comme les autres

**Date :** 2026-12-22 (remplace l'étude du 2026-11-29, visible dans l'historique git)
**Statut :** Architecture validée par le mainteneur et relue par un agent Fable le 2026-12-22 (aucun point bloquant, corrections reportées ici). Aucune décision ouverte : O1 est tranchée (§2).
**Branche de référence :** `main`, commit `b7bda154b`.

---

## 1. Objet

Aujourd'hui, `tibillet.coop` est servi par le schéma `public`. Ce schéma n'est pas un lieu : pas
de `Configuration`, pas de CMS utilisable (les tables existent, sans admin ni route), pas d'admin, pas d'adhésion ni de vente.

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
| V4 | « Nos lieux vivants » et « Prochains évènements » du réseau deviennent deux sources du bloc `LISTE`, ouvertes à tous les lieux : le réseau du lieu, ou tout TiBillet sur la landing. |
| V5 | Sur la landing, `/federation/` montre tout le réseau : c'est l'explorer. Les autres lieux gardent la carte de leurs voisins. |
| V6 | `/sitemap.xml` de la landing reste l'index des sitemaps du réseau. |
| V7 | La landing est comptée comme un lieu (explorer, `stats_globales`, observatoire). |

| V8 | Après la bascule, toute la landing est indexable, explorer compris. Seuls le wizard et le guichet gardent leur `noindex`. |

**O1, tranchée le 2026-12-22 :** le CMS reste en français seul. L'accueil et les fiches, traduits
dans `seo/features.py` et les gabarits `seo/`, perdent donc leur version anglaise à la bascule.
Le multilingue du CMS viendra plus tard, dans un chantier à part.

## 3. Architecture cible

| Domaine | Tenant | URLconf |
|---|---|---|
| `tibillet.coop` (principal), `www`, `tibillet.org`, `tibillet.re` | landing (catégorie `L`) | `urls_tenants`, comme tous les lieux |
| `auth.tibillet.coop` (principal ; nom exact donné en argument à la commande) | `public` (catégorie `R`) | `urls_public`, réduit au guichet |

Pas d'urlconf propre à la landing, pas de sous-classe de `TenantMainMiddleware`.

### 3.1 Catégorie `Client.LANDING = 'L'`

Elle sert à **reconnaître** la landing, pas à l'exclure. Lue par :
- la vue fédération (§3.4), le sitemap (§3.5), l'appairage (§3.6) ;
- le formulaire du bloc `LISTE` (§3.3) ;
- `CATEGORIES_JAMAIS_SUPPRIMEES` (`Administration/nettoyage_des_lieux.py:47`) : obligatoire.

Les filtres par inclusion qui oublieraient la landing doivent recevoir `L` :
`BaseBillet/views.py:1360`. (`ApiBillet/views.py:200` et `:213` : routes commentées, code mort.)
`BaseBillet/views.py:843` se replie déjà sur le premier `SALLE_SPECTACLE`.

### 3.2 Guichet SSO

- `AuthBillet/sso.py:62` lit le domaine principal de `public` : il rendra `auth.<DOMAIN>` sans
  changement de code. `trouver_le_lieu_du_domaine()` (`:77`) exclut `public` : la landing reçoit
  un ticket comme tout lieu.
- Raison de sécurité : sans ce domaine à part, le guichet partagerait son origine avec un site
  modifiable (CMS, widgets, admin).
- La session du guichet est un cookie par hôte. Après la bascule, chacun retape un code à sa
  prochaine connexion. Les sessions ouvertes sur les lieux ne changent pas.
- Réserver le nom, sans code : créer dès maintenant une ligne `Domain` `auth.<suffixe>` par suffixe
  du wizard, sur `public`, NON principale. Le wizard refuse déjà un domaine existant
  (`onboard/serializers.py:197-205`). Ces lignes permettent aussi de tester DNS et certificat.
- Les cookies posés par l'ancien guichet sur `tibillet.coop` deviennent des sessions de la landing
  (table de sessions partagée) : la personne y est déjà connectée, sans écran de consentement.
  Même compte, effet accepté.
- `CanonicalDomainRedirectMiddleware` garde le domaine principal en cache
  pendant 1 h (`canonical_primary_domain:<schema>`), sous une clé préfixée par le schéma courant.
  La bascule la vide pour `public` ET pour la landing, chacune dans son `tenant_context`, et
  APRÈS le commit (modèle : `Administration/admin_tenant.py:7066`). Sinon `auth.` redirige vers
  `tibillet.coop`, et plus personne ne se connecte pendant 1 h.

### 3.3 CMS : accueil, fiches, pages légales, deux sources

- Bloc `LISTE`, sources `LIEUX_DU_RESEAU` et `EVENEMENTS_DU_RESEAU`. Elles lisent
  `SEOCache.AGGREGATE_LIEUX` et `AGGREGATE_EVENTS` par `get_seo_cache()`. Rendu : les bandeaux
  défilants de `seo/templates/seo/landing.html`, accessibles et arrêtés si
  `prefers-reduced-motion`. Tous les lieux y ont droit : un lieu montre lui-même et son réseau,
  la landing montre tout TiBillet. L'admin les propose si le module fédération est actif, et
  toujours sur la landing. L'API v2 ne les filtre pas : ces données sont publiques.
- Fiches : pages CMS enfants de la page `features`. Le CMS sert `/<slug>/`, à plat. Une route
  `/features/<slug>/` redirige en 301 vers la page de même slug. Les dix slugs actuels sont
  libres. Les nouvelles fiches évitent `newsletter` et `booking`, déjà pris.
- Pages légales : mêmes adresses (`/mentions-legales/`, `/cgu/`, `/confidentialite/`). Le texte
  source reste versionné dans git et une commande le charge, sur le modèle de `pages/fixtures/`.
  Règle : ne pas les modifier dans l'admin, git reste la preuve du texte en ligne.
- `/recherche/` redirige en 301 vers `/federation/?q=…`.

### 3.4 Explorer = fédération de la landing

`FederationViewset.list` : si `connection.tenant.categorie == Client.LANDING`, les données
viennent de `build_explorer_data()` (tout le réseau), sans lire voisins ni tags, et le JSON-LD
n'a pas de `memberOf` (la landing serait membre d'elle-même). Sinon, rien ne change.
La page est en `index, follow`, comme les `/federation/` des lieux.

`/explorer/` et `/recherche/` redirigent en 301 vers `/federation/` en gardant la query string.
Ces deux slugs rejoignent `SLUGS_RESERVES`. Le `SearchAction` du JSON-LD est abandonné.
Le lien `https://tibillet.coop/explorer/` (`explorer_coquille.html:127`) ne change qu'à l'étape 4 :
avant la bascule, `/federation/` n'existe pas sur la racine.

### 3.5 Sitemap, robots, noindex

- `/sitemap.xml` sur la landing : l'index du réseau. Sur un lieu : son sitemap, inchangé.
- `/sitemap-root.xml` : le sitemap ordinaire de la landing (évènements, pages CMS, plannings).
- L'index ne se liste pas lui-même : la landing est retirée de `SITEMAP_INDEX` (`seo/tasks.py`).
- `StaticViewSitemap` ajoute `/federation/` pour la landing, même sans voisin déclaré
  (`BaseBillet/sitemap.py`, condition `federation-list`).
- `robots.txt` répond `Disallow: /` quand l'hôte commence par `auth.` : entre les étapes 3 et 4,
  `urls_public` sert encore l'ancienne landing.
- Préparation sur l'adresse provisoire : cocher le champ `noindex` de chaque page CMS
  (`pages/models.py:382`). La commande de bascule le décoche partout, et le retour arrière le recoche partout. Pas de règle à coder. Garder
  évènements et produits non publiés : la landing reste ainsi hors de l'explorer.

### 3.6 Appairage

`POST /api/discovery/claim/` est ajouté à `urls_tenants`, AVANT `^api/`, mais ne répond que sur
`public` et sur la landing (404 ailleurs). La limite « 10 par minute » est comptée dans le cache, préfixé par
schéma : ouverte partout, elle multiplierait par le nombre de lieux les essais de PIN.

### 3.7 Wizard

Une seule fonction rend le tenant qui possède le domaine `<DOMAIN>` (table `Domain`) : `public`
avant la bascule, la landing après. Elle remplace le test de schéma (`onboard/views.py:776`) et
la recherche de ROOT (`:789`). `base_wizard.html` étend `seo/base.html`, qui utilise
des liens bruts (`/features/`, `/explorer/`, `/cgu/`…) : ils restent valables par les pages CMS et
les redirections. Ce gabarit reste donc après le ménage, avec un lien `/recherche/` à retirer.

### 3.8 Création de la landing

Par le wizard, comme n'importe quel lieu : slug `nouveau`, donc Fedow, premier admin et moteur
`v2` sans code nouveau. La commande de bascule pose ensuite la catégorie `L` (action
« préparer »). Le nom ne doit pas être celui du `Client` `public`, il est unique.
Stripe Connect : relié depuis l'admin de la landing.
`install.py` crée la landing d'une base neuve à l'étape 4, quand `urls_public` est réduit.

### 3.9 Mails

`BaseBillet/tasks.py:95` et `:324` testent le schéma `public`. Le wizard tournera sur la landing :
ses mails prendront l'habillage et le Reply-To de la `Configuration` de la landing (« TiBillet »).

## 4. Étapes

0. **Tout de suite, en prod** : les lignes `Domain` `auth.<suffixe>` (§3.2), test DNS et certificat.
1. **Code**, sans effet visible en prod : [CHANTIER-01](CHANTIER-01-code-sans-effet.md).
2. **Contenu** : création de la landing sur `nouveau.<DOMAIN>`, pages en `noindex`.
   Accueil, fiches (dont les manquantes : réservation de ressources, financement participatif,
   bénévolat, newsletter, réseaux sociaux, inventaire, borne, tireuse, groupes et
   reconnaissances, restaurant), pages légales.
3. **Bascule** : une commande, avec passage à blanc et retour arrière. Heure creuse : une page de
   connexion ouverte pendant la bascule est à recharger. La fenêtre sans connexion dure quelques
   secondes. Contrôle final : `https://auth.…/sso/` répond sans redirection.
   Le retour arrière recoche `nouveau.<DOMAIN>` comme domaine principal de la landing et revide les
   deux caches. Garder cette ligne ensuite : Fedow connaît la landing sous ce nom.
4. **Ménage**, quelques jours après (il ferme le retour arrière simple) : retirer landing, fiches,
   recherche, explorer et pages légales de l'app `seo`, et leurs routes de `urls_public`.
   `auth.<DOMAIN>/` redirige vers la landing.
   **Restent :** `services.py`, `tasks.py`, `models.py`, `observatoire.py`, `views_observatoire.py`,
   `views_common.py`, l'index des sitemaps, `explorer.js` et `.css`, les partiels
   `explorer_widget`, `explorer_liste_serveur`, `tibillet_community_links`, `observatoire_aide`,
   `social-card.png`, les favicons, `seo/base.html` et `seo.css` (wizard). `CONTRIBUTEURS` est
   importé par `charger_site_codecommun.py:811`.
   Le CHANGELOG dit « bascule obligatoire avant cette version » : démo, pré-prod, bases de dev et
   instances auto-hébergées passent aussi par la commande.

## 5. Adresses à ne pas casser

`/`, `/features/`, `/features/<slug>/`, `/explorer/?q=`, `/recherche/?q=`, `/mentions-legales/`,
`/cgu/`, `/confidentialite/`, `/sitemap.xml`, `/sitemap-root.xml`, `/robots.txt`, `/humans.txt`,
`/favicon.ico`, `/static/seo/social-card.png`, `/emailconfirmation/*`, `/onboard/*`, `POST /api/discovery/claim/` (en dur dans l'app Android et les Pi),
`POST /api/webhook_stripe/` (déclaré chez Stripe), `/api/user/*`, `/i18n/`.

## 6. Doit rester tel quel

- `BaseBillet/views.py:170` (pages d'erreur sur `public`) : un hôte inconnu tombe sur ce schéma.
- `Customers/models.py:131` : `public` est toujours fermé aux modules V2.
- Les `schema_context("public")` des caches SEO et du wizard.
- `schema_context("meta")` du wizard : nettoyage hors périmètre.

- `scripts/mise_a_jour_prod.sh:725` : le contrôle de `/robots.txt` sur `$DOMAIN` visera la landing et
  passera toujours. Ajouter `auth.` aux hôtes de `scripts/nuit_de_bascule/verifier_traefik.sh`.

## 7. Conformité

Skill `djc` : FALC bilingue, noms verbeux, `ViewSet` explicites, serializers DRF, msgid en
français, `aria-*`, `data-testid`, `CHANGELOG/` avec captures et page de documentation. Skill
`unfold` pour l'admin, `tibillet-ui` pour les deux bandeaux V2. Droits d'admin :
`is_superuser or is_current_tenant_admin()`. Un test est vu échouer sur une mutation avant livraison.

## 8. À vérifier en prod avant la bascule

- Domaines réels du tenant `public`, et valeur de `DOMAIN` (au 2026-10-19, le domaine principal
  de `public` n'était pas `$DOMAIN`). Le §3.7 suppose que `<DOMAIN>` appartient à la racine.
- DNS, `DOMAIN_REGEX` et certificat wildcard pour `auth.tibillet.coop`.
- Aucun lieu n'a déjà `auth.*`, ni une page CMS de slug `explorer` ou `recherche`.
- L'accueil, les dix fiches et les trois pages légales de la landing sont publiés. La commande ne
  vérifie que l'accueil : une fiche absente ferait répondre 404 à son ancienne adresse.
- Nom du `Client` `public`, et nombre de lignes de `public.pages_page` (0 attendu).
- Restriction de domaine de la clé MapTiler ; webhook Stripe ; Search Console.
