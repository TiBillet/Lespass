# CHARGE — Banc de mesure : un festival de 30 000 personnes

> **Hub :** [INDEX.md](INDEX.md)
> **Date :** 2026-11-30 (version 2, après les décisions du mainteneur)
> **Statut :** spec écrite (version 3) ; toutes les décisions prises sauf **D12** (§14).
> **Origine :** fiche `TODO/CHARGE-forte-affluence-festivals.md` du 2026-09-30, déplacée ici
> ([ORIGINE-fiche-todo-2026-09-30.md](ORIGINE-fiche-todo-2026-09-30.md)).
> **Contraintes projet :** aucune opération git de l'assistant · pas de
> `makemessages`/`compilemessages` · jamais de test sur la production · jamais d'appel au
> vrai Stripe · jamais l'ancien Fedow de production, ni celui de dev.
> **Relectures :** Fable, version 1 (2026-11-30) : aucune affirmation de code fausse, trois
> imprécisions et onze défauts de méthode, tous intégrés. Version 2, relue par Fable sur toute
> la stack (Lespass, ancien Fedow, application Android, Pi des tireuses, nginx, supervisor,
> Makefile) : banc faisable ; 8 problèmes graves et 8 moyens, tous intégrés (version 3).

---

## 0. En une phrase

Mesurer, **sur la machine du mainteneur**, ce que Lespass encaisse vraiment pendant un
festival de 30 000 personnes : ventes LaBoutik sur une centaine de terminaux Android,
tireuses connectées, billetterie en ligne à l'ouverture des ventes, recharges, entrées
scannées. En sortir un tableau « **pour tant de ventes par seconde, il faut tant de vCPU,
tant de RAM, tant de workers** », la liste des goulots confirmés, et **un banc qu'on relance
régulièrement**, comme les tests, pour suivre l'évolution d'une version à l'autre.

**Ce chantier mesure. Il ne corrige rien.** Chaque goulot confirmé ouvre son propre chantier
ensuite (principe du projet : d'abord mesurer, puis corriger ce que les mesures montrent).

### Décisions du mainteneur (2026-11-30)

| # | Décision |
|---|---|
| M1 | Le cas de référence : **un festival de 30 000 personnes sur place**, avec **une centaine de terminaux LaBoutik**, dont **une cinquantaine au bar**. |
| M2 | Répartition des paiements cashless : **80 % en FED** (asset principal, sur l'ancien Fedow), **20 % en cadeau ou en monnaie locale** (Fedow V2, `fedow_core`). |
| M3 | Le banc tourne **sur la machine hôte du mainteneur**. On fait varier le nombre de workers, de vCPU et de RAM pour mesurer ce qu'il faut. |
| M4 | Des **fixtures dédiées** : une dizaine de festivals, des articles, 5 à 6 types de points de vente. **Seulement les lieux nécessaires**, pas de copie des ~500 lieux de la production. |
| M5 | Le côté web (billetterie) est mesuré aussi : c'est lui qui dira si un chantier de cache (partials, micro-cache nginx) vaut la peine. |
| M6 | **Une dizaine de tireuses** servent des bières pendant tout le festival, presque sans arrêt. On mesure leurs appels réguliers et leurs WebSockets. |
| M7 | **L'ancien Fedow (Fedow V1) est testé en vrai**, sur **SQLite** comme en production, jamais simulé. **Fedow V2** (tel qu'il sera après la migration) sera testé plus tard, avec le même banc. |
| M8 | **Stripe est simulé**, mais le parcours va jusqu'au bout : **billets créés, PDF générés, mails envoyés** (dans mailpit). |
| M9 | Le FED des cartes est crédité par **les vrais parcours de recharge** : en ligne (`/my_account`, avec le faux Stripe) et en caisse LaBoutik. |
| M10 | **Le banc se relance régulièrement**, comme les tests : `pytest`, les E2E et le banc dans le `Makefile`, avec un **historique des résultats par version**. |

---

## 1. Ce qu'on veut savoir

### 1.1 Dimensionnement (la question principale)
Pour chaque niveau de charge du §4 :
- combien de **vCPU** et de **RAM** il faut ;
- combien de **workers Gunicorn**, et de quel type (`sync`, ou `gthread` avec des threads) ;
- combien de **workers Celery** (génération des PDF, mails) ;
- combien de **connexions Postgres** sont ouvertes ;
- combien de **RAM consomme un worker** (mesurée, pas estimée) ;
- ce que **l'ancien Fedow** encaisse avant de casser.

### 1.2 Rien ne se perd
Après chaque campagne :
- aucune vente sans règlement, aucun double débit ;
- les égalités de chaque vente sont vraies ;
- la chaîne des ventes de chaque lieu n'a ni trou ni maillon cassé ;
- les soldes des cartes valent exactement ce que le générateur a dépensé ;
- **chaque billet vendu a son PDF et son mail** ; chaque recharge payée a crédité la carte.

### 1.3 Rien ne bloque
- aucun interblocage (deadlock) en base ;
- aucun lieu n'attend un autre lieu ;
- une lenteur ou une panne de l'ancien Fedow ne bloque pas les ventes payées en local.

### 1.4 Les temps de réponse
Médiane, 95ᵉ et 99ᵉ centile, par geste : paiement en caisse, fin de tirage, page
d'événement, achat d'un billet, recharge, scan d'un billet. Le **taux d'erreur**. Et le délai
entre le paiement d'un billet et l'arrivée de son mail.

### 1.5 L'évolution dans le temps
Est-ce qu'une nouvelle version est **plus lente** que la précédente ? Le banc rapide (§12)
répond à cette question à chaque relance.

---

## 2. Ce que la production dit déjà

Mesures OpenObserve du 21 au 30 novembre 2026 (flux `acces_web`, métriques des hôtes et des
conteneurs).

| Fait | Valeur |
|---|---|
| Serveur de production (`29f7206f-prodbill`) | **2 vCPU, 3,9 Go de RAM** |
| Ancien Fedow (`feodw-vps-9f95bf8f`) | **2 vCPU, 2 Go de RAM**, base **SQLite** (M7) |
| Schémas en base | 516 schémas, 59 123 relations (`docker-compose.prod.yml:31`) |
| Gunicorn | **5 workers `sync`**, pas de threads, timeout 30 s par défaut (`supervisor/conf.d/gunicorn.conf:47`) |
| Daphne | 1 processus (`supervisor/conf.d/daphne.conf`) |
| Celery | `worker -B --concurrency=6` (`supervisor/conf.d/celery.conf`) |
| Gunicorn, Daphne, Celery | dans **le même conteneur** `lespass_django` |
| Requêtes Django (hors statiques, médias, WebSockets) | 410 800 en 9 jours ; médiane 25 par minute, 99ᵉ centile 188 par minute |
| Workers occupés en moyenne | 0,06 (médiane), 0,5 (99ᵉ centile) ; 4 minutes « saturées » en 9 jours |
| Plus gros pic | un scanner de failles : 6 192 requêtes en une minute (~100/s), temps moyen 118 ms, maximum 1,1 s |
| CPU de l'hôte (moyenne sur 5 min) | pics quotidiens entre 54 % et 100 % |
| RAM disponible au plus bas | 300 à 500 Mo |
| RAM maximale sur 7 jours, par conteneur | `lespass_django` 2,3 Go · `lespass_postgres` 875 Mo · crowdsec 218 Mo · Traefik 193 Mo · memcached, nginx, redis, logrotate : ~70 Mo à eux tous |
| CPU au 95ᵉ centile sur 7 jours (moyennes de 5 min) | Postgres 0,41 vCPU · Django 0,23 · crowdsec 0,06 · Traefik 0,03 |
| Pics de CPU (moyenne de 5 min) | Postgres 1,29 vCPU · Django 0,48 · Traefik 0,33 · crowdsec 0,18 |

**À retenir.** La charge web habituelle est minuscule, mais le serveur est déjà serré en RAM,
et Postgres a des pics de CPU que la charge web n'explique pas (tâches de fond ?). Un festival
de 30 000 personnes n'a encore jamais tourné sur la V2.

**La part de Lespass sur le serveur.** Traefik, crowdsec, logrotate et le système prennent
~0,5 Go et ~0,1 vCPU (jusqu'à 0,5 vCPU en pointe). Il reste à Lespass environ **1,8 vCPU et
3 Go** : c'est le gabarit « production » du banc (§5.2).

---

## 3. Ce que le code dit : les goulots à vérifier

Hypothèses relevées dans le code le 2026-11-30, relues par Fable. **Ce ne sont pas des
certitudes** : le banc doit confirmer ou infirmer chacune.

| # | Hypothèse | Où |
|---|---|---|
| H1 | **Une vente payée en FED fait 3 appels HTTP à l'ancien Fedow, pendant la requête** : une lecture du solde (`GET card/{tag}`, délai 10 s), une relecture (`NFCcard.retrieve`, 30 s), puis le débit (`POST transaction/`, 30 s). Ils sont hors du bloc `atomic`, mais le worker `sync` attend pendant les trois. **La latence de l'ancien Fedow fixe donc directement le débit de la caisse.** | `laboutik/views.py:1541` (`lire_depensable_fed_frais`), `:2005` (`_debiter_legacy`), `:11382` ; `fedow_connect/fedow_api.py:119`, `:787`, `:1307` |
| H2 | **Le FED est lu à chaque vente NFC**, même quand le cadeau ou la monnaie locale couvre tout. Les 20 % de ventes « locales » font donc quand même un appel distant. Les ventes en espèces ou en CB n'en font aucun. | `laboutik/views.py:11153-11161` |
| H3 | L'ouverture de la caisse (carte primaire) fait **toujours** un `GET card/{tag}` distant. | `laboutik/views.py:1282`, `:1332` |
| H4 | **Le verrou du lieu à l'encaissement** (`pg_advisory_xact_lock` sur `vente-{schéma}`, tenu jusqu'au commit) : toutes les ventes d'un même festival s'encaissent **une par une**. Il est pris en dernier dans le bloc, donc brièvement. | `BaseBillet/services_vente.py:1856-1864` |
| H5 | **La ligne `Token` du portefeuille d'origine de l'asset** est verrouillée (`select_for_update`) à chaque vente locale. Il y a **une ligne par asset**, pas par lieu, et `fedow_core` est partagé (`SHARED_APPS`) : **un asset partagé entre plusieurs lieux fait attendre ces lieux entre eux**. | `fedow_core/services.py:306-317`, `:503` ; `laboutik/views.py:11448`, `:11490` ; `TiBillet/settings.py:353` |
| H6 | **La chaîne HMAC des `LigneArticle` lit le dernier maillon sans verrou**, avant le verrou du lieu. Deux ventes simultanées peuvent lire le même maillon précédent : la chaîne se dédouble. `verify_integrity` contrôle la chaîne des `Vente`, pas celle des `LigneArticle`. | `laboutik/integrity.py:74-96`, appelé `laboutik/views.py:7745`, `:8074` |
| H7 | Le verrou d'idempotence (`pg_advisory_lock` de **session**) reste tenu pendant les appels à l'ancien Fedow, et la connexion Postgres du worker aussi. | `laboutik/views.py:6424-6430`, `:6484-6521` |
| H8 | **Tireuses** : la lecture et le débit sur l'ancien Fedow se font **dans** une transaction qui tient un `select_for_update` sur la `RfidSession`. | `controlvanne/viewsets.py:255`, `:302-306` ; `controlvanne/billing.py:577-600` |
| H9 | **Borne de recharge avec TPE** : la tâche Celery `poll_payment_intent_status` boucle jusqu'à 120 s avec `sleep(1)` et occupe un worker Celery tout ce temps. | `kiosk/tasks.py:28` |
| H10 | **Pas de connexions persistantes** (`CONN_MAX_AGE` absent, donc 0) : une connexion Postgres est ouverte et fermée à chaque requête. Les sessions sont en base, et `SESSION_SAVE_EVERY_REQUEST = True` : **chaque requête d'un terminal écrit sa session en base**. | `TiBillet/settings.py:594-604`, `:78` |
| H11 | **`max_connections` de Postgres n'est fixé nulle part** : c'est donc la valeur par défaut, 100, alors que les commentaires parlent de 50. À vérifier en production (`SHOW max_connections;`). | `docker-compose.prod.yml:30-33` |
| H12 | **Le bridge des terminaux est plafonné à 10 connexions par minute et par IP** (un seau par lieu et par IP ; l'IP retenue est la vraie IP publique, `NUM_PROXIES=1`). 100 terminaux derrière la box d'un festival qui se reconnectent ensemble mettent **10 minutes** à revenir en caisse. **Nuance :** `AnonRateThrottle` ne plafonne pas un utilisateur déjà connecté ; un terminal qui renvoie son ancien cookie échappe au plafond, ou reçoit un 403 CSRF. Cela dépend de l'application Android. | `laboutik/views.py:16359-16366`, `TiBillet/settings.py:654` |
| H13 | **crowdsec** peut bannir 4 h l'IP publique d'un festival, qui porte 100 terminaux et 10 tireuses (`TODO/SECURITE-crowdsec-liste-blanche-terminaux.md`). Le banc mesure le profil de trafic d'une IP de festival ; il ne fait pas tourner crowdsec. | pile Traefik v3 |
| H14 | En production, une sonde de scanner coûte 300 à 600 ms à Gunicorn, **recherche du lieu et page 404 comprises**. Le banc ne reproduit pas les 516 schémas de la production (M4) : **cet effet n'est pas mesuré**, et c'est un écart connu entre le banc et la production. | `nginx_prod/lespass_prod.conf:252` |
| H15 | **L'ancien Fedow écrit chaque transaction dans une chaîne unique par asset**, sur **SQLite** (un seul écrivain à la fois). Toutes les ventes FED du réseau, toutes les fins de tirage et toutes les recharges en ligne passent donc par cette chaîne. L'ancien Fedow peut être le premier plafond du festival, devant Lespass. | `Fedow/fedowallet_django/settings.py:134` ; `Fedow/fedow_core/models.py:472`, `:639-641` |
| H16 | **Une tireuse qui sert envoie un `pour_update` par seconde**, en plus de `authorize`, `pour_start` et `pour_end`. 10 tireuses presque sans arrêt font donc **~10 requêtes par seconde** sur les mêmes 5 workers que la caisse, et chaque mise à jour est poussée en WebSocket à l'écran de la tireuse. | `controlvanne/README.md:575-600` ; `controlvanne/viewsets.py` (`event`) |
| H17 | **Les PDF des billets sont générés par WeasyPrint dans Celery** (gros consommateur de CPU), puis envoyés par mail. Ces tâches partagent les 6 workers Celery avec les mails de connexion et la borne (H9), **et le même conteneur, donc les mêmes vCPU, que Gunicorn**. | `BaseBillet/tasks.py:1500` (`create_ticket_pdf`), `:1776` (`ticket_celery_mailer`) |

### 3.1 Le calcul qui borne tout (loi de Little)

Avec des workers `sync`, un worker ne traite qu'une requête à la fois. Donc :

```
ventes par seconde au maximum  =  nombre de workers  /  durée d'une vente (en secondes)
```

Exemple : 5 workers, et une vente FED qui dure 600 ms (dont 3 appels à l'ancien Fedow à
150 ms) → **8 ventes par seconde au maximum, pour tout le serveur**. Et pendant ce temps,
la billetterie, les tireuses, les scans et l'admin partagent les mêmes 5 workers.

**Cette formule ne vaut que pour le temps où le worker ATTEND** (l'ancien Fedow, Postgres).
Le temps où il **calcule** est borné par les vCPU, pas par les workers :

```
pages par seconde au maximum  ≈  nombre de vCPU  /  temps CPU d'une page (en secondes)
```

Exemple : si les 170 ms d'une page sont surtout du calcul, 2 vCPU donnent au mieux
**~12 pages par seconde**, Postgres compris, quel que soit le nombre de workers.

Le banc mesure les vraies durées et le temps CPU par requête ; ces deux calculs servent à
vérifier que les mesures sont cohérentes.

---

## 4. Les chiffres cibles

Les chiffres publics sont rares et viennent surtout de vendeurs de solutions. On les utilise
comme **ordres de grandeur** (validés par le mainteneur, D4) ; le banc cherche de toute
façon le point de rupture.

### 4.1 Caisse (LaBoutik, cashless)

**Repères trouvés :**
- au pic, un vendeur fait environ **120 commandes par heure**, soit 2 par minute, et un
  caissier fait jusqu'à **60 recharges par heure** (livre blanc Weezevent) ;
- avec le RFID, un bar sert « 20 personnes par minute et plus », plusieurs vendeurs
  compris (Billfold, chiffre de vendeur) ;
- dans les 20 minutes qui suivent la fin d'un concert, la demande peut **tripler** (Billfold).

**Vérification par le volume :** 30 000 personnes × environ 5 achats chacune = 150 000 ventes,
sur 12 heures d'ouverture = **3,5 ventes par seconde en moyenne**.

**Les paliers de caisse** (100 terminaux) :

| Palier | Rythme par terminal | Ventes par seconde | Ce que ça représente |
|---|---|---|---|
| C1 — normal | 1 vente par minute | 1,7 | soirée calme |
| C2 — pic | 2 ventes par minute | 3,3 | rush Weezevent, ou moyenne de la journée |
| C3 — stress | 6 ventes par minute | 10 | sortie de concert, bar plein, vendeurs rapides |
| C4 — rupture | on monte jusqu'à la casse | ? | trouver la limite |

Une vente NFC fait **3 requêtes HTTP** : `POST moyens_paiement`, `GET lire_nfc` (écran
d'attente de la carte), `POST payer` (`laboutik/views.py:9456`, `:12221`, `:9683`). Le retour
à la liste des articles se fait dans le navigateur, sans requête. Au palier C3, cela fait
~30 requêtes par seconde sur Django, et, avec 80 % de FED, **~24 appels par seconde vers
l'ancien Fedow** (~23 avec 10 % d'espèces), dont ~7 écritures (H1, H2, H15).

### 4.2 Tireuses

**10 tireuses** servent presque sans arrêt pendant tout le festival (M6). Le cycle réel,
lu dans le code du Pi (`controlvanne/Pi/controllers/tibeer_controller.py`,
`controlvanne/Pi/network/backend_client.py`) :
- `authorize` (badge), `pour_start`, un `pour_update` **par seconde** pendant le tirage
  (`UPDATE_INTERVAL_S = 1.0`, ligne 33 ; ~5 à 8 s pour un demi) ;
- quand la carte part, le Pi attend **3 s** (`CARD_GRACE_PERIOD_S`, ligne 28) avant d'envoyer
  `pour_end` puis `card_removed` ;
- si la carte suivante arrive pendant ces 3 s (cas d'une file au bar), le Pi envoie `pour_end`
  de la carte précédente puis **tout de suite** `authorize` de la nouvelle, **sans**
  `card_removed` (lignes 97-105).

À ce rythme, une tireuse fait environ 9 requêtes en 8,5 s :

- **~10 requêtes par seconde** pour les 10 tireuses (H16) ;
- **1 débit par service** (FED sur l'ancien Fedow, ou local), soit ~1 par seconde ;
- **10 WebSockets** d'écran de tireuse (`ws/rfid/<uuid>/`), qui reçoivent une mise à jour
  par seconde chacune.

### 4.3 À côté de la caisse et des tireuses

- **Recharges en caisse** : 10 terminaux « Recharge », 60 par heure chacun (0,17 par seconde).
- **Recharges en ligne** (`/my_account`, faux Stripe, crédit FED par l'ancien Fedow) : 1 par
  seconde pendant la campagne mix.
- **Entrées** : 30 000 personnes, dont un tiers dans la première heure : **2,8 scans de
  billets par seconde** au pic.
- **WebSockets** : 100 caisses + 10 écrans de tireuses ouverts en permanence. Chaque caisse
  envoie un `ping` WebSocket 500 ms après chaque échange HTMX
  (`laboutik/templates/laboutik/partial/hx_ws_indicator.html`).

### 4.4 Billetterie en ligne (ouverture des ventes)

**Repères trouvés :**
- un festival vendu en 22 minutes, avec un pic de 47 000 connexions simultanées atteint en
  8 minutes (Nehos, cas client présenté par le vendeur) ;
- pour les ventes très demandées, l'essentiel des achats se fait dans les 5 premières
  minutes (sources de conception de systèmes, estimations) ;
- les files d'attente virtuelles laissent d'abord entrer une centaine de personnes, puis
  augmentent le flux (Weezevent) ;
- sur ces ouvertures, les robots font souvent la majorité du trafic.

**Le modèle :** une personne qui achète fait environ 12 requêtes (accueil, page de
l'événement, panier, connexion par code, validation, retour de paiement), **plus** le webhook
du faux Stripe, la génération du PDF et l'envoi du mail en tâche de fond.

| Palier | Hypothèse | Requêtes par seconde | Billets par seconde |
|---|---|---|---|
| T1 — ouverture calme | 5 000 personnes sur 30 minutes | ~35 | ~2,8 |
| T2 — ouverture forte | 20 000 personnes sur 30 minutes | ~130 | ~11 |
| T3 — ruée | 10 000 personnes dans les 5 premières minutes | ~400 | ~33 |
| T4 — rupture | on monte jusqu'à la casse | ? | ? |

À T2, il faut générer **~11 PDF par seconde** : c'est probablement Celery (H17) qui cède
avant Gunicorn. Le banc mesure le **retard des mails** (temps entre le paiement et l'arrivée
dans mailpit).

Pour comparaison, la capacité web actuelle estimée est **entre 12 et 30 pages par seconde**
(§3.1). Le banc dira si cette estimation tient, et ce que changent plus de workers, des
threads, ou le micro-cache nginx des pages publiques.

---

## 5. Le banc

### 5.1 La machine et la définition d'un vCPU

Machine du mainteneur (`jonas-FW13`) : Intel Core Ultra 7 155H, 30 Go de RAM.

| CPU logiques | Type | Usage dans le banc |
|---|---|---|
| 0 à 11 | cœurs **performance** (6 cœurs, hyperthreading ; paires de fils : 0-5, 1-2, 3-4, 6-7, 8-9, 10-11) | la pile Lespass testée (1-4, 6-9) ; l'ancien Fedow (10-11) |
| 12 à 19 | cœurs **efficacité** | le générateur de charge (Locust) |
| 20 et 21 | cœurs basse consommation | le faux Stripe, mailpit, les relevés |

**Un vCPU du banc = un fil d'hyperthreading**, comme un vCPU de VPS. Les gabarits prennent
des paires complètes, sans mélange :

| Gabarit | CPU logiques |
|---|---|
| 2 vCPU | 1-2 (un cœur, ses deux fils) |
| 4 vCPU | 1-4 (deux cœurs) |
| 8 vCPU | 1-4 et 6-9 (quatre cœurs) |
| « production » | 1-2, avec un quota de **180 %** (1,8 vCPU, §2) |
| ancien Fedow | 10-11 (2 vCPU, comme `feodw-vps`) |

**Pourquoi épingler les cœurs.** Les cœurs n'ont pas tous la même vitesse (4,8 GHz contre
3,8 GHz). Sans épinglage, le système déplace les processus d'un type de cœur à l'autre, et les
mesures varient d'un essai à l'autre. Le générateur ne doit pas non plus voler du CPU à la
pile mesurée.

**Turbo coupé pendant les campagnes (D10).** Le processeur accélère tout seul quand peu de
cœurs travaillent et qu'il est froid, et ralentit quand il chauffe. Sans le couper, deux
relances du même banc ne donnent pas les mêmes chiffres, et l'historique (§12) mélangerait
des variations de température avec de vraies régressions. Le mainteneur lance
**`make turbo-off`** avant le banc et **`make turbo-on`** après (ce sont les seules cibles
qui utilisent `sudo`). **Le banc ne fait jamais de `sudo`** : il lit seulement
`/sys/devices/system/cpu/intel_pstate/no_turbo`, **refuse de démarrer si le turbo est
actif**, et écrit son état dans chaque résultat.

**Étalonnage contre la production.** Un cœur de portable n'est pas un vCPU de VPS. K0 (§11)
mesure le temps d'un geste qui **touche très peu la base** (par exemple `robots.txt` sans
cache, ou la page d'accueil d'un lieu vide), sur le banc et dans les journaux de production
(`urt`, à faible charge). Un geste qui lit beaucoup la base mélangerait la vitesse du CPU et le
poids des 516 schémas de la production (que le banc n'a pas). Le rapport des deux temps
corrige le tableau de dimensionnement avant de le transposer.

**La machine n'est pas réservée.** L'épinglage ne réserve pas les cœurs : la pile de dev et
les tests d'autres agents tournent sur la même machine. `make bench` relève la charge de
l'hôte (`/proc/loadavg`) et la liste des conteneurs actifs avant de démarrer, et les écrit dans
le résultat. Pour une mesure de référence, la pile de dev est arrêtée.

**Précautions d'un portable :** secteur branché, profil « performance », aucun autre gros
travail pendant une campagne. Chaque mesure est faite **3 fois** ; on garde la médiane.

### 5.2 Une pile à part, jamais la base de dev

- Un fichier `docker-compose.charge.yml`, avec **son propre nom de projet** (`charge`), son
  propre réseau, **sa propre base Postgres** et **son propre ancien Fedow** (volumes dédiés).
  La base de dev et l'ancien Fedow de dev (`fedow_django`) sont partagés avec d'autres
  agents : ils ne sont jamais touchés.
- Les conteneurs reprennent ceux de la production : `postgres:13-bookworm`
  (`max_locks_per_transaction=4096`), memcached (`-m 256`), redis, nginx avec
  `nginx_prod/lespass_prod.conf`, et **un seul conteneur Django** qui fait tourner Gunicorn,
  Daphne et Celery avec supervisord, comme en production.
- Le nombre et le type de workers Gunicorn, et la concurrence de Celery, sont lus dans des
  variables d'environnement du banc.
- **Des limites posées directement sur les conteneurs**, dans le compose, sans rien
  installer sur la machine (décision du mainteneur : rester simple) :
  - **CPU** : tous les conteneurs Lespass (Django, Postgres, nginx, redis, memcached)
    reçoivent **le même `cpuset`** (par exemple `1-2`). Ils se disputent donc les mêmes cœurs,
    comme sur le serveur de production ;
  - **RAM** : un `mem_limit` par conteneur, dont la somme fait la RAM du gabarit (par exemple,
    pour 3 Go : Django 2 Go, Postgres 0,8 Go, le reste 0,2 Go, d'après les maximums mesurés en
    production, §2).
  - **Écart connu** : en production, Django, Postgres et le cache disque puisent dans la même
    RAM ; ici, chacun a sa part. Le rapport le signale.
- **Le gabarit « production »** : `cpuset` 1-2 avec `cpus: 1.8` sur le conteneur Django, et
  **3 Go** au total, la part réelle de Lespass mesurée en production (§2).
- **Pas de swap** : chaque conteneur a `memswap_limit` égal à `mem_limit`. Sinon, la machine
  (8 Go de swap) ferait passer un conteneur en swap au lieu de le faire manquer de mémoire,
  et le banc paraîtrait tenir là où la production casserait.
- L'ancien Fedow a **ses propres limites** (`cpuset` 10-11, 2 Go), comme son propre serveur
  en production.
- **Aucun fichier partagé avec la pile de dev.** Le code est monté en lecture (`./:/DjangoFiles`)
  comme en production, mais le banc a **ses propres dossiers** `benchmark/pile/logs/` et
  `benchmark/pile/www/` (§12.3 ; sinon ses
  journaux nginx et Gunicorn, lus par le §8, se mélangent à ceux du dev, et le
  `collectstatic` et les médias des fixtures vont dans le dossier du dev), et Celery reçoit un
  **autre fichier de planning** (`-s`), car `celerybeat-schedule` est à la racine du dépôt.
- `nginx_prod/lespass_prod.conf` appelle `lespass_django:8002` et `:7999` en dur (lignes 376
  et 390) : le conteneur Django du banc porte cet alias sur le réseau `charge`.
- **Un `.env` propre au banc**, jamais une copie de celui du dev : pas de `SENTRY_DNS`, pas de
  vrai SMTP (mailpit), pas de `FEDOW_DOMAIN` de dev, et une **fausse clé Stripe**
  (`sk_test_banc`) : si `STRIPE_API_BASE` manquait un jour, le vrai Stripe refuserait l'appel.
- Traefik n'est pas dans la pile : on mesure Lespass, pas le proxy.

### 5.3 La pile mesurée tourne comme en production : `DEBUG=0`

Avec `DEBUG=1`, Django garde toutes les requêtes SQL en mémoire et journalise en niveau
DEBUG (`TiBillet/settings.py:822`) : la RAM par worker et le CPU mesurés seraient faux. La
pile mesurée tourne donc en **`DEBUG=0`**. Cela impose :

1. **HTTPS de bout en bout.** Les cookies de session et CSRF sont `Secure`
   (`TiBillet/settings.py:101-102`) : un client HTTP simple ne les renverrait pas. Le banc met
   un point TLS devant nginx (certificat d'une autorité locale du banc), et Locust parle en
   HTTPS.
2. **CSRF strict.** nginx impose `X-Forwarded-Proto https` (`nginx_prod/lespass_prod.conf:410`)
   : Django contrôle alors le `Referer` sur chaque POST. Le générateur envoie
   `Referer: https://<domaine du lieu>/` et `X-CSRFToken`.
3. **Certificat de l'ancien Fedow.** Lespass appelle l'ancien Fedow en `https://`, avec
   vérification du certificat quand `DEBUG=0` (`fedow_connect/fedow_api.py:118`, `:175`).
   `requests` lit les autorités de `certifi`, pas celles du système : l'ancien Fedow du banc
   présente un certificat de l'autorité locale, et les conteneurs Lespass et Fedow reçoivent
   **`REQUESTS_CA_BUNDLE`** qui pointe vers un fichier « `certifi` + autorité locale ». C'est
   une variable d'environnement, pas un changement de code.
4. **Le faux Stripe est servi en HTTP simple** (§5.5) : la bibliothèque `stripe` vérifie les
   certificats avec son propre fichier (`stripe.ca_bundle_path`) et ignore `REQUESTS_CA_BUNDLE`.
   `stripe.api_base` accepte une adresse `http://`.
5. **Le point TLS du banc laisse passer `X-Forwarded-For`** (§5.7).

Les **fixtures**, elles, se lancent dans un **conteneur jetable** `DEBUG=1 TEST=1`, avant la
campagne (§6).

### 5.4 L'ancien Fedow (Fedow V1), en vrai

**Jamais simulé (M7).** Une **instance dédiée** du code de l'ancien Fedow
(`/home/jonas/TiBillet/dev/Fedow`), dans le projet `charge`, avec **sa propre base SQLite** et
**son propre memcached** (obligatoire pour lui), bornée à **2 vCPU et 2 Go** comme `feodw-vps`,
lancée comme en production : `start.sh` fait `migrate`, `install`, puis Gunicorn `-w 5`
`sync` (délai 30 s, attente SQLite de 5 s par défaut).

**La liaison avec Lespass** se fait comme pour un vrai serveur : `root_tibillet_handshake`
une fois par instance (`Fedow/fedow_core/views.py:1926`), puis la création de chaque lieu
avec la clé de création (`fedow_connect/fedow_api.py:701-728`).

**Sa capacité dépend aussi du disque.** SQLite est en `journal_mode=WAL` (gardé dans le
fichier), mais `PRAGMA synchronous=normal` de `start.sh` ne vaut que pour la connexion de la
commande `sqlite3` : Django tourne en `synchronous=FULL`, et **chaque commit attend
l'écriture sur disque** (`fsync`). Le NVMe du portable n'est pas le disque du VPS : le
résultat de KF ne se transpose pas tel quel. Le banc mesure le temps d'un `fsync` sur sa
machine, et le rapport le compare à celui de `feodw-vps` (mesuré une fois, à la main).

**Faire varier sa latence sans le simuler.** Pour la campagne K4, on ajoute du délai ou des
pertes **sur le réseau** de son conteneur avec `tc netem` : le serveur reste le vrai, seul le
réseau entre Lespass et lui change. L'image de Fedow n'a pas `iproute2` : `tc` tourne dans un
**conteneur voisin** qui partage son réseau, avec la capacité `NET_ADMIN`. Le module noyau
`sch_netem` est chargé une fois par le mainteneur (`sudo modprobe sch_netem`).
**Attention :** Lespass ouvre une connexion neuve à chaque appel (TCP, puis TLS, puis HTTP :
au moins 3 allers-retours). Un délai de 300 ms coûte donc ~900 ms par appel et près de 3 s
par vente FED. Le résultat note **le temps réel d'un appel vu par Lespass**, et dans quel sens
le délai est appliqué. K4 couvre aussi les pannes : connexion refusée (conteneur arrêté) et
paquets perdus.

**Plus tard : Fedow V2.** Quand le FED sera migré dans `fedow_core`, le même banc tournera
sans ancien Fedow. Les scénarios et les contrôles sont écrits pour que la cible « Fedow » soit
**un réglage** (V1 distant ou V2 local), pas une réécriture. Rien de V2 n'est fait maintenant.

### 5.5 Le faux Stripe

**Pourquoi pas `stripe-mock` tel quel.** L'outil officiel `stripe-mock` répond avec des
objets fixes : il **ne garde aucun état** (une session de paiement ne passe jamais à
« payée ») et **n'envoie aucun webhook**. Or Lespass lit `payment_status == "paid"`
(`BaseBillet/models.py:5084-5090`), et l'ancien Fedow crédite le FED à la réception du
webhook (`Fedow/fedow_core/urls.py:37`).

**Le faux Stripe du banc** est donc un petit serveur à état, **en HTTP simple** (§5.3), qui
imite seulement les appels des parcours du banc (relevés dans le code par la relecture) :

| Qui | Appels | Où |
|---|---|---|
| Lespass, billet | `Product.create`, `Product.retrieve` (sans `stripe_account`), `Price.create`, `checkout.Session.create`, `checkout.Session.retrieve` avec `stripe_account` | `BaseBillet/models.py:3356`, `:3425`, `:3452`, `:5015` ; `PaiementStripe/views.py:240` |
| Ancien Fedow, installation | `Price.list`, `Product.create`, `Price.create` | `Fedow/fedow_core/management/commands/install.py:66` ; `Fedow/fedow_core/models.py:311`, `:331` |
| Ancien Fedow, recharge | `checkout.Session.create`, `checkout.Session.retrieve` | `Fedow/fedow_core/views.py:1369`, `:1216` |

Aucun appel Stripe au démarrage des processus ; les remboursements ne sont pas sur les
parcours du banc.

**Ce que le faux Stripe doit faire :**
- garder les produits et les prix, et **calculer `amount_total`** de chaque session : Lespass
  écrit `montant_encaisse = checkout_session.amount_total`, et les égalités comptables du §9
  en dépendent ;
- pour une recharge, le prix de l'ancien Fedow est **à montant libre**
  (`custom_unit_amount`, `Fedow/fedow_core/models.py:321`) : le montant vient du **geste de
  paiement** du générateur, et l'ancien Fedow crédite `amount_total`
  (`Fedow/fedow_core/views.py:1263`) ;
- passer une session de « non payée » à « payée » au geste de paiement ;
- envoyer `checkout.session.completed` **aux deux serveurs**, comme le vrai Stripe : Lespass
  répond 205 aux recharges (« Ce checkout est pour fedow », `ApiBillet/views.py:1182`), Fedow
  répond 203 aux billets ;
- **le webhook de Lespass n'est pas signé** : `Webhook_stripe` ne vérifie rien, il relit la
  session chez Stripe (`ApiBillet/views.py:1159-1206`). **L'ancien Fedow vérifie la
  signature** (`construct_event`, `Fedow/fedow_core/permissions.py:33`), avec
  `STRIPE_ENDPOINT_SECRET_TEST` quand `STRIPE_TEST=1` (`Fedow/fedow_core/models.py:992-995`) ;
  stripe 15 exige `"object": "event"` dans la charge utile ;
- journaliser chaque session et chaque webhook, pour les contrôles.

**Stripe Connect.** Si le champ `stripe_connect_account_test` d'un lieu est vide, Lespass
appelle `stripe.Account.create` (`BaseBillet/models.py:973-990`). Les fixtures le
**remplissent** (§6.2).

**Comment Lespass et l'ancien Fedow parlent au faux Stripe.** La bibliothèque `stripe` a une
adresse fixe. Il faut donc une **variable d'environnement `STRIPE_API_BASE`**, lue au
démarrage (`stripe.api_base`), dans Lespass (stripe 12.5.2) **et** dans l'ancien Fedow
(stripe 15.6.2). Absente, rien ne change (production). C'est le **seul changement de code
applicatif** du chantier (D12).

### 5.6 Mails
Les mails (codes de connexion, billets avec leur PDF) partent vers **mailpit**, dans la pile
du banc. Le générateur lit les codes de connexion dans l'API de mailpit ; les contrôles y
comptent les billets.
- mailpit ne garde que **500 messages** par défaut (le dev est monté à 5 000). Le banc en
  envoie plus de 30 000 pour les billets et plus de 50 000 pour les codes : réglage
  **`MP_MAX_MESSAGES=0`** et une base mailpit sur disque, sinon le contrôle « chaque billet a
  son mail » échouerait à tort.
- mailpit partage les CPU 20-21 avec le faux Stripe : son CPU est surveillé (§8). Un mailpit
  saturé serait pris pour une lenteur de Celery.

### 5.7 Les adresses IP du générateur
Le plafond du bridge et celui des codes de connexion comptent **par IP**. Le banc contrôle
donc l'IP que voit Lespass :
- nginx fait confiance à `X-Forwarded-For` venant de tout `172.16.0.0/12`
  (`nginx_prod/lespass_prod.conf:116`). Le générateur, sur le réseau docker du banc, peut donc
  **choisir l'IP vue par Lespass** ;
- **terminaux et tireuses d'un même festival** : tous la **même IP** (comme derrière la box
  du festival). Sans cela, Locust aurait plusieurs IP, donc plusieurs seaux, et H12 sortirait
  trop optimiste ;
- **visiteurs de la billetterie** : **une IP différente par visiteur**, ce qui évite de
  desserrer le plafond des codes de connexion ;
- les IP choisies ne sont **pas** dans `172.16.0.0/12` (sinon nginx les prendrait pour un
  intermédiaire de confiance).

**Le plafond du bridge n'est pas desserré (D7).** K9 le mesure tel quel, depuis une seule IP.
Pour la **simple mise en place** des autres campagnes (dont `make bench`), chaque terminal
reçoit sa propre IP : les 100 terminaux se connectent en quelques secondes au lieu de
10 minutes. Les sessions des terminaux ne survivent pas à la restauration de l'instantané :
cette connexion est refaite à chaque campagne.

---

## 6. Les fixtures

### 6.1 Faut-il des fixtures dédiées ? Oui.

Ce qui existe ne suffit pas :
- `create_test_pos_data` crée 7 points de vente et ~25 articles sur **un** lieu, et 3 cartes
  clientes. Pas de terminaux, pas de FED (`laboutik/management/commands/create_test_pos_data.py`).
- `demo_data_v2` crée 5 lieux, dont un « Festival » **en moteur legacy** : la caisse V2 y est
  refusée (`Administration/management/commands/demo_data_v2.py:1971`).
- **Aucune commande ne crée des terminaux, des tireuses ou des milliers de cartes.**
- Ce qui existe déjà et sert : `declarer_cartes_primaires_ancien_fedow` (cartes primaires),
  la création de cartes en lot par l'API de l'ancien Fedow (`fedow_api.py:990`, `:1040`),
  `lier_carte` (lier une carte à une personne, sur l'ancien Fedow et en local), et les
  fabriques des tests de tireuses (`tests/pytest/fabriques_controlvanne.py`).

### 6.2 Deux temps : la structure, puis l'argent

**Temps 1 — la structure** : la commande `preparer_banc_de_charge`, lancée **dans un conteneur
jetable `DEBUG=1 TEST=1`** de la pile `charge`.

Garde-fous (règle du projet pour un script qui écrit en masse) :
- refuse de tourner si `settings.DEBUG and settings.TEST` n'est pas vrai ;
- refuse de tourner si la base n'est pas celle du banc (nom de base dédié) ;
- passage à blanc (`--a-blanc`) qui affiche ce qui serait créé ;
- idempotente : relancée, elle complète sans dupliquer.

| Quoi | Combien | Détail |
|---|---|---|
| Lieux « festival » | **10**, en **moteur V2**, reliés à l'ancien Fedow du banc | 1 grand festival (le cas de référence) et 9 festivals moyens. **Aucun autre lieu** (M4) |
| Types de points de vente | 6 par festival | Bar, Billetterie (sur place), Restauration, Boutique, Recharge, Accueil |
| Terminaux du grand festival | **100** | 50 Bar, 15 Restauration, 10 Billetterie, 10 Boutique, 10 Recharge, 5 Accueil |
| Terminaux des festivals moyens | 10 chacun | même répartition, à l'échelle |
| Tireuses du grand festival | **10** | chacune avec sa clé API, son fût, son tarif ; une bière par tireuse |
| Articles | ~30 par festival | boissons, repas, objets, billets sur place, adhésion ; quelques stocks |
| Cartes primaires | 1 par terminal | déclarées à l'ancien Fedow du banc ; **`mode_recharge=True`** pour celles des points de vente « Recharge », sinon le serveur refuse la recharge (`laboutik/views.py:1364-1392`, contrôle ligne 6811) |
| Application de scan | 1 par festival | un `ScanApp` et sa `ScannerAPIKey` (`BaseBillet/permissions.py:16-24`), pour S4 |
| Monnaies des tireuses | 1 asset TLF par festival | avec wallet et token : `authorize` les exige (`tests/PIEGES.md`, piège 9.44) |
| Compte Stripe Connect | 1 par festival | `stripe_connect_account_test` rempli, sinon Lespass appelle `stripe.Account.create` |
| Personnes et cartes clientes du grand festival | **30 000** | une personne par carte, **`is_active=True`** (sinon vue anonyme, piège 16.1), carte liée (`lier_carte`, 3 appels à l'ancien Fedow) ; chaque personne reçoit une clé RSA de 2048 bits (`AuthBillet/models.py:81`) : **le temps 1 prend plusieurs heures** pour 48 000 personnes |
| Personnes et cartes des autres festivals | 2 000 chacun | idem |
| Événement « festival » du grand festival | 1, jauge 30 000 | billets vendus au temps 2, pour les scans d'entrée |
| Événement « billetterie » de chaque festival | 1, **jauge libre**, assez grande pour toutes les passes | pour l'achat en ligne (S7) |

**Dates des événements : très lointaines** (par exemple dans dix ans). L'instantané est
restauré pendant des mois ; un événement passé n'est plus en vente
(`BaseBillet/services_panier.py:629`, `event.n_est_plus_en_vente()`), et S7 échouerait à
100 %.

Les terminaux et les tireuses suivent le vrai chemin des données (`Terminal` → `TermUser` →
`LaBoutikAPIKey` ; clé API de tireuse), sans passer par le code PIN. La commande écrit les
clés API dans le fichier `cles.csv` de l'instantané (§6.4), **ignoré par git**, lu par le
générateur.

**Temps 2 — l'argent, par les vrais parcours (M9).** Le banc lui-même, une fois la structure
créée, fait les recharges et les ventes de billets, comme de vraies personnes :
- **80 % des cartes** : une **recharge en ligne** sur `/my_account` → session de paiement
  créée par l'ancien Fedow → faux Stripe → webhook → **FED crédité par l'ancien Fedow** ;
- **20 % des cartes** : une **recharge en caisse LaBoutik** (espèces ou CB) → monnaie locale
  (TLF) créditée dans `fedow_core` (`laboutik/views.py:9161`), puis, pour une partie, une
  **recharge cadeau (TNF) en geste séparé** : un panier qui mélange un cadeau et un autre
  article est refusé (`laboutik/views.py:3395`). Cette recharge appelle aussi l'ancien Fedow
  pour le wallet de la carte (`laboutik/views.py:1396`) : elle n'est pas 100 % locale ;
- **30 000 billets** du grand festival achetés en ligne (faux Stripe → webhook → PDF → mail).

Ce temps 2 est **lui-même une mesure** : la recharge en ligne et l'achat de billets en masse
passent par l'ancien Fedow réel et par Celery. On note sa durée et son débit (campagne KF0,
§11). Il est long : il n'est fait **qu'une fois**, puis gardé dans l'instantané.

### 6.3 Les soldes attendus
Le temps 2 enregistre le solde de chaque carte. Le générateur enregistre chaque vente avec
**trois états** : réussie, échouée, **inconnue** (délai dépassé : la vente a pu réussir côté
serveur). Le contrôle (§9) tranche les inconnues en interrogeant les bases, puis compare les
soldes.

### 6.4 Un instantané, restauré avant chaque campagne
Les campagnes changent l'état : soldes, stocks, billets scannés, taille des tables. La base
est construite **une fois** (temps 1 et 2, plusieurs heures), puis on garde un **instantané
rechargeable depuis zéro** (demande du mainteneur) : même sur une machine neuve, ou après
avoir supprimé tous les volumes, on retrouve l'état d'après les fixtures en quelques minutes,
sans refaire le temps 1 ni le temps 2.

**Un instantané = un dossier** `benchmark/instantanes/<identifiant>/`, **ignoré par git**
(§12.3) :

| Fichier | Contenu | Fabriqué par |
|---|---|---|
| `lespass.dump` | **dump SQL** de la base Lespass, au format personnalisé de Postgres (`pg_dump -Fc`) : tous les schémas, données comprises | `pg_dump`, pile arrêtée côté Django (aucune écriture en cours) |
| `fedow.sqlite3` | copie de la base de l'ancien Fedow | `sqlite3 … ".backup"` (copie cohérente, fichiers `-wal` et `-shm` compris), conteneur Fedow arrêté |
| `faux_stripe.json` | état du faux Stripe (produits, prix, sessions) | le faux Stripe, à l'arrêt |
| `cles.csv` | clés API des terminaux, des tireuses et du scan | la commande de fixtures (temps 1) |
| `instantane.json` | identifiant, date, commit de Lespass et de l'ancien Fedow, **dernières migrations appliquées**, nombre de lieux, de cartes et de billets | `make bench-preparer` |

Pourquoi un dump SQL plutôt qu'une copie des volumes Docker : il se recharge **depuis zéro**
dans une base vide, il survit à la suppression des volumes et à une mise à jour mineure de
Postgres, et `pg_restore -j` le recharge en parallèle. Les fichiers contiennent des clés
(RSA des lieux, clés API) : ce sont des clés **du banc seulement**, jamais de la production,
et le dossier n'est jamais commité.

Chaque identifiant d'instantané est unique, et noté dans chaque résultat.

**Chaque restauration fait, dans l'ordre :**
1. arrêter la pile ;
2. recréer une base Lespass **vide**, puis `pg_restore -j <cœurs> lespass.dump` ; remettre
   `fedow.sqlite3` et `faux_stripe.json` ;
3. **vider Redis** (sinon la file Celery d'une campagne de rupture, avec des milliers de PDF
   en attente, tournerait sur la base restaurée), **memcached de Lespass et de l'ancien
   Fedow** (plafonds, codes de connexion, jetons des écrans de tireuses,
   `controlvanne/viewsets.py:1253`) et **mailpit** ;
4. redémarrer la pile ;
5. **appliquer les migrations** du code courant (`migrate_schemas` côté Lespass, `migrate`
   côté ancien Fedow) : l'instantané peut être plus vieux que le code. Les migrations
   appliquées sont notées dans le résultat ;
6. reconnecter les terminaux et les tireuses (§5.7).

`make bench-preparer` (temps 1 et 2, plusieurs heures) fabrique un instantané ; il ne se
refait que si les fixtures changent, ou si une migration ne peut pas s'appliquer sur
l'instantané. **`make bench-recharger`** fait seulement la restauration ci-dessus (quelques
minutes) : c'est elle que `make bench` appelle au début.

---

## 7. Le générateur de charge

### 7.1 Locust, dans son propre conteneur
- **Locust**, parce que les scénarios s'écrivent en **Python**, lisible par l'équipe (k6
  demande du JavaScript).
- L'image officielle `locustio/locust`, **sans rien ajouter aux dépendances du projet**.
- Épinglé sur les cœurs efficacité (12-19), **un seul conteneur**, avec un processus par cœur
  (`--processes`).
- Client `FastHttpUser` : 5 à 6 fois moins de CPU que le client par défaut. Les WebSockets
  passent par une bibliothèque WebSocket dans le même conteneur.
- On surveille le CPU du générateur : s'il dépasse 80 %, la mesure est fausse (c'est lui qui
  freine).

### 7.2 Comment le générateur envoie la charge

Par défaut, Locust simule un nombre fixe d'utilisateurs : quand le serveur ralentit, chaque
utilisateur attend sa réponse, donc **le générateur envoie moins**, et les mauvais temps
disparaissent des statistiques (« omission coordonnée »).

**Caisse et tireuses : un rythme par appareil, et le débit atteint comparé au débit visé.**
Chaque terminal ou tireuse simulé vise un rythme fixe (`constant_pacing`). C'est fidèle : un
vrai terminal attend aussi sa réponse. Mais `constant_pacing` ne rattrape pas le retard :
quand une réponse dépasse l'intervalle, le débit baisse **en silence**. Le résultat compare
donc toujours le **débit atteint** au **débit visé** ; un écart est un échec du palier, même
sans erreur.

**Billetterie et recharges en ligne : les visiteurs arrivent à rythme fixe.** Chaque
utilisateur Locust est **un visiteur** : il fait le parcours **une fois**, avec une session
neuve et sa propre IP (§5.7), puis s'arrête. Le rythme d'arrivée est le réglage du palier.

### 7.3 Les scénarios

**S1 — Caisse (le cœur du banc).** Un utilisateur Locust = un terminal.
1. Une fois, avant la mesure : comme l'application Android, un **formulaire POST anonyme**
   vers `/laboutik/auth/bridge/` (`api_key`, `type_app`), puis la redirection vers
   `/laboutik/caisse?type_app=…` → cookie de session (§5.7). L'application est un lanceur
   Cordova local (`http://localhost`) ; le cookie est `SameSite=Lax`, donc un terminal
   **relancé** arrive toujours anonyme sur le bridge
   (`laboutik_client_android_v2/mobile-app/www/assets/js/modules/utils.js`, `goServer`).
2. Une fois : `GET /laboutik/caisse/` (jeton CSRF), `POST /laboutik/caisse/carte_primaire/`,
   puis `GET /laboutik/caisse/point_de_vente/`.
3. En boucle, au rythme du palier :
   - `POST /laboutik/paiement/moyens_paiement/` avec 1 à 4 articles tirés au hasard → lit la
     `cle_idempotence_paiement` ;
   - `GET /laboutik/paiement/lire_nfc/?total=…` ;
   - `POST /laboutik/paiement/payer/` avec `moyen_paiement=nfc` et une carte tirée au hasard
     (80 % FED, 20 % locale, M2).
   - 1 vente sur 10 se paie en espèces ou en CB (sans appel distant).
4. La lecture NFC se fait sur le terminal : le générateur envoie directement le `tag_id`.
5. Cas à injecter, à faible dose : solde insuffisant (complément), double envoi de la même
   clé d'idempotence (double clic).

**S2 — WebSockets des caisses.** 100 connexions `ws/laboutik/<pv>/` ouvertes pendant toute la
campagne, avec le **cookie de session du terminal** et l'en-tête
**`Origin: https://<domaine du lieu>`** : `AllowedHostsOriginValidator` refuse sinon
(`TiBillet/asgi.py:29`), et une bibliothèque WebSocket Python ne l'envoie pas seule. Chaque
caisse envoie un `ping` 500 ms après chaque échange HTMX, comme la vraie page. On compte les
messages reçus et les déconnexions.

**S3 — Recharges en caisse.** 10 terminaux « Recharge » : espèces et CB (crédit TLF local).
La borne avec TPE Stripe est hors banc ; H9 se mesure à part, avec une tâche
`poll_payment_intent_status` qui interroge le faux Stripe.

**S4 — Entrées.** Scans de billets (`/scan/check_ticket/`, `/scan/ticket/`) au rythme du §4.3,
avec la `ScannerAPIKey` du festival.

**S5 — Tireuses (M6).** Un utilisateur Locust = une tireuse, qui imite le Pi
(`controlvanne/Pi/main.py`, `controlvanne/Pi/controllers/tibeer_controller.py`,
`controlvanne/Pi/network/backend_client.py`). Toutes les requêtes portent
`Authorization: Api-Key <clé>` ; le Pi garde une connexion HTTP ouverte et **aucun cookie**.
1. Au démarrage : `POST /controlvanne/api/tireuse/ping/`, puis, pour l'écran :
   `POST /controlvanne/auth-kiosk/` avec la clé, puis
   `GET /controlvanne/kiosk/<uuid>/?kiosk_token=…` qui pose le cookie de session de l'écran
   (étapes 4 à 6 de `main.py`). `auth-kiosk` est plafonné à **10 par minute et par IP**
   (`controlvanne/viewsets.py:1171-1174`) : 10 tireuses derrière une IP sont pile à la limite.
2. En boucle, le cycle du §4.2 : `authorize`, `pour_start`, un `pour_update` par seconde
   pendant 5 à 8 s ; carte suivante pendant le délai de grâce de 3 s → `pour_end` de la
   précédente puis `authorize` de la nouvelle, sans `card_removed` ; parfois une vraie pause
   (> 3 s) → `pour_end` puis `card_removed`.
3. **Les délais du client sont ceux du Pi** : 1 s pour `pour_update`, 3 s pour les autres
   événements, 4 s pour `authorize`, 5 s pour `ping`. Côté serveur, `authorize` lit le FED sur
   l'ancien Fedow avec un délai de 10 s (`controlvanne/billing.py:297`) : le Pi abandonne
   avant. Ces délais sont indispensables pour que K4 et K6 disent la vérité.
4. En parallèle, **l'écran de la tireuse** : `ws/rfid/<uuid>/` ouvert en permanence, avec le
   cookie de l'écran et l'en-tête `Origin` (refus 4003 sinon,
   `controlvanne/consumers.py:148-151`). On mesure le **retard** des mises à jour (temps entre
   le `pour_update` envoyé et le message reçu). L'écran se reconnecte seul : 1 s, doublé à
   chaque échec, 30 s au plus (`controlvanne/static/controlvanne/js/ecran_tireuse.js:291-317`).
5. Cas à injecter, à faible dose : **`authorize` rejoué** après un délai dépassé (le Pi
   réessaie toutes les 2,5 s, `AUTHORIZE_RETRY_DELAY_S`) ; `card_removed` manquant (session
   orpheline reprise au badge suivant). Le Pi ne rejoue **jamais** `pour_end`. `authorize` est
   plafonné à 30 par minute et par clé (`controlvanne/viewsets.py:503-524`) : le rythme prévu
   (~7 par minute) passe.

**S6 — Billetterie anonyme.** Accueil, liste des événements, page de l'événement, robots.txt,
sitemap.xml (avec et sans le cache nginx).

**S7 — Achat de billet, jusqu'au mail (M8).** S6, puis connexion par code (code lu dans
mailpit), panier, validation → session de paiement sur le faux Stripe → geste de paiement →
retour sur Lespass et webhook (envoyé aux deux serveurs, §5.5) → billet créé → **PDF généré et
mail reçu dans mailpit**.
On mesure le temps de chaque étape, et le délai jusqu'au mail.

**S8 — Recharge en ligne (M9).** Connexion par code, `/my_account`, recharge → session créée
par l'ancien Fedow sur le faux Stripe → paiement → webhook vers l'ancien Fedow → retour sur
Lespass → FED visible sur la carte.

**S9 — Gestionnaires dans l'admin** (ajouté le 2026-12-13, coupé par défaut). Un
utilisateur Locust = un gestionnaire d'un festival (`admin-<schema>@<domaine du banc>`,
admin du lieu). Connexion par code une fois, puis, au rythme
`--pages-admin-par-minute` (2 par défaut) : `GET /admin/` (tableau de bord : chiffre
d'affaires de trois journées, prochains événements), `GET
/admin/comptabilite/cloturecaisse/rapport-temps-reel/` (rapport X), `GET
/admin/BaseBillet/vente/` (liste des ventes), en proportion 3 / 2 / 2. Ces pages lisent
beaucoup de lignes en base sans passer par l'ancien Fedow : c'est le scénario qui montre
le coût du pilote psycopg (`TECH_DOC/SESSIONS/POSTGRES/CHANTIER-03-psycopg-binaire.md`).
Activé par `make bench ARGS="--admins N"`. Pas de seuil p95 tant que le mainteneur n'en a
pas fixé : les lignes S9 s'affichent mais ne comptent pas dans le verdict « tout tient ».
Pas encore pris en charge par le générateur externe (banc distant).

**Mix festival.** S1 à S5, S7 et S8 en même temps : c'est la vraie journée.

---

## 8. Ce qu'on mesure pendant une campagne

| Mesure | Comment |
|---|---|
| Débit visé et débit atteint, temps (médiane, 95ᵉ, 99ᵉ centile), erreurs, par geste | Locust (export CSV) |
| CPU et RAM de chaque conteneur et de la pile entière, et **de chaque worker Gunicorn et Celery** | cgroups des conteneurs (`docker stats`), `ps` dans le conteneur ; la machine est déjà suivie dans OpenObserve (`jonas-FW13`) |
| Temps CPU par requête | CPU consommé par Gunicorn ÷ nombre de requêtes, par palier |
| **Attente d'un worker libre** | `urt` du journal nginx **moins** la durée de la requête dans le journal Gunicorn (`%(M)s`, `supervisor/conf.d/gunicorn.conf:47`). `rt − urt` ne mesure que le temps côté client |
| File Celery | longueur de la file dans Redis, relevée toutes les 5 s ; durée de chaque tâche (PDF, mail) |
| Retard des mails | temps entre le webhook de paiement et l'arrivée du mail dans mailpit |
| WebSockets | connexions ouvertes sur Daphne, messages reçus, retard des messages des tireuses |
| Connexions Postgres | `pg_stat_activity` (relevé toutes les 5 s) |
| Attentes de verrous | `pg_locks` joint à `pg_stat_activity` ; `log_lock_waits = on`. `deadlock_timeout` reste à **1 s** comme en production : à 200 ms, Postgres chercherait des interblocages 5 fois plus souvent sur les attentes du verrou du lieu (H4), et changerait ce qu'on mesure |
| Requêtes les plus coûteuses | extension `pg_stat_statements`, remise à zéro avant chaque campagne |
| Ancien Fedow | temps de réponse vus par Lespass ; CPU et RAM de son conteneur ; erreurs « base verrouillée » de SQLite dans son journal |
| CPU du générateur, du faux Stripe et de mailpit | leurs cgroups (doivent rester sous 80 %) |
| Tâches planifiées de Celery | liste des tâches `beat` exécutées pendant la campagne (§11) |

---

## 9. Le contrôle après chaque campagne

| Contrôle | Outil | Existe ? |
|---|---|---|
| Chaîne des ventes de chaque lieu (trous, maillons, HMAC, égalités) | `manage.py verify_integrity --schema …` | oui (`laboutik/management/commands/verify_integrity.py`) |
| Clôtures | `manage.py verify_clotures --tenant …` | oui |
| Jetons locaux contre transactions | `manage.py verify_transactions --tenant …` — **jamais `--fix-tokens`**, qui écrit | oui |
| Chaîne HMAC des `LigneArticle` (H6) | commande de contrôle | **à écrire** |
| Ventes et fins de tirage locales contre débits de l'ancien Fedow (`Reglement.reference_externe` contre la base SQLite du banc) | script de rapprochement | **à écrire** |
| Soldes finaux = soldes de départ − ventes réussies (inconnues tranchées par les bases, §6.3) | script de rapprochement | **à écrire** |
| Billets : chaque paiement payé du faux Stripe a son billet, son PDF et son mail dans mailpit ; aucun billet sans paiement | script de rapprochement | **à écrire** |
| Recharges en ligne : chaque webhook reçu par l'ancien Fedow a crédité la bonne carte, une seule fois | script de rapprochement | **à écrire** |
| Interblocages | journal Postgres (`deadlock detected`) | config du banc |

Une campagne n'est valable que si **tous** les contrôles passent. Sinon, c'est un bug à
part entière, noté avec la charge qui l'a provoqué.

---

## 10. Ce que ce chantier ne fait pas

- **Aucune optimisation** : ni cache, ni changement de workers en production, ni réécriture
  du paiement. On mesure, on rapporte.
- **Un seul changement de code applicatif** : la variable `STRIPE_API_BASE` (§5.5, D12), sans
  effet quand elle est absente. Tout le reste est ajouté à côté (compose, commande de
  fixtures, scénarios, contrôles, faux Stripe).
- **Aucun test sur la production**, ni sur la préproduction partagée.
- **Jamais le vrai Stripe, jamais l'ancien Fedow de production, jamais celui de dev.**
- Pas de test du proxy (Traefik, crowdsec) : H13 est rapporté à partir du profil de trafic.
- Pas les ~500 lieux de la production (M4) : l'effet du catalogue Postgres (H14) reste un
  écart connu.

---

## 11. Les campagnes

Chaque campagne commence par la **restauration de l'instantané** (§6.4), dure au moins
**10 minutes de plateau** après la montée en charge, et se fait 3 fois, **turbo coupé**.

**Les tâches planifiées de Celery tournent aussi pendant le banc** (`TiBillet/celery.py:75-185`) :
`cron_clotures_automatiques` chaque heure à la minute 0, `cron_publier_les_annonces` toutes les
10 minutes, `cron_refresh_seo_cache` toutes les 4 heures, et des tâches de nuit (2 h 30, 3 h,
4 h, 4 h 15, 5 h, 8 h UTC, lundi 3 h). Une clôture automatique au milieu d'un plateau change
l'état et la charge. Un plateau **ne chevauche jamais la minute 0** ni les heures de nuit, et
les tâches exécutées sont notées dans le résultat (sauf K8, qui les garde exprès : c'est la
vraie vie).

| # | Campagne | Ce qui varie | Ce qu'elle répond |
|---|---|---|---|
| K0 | Étalonnage | pile vide, une seule requête à la fois ; un geste léger pour le rapport banc / production | le temps « à vide » de chaque geste ; le rapport banc / production (§5.1) |
| KF0 | Construction de l'argent (temps 2 des fixtures) | 24 000 recharges en ligne, 6 000 recharges en caisse, 30 000 billets | une première mesure de l'ancien Fedow et de Celery en masse ; fait une fois |
| KF | Ancien Fedow seul | ses limites (2 vCPU, 2 Go), mélange `GET card/{tag}` + `POST transaction/` qui monte ; temps d'un `fsync` noté | sa capacité réelle sur SQLite (H15), à corriger par le disque (§5.4) |
| K1 | Caisse au gabarit de la production | gabarit « production » (1,8 vCPU, 3 Go), **5 workers `sync`** ; paliers C1 → C4 | où casse la production telle qu'elle est |
| K2 | Workers | `sync` 3, 5, 7, 9 ; `gthread` 3×4, 5×4, 9×2 ; Celery 2, 4, 6, 8 | le bon type et le bon nombre de workers |
| K3 | Gabarits | 2, 4, 8 vCPU × 4, 8 Go | le tableau de dimensionnement |
| K4 | Réseau vers l'ancien Fedow | délai ajouté par `tc netem` : 0, 100, 300, 1 000 ms (temps réel d'un appel noté, §5.4) ; puis **connexion refusée** ; puis **paquets perdus** (10 s d'attente par vente ; les délais 10 + 30 + 30 s dépassent les 30 s de Gunicorn, qui peut tuer le worker **après** un débit distant) | H1, H2 ; ce que coûte un ancien Fedow lent ou en panne ; les ventes « inconnues » |
| K5 | Billetterie | paliers T1 → T4 ; avec et sans micro-cache nginx | si le chantier de cache vaut la peine ; le retard des mails (H17) |
| K6 | Tireuses | 10 tireuses en continu, seules, puis avec la caisse au palier C2 | H8, H16 ; le retard des écrans |
| K7 | Mix festival | S1 à S5, S7, S8 ensemble, au palier C3 | la vraie journée |
| K8 | Endurance | mix au palier C2 pendant 2 heures | fuites de mémoire, connexions qui s'accumulent, file Celery qui grossit |
| K9 | Reconnexion des appareils | deux cas séparés, depuis **une seule IP**, avec les vrais plafonds : **(a) coupure réseau** sans relance (la page reste chargée, le cookie reste valable, seuls les WebSockets se reconnectent) ; **(b) relance des appareils** (100 terminaux repassent par le bridge, anonymes, plafond de 10 par minute ; 10 écrans de tireuses repassent par `auth-kiosk`, même plafond) | H12 ; le temps pour que tout le festival soit de nouveau en service |

---

## 12. Le banc dans le temps : `make` et historique (M10)

### 12.1 Deux niveaux, comme les tests

| Cible | Durée | Ce qu'elle fait | Quand |
|---|---|---|---|
| `make turbo-off` / `make turbo-on` | instantané | coupent et remettent le turbo (`sudo`) ; **déjà écrites** dans le `Makefile` | avant et après une série de bancs |
| `make bench` | ~25 min | vérifie que le turbo est coupé (sinon refuse) ; relève la charge de l'hôte ; restaure l'instantané (§6.4) ; **une configuration fixe** (gabarit « production », 5 workers `sync`) ; K0, puis le mix au palier C2 pendant 10 min ; contrôles du §9 ; écrit un résultat | régulièrement, comme `make test` et `make e2e` : avant une mise en production, après un chantier qui touche la caisse, les tireuses ou la billetterie |
| `make bench-complet` | plusieurs heures | toutes les campagnes du §11 | rarement : pour redimensionner le serveur, ou avant une saison de festivals |
| `make bench-comparer` | instantané | compare le dernier résultat au précédent **de la même machine, du même instantané et de la même version des scénarios** (sinon refuse) ; signale toute dégradation au-delà du seuil | après chaque `make bench` |

`make bench-preparer` construit la pile et fabrique l'instantané (temps 1 et 2, plusieurs
heures, §6.4). `make bench-recharger` recharge un instantané depuis zéro (quelques minutes).
Les deux s'utilisent à la main ; `make bench` appelle le second.

**Les seuils de dégradation se mesurent avant d'être fixés.** Avant de choisir un seuil, on
lance `make bench` **5 fois sur le même commit** pour connaître la variation normale du banc.
Le seuil est posé au-dessus de cette variation (point de départ proposé : +15 % sur un 95ᵉ
centile, −10 % sur un débit atteint, à ajuster).

Comme les autres cibles, les cibles `bench*` sont ajoutées à `CIBLES` dans le `Makefile` (sinon
`make` refuse le mot), et leur logique vit dans `scripts/`, comme `scripts/lancer_tests.sh`.

### 12.2 L'historique des résultats

**Un fichier JSON par relance**, dans le dépôt, dossier `benchmark/resultats/` (D13) :
`AAAA-MM-JJ-HHMM-<commit court>.json`. **Chaque relance produit aussi son compte rendu HTML**
(§12.4).

Pourquoi JSON plutôt que SQLite : un fichier par relance se lit à l'œil, se compare avec
`git diff`, et deux branches qui ajoutent chacune un résultat ne se marchent pas dessus. Un
petit script lit tous les fichiers pour tracer les tendances ; une base SQLite pourra être
reconstruite à partir d'eux si besoin.

**Contenu d'un résultat :**
- **la version** : commit git, branche, fichier `VERSION`, et si l'arbre de travail avait des
  modifications non commitées ;
- **la machine** : nom, modèle de CPU, état du turbo, RAM, version du noyau, version de
  Docker, charge de l'hôte et conteneurs actifs avant le banc ;
- **la configuration** : gabarit (vCPU, RAM), type et nombre de workers Gunicorn, concurrence
  Celery, version de l'ancien Fedow (commit) ;
- **ce qui doit rester identique pour comparer** : identifiant de l'instantané, migrations
  appliquées après restauration, version des scénarios, **empreintes des images** (`nginx`,
  `postgres`, `locustio/locust`, image Lespass : les étiquettes comme `latest` ne sont pas
  figées) ;
- **les tâches planifiées** de Celery exécutées pendant la mesure ;
- **les mesures**, par scénario : débit visé et atteint, médiane, 95ᵉ et 99ᵉ centile,
  erreurs ; RAM par worker ; CPU de la pile ; connexions Postgres au maximum ; retard des
  mails ; retard des écrans de tireuses ;
- **les contrôles** du §9 : réussi ou échoué, avec le détail des échecs.

Les fichiers bruts (CSV Locust, relevés Postgres) vont dans `benchmark/bruts/`, ignoré par
git ; le JSON en garde le résumé.

**Une comparaison n'a de sens que sur la même machine et la même configuration.**
`make bench-comparer` refuse de comparer deux résultats de machines, d'instantanés ou de
versions des scénarios différents, et signale un changement d'empreinte d'image.

### 12.3 Tout le banc dans un dossier `benchmark/` (demande du mainteneur)

Tout ce qui sert au banc vit dans **un seul dossier**, à la racine du dépôt :

```
benchmark/
├── README.md                    comment lancer le banc, en FALC
├── docker-compose.charge.yml    la pile du banc (§5.2)
├── env.banc.exemple             le .env du banc, fausses clés seulement (copié en .env.banc)
├── faux_stripe/                 le faux Stripe à état (§5.5)
├── locust/                      les scénarios S1 à S8 et le mix (§7)
├── scripts/                     préparer, recharger, mesurer, contrôler, comparer, rendre le HTML
├── resultats/                   un JSON par relance                    → commité
├── comptes-rendus/              un HTML par relance + index.html       → commité
├── instantanes/<identifiant>/   dump SQL, SQLite, faux Stripe, clés    → ignoré par git
├── bruts/                       CSV Locust, relevés Postgres et Docker → ignoré par git
└── pile/                        logs/ et www/ de la pile du banc       → ignoré par git
```

Les cibles `make bench*` appellent les scripts de `benchmark/scripts/` ; le `Makefile` ne fait
que les nommer, comme pour les tests.

**Deux exceptions, imposées par Django**, vivent hors de `benchmark/` :
- la commande de fixtures `preparer_banc_de_charge` : une commande `manage.py` doit être dans
  une app installée (`Administration/management/commands/`) ;
- les commandes de contrôle utiles au-delà du banc (chaîne HMAC des `LigneArticle`), dans
  l'app concernée (`laboutik/management/commands/`).

### 12.4 Les comptes rendus HTML

Chaque relance produit `benchmark/comptes-rendus/AAAA-MM-JJ-HHMM-<commit court>.html`, fabriqué
**à partir du JSON** par un script Python (le JSON reste la source ; le HTML peut toujours être
refait). Un fichier **autonome** : il s'ouvre sans serveur et sans Internet, graphiques en SVG
écrits par le script, aucune bibliothèque JavaScript.

**Contenu d'un compte rendu :**
1. **Le verdict en une ligne** : le palier tient ou non les seuils de D1 ; dégradation ou non
   par rapport à la relance précédente comparable.
2. **La version et la configuration** : commit, branche, `VERSION`, gabarit, workers, état du
   turbo, instantané, machine.
3. **Un tableau par scénario** : débit visé et atteint, médiane, 95ᵉ et 99ᵉ centile, erreurs,
   avec l'écart à la relance précédente (en couleur, et en texte pour les lecteurs d'écran).
4. **Des graphiques dans le temps de la campagne** : temps de réponse et débit, CPU et RAM de
   la pile, connexions Postgres, file Celery, retard des mails et des écrans de tireuses.
5. **Les contrôles du §9** : réussi ou échoué, avec le détail.
6. **Les tâches planifiées** exécutées, et la charge de l'hôte au départ.

**`benchmark/comptes-rendus/index.html`** liste toutes les relances, de la plus récente à la
plus ancienne, et trace **l'évolution des chiffres clés d'une version à l'autre** (95ᵉ
centile de la caisse, débit atteint, RAM par worker, retard des mails), une courbe par
machine. Il est refait à chaque relance.

Accessibilité : titres, tableaux avec en-têtes, chaque graphique accompagné d'un texte
équivalent ; le compte rendu se lit aussi au lecteur d'écran.

---

## 13. Le livrable du premier passage complet

Un rapport `TECH_DOC/SESSIONS/CHARGE/RAPPORT-<date>.md` qui contient :

1. **Le tableau de dimensionnement** : pour chaque palier (C1-C4, T1-T4, tireuses, mix), la
   plus petite configuration (vCPU, RAM, type et nombre de workers Gunicorn et Celery) qui
   tient le seuil de D1, corrigée par l'étalonnage K0.
2. La **RAM par worker** mesurée, et donc le nombre de workers que permet chaque serveur.
3. La **capacité de l'ancien Fedow** sur SQLite (KF), comparée au besoin du festival.
4. Pour chaque hypothèse H1 à H17 : **confirmée, infirmée ou non mesurée**, avec les chiffres.
5. Les contrôles du §9, campagne par campagne.
6. Les goulots confirmés, classés par impact, chacun avec une piste de chantier (sans le
   coder ici).

---

## 14. Les décisions

| # | Question | Réponse |
|---|---|---|
| D1 | Les seuils « ça tient » | **Pris** : caisse et tireuses : 95ᵉ centile **sous 1 s**, moins de 0,1 % d'erreurs, débit atteint = débit visé ; pages web : 95ᵉ centile **sous 2 s** |
| D2 | Comment créditer les cartes | **Pris** : par les vrais parcours, recharge en ligne `/my_account` (FED, faux Stripe) et recharge en caisse LaBoutik (TLF) (§6.2) |
| D3 | Reproduire les ~500 lieux de la production | **Pris : non**, seulement les lieux nécessaires |
| D4 | Les paliers de billetterie | **Pris** : T1 à T3 du §4.4 |
| D5 | Stripe | **Pris** : faux Stripe, parcours jusqu'au billet, au PDF et au mail dans mailpit (§5.5) |
| D6 | Les tireuses | **Pris** : 10 tireuses en continu, avec leurs appels et leurs WebSockets (§4.2, S5, K6) |
| D7 | Le plafond du bridge | **Pris** : on ne le change pas ; le banc maîtrise l'IP vue par Lespass (§5.7) |
| D8 | La borne de recharge | **Pris** : mesurée telle qu'elle est |
| D9 | L'ancien Fedow | **Pris** : Fedow V1 en vrai, sur SQLite ; Fedow V2 plus tard, avec le même banc (§5.4) |
| D10 | Couper le turbo pendant les campagnes | **Pris** : banc sur la machine du mainteneur uniquement (pas de VPS pour l'instant) ; `make turbo-off` / `make turbo-on` (écrites) ; le banc refuse de démarrer turbo actif (§5.1) |
| D11 | Le gabarit « production » | **Mesuré** : 1,8 vCPU et 3 Go, la part de Lespass sur le serveur (§2) |
| D12 | Ajouter `STRIPE_API_BASE` dans Lespass et dans l'ancien Fedow | **À confirmer** : seul changement de code applicatif, sans effet quand la variable est absente ; faux Stripe en HTTP simple (§5.3, §5.5). Le reste passe par des variables d'environnement existantes (`REQUESTS_CA_BUNDLE`, `STRIPE_TEST`, `STRIPE_ENDPOINT_SECRET_TEST`) |
| D13 | Où garder l'historique | **Pris** : tout le banc dans `benchmark/` ; un JSON et un compte rendu HTML par relance (`benchmark/resultats/`, `benchmark/comptes-rendus/`), commités par le mainteneur ; instantanés, fichiers bruts et dossiers de la pile ignorés par git (§12.3, §12.4) |

---

## 15. Découpage en chantiers

| # | Chantier | Contenu |
|---|---|---|
| 01 | Pile du banc | `docker-compose.charge.yml`, `.env` du banc, dossiers `logs/` et `www/` propres, limites par conteneur (`cpuset` partagé, `mem_limit` = `memswap_limit`), autorité TLS locale et `REQUESTS_CA_BUNDLE`, mailpit sans limite de messages, workers et Celery par variables, Postgres avec `pg_stat_statements` et journal des verrous, relevés, instantané (dump SQL + SQLite + faux Stripe) et rechargement depuis zéro |
| 02 | Ancien Fedow du banc | instance dédiée sur SQLite avec son memcached, bornée à 2 vCPU / 2 Go ; liaison `root_tibillet_handshake` ; conteneur voisin `tc netem` pour K4 ; mesure du `fsync` |
| 03 | Faux Stripe | serveur à état en HTTP (appels du §5.5), montants calculés, webhooks aux deux serveurs (signés pour l'ancien Fedow) ; `STRIPE_API_BASE` (D12) |
| 04 | Fixtures | `preparer_banc_de_charge` (temps 1) et construction de l'argent (temps 2) |
| 05 | Scénarios Locust | S1 à S8, mix ; rythme par appareil, arrivées à rythme fixe ; IP maîtrisées ; WebSockets |
| 06 | Contrôles | les outils « à écrire » du §9 |
| 07 | `make`, historique et comptes rendus | dossier `benchmark/` et ses entrées dans `.gitignore` ; `bench-preparer`, `bench-recharger`, `bench`, `bench-complet`, `bench-comparer` ; format JSON ; comptes rendus HTML et `index.html` (§12.3, §12.4) |
| 08 | Premier passage complet et rapport | K0 à K9, rapport du §13 |

Chaque chantier aura sa fiche `CHANTIER-NN-*.md` dans ce hub, et son fichier
`CHANGELOG/`.

---

## Sources

**Production et code :** OpenObserve (flux `acces_web`, métriques `host_*` et
`conteneur_*`, 21 → 30 novembre 2026) ; relevé du code du 2026-11-30 (références
`fichier:ligne` dans le §3).

**Chiffres de festival et de billetterie** (surtout des vendeurs : ordres de grandeur) :
- [Weezevent — livre blanc cashless (2018)](https://static-welcome.weezevent.net/wp-content/uploads/2018/05/18112125/Livre-blanc-cashless-Weezevent.pdf)
- [Billfold — dimensionner le RFID pour les grands événements](https://www.billfold.tech/blog/how-rfid-systems-for-large-events-scale-successfully)
- [Ticketfairy — systèmes de paiement de festival](https://www.ticketfairy.com/blog/cashless-payment-systems-showdown-rfid-vs-app-based-vs-token-solutions-for-festivals)
- [Nehos — billetterie de festival](https://nehos-groupe.com/cas-usage/loisirs-tourisme/billetterie-festival/)
- [Weezevent — le mythe du sold-out](https://weezevent.com/fr/blog/mythe-du-sold-out/)
- [Ticketchainer — pics d'affluence en billetterie](https://ticketchainer.com/en/la-gestion-de-la-billetterie-pour-les-grands-evenements-anticiper-la-demande-et-gerer-les-pics-daffluence/)
- [Hiring Bar — ventes de billets épuisées](https://hiringbar.dev/cases/ticket-drops)
- [AWS — billetterie à grand volume](https://aws.amazon.com/blogs/compute/handling-large-volume-of-transactions-with-aws-lambda-managed-instances/)

**Méthode de test de charge :**
- [Locust — modèles fermé et ouvert](https://medium.com/locust-cloud/locusts-and-honey-badgers-closed-vs-open-workload-models-in-load-testing-9f59abfc6d9f)
- [k6 — open vs closed (omission coordonnée)](https://grafana.com/docs/k6/latest/using-k6/scenarios/concepts/open-vs-closed/)
- [Locust — augmenter le débit (FastHttpUser)](https://docs.locust.io/en/2.44.2/increasing-request-rate.html)
- [Locust — mode distribué](https://docs.locust.io/en/2.15.1/running-distributed.html)
- [Gunicorn — design et types de workers](https://gunicorn.org/design/)
- [Forum Django — workers sync et gthread](https://forum.djangoproject.com/t/django-async-vs-sync-is-slow/21541)
- [Heroku — concurrence et connexions à la base](https://devcenter.heroku.com/articles/python-concurrency-and-database-connections)
- [Render — limites de connexions Postgres](https://render.com/tutorials/postgres-on-render/connection-limits-and-pooling)
- [Ticket Django #30375 — FOR NO KEY UPDATE](https://code.djangoproject.com/ticket/30375)
- [pgsql-general — interblocage avec select_for_update (Postgres 17)](https://www.postgresql.org/message-id/CAHAc2jd%3Dx-6hM%3DCoEYOaJ6ST5p-nGkTxDmh%3DPrwxacnkUp%3D31A%40mail.gmail.com)
- [DjangoCon Europe 2023 — Django pour 14,9 millions d'utilisateurs](https://djangotv.com/videos/djangocon-europe/2023/djangocon-europe-2023-squeezing-django-performance-for-149-million-users-on-whatsapp/)
- [LoadForge — guide de test de charge Django](https://loadforge.com/guides/web-frameworks/django-load-testing-guide)
- [Django Channels — tests de charge (2016)](https://github.com/django/channels/blob/master/loadtesting/2016-09-06/README.rst)
- [stripe-mock (Stripe) — serveur sans état, sans webhooks](https://github.com/stripe/stripe-mock)
