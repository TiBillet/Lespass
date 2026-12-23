# La landing du réseau devient un lieu ordinaire / The network landing becomes an ordinary venue

**Date :** 2026-12-22
**Migration :** Oui : `Customers 0007_categorie_landing` (schéma public) et `pages 0006_sources_du_reseau` (tous les lieux). Des choix seulement, aucun changement de table. `manage.py migrate_schemas`
**Documentation :** https://doc.tibillet.coop/docs/creation-de-site-web-leger

## Résumé / Summary
**Quoi / What :** nouvelle catégorie de lieu « Landing du réseau », et le wizard de création d'un lieu suit le domaine racine, quel que soit le tenant qui le porte. Sur la landing, la page `/federation/` montre tout le réseau et `/sitemap.xml` reste l'index des sitemaps du réseau. Le bloc Liste du CMS a deux sources de plus, pour tous les lieux : les lieux du réseau, et les prochains évènements du réseau. Un lieu y montre lui-même et son réseau, la landing montre tout TiBillet. Le reste est interne, sans effet visible tant qu'aucun lieu n'est la landing. / New "network landing" venue category; the onboarding wizard follows the root domain, whichever tenant owns it. The landing's `/federation/` page shows the whole network and `/sitemap.xml` stays the network sitemap index. The CMS list block gets two more sources, for every venue: network venues and network next events. A venue shows itself and its network, the landing shows the whole of TiBillet. The rest is internal, with no visible change until a venue is the landing.
**Pourquoi / Why :** préparer le passage du site racine sur un vrai lieu, avec CMS, adhésions, panier et bénévolat. / Prepares moving the root site to a real venue.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Customers/models.py` | Catégorie `LANDING`, fonction `tenant_de_la_racine()` |
| `Customers/migrations/0007_categorie_landing.py` | Choix de catégorie |
| `Administration/nettoyage_des_lieux.py` | La landing n'est jamais proposée à la suppression |
| `BaseBillet/views.py` | La landing figure dans les lieux connus de Fedow. `FederationViewset.list` : tout le réseau sur la landing |
| `TiBillet/urls_tenants.py` | `/explorer/` et `/recherche/` renvoient en 301 vers `/federation/`, recherche gardée. `/features/<slug>/` renvoie en 301 vers la page CMS `/<slug>/`. Routes `/sitemap-root.xml` et `/api/discovery/` |
| `TiBillet/views_sitemap.py` | Nouveau : sitemap du lieu, ou index du réseau sur la landing |
| `BaseBillet/sitemap.py` | `/federation/` toujours dans le sitemap de la landing |
| `seo/tasks.py` | La landing n'est pas dans l'index des sitemaps, mais reste sur la carte |
| `discovery/views.py` | L'appairage par code PIN répond sur la racine et la landing, 404 sur un lieu |
| `seo/views_common.py` | `robots.txt` fermé sur `auth.<DOMAIN>` |
| `Administration/management/commands/install.py` | Domaine `auth.<DOMAIN>` sur le schéma public (nouvelles installations) |
| `Administration/management/commands/demo_data_v2.py`, `flush.sh` | Sixième lieu de démo : `landing`, sur `landing.<DOMAIN>` |
| `pages/models.py`, `pages/migrations/0006_sources_du_reseau.py` | Slugs `explorer` et `recherche` réservés. Sources `LIEUX_DU_RESEAU` et `EVENEMENTS_DU_RESEAU` du bloc Liste |
| `pages/admin.py` | Ces deux sources sont proposées si le module fédération est actif, et toujours sur la landing |
| `pages/templatetags/pages_tags.py`, `pages/templates/pages/{V2,classic}/partials/bloc_liste.html` | Rendu des deux sources |
| `seo/services.py`, `seo/views.py` | `lieux_du_bandeau()` et `evenements_du_bandeau()` : tout TiBillet, sans les évènements privés. `lieux_du_reseau()` et `evenements_du_reseau()` : le réseau du lieu, avec les règles de `/federation/` et de l'agenda |
| `BaseBillet/views.py` | Le calcul des voisins de `/federation/` est dans `seo/services.py`, `uuids_des_voisins_du_lieu()`, partagé avec le bloc |
| `seo/templates/seo/partials/bandeau_*.html`, `seo/static/seo/bandeaux_reseau.css` | Bandeaux et styles sortis de `landing.html` et `seo.css`. Pause au clavier, copie de la boucle hors du parcours clavier. Un bandeau trop court pour remplir la largeur reste fixe |
| `pages/templates/pages/{V2,classic,faire_festival}/shell.html`, `pages/static/V2/css/V2.css` | Chargement et couleurs des bandeaux |
| `api_v2/GUIDELINES.md` | Liste des sources du bloc Liste |
| `pages/templates/pages/V2/vues/reseau.html` | Le lien « Réseau TiBillet » est absent sur la landing |
| `Customers/management/commands/basculer_la_racine.py` | Nouvelle commande : `preparer`, `basculer`, `revenir`. Passage à blanc par défaut, `--appliquer` pour écrire |
| `onboard/views.py` | Le wizard renvoie vers le tenant qui possède `DOMAIN` |

### Captures / Screenshots
![Les lieux et les prochains évènements du réseau dans une page CMS, skin V2](images/2026-12-22-landing-lieu-ordinaire/01-briques-du-reseau.jpg)
![Les deux mêmes blocs sur un lieu ordinaire : ses voisins, et un bandeau court qui reste fixe](images/2026-12-22-landing-lieu-ordinaire/02-briques-sur-un-lieu.jpg)
![Après la bascule en dev : la landing répond sur le domaine racine](images/2026-12-22-landing-lieu-ordinaire/03-landing-sur-la-racine.jpg)
![Après la bascule en dev : l'explorer est la page fédération de la landing](images/2026-12-22-landing-lieu-ordinaire/04-explorer-de-la-landing.jpg)

### Documentation
Dans « Site web personnalisé », la liste automatique peut aussi montrer les lieux de votre réseau et leurs prochains évènements.
/ In the custom website page, the automatic list can also show your network's venues and their next events.

---

## Comment tester (à la main) / Manual test
1. Ouvrir `https://tibillet.localhost/onboard/` : le wizard s'affiche.
2. Ouvrir `https://lespass.tibillet.localhost/onboard/identity/?invite=abc` : renvoi vers la même adresse sur `tibillet.localhost`, invitation gardée.
3. Faire l'étape 2 en étant connecté sur le lieu : on reste connecté sur le wizard.
4. Ouvrir `https://lespass.tibillet.localhost/recherche/?q=lespass` : renvoi vers `/federation/?q=lespass`, champ de recherche rempli.
5. En dev, passer `lespass` en catégorie `L` : `/federation/` montre tous les lieux, voisins ou non. Remettre la catégorie `S` ensuite.
6. Après un flush : `https://landing.tibillet.localhost/sitemap.xml` rend l'index du réseau, `/sitemap-root.xml` ses propres pages, et `https://auth.tibillet.localhost/robots.txt` répond `Disallow: /`.
7. Sur `lespass`, module fédération actif, ajouter dans une page un bloc Liste, source « Les lieux du réseau » : on voit les mêmes lieux que sur `/federation/`. Avec « Les prochains évènements du réseau » : les évènements de `lespass` et des lieux qu'il a ajoutés. Module éteint : les deux sources ne sont plus proposées.
8. Ouvrir `https://tibillet.localhost/` : les deux bandeaux défilent comme avant et s'arrêtent au survol et au clavier.

9. `docker exec lespass_django poetry run python manage.py basculer_la_racine preparer --landing lespass` : la commande montre l'état avant et après, puis « PASSAGE À BLANC ». La catégorie de `lespass` n'a pas changé.
10. Aller-retour réel en dev, avec un lieu `landing` : `basculer --landing landing --guichet auth.tibillet.localhost --appliquer`. `https://tibillet.localhost/` montre la landing et la connexion d'un lieu passe par `auth.tibillet.localhost`. Puis `revenir --landing landing --provisoire landing.tibillet.localhost --appliquer` : tout redevient comme avant.

### Tests automatiques
`tests/pytest/test_landing_racine.py`, `tests/pytest/test_landing_explorer.py`, `tests/pytest/test_landing_sitemap.py`, `tests/pytest/test_landing_appairage.py`, `tests/pytest/test_landing_fiches.py`, `tests/pytest/test_landing_briques.py`, `tests/pytest/test_landing_bascule.py`
