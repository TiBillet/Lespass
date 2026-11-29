# Mobilizon : copie des événements sur le groupe du lieu / Mobilizon: event copies on the venue's group

**Date :** 2026-11-29
**Migration :** Oui : `reseaux_sociaux 0003_mobilizon`. Commande : `docker exec lespass_django poetry run python manage.py migrate_schemas`
**Spec :** `TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/CHANTIER-06-mobilizon.md` · **Plan :** `PLAN-06-mobilizon.md`

## Résumé / Summary
**Quoi / What :** un lieu connecte son compte Mobilizon (instance de son choix) depuis l'onglet « Mobilizon » de la configuration des réseaux sociaux. Chaque événement publié et à venir a alors sa copie sur le groupe Mobilizon du lieu : mise à jour à chaque enregistrement, annulée (`CANCELLED`) si l'événement est dépublié, archivé ou supprimé avant son début, plus rien une fois l'événement commencé. La participation renvoie vers la billetterie Lespass. Un lieu sans groupe peut le créer depuis Lespass. / Venues connect their Mobilizon account; every published upcoming event gets a copy on the venue's group, kept up to date, cancelled if it disappears before it starts.
**Pourquoi / Why :** le pont entre les lieux TiBillet et les groupes Mobilizon, souhaité par l'équipe Kaihuri. Un événement public d'un groupe part dans le fédivers. / The bridge between TiBillet venues and Mobilizon groups, wished by the Kaihuri team.

## Ce qui change / What changes
- **Connexion OAuth par redirection.** Lespass enregistre son app sur l'instance (`POST /apps`, sans connexion), envoie la personne sur `/oauth/authorize` avec un `state` signé (sel propre à Mobilizon), puis le retour (`/reseaux-sociaux/mobilizon/retour/`, sur le domaine principal du lieu) enregistre les jetons chiffrés et lit les groupes. Portées : `write:event:create write:event:update write:media:upload read:user:memberships write:group:create`. Seuls les groupes où la personne est créatrice, administratrice ou modératrice sont proposés (un simple membre ne peut pas publier pour le groupe).
- **Jeton :** 8 h ; le jeton de renouvellement change à chaque usage. Un seul point de renouvellement, sous verrou en base (`jeton_mobilizon_valide`). Renouvellement quotidien à 4 h 15 UTC ; un refus est signalé dans le récap du matin.
- **La copie** est une `Publication` (réseau `mobilizon`, format `evenement`) : elle apparaît dans la liste des publications, l'onglet de l'événement, le récap et l'alerte e-mail en cas d'échec. Elle est liée à l'événement par son uuid, et sur Mobilizon par la métadonnée `tibillet:event_uuid` (une copie déjà présente est reprise, pas recréée).
- **Elle suit la visibilité de l'événement, pas le statut de com'.** La programmation des annonces Instagram/Mastodon ne la touche pas, et un échec Mobilizon ne change pas le statut de com'.
- **Événements jamais copiés :** privés (« non fédérables »), sous-événements, externes.
- **Créer le groupe depuis Lespass :** si la personne n'a aucun groupe où publier, l'onglet propose « Créer le groupe <nom du lieu> » (nom, identifiant tiré du nom, description courte, adresse). Le compte et le profil Mobilizon restent créés par la personne.
- **Admin de la configuration :** elle n'enregistre plus que ses propres champs (`save(update_fields=…)`), comme les écritures Instagram : un `save()` complet réécrivait un jeton déjà tourné.

## Correctifs vus en écrivant le tuto / Fixes found while writing the tutorial
- **Adresse sur Mobilizon :** sans rue, Mobilizon affiche « ville, région, pays » et écrit « undefined » pour une région absente. Le nom de l'adresse sert maintenant de rue quand la rue est vide, et la région n'est envoyée que si elle est connue (`adresse_pour_mobilizon`, utilisée par la copie et par la création du groupe). / Empty street takes the address name; region sent only when known.
- **Onglet de la configuration :** Unfold rouvre toujours le premier onglet. Un petit script (`onglet_actif_configuration.html`, `change_form_after_template`) garde l'onglet ouvert dans `sessionStorage` et le rouvre après « Enregistrer », un retour de connexion ou « Créer le groupe », sauf si un onglet affiche une erreur. / The open tab is kept across reloads.
- **Avertissements :** « la connexion précédente est effacée » (Mobilizon) et « l'ancien jeton Mastodon est effacé » ne s'affichent plus au premier enregistrement de l'adresse, quand il n'y avait rien à effacer. / No false warning on the first instance URL.
- **Carte du module :** elle cite Mobilizon. / The module card mentions Mobilizon.

## Contraintes de Mobilizon vérifiées (instance 5.3.0) / Verified Mobilizon constraints
- Une erreur GraphQL arrive en HTTP 200 avec `errors`.
- `MediaInput` attend `media_uuid` (pas `mediaId` comme le dit la doc).
- `updateEvent` sans `tags` efface les tags : le contenu complet part à chaque modification ; la `metadata` renvoyée est remplacée, pas doublée.
- Un tag doit faire 2 à 40 caractères, sinon toute la modification est refusée : les autres sont écartés.
- `createGroup` avec `summary: null` répond HTTP 500 : on envoie `""`.

| Fichier / File | Changement / Change |
|---|---|
| `reseaux_sociaux/models.py`, `migrations/0003_mobilizon.py` | Champs Mobilizon de la configuration, réseau `mobilizon` et format `evenement`, champs `image_envoyee`, `mise_a_jour_le`, `annulee_sur_le_reseau` |
| `reseaux_sociaux/mobilizon.py` | Nouveau : client GraphQL pur |
| `reseaux_sociaux/copie_mobilizon.py` | Nouveau : jeton sous verrou, règle de copie, contenu, création, synchronisation, création du groupe |
| `reseaux_sociaux/signals.py`, `apps.py` | Nouveau : `post_save` et `pre_delete` sur `Event` |
| `reseaux_sociaux/tasks.py`, `TiBillet/celery.py` | Tâches de synchronisation et d'annulation, renouvellement quotidien |
| `reseaux_sociaux/publication.py`, `programmation.py` | Branche Mobilizon, les annonces ne touchent plus la copie |
| `reseaux_sociaux/views.py`, `TiBillet/urls_tenants.py` | Retour OAuth Mobilizon |
| `Administration/admin/reseaux_sociaux.py`, `templates/admin/reseaux_sociaux/formulaire_creer_groupe_mobilizon.html` | Onglet « Mobilizon », boutons, affichages |
| `Administration/recap_quotidien.py` | Renouvellement Mobilizon raté |
| `TiBillet/settings.py`, `env_example` | `MOBILIZON_ADRESSE_INTERNE_EN_DEV` (dev), noms masqués dans Sentry |

## Mise en route / Setup
1. `migrate_schemas`, puis redémarrer Django et `lespass_celery` (worker et beat : nouvelles tâches).
2. En dev seulement : `MOBILIZON_ADRESSE_INTERNE_EN_DEV=https://mobilizon.tibillet.localhost=http://mobilizon:4000` dans le `.env`, puis recréer `lespass_django` et `lespass_celery` ; après la recréation, redémarrer `lespass_nginx` (il garde l'ancienne IP) et relancer `rsp` dans le conteneur.
3. Instance Mobilizon locale : `/home/jonas/TiBillet/dev/mobilizon-docker` (`docker compose up -d`), `https://mobilizon.tibillet.localhost`.
4. Lancer `makemessages` : nouvelles chaînes à traduire.

## Comment tester / How to test
1. Configuration des réseaux sociaux → onglet « Mobilizon » : adresse de l'instance, enregistrer, « Connecter Mobilizon », se connecter sur l'instance, autoriser. Attendu : « connecté », groupe proposé ou choisi d'office.
2. Publier un événement futur avec image et adresse. Dans les 10 minutes : l'événement est sur le groupe, avec image, adresse, lien de participation vers Lespass.
3. Le renommer : la même copie est renommée. L'archiver : « Annulé » sur Mobilizon. Archiver un événement passé : rien.
4. Sans groupe : « Créer le groupe » crée le groupe du lieu et copie les événements à venir.
- `docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest -q tests/pytest/test_reseaux_sociaux_*.py tests/pytest/test_recap_quotidien.py"`

**Essai de bout en bout fait le 2026-11-29** contre l'instance locale 5.3.0 : connexion (vraie route et vrai retour OAuth), copie créée (groupe, participation externe, métadonnée, adresse), renommage par le vrai worker Celery, annulation à l'archivage.
