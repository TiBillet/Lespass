# Chantier 06 — Mobilizon : plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal :** chaque événement publié d'un lieu a sa copie sur le groupe Mobilizon du lieu, tenue à jour, annulée s'il disparaît avant son début.

**Architecture :** un client GraphQL pur (`reseaux_sociaux/mobilizon.py`, comme `instagram.py`), une couche métier (`reseaux_sociaux/copie_mobilizon.py`) qui connaît les lieux et les événements, et des signaux sur `Event` qui lancent des tâches Celery. La copie est une `Publication` (réseau `mobilizon`, format `evenement`) : liste, onglet, récap et alerte e-mail la montrent déjà.

**Tech Stack :** Django + django-tenants, Celery (`tenant_schemas_celery`), `requests` (pas de `gql`), Fernet (`root_billet.utils`), Unfold.

**Spec :** [CHANTIER-06-mobilizon.md](CHANTIER-06-mobilizon.md) (validée le 2026-11-29). Spec mère : [SPEC.md](SPEC.md).

## Global Constraints

- **Git :** JAMAIS de `Co-Authored-By` ni de mention de Claude/IA. Commit au nom du mainteneur, seulement s'il l'a autorisé pour cette exécution ; jamais de push, merge, rebase. Interdits : `checkout --`, `restore`, `stash`, `reset --hard`, `clean -f`, `branch -D`.
- **Commandes :** toujours `docker exec lespass_django …`. pytest : `docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest -q <fichiers>"`. Jamais la suite complète sans accord. Jamais `makemessages` / `compilemessages`. Jamais `ruff format` sur un fichier existant ; `ruff check` sans `--fix`.
- **Style :** FALC (noms verbeux, commentaires FR puis une ligne EN), pas d'abstraction « au cas où », textes `_()` en français.
- **Une seule migration** pour tout le chantier : `reseaux_sociaux 0003_mobilizon` (la `0002` existe déjà).
- **Portées OAuth exactes :** `write:event:create write:event:update write:media:upload read:user:memberships`.
- **Image :** `MediaInput` = `{"media_uuid": <uuid renvoyé par uploadMedia>}` (pas `mediaId`).
- **Erreurs GraphQL :** une réponse HTTP 200 avec un champ `errors` est un échec (`ErreurMobilizon`).
- **Renouvellement :** `POST /oauth/token`, `grant_type=refresh_token` ; le jeton de renouvellement change à chaque usage, l'ancien devient invalide.
- **Rôles qui peuvent publier :** `CREATOR`, `ADMINISTRATOR`, `MODERATOR` (pas `MEMBER`).
- **Métadonnée de lien :** `{"key": "tibillet:event_uuid", "value": "<uuid>", "type": "STRING"}`.
- **Un événement copiable :** `published` et pas `archived`, pas encore commencé (`datetime > maintenant`), `private=False`, `parent` vide, `is_external=False`.
- **Jamais rien envoyé** à Mobilizon une fois l'événement commencé. Jamais `deleteEvent`.
- **Secrets :** jamais un jeton, un secret ou un code dans un message d'erreur, un log ou la page. Fernet en base.
- **La tâche de synchronisation ne fait jamais `event.save()`.**
- **Instance locale de dev :** navigateur `https://mobilizon.tibillet.localhost`, conteneurs `http://mobilizon:4000`, comptes dans `/home/jonas/TiBillet/dev/mobilizon-docker/comptes_de_test.env`.

## Review Focus

1. **Deux renouvellements en même temps** (tâche des 10 minutes et tâche de synchronisation) : un seul doit appeler `/oauth/token`, l'autre doit relire le nouveau jeton. Test : deux appels à `jeton_mobilizon_valide()`, le second voit un jeton à jour et n'appelle pas le réseau (Task 3).
2. **Un événement archivé après son début** ne doit rien envoyer (pas de `CANCELLED`). Test dans Task 6.
3. **Un double enregistrement rapide** d'un événement neuf ne doit créer qu'une `Publication` Mobilizon. Test dans Task 6.
4. **Une copie déjà présente sur Mobilizon** (métadonnée trouvée) est reprise, pas recréée. Test dans Task 5.
5. **Un changement d'instance** laisse les anciennes copies tranquilles : le signal ne leur envoie rien. Test dans Task 6.

---

### Task 1 : Modèles et migration

**Files :**
- Modify : `reseaux_sociaux/models.py`
- Create : `reseaux_sociaux/migrations/0003_mobilizon.py` (par `makemigrations reseaux_sociaux -n mobilizon`)
- Modify : `TiBillet/settings.py` (noms masqués dans Sentry, réécriture d'adresse en dev)
- Modify : `env_example` (variable de dev)
- Test : `tests/pytest/test_reseaux_sociaux_modeles.py`

**Interfaces — Produces :**
- `ConfigurationReseauxSociaux` : champs `mobilizon_url_instance` (URLField, null), `mobilizon_client_id` (CharField 200, null), `mobilizon_client_secret` (CharField 500, null, chiffré), `mobilizon_jeton` (CharField 2000, null, chiffré), `mobilizon_jeton_de_renouvellement` (CharField 2000, null, chiffré), `mobilizon_jeton_expire_le` (DateTimeField, null), `mobilizon_groupes` (JSONField, default=list), `mobilizon_groupe_choisi` (CharField 50, null), `mobilizon_renouvellement_echoue_le` (DateTimeField, null).
- Méthodes : `get_client_secret_mobilizon()` / `set_client_secret_mobilizon(str)`, `get_jeton_mobilizon()` / `set_jeton_mobilizon(str)`, `get_jeton_de_renouvellement_mobilizon()` / `set_jeton_de_renouvellement_mobilizon(str)` (même patron que `get_jeton_mastodon`), `mobilizon_est_connecte() -> bool` (instance + jeton de renouvellement + groupe choisi), `groupe_mobilizon_choisi() -> dict | None` (l'élément de `mobilizon_groupes` dont `id_du_groupe` == `mobilizon_groupe_choisi`).
- Chaque élément de `mobilizon_groupes` : `{"id_du_groupe": str, "nom": str, "nom_d_utilisateur": str, "id_du_profil": str, "role": str}`.
- `Publication` : `RESEAU_MOBILIZON = "mobilizon"`, `FORMAT_EVENEMENT = "evenement"` (ajoutés aux choix), champs `image_envoyee` (CharField 500, blank), `mise_a_jour_le` (DateTimeField, null), `annulee_sur_le_reseau` (BooleanField, default False).
- `settings.MOBILIZON_ADRESSE_INTERNE_EN_DEV` : dict `{adresse publique: adresse interne}`, lu depuis la variable d'environnement `MOBILIZON_ADRESSE_INTERNE_EN_DEV` au format `https://mobilizon.tibillet.localhost=http://mobilizon:4000`, vide si `DEBUG` est faux.
- Sentry : ajouter `refresh_token`, `refreshToken`, `accessToken`, `variables`, `jeton_de_renouvellement`, `mobilizon_jeton`, `mobilizon_jeton_de_renouvellement`, `mobilizon_client_secret`, `client_secret_mobilizon` à `noms_des_variables_masquees_dans_sentry`.

- [ ] **Step 1 : tests qui échouent** dans `test_reseaux_sociaux_modeles.py` :
  - `test_les_secrets_mobilizon_sont_chiffres_en_base` : après `set_*`, le champ en base ≠ la valeur, `get_*` rend la valeur (client secret, jeton, jeton de renouvellement).
  - `test_mobilizon_n_est_connecte_qu_avec_un_groupe_choisi` : instance + jeton de renouvellement sans groupe → `False` ; avec `mobilizon_groupe_choisi` → `True`.
  - `test_le_groupe_choisi_se_lit_dans_la_liste` : `mobilizon_groupes=[{…"id_du_groupe": "4"…}]`, `mobilizon_groupe_choisi="4"` → `groupe_mobilizon_choisi()["id_du_groupe"] == "4"` ; groupe absent de la liste → `None`.
  - `test_publication_accepte_mobilizon_et_evenement` : une `Publication(reseau="mobilizon", format="evenement")` passe `full_clean()`.
- [ ] **Step 2 :** lancer, voir échouer (`AttributeError`).
- [ ] **Step 3 :** écrire les champs, méthodes, réglages ; `makemigrations reseaux_sociaux -n mobilizon` ; `migrate_schemas`.
- [ ] **Step 4 :** tests verts ; `manage.py check` ; `makemigrations --check --dry-run` → « No changes detected ».
- [ ] **Step 5 :** commit `feat(reseaux_sociaux): modèles Mobilizon`.

---

### Task 2 : Le client GraphQL `reseaux_sociaux/mobilizon.py`

Le module ne connaît ni les lieux ni les événements : il reçoit des valeurs, il renvoie des valeurs (même règle que `instagram.py`).

**Files :**
- Create : `reseaux_sociaux/mobilizon.py`
- Test : `tests/pytest/test_reseaux_sociaux_mobilizon_client.py` (sans base, `requests` simulé)

**Interfaces — Produces :**
- `class ErreurMobilizon(Exception)`.
- `PORTEES = "write:event:create write:event:update write:media:upload read:user:memberships"`, `SEL_DE_SIGNATURE = "reseaux_sociaux.mobilizon"`, `ROLES_QUI_PEUVENT_PUBLIER = ("CREATOR", "ADMINISTRATOR", "MODERATOR")`, `CLE_DE_LA_METADONNEE = "tibillet:event_uuid"`.
- `adresse_pour_le_serveur(url_instance: str) -> str` : applique `settings.MOBILIZON_ADRESSE_INTERNE_EN_DEV`, sinon renvoie l'adresse telle quelle. Toutes les fonctions ci-dessous appellent le serveur par elle ; l'adresse d'autorisation (navigateur) ne l'utilise pas.
- `appeler_graphql(url_instance, requete, variables, jeton) -> dict` : POST JSON sur `/api`, `Authorization: Bearer`. Lève `ErreurMobilizon` si HTTP ≠ 200, si `errors` est présent (message = les `message` des erreurs), ou si `requests` échoue (re-levée `from None`, sans l'adresse ni les variables).
- `enregistrer_l_app(url_instance, nom, adresse_de_retour, site) -> tuple[str, str]` : `(client_id, client_secret)`.
- `adresse_d_autorisation(url_instance, client_id, adresse_de_retour, uuid_du_lieu) -> str` : `/oauth/authorize?client_id=…&redirect_uri=…&scope=PORTEES&state=<signé>&response_type=code`.
- `lire_le_lieu_depuis_l_etat(state) -> str` : `signing.loads(..., salt=SEL_DE_SIGNATURE, max_age=900)`.
- `echanger_le_code(url_instance, client_id, client_secret, code, adresse_de_retour) -> dict` et `renouveler_le_jeton(url_instance, client_id, client_secret, jeton_de_renouvellement) -> dict` : `{"jeton": str, "jeton_de_renouvellement": str, "expire_le": datetime}`.
- `lire_les_groupes(url_instance, jeton) -> list[dict]` : les adhésions dont le rôle est dans `ROLES_QUI_PEUVENT_PUBLIER`, au format de `mobilizon_groupes` (Task 1).
- `envoyer_une_image(url_instance, jeton, chemin_de_l_image, nom) -> str` : `uploadMedia` en multipart (`data={"query", "variables": json.dumps({"name": nom, "file": "image1"})}`, `files={"image1": (nom, octets, type)}`) ; renvoie l'`uuid` du média.
- `creer_l_evenement(url_instance, jeton, contenu: dict) -> dict` et `modifier_l_evenement(url_instance, jeton, identifiant, contenu: dict) -> dict` : `{"identifiant": str, "url": str}`. `contenu` a déjà les clés GraphQL (`title`, `description`, `beginsOn`, …, `metadata`).
- `annuler_l_evenement(url_instance, jeton, identifiant) -> None` : `updateEvent(eventId, status: CANCELLED)`.
- `chercher_la_copie(url_instance, jeton, nom_d_utilisateur_du_groupe, uuid_tibillet) -> dict | None` : parcourt les événements du groupe (`group(preferredUsername) { organizedEvents { elements { id url metadata { key value } } } }`) et renvoie `{"identifiant", "url"}` de celui dont la métadonnée vaut `uuid_tibillet`. **Requête à vérifier d'abord sur l'instance locale** (Step 0).

- [ ] **Step 0 :** vérifier sur l'instance locale la requête de `chercher_la_copie` (avec la portée `read:user:memberships` seule, puis si refusée chercher la portée dans la liste du §4 de la spec) ; noter la requête qui marche dans la docstring.
- [ ] **Step 1 : tests qui échouent** :
  - `test_une_reponse_avec_errors_leve_une_erreur_mobilizon` : HTTP 200 + `{"data": {"createEvent": null}, "errors": [{"message": "Organizer profile doesn't have permission…"}]}` → `ErreurMobilizon` dont le message contient « permission ».
  - `test_une_erreur_reseau_ne_divulgue_ni_jeton_ni_adresse` : `requests.post` lève `ConnectionError("…jeton-secret…")` → le message de `ErreurMobilizon` ne contient pas « jeton-secret », `__cause__` est `None`.
  - `test_l_adresse_d_autorisation_porte_les_portees_et_un_etat_signe` : `scope == PORTEES`, `response_type == "code"`, `lire_le_lieu_depuis_l_etat(state) == uuid`.
  - `test_un_etat_instagram_est_refuse` : un `state` signé avec le sel Instagram → `signing.BadSignature`.
  - `test_le_renouvellement_rend_le_nouveau_jeton_de_renouvellement` : `/oauth/token` simulé → `jeton_de_renouvellement` = la nouvelle valeur ; `grant_type == "refresh_token"` envoyé.
  - `test_lire_les_groupes_ecarte_les_simples_membres` : réponse avec un `ADMINISTRATOR` et un `MEMBER` → un seul groupe, avec `id_du_profil` = `actor.id`.
  - `test_l_image_part_en_multipart_avec_media_uuid` : `files` contient `image1`, `variables` vaut `{"name": …, "file": "image1"}` ; renvoie l'`uuid`.
  - `test_en_dev_le_serveur_appelle_l_adresse_interne` : `override_settings(MOBILIZON_ADRESSE_INTERNE_EN_DEV={"https://mobilizon.tibillet.localhost": "http://mobilizon:4000"})` → l'appel part vers `http://mobilizon:4000/api`.
- [ ] **Step 2 :** lancer, voir échouer.
- [ ] **Step 3 :** écrire le module (patron : `instagram.py`, `_appeler_instagram`).
- [ ] **Step 4 :** tests verts, `ruff check reseaux_sociaux/mobilizon.py`.
- [ ] **Step 5 :** commit `feat(reseaux_sociaux): client GraphQL Mobilizon`.

---

### Task 3 : Le jeton valide, sous verrou

**Files :**
- Create : `reseaux_sociaux/copie_mobilizon.py`
- Test : `tests/pytest/test_reseaux_sociaux_mobilizon_copie.py` (`FastTenantTestCase`, schéma `test_reseaux_sociaux_mobilizon_copie`)

**Interfaces — Produces :**
- `MARGE_AVANT_EXPIRATION = timedelta(minutes=5)`.
- `jeton_mobilizon_valide() -> str` : dans `transaction.atomic()`, relit `ConfigurationReseauxSociaux.objects.select_for_update().get(pk=1)` (jamais `get_solo()`), renvoie le jeton si `mobilizon_jeton_expire_le > maintenant + MARGE`, sinon appelle `renouveler_le_jeton`, enregistre les trois champs par `save(update_fields=[…])` et renvoie le nouveau jeton. Un refus : écrit `mobilizon_renouvellement_echoue_le` (`save(update_fields=…)`) puis lève `ErreurMobilizon`.

- [ ] **Step 1 : tests qui échouent** :
  - `test_un_jeton_encore_valide_n_appelle_pas_le_reseau` : expire dans 1 h → pas d'appel à `renouveler_le_jeton`.
  - `test_un_jeton_expire_est_renouvele_et_les_deux_jetons_remplaces` : expire il y a 1 min → `renouveler_le_jeton` appelé une fois ; en base, jeton et jeton de renouvellement = les nouvelles valeurs, `mobilizon_jeton_expire_le` = la nouvelle date.
  - `test_le_second_appel_relit_le_jeton_deja_renouvele` : deux appels successifs, le premier renouvelle → le second n'appelle pas le réseau (Review Focus 1).
  - `test_un_refus_note_la_date_et_leve` : `renouveler_le_jeton` lève `ErreurMobilizon` → `mobilizon_renouvellement_echoue_le` rempli, `ErreurMobilizon` levée.
- [ ] **Step 2–4 :** échouer, écrire, verts.
- [ ] **Step 5 :** commit `feat(reseaux_sociaux): jeton Mobilizon renouvelé sous verrou`.

---

### Task 4 : Connecter Mobilizon (admin + retour OAuth)

**Files :**
- Modify : `Administration/admin/reseaux_sociaux.py` (onglet « Mobilizon », bouton, menu du groupe, `connecter_mobilizon`, `save_model`)
- Modify : `reseaux_sociaux/views.py` (`RetourMobilizonViewSet`)
- Modify : `TiBillet/urls_tenants.py` (route `reseaux-sociaux/mobilizon/retour/`)
- Modify : `reseaux_sociaux/copie_mobilizon.py` (`copier_les_evenements_a_venir()`)
- Test : `tests/pytest/test_reseaux_sociaux_mobilizon_connexion.py`

**Interfaces :**
- Consumes : Task 2 (`enregistrer_l_app`, `adresse_d_autorisation`, `lire_le_lieu_depuis_l_etat`, `echanger_le_code`, `lire_les_groupes`), Task 1.
- Produces :
  - `adresse_de_retour_mobilizon() -> str` : `https://<domaine principal du lieu courant>/reseaux-sociaux/mobilizon/retour/` (dans `reseaux_sociaux/views.py` ou `copie_mobilizon.py`).
  - `l_evenement_est_copiable(event, maintenant) -> bool` (dans `copie_mobilizon.py`, règle des Global Constraints).
  - `copier_les_evenements_a_venir() -> int` : crée une `Publication` Mobilizon due maintenant pour chaque événement copiable sans `Publication` Mobilizon ; renvoie le nombre.
- Admin : fieldset « Mobilizon » : `mobilizon_url_instance`, `mobilizon_groupe_choisi` (menu dont les choix viennent de `mobilizon_groupes`), lecture seule « État de la connexion » et bouton « Connecter Mobilizon » (désactivé sans adresse d'instance). `save_model` : si `mobilizon_url_instance` change → vide `client_id`, secret, jetons, groupes, groupe choisi. **Ne jamais écrire les champs de jetons** autrement (pas dans le formulaire).
- `connecter_mobilizon` (route admin `connecter-mobilizon/`) : enregistre l'app si `mobilizon_client_id` est vide, puis redirige vers `adresse_d_autorisation`. Le `redirect_uri` de l'app est enregistré ; si l'adresse de retour actuelle diffère, l'app est réenregistrée.
- `RetourMobilizonViewSet.list` : `state` vérifié contre le lieu courant (400 sinon), code échangé, jetons enregistrés (`save(update_fields=…)`), groupes lus ; un seul groupe → choisi d'office ; puis `copier_les_evenements_a_venir()` si un groupe est choisi ; redirection vers la configuration avec `?mobilizon=connecte` ou `?mobilizon=echec`.

- [ ] **Step 1 : tests qui échouent** :
  - `test_connecter_enregistre_l_app_une_seule_fois_puis_redirige` : deux clics → `enregistrer_l_app` appelé une fois ; `Location` commence par l'instance + `/oauth/authorize`.
  - `test_le_retour_enregistre_les_jetons_chiffres_et_choisit_le_seul_groupe`.
  - `test_le_retour_avec_le_state_d_un_autre_lieu_est_refuse` : 400, `echanger_le_code` non appelé.
  - `test_plusieurs_groupes_laissent_le_choix_au_lieu` : `mobilizon_groupe_choisi` vide, le menu propose les deux.
  - `test_changer_d_instance_efface_l_app_les_jetons_et_le_groupe`.
  - `test_la_page_n_affiche_jamais_le_secret_ni_les_jetons`.
  - `test_la_connexion_copie_les_evenements_a_venir` : un événement publié futur, un passé, un privé, un sous-événement → une seule `Publication` Mobilizon créée.
- [ ] **Step 2–4 :** échouer, écrire, verts. Vérifier `manage.py check`.
- [ ] **Step 5 :** commit `feat(reseaux_sociaux): connexion Mobilizon par OAuth`.

---

### Task 5 : Créer la copie (publication)

**Files :**
- Modify : `reseaux_sociaux/copie_mobilizon.py` (`contenu_de_la_copie`, `publier_la_copie_mobilizon`)
- Modify : `reseaux_sociaux/publication.py` (`publier_une_annonce` : branche Mobilizon **avant** `event.preparation_communication` et `texte_final` ; alerte e-mail étendue au format `evenement`)
- Test : `tests/pytest/test_reseaux_sociaux_mobilizon_copie.py`

**Interfaces — Produces :**
- `contenu_de_la_copie(event, id_du_profil, id_du_groupe, uuid_du_media) -> dict` : clés GraphQL selon le tableau du §5.3 de la spec (`organizerActorId`, `attributedToId`, `title`, `description`, `beginsOn`, `endsOn` si rempli, `physicalAddress` si adresse, `geom` si coordonnées, `picture` si média, `tags`, `visibility: "PUBLIC"`, `status: "CONFIRMED"`, `draft: False`, `joinOptions: "EXTERNAL"`, `externalParticipationUrl: event.full_url`, `metadata: [CLE_DE_LA_METADONNEE…]`).
- `publier_la_copie_mobilizon(publication) -> None` : appelé par `publier_une_annonce` après la prise en « En cours ». Jeton par `jeton_mobilizon_valide()`. Cherche d'abord la copie (`chercher_la_copie`) : trouvée → `modifier_l_evenement`, sinon envoie l'image (`event.get_img()`, si présente) puis `creer_l_evenement`. Succès : `publiee`, `url`, `identifiant_sur_le_reseau`, `image_envoyee` = nom du fichier, `traitee_le`. Échec (`ErreurMobilizon`) : `echec` + message, **sans toucher `statut_communication`**, puis `prevenir_les_admins_si_le_post_d_annonce_echoue`.
- Dans `publier_une_annonce` : pour Mobilizon, la règle « Trop tard » reste (événement commencé → échec sans appel) ; la règle « dépublié ou archivé » ne remet pas le statut de com' à « Com' à faire » pour une `Publication` Mobilizon (elle passe la `Publication` en échec « L'événement n'est plus publié »).

- [ ] **Step 1 : tests qui échouent** :
  - `test_le_contenu_suit_le_tableau_de_la_spec` : `title`, `beginsOn` ISO, `joinOptions == "EXTERNAL"`, `externalParticipationUrl == event.full_url`, `metadata[0]["value"] == str(event.uuid)`, `physicalAddress["geom"] == "<longitude>;<latitude>"`.
  - `test_sans_adresse_ni_fin_ni_image_les_champs_sont_omis`.
  - `test_sans_description_la_description_courte_est_echappee_en_html` : `short_description="a < b"` → `"<p>a &lt; b</p>"`.
  - `test_la_copie_est_creee_avec_l_image_et_publiee` : `creer_l_evenement` et `envoyer_une_image` simulés → `Publication` « publiée », `identifiant_sur_le_reseau`, `url`, `image_envoyee`.
  - `test_une_copie_deja_presente_est_reprise_pas_recreee` : `chercher_la_copie` rend `{"identifiant": "7", …}` → `modifier_l_evenement` appelé, `creer_l_evenement` jamais (Review Focus 4).
  - `test_un_echec_ne_touche_pas_le_statut_de_com_et_previent_les_admins` : statut « Programmée » inchangé, `send_email_generique` appelé une fois.
  - `test_une_copie_mobilizon_n_a_pas_besoin_de_preparation` : événement sans `PreparationCommunication` → publiée.
- [ ] **Step 2–4 :** échouer, écrire, verts ; relancer `tests/pytest/test_reseaux_sociaux_*.py` (non-régression Instagram / Mastodon).
- [ ] **Step 5 :** commit `feat(reseaux_sociaux): copie des événements sur Mobilizon`.

---

### Task 6 : Suivre l'événement (signaux, mise à jour, annulation)

**Files :**
- Create : `reseaux_sociaux/signals.py` (`post_save` et `pre_delete` sur `BaseBillet.Event`)
- Modify : `reseaux_sociaux/apps.py` (`ready()` : `import reseaux_sociaux.signals`, import à effet de bord)
- Modify : `reseaux_sociaux/tasks.py` (`@app.task synchroniser_la_copie_mobilizon(uuid_de_l_evenement)`, `@app.task annuler_l_evenement_mobilizon(url_instance, identifiant)`)
- Modify : `reseaux_sociaux/copie_mobilizon.py` (`synchroniser_la_copie(event)`)
- Modify : `reseaux_sociaux/programmation.py` (`synchroniser_les_publications` ne supprime jamais une `Publication` Mobilizon : filtre `reseau__in=[instagram, mastodon]`)
- Test : `tests/pytest/test_reseaux_sociaux_mobilizon_suivi.py`

**Interfaces — Produces :**
- Signal `post_save` : si module allumé, Mobilizon connecté et `transaction.on_commit` → `synchroniser_la_copie_mobilizon.delay(str(event.uuid))`. Rien d'autre dans le signal (pas d'appel réseau).
- `synchroniser_la_copie(event)` :
  - événement commencé → rien ;
  - pas de `Publication` Mobilizon et événement copiable → en crée une due maintenant (dans une transaction avec `select_for_update` sur l'événement, pour Review Focus 3) ;
  - `Publication` en échec et événement copiable → la repasse en « prévue », due maintenant ;
  - `Publication` publiée, hôte de son `url` ≠ instance actuelle → rien (Review Focus 5) ;
  - publiée et copiable → `modifier_l_evenement` (image renvoyée seulement si `nom du fichier ≠ image_envoyee`), `mise_a_jour_le`, `message_d_erreur` vidé, `annulee_sur_le_reseau=False` ;
  - publiée et plus copiable (dépublié, archivé, privé) → `annuler_l_evenement`, `annulee_sur_le_reseau=True`.
  - Écritures par `save(update_fields=…)` sur la `Publication`, jamais `event.save()`.
  - Échec d'une mise à jour : `message_d_erreur` rempli, état inchangé, l'erreur remonte (la tâche Celery la réessaie).
- `synchroniser_la_copie_mobilizon` : `autoretry_for=(ErreurMobilizon,)`, `max_retries=3`, `retry_backoff=True`. Elle n'appelle **jamais** `creer_l_evenement` (la création reste à la tâche des annonces).
- Signal `pre_delete` : lit l'`url` d'instance et l'`identifiant_sur_le_reseau` de la `Publication` Mobilizon publiée, si l'événement n'a pas commencé ; `on_commit` → `annuler_l_evenement_mobilizon.delay(…)`. Son échec ne va que dans Sentry.

- [ ] **Step 1 : tests qui échouent** (`.delay` remplacé par l'appel direct, `transaction.on_commit` exécuté par `self.captureOnCommitCallbacks(execute=True)`) :
  - `test_publier_un_evenement_cree_une_publication_mobilizon_due`.
  - `test_deux_enregistrements_ne_creent_qu_une_publication` (Review Focus 3).
  - `test_renommer_met_a_jour_la_meme_copie` : `modifier_l_evenement(… identifiant="5" …)` avec le nouveau `title` ; image non renvoyée.
  - `test_changer_d_image_renvoie_l_image`.
  - `test_archiver_avant_le_debut_annule` / `test_archiver_apres_le_debut_n_envoie_rien` (Review Focus 2).
  - `test_supprimer_l_evenement_annule_la_copie`.
  - `test_une_copie_d_une_autre_instance_n_est_pas_touchee` (Review Focus 5).
  - `test_passer_en_pas_besoin_ne_supprime_pas_la_publication_mobilizon`.
  - `test_un_echec_de_mise_a_jour_garde_publiee_et_note_le_message`.
  - `test_le_signal_ne_fait_rien_module_eteint_ou_mobilizon_deconnecte`.
- [ ] **Step 2–4 :** échouer, écrire, verts ; `ruff check reseaux_sociaux/signals.py reseaux_sociaux/apps.py` (sans `--fix`) ; `manage.py check`.
- [ ] **Step 5 :** commit `feat(reseaux_sociaux): la copie Mobilizon suit l'événement`.

---

### Task 7 : Renouvellement quotidien, récap et affichages

**Files :**
- Modify : `reseaux_sociaux/tasks.py` (`renouveler_les_jetons_mobilizon_du_lieu()`, `renouveler_les_jetons_mobilizon()`)
- Modify : `TiBillet/celery.py` (`cron_renouveler_les_jetons_mobilizon`, 4 h 15 UTC)
- Modify : `Administration/recap_quotidien.py` (`_rubrique_communication_publiee` : ligne « Le jeton Mobilizon n'a pas pu être renouvelé : reconnectez Mobilizon. »)
- Modify : `Administration/admin/reseaux_sociaux.py` (liste des publications de l'onglet et `PublicationAdmin` : message d'erreur affiché aussi sur une publication « publiée » ; « annulée sur Mobilizon » si `annulee_sur_le_reseau`)
- Test : `tests/pytest/test_reseaux_sociaux_mobilizon_suivi.py`, `tests/pytest/test_recap_quotidien.py`

**Interfaces :** `renouveler_les_jetons_mobilizon_du_lieu()` appelle `jeton_mobilizon_valide()` en forçant le renouvellement (paramètre `forcer: bool = False` ajouté à `jeton_mobilizon_valide`), pour tout lieu où `mobilizon_est_connecte()`.

- [ ] **Step 1 : tests qui échouent** :
  - `test_le_renouvellement_quotidien_renouvelle_meme_un_jeton_valide`.
  - `test_un_lieu_deconnecte_n_est_pas_renouvele`.
  - `test_le_recap_signale_le_renouvellement_mobilizon_rate`.
  - `test_l_onglet_affiche_l_erreur_d_une_copie_publiee` / `test_l_onglet_dit_annulee_sur_mobilizon`.
- [ ] **Step 2–4 :** échouer, écrire, verts.
- [ ] **Step 5 :** commit `feat(reseaux_sociaux): renouvellement Mobilizon et affichages`.

---

### Task 8 : Bout en bout sur l'instance locale, CHANGELOG, doc

**Files :**
- Create : `CHANGELOG/2026-11-29-mobilizon.md` (Quoi / Pourquoi / Migration `reseaux_sociaux 0003_mobilizon` / Fichiers / Comment tester / Mise en route)
- Modify : `TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/INDEX.md` (statut du chantier 06)

- [ ] **Step 1 :** `.env` de dev : `MOBILIZON_ADRESSE_INTERNE_EN_DEV=https://mobilizon.tibillet.localhost=http://mobilizon:4000` ; redémarrer le serveur du mainteneur (pane byobu, `rsp`) et `lespass_celery`.
- [ ] **Step 2 :** sur `https://lespass.tibillet.localhost/admin/` : module allumé, onglet « Mobilizon », adresse `https://mobilizon.tibillet.localhost`, « Connecter Mobilizon », se connecter avec le compte admin de `comptes_de_test.env`, autoriser. Attendu : retour « connecté », groupe « Groupe du lieu de test » choisi.
- [ ] **Step 3 :** publier un événement futur avec image et adresse ; lancer `publier_les_annonces_dues()` dans le shell du lieu. Attendu : l'événement sur `https://mobilizon.tibillet.localhost/@lieudetest`, avec image, adresse, lien de participation vers Lespass, métadonnée `tibillet:event_uuid`.
- [ ] **Step 4 :** renommer l'événement → la même copie renommée ; archiver → « Annulé » sur Mobilizon ; archiver un événement passé → rien.
- [ ] **Step 5 :** CHANGELOG, INDEX ; lancer `tests/pytest/test_reseaux_sociaux_*.py` ; commit `docs(reseaux_sociaux): chantier 06 Mobilizon`.

---

### Task 9 : Créer le groupe Mobilizon depuis Lespass

Ajoutée le 2026-11-29 (souhait de l'équipe Kaihuri). Spec §5.2 bis.

**Files :**
- Modify : `reseaux_sociaux/mobilizon.py` (`PORTEES` + `write:group:create`, `creer_un_groupe`)
- Modify : `Administration/admin/reseaux_sociaux.py` (bouton « Créer le groupe », route admin `creer-groupe-mobilizon/`, aide du champ de l'instance)
- Modify : `reseaux_sociaux/copie_mobilizon.py` (`creer_le_groupe_du_lieu()`, `identifiant_de_groupe_depuis_le_nom(nom) -> str`)
- Test : `tests/pytest/test_reseaux_sociaux_mobilizon_client.py`, `tests/pytest/test_reseaux_sociaux_mobilizon_connexion.py`

**Interfaces — Produces :**
- `creer_un_groupe(url_instance, jeton, nom_d_utilisateur, nom, resume, adresse: dict | None) -> dict` : `createGroup(preferredUsername, name, summary, physicalAddress)` ; renvoie `{"id_du_groupe", "nom_d_utilisateur"}`. Un nom déjà pris (`errors`) lève `ErreurMobilizon`.
- `identifiant_de_groupe_depuis_le_nom(nom) -> str` : minuscules, sans accents, lettres/chiffres/`_` seulement, 60 caractères au plus.
- `creer_le_groupe_du_lieu() -> str` : crée le groupe (jeton par `jeton_mobilizon_valide()`), relit `lire_les_groupes`, enregistre `mobilizon_groupes` et `mobilizon_groupe_choisi` (`save(update_fields=…)`), appelle `copier_les_evenements_a_venir()`, renvoie l'id du groupe. Identifiant déjà pris : un second essai avec le suffixe `_tibillet`, puis l'erreur.
- Admin : le bouton n'apparaît que si Mobilizon a un jeton de renouvellement et aucun groupe où publier. Route POST, `csrf_protect`, droits d'admin du lieu.

- [ ] **Step 1 : tests qui échouent** :
  - `test_les_portees_permettent_de_creer_un_groupe` : `"write:group:create" in PORTEES.split()`.
  - `test_l_identifiant_du_groupe_est_tire_du_nom` : « La Raffinerie — Savanna » → `la_raffinerie_savanna`.
  - `test_creer_un_groupe_envoie_le_nom_et_l_adresse` (client, `requests` simulé).
  - `test_creer_le_groupe_du_lieu_le_choisit_et_copie_les_evenements`.
  - `test_un_identifiant_pris_reessaie_avec_le_suffixe`.
  - `test_le_bouton_n_apparait_que_sans_groupe`.
- [ ] **Step 2 :** sur l'instance locale, créer un groupe par la route admin (compte de `comptes_de_test.env`) et vérifier qu'il apparaît sur `https://mobilizon.tibillet.localhost`.
- [ ] **Step 3–4 :** échouer, écrire, verts.
- [ ] **Step 5 :** commit `feat(reseaux_sociaux): créer le groupe Mobilizon depuis Lespass`.
