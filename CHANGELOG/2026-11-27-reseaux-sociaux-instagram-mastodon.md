# Réseaux sociaux : annonces Instagram et Mastodon / Social networks: Instagram and Mastodon announcements

**Date :** 2026-11-27
**Migration :** Oui : `BaseBillet 0241_configuration_module_reseaux_sociaux`, `BaseBillet 0242_event_statut_communication`, `reseaux_sociaux 0001_initial`, `reseaux_sociaux 0002_alter_configurationreseauxsociaux_modele_texte_instagram_and_more` et `reseaux_sociaux 0003_alter_publication_etat`. Commande : `docker exec lespass_django poetry run python manage.py migrate_schemas`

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

### Onglet « Réseaux sociaux » de la fiche événement / "Réseaux sociaux" tab of the event page
**Quoi / What :** la fiche d'un événement déjà enregistré a un onglet « Réseaux sociaux » quand le module est allumé : comptes à mentionner (autocomplétion sur les fiches), texte Instagram, texte Mastodon, texte de relance Mastodon, case « Régénérer les textes depuis le modèle », images de remplacement du post et de la story avec leur aperçu recadré (4:5 et 9:16, en CSS), et la liste en lecture seule des publications de l'événement (date à l'heure du lieu, réseau, format, état, lien). À la première ouverture de la fiche, la préparation est créée avec les textes des modèles du lieu. Les variables `{nom}`, `{date}`, `{heure}`, `{lieu}`, `{lien}`, `{description_courte}` et `{description_longue}` (sans balises HTML) sont remplacées par un simple `str.replace`, date et heure à l'heure du lieu ; `{mentions}` reste tel quel et sera remplacé à l'envoi (« @nom » sur Instagram, « @nom@instance » sur Mastodon). L'enregistrement est refusé si un texte dépasse sa limite une fois les mentions remplacées : 2 200 caractères pour Instagram, la limite de l'instance pour Mastodon. À chaque enregistrement de l'événement (fiche ou colonne éditable de la liste), les annonces suivent le statut de communication : « Com' en attente » programme, et les erreurs (texte vide, réseau non connecté…) s'affichent en message. Les trois modèles de texte ont désormais une valeur par défaut. / With the module on, a saved event gets a social networks tab: mentions, three texts, a regenerate box, replacement images with cropped previews, and the read-only publication list. Texts are prefilled from the venue templates on first opening. A text over its limit (mentions included) is refused. Every save of the event syncs the announcements with the communication status. The three text templates now have defaults.
**Pourquoi / Why :** relire et ajuster les textes de chaque événement avant que Lespass ne les publie, et programmer les annonces depuis la fiche. / Review each event's texts before publishing, and schedule the announcements from the event page.
**Migration :** Oui : `reseaux_sociaux 0002_alter_configurationreseauxsociaux_modele_texte_instagram_and_more` (valeurs par défaut des trois modèles de texte, aucune donnée modifiée).

| Fichier / File | Changement / Change |
|---|---|
| `reseaux_sociaux/textes.py` | Nouveau : `LIMITE_INSTAGRAM`, `remplacer_les_variables`, `textes_depuis_les_modeles`, `remplacer_les_mentions`, `erreurs_de_longueur` |
| `reseaux_sociaux/models.py` | Valeurs par défaut des trois modèles de texte |
| `reseaux_sociaux/migrations/0002_…` | AlterField des trois modèles de texte |
| `Administration/admin/reseaux_sociaux.py` | `PreparationCommunicationForm` (case « Régénérer », contrôle des longueurs) et `PreparationCommunicationInline` (aperçus, publications) |
| `Administration/admin_tenant.py` | `EventAdmin.get_inlines` (onglet si événement enregistré et module allumé), `changeform_view` (crée la préparation), `save_related` (appelle `synchroniser_les_publications`, erreurs en message) |
| `tests/pytest/test_reseaux_sociaux_textes.py` | Variables, heure locale, mentions par réseau, longueurs, formulaire de l'onglet, case « Régénérer », création à l'ouverture, module éteint, enregistrement complet de la fiche en « Com' en attente » |

### Publication des annonces Mastodon à leur date / Publishing the Mastodon announcements at their date
**Quoi / What :** une tâche Celery `cron_publier_les_annonces`, toutes les 10 minutes, parcourt les lieux qui ont le module « Réseaux sociaux » et publie leurs `Publication` « prévues » dont la date est passée, de la plus ancienne à la plus récente. Le texte vient de la préparation de l'événement (texte Mastodon pour le post « avant », texte de relance pour le jour J), avec `{mentions}` remplacé par « @nom@instance ». Les images envoyées : le fichier d'origine de l'image de l'événement (ou de son repli : lieu, configuration), puis le carrousel dans l'ordre, 4 au plus ; sans image, le post part en texte seul. Succès : « publiée », avec le lien et l'identifiant du post. Échec : « échec », avec le message de l'erreur, et l'événement revient à « Com' en attente » ; pas de nouvel essai automatique. Un événement « Programmée » qui n'a plus d'annonce prévue passe à « Faite ». Garde-fou : un événement dépublié ou archivé hors de la fiche (action de ligne « archiver », API v2) n'est pas annoncé ; ses annonces prévues sont supprimées et il revient à « Com' en attente ». Une annonce ne part jamais deux fois : sa ligne est verrouillée pendant l'envoi (`select_for_update(skip_locked=True)`). Mastodon déconnecté entre la programmation et l'envoi, ou image absente du disque : échec lisible (« Mastodon n'est pas connecté… », « Image introuvable : … »). Une annonce qui plante sur une erreur inattendue est journalisée (Sentry), reste « prévue », et n'empêche pas les suivantes du lieu de partir. Sentry masque désormais les variables qui portent un jeton en clair (`jeton`, `entetes`…). / A Celery task every 10 minutes publishes the due planned Publications of venues with the module. Success stores the post link; failure stores the message and sends the event back to pending; a scheduled event with nothing left planned becomes done. An unpublished or archived event is never announced. A row lock prevents double posting.
**Pourquoi / Why :** que les annonces programmées depuis la fiche partent seules, à l'heure prévue. / So the scheduled announcements go out on their own, on time.
**Migration :** Non.
**Déploiement / Deployment :** redémarrer `lespass_celery` (worker et beat) : la nouvelle tâche périodique n'est connue qu'après le redémarrage. / Restart `lespass_celery`.

| Fichier / File | Changement / Change |
|---|---|
| `reseaux_sociaux/publication.py` | Nouveau : `texte_final`, `publier_une_annonce` (verrou, garde-fou, succès, échec, passage à « Faite ») |
| `reseaux_sociaux/tasks.py` | Nouveau : `publier_les_annonces_dues_du_lieu`, `publier_les_annonces_dues` (boucle sur les lieux) |
| `TiBillet/celery.py` | Wrapper `cron_publier_les_annonces` et tâche périodique `crontab(minute="*/10")` |
| `reseaux_sociaux/mastodon.py` | `publier_sur_mastodon` : une image introuvable lève `ErreurMastodon` |
| `TiBillet/settings.py` | `EventScrubber` de Sentry : liste par défaut + noms des variables de jeton |
| `tests/pytest/test_reseaux_sociaux_publication.py` | Succès, mentions, échec, passage à « Faite », pas de republication, annonces dues seulement, événement archivé, Mastodon déconnecté, images (origine puis carrousel, 4 au plus), annonce qui plante sans bloquer les suivantes |
| `tests/pytest/test_reseaux_sociaux_mastodon.py` | Image introuvable |

### Connexion Instagram et renouvellement du jeton / Instagram connection and token renewal
**Quoi / What :** l'onglet « Instagram » de la configuration des réseaux sociaux a un bouton « Connecter Instagram ». Il envoie l'admin du lieu vers la page d'autorisation d'Instagram (« Instagram API with Instagram Login », compte professionnel sans Page Facebook), avec les permissions `instagram_business_basic` et `instagram_business_content_publish` et un `state` signé (15 minutes) qui porte l'uuid du lieu. Instagram renvoie vers UNE adresse de retour commune à tous les lieux, servie par le schéma public : `/reseaux-sociaux/instagram/retour/`. Cette vue vérifie le `state`, échange le code contre un jeton court puis un jeton long (60 jours), lit l'identifiant et le nom du compte, les enregistre dans le lieu (jeton chiffré), puis renvoie vers la configuration du lieu avec un message de succès ou d'échec. Un `state` invalide ou expiré donne une page d'erreur 400 et rien n'est écrit. Sans `INSTAGRAM_APP_ID`, le bouton est désactivé avec une phrase d'explication. Une tâche Celery quotidienne (4 h UTC) renouvelle les jetons de plus de 30 jours ; un échec note la date dans `instagram_renouvellement_echoue_le` et garde l'ancien jeton. Les messages d'erreur d'Instagram ne citent jamais l'adresse avec ses paramètres (jeton, secret, code y voyagent) ; Sentry masque les variables qui les portent. Version de l'API Graph : `v25.0`, à reconfirmer dans la doc Meta. / An admin button starts the Instagram OAuth flow with a signed state; one public-schema callback stores the encrypted long-lived token in the right venue. Invalid state: 400, nothing written. Button disabled without INSTAGRAM_APP_ID. Daily renewal of tokens older than 30 days; failures are recorded. Error messages never contain the token, secret or code.
**Pourquoi / Why :** connecter le compte Instagram du lieu sans jamais manipuler de jeton à la main, et garder le jeton valide au-delà de 60 jours. / Connect the venue's Instagram account without handling tokens by hand, and keep the token valid past 60 days.
**Migration :** Non.
**Déploiement / Deployment :**
1. Ajouter au `.env` les deux variables (communes à tous les lieux) : `INSTAGRAM_APP_ID` = l'« ID d'app Instagram » du cas d'utilisation Instagram de la console Meta (PAS l'App ID Meta) ; `INSTAGRAM_APP_SECRET` = la « clé secrète de l'app Instagram » du même écran. / Add both variables to `.env`.
2. Déclarer l'adresse de retour dans la console Meta (cas d'utilisation Instagram → « Configuration de l'API avec la connexion Instagram » → étape 4 « Configurez la connexion professionnelle Instagram »), en correspondance exacte, barre finale comprise : `https://<domaine principal du Client public>/reseaux-sociaux/instagram/retour/`. En dev, le Client public a pour domaine `tibillet.localhost`, soit `https://tibillet.localhost/reseaux-sociaux/instagram/retour/` (Meta n'appelle pas un domaine local : l'essai réel se fait en préprod). Pour lire l'adresse exacte d'un serveur : `docker exec lespass_django poetry run python manage.py shell -c "from reseaux_sociaux.instagram import adresse_de_retour; print(adresse_de_retour())"`.
3. Redémarrer `lespass_celery` (worker et beat) : la tâche `cron_renouveler_les_jetons_instagram` n'est connue qu'après le redémarrage. Redémarrer aussi Django (nouvelle route publique, nouvelles variables). / Restart `lespass_celery` and Django.

| Fichier / File | Changement / Change |
|---|---|
| `reseaux_sociaux/instagram.py` | Nouveau : `ErreurInstagram`, `GRAPH_API_VERSION`, `PERMISSIONS`, `adresse_de_retour`, `adresse_d_autorisation`, `lire_le_lieu_depuis_l_etat`, `echanger_le_code`, `renouveler_le_jeton` |
| `reseaux_sociaux/views.py` | Nouveau : `RetourInstagramViewSet` (schéma public, `AllowAny`, sans authentification, protégé par le `state` signé) |
| `TiBillet/urls_public.py` | Route `reseaux-sociaux/instagram/retour/` |
| `TiBillet/settings.py` | `INSTAGRAM_APP_ID`, `INSTAGRAM_APP_SECRET` (vides par défaut) ; noms des variables Instagram ajoutés au masquage de Sentry |
| `Administration/admin/reseaux_sociaux.py` | Bouton « Connecter Instagram » (désactivé sans ID d'app), route `connecter-instagram/`, message selon `?instagram=connecte` ou `?instagram=echec` |
| `reseaux_sociaux/tasks.py` | `renouveler_les_jetons_instagram_du_lieu`, `renouveler_les_jetons_instagram` (boucle sur les lieux, module allumé) |
| `TiBillet/celery.py` | Wrapper `cron_renouveler_les_jetons_instagram` et tâche périodique `crontab(hour=4, minute=0)` |
| `tests/pytest/test_reseaux_sociaux_instagram_connexion.py` | Adresse d'autorisation, `state` falsifié ou expiré, échange du code, renouvellement, erreurs sans jeton, vue de retour, bouton, page de configuration |

### Publication des posts, carrousels et stories Instagram / Publishing Instagram posts, carousels and stories
**Quoi / What :** la tâche de publication (toutes les 10 minutes) publie désormais aussi les annonces Instagram. Images : l'image de remplacement du format (« Image du post » ou « Image de la story » de l'onglet « Réseaux sociaux »), sinon l'image de l'événement (ou son repli : lieu, configuration) ; pour un post, puis les images du carrousel dans l'ordre, 10 au plus en tout. Une story n'a qu'une image et aucun texte. Chaque image devient un JPEG recadré au centre (post 1080×1350, story 1080×1920, qualité 90, fond blanc à la place de la transparence), écrit dans `MEDIA_ROOT/reseaux_sociaux/jpeg/<uuid de la publication>-<rang>.jpg`, et Instagram va le chercher à l'adresse HTTPS publique du lieu. Un post d'une image crée un conteneur ; un post de 2 à 10 images crée un conteneur par image puis un conteneur carrousel ; une story crée un conteneur `STORIES`. Chaque conteneur est relu jusqu'à `FINISHED` (5 essais, 10 secondes d'écart) ; `ERROR`, `EXPIRED` ou essais épuisés : échec. Puis le média est publié et son permalink enregistré. Une story n'a pas de permalink : son lien est `https://www.instagram.com/stories/<compte>/`. Instagram déconnecté, aucune image, ou image absente du disque : échec lisible. / The publishing task now handles Instagram: replacement image or event image, then the carousel for a post (10 max); each image becomes a center-cropped JPEG served over public HTTPS; container flow with polling (5 tries, 10 s); permalink stored, or the account's stories page for a story.
**Pourquoi / Why :** que les annonces Instagram programmées partent seules, comme celles de Mastodon. / So scheduled Instagram announcements go out on their own, like Mastodon's.
**Migration :** Non.
**Déploiement / Deployment :** redémarrer `lespass_celery` (nouveau code de la tâche). Les adresses `/media/` des lieux doivent être joignables depuis Internet en HTTPS. / Restart `lespass_celery`; `/media/` must be publicly reachable over HTTPS.

| Fichier / File | Changement / Change |
|---|---|
| `reseaux_sociaux/images.py` | Nouveau : `TAILLE_POST`, `TAILLE_STORY`, `fabriquer_un_jpeg_recadre` (Pillow : EXIF, RGB sur fond blanc, recadrage au centre, JPEG 90, adresse absolue) |
| `reseaux_sociaux/instagram.py` | `publier_sur_instagram` (post, carrousel, story, attente des conteneurs, `media_publish`, permalink) et `_attendre_que_le_conteneur_soit_pret` |
| `reseaux_sociaux/publication.py` | Branche Instagram de `publier_une_annonce` : compte connecté, choix des images, JPEG, lien des stories ; `ErreurInstagram` attrapée comme `ErreurMastodon` |
| `TiBillet/celery.py` | Commentaire de la tâche périodique : Mastodon et Instagram |
| `tests/pytest/test_reseaux_sociaux_instagram_publication.py` | JPEG (transparence, recadrage), post simple, carrousel, story sans légende, conteneur en erreur ou jamais prêt, annonce publiée avec son permalink, image de remplacement en premier et 10 images au plus, story sans permalink, Instagram déconnecté |

### Communication programmée et publiée dans le récap quotidien / Scheduled and published communication in the daily recap
**Quoi / What :** le récap du matin a deux nouvelles rubriques, placées après « Nouveaux événements », seulement quand le module « Réseaux sociaux » est allumé. « Communication programmée » : les événements dont les annonces ont été créées la veille (`creee_le`), une ligne par événement avec son nom et les dates de ses annonces à l'heure du lieu ; chaque ligne ouvre l'onglet « Réseaux sociaux » de la fiche admin de l'événement (ancre `#preparation_communication`). « Communication publiée » : les annonces publiées ou en échec la veille (`traitee_le`). Une annonce publiée mène au post sur le réseau, ou à l'onglet « Réseaux sociaux » de l'événement quand l'adresse du post n'a pas pu être lue ; un échec écrit son message (200 caractères au plus, le message entier se lit dans l'onglet « Réseaux sociaux » de l'événement) et ouvre le même onglet. Si le renouvellement du jeton Instagram a échoué la veille, une ligne en tête le dit et mène à la configuration des réseaux sociaux. / Two new recap sections, after "new events", only with the module on: events whose announcements were created yesterday (one line per event, local dates, link to the event admin), and announcements published (link to the post) or failed (message, capped at 200 characters) yesterday, plus a first line when the Instagram token renewal failed.
**Pourquoi / Why :** que l'équipe sache chaque matin ce qui part, ce qui est parti, et ce qui a raté. / So the team knows each morning what is scheduled, what went out and what failed.
**Migration :** Non.

| Fichier / File | Changement / Change |
|---|---|
| `Administration/recap_quotidien.py` | `_rubrique_communication_programmee`, `_rubrique_communication_publiee`, constante `LONGUEUR_MAXIMALE_DU_MESSAGE_D_ECHEC` ; les deux rubriques ajoutées à `rubriques_de_la_veille` |
| `tests/pytest/test_recap_quotidien.py` | Classe `TestLesRubriquesDesReseauxSociaux` : une ligne par événement, date à l'heure du lieu, lien du post publié (ou de l'onglet sans adresse de post), message de l'échec, jeton Instagram non renouvelé, module éteint |

### Corrections après relecture finale / Fixes after the final review
**Quoi / What :**
- **Annonce « En cours » :** une annonce a un nouvel état « En cours ». La tâche prend l'annonce dans une transaction courte et la passe à « En cours », appelle le réseau HORS transaction, puis écrit le résultat dans une seconde transaction courte. Une annonce restée « En cours » (worker arrêté, erreur imprévue) n'est jamais reprise automatiquement et reste visible dans l'onglet ; la reprogrammation ne la supprime pas et ne recrée pas son couple (réseau, moment). / New "in progress" state: short transaction, network call outside any transaction, short transaction for the result; never retried automatically, never recreated.
- **Trop tard :** une annonce due après le début de l'événement ne part pas. Elle passe en « échec » (« Trop tard : l'événement a commencé. »), sans appel au réseau, et l'événement ne revient pas à « Com' en attente » ; sans autre annonce prévue, il passe à « Faite ». / No announcement after the event has started.
- **Réponse incomplète après publication :** un statut Mastodon sans `url` (ou `"url": null`) et un permalink Instagram null s'enregistrent « publiés » avec un lien vide. / A published status without url is recorded as published.
- **Image illisible :** un fichier qui n'est pas une image, un fichier tronqué ou un disque plein donnent une erreur « Image illisible » : l'annonce Instagram passe en échec au lieu de rester bloquée. / Unreadable images fail the Instagram announcement.
- **Message d'échec dans l'onglet :** l'onglet « Réseaux sociaux » de l'événement affiche le message entier d'une publication en échec. / The event tab shows the full failure message.
- **Image du post sur Mastodon :** l'« Image du post » de l'onglet est aussi la première image du post Mastodon, à la place de l'image de l'événement. / The post image is also used on Mastodon.
- **Vérification des images Instagram :** la programmation accepte un événement sans image d'événement ni de lieu si le post a son « Image du post » et la story son « Image de la story » ; il manque l'une des deux : un message dit laquelle. / Scheduling accepts replacement images.
- **Duplication :** les enfants dupliqués (bénévolat) repartent aussi à « Pas besoin de com' ». / Duplicated children also reset their status.
- **Variables d'environnement :** `INSTAGRAM_APP_ID` et `INSTAGRAM_APP_SECRET` ajoutées, vides, à `env_example` et `env_prod_example`. / Added to the env examples.
- **Code mort :** `publication.py` n'attrape plus `requests.RequestException` : les deux clients convertissent déjà toutes les erreurs de `requests`. / Dead code removed.
- **Configuration :** la page de configuration des réseaux sociaux n'a plus de bouton « Supprimer ». / No more delete button on the singleton.
- **Lignes vides :** le texte envoyé n'a plus de lignes vides en trop (mentions ou description courte vides) : trois retours à la ligne ou plus deviennent deux, et le début et la fin sont nettoyés. Les retours « \r\n » d'un texte saisi dans l'admin sont traités comme des « \n ». / No extra blank lines in the sent text.

**Pourquoi / Why :** la relecture finale a trouvé un risque de double publication (verrou tenu pendant tout l'appel HTTP, worker tué entre la publication et l'écriture), des annonces qui pouvaient partir après le début de l'événement, des erreurs qui bloquaient une annonce au lieu de l'enregistrer, et des messages d'échec invisibles dans l'admin. / The final review found a double-publication risk, late announcements, errors that blocked an announcement, and invisible failure messages.
**Migration :** Oui : `reseaux_sociaux 0003_alter_publication_etat` (nouveau choix « En cours » du champ `etat`, aucune donnée modifiée).
**Déploiement / Deployment :** redémarrer `lespass_celery` (nouveau code de la tâche). / Restart `lespass_celery`.

| Fichier / File | Changement / Change |
|---|---|
| `reseaux_sociaux/models.py` | `Publication.ETAT_EN_COURS` (« En cours ») |
| `reseaux_sociaux/migrations/0003_alter_publication_etat.py` | Nouveau : choix du champ `etat` |
| `reseaux_sociaux/publication.py` | `publier_une_annonce` en trois temps, garde-fou « Trop tard », image du post sur Mastodon, `passer_l_evenement_a_faite_s_il_ne_reste_rien_de_prevu`, `texte_final` sans lignes vides en trop, `except requests.RequestException` retiré |
| `reseaux_sociaux/programmation.py` | Couples « En cours » jamais recréés ; images de remplacement dans `verifier_avant_de_programmer` |
| `reseaux_sociaux/tasks.py` | Commentaires : une annonce qui plante reste « En cours » |
| `reseaux_sociaux/mastodon.py` | `id` et `url` du statut lus avec `or ""` |
| `reseaux_sociaux/instagram.py` | `permalink` lu avec `or ""` |
| `reseaux_sociaux/images.py` | Toute `OSError` devient `ErreurInstagram` (« Image illisible ») |
| `Administration/admin/reseaux_sociaux.py` | Message d'échec dans l'onglet ; `has_delete_permission` à `False` sur la configuration |
| `Administration/admin_tenant.py` | `_duplicate_event` : statut des enfants dupliqués à « Pas besoin » |
| `Administration/recap_quotidien.py` | Commentaire de `LONGUEUR_MAXIMALE_DU_MESSAGE_D_ECHEC` |
| `env_example`, `env_prod_example` | `INSTAGRAM_APP_ID=` et `INSTAGRAM_APP_SECRET=` |
| `tests/pytest/test_reseaux_sociaux_*.py` | Tests des points ci-dessus |

---

## Comment tester (à la main) / Manual test
### Mise en route / Setup
1. Appliquer les migrations, dans cet ordre (la commande les prend dans l'ordre) : `BaseBillet 0241_configuration_module_reseaux_sociaux`, `BaseBillet 0242_event_statut_communication`, `reseaux_sociaux 0001_initial`, `reseaux_sociaux 0002_alter_configurationreseauxsociaux_modele_texte_instagram_and_more`, `reseaux_sociaux 0003_alter_publication_etat`. Commande : `docker exec lespass_django poetry run python manage.py migrate_schemas`.
2. Ajouter au `.env` `INSTAGRAM_APP_ID` (l'« ID d'app Instagram » du cas d'utilisation Instagram de la console Meta, PAS l'App ID Meta) et `INSTAGRAM_APP_SECRET` (la « clé secrète de l'app Instagram » du même écran). Sans elles, tout marche sauf Instagram : le bouton « Connecter Instagram » est grisé.
3. Déclarer l'adresse de retour dans la console Meta, en correspondance exacte, barre finale comprise : `https://<domaine principal du Client public>/reseaux-sociaux/instagram/retour/` (voir « Connexion Instagram » plus haut pour le chemin dans la console et la commande qui affiche l'adresse exacte).
4. Redémarrer Django (nouvelle route publique, nouvelles variables) et `lespass_celery`, worker et beat : les tâches `cron_publier_les_annonces` (toutes les 10 minutes) et `cron_renouveler_les_jetons_instagram` (4 h UTC) ne sont connues qu'après le redémarrage.
5. En préprod et en prod : les adresses `/media/` des lieux doivent être joignables depuis Internet en HTTPS (Instagram va y chercher les JPEG).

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
Voir le test 8 : la programmation est branchée sur l'enregistrement de la fiche.
- `docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_programmation.py -q"`
- Dans le shell du lieu, pour un événement en « Com' en attente » avec ses textes : `synchroniser_les_publications(event, la_date_a_change=False)` renvoie `[]`, crée les `Publication` « prévues » et passe le statut à « P ».

### Test 8 — onglet « Réseaux sociaux » de la fiche événement
1. Module « Réseaux sociaux » allumé, Mastodon connecté (test 5). Créer une fiche « Comptes à mentionner » avec un compte Mastodon.
2. Ouvrir un événement publié, à venir. Un onglet « Réseaux sociaux » est là. Sur la page d'ajout d'un événement, il n'y est pas.
3. Attendu : les trois textes sont pré-remplis (nom, date, heure à l'heure du lieu, lieu, lien), `{mentions}` reste visible. Les aperçus montrent l'image de l'événement recadrée en 4:5 et 9:16.
4. Ajouter la fiche dans « Comptes à mentionner ». Passer le statut (bloc « Interne ») à « Com' en attente ». Enregistrer.
5. Attendu : le statut devient « Programmée ». En rouvrant l'onglet, la liste des publications montre les annonces Mastodon prévues (date à l'heure du lieu, « prévue »).
6. Allonger le texte Mastodon près de 500 caractères puis enregistrer : refus « Le texte Mastodon fait … caractères avec les mentions… » si la mention fait dépasser.
7. Modifier le nom de l'événement, cocher « Régénérer les textes depuis le modèle », enregistrer : les trois textes reprennent le nouveau nom.
8. Éteindre le module : l'onglet disparaît.

### Verifs DB de l'onglet
- `docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_textes.py -q"`
- Dans le shell du lieu : `PreparationCommunication.objects.get(event=...)` existe après la première ouverture de la fiche ; `Publication.objects.filter(event=..., etat="prevue")` après l'enregistrement en « Com' en attente ».

### Test 9 — publication sur Mastodon
1. Redémarrer `lespass_celery`. Module allumé, Mastodon connecté avec un compte de test (test 5).
2. Programmer un événement publié dans 3 jours (test 8, statut « Com' en attente » puis enregistrer) : le post « avant » est prévu tout de suite.
3. Attendre le passage de la tâche (10 minutes au plus), ou lancer dans le shell du lieu : `from reseaux_sociaux.tasks import publier_les_annonces_dues; publier_les_annonces_dues()`.
4. Attendu : le post apparaît sur l'instance, avec l'image de l'événement et les mentions. Dans l'onglet « Réseaux sociaux », la publication est « publiée », avec son lien.
5. Échec : mettre un faux jeton en base (ou révoquer l'application dans l'instance), programmer un autre événement, relancer. Attendu : la publication est en « échec » avec le message (code HTTP), l'événement revient à « Com' en attente ».
6. Archivé : programmer un événement, l'archiver depuis l'action de ligne de la liste, relancer. Attendu : rien ne part, aucune annonce prévue, statut « Com' en attente ».

### Verifs DB de la publication
- `docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_publication.py -q"`
- Dans le shell du lieu : `Publication.objects.filter(etat="publiee").values("url", "traitee_le")`.

### Test 10 — connexion Instagram (en préprod)
1. Vérifier que `INSTAGRAM_APP_ID` et `INSTAGRAM_APP_SECRET` sont dans le `.env`, que l'adresse de retour est déclarée dans la console Meta, et que le compte Instagram du lieu est testeur de l'app (mode développement : « Rôles dans l'application » → « Testeur(se) Instagram », puis accepter l'invitation dans Instagram).
2. Module allumé. « Réseaux sociaux » → « Configuration » → onglet « Instagram » : cliquer « Connecter Instagram ».
3. Sur Instagram, se connecter avec le compte professionnel du lieu, ne désactiver aucune autorisation, valider.
4. Attendu : retour sur la configuration du lieu, message « Compte Instagram connecté. ». L'état dit « Connecté au compte … », le nom du compte et la date d'obtention s'affichent.
5. Refuser l'autorisation sur Instagram (ou recommencer après 15 minutes sur la page d'Instagram) : message d'échec, ou page « Ce lien de connexion Instagram est invalide ou a expiré » si le `state` a expiré.
6. Sans `INSTAGRAM_APP_ID` (dev) : le bouton est grisé, avec la phrase qui explique pourquoi.

### Verifs DB de la connexion Instagram
- `docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_instagram_connexion.py -q"`
- Dans le shell du lieu : `ConfigurationReseauxSociaux.get_solo().instagram_jeton` commence par `gAAAA` (chiffré) ; `instagram_jeton_obtenu_le` est rempli.
- Renouvellement à la main : dans le shell du lieu, mettre `instagram_jeton_obtenu_le` à il y a 31 jours, puis `from reseaux_sociaux.tasks import renouveler_les_jetons_instagram_du_lieu; renouveler_les_jetons_instagram_du_lieu()` : la date d'obtention redevient aujourd'hui (ou `instagram_renouvellement_echoue_le` est rempli si Instagram refuse).

### Test 11 — publication sur Instagram (en préprod, par le mainteneur)
Prérequis : la connexion Instagram du test 10 avec un compte testeur, `lespass_celery` redémarré, et un événement publié avec une image.
1. Post d'une image : programmer l'événement (statut « Com' en attente », enregistrer) avec un post « avant » déjà dû. Lancer `from reseaux_sociaux.tasks import publier_les_annonces_dues; publier_les_annonces_dues()` dans le shell du lieu (ou attendre 10 minutes).
2. Attendu : le post apparaît sur le compte, image recadrée en 4:5, légende avec les mentions. Dans l'onglet « Réseaux sociaux », la publication est « publiée », avec son permalink.
3. Carrousel : ajouter deux ou trois images au carrousel d'un autre événement, recommencer. Attendu : un carrousel, l'image de l'événement en premier.
4. Story : programmer un événement dont la veille est dans le futur proche, ou passer la `date_prevue` d'une story « prévue » dans le passé, relancer. Attendu : la story est visible, sans texte ; le lien enregistré ouvre les stories du compte.
5. Image de remplacement : mettre une « Image du post » dans l'onglet, recommencer un post : c'est elle qui part, pas l'image de l'événement.
6. Le fichier `www/media/reseaux_sociaux/jpeg/<uuid>-1.jpg` existe, et son adresse `https://<domaine du lieu>/media/reseaux_sociaux/jpeg/<uuid>-1.jpg` s'ouvre depuis un navigateur hors du serveur.
7. Répondre aux trois questions de SPEC §10 : un `@nom` dans la légende crée-t-il une vraie mention ? Instagram recadre-t-il les images suivantes du carrousel sur le ratio de la première ? La console Meta accepte-t-elle l'adresse de retour du schéma public ?
8. Échec : déconnecter Instagram (vider `instagram_jeton` dans le shell), programmer une annonce, relancer. Attendu : « échec », message « Instagram n'est pas connecté… », événement en « Com' en attente ».

### Verifs DB de la publication Instagram
- `docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_instagram_publication.py -q"`
- Dans le shell du lieu : `Publication.objects.filter(reseau="instagram").values("format", "etat", "url", "message_d_erreur")`.

### Test 12 — le récap quotidien
1. Module allumé. La veille (ou en changeant les dates en base) : programmer un événement (test 8), laisser partir une annonce Mastodon (test 9) et en faire échouer une autre (faux jeton).
2. Dans le shell du lieu :
   ```python
   from django.utils import timezone
   from BaseBillet.models import Configuration
   from Administration.recap_quotidien import fenetre_de_la_veille, rubriques_de_la_veille
   debut, fin = fenetre_de_la_veille(timezone.now(), Configuration.get_solo().get_tzinfo())
   [r for r in rubriques_de_la_veille(debut, fin, "lespass.tibillet.localhost") if r["cle"].startswith("communication")]
   ```
3. Attendu : « Communication programmée » a une ligne par événement (nom — dates des annonces à l'heure du lieu), qui mène à `/admin/BaseBillet/event/<pk>/change/#preparation_communication` : la fiche s'ouvre directement sur l'onglet « Réseaux sociaux ». « Communication publiée » a une ligne par annonce : la publiée mène au post (ou à l'onglet de l'événement si l'adresse du post est vide), l'échec montre son message et ouvre l'onglet de l'événement.
4. Jeton Instagram : mettre `instagram_renouvellement_echoue_le` à hier dans `ConfigurationReseauxSociaux`, relancer : une ligne « Le jeton Instagram n'a pas pu être renouvelé : reconnectez le compte. » apparaît en tête de « Communication publiée ».
5. Éteindre le module, relancer : les deux rubriques disparaissent.
6. Le récap réel part le lendemain matin, après 7 h (heure du lieu), si la case « Récap du matin » est cochée dans « Envoi des rapports » et qu'il y a au moins un destinataire.

### Verifs DB du récap
- `docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_recap_quotidien.py tests/pytest/test_demo_recap_de_la_veille.py -q"`

### Test 13 — corrections après relecture finale
1. **En cours :** dans le shell du lieu, passer une annonce due à `etat="en_cours"`, puis lancer `publier_les_annonces_dues()`. Attendu : rien ne part ; l'onglet « Réseaux sociaux » de l'événement montre la ligne « En cours ». Réenregistrer l'événement en « Com' en attente » : la ligne reste, et son couple (réseau, moment) n'est pas recréé.
2. **Trop tard :** passer la date d'un événement « Programmée » dans le passé par le shell (`Event.objects.filter(pk=...).update(datetime=...)`), avec une annonce due, puis relancer. Attendu : l'annonce est en « échec », message « Trop tard : l'événement a commencé. », rien n'est parti, l'événement est « Faite ».
3. **Message d'échec :** faire échouer une annonce (faux jeton). Attendu : le message entier s'affiche à la suite de la ligne, dans l'onglet de l'événement.
4. **Image du post sur Mastodon :** mettre une « Image du post » dans l'onglet, programmer : c'est elle qui part en premier sur Mastodon.
5. **Images Instagram :** lieu sans image, événement sans image, « Image du post » et « Image de la story » remplies : la programmation passe. Sans « Image de la story » : message « Instagram demande une image pour la story… ».
6. **Duplication :** dupliquer un événement qui a des créneaux de bénévolat : les enfants dupliqués sont « Pas besoin de com' ».
7. **Configuration :** la page « Réseaux sociaux » → « Configuration » n'a plus de bouton « Supprimer ».
8. **Lignes vides :** un texte avec `{mentions}` sur sa propre ligne et aucune mention : le post publié n'a pas de double ligne vide.

### Verifs DB des corrections
- `docker exec lespass_django bash -c "ulimit -v 8000000; timeout 900 poetry run pytest tests/pytest/test_reseaux_sociaux_*.py -q -p no:randomly"`
- Dans le shell du lieu : `Publication.objects.filter(etat="en_cours").values("event__name", "reseau", "moment", "date_prevue")`.
