<h1 align="center">
  <!-- CAPTURE : Logo TiBillet (le logo actuel ou un nouveau si vous en avez un) -->
  <br>
  TiBillet
  <br>
</h1>

<h3 align="center">
  Billetterie, caisse, cashless, adhésion, monnaie locale — fabriqués en commun.
</h3>

<p align="center">
  <a href="https://codecommun.coop">Coopérative Code Commun</a> ·
  <a href="https://tibillet.coop">Documentation</a> ·
  <a href="https://codecommun.tibillet.coop/contrib">Budget contributif</a> ·
  <a href="https://discord.gg/ecb5jtP7vY">Discord</a> ·
  <a href="./README.en.md">🇬🇧 English</a>
</p>

<p align="center">
  <img alt="Licence" src="https://img.shields.io/badge/licence-AGPLv3-blue">
  <img alt="Django" src="https://img.shields.io/badge/Django-4.2-green">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.11-blue">
  <a href="./GUIDELINES.md#tests"><img alt="Tests unitaires" src="https://img.shields.io/badge/tests-pytest-brightgreen"></a>
  <a href="./GUIDELINES.md#tests"><img alt="Tests E2E" src="https://img.shields.io/badge/E2E-Playwright-brightgreen"></a>
</p>

<!-- CAPTURE : screenshot_hero.png — La capture la plus parlante du projet. Je suggère l'agenda public d'un lieu avec des événements, ou un montage de 2-3 écrans (agenda + caisse + carte NFC). Format large, 1200px minimum. -->

---
> **🇬🇧 English speakers:** TiBillet is a federated, open-source toolkit for ticketing, POS, NFC cashless payments, memberships, and local currencies — built as a digital commons by the [Code Commun Cooperative](https://codecommun.coop). [Read more in English →](./README.en.md)

> **🤝 Vous voulez contribuer ?** Un énorme merci d'avance ! TiBillet se veut être un commun numérique centré sur la convivialité humaine. Que vous soyez humain ou agent IA, lisez le fichier de contribution **[GUIDELINES.md](./GUIDELINES.md)** et venez discuter avec nous sur Matrix ou Discord (liens en [bas de page](#contact)).

---


## TiBillet, c'est quoi ?

TiBillet est un ensemble d'outils libres pour les lieux culturels, les festivals, les associations et les tiers-lieux : billetterie en ligne, caisse enregistreuse, cashless par carte NFC, gestion d'adhésions, monnaie locale et monnaie temps.

Mais TiBillet n'est pas qu'un logiciel. C'est un **commun numérique**, construit par et pour les gens qui s'en servent. Plusieurs centaines de lieux et organisations, plus d'une vingtaine en contribution active, une coopérative pensée comme un commun juridique, et l'idée simple que les outils qui font tourner nos lieux de vie ne devraient appartenir à personne d'autre qu'à ceux qui les utilisent.

**Le principe :** Un outil de création de fédération à travers des agendas et billetteries, une caisse enregistreuse et carte NFC unique, valable dans tout le réseau. Pas de frais d'activation, pas de date d'expiration, pas de dark pattern. Vous rechargez quand vous voulez, vous dépensez où vous voulez, vous vous faites rembourser quand vous voulez. Et la carte sert aussi de carte d'adhésion, de porte-monnaie local et/ou de monnaie temps.

**Alternatives à :** Weezevent, HelloAsso, Cyclos, L'Addition, Ulule, tout logiciel de caisse et de restauration...

Mais TiBillet va encore plus loin car pensé pour créer des fédérations : une billetterie peut se fédérer à d'autres pour créer des agendas communs. Des caisses peuvent lire les mêmes cartes NFC pour faire des monnaies locales. Des collectifs peuvent fédérer des producteurs pour créer une caisse sociale alimentaire.

TiBillet se connecte au **fediverse** : les événements sont publiés sur [Mobilizon](https://joinmobilizon.org) et annoncés sur [Mastodon](https://joinmastodon.org).


---

## Fonctionnalités

Chaque lieu active seulement les modules dont il a besoin. Ils sont rangés en cinq domaines, comme dans l'administration.

### 🌐 Espace en ligne — ce que votre public retrouve sur votre site

| Module | Ce qu'il fait | Code |
| --- | --- | --- |
| **Agenda et billetterie** | Publier vos événements et vendre les billets : tarifs, codes promo, QR codes, scan à l'entrée. | [BaseBillet/](./BaseBillet/) |
| **Site web personnalisé** | Composer les pages publiques du lieu à partir de blocs prêts à l'emploi. | [pages/](./pages/) |
| **Adhésion, abonnement et pass** | Proposer des adhésions, abonnements et pass, et suivre qui en fait partie. Vérification au scan, tarifs préférentiels. | [BaseBillet/](./BaseBillet/) |
| **Réservation de ressources** | Ouvrir vos salles, machines et équipements à la réservation par créneaux. | [booking/](./booking/) |
| **Bénévolat** | Publier les jours où vous avez besoin de monde : chacun s'inscrit en un clic. | [booking/](./booking/) |
| **Groupes et reconnaissance** | Ranger les personnes en groupes (cuisinier, stagiaire, adhérent), reconnaître leur engagement et leur écrire par groupe. | [openbadge/](./openbadge/) |

### 🏪 Laboutik — prendre les commandes et encaisser au bar comme en cuisine

| Module | Ce qu'il fait | Code |
| --- | --- | --- |
| **Caisse & restaurant** | Point de vente tactile, grille d'articles, plusieurs moyens de paiement, commandes envoyées en cuisine. | [laboutik/](./laboutik/) |
| **Inventaire** | Stock par article, seuil d'alerte, journal des mouvements, mise à jour en temps réel. | [inventaire/](./inventaire/) |
| **Rapports et comptabilité** | Clôtures de caisse, plan comptable, export FEC, bilans billetterie, PDF et CSV. | [comptabilite/](./comptabilite/) |
| **Impression thermique** | Tickets, reçus, clôtures, bons de commande en cuisine : Sunmi Cloud, réseau local, imprimante intégrée. | [laboutik/printing/](./laboutik/printing/) |

> **Attestation légale de caisse.** Pour une instance hébergée par la coopérative (sur [tibillet.coop](https://tibillet.coop)), la coopérative TiBillet peut fournir sur demande l'attestation de conformité obligatoire demandée par l'administration fiscale. Écrivez-nous à [contact@tibillet.re](mailto:contact@tibillet.re).

### 🔗 Réseau — relier votre lieu, faire circuler les monnaies, annoncer vos événements

| Module | Ce qu'il fait | Code |
| --- | --- | --- |
| **Fédération et agenda participatif** | Partager vos événements avec le réseau TiBillet et laisser le public en proposer. Carte publique des lieux du réseau. | [BaseBillet/](./BaseBillet/) · [seo/](./seo/) |
| **Monnaies locales, temps, SSA et cashless** | Faire circuler monnaies locales, monnaie temps et SSA sur une même carte NFC, valable dans tout le réseau. Recharge en ligne ou sur place, paiement multi-lieux. | [fedow_core/](./fedow_core/) |
| **Newsletter** | Envoyer à votre public les événements de l'agenda et les rappels d'adhésion (Ghost, Brevo). | [newsletter/](./newsletter/) |
| **Réseaux sociaux** | Annoncer vos événements sur Instagram et Mastodon, et les copier sur Mobilizon. | [reseaux_sociaux/](./reseaux_sociaux/) |

### 🤝 Contributions — financer et décider ensemble des initiatives du lieu

| Module | Ce qu'il fait | Code |
| --- | --- | --- |
| **Financement participatif et budgets contributifs** | Initiatives, votes, financement participatif, co-rémunération transparente. | [crowds/](./crowds/) |

### 🖥️ Matériel — les machines du lieu

| Module | Ce qu'il fait | Code |
| --- | --- | --- |
| **Kiosque : borne libre-service** | Laisser le public recharger sa carte seul, par carte bancaire. | [kiosk/](./kiosk/) |
| **Tireuses connectées** | Servir à la tireuse avec la carte : accès par badge, volumes comptés, écran d'affichage. | [controlvanne/](./controlvanne/) |
| **Appli Scan** | Appli mobile pour scanner les billets et les adhésions à l'entrée. | [scan-app/](./scan-app/) |
| **Caisse sur tablette ou Raspberry Pi** | Applications de caisse pour terminal Android avec lecteur NFC, et pour Raspberry Pi ou ordinateur. | [Android](./laboutik_client_android_v2/) · [Pi](./laboutik_client_pi_desktop_v2/) |

### Et aussi

- **API sémantique** : vocabulaire schema.org / JSON-LD, clé API, endpoints REST. [→ api_v2/](./api_v2/)
- **Récap du matin et alertes** : un e-mail quotidien aux admins du lieu, avec les points qui demandent leur attention. [→ alertes/](./alertes/)

<!-- CAPTURES : Pour chaque module, une capture dans le dossier Presentation/ ou docs/img/. Format suggéré : 800x500px, thème clair. Voici la liste :

1. screenshot_agenda.png — Page publique d'un lieu avec la liste des événements à venir
2. screenshot_caisse.png — La grille d'articles POS avec les tuiles (idéalement avec une pastille stock visible)
3. screenshot_cashless.png — L'écran de paiement NFC ou le retour carte avec le solde
4. screenshot_adhesion.png — La page publique d'adhésion ou l'admin avec la liste des membres
5. screenshot_admin_bilan.png — La page bilan billetterie dans l'admin Unfold (montre le côté pro)
6. screenshot_contrib.png — La page /contrib avec les initiatives et budgets
7. screenshot_inventaire.png — La fiche stock admin avec le formulaire d'actions
8. photo_carte_nfc.jpg — Une vraie carte TiBillet recto/verso (le totem physique du projet)
9. screenshot_caisse_festival.png — La caisse en mode festival si le rendu est différent

Optionnels mais impactants :
10. photo_terrain_festival.jpg — Photo de festival ou de lieu avec TiBillet en action
11. schema_architecture.png — Schéma simple de la fédération (lieux + carte partagée + Fedow)
-->

---

Documentation en cours d'écriture collaborative et disponible en français sur : https://tibillet.coop/

L'ancienne documentation EN/FR est toujours disponible ici : https://tibillet.github.io/documentation_v2/

---

## En production, pour de vrai

TiBillet n'est pas un prototype. C'est un outil en production depuis 2018, né au [Manapany Festival](https://www.manapany-festival.re/) à La Réunion, aujourd'hui déployé sur plusieurs centaines de lieux — des cafés associatifs aux festivals de 15 000 personnes.

Quelques exemples de ce que TiBillet rend possible aujourd'hui :

- **4 festivals à Montpellier** partagent la même carte NFC pour 15 000 festivaliers. Une carte, quatre lieux, zéro bracelet jetable.
- **Un collectif citoyen en Normandie** distribue 100 cartes pour de l'aide alimentaire solidaire (Sécurité Sociale de l'Alimentation). Chaque carte est créditée de 100 €, peu importe ce que la personne a payé. Pas de contrôle, pas de case "précaire" à cocher — juste de la dignité.
- **La Raffinerie à La Réunion**, une ancienne sucrière reconvertie en tiers-lieu, utilise une monnaie temps : les heures passées sur les chantiers participatifs du mercredi sont comptabilisées sur la carte, échangeables contre des services ou des boissons au bar associatif le soir.
- **Des bars associatifs** vérifient l'adhésion automatiquement au scan NFC — fini le fichier Excel que personne ne consultait.

---

## Démarrage rapide

TiBillet tourne dans Docker. Pour lancer l'environnement de développement :

```bash
git clone https://github.com/TiBillet/Lespass.git
cd Lespass
cp env_example .env        # Configurer les variables d'environnement
                           # (les valeurs par défaut conviennent pour le dev)

# Certificat HTTPS de dev (mkcert) — cf. TLS_CERT_NAME dans le .env.
# Une seule fois par machine : installer mkcert, puis sa CA locale
sudo apt install libnss3-tools mkcert    # Fedora : sudo dnf install nss-tools mkcert
mkcert -install
# Dans le dépôt (guillemets simples OBLIGATOIRES autour du wildcard) :
mkdir -p certs
mkcert -cert-file certs/dev.pem -key-file certs/dev-key.pem 'tibillet.localhost' '*.tibillet.localhost'
# Vérifier : la sortie doit contenir DNS:tibillet.localhost, DNS:*.tibillet.localhost
openssl x509 -in certs/dev.pem -noout -ext subjectAltName

# Créer le network (une seule fois par machine)
docker network create frontend

# Lancer la stack (le premier lancement build l'image : compter ~15 min) :
docker compose up -d

# Données de démo / dev (base remise à zéro, fixtures installées). flush.sh arrête
# Celery pendant le flush, puis le relance à la fin.
docker exec lespass_django ./flush.sh --no-runserver

# Lancer le serveur de dev (aussi pour les fois suivantes, sans refaire le flush)
docker exec -ti lespass_django bash -ic rsp
# Les e-mails (confirmation de compte, etc.) arrivent dans Mailpit :
# https://mailpit.tibillet.localhost
```

L'application est accessible sur 
- `https://lespass.tibillet.localhost`
- `https://lespass.tibillet.localhost/laboutik/caisse/` (caisse LaBoutik, intégrée à Lespass)

> **Prérequis :** Docker, Docker Compose, et un reverse proxy Traefik (inclus dans le compose).

> **Refaire un flush :** Fedow a sa propre base (volume `fedow_database`), que `flush.sh` ne vide pas. Un second flush échoue alors avec `Public pem not match`. Repartir de volumes vides, puis rejouer la séquence de flush : `docker compose down -v && docker compose up -d`.

Pour les détails d'installation, de configuration et de déploiement en production : [→ Documentation complète](https://tibillet.coop)

---

## Tests et mise en production

Lancer les tests : [GUIDELINES.md › Tests](./GUIDELINES.md#tests). Mettre à jour la production : [GUIDELINES.md › Mettre à jour la production](./GUIDELINES.md#mettre-a-jour-la-production).

---

## Architecture technique

Le **mono-repo** est presque terminé : les trois services historiques (Lespass, LaBoutik, Fedow) deviennent un seul projet Django multi-tenant, fait d'une trentaine d'apps.

```
TiBillet (mono-repo)
│
├── Socle
│   ├── Customers/        Les lieux (tenants django-tenants) et leurs domaines
│   ├── AuthBillet/       Comptes utilisateurs, connexion, SSO
│   ├── Administration/   Admin Django (Unfold), tableau de bord, récap du matin
│   ├── root_billet/      Configuration globale de l'instance
│   ├── onboard/          Création d'un compte lieu
│   ├── wsocket/          WebSocket (Django Channels)
│   └── alertes/          Alertes envoyées aux admins
│
├── Espace en ligne
│   ├── BaseBillet/       Événements, billets, adhésions, réservations, panier
│   ├── pages/            Site web par blocs
│   ├── booking/          Réservation de ressources, plannings de bénévoles
│   ├── openbadge/        Groupes et reconnaissance
│   ├── crowds/           Budget contributif, financement participatif
│   ├── seo/              Cache SEO, carte publique du réseau, observatoire
│   └── tibrss/           Flux RSS
│
├── Caisse et matériel
│   ├── laboutik/         Caisse enregistreuse, impression
│   ├── inventaire/       Stocks
│   ├── comptabilite/     Clôtures, plan comptable, exports
│   ├── kiosk/            Bornes libre-service
│   ├── controlvanne/     Tireuses connectées
│   ├── discovery/        Appairage des terminaux par code PIN
│   └── QrcodeCashless/   Cartes NFC
│
├── Monnaies et paiements
│   ├── fedow_core/       Portefeuille fédéré, tokens, multi-devises
│   ├── fedow_public/     Monnaies partagées entre lieux
│   ├── fedow_connect/    Client de l'ancien serveur Fedow
│   └── PaiementStripe/   Paiements, abonnements, webhooks Stripe
│
├── Communication
│   ├── newsletter/       Newsletter (Ghost, Brevo)
│   └── reseaux_sociaux/  Instagram, Mastodon, Mobilizon
│
└── API
    ├── api_v2/           API sémantique schema.org / JSON-LD
    ├── ApiBillet/        API v1 (historique)
    └── MetaBillet/       Annuaire des événements et produits entre lieux
```

**Stack :** Django 4.2, Python 3.11, PostgreSQL 13 (multi-tenant via django-tenants), Redis, Celery, HTMX + Bootstrap 5, Django Channels (WebSocket).

**Pas de SPA, pas de framework JavaScript lourd.** Le rendu est côté serveur. Les interactions dynamiques passent par HTMX. Le JavaScript est minimal (toasts et petites interactions). C'est un choix délibéré : le code doit pouvoir être lu et modifié par des développeur·euses non-expert·es qui rejoignent la coopérative.

---

## Plus qu'un logiciel libre

TiBillet est sous licence AGPLv3. Ça garantit que le code restera libre — personne ne peut le verrouiller, le fermer, le privatiser.

Mais on pense que le logiciel libre, aussi génial soit-il, ne suffit pas. Un dépôt Git avec une licence libre, c'est une ressource ouverte. Ce n'est pas encore un commun. Des tanks roulent sur Linux. Les plus grandes entreprises du monde construisent leur fortune sur du logiciel libre. La licence protège le code. Elle ne protège ni les usages, ni les gens.

**Nous n'avons pas choisi de "faire un commun". On fabrique en commun, parce que TiBillet n'aurait jamais pu être construit autrement.**

La monnaie temps de la Raffinerie, c'est une idée qui a émergé des chantiers du mercredi matin — pas d'un cahier des charges. La SSA en Normandie, c'est un collectif citoyen qui a dit "on a besoin de ça" et qu'on a accompagné sur place. Le mode festival, c'est le retour de dix ans de bénévoles derrière des tireuses à bière à 2h du matin. Aucun de ces usages n'aurait été inventé par une équipe de développeurs seuls dans un bureau, ni par un modèle d'IA entraîné sur du code — parce que ces solutions viennent des gens qui vivent les problèmes, pas de ceux qui imaginent les résoudre.

On s'appuie sur les travaux d'[Elinor Ostrom](https://fr.wikipedia.org/wiki/Elinor_Ostrom) pour penser ce qu'on fait. Un commun, c'est trois choses indissociables :

- **Une ressource partagée** — le logiciel, oui, mais surtout tout ce qu'il permet : l'agenda fédéré, la carte partagée, les données qui restent chez vous.
- **Une communauté vivante** — les lieux qui s'en servent, qui remontent des besoins, qui testent, qui documentent. C'est le point de départ, pas un bonus.
- **Une gouvernance organisée** — la [coopérative Code Commun](https://codecommun.coop), structurée en SCIC avec trois collèges (animateur·ices, contributeur·ices, utilisateur·ices), où chaque voix compte pareil.

> « Un logiciel libre qui dort au fond d'une forge Git ne change pas le monde. Un commun vivant, partagé, documenté et soutenu, si. »
> — [Charte Code Commun](https://codecommun.coop/docs/Fabrique/commun_numerique)

Pour aller plus loin : [Qu'est-ce qu'un commun numérique ?](https://codecommun.coop/docs/Fabrique/commun_numerique) · [Charte et valeurs](https://codecommun.coop/docs/Fabrique/charte)

---

## Contribuer

TiBillet ne fonctionne pas avec des "issues" et des "pull requests" dans le vide. On construit ensemble.

### Le budget contributif

On met les sous sur la table — littéralement. Sur [codecommun.tibillet.coop/contrib](https://codecommun.tibillet.coop/contrib), vous trouverez les chantiers en cours, les budgets associés et les contributions de chacun·e. Vous choisissez une tâche, vous décidez comment vous voulez être rémunéré·e (ou pas — le bénévolat est bienvenu aussi), et c'est validé collectivement.

C'est ce qu'on appelle le **budget contributif** : pas de manager qui attribue les tâches, pas de hiérarchie qui décide des salaires. Chacun·e évalue ses besoins en transparence.

<!-- CAPTURE : screenshot_contrib.png — La page /contrib si pas déjà placée plus haut -->

### Comment on travaille

- **Sessions de pair à pair** — Tous les jeudis et vendredis, en visio, on code ensemble. Pas besoin d'être expert·e.
- **Déplacements sur le terrain** — On ne construit pas depuis un bureau. On va dans les lieux, on installe, on forme, on écoute les retours. C'est comme ça qu'émergent les vraies fonctionnalités.
- **Réunions mensuelles ouvertes** — Le premier lundi de chaque mois, tout le monde est invité. On parle de ce qui marche, de ce qui coince, de ce qu'on veut construire ensuite.
- **Discord & Matrix** — Pour le quotidien, les questions, les coups de main.

### Par où commencer

1. **Venez discuter** sur [Discord](https://discord.gg/ecb5jtP7vY) — on vous accueille, on vous oriente.
2. **Consultez les chantiers** sur le [budget contributif](https://codecommun.tibillet.coop/contrib) — il y a des tâches de tous niveaux, de la documentation à l'architecture Django.
3. **Lisez le [GUIDELINES.md](./GUIDELINES.md)** pour les conventions de code (FALC, HTMX, ViewSets, etc.).
4. **Proposez une idée** — si un besoin revient dans 3-4 lieux, on s'y colle.

> Le code suit le principe **FALC** (Facile À Lire et Comprendre) : noms de variables explicites, commentaires bilingues FR/EN, logique lisible de haut en bas, pas de magie. Parce qu'un commun numérique, ça implique que le code soit accessible à celles et ceux qui veulent s'en emparer.

---

## Qui fabrique TiBillet

TiBillet est porté par la [Coopérative Code Commun](https://codecommun.coop), une SCIC (Société Coopérative d'Intérêt Collectif) basée à La Réunion.

### Soutiens

- Lauréat **France 2030** — Appel à projet "Billetterie innovante" du ministère de la Culture.
- [JetBrains](https://jb.gg/OpenSourceSupport) — Licences open source.

---

## Licence

[AGPLv3](./LICENSE) — Libre, et ça le restera.

---

## Contact

- **Discord** : [discord.gg/ecb5jtP7vY](https://discord.gg/ecb5jtP7vY)
- **Matrix** : https://matrix.to/#/#tibillet:tiers-lieux.org
- **Email** : [contact@tibillet.re](mailto:contact@tibillet.re)
- **Site** : [tibillet.coop](https://tibillet.coop)
- **Coopérative** : [codecommun.coop](https://codecommun.coop)
