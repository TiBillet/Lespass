# Chantier 01 — Monter Postgres de 13 à 17, en le répétant d'abord en local

> **Statut** : étude du 2026-11-30, relue par un agent Fable le même jour (corrections
> intégrées). Script écrit le 2026-12-02 (`scripts/montee_postgres_17/`, non commité).
> **Répétition A verte** le 2026-12-03 (§6.3). Prochaine étape : la répétition B (§6.2).
> Décisions attendues du mainteneur : §10.
>
> **But** : la prod quitte Postgres 13 sans perdre une ligne. On répète la procédure deux
> fois en local (copie de prod isolée, puis pile de dev). On ne touche à la prod qu'une fois
> les deux répétitions vertes.

## 1. Pourquoi

- Postgres 13 n'a plus de correctifs de sécurité depuis novembre 2025.
- Django 5.2 refuse de démarrer sur Postgres 13 : il exige la version 14 ou plus.
  Ce chantier passe donc **avant** la montée de Django (chantier 02).
- Django 4.2, la version actuelle, fonctionne sur Postgres 17. On change la base sans
  toucher au code.

## 2. Les choix

### 2.1 La version cible : 17, et pas 18

Le client `pg_dump` / `pg_dumpall` de l'image `lespass_django` est en 17 (paquet Debian 13,
17.11 sur l'image de dev le 2026-11-30 ; `dockerfile` part de `python:3.11` sans épingler la
distribution, à revérifier sur l'image de prod). C'est lui qui fait la sauvegarde
(`cron/saveDb.sh`, une fois par heure, à la demi-heure). Un client 17 **refuse** de sauvegarder un
serveur 18. Passer en 18 demanderait d'installer le client 18 depuis le dépôt pgdg dans
`dockerfile`, et de changer le chemin du volume (l'image `postgres:18` range ses données
ailleurs). Postgres 17 est maintenu jusqu'en novembre 2029.

**La suite, à prévoir sans urgence** (vérifié le 2026-12-01 sur djangoproject.com) :

| Django | Sortie | Fin du support | Postgres minimum |
|---|---|---|---|
| 5.2 LTS | avril 2025 | avril 2028 | 14 |
| 6.1 | 5 août 2026 | — | 15 |
| 6.2 LTS | avril 2027 (prévue) | avril 2030 | 16 |

Postgres 17 convient à toutes ces versions. Mais il s'arrête en novembre 2029, cinq mois
avant la fin de Django 6.2 : une autre montée de Postgres (18 ou plus) sera à faire d'ici là.
Elle pourra reprendre ce même script.

### 2.2 L'image : `postgres:17-bookworm`

C'est le même système (Debian 12, glibc 2.36) que l'image actuelle `postgres:13-bookworm`.
L'ordre de tri des textes (collation `en_US.utf8`) reste **identique**. Une image en
Debian 13 changerait la glibc, donc peut-être des tris : une variable de moins à surveiller.

### 2.3 La méthode : sauvegarde puis restauration, et pas `pg_upgrade`

| | Sauvegarde + restauration (retenue) | `pg_upgrade` |
|---|---|---|
| Lisibilité | Deux commandes connues de tous : `pg_dump`, `pg_restore` | Les binaires 13 et 17 dans le même conteneur (image tierce) |
| Retour arrière | L'ancien dossier `./database` n'est **jamais touché** | Avec `--link`, l'ancien dossier devient inutilisable |
| Index et tris | Reconstruits à neuf | Gardés tels quels |
| Durée de coupure | Plus longue : il faut tout recharger | Quelques minutes |

La base est petite (645 Mo en dev ; copie de prod à froid du 2026-10-11 : 2,9 Go de
dossier). La coupure plus longue est acceptable. La répétition A donnera sa durée réelle.

**Le format : `pg_dump -Fc` de la base seule, pas `pg_dumpall`.** `pg_dumpall` emporte les
rôles avec leurs mots de passe. Il remettrait l'ancien hash `md5` (§3, piège 1).

## 3. Les pièges connus

| # | Piège | Ce qui casse | Parade |
|---|---|---|---|
| 1 | Le mot de passe du rôle (`ticket_postgres_user` en prod, `lespass_postgres_user` en dev) est en `md5`. Une image 14 ou plus crée un cluster en `scram-sha-256` (`pg_hba.conf` : `host all all all scram-sha-256`) | Si l'ancien hash revient, **Django ne peut plus se connecter** | Restaurer avec `pg_dump` (base seule). Le rôle est créé neuf par l'image, depuis le `.env`, avec un hash scram |
| 2 | La configuration réglée à la main dans l'ancien dossier (`postgresql.conf`, `postgresql.auto.conf`, `pg_hba.conf`) | Elle **n'est pas reprise**. Prod : `max_connections`, `shared_buffers`, `work_mem`, `maintenance_work_mem` sont réglés dans `postgresql.conf` (§4.2) | Les quatre passent dans le `command:` du compose (§4.2) |
| 3 | `max_locks_per_transaction=4096` | Sans lui : « out of shared memory » à la suppression d'un objet partagé, et pendant `pg_dump` | Recopier le `command:` actuel tel quel |
| 4 | Les rôles autres que `lespass_postgres_user` | `pg_dump` ne les emporte pas. Un `GRANT` vers un rôle absent arrête `pg_restore --exit-on-error` | Inventaire (§4) ; recréer ces rôles avant la restauration |
| 5 | Les réglages posés par `ALTER DATABASE … SET`, une deuxième base dans la grappe | Ni l'un ni l'autre dans un `pg_dump` de la base seule | Inventaire (§4) |
| 6 | Une collation ou un encodage autre que `en_US.utf8` / `UTF8` | La base neuve aurait un autre tri | Inventaire (§4) ; si différent, `POSTGRES_INITDB_ARGS` dans le compose |
| 7 | Les statistiques du planificateur | Pas dans le dump : requêtes lentes jusqu'au premier `ANALYZE` | `vacuumdb --all --analyze-only -j 2`, application encore fermée |
| 8 | La mémoire partagée de Docker (`/dev/shm` = 64 Mo) | **Arrivé en répétition A** : `pg_restore` échoue en vérifiant les clés étrangères, « could not resize shared memory segment … No space left on device ». Postgres 17 donne aussi deux fois plus de mémoire aux jointures par hachage que la 13 (`hash_mem_multiplier` = 2) : l'erreur pourrait sortir en service | `shm_size: 256mb` sur le service Postgres 17. `montee.sh` l'ajoute aux compose de prod et de dev ; `repetition.yml` l'a |
| 9 | La place sur le disque | L'ancien dossier, le dump et le nouveau dossier cohabitent | Mesurer (§4). Il faut environ 2 fois `./database` de libre, plus le dump |
| 10 | Les anciennes sauvegardes borg (`pg_dumpall` faits sur la 13) | Les restaurer sur la 17 remet le hash `md5` (piège 1) | Pour un secours avec un ancien dump : `ALTER ROLE … PASSWORD …` juste après |
| 11 | Un dump fait par le client 17 et rechargé dans un Postgres 13 (répétition A seulement) | Lignes refusées : `SET transaction_timeout`, `CREATE DATABASE … LOCALE_PROVIDER` | Erreurs connues, sans effet sur les données. Créer la base à la main, puis reprendre après le `CREATE DATABASE` (méthode de l'audit La Cabine) |
| 12 | Une image 17 sur un dossier **vide** lance `initdb` sans rien dire | Un `docker compose up -d` avec le compose modifié, avant la restauration, donne un **Postgres 17 vide** qui démarre normalement | Le compose de prod n'est modifié que **pendant** la nuit, par le script (§8). Le script refuse un dossier cible non vide |
| 13 | `cron/saveDb.sh:60` efface tout fichier de `/Backup/dumps` vieux de plus de 30 min | Le dump de la bascule disparaîtrait à la première sauvegarde suivante | Ranger le dump de la bascule dans `/Backup/pg17/`, hors de `dumps/` |

Rien d'autre ne dépend de la version. En dev : la seule extension est `plpgsql`, il n'y a
aucun « large object », un seul rôle, une seule base, et aucune collation ICU. Les types de
colonnes présents (texte, nombres, dates, `uuid`, `jsonb`, `inet`) ont la même sortie texte
en 13 et en 17. Le code Django n'emploie aucune fonction propre à Postgres 13.

À savoir pour la répétition B : les tests appellent `public.clone_schema`
(`tests/pytest/schemas_clones.py:239`), une des 4 fonctions plpgsql de `public`, restaurées
telles quelles. Si ces tests cassent en 17, chercher là d'abord.

## 4. L'inventaire de la prod, en lecture seule, avant tout

### 4.1 Ce que dit le dump de prod du 2026-12-02

Lu dans `tibillet.re-M0247-2026-12-02-18-30.sql.gz` (le `pg_dumpall` de `cron/saveDb.sh`),
sans lire aucune ligne de données ni aucun hash de mot de passe :

| Point | Résultat | Piège |
|---|---|---|
| Serveur | Postgres 13.23 | — |
| Client `pg_dump` de l'image de prod | 17.11 (Debian 13) : la cible 17 est confirmée | §2.1 |
| Rôles | Un seul : `ticket_postgres_user`, superuser, hash **`md5`** | 1 confirmé, 4 écarté |
| Bases | Une seule : `tibillet`, `UTF8`, `libc`, `en_US.utf8` | 5 et 6 écartés |
| `ALTER DATABASE … SET`, `ALTER ROLE … SET` | Aucun | 5 écarté |
| Extensions, large objects, fonctions, vues, déclencheurs | Aucun | — |
| Volume | 556 schémas, 71 557 tables, 145 885 index ; 415 Mo de SQL (104 Mo compressé) | — |

### 4.2 Ce que dit le serveur de prod (lu par le mainteneur le 2026-12-02)

Lecture seule : `pg_settings` (réglages qui ne sont pas ceux par défaut), `du`, `df`,
`pg_hba.conf`, `crontab -l`. Le dossier Lespass de prod est `/home/ubuntu/main-lespass`.

**Les réglages faits à la main** (piège 2). Les quatre lignes ci-dessous diffèrent de ce
qu'écrit `initdb` dans un dossier neuf. Ils sont dans `postgresql.conf`, donc **perdus** par une
image 17 neuve s'ils ne passent pas dans le `command:` du compose :

| Réglage | Prod | Ce qu'écrit `initdb` |
|---|---|---|
| `max_connections` | 50 | 100 |
| `shared_buffers` | 256 Mo (32 768 pages de 8 Ko) | 128 Mo |
| `work_mem` | 8 Mo | 4 Mo |
| `maintenance_work_mem` | 256 Mo | 64 Mo |

Les autres lignes (`DateStyle`, `TimeZone`, `lc_*`, `listen_addresses`, `max_wal_size`,
`min_wal_size`, `dynamic_shared_memory_type`, `default_text_search_config`) sont celles
qu'écrivent `initdb` et l'image : la 17 les aura d'elle-même. `max_locks_per_transaction`
vient déjà du `command:`. Le `command:` du service, en 17, devient donc :

```yaml
    command: >
      postgres
      -c max_locks_per_transaction=4096
      -c max_connections=50
      -c shared_buffers=256MB
      -c work_mem=8MB
      -c maintenance_work_mem=256MB
```

On reprend les valeurs actuelles telles quelles : un seul changement à la fois (la version).
`maintenance_work_mem` à 256 Mo sert aussi la restauration : c'est la mémoire de chaque
construction d'index.

**Le disque** (piège 9) : dossier Postgres 4,7 Go ; 25 Go libres sur 78 Go. Il faut le
nouveau dossier (4,7 Go au plus : une base rechargée n'a plus de trous) et le dump `-Fc`
(quelques centaines de Mo). La place suffit, avec l'ancien dossier gardé.

**`pg_hba.conf`** : `trust` en local, puis `host all all all md5` pour le réseau Docker. Une
image 17 neuve écrit `scram-sha-256` à la place, et crée le rôle avec un hash scram (piège 1).
Rien à reporter.

**La crontab** de l'utilisateur `ubuntu` :
- `30 * * * *` : `cron/saveDb.sh`, **une fois par heure**, à la demi-heure ;
- `15 6 * * *` : `cron/check_backup.sh`, chaque jour à 6 h 15 (il télécharge le dernier dump
  de borg, il ne touche pas Postgres).

La nuit de la bascule, c'est la ligne `saveDb.sh` qu'on met en commentaire (§5.2).

## 5. Le script : un tronc commun, trois façons de couper et d'échanger

Une procédure recopiée à la main la nuit de la bascule n'a jamais été testée. On écrit donc
un script, et on le répète.

**Les fichiers** (`scripts/montee_postgres_17/`) :
- `montee.sh <prod|dev|repetition>` : la montée. Avec `rouvrir` ou `retour-arriere` en
  deuxième argument : relancer l'application, ou remettre la 13 puis relancer. En cas
  d'échec, il dit lequel des deux lancer ;
- `empreinte.sql` : l'empreinte (§7) ;
- `repetition.yml` et `preparer_repetition.sh` : la pile isolée de la répétition A (§6.1). Mais les trois environnements ne se coupent pas de la même
façon. Le script a donc un **tronc commun**, identique partout, et **trois fonctions**
propres à chaque environnement.

### 5.1 Le tronc commun (identique en A, en B et en prod)

1. **Contrôles avant d'agir**, sinon STOP sans rien changer :
   - aucun `pg_dump` en cours (`pg_stat_activity`, `application_name LIKE 'pg_dump%'`,
     comme `scripts/mise_a_jour_prod.sh:307`) ;
   - assez de place sur le disque ;
   - le dossier ou volume cible n'existe pas, ou il est vide.
2. `arreter_les_ecrivains` (§5.2). Puis contrôle : `pg_stat_activity` ne montre plus aucune
   connexion de l'application.
3. **Sauvegarder** :
   `pg_dump -h lespass_postgres -U $POSTGRES_USER -d $POSTGRES_DB -Fc -f /Backup/pg17/avant-pg17.dump`.
4. **Empreinte « avant »** (§7).
5. `echanger_postgres` (§5.2) : arrêt propre de la 13, démarrage de la 17 sur un dossier
   neuf.
6. **Attendre la 17 en TCP** : boucle `pg_isready -h lespass_postgres`, puis
   `psql "host=lespass_postgres user=… password=…" -c 'select 1'`, depuis le conteneur
   Django. C'est indispensable : au premier démarrage, l'image lance un serveur temporaire
   (socket seule), crée le rôle et la base, l'arrête, puis lance le vrai. Une commande
   lancée trop tôt touche le serveur temporaire. Ce contrôle prouve aussi que le mot de
   passe scram fonctionne, comme pour Django.
7. **Restaurer** :
   `pg_restore -h lespass_postgres -U $POSTGRES_USER -d $POSTGRES_DB -j 2 --exit-on-error /Backup/pg17/avant-pg17.dump`.
   `-j 2` : la prod a 2 vCPU.
8. **Statistiques** : `vacuumdb -h lespass_postgres -U $POSTGRES_USER --all --analyze-only -j 2`.
   Pas `--analyze-in-stages` : il sert quand l'application tourne déjà, ici elle est fermée.
9. **Contrôles** : de nouveau `pg_stat_activity` sans connexion de l'application ;
   empreinte « après » ; `diff` des deux empreintes (vide) ; `manage.py check`.
10. **Point de non-retour.** Tout est vert : `rouvrir` (§5.2). Sinon : retour arrière (§9).

Le nom `lespass_postgres` ne change jamais, en B et en prod : `cron/saveDb.sh:15`
(`PGHOST`), `scripts/mise_a_jour_prod.sh:56` et l'alias `postgres` de Django
(`TiBillet/settings.py:600`) en dépendent. On change l'image et le dossier du même service.

**Si l'étape 7 échoue** : arrêter la 17, supprimer le dossier cible (`./database17`
appartient à l'uid 999 : `sudo rm -rf`), corriger, reprendre à l'étape 5. La 13 reste arrêtée
et intacte ; le dump de l'étape 3 suffit.

### 5.2 Les fonctions propres à chaque environnement

| Fonction | Prod | Répétition B (dev) | Répétition A (pile isolée) |
|---|---|---|---|
| **Verrou** | `flock` sur `logs/mise_a_jour.lock`, descripteur 9 (comme `make update`) **et** ligne `saveDb.sh` de la crontab commentée | Pas de sauvegarde en dev | Rien |
| `arreter_les_ecrivains` | Page de maintenance nginx (`docker-compose.prod.yml:153-159`, puis `up -d --no-deps lespass_nginx`) ; `supervisorctl stop gunicorn daphne celery` ; **`docker update --restart=no lespass_django`** | Serveur de dev arrêté dans son pane byobu ; Celery arrêté : `docker exec lespass_django supervisorctl -c /DjangoFiles/supervisor/supervisord_dev.conf stop celery` (depuis le 2026-12-01, il n'y a plus de conteneur `lespass_celery` en dev) | Aucune application : rien à arrêter |
| `echanger_postgres` | `docker compose -f docker-compose.prod.yml stop -t 120 lespass_postgres` ; vérifier « database system is shut down » dans ses logs ; modifier le compose (image 17, `./database17`) ; `up -d --no-deps lespass_postgres` | Même chose avec `docker-compose.yml` : image 17, volume neuf `lespass_dev_db17` | Deux conteneurs côte à côte : `repetition_pg13` arrêté avec `-t 120`, `repetition_pg17` démarré (§6.1) |
| `rouvrir` | `docker update --restart=unless-stopped lespass_django` ; `supervisorctl start gunicorn daphne celery` ; nginx normal ; crontab remise | `rsp` dans byobu (il relance aussi Celery), puis un 200 sur `https://lespass.tibillet.localhost/` | Rien |

Pourquoi `docker update --restart=no` : `supervisord` démarre gunicorn, daphne et Celery
tout seul (`autostart=true` dans `supervisor/conf.d/`). Si `lespass_django` redémarre pendant
la restauration (redémarrage de Docker, `up -d` sans nom de service), l'application et le beat
Celery écrivent dans la 17 à moitié chargée. L'empreinte « après » ne voudrait plus rien dire.
La nuit de la bascule du 2026-10-11 a fait de même.

Pourquoi `--no-deps` : `lespass_django` a `depends_on` et `links` vers `lespass_postgres`
(`docker-compose.prod.yml:89-96`). Un `up -d` sans `--no-deps` peut recréer Django.

Pourquoi commenter la crontab : le verrou ne bloque pas la sauvegarde, il la fait attendre
25 min puis sortir en erreur (`cron/saveDb.sh:44-47`). Une sauvegarde en attente part dès
que le verrou tombe : un `pg_dumpall` sur 71 557 tables à la réouverture. Et si le
fichier verrou est illisible dans le conteneur, elle part **sans** verrou
(`cron/saveDb.sh:48-49`).

**Conséquence** : la répétition A ne teste que le tronc commun. La répétition B est la seule
qui joue « un service, compose modifié, `up -d --no-deps` », comme la prod. Les deux sont
nécessaires.

## 6. Les répétitions

### 6.1 Répétition A — une copie de la prod, dans une pile isolée

**Sert à :** prouver qu'aucune ligne n'est perdue, et chronométrer la coupure, sur les
vraies données (556 schémas, 71 557 tables au 2026-12-02).

**La pile** reprend la conception de `COMPTABILITE/CHANTIER-05-R-copie-prod.md` (§3 et §4).
Le dossier `db-prod/` de cette fiche **n'existe plus** sur le poste (il reste listé dans
`.gitignore` et `.dockerignore`) : il faut le refaire. Version allégée :

| Conteneur | Image | Rôle |
|---|---|---|
| `repetition_pg13` | `postgres:13-bookworm`, même `command:` que la prod | La prod simulée |
| `repetition_pg17` | `postgres:17-bookworm`, même `command:` | La cible |
| `repetition_outil` | l'image de `lespass_django` (client 17), `sleep infinity` | Lance `pg_dump`, `pg_restore`, `psql` et `manage.py check` |

Les **trois** conteneurs sont bridés ensemble à la taille de la prod (2 vCPU, 3,9 Go) : en
prod, tout partage la même machine. Sinon la durée mesurée serait trop optimiste.

Règles reprises de 05-R :
- réseau Docker `internal: true`, aucun port publié, aucun Celery, aucun Traefik ;
- un `.env` à part, avec une `FERNET_KEY` neuve, jamais celui de la prod ;
- **les mêmes `POSTGRES_USER` et `POSTGRES_DB` que la prod**, avec un mot de passe neuf
  (sinon les `ALTER … OWNER TO` du dump visent un rôle absent, et `--exit-on-error` arrête
  la restauration) ;
- le dump vit dans `db-prod/` ;
- Claude ne lit que des nombres et des empreintes, jamais une ligne de données ;
- à la fin : détruire la pile et ses volumes, puis effacer le dump.

**Le dump de départ** : le dernier `pg_dumpall` de borg. Il recrée le rôle avec le hash `md5`
de la prod : le piège 1 est bien simulé. 05-R refusait `pg_dumpall` pour sa propre pile ; ici
c'est voulu, pour reproduire la grappe telle qu'elle est.

**Les seules commandes Django** sont `manage.py check` : il n'écrit rien et n'appelle rien.
05-R interdit tout `manage.py` avant sa neutralisation SQL ; `check` en est la seule
exception, et le réseau reste coupé.

**L'ordre :**

1. Contrôler le dump avant tout : il doit contenir des `CREATE TABLE` et des `COPY` (le dump
   borg du 2026-10-04 ne contenait que des rôles, voir 05-R §6).
2. Démarrer `repetition_pg13`. Y charger le dump (piège 11). Toute erreur autre que les
   erreurs connues : **STOP**.
3. Contrôler la copie : nombre de lieux dans `public."Customers_client"` et de tables, comme
   l'inventaire de la prod (§4).
4. Remettre un mot de passe neuf sur le rôle, par la socket locale :
   `docker exec repetition_pg13 psql -U <rôle> -c "ALTER ROLE <rôle> PASSWORD '<neuf>'"`.
   Le hash reste en `md5` sur la 13 : le piège 1 reste simulé.
5. Lancer le tronc commun (§5.1), de `repetition_pg13` vers `repetition_pg17`. Chronométrer
   chaque étape.
6. Prouver qu'une sauvegarde faite **après** la bascule se restaure : lancer seulement la
   ligne `pg_dumpall | gzip` de `cron/saveDb.sh` (l.53) avec `PGHOST=repetition_pg17`, puis
   la restaurer dans un troisième Postgres 17 jetable. Ne pas lancer `saveDb.sh` lui-même : il
   vise `lespass_postgres`, appelle borg, et efface les fichiers de plus de 30 min.

**Critères de réussite :** toutes les étapes passent ; `diff` des empreintes vide ;
`manage.py check` sans erreur ; durée totale notée. Elle fixe la fenêtre de coupure.

**Comment la rejouer :**
```bash
scripts/montee_postgres_17/preparer_repetition.sh <dump de la prod .sql.gz>   # ~30 min
scripts/montee_postgres_17/montee.sh repetition                               # ~20 min
docker compose -f scripts/montee_postgres_17/repetition.yml down -v
rm -rf db-prod/
```

### 6.3 Résultat de la répétition A (2026-12-02 et 2026-12-03)

Dump de prod `tibillet.re-M0247-2026-12-02-18-30.sql.gz` : 555 lieux, 557 schémas, 71 557
tables, 4,4 Go. Chargé dans la 13 en 28 min, avec les seules erreurs connues (piège 11).
Machine locale : les trois conteneurs bridés sur 2 cœurs (disque NVMe).

**Premier essai : échec à l'étape 7**, piège 8 (`/dev/shm`). La 13 n'a pas bougé.
`montee.sh repetition retour-arriere` l'a remise en service en quelques secondes.

**Deuxième essai, avec `shm_size: 256mb` : tout vert.**

| Étape | Durée |
|---|---|
| 1-2. Contrôles, arrêt | 2 s |
| 3. `pg_dump -Fc` (407 Mo) | 59 s |
| 4. Empreinte avant | 3 min 34 s |
| 5-6. Échange, attente de la 17 | 4 s |
| 7. `pg_restore -j 2` | 10 min 14 s |
| 8. `vacuumdb --analyze-only` | 20 s |
| 9. Empreinte après, `diff`, `manage.py check` | 3 min 41 s |
| **Total** | **19 min 12 s** |

- **Empreintes identiques** : 108 181 lignes de chaque côté (tables, séquences, schémas).
- La 17 a bien les réglages de la prod : `max_connections=50`, `shared_buffers=256MB`,
  `work_mem=8MB`, `maintenance_work_mem=256MB`, `max_locks_per_transaction=4096`, et
  `password_encryption=scram-sha-256`.
- `manage.py check --database default` : aucune erreur. Django se connecte avec le mot de
  passe en scram (piège 1 réglé).
- **L'empreinte voit bien une modification** : une seconde ajoutée à une date de
  `public.django_migrations` sur la 17 fait sortir cette table, et elle seule, dans le `diff`.
  La ligne a été remise ensuite.
- **Une sauvegarde faite sur la 17 se restaure** : `pg_dumpall | gzip` (57 s, 108 Mo),
  rechargé dans un troisième Postgres 17 en 27 min, erreurs attendues seulement (rôle et base
  déjà créés). Le rôle y revient en `SCRAM-SHA-256`. Empreinte identique à la 17.

**La fenêtre de coupure en prod.** 19 min ici. Le serveur de prod a aussi 2 vCPU, mais son
disque est sans doute plus lent qu'un NVMe. Il faut ajouter l'arrêt et la relance de
l'application, et la vérification à la main. **Prévoir une heure de coupure.**

### 6.2 Répétition B — la pile de dev passe en 17, pour de bon

**Sert à :** jouer l'échange du service comme en prod, puis faire tourner toute la suite de
tests sur Postgres 17. La répétition A prouve que les données sont intactes. Elle ne prouve
pas que l'application se comporte bien.

1. **Accord du mainteneur et créneau** : d'autres agents utilisent `lespass_postgres`.
2. Le script complet (§5), avec les fonctions de la dev : volume `lespass_dev_db` → volume
   neuf `lespass_dev_db17`. L'ancien volume est gardé.
3. `diff` des empreintes vide.
4. Suite pytest complète, puis E2E (skill `tibillet-test`, sous `ulimit`).
5. Contrôle à la main : admin Unfold, caisse, paiement Stripe en test, WebSocket, PDF, une
   tâche Celery.

**Critères de réussite :** même nombre de tests verts qu'avant la bascule.

**Retour arrière en dev** : remettre l'image 13 et le volume `lespass_dev_db` dans
`docker-compose.yml`, `up -d --no-deps lespass_postgres`. Ce qui a été écrit en 17 est
perdu.

**Prévenir les autres développeurs** quand ce compose est poussé : en tirant le compose de
dev modifié, un `up -d` leur donne un volume neuf, donc une base vide. Ils doivent jouer la
même bascule sur leur poste, ou repartir d'une base neuve.

## 7. L'empreinte des données

Un script SQL en lecture seule, lancé avant et après. Il écrit une ligne par objet. On
compare les deux fichiers avec `diff`.

**Ce qu'elle compte**, dans chaque schéma, **sauf** `pg_catalog`, `information_schema`,
`pg_toast*` et `pg_temp*` (leurs objets changent entre 13 et 17 : le `diff` ne serait
jamais vide) :
- pour chaque table : le nombre de lignes, et une empreinte du contenu qui ne dépend pas de
  l'ordre des lignes :
  `md5(string_agg(md5(t::text), '' ORDER BY md5(t::text) COLLATE "C"))` ;
- pour chaque séquence : sa `last_value` (`pg_sequences`) ;
- pour chaque schéma : le nombre de tables, d'index, de contraintes, de déclencheurs et de
  fonctions ;
- pour chaque schéma : le nombre de lignes de `django_migrations`. C'est la preuve que l'état
  des migrations est le même.

**Comment la calculer :**
- fixer `SET TimeZone = 'UTC'` et `SET DateStyle = 'ISO, YMD'` en début de session. Sinon les
  dates écrites en texte changent d'un serveur à l'autre ;
- une requête par table (`\gexec`, en autocommit), pas une seule transaction sur 71 557
  tables ;
- trier la sortie dans la requête, avec `COLLATE "C"`. Pas avec `sort` du shell, qui dépend
  de la langue du poste.

L'empreinte ne sort que des noms de tables, des nombres et des hash : aucune donnée
personnelle.

## 8. La prod

### 8.1 Avant la nuit

- L'inventaire (§4) est fait et recopié ici. Chaque réglage voulu est prêt pour le compose.
- Les répétitions A et B sont vertes. La durée de A est connue.
- `database17/` est ajouté à `.gitignore` et `.dockerignore`, à côté de `database/`.
- Le créneau est choisi **sans aucun événement en cours** : pendant la coupure, les caisses
  ne peuvent pas encaisser. Stripe renvoie ses webhooks pendant 3 jours : aucun paiement en
  ligne n'est perdu.
- **Le compose de prod n'est pas modifié avant la nuit.** `docker-compose.prod.yml` est
  dans `FICHIERS_A_GERER_A_LA_MAIN` (`scripts/mise_a_jour_prod.sh:74-75`) : un compose
  modifié et poussé à l'avance bloquerait tout `make update` d'ici la nuit. Et un `up -d`
  accidentel démarrerait une 17 vide (piège 12). Le script modifie le compose sur le serveur
  pendant la nuit ; le commit suit.

### 8.2 La nuit

Le script complet (§5), avec les fonctions de la prod, sur le serveur. Son journal va dans
`logs/` (extension `.journal`, comme `make update`, pour échapper à logrotate).

### 8.3 Après

- Vérifier la première sauvegarde qui suit la réouverture, jusqu'à borg.
- Committer le compose de prod modifié.
- Garder `./database` (l'ancienne 13) et `/Backup/pg17/avant-pg17.dump` quelques semaines,
  puis les supprimer. **Décision du mainteneur.**
- `cron/saveDb.sh` ne change pas : client 17 et serveur 17.

### 8.4 La préprod

`docker-compose.pre-prod.yml` utilise un volume nommé, comme la dev. Elle bascule avec les
fonctions de la dev, avant ou après la prod. **Décision du mainteneur.**

## 9. Le retour arrière

- **Avant le point de non-retour** (§5.1, étape 10) : remettre `image: postgres:13-bookworm`
  et `./database` dans le compose, `up -d --no-deps lespass_postgres`, puis `rouvrir`. Rien
  n'est perdu : rien n'a été écrit dans la 17. Une image 13 sur un dossier 17, ou l'inverse,
  refuse de démarrer sans rien abîmer.
- **Après la réouverture** : les nouvelles écritures sont dans la 17 seulement. Revenir en
  arrière les ferait perdre. On corrige donc en avant. C'est pourquoi tout se vérifie
  **avant** la réouverture.

## 10. Décisions attendues du mainteneur

1. **Version et image** : `postgres:17-bookworm`. **Validé par le mainteneur le 2026-12-02.**
2. **Inventaire de la prod** (§4) : fait le 2026-12-02 (dump du jour et serveur).
3. **Répétition A** : faite et verte le 2026-12-03 (§6.3).
4. **Créneau de la répétition B** sur la pile de dev (autres agents).
5. **Fenêtre de la prod** : jour et heure sans événement, une fois la durée de A connue.
6. **Préprod** : avant ou après la prod (§8.4).
7. **Durée de conservation** de l'ancien `./database` et du dump de la bascule.

## 11. Ce que cette étude n'a pas vérifié

- La prod est inventoriée (§4) le 2026-12-02. Non lu : `postgresql.auto.conf` en direct (ses réglages
  apparaîtraient dans `pg_settings` avec cette origine : aucun) et la crontab de root.
- La durée sur le disque de la prod : la répétition A a tourné sur un disque NVMe (§6.3).
- Les fonctions `prod` et `dev` de `montee.sh` (verrou, crontab, nginx, supervisor, compose) :
  seules les modifications du compose ont été essayées, sur des copies. La répétition B
  jouera les fonctions `dev`. Les fonctions `prod` ne tourneront qu'en prod.
- L'application elle-même sur Postgres 17 (tests, caisse, paiements) : c'est la
  répétition B.
- Le comportement exact de `docker compose up -d` sur les services qui dépendent de
  `lespass_postgres` : d'où la consigne `--no-deps` partout.
- Les compose LaBoutik V1 (`postgres:11.5-alpine`) : hors de ce chantier.
