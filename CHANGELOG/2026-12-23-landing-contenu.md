# Le site de TiBillet dans le CMS de la landing / The TiBillet website in the landing's CMS

**Date :** 2026-12-23
**Migration :** Non
**Documentation :** Aucune page : le contenu public de tibillet.coop ne change pas avant la bascule.

## Résumé / Summary
**Quoi / What :** la commande `charger_site_tibillet` écrit dans un lieu l'accueil, vingt fiches de fonctionnalités et les trois pages légales de TiBillet. Dix fiches sont nouvelles : réservation de ressources, financement participatif, bénévolat, newsletter, réseaux sociaux, inventaire, borne de recharge, tireuse connectée, groupes et reconnaissance, restaurant. Les fiches montrent des captures d'écran du logiciel. Les bannières montrent les cartes TiBillet. Une base neuve a sa landing sur le domaine racine et son guichet de connexion sur `auth.`. / The `charger_site_tibillet` command writes the home page, twenty feature sheets and three legal pages into a venue. Ten sheets are new, with real screenshots. Banners show TiBillet cards. A fresh database serves the landing on the root domain and the login desk on `auth.`.
**Pourquoi / Why :** la landing doit avoir son contenu avant de prendre le domaine racine. / The landing needs its content before it takes the root domain.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `pages/management/commands/charger_site_tibillet.py` | Nouvelle commande. Une page présente est gardée, sauf les pages légales, toujours réécrites. `--ecraser` réécrit tout. Pose aussi l'image de fond du lieu, si le lieu n'en a pas |
| `pages/fixtures/site_tibillet/` | Textes, captures, logos, image des bannières et textes légaux en Markdown |
| `pages/static/V2/css/V2.css` | Tableau large d'un bloc Texte : il défile au lieu d'être coupé sur téléphone. Texte d'un appel à l'action : centré dans son cadre. Titre d'une bannière : les mots trop longs se coupent avec un trait d'union. Bannière d'une page sans menu latéral : l'image n'est plus agrandie à la largeur de la fenêtre (tous les lieux en V2) |
| `seo/services.py` | Les bandeaux d'évènements ne montrent plus les actions bénévoles seules, comme l'agenda |
| `Administration/management/commands/demo_data_v2.py` | Le lieu de démo `landing` reçoit ce site, puis le domaine racine. Relancer la commande ne défait pas la bascule |
| `tests/pytest/` | Les tests du guichet et des anciennes pages passent par `auth.` : ils demandent une base basculée. Les tests des réseaux sociaux ne dépendent plus de l'heure de lancement |
| `scripts/nuit_de_bascule/verifier_traefik.sh` | Contrôle aussi `auth.tibillet.coop` |
| `TECH_DOC/SESSIONS/LANDING_PUBLIQUE/MISE-EN-PROD.md` | La procédure, étape par étape |

### Captures / Screenshots
![L'accueil de TiBillet dans le CMS](images/2026-12-23-landing-contenu/01-accueil.jpg)
![Une fiche de fonctionnalité avec ses captures](images/2026-12-23-landing-contenu/02-fiche-benevolat.jpg)
![Une page légale avec son sommaire](images/2026-12-23-landing-contenu/03-page-legale.jpg)

---

## Comment tester (à la main) / Manual test
1. `docker exec lespass_django poetry run python manage.py charger_site_tibillet --schema landing`
2. Ouvrir `https://landing.tibillet.localhost/` : accueil, boutons, vingt fiches, lieux, évènements, questions, logos.
3. Ouvrir `https://landing.tibillet.localhost/features/caisse/` : renvoi vers `/caisse/`.
4. Changer le titre d'une fiche dans l'admin, puis relancer la commande : la fiche est « gardée ».
5. Changer le texte des CGU dans l'admin, puis relancer : le texte de git revient.
6. Ouvrir `/confidentialite/` sur un téléphone : le tableau défile de gauche à droite.

7. Après un `flush.sh` : `https://tibillet.localhost/` montre l'accueil de TiBillet, et la connexion passe par `https://auth.tibillet.localhost/sso/`.

### Base de dev déjà installée, sans flush
La basculer une fois, sinon les tests du guichet échouent :
`docker exec lespass_django poetry run python manage.py basculer_la_racine basculer --landing landing --guichet auth.tibillet.localhost --appliquer`

### Tests automatiques
`tests/pytest/test_landing_contenu.py`. Un test compare mot à mot les textes légaux avec les anciennes pages.
