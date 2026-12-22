# CHANTIER 01 — Le code, sans effet visible

**Statut :** plan validé le 2026-12-22. Tâches 1 à 9 faites (non commitées).

**Adresses de dev** (validées le 2026-12-22, posées par `flush.sh`) : `landing.tibillet.localhost`
pour la landing (schéma `landing`) avant la bascule, `tibillet.localhost` après ;
`auth.tibillet.localhost` pour le guichet (schéma `public`).
**Spec :** [SPEC.md](SPEC.md), étape 1.
**Règle git :** le mainteneur commit. Jamais de mention de Claude.

**But :** après ce chantier, la prod se comporte comme avant. Une landing peut être créée et
préparée, et la bascule est prête. `urls_public` ne change pas.

**Pour chaque tâche :** charger `djc` (et `unfold` ou `tibillet-ui` si noté), écrire le test, le voir
échouer, coder, lancer les fichiers de test ciblés, `lint_files` sur chaque fichier touché.
Jamais `ruff format` ni `--fix` sur un fichier existant.

---

## Tâche 1 — Catégorie `LANDING` (codée)
- `Customers/models.py` : `LANDING = 'L'`, libellé `_("Landing du réseau")`. Migration `Customers 0007`
  (schéma `public` seul).
- `Administration/nettoyage_des_lieux.py:47` : `"L": "landing du réseau"`.
- Ajouter `Client.LANDING` à `BaseBillet/views.py:1360`. Rien dans `ApiBillet/views.py` : les routes de
  `TenantViewSet` sont commentées (`ApiBillet/urls.py:7`).
- **Tests :** une landing sans activité n'est jamais proposée à la suppression ; elle figure dans
  les infos des lieux.

## Tâche 2 — Le tenant qui possède la racine (codée)
- `Customers/models.py`, à côté de `lieu_en_moteur_legacy()` :

```python
def tenant_de_la_racine():
    """
    Le tenant qui possède le domaine <DOMAIN> : `public` avant la bascule, la landing après.
    / The tenant owning <DOMAIN>: `public` before the switch, the landing after.
    """
    domaine_racine = Domain.objects.select_related("tenant").get(
        domain=os.environ["DOMAIN"]
    )
    return domaine_racine.tenant
```

- `onboard/views.py:742` : `_redirect_to_root_if_tenant` compare le tenant courant à
  `tenant_de_la_racine()`, puis redirige vers son domaine principal. Remplace le test
  `schema_name == "public"` et la recherche de `Client.ROOT`.
- **Tests :** racine sur `public`, le wizard y est servi et un lieu y renvoie ; racine sur la landing,
  même chose avec la landing, et `public` y renvoie aussi. Le jeton `?sso=` suit toujours.

## Tâche 3 — Fédération de la landing = explorer (codée)
- `BaseBillet/views.py`, `FederationViewset.list` : branche `LANDING` avec `build_explorer_data()`,
  sans voisins, tags ni `memberOf`.
- `TiBillet/urls_tenants.py` : `/explorer/` et `/recherche/` en 301 vers `/federation/`, query string
  gardée (`RedirectView`, `query_string=True`), avant `BaseBillet.urls` et le CMS.
- `pages/models.py` : `explorer` et `recherche` dans `SLUGS_RESERVES`. `features` reste libre : c'est
  la page index des fiches.
- **Tests :** la landing voit un lieu qui n'est pas son voisin, un lieu ordinaire ne le voit pas ;
  `?q=` survit à la redirection ; la page est en `index, follow`.

## Tâche 4 — Sitemaps et robots (codée)
- `/sitemap.xml` (`urls_tenants.py:33`) : une vue explicite rend l'index du réseau si `LANDING`,
  sinon le sitemap du lieu. Garder le nom de route actuel.
- `/sitemap-root.xml` : le sitemap ordinaire, mêmes sections.
- `seo/tasks.py`, boucle de `SITEMAP_INDEX` : sauter la catégorie `L`. Elle reste dans
  `AGGREGATE_LIEUX`.
- `BaseBillet/sitemap.py` : `federation-list` toujours présent pour la landing.
- `seo/views_common.py`, `robots_txt` : `Disallow: /` si l'hôte commence par `auth.`.
- **Tests :** index sans la landing, `sitemap-root.xml` avec ses pages CMS, sitemap d'un lieu
  inchangé, robots de `auth.` fermé et de la racine ouvert.

## Tâche 5 — Appairage (codée)
- `TiBillet/urls_tenants.py` : `path('api/discovery/', …)` AVANT `re_path(r'^api/', …)`.
- `discovery/views.py` : 404 si la catégorie du tenant n'est ni `ROOT` ni `LANDING`.
- **Tests :** réponse sur la racine et la landing, 404 sur un lieu.

## Tâche 6 — Anciennes adresses des fiches (codée)
- `TiBillet/urls_tenants.py` : `/features/<slug>/` en 301 vers la page CMS de même slug.
- **Test :** la redirection arrive sur une page publiée, en 200.

## Tâche 7 — Les deux sources du bloc `LISTE` (codée)
- `pages/models.py` : `LIEUX_DU_RESEAU` et `EVENEMENTS_DU_RESEAU`. Migration `pages 0006`
  (choix seulement, aucun changement de table).
- `seo/services.py` : extraire de `seo/views.py:130-196` la préparation des deux listes. L'ancienne
  landing et le CMS appellent la même fonction.
- Extraire les deux bandeaux de `landing.html` en partiels, et leur CSS de `seo.css` en un fichier
  chargé par les deux. L'ancienne landing doit rester identique à l'œil.
- `bloc_liste.html` des skins `V2` et `classic` : deux branches. Sans elles, une source inconnue
  affiche les sous-pages.
- « Voir tous » pointe vers `/federation/` dans le CMS, `/explorer/` sur l'ancienne landing.
- `pages/admin.py`, `BlocAdminForm` : retirer ces deux choix si le tenant n'est pas la landing.
- **Tests :** rendu avec et sans données, choix absents sur un lieu, aperçu admin. Capture Chrome.
- **Élargi à tous les lieux** (décision du 2026-12-22) : un lieu montre lui-même et son réseau, la
  landing montre tout TiBillet. L'admin propose les deux sources si le module fédération est actif.
  Remplace la règle « landing seulement » ci-dessus.
- **À retenir pour la bascule :** le bloc « lieux » suit `nombre_max` (6 par défaut, 100 au plus).
  Mettre 100 pour retrouver le bandeau de l'ancienne landing.

## Tâche 8 — Commande `basculer_la_racine` (codée)
`Customers/management/commands/basculer_la_racine.py`. Passage à blanc par défaut, `--appliquer`
pour écrire. Elle affiche l'état des domaines avant et après.

| Action | Effet |
|---|---|
| `preparer --landing <schema>` | Pose la catégorie `L`. Refuse s'il existe déjà une landing. |
| `basculer --landing <schema> --guichet <domaine>` | Donne à la landing tous les domaines de `public` sauf les `auth.*`, garde le même domaine principal, rend le guichet principal sur `public`, décoche `noindex` sur les pages. |
| `revenir --landing <schema> --provisoire <domaine>` | Rend les domaines à `public`, avec le même principal ; `<provisoire>` redevient principal de la landing. Recoche `noindex` sur toutes ses pages. |

- `transaction.atomic`, `Domain.save()` et jamais `.update()` : `save()` garde un seul domaine
  principal par tenant.
- Après le commit : vider `canonical_primary_domain:<schema>` dans le `tenant_context` de chacun des
  deux tenants, puis lancer `refresh_seo_cache`.
- Refus si `basculer` laisse un tenant sans domaine principal, ou si l'accueil CMS n'est pas publié.
- **Tests :** passage à blanc sans écriture ; bascule puis connexion complète d'une personne sur un
  lieu ; bascule puis retour = état de départ ; cache vidé pour les deux schémas.

## Tâche 9 — Vérification et trace (faite le 2026-12-22)
- **Aller-retour réel en dev** sur un lieu `landing` créé sans flush, avec une connexion dans Chrome
  aux trois états. 46 réponses HTTP relevées avant, pendant et après : le retour rend l'état de départ.
- Pendant la bascule, `/features/`, `/mentions-legales/`, `/cgu/` et `/confidentialite/` répondent 404
  tant que ces pages ne sont pas publiées dans le CMS de la landing.
- La redirection vers le domaine principal n'est pas testable en `.localhost` : à contrôler en prod.
- Tests ciblés : `test_sso_guichet`, `test_connexion_par_code`, `test_seo_*`, `test_federation_*`,
  `test_discovery_*`, `test_appairage_unifie`, `test_pages*`, `onboard/tests`. Suite complète sur accord.
- En dev : aller-retour complet de la bascule, avec une vraie connexion dans Chrome à chaque état.
- `CHANGELOG/AAAA-MM-JJ-landing-code.md`, captures, et signaler les chaînes à traduire.

## Ordre et déploiement
1 et 2 d'abord. 3 à 7 sont indépendantes. 8 dépend de 1, 2 et 7. Deux migrations : `Customers 0007`
(`public`) et `pages 0006` (tous les schémas, sans changement de table). `make update` peut mélanger
anciens et nouveaux workers : rien ne change tant que les domaines ne bougent pas.
