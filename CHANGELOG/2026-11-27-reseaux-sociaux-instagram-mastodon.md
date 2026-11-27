# Réseaux sociaux : l'app et ses modèles / Social networks: the app and its models

**Date :** 2026-11-27
**Migration :** Oui : `BaseBillet 0241_configuration_module_reseaux_sociaux`, `BaseBillet 0242_event_statut_communication` et `reseaux_sociaux 0001_initial`. Commande : `docker exec lespass_django poetry run python manage.py migrate_schemas`

## Résumé / Summary
**Quoi / What :** nouvelle app de tenant `reseaux_sociaux` avec ses modèles (configuration des comptes Mastodon et Instagram, fiches de comptes à mentionner, préparation de communication, publications) et le drapeau de module `Configuration.module_reseaux_sociaux`, éteint par défaut. / New tenant app `reseaux_sociaux` with its models and the module flag, off by default.
**Pourquoi / Why :** poser la base de l'annonce automatique des événements sur Instagram et Mastodon. Les jetons sont chiffrés avec Fernet. / Lay the base for automatic event announcements. Tokens are Fernet-encrypted.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `reseaux_sociaux/` | Nouvelle app : `apps.py`, `models.py`, migration `0001_initial` |
| `TiBillet/settings.py` | `reseaux_sociaux` ajoutée à `TENANT_APPS` |
| `BaseBillet/models.py` | Champ `Configuration.module_reseaux_sociaux` |
| `Administration/admin/dashboard.py` | Entrée `module_reseaux_sociaux` dans `MODULE_FIELDS` (domaine « Réseau ») |
| `tests/pytest/test_reseaux_sociaux_modeles.py` | Tests des modèles et du drapeau |

### Le statut de communication remplace « Comm' envoyée » / The communication status replaces "communication sent"
**Quoi / What :** la case `Event.communication_envoyee` devient `Event.statut_communication`, un choix parmi « Pas besoin de com' » (N, par défaut), « Com' en attente » (A), « Programmée » (P) et « Faite » (F). Le statut reste dans le bloc « Interne (non publié) » de la fiche et reste éditable dans la liste des événements. Sans le module « Réseaux sociaux », l'admin ne propose que « Pas besoin » et « Faite », sauf si un événement du lieu est déjà « en attente » ou « programmée » : les quatre choix restent alors proposés, pour ne pas effacer ce statut. Un événement dupliqué repart à « Pas besoin de com' ». / The checkbox becomes a four-value status. Without the module, only "No need" and "Done" are offered, unless an event is already pending or scheduled. A duplicated event starts again at "No need".
**Pourquoi / Why :** suivre la com' d'un événement jusqu'à sa programmation automatique sur les réseaux. / Track an event's communication up to its automatic scheduling.
**Migration :** `BaseBillet 0242_event_statut_communication` ajoute le statut, passe les événements cochés à « Faite » (les autres restent « Pas besoin »), puis supprime l'ancienne case. Aucun événement existant ne devient « Programmée ».

| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py` | `Event.statut_communication`, constantes `COMMUNICATION_*` et `CHOIX_DU_STATUT_DE_COMMUNICATION` ; suppression de `communication_envoyee` |
| `BaseBillet/migrations/0242_event_statut_communication.py` | AddField, conversion `True` → « F », RemoveField |
| `Administration/admin_tenant.py` | `EventAdmin` : statut dans le bloc « Interne », `list_display`, `list_editable` ; `formfield_for_choice_field` (choix restreints sans le module) ; `_duplicate_event` remet le statut à « N » |
| `tests/pytest/test_reseaux_sociaux_statut.py` | Défaut, choix avec et sans le module (et statut programmé existant), duplication |
| `tests/pytest/test_event_champs_internes.py` | Nom du champ interne mis à jour |

---

## Comment tester (à la main) / Manual test
### Test 1 — le module est éteint par défaut
1. Ouvrir le tableau de bord des modules de l'admin.
2. Vérifier que la carte « Réseaux sociaux » existe dans le domaine « Réseau », éteinte, marquée bêta.

### Verifs DB
- `docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_modeles.py -q"`

### Test 2 — le statut de communication sans le module
1. Module « Réseaux sociaux » éteint. Ouvrir la liste des événements de l'admin.
2. La colonne « Statut de la com' » est un menu : seulement « Pas besoin de com' » et « Faite ».
3. Passer un événement à « Faite », enregistrer la liste : la valeur reste.
4. Ouvrir la fiche : le statut est dans le bloc « Interne (non publié) », avec les deux mêmes choix.

### Test 3 — le statut de communication avec le module
1. Allumer le module « Réseaux sociaux ».
2. Le menu du statut propose quatre choix : « Pas besoin de com' », « Com' en attente », « Programmée », « Faite ».

### Test 4 — duplication
1. Mettre un événement à « Faite » (ou « Programmée » avec le module).
2. Le dupliquer (action « dupliquer » d'un jour, d'une semaine…).
3. Le doublon est à « Pas besoin de com' ».

### Verifs DB du statut
- Après la migration, sur un lieu : `Event.objects.values("statut_communication").annotate(n=Count("pk"))` ne contient que « N » et « F ».
- `docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_statut.py tests/pytest/test_event_champs_internes.py -q"`
