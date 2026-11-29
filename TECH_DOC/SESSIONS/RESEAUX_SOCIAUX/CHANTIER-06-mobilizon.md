# CHANTIER 06 — Mobilizon

**Statut :** validée et codée le 2026-11-29 (relecture Fable intégrée, API vérifiée sur une instance locale 5.3.0, essai de bout en bout passé).
**Date :** 2026-11-29
**Dépend de :** chantiers 02 (socle) et 03 (connexion OAuth, comme modèle).
**Hub :** [INDEX.md](INDEX.md) · **Spec mère :** [SPEC.md](SPEC.md)

---

## 1. Objectif

Un lieu qui a un groupe sur une instance **Mobilizon** y retrouve ses événements, sans rien
ressaisir. Mobilizon est un agenda du fédivers : un événement public d'un groupe part dans le
fédivers, et un compte Mastodon qui suit le groupe le voit.

Mobilizon n'est **pas** un réseau à annonces comme Instagram ou Mastodon. On n'y publie pas des
posts à J-7 et le jour J : on y tient une **copie de l'événement**, à jour.

## 2. Décisions prises avec le mainteneur

1. **Une copie de l'événement, tenue à jour.** Créée une fois, puis modifiée à chaque
   enregistrement de l'événement Lespass.
2. **Annuler, jamais supprimer.** Un événement Lespass dépublié, archivé ou supprimé **avant son
   début** passe à
   « Annulé » sur Mobilizon (`status: CANCELLED`). Les personnes qui l'avaient vu en sont
   prévenues par Mobilizon.
3. **Connexion OAuth par redirection,** avec un bouton « Connecter Mobilizon », comme pour
   Instagram. Pas de mot de passe stocké.
4. **La participation renvoie vers la billetterie Lespass :** `joinOptions: EXTERNAL` et
   `externalParticipationUrl` = l'adresse publique de l'événement Lespass.
5. **Une instance par lieu,** au choix du lieu, comme Mastodon (multi-instance).
6. **La copie suit la visibilité de l'événement, pas le statut de com'** (décision du
   2026-11-29, option A). Elle est créée dès qu'un événement copiable est publié et que
   Mobilizon est connecté. Le statut de com' et la programmation des annonces ne la touchent
   pas, et un échec Mobilizon ne touche pas le statut de com'. La copie n'est que la page de
   l'événement, déjà publique sur Lespass : elle part sans relecture des textes.
7. **La copie est liée à l'événement TiBillet par son uuid,** jamais par son nom : côté Lespass
   par la `Publication` (clé étrangère `event`), côté Mobilizon par une métadonnée
   `tibillet:event_uuid`.
8. **Rien n'est envoyé une fois l'événement commencé** (ni mise à jour, ni annulation). Archiver
   un événement passé ne doit pas annoncer « Annulé » à ses abonnés.

## 3. Non-objectifs

- Importer dans Lespass les événements créés sur Mobilizon.
- Les inscriptions ou participations gérées par Mobilizon (elles passent par Lespass).
- Les commentaires, les discussions et les ressources des groupes Mobilizon.
- Créer le compte ou le profil Mobilizon depuis Lespass : la personne les crée sur son instance
  (le groupe, lui, peut être créé depuis Lespass : §5.2 bis).

## 4. L'API de Mobilizon (vérifiée)

Sources : la doc GraphQL (`docs.mobilizon.org`, « Interoperability »), le schéma
`schema.graphql` du dépôt `framagit.org/kaihuri/mobilizon`, l'exemple Python de l'équipe
(snippet 6640), l'instance de test `tests.keskonfai.fr` (version **5.3.0** au 2026-11-29), et
**des essais réels sur une instance locale 5.3.0** (§8), avec `requests`. Ce qui a été vérifié
par ces essais est marqué **[essayé]**.

**Ce que les essais ont corrigé dans la doc :**
- `MediaInput` attend `media_uuid` (l'`uuid` renvoyé par `uploadMedia`), pas `mediaId`. [essayé]
- `uploadMedia` renvoie `uuid` et `url` ; le type `Media` n'a pas d'`id`. [essayé]
- Un tag doit faire 2 à 40 caractères, sinon TOUTE la mutation est refusée ; une `metadata`
  renvoyée à chaque `updateEvent` est remplacée, pas doublée ; `createGroup` avec `summary: null`
  répond HTTP 500 (envoyer `""`). [essayé]
- Une erreur GraphQL (refus, droit manquant, argument inconnu) arrive en **HTTP 200**, avec un
  champ `errors` et `data` à `null` pour le champ concerné. Le client doit donc traiter
  « `errors` présent » comme un échec, pas seulement un code HTTP. [essayé]
- La connexion par mot de passe (`login`) est limitée en fréquence (« Too many requests »), et
  son jeton ne dure que 15 minutes. Raison de plus pour l'OAuth. [essayé]

**Le point d'entrée :** GraphQL sur `https://<instance>/api`. L'API peut changer d'une version de
Mobilizon à l'autre : on vise la 5.x.

**L'OAuth :**
- Enregistrer une app : `POST https://<instance>/apps`, formulaire `name`, `redirect_uri`,
  `website`, `scope` (séparé par des espaces). La réponse donne `client_id` et `client_secret`.
  **Aucune connexion n'est demandée.** [essayé]
- Autoriser : envoyer la personne sur `GET /oauth/authorize` avec `client_id`, `redirect_uri`,
  `scope`, `state` (et `response_type=code`). Mobilizon renvoie vers `redirect_uri` avec `code`.
  (La page appelle la mutation `authorizeApplication(clientId, redirectUri, scope, state)
  { code state }` ; les tests s'en servent pour rejouer le parcours sans navigateur.) [essayé]
- Obtenir le jeton : `POST /oauth/token` avec `grant_type=authorization_code`, `code`,
  `client_id`, `client_secret`, `redirect_uri`, `scope`.
- La réponse : `access_token` (8 h, `expires_in: 28800` [essayé]), `refresh_token` (3 mois,
  `refresh_token_expires_in: 15811200`), `token_type: bearer`, `scope`.
- Appeler l'API : en-tête `Authorization: Bearer <access_token>`.
- Renouveler : `POST /oauth/token` avec `grant_type=refresh_token`, `refresh_token`,
  `client_id`, `client_secret`. La réponse a la même forme que l'échange du code. [essayé]
  (La mutation `refreshToken` de la doc sert aux jetons obtenus par mot de passe : on ne s'en
  sert pas.)
- **Le jeton de renouvellement change à chaque usage.** Réutiliser l'ancien répond
  `400 invalid_grant` ; le nouveau reste valable. Il faut donc enregistrer le nouveau jeton à
  chaque renouvellement, et ne jamais renouveler deux fois en parallèle (§5.2). [essayé]
- **Les portées à demander** (liste complète lue dans l'interface 5.3.0) [essayé] :
  `write:event:create write:event:update write:media:upload read:user:memberships`.
  - `read:user:memberships` : lire les groupes et le profil membre (`loggedUser.memberships`).
  - `write:media:upload` : envoyer l'image.
  - `write:event:delete` est inutile (on n'efface jamais, décision 2).
  - `identities` reste refusé même avec ces portées : on n'en a pas besoin, le profil membre
    vient de `memberships.elements.actor.id`.

**Le profil et le groupe :**
- `loggedUser { memberships { elements { role actor { id } parent { id name preferredUsername } } } }` :
  ses groupes (`parent`), avec le profil membre (`actor`) et le rôle. [essayé]
- Rôles possibles (`MemberRoleEnum`) : `CREATOR`, `ADMINISTRATOR`, `MODERATOR`, `MEMBER`,
  `INVITED`, `NOT_APPROVED`, `REJECTED`.
- Un événement de groupe se crée avec `organizerActorId` = le profil membre, et
  `attributedToId` = le groupe.

**L'événement :**
- `createEvent(organizerActorId: ID!, title: String!, description: String!, beginsOn: DateTime!, …) { id uuid url }`.
  Essayé en événement de groupe, avec image, adresse, tags, `joinOptions: EXTERNAL` et
  `externalParticipationUrl` ; puis `updateEvent(eventId, status: CANCELLED)`. [essayé]
- Champs utiles : `endsOn`, `attributedToId`, `visibility` (`PUBLIC`), `status` (`CONFIRMED`,
  `CANCELLED`), `joinOptions` (`EXTERNAL`), `externalParticipationUrl`, `tags`, `picture`
  (`MediaInput` : `{media_uuid}`), `physicalAddress` (`AddressInput` : `street`, `locality`,
  `postalCode`, `country`, `description`, `geom` au format `"longitude;latitude"`), `draft`
  (`false`), `language`.
- `description` est du HTML.
- `updateEvent(eventId: ID!, …mêmes champs, tous facultatifs) { id uuid url }`.
- `deleteEvent(eventId: ID!)` : **jamais utilisé** (décision 2).
- Le lien public : `https://<instance>/events/<uuid>`.

**L'image :**
- `uploadMedia(file: Upload!, name: String!, alt: String) { id }`, puis
  `picture: {media_uuid: <uuid>}` dans `createEvent` / `updateEvent`.
- L'envoi est un multipart **propre à Mobilizon** (pas la norme « graphql multipart request ») :
  trois parties `query` (texte brut), `variables` (JSON, le champ fichier vaut un nom de partie,
  par exemple `"file": "image1"`), et `image1` (les octets, avec `filename` et `Content-Type`).
  `requests.post(api, data={"query": …, "variables": json.dumps(…)}, files={"image1": (nom,
  octets, "image/jpeg")})` passe tel quel. [essayé]

**Le client Python :** l'équipe utilise `gql`. Lespass reste sur `requests` (déjà utilisé pour
Mastodon et Instagram), avec des requêtes GraphQL écrites en clair : pas de nouvelle dépendance.

## 5. Conception

### 5.1 La configuration du lieu

Nouveaux champs de `ConfigurationReseauxSociaux`, dans un nouvel onglet « Mobilizon » :

| Champ | Rôle |
|---|---|
| `mobilizon_url_instance` | L'adresse de l'instance, saisie par le lieu. |
| `mobilizon_client_id` | L'app enregistrée par Lespass sur cette instance. |
| `mobilizon_client_secret` | Chiffré (Fernet), jamais affiché. |
| `mobilizon_jeton` | Le jeton d'accès, chiffré. |
| `mobilizon_jeton_de_renouvellement` | Chiffré. |
| `mobilizon_jeton_expire_le` | Date d'expiration du jeton d'accès. |
| `mobilizon_groupes` | Les groupes de la personne connectée, lus à la connexion (JSON : id du groupe, nom, id du profil membre, rôle). |
| `mobilizon_groupe_choisi` | L'id du groupe où publier. |
| `mobilizon_renouvellement_echoue_le` | Comme pour Instagram. |

`mobilizon_est_connecte()` : vrai si l'instance, le jeton de renouvellement et un groupe choisi
sont présents.

**Changer d'instance** efface l'app, les jetons, les groupes et le groupe choisi : un jeton ne
part jamais vers une autre instance (même règle que Mastodon).

**Limites connues (rares, laissées sans code) :**
- changer d'instance ne recopie pas les événements déjà copiés sur l'ancienne : il faut les
  enregistrer à nouveau (l'aide du champ « Adresse de l'instance » le dit) ;
- changer de groupe sur la même instance : les anciennes copies reçoivent le nouveau groupe à
  leur prochaine mise à jour, et Mobilizon peut la refuser (message dans l'onglet) ;
- une adresse d'instance saisie avec un alias (`www.`) qui ne correspond pas à l'hôte des copies
  fait ignorer leurs mises à jour.

### 5.2 Connecter Mobilizon

1. Le lieu saisit l'adresse de son instance et enregistre.
2. Il clique « Connecter Mobilizon ». Si Lespass n'a pas encore d'app sur cette instance, il
   l'enregistre (`POST /apps`) :
   - `name` : « TiBillet – <nom du lieu> » ;
   - `redirect_uri` : `https://<domaine principal du lieu>/reseaux-sociaux/mobilizon/retour/` ;
   - `website` : le site public du lieu ;
   - `scope` : les portées du §4.
   La `redirect_uri` est figée dans l'app : si le domaine principal du lieu change, Lespass
   efface `client_id` et `client_secret` et réenregistre une app à la connexion suivante.
3. La personne part sur `/oauth/authorize`, avec un `state` signé qui porte l'uuid du lieu
   (même mécanisme que pour Instagram, 15 minutes), avec un **sel propre à Mobilizon** : un
   `state` Instagram ne doit pas être accepté au retour Mobilizon.
4. Au retour (`RetourMobilizonViewSet`, dans `urls_tenants.py`) : le `state` est vérifié contre
   le lieu courant, le code est échangé contre les jetons, puis Lespass lit les groupes
   (`loggedUser.memberships`) et les enregistre.
5. Seuls les groupes où la personne est `CREATOR`, `ADMINISTRATOR` ou `MODERATOR` sont
   proposés : un simple `MEMBER` ne peut pas créer d'événement du groupe (« Organizer profile
   doesn't have permission to create an event on behalf of this group ») [essayé]. Un seul
   groupe : il est choisi d'office. Plusieurs : le lieu le choisit dans un menu de
   l'onglet « Mobilizon ». Aucun : message « Créez d'abord un groupe sur votre instance
   Mobilizon. »
6. Retour sur la configuration, avec un message de succès ou d'échec.

Une tâche Celery quotidienne renouvelle les jetons de **tout lieu connecté** : un jeton de
renouvellement inutilisé expire au bout de 3 mois. Avant chaque appel, un jeton d'accès expiré
(ou qui expire dans moins de 5 minutes) est renouvelé. Un renouvellement refusé note
`mobilizon_renouvellement_echoue_le` ; le lieu n'est pas déconnecté, l'onglet « Mobilizon »
affiche « Reconnectez Mobilizon » et le récap le signale.

**Un seul point de renouvellement :** la fonction `jeton_mobilizon_valide()` ouvre une
transaction, relit la ligne de configuration **en base** avec `select_for_update()` (pas
`get_solo()`, qui lit le cache), revérifie l'expiration après le verrou, renouvelle si besoin,
puis enregistre avec `save(update_fields=[…])` (qui met aussi le cache à jour). Deux tâches qui
renouvellent en même temps ne se marchent donc pas dessus. `save_model` de la configuration
n'écrit jamais les champs de jetons Mobilizon.

### 5.2 bis Créer le groupe depuis Lespass (tâche 9, souhait de l'équipe Kaihuri)

L'équipe Kaihuri souhaite ce pont entre les lieux TiBillet et les groupes Mobilizon. Un lieu qui
n'a pas encore de groupe peut donc le créer depuis Lespass :
- la connexion demande en plus la portée `write:group:create` (une app OAuth peut créer un groupe
  avec `createGroup` [essayé]) ;
- après la connexion, si la personne n'a aucun groupe où elle peut publier, l'onglet
  « Mobilizon » propose un bouton « Créer le groupe <nom du lieu> » ;
- Lespass crée le groupe : nom = `Configuration.organisation`, identifiant (`preferredUsername`)
  tiré du nom du lieu (minuscules, sans accents ni espaces), résumé = description courte du lieu,
  adresse = `Configuration.postal_address` ; puis relit les groupes, choisit le nouveau, et copie
  les événements à venir ;
- **le compte et le profil restent humains :** `createPerson` est refusé à une app OAuth
  [essayé], et la création d'un compte demande de confirmer une adresse e-mail. Sans profil, le
  bouton dit « Créez d'abord votre profil sur l'instance » ;
- l'aide du champ « Adresse de l'instance » cite `https://mobilizon.fr` comme exemple (instance
  de Framasoft, inscriptions ouvertes au 2026-11-29). Brancher des centaines de lieux sur une même
  instance publique se fait en accord avec son équipe (Framasoft, Kaihuri).

### 5.3 La copie de l'événement

On réutilise le modèle `Publication`, avec un nouveau réseau et un nouveau format :
- `reseau = "mobilizon"`, `format = "evenement"`, `moment = "avant"` ;
- `identifiant_sur_le_reseau` = l'`id` Mobilizon, `url` = le lien public ;
- un nouveau champ `image_envoyee` : le nom du fichier image envoyé, pour ne renvoyer l'image
  que si elle change ;
- un nouveau champ `mise_a_jour_le`.

Ainsi, la liste des publications, l'onglet de l'événement, le récap du matin et l'alerte par
e-mail en cas d'échec fonctionnent sans code en plus.

**Le lien entre les deux événements :**
- côté Lespass, la `Publication` Mobilizon pointe vers l'événement (clé étrangère `event`, son
  uuid) et garde l'`id` Mobilizon dans `identifiant_sur_le_reseau` ;
- côté Mobilizon, l'événement porte la métadonnée `{key: "tibillet:event_uuid", value: <uuid>,
  type: STRING}` (argument `metadata` de `createEvent`). Elle est gardée à la mise à jour et
  lisible publiquement [essayé] ;
- chaque mise à jour passe par `updateEvent(eventId: <id Mobilizon>)` : un changement de nom,
  de date, de slug ou d'image modifie la même copie, sans en créer une seconde.

**Créer (décision 6) :** le signal `post_save` sur `Event` (voir « Mettre à jour ») crée une
`Publication` Mobilizon **due tout de suite** (`date_prevue` = maintenant) quand l'événement est
copiable (publié, non archivé, pas encore commencé, ni privé, ni sous-événement, ni externe),
que Mobilizon est connecté, et que l'événement n'a pas encore de `Publication` Mobilizon. La
tâche Celery des annonces la publie au passage suivant (10 minutes au plus).
`synchroniser_les_publications()` et `verifier_avant_de_programmer()` ne sont **pas** modifiées :
Mobilizon n'est pas une annonce.

**À la connexion de Mobilizon :** les événements déjà publiés et à venir du lieu reçoivent leur
`Publication` Mobilizon due tout de suite. Le lieu retrouve ainsi tout son agenda sur Mobilizon.

**Une copie en échec** n'est pas recréée seule : le prochain enregistrement de l'événement la
repasse en « prévue » (même `Publication`, pas de doublon). Avant de créer, la tâche cherche
une copie existante portant la métadonnée `tibillet:event_uuid` dans le groupe ; si elle la
trouve, elle la reprend au lieu d'en créer une seconde.

**Le contenu envoyé :**

| Mobilizon | Lespass |
|---|---|
| `title` | `event.name` |
| `description` | `event.long_description` (HTML déjà nettoyé) ; sinon `short_description`, échappé en HTML dans un `<p>` ; sinon `<p>` + le nom (le champ est obligatoire) |
| `beginsOn` / `endsOn` | `event.datetime` / `event.end_datetime` (omis s'il est vide) |
| `physicalAddress` | `event.postal_address` : `street_address`, `address_locality`, `postal_code`, `address_country`, `name` (en `description`), `geom` = `"longitude;latitude"` (omis sans coordonnées). Pas d'adresse : champ omis. |
| `picture` | l'image d'origine (`event.get_img()`), envoyée par `uploadMedia` |
| `tags` | les noms des tags de l'événement |
| `visibility` / `status` / `draft` | `PUBLIC` / `CONFIRMED` / `false` |
| `joinOptions` / `externalParticipationUrl` | `EXTERNAL` / l'adresse publique de l'événement (`event.full_url`, le champ stocké ; `Event.url` est une méthode) |
| `organizerActorId` / `attributedToId` | le profil membre / le groupe choisi |

**Les événements commencés :** une fois l'événement commencé, plus rien n'est envoyé à Mobilizon
(ni mise à jour, ni annulation). Archiver un événement passé est l'usage normal : Mobilizon ne
doit pas annoncer « Annulé » pour un événement qui a eu lieu (décision 8).

**Mettre à jour :** à chaque enregistrement d'un `Event` qui a une copie Mobilizon publiée, un
signal `post_save` lance (après le commit, `transaction.on_commit`) une tâche Celery
`synchroniser_la_copie_mobilizon(uuid de l'événement)` :
- événement publié et non archivé : `updateEvent` avec tout le contenu, `status: CONFIRMED`.
  L'image n'est renvoyée que si son nom diffère de `image_envoyee` ;
- événement dépublié ou archivé : `updateEvent(status: CANCELLED)` ;
- il redevient visible : `updateEvent(status: CONFIRMED)`.

Le signal couvre tous les chemins d'enregistrement : admin, action « archiver » de la liste,
API v2, formulaire de proposition.

**Le signal ne fait rien** si le module « Réseaux sociaux » est éteint, si Mobilizon n'est pas
connecté, ou si la copie a été faite sur une autre instance (l'hôte de `publication.url`
diffère de `mobilizon_url_instance`). La tâche ne fait **jamais** `event.save()` : seulement des
`update()` ou des `save(update_fields=…)` sur la `Publication`, pour ne pas relancer le signal.

**Événement supprimé :** un signal `pre_delete` lit l'id Mobilizon **avant** la suppression (la
`Publication` disparaît avec l'événement), puis lance, après le commit, une tâche à part
`annuler_l_evenement_mobilizon(id Mobilizon)`. Son échec ne va que dans Sentry : il n'y a plus
de ligne où l'écrire. Seules les API suppriment des événements ; l'admin l'interdit.

**Les événements jamais copiés :** les événements « non fédérables » (`private=True`), les
sous-événements (`parent` rempli, par exemple les créneaux de bénévolat) et les événements
externes (`is_external=True`, ils ont déjà leur page ailleurs).

**Le statut de com' ne touche pas la copie** (décision 6). Passer à « Pas besoin » ou « Faite »
ne supprime pas la `Publication` Mobilizon : `synchroniser_les_publications()` ne supprime que les
`Publication` prévues des réseaux à annonces (Instagram, Mastodon), à préciser dans son code.

**Les échecs :**
- échec de la création : `Publication` en « échec », message lisible, e-mail aux admins
  (l'alerte du post d'annonce s'étend au format « evenement »). Le statut de com' de
  l'événement ne change pas (décision 6) ;
- échec d'une mise à jour : le message va dans `message_d_erreur`, la `Publication` reste
  « publiée », Sentry reçoit l'erreur. Pas d'e-mail : l'onglet de l'événement montre le message.

**Les secrets :** comme pour Instagram et Mastodon, les messages d'erreur ne citent jamais un
jeton, un secret ou un code. Les noms des nouvelles variables qui en portent sont ajoutés au
masquage de Sentry (`TiBillet/settings.py`) : `refresh_token`, `refreshToken`, `accessToken`,
`variables`, `jeton_de_renouvellement`, `mobilizon_jeton`, `mobilizon_jeton_de_renouvellement`,
`mobilizon_client_secret`, `client_secret` (déjà présent), et ceux du code écrit.

### 5.4 Ce qui change ailleurs

- `Publication.CHOIX_RESEAU` : + « Mobilizon ». `CHOIX_FORMAT` : + « Événement ».
- Liste des publications et onglet de l'événement : la copie y apparaît, avec son lien. Deux
  ajouts : afficher `message_d_erreur` même quand la `Publication` est « publiée » (échec d'une
  mise à jour), et dire « annulée sur Mobilizon » quand la copie a été annulée (nouveau champ
  booléen `annulee_sur_le_reseau`, ou un état « annulée » : laissé au builder).
- Une mise à jour réussie vide `message_d_erreur`.
- Récap du matin : la copie apparaît dans « Communication publiée ». Un renouvellement
  Mobilizon raté y apparaît comme celui d'Instagram (`mobilizon_renouvellement_echoue_le`).
- Le module « Réseaux sociaux » reste un seul module : Mobilizon est un réseau de plus.

## 6. Fichiers

| Fichier | Contenu |
|---|---|
| `reseaux_sociaux/mobilizon.py` | Nouveau client : enregistrer l'app, adresse d'autorisation, échange du code, renouvellement, lecture des groupes, envoi d'image, création et mise à jour d'un événement. `ErreurMobilizon`. |
| `reseaux_sociaux/models.py` | Champs du §5.1, choix `mobilizon` et `evenement`, champs `image_envoyee` et `mise_a_jour_le`. |
| `reseaux_sociaux/views.py` | `RetourMobilizonViewSet`. |
| `reseaux_sociaux/programmation.py` | `synchroniser_les_publications()` ne supprime jamais une `Publication` Mobilizon. |
| `reseaux_sociaux/publication.py` | Branche Mobilizon de `publier_une_annonce`, prise **avant** la lecture de `preparation_communication` et de `texte_final()` (une copie Mobilizon n'a pas besoin de préparation ni de textes) ; `synchroniser_la_copie_mobilizon`. |
| `reseaux_sociaux/signals.py` | `post_save` et `pre_delete` sur `Event` (import à effet de bord dans `apps.py`, à protéger de `ruff --fix`). |
| `reseaux_sociaux/tasks.py`, `TiBillet/celery.py` | Tâche de synchronisation, renouvellement quotidien des jetons. |
| `Administration/admin/reseaux_sociaux.py` | Onglet « Mobilizon », bouton, menu du groupe. |
| `TiBillet/urls_tenants.py` | Route `reseaux-sociaux/mobilizon/retour/`. |

## 7. Tests

- **Unitaires, HTTP simulé :** enregistrement de l'app, échange du code, renouvellement (les deux
  jetons remplacés), lecture des groupes (aucun, un, plusieurs), contenu envoyé à `createEvent`,
  envoi d'image en multipart, mise à jour sans renvoi d'image inchangée, annulation à la
  dépublication, à l'archivage et à la suppression, aucun jeton dans les messages d'erreur,
  `state` d'un autre lieu refusé, changement d'instance qui efface tout.
- **Bout en bout, en local :** une instance Mobilizon locale (§8). Connecter un lieu de dev,
  programmer un événement, vérifier la copie sur l'instance, modifier, archiver.
- **En réel :** l'instance de test `tests.keskonfai.fr`, puis la préprod.

## 8. L'instance locale de test (montée le 2026-11-29)

**Où :** `/home/jonas/TiBillet/dev/mobilizon-docker`, clone du dépôt officiel
`framagit.org/kaihuri/mobilizon-docker` (hors du dépôt Lespass).

**Ce qui a été ajouté au clone :**
- `.env` (droits 600) : secrets tirés au hasard, `MOBILIZON_INSTANCE_HOST=mobilizon.tibillet.localhost`,
  e-mails vers `lespass_mailpit:1025` (sans TLS), inscriptions ouvertes.
- `docker-compose.override.yml` : image `kaihuri/mobilizon:5.3.0`, port `127.0.0.1:4000`,
  réseaux `frontend` (Traefik) et `lespass_backend` (Mailpit, et `lespass_django` joint
  l'instance sur `http://mobilizon:4000`), routeur Traefik `mobilizon.tibillet.localhost` en
  priorité 1000 (le routeur de Lespass attrape tous les `*.tibillet.localhost`).
- `comptes_de_test.env` (droits 600, ignoré par git) : les comptes de test.

**Les adresses :**
- navigateur : `https://mobilizon.tibillet.localhost` (certificat de dev de Traefik) ;
- depuis `lespass_django` : `http://mobilizon:4000`.

En dev, la configuration d'un lieu doit donc pouvoir viser une adresse interne différente de
l'adresse publique : laissé au builder (par exemple une réécriture d'hôte réservée à `DEBUG`).

**Les pièges rencontrés :**
- le dossier `uploads` créé par Docker appartient à root : l'envoi d'image échoue
  (« permission denied ») tant qu'il n'appartient pas à l'utilisateur du conteneur (uid 65534) ;
- `mobilizon_ctl users.new` plante avec `--profile-username` : créer le compte sans profil, le
  profil se crée ensuite par l'API (`createPerson`). Le compte créé en ligne de commande est
  déjà activé.

**Les commandes :**
```
cd /home/jonas/TiBillet/dev/mobilizon-docker
docker compose up -d          # démarrer
docker compose down           # arrêter (les données restent dans ./db et ./uploads)
```

## 9. Questions pour l'équipe Mobilizon

Les questions 1 à 4 ont trouvé leur réponse sur l'instance locale (§4) : `POST /apps` sans
connexion, les portées, l'envoi multipart avec `requests`, le rôle minimal (`MODERATOR`).

Restent ouvertes :
1. Un événement annulé (`CANCELLED`) part-il dans le fédivers comme une mise à jour ? (Il
   faudrait deux instances fédérées pour le vérifier.)
2. `MediaInput` attend `media_uuid` en 5.3.0, alors que la doc écrit `mediaId` : est-ce stable
   pour les versions suivantes ?
3. Une limite de fréquence s'applique-t-elle aussi aux appels faits avec un jeton OAuth (on a
   vu « Too many requests » sur `login`) ?

## 10. Laissé au builder

- La forme exacte des requêtes GraphQL (champs demandés en retour).
- Le texte des messages de l'onglet « Mobilizon ».
- La tâche de synchronisation part tout de suite après le commit. Seule la mise à jour
  (`updateEvent`) est réessayée en cas d'échec réseau, 3 fois au plus, avec un délai croissant ;
  la création ne l'est jamais (risque de doublon). Le délai exact est laissé au builder.
