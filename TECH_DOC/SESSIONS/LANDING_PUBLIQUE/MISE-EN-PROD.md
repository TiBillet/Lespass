# Mise en prod de la landing — étapes une par une

Chaque étape finit par un contrôle. Si le contrôle échoue, on s'arrête là.
Les étapes A à C ne changent rien pour le public. Seule l'étape D change `tibillet.coop`.

Dans les commandes, `manage` veut dire :
`docker exec lespass_django poetry run python manage.py`

## A. Avant la release (poste de dev)

1. **Relire les textes** sur `https://landing.tibillet.localhost/` : accueil, vingt fiches, pages légales.
   Pour corriger : modifier `pages/fixtures/site_tibillet/`, puis relancer
   `charger_site_tibillet --schema landing --ecraser`.
2. **Commiter** le contenu, puis **fusionner** `landing` et `main`.
3. **Traductions** : `makemessages`, skill `i18n-translate`, `compilemessages`.
4. **Suite de tests complète**, puis E2E : `make test`, `make e2e`.
5. `make check-release`, puis `make release`.

## B. Déployer le code (sans effet visible)

6. **Sauvegarde** de la base de prod, puis ce contrôle, **avant** de déployer :
   ```python
   # manage shell
   from django_tenants.utils import tenant_context
   from Customers.models import Client
   from pages.models import Page
   for lieu in Client.objects.exclude(categorie__in=["R", "W", "M"]):
       with tenant_context(lieu):
           slugs = list(Page.objects.filter(slug__in=["explorer", "recherche"]).values_list("slug", flat=True))
           if slugs: print(lieu.schema_name, slugs)
   ```
   Rien ne doit s'afficher. Dès le déploiement, `/explorer/` et `/recherche/` de chaque lieu renvoient
   vers `/federation/` : une page CMS à cette adresse ne serait plus visible. Si un lieu sort, changer
   le slug de sa page avec lui avant de continuer.
7. `make update`. Les migrations `Customers 0007` et `pages 0006` changent des listes de choix seulement.
   Contrôle : `https://tibillet.coop/` est inchangé, `https://tibillet.coop/onboard/` s'ouvre,
   `https://<un lieu>/onboard/` renvoie vers la racine, et une connexion depuis un lieu marche.
8. **État de départ.** Noter les domaines de `public` et le nom de son `Client` :
   ```python
   import os
   from Customers.models import Client, Domain
   public = Client.objects.get(schema_name="public")
   print(os.environ["DOMAIN"], public.name, list(public.domains.values_list("domain", "is_primary")))
   print(Domain.objects.filter(domain__startswith="auth.").values_list("domain", "tenant__schema_name"))
   ```
   - La valeur de `DOMAIN` doit être un des domaines de `public`. Elle peut ne pas être
     `tibillet.coop` : le code marche dans les deux cas. **Ne pas changer `DOMAIN` dans le `.env`** :
     Traefik, `ALLOWED_HOSTS` et `make update` s'en servent.
   - Le domaine **principal** de `public` doit être `tibillet.coop` : la landing le gardera comme
     principal. Sinon, le régler avant l'étape 17.
   - Aucun lieu ne doit posséder un domaine `auth.`.
9. **Réserver le guichet**, non principal :
   ```python
   Domain.objects.create(domain="auth.tibillet.coop", tenant=public, is_primary=False)
   ```
10. **DNS et certificat** : `bash scripts/nuit_de_bascule/verifier_traefik.sh`.
    La ligne `auth.tibillet.coop` doit être OK. `curl -s https://auth.tibillet.coop/robots.txt`
    doit répondre `Disallow: /` (ou une redirection vers le domaine principal, avant la bascule).

## C. Préparer la landing (invisible des moteurs)

11. **Créer le lieu** avec `https://tibillet.coop/onboard/`, adresse `nouveau`. Son nom ne doit pas
    être celui du `Client` `public` (étape 8). Noter son schéma, le wizard ne
    l'affiche pas : `Client.objects.get(domains__domain="nouveau.tibillet.coop").schema_name`.
12. **Réglages dans son admin** : nom de l'organisation, exactement `TiBillet` (il finit le titre de
    chaque page), logo, adresse, e-mail de contact, skin V2. Garder les
    évènements et les produits non publiés pour l'instant.
13. **Charger le contenu** : `manage charger_site_tibillet --schema <schema>`.
    Contrôle : vingt-six pages « créée ».
14. **Marquer le lieu** : `manage basculer_la_racine preparer --landing <schema>`, lire le résultat,
    puis la même commande avec `--appliquer`.
15. **Contrôler** sur `https://nouveau.tibillet.coop/` : `/`, `/features/`, `/features/caisse/`,
    `/mentions-legales/`, `/cgu/`, `/confidentialite/`, `/federation/`, `/sitemap.xml`.
    Regarder aussi sur un téléphone.
    Le titre de l'onglet doit finir par « | TiBillet ».
    Pendant cette préparation, `/federation/` reste lisible par les moteurs sur l'adresse provisoire :
    enchaîner la bascule dans les jours qui suivent.
16. **Clé de la carte** : la restriction de domaine MapTiler doit accepter `tibillet.coop` et
    `*.tibillet.coop`.

## D. La bascule (heure creuse, quelques secondes sans connexion)

17. **Passage à blanc** :
    `manage basculer_la_racine basculer --landing <schema> --guichet auth.tibillet.coop`
    Lire « APRÈS » : la landing a `tibillet.coop (principal)`, `public` a `auth.tibillet.coop (principal)`,
    zéro page masquée.
18. **Pour de vrai** : la même commande avec `--appliquer`.
19. **Contrôler tout de suite** :
    - `curl -sI https://auth.tibillet.coop/sso/` : pas de redirection ;
    - une connexion complète depuis un lieu, en fenêtre privée ;
    - `https://tibillet.coop/`, `/onboard/`, `/explorer/?q=test`, `/features/caisse/`, `/cgu/` ;
    - `curl -s https://tibillet.coop/ | grep robots` : pas de `noindex` ;
    - `https://tibillet.coop/sitemap.xml` : l'index du réseau ;
    - un appairage par code PIN, et la réception d'un webhook Stripe.
20. **En cas de problème, revenir** :
    `manage basculer_la_racine revenir --landing <schema> --provisoire nouveau.tibillet.coop --appliquer`

## E. Après

21. **Prévenir** : chacun retape un code à sa prochaine connexion. Les sessions ouvertes sur les lieux restent.
22. **Doc utilisateur** : wizard en quatre étapes, et les deux sources du réseau du bloc Liste.
23. **Search Console** : contrôler le sitemap et l'indexation pendant quelques jours.
24. **Garder** le domaine `nouveau.tibillet.coop` : Fedow connaît la landing sous ce nom, et le retour
    arrière en a besoin.
25. **Ménage** (étape 4 de la spec), quelques jours plus tard. Il ferme le retour arrière simple.
