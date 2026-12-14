# Chantier 03 — Passer psycopg en version binaire (pilote compilé)

> **Statut** : étude et première mesure du 2026-12-13. Rien n'est changé dans
> `pyproject.toml` ni dans l'image. Prochaine étape : la mesure au banc de charge (§5).
> Décisions attendues du mainteneur : §8.
>
> **But** : Lespass lit et écrit en base avec le pilote psycopg **compilé**, et non plus
> avec sa version en Python pur. Aucune ligne de code ne change.

## 1. Pourquoi

Aujourd'hui, psycopg tourne en **Python pur** :

```
>>> import psycopg; psycopg.pq.__impl__
'python'
```

En Python pur, chaque appel à la libpq passe par `ctypes`, et chaque valeur lue en base
(un uuid, un texte, un nombre) est décodée par du code Python. Plus une requête rend de
lignes, plus ce décodage pèse.

Constat du 2026-12-13, sur le tableau de bord de l'admin à volume de festival (§4) : la
moitié du temps de calcul est passée à décoder les lignes rendues par Postgres, pas dans
Postgres. Le profil montre `psycopg/_py_transformer.py` et `pq_ctypes.py` en tête.

## 2. Ce que ça change

psycopg 3 existe en trois versions. Au démarrage, il prend la meilleure installée :

| Version | Paquet | Ce que c'est |
|---|---|---|
| `binary` | `psycopg-binary` | Code compilé, livré prêt à l'emploi. **Embarque sa propre libpq.** |
| `c` | `psycopg-c` | Le même code compilé, mais compilé sur la machine (outils de compilation nécessaires). |
| `python` | rien de plus | Python pur, sur la libpq du système. **C'est la version actuelle.** |

Avec `psycopg[binary]` :

- **Aucun code ne change.** L'API de psycopg est la même ; Django ne voit pas la
  différence.
- **Tout ce qui touche la base va plus vite** : Gunicorn, Daphne, Celery, les commandes
  `manage.py`. Le gain grandit avec le nombre de lignes lues : listes de l'admin,
  rapports, clôtures, exports, tableau de bord. Une petite requête gagne peu : son temps
  est surtout passé dans Postgres et sur le réseau.
- **La libpq change.** Le pilote binaire utilise la sienne (18.6 pour psycopg-binary
  3.3.9), plus celle du système (17.11 dans l'image actuelle, paquet
  `postgresql-client`). Elle ne compte que pour la connexion : SSL, `sslmode`, fichiers
  de service. Lespass se connecte à Postgres par le réseau docker, sans SSL.
- **L'ancien Fedow n'est pas concerné** : c'est un autre projet, avec sa propre base.

## 3. Points d'attention

- **Même version exactement** : `psycopg-binary` doit avoir la même version que
  `psycopg` (3.3.9 aujourd'hui). Poetry s'en charge si on déclare l'extra :
  `psycopg = {version = "^3", extras = ["binary"]}`. Le `poetry.lock` épingle les deux.
- **Plateformes** : des roues existent pour Linux x86_64 et aarch64, Python 3.11. Les
  serveurs de prod sont en x86_64.
- **Image** : quelques mégaoctets de plus (la libpq et OpenSSL embarqués).
- **Retour arrière sans reconstruire l'image** : la variable d'environnement
  `PSYCOPG_IMPL=python` force la version Python pur, même si le binaire est installé.
  Un redémarrage de Gunicorn, Daphne et Celery suffit.
- **Poetry depuis le conteneur seulement** : `poetry lock` lancé sur l'hôte détruit le
  `.venv` partagé (voir la mémoire « Poetry TOUJOURS dans le conteneur »).

## 4. Première mesure : le tableau de bord à volume de festival (2026-12-13)

**Script** : `benchmark/scripts/banc_tableau_de_bord.py`. Il copie de vraies ventes du
lieu `lespass` dans une transaction (60 ventes par minute pendant 8 heures, sur chacune
des trois journées du tableau de bord : 86 400 ventes, 88 000 articles, 78 000
règlements), mesure le calcul du tableau de bord trois fois, puis **annule la
transaction**.

**Méthode** : un conteneur jetable de l'image `lespass-lespass_django`, qui monte le
worktree. Le binaire est installé **hors du venv**, dans le `/tmp` du conteneur :

```bash
docker exec <conteneur> <venv>/bin/pip install --target /tmp/psycopg_binaire psycopg-binary==3.3.9

# A — Python pur (l'actuel)
docker exec -i <conteneur> bash -c 'cd /DjangoFiles && <venv>/bin/python manage.py shell' \
    < benchmark/scripts/banc_tableau_de_bord.py

# B — binaire : le même script, avec le binaire sur le chemin d'import
docker exec -i -e PYTHONPATH=/tmp/psycopg_binaire <conteneur> bash -c '...même commande...' \
    < benchmark/scripts/banc_tableau_de_bord.py
```

Le script affiche le pilote utilisé en tête (`pilote : python` ou `pilote : binary`).

**Résultats** (machine du mainteneur, Postgres 13, sans limite de CPU) :

| | Pilote Python (actuel) | Pilote binaire |
|---|---|---|
| Tableau de bord, base de dev (1 000 ventes) | 71 à 84 ms | 73 à 89 ms |
| Tableau de bord, festival (86 400 ventes) | **3,4 à 3,9 s** | **2,1 à 2,6 s** |
| — dont SQL (dans Postgres) | 1,0 à 1,1 s | 1,0 à 1,2 s |
| — dont Python (décodage, calcul) | 2,4 à 2,8 s | 1,1 à 1,4 s |
| Insertion des 86 400 ventes (`bulk_create`) | 141 s | 127 s |

**Lecture** :
- Le temps SQL ne bouge pas : c'est Postgres qui travaille, le pilote n'y est pour rien.
- Le temps Python est **divisé par deux**. Le tableau de bord passe de 3,7 s à 2,3 s
  (environ −37 %).
- Sur une petite base, aucune différence visible : le décodage n'y pèse rien.
- L'écriture gagne environ 10 %.

**Ce que cette mesure ne dit pas** : un seul écran, un seul utilisateur, sans limite de
CPU. Elle ne dit rien du gain sous charge (plusieurs workers qui se partagent 2 vCPU),
ni du gain sur les parcours de caisse. C'est le rôle du §5.

## 5. Mesure au banc de charge

Le banc (`benchmark/`) prend l'image de Django dans la variable `BANC_IMAGE_LESPASS`.
On compare donc deux images sans toucher au dépôt :

1. Construire une image dérivée, avec le binaire **dans** le venv de l'image :
   ```dockerfile
   FROM lespass-lespass_django
   RUN /home/tibillet/.cache/pypoetry/virtualenvs/lespass-LcPHtxiF-py3.11/bin/pip install psycopg-binary==3.3.9
   ```
   `docker build -t lespass-psycopg-binaire -f <ce fichier> .`
2. `make turbo-off` (sudo, par le mainteneur).
3. `make bench ARGS="--admins 3"` : la référence, image actuelle, avec le scénario
   S9 (gestionnaires dans l'admin).
4. `BANC_IMAGE_LESPASS=lespass-psycopg-binaire make bench ARGS="--admins 3"` : même
   instantané, même gabarit, seul le pilote change.
5. `make turbo-on`.

Les deux comptes rendus se comparent dans `benchmark/comptes-rendus/index.html`.

**Limite connue** : le chantier CHARGE est en pause parce que l'ancien Fedow sature
avant Lespass. Sur les parcours de caisse, le gain du pilote peut être caché par Fedow.
À lire en priorité : **le temps CPU du conteneur Django** et les parcours qui ne passent
pas par Fedow : pages publiques (S6) et surtout **S9 admin** (tableau de bord, rapport
temps réel, liste des ventes ; `benchmark/locust/locustfile.py`,
`GestionnaireDansL_admin`, coupé par défaut, activé par `--admins N`, un gestionnaire
par festival au plus). Les lignes S9 n'ont pas de seuil : elles se comparent d'une
relance à l'autre.

**Ce que S9 mesure, et ce qu'il ne mesure pas** : `make bench` recharge l'instantané
depuis zéro. Les festivals n'ont donc que les ventes faites pendant la mesure (environ
2 000 sur 10 lieux à l'échelle moyenne, 10 minutes, toutes dans « Service en cours »).
À ce volume, le §4 ne voit aucune différence de décodage. S9 mesure surtout la
**concurrence pour le CPU** : des pages d'admin lourdes qui prennent un worker pendant
que les caisses vendent. Pour mesurer le décodage à volume de festival au banc de
charge, il faudrait des ventes dans l'instantané (les trois journées) : pas encore fait.
Pour le décodage seul, le §4 suffit.

## 6. L'ordre avec la montée de Postgres (chantier 01)

Une seule chose change à la fois, sinon on ne sait pas qui a donné le gain :

1. **Postgres 13** : mesurer A (pilote Python) puis B (pilote binaire). C'est le §5.
2. **Après la montée en 17** : refaire le même couple. Les plans d'exécution changent
   d'une version à l'autre. Le JIT de Postgres reste allumé par défaut en 17 ; on a vu
   sur le tableau de bord qu'un coût mal estimé le déclenchait et coûtait 0,5 s par
   requête (corrigé dans la requête, voir
   `CHANGELOG/2026-12-13-tableau-de-bord-chiffres-et-page-modules.md`).

Le passage au pilote binaire ne dépend pas de la version du serveur : il peut se faire
avant, après ou sans le chantier 01.

## 7. La mise en œuvre, si les mesures sont bonnes

1. Dans le conteneur : `pyproject.toml` → `psycopg = {version = "^3", extras = ["binary"]}`,
   puis `poetry lock` (jamais sur l'hôte).
2. Reconstruire l'image.
3. Vérifier au démarrage : `python -c "import psycopg; print(psycopg.pq.__impl__)"` doit
   afficher `binary`.
4. Suite pytest complète et E2E.
5. Prod : déployer, puis `supervisorctl restart gunicorn daphne celery`. Retour arrière
   immédiat possible par `PSYCOPG_IMPL=python` et le même redémarrage.

## 8. Décisions attendues du mainteneur

- Lancer la mesure au banc de charge (§5) avant de décider, ou décider sur la première
  mesure (§4) ?
- Le seuil p95 des lignes S9 (aucun aujourd'hui : elles ne comptent pas dans le verdict).
- Passer au pilote binaire avant ou après la montée en Postgres 17 (§6) ?

## 9. Ce qui est vérifié, ce qui ne l'est pas

**Vérifié le 2026-12-13** (relecture par un agent, pilote Python puis binaire, libpq
17.11 puis 18.6, serveur Postgres 13.23 de dev) :
- mêmes valeurs, octet pour octet, pour tous les types lus par Lespass : entiers,
  numeric et Decimal (échelle gardée, NaN), float, booléens, NULL, timestamptz, date,
  heure, interval, uuid, json et jsonb, tableaux, bytea, textes accentués et emoji ;
- même empreinte de toutes les colonnes de `LigneArticle`, `Vente`, `Reglement`,
  `Event`, `Membership`, `Product`, `ClotureCaisse` ; mêmes agrégats (`Sum`, `Avg`,
  `F()*F()` sur `qty` et `vat`, `TruncDay`) ; curseur serveur (`.iterator()`) ;
- même empreinte sha256 de `RapportDesVentes.toutes_les_sections()` sur tout
  l'historique du lieu `lespass` ;
- `search_path` identique (`lespass, public`) ;
- aucun code de Lespass ne dépend de l'implémentation : pas d'adapter, de dumper, de
  loader, de COPY, de LISTEN/NOTIFY ; `DATABASES` sans OPTIONS, ni pool, ni
  CONN_MAX_AGE ;
- mêmes résultats de tests avec les deux pilotes : tableau de bord, rapport unique,
  clôture unique, rapport temps réel (203 tests).

**Pas vérifié :**

- Le gain sous charge, avec la limite de CPU de la prod (2 vCPU).
- La suite de tests complète avec le pilote binaire.
- L'image arm64 : aucun serveur arm64 connu aujourd'hui.
