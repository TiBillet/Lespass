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

### Admin de configuration et connexion Mastodon / Configuration admin and Mastodon connection
**Quoi / What :** une page « Configuration » (singleton, en onglets Mastodon, Instagram, Rythme, Modèles de texte) et une liste « Comptes à mentionner », dans une section « Réseaux sociaux » du domaine « Réseau », visible seulement module allumé. Le lieu colle l'adresse de son instance Mastodon et un jeton : à l'enregistrement, Lespass vérifie le jeton auprès de l'instance, puis le chiffre et enregistre le nom du compte et la limite de caractères de l'instance. Un jeton refusé n'est jamais enregistré, le reste du formulaire l'est. Le jeton n'est jamais réaffiché. Nouveau client HTTP `reseaux_sociaux/mastodon.py` (vérifier un jeton, publier un statut avec ses images), délai de 15 s par appel. / A singleton configuration page and an accounts list, shown only with the module on. A pasted Mastodon token is checked, then encrypted; a refused token is never saved and the token is never displayed. New HTTP client for Mastodon.
**Pourquoi / Why :** connecter le compte Mastodon du lieu sans OAuth, sans jamais laisser un jeton en clair. / Connect the venue's Mastodon account without OAuth, never leaving a token in clear.
**Changer d'instance / Changing instance :** si l'adresse de l'instance change, l'ancien jeton et le nom du compte sont effacés d'abord, même si un nouveau jeton est collé puis refusé. Sans nouveau jeton, un avertissement le dit. Un jeton ne part jamais vers un autre serveur. Une instance sans `/api/v2/instance` (404 : Mastodon avant 4.0, certains Akkoma ou Pleroma) est acceptée avec la limite de 500 caractères. / A new URL always clears the old token first; a 404 on `/api/v2/instance` keeps the 500 limit.
**Migration :** Non.

| Fichier / File | Changement / Change |
|---|---|
| `reseaux_sociaux/mastodon.py` | Nouveau : `ErreurMastodon`, `verifier_le_jeton`, `publier_sur_mastodon` |
| `Administration/admin/reseaux_sociaux.py` | Nouveau : `ConfigurationReseauxSociauxAdmin` (champ `nouveau_jeton_mastodon`, `save_model` qui vérifie avant de chiffrer), `FicheReseauxSociauxAdmin` |
| `Administration/admin_tenant.py` | `reseaux_sociaux` ajouté à l'import à effet de bord |
| `Administration/admin/dashboard.py` | Section « Réseaux sociaux » de la sidebar ; descriptions et onglets de la page du module |
| `tests/pytest/test_reseaux_sociaux_mastodon.py` | Client Mastodon simulé, jeton refusé ou accepté, menu, pages de l'admin |

### Calcul des dates et programmation des annonces / Announcement dates and scheduling
**Quoi / What :** nouveau module `reseaux_sociaux/programmation.py`, logique pure, pas encore branché sur l'admin. `calculer_les_annonces` donne les cinq annonces d'un événement (post Instagram et post Mastodon à J-`jours_avant_le_post`, story Instagram la veille et le jour J, relance Mastodon le jour J), en heure locale du lieu, et seulement pour les réseaux connectés. Un post « avant » en retard part tout de suite ; une story ou une relance en retard n'est pas créée ; aucune annonce ne part à l'heure du début de l'événement ou après (événement du matin) ; un événement commencé n'a plus d'annonce. `verifier_avant_de_programmer` liste ce qui manque (préparation jamais ouverte, événement non publié ou archivé, aucun réseau connecté, texte vide, pas d'image avec Instagram) ; il ne crée jamais la préparation. `synchroniser_les_publications` applique la machine d'états du statut de communication : « Pas besoin » ou « Faite » supprime les annonces prévues ; « En attente » vérifie puis programme et passe à « Programmée » (ou à « Faite » s'il ne reste aucune annonce à créer) ; « Programmée » dépublié ou archivé revient à « En attente » ; « Programmée » dont la date change est reprogrammé, et si la reprogrammation est refusée, ses annonces prévues sont supprimées et il revient à « En attente ». Une annonce déjà publiée n'est jamais recréée. / New pure-logic module: computes the five announcements in local venue time, checks what is missing, and runs the communication status state machine. A published announcement is never created again.
**Pourquoi / Why :** préparer le branchement sur l'enregistrement de l'événement dans l'admin et la tâche de publication. / Groundwork for the admin hook and the publishing task.
**Migration :** Non.

| Fichier / File | Changement / Change |
|---|---|
| `reseaux_sociaux/programmation.py` | Nouveau : `calculer_les_annonces`, `verifier_avant_de_programmer`, `synchroniser_les_publications` |
| `tests/pytest/test_reseaux_sociaux_programmation.py` | Dates, réseaux connectés, retards, changement d'heure, erreurs, machine d'états |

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

### Test 5 — connexion Mastodon
1. Allumer le module « Réseaux sociaux ». Dans la sidebar, domaine « Réseau », ouvrir « Réseaux sociaux », puis « Configuration ».
2. Onglet « Mastodon » : saisir l'adresse de l'instance et un jeton FAUX. Enregistrer.
3. Attendu : message d'erreur « Le jeton Mastodon n'est pas enregistré… ». Le nom du compte reste vide. Le champ du jeton est vide au rechargement.
4. Créer une application dans l'instance (Préférences → Développement → Nouvelle application, portées `read:accounts`, `write:statuses`, `write:media`), coller le vrai jeton. Enregistrer.
5. Attendu : « Compte Mastodon connecté : @nom@instance. ». Le nom du compte et la limite de caractères s'affichent en lecture seule. Le jeton n'apparaît pas dans la page (ni dans le code source).
6. Changer l'adresse de l'instance sans coller de jeton, enregistrer : avertissement « L'adresse de l'instance a changé… », le nom du compte disparaît.

### Test 6 — comptes à mentionner
1. « Réseaux sociaux » → « Comptes à mentionner » : ajouter une fiche (nom, compte Instagram sans « @ », compte Mastodon `nom@instance`).
2. La recherche de la liste trouve la fiche par son nom ou par un de ses comptes.

### Verifs DB de la connexion
- `docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_mastodon.py -q"`
- Dans le shell du lieu : `ConfigurationReseauxSociaux.get_solo().mastodon_jeton` commence par `gAAAA` (chiffré), jamais par le jeton collé.

### Test 7 — calcul et programmation des annonces
Pas encore de test à la main : le module n'est pas branché sur l'admin (il le sera avec l'onglet « Réseaux sociaux » de la fiche d'événement).
- `docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_programmation.py -q"`
- Dans le shell du lieu, pour un événement en « Com' en attente » avec ses textes : `synchroniser_les_publications(event, la_date_a_change=False)` renvoie `[]`, crée les `Publication` « prévues » et passe le statut à « P ».
