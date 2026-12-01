# Celery sous supervisor en dev, comme en production / Celery under supervisor in dev, like production

**Date :** 2026-12-01
**Migration :** Non

## Resume / Summary
**Quoi / What :** le conteneur `lespass_celery` disparait du `docker-compose.yml` de dev.
Celery (worker + beat) tourne dans `lespass_django`, sous supervisor, avec le meme fichier
que la production (`supervisor/conf.d/celery.conf`). Le serveur web de dev reste `runserver`,
lance a la main.
- `rsc` : relance Celery.
- `rsp` : relance Celery une fois, puis lance `runserver`.
/ The separate dev Celery container is gone: Celery runs under supervisor in lespass_django,
with the production program file. `rsc` restarts Celery; `rsp` restarts it then runs runserver.

**Pourquoi / Why :** la production n'a plus de conteneur Celery separe depuis longtemps. Le
dev teste maintenant la meme configuration, et un seul geste (`rsp`) recharge le code des
taches, qu'on oubliait de redemarrer.
/ Same configuration as production; one command reloads the tasks' code.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `supervisor/supervisord_dev.conf` | nouveau : supervisord de dev, qui n'inclut que `conf.d/celery.conf` |
| `start_dev.sh` | lance ce supervisord, et recopie `logs/celery.logs` dans `docker logs lespass_django` |
| `bashrc` | alias `rsc` ; `rsp` relance Celery avant `runserver` |
| `docker-compose.yml` | service `lespass_celery` retire |
| `flush.sh` | reconnait le supervisord de dev : arrete Celery pendant le flush, le relance a la fin, PUIS lance `runserver` (avant, il ne connaissait que celui de prod, et ne lancait jamais `runserver` s'il trouvait supervisor) |
| `README.md`, `README.en.md`, `GUIDELINES.md`, `tests/README.md`, `tests/PIEGES.md` | consignes a jour (`rsc`, `supervisorctl`, `logs/celery.logs`) |
| `tests/e2e/*.py` (4 fichiers), `reseaux_sociaux/tasks.py` | messages et docstring : plus de `lespass_celery` |

### A faire une fois / One-time action
1. `docker compose build lespass_django` (l'alias `rsc` est dans l'image : `bashrc` y est copie).
2. Supprimer l'ancien conteneur : `docker rm -f lespass_celery`. **Ne pas utiliser
   `--remove-orphans`** : le projet compose `lespass` contient aussi les conteneurs `laboutik_*`,
   qu'il supprimerait.
3. `docker compose up -d`, puis `rsp` dans le pane du serveur.

---

## Comment tester (a la main) / Manual test
1. `docker exec lespass_django supervisorctl -c /DjangoFiles/supervisor/supervisord_dev.conf status`
   -> `celery RUNNING`.
2. Dans le conteneur : `rsc` -> `celery: stopped`, `celery: started`.
3. `docker logs lespass_django` montre les lignes `[celery] ... beat: Starting...`.
4. Un parcours qui passe par une tache (`.delay()`, par exemple un mail) aboutit.
5. `./flush.sh` dans le conteneur : « celery: started » a la fin, puis le `runserver`.
