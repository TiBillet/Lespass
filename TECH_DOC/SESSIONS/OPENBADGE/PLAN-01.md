# OPENBADGE chantier 01 — Plan d'implémentation

> **Pour les agents :** exécuter tâche par tâche (superpowers:executing-plans). Les étapes
> utilisent des cases `- [ ]`. **Aucune opération git d'écriture** : le mainteneur commit.
> À la fin de chaque tâche, noter un message de commit proposé dans le rapport, rien de plus.

**Objectif :** des badges par lieu, donnés à la main, automatiquement ou sur demande,
poussés vers Brevo (listes) et Ghost (étiquettes), visibles dans l'admin, « Mon compte » et
le planning public des bénévoles.

**Architecture :** une app de lieu `openbadge` (3 modèles, un service, une tâche Celery, des
signaux). Les 5 sources portent un M2M `badges_a_donner`. Un seul point lance l'envoi
Brevo/Ghost : le `post_save` (création) d'`AttributionDeBadge`.

**Stack :** Django + django-tenants, Unfold, HTMX, Celery, `sib_api_v3_sdk` 7.6.0.

**Spec :** `TECH_DOC/SESSIONS/OPENBADGE/SPEC.md` (à lire avant toute tâche).

## Contraintes globales

- `openbadge` va dans `TENANT_APPS` seulement (`TiBillet/settings.py`, après `'reseaux_sociaux'`).
- Droits : `is_superuser or is_current_tenant_admin()` ; dans l'admin, `TenantAdminPermissionWithRequest`. Jamais `is_staff`.
- Aucun nom réutilisé de la badgeuse : pas de route `badge`, action « Mon compte » = `openbadges`.
- Textes `_()` en français. Pas de `makemessages` / `compilemessages`.
- FALC : commentaires FR puis EN, `LOCALISATION`, noms verbeux. `ruff check --fix` + `ruff format` sur les fichiers **neufs** seulement.
- Tests : skill `tibillet-test`. `make test ARGS="<fichier>"`, sous `ulimit -v 8000000; timeout 600`. Jamais la suite complète sans accord.
- Tout ce qui attribue un badge depuis une source passe par `transaction.on_commit` (spec §5.3).
- Rien ne s'affiche quand `Configuration.module_openbadge` est `False`.

## Points de vigilance (non couverts par une tâche isolée)

1. Billet créé en caisse ou dans l'admin : la réservation est enregistrée **avant** ses billets → test Tâche 3 qui crée les billets après.
2. Adhésion avec `user=None` (caisse, Fedow) → aucune erreur, aucun badge (Tâche 2).
3. Brevo sans clé, Ghost non configuré → la tâche ne fait rien, sans erreur (Tâche 2).
4. Clic répété sur « Je veux ce badge » ou sur le rattrapage → pas de doublon (Tâches 5 et 6).
5. Module éteint → aucun champ, menu, inline, pastille ni rubrique (Tâches 4, 6, 7).

---

### Tâche 1 : app, modèles, champs, migrations

**Fichiers :**
- Créer : `openbadge/__init__.py`, `openbadge/apps.py`, `openbadge/models.py`, `openbadge/migrations/0001_initial.py`
- Modifier : `TiBillet/settings.py` (TENANT_APPS), `BaseBillet/models.py` (`Configuration.module_openbadge`, `BrevoConfig.brevo_folder_id`, `Product.badges_a_donner`, `Event.badges_a_donner`), `booking/models.py` (`TacheBenevole`, `PlanningBenevole`, `Resource` : `badges_a_donner`)
- Migrations : `makemigrations openbadge BaseBillet booking` dans le conteneur, puis `migrate_schemas`
- Test : `tests/pytest/test_openbadge_modeles.py`

**Produit :** `openbadge.models.Badge`, `AttributionDeBadge` (constantes d'origine `ADMIN, DEMANDE, ADHESION, BILLET, BENEVOLAT, RESSOURCE` = `'AD','DE','AH','BI','BE','RE'`), `DemandeDeBadge` (`EN_ATTENTE, ACCEPTEE, REFUSEE` = `'EA','AC','RF'`). Champs et contraintes : spec §5.1. `related_name` des M2M : `produits`, `evenements`, `taches_benevoles`, `plannings_benevoles`, `ressources`.

- [ ] Écrire les tests : `test_module_openbadge_defaut_false` (lit le défaut du champ), `test_une_seule_attribution_par_badge_et_personne` (IntegrityError), `test_une_seule_demande_en_attente_par_badge_et_personne` (IntegrityError ; une seconde demande est permise si la première est `REFUSEE`), `test_couleur_refuse_un_format_invalide` (`full_clean` sur `"rouge"` lève ValidationError).
- [ ] Les lancer : échec (module absent).
- [ ] Écrire l'app et les champs, générer et appliquer les migrations.
- [ ] Relancer : PASS. `manage.py check` sans erreur.

### Tâche 2 : le service d'attribution et l'envoi Brevo/Ghost

**Fichiers :**
- Créer : `openbadge/services.py`, `openbadge/tasks.py`, `openbadge/signals.py` (le receveur d'`AttributionDeBadge` ; branché dans `apps.py` `ready()`)
- Test : `tests/pytest/test_openbadge_attribution.py`

**Produit :**
- `attribuer_un_badge(user, badge, origine, detail_de_l_origine="", attribue_par=None) -> AttributionDeBadge | None` (None si module éteint ou `user` None ; `get_or_create`).
- `attribuer_les_badges_de(objet_source, user, origine, detail_de_l_origine) -> int` (nombre de badges **nouvellement** donnés).
- Tâche Celery `envoyer_le_badge_vers_brevo_et_ghost(uuid_de_l_attribution: str)` : spec §5.4. Ghost via `BaseBillet.tasks.send_to_ghost_email(email, nom, etiquettes_en_plus=[badge.nom])` appelé directement (pas `.delay`). Brevo : dossier « TiBillet » (`ContactsApi.create_folder(CreateUpdateFolder(name="TiBillet"))`), liste (`create_list(CreateList(name=badge.nom, folder_id=…))`), créés dans un `transaction.atomic()` sous `select_for_update` (BrevoConfig puis Badge), `save(update_fields=…)` ; puis `create_contact(CreateContact(email=…, list_ids=[…], update_enabled=True))`.
- Receveur `post_save` d'`AttributionDeBadge` (`created=True`) → `transaction.on_commit(lambda: envoyer_le_badge_vers_brevo_et_ghost.delay(str(uuid)))`.

- [ ] Tests : `test_attribuer_cree_une_ligne`, `test_attribuer_deux_fois_ne_cree_qu_une_ligne`, `test_module_eteint_rien_n_est_attribue`, `test_user_none_rien_n_est_attribue`, `test_la_creation_programme_l_envoi_apres_commit` (`django_capture_on_commit_callbacks` + mock de `.delay`), `test_brevo_cree_dossier_et_liste_une_seule_fois` (SDK simulé : deux attributions du même badge → `create_folder` 1 fois, `create_list` 1 fois, `create_contact` 2 fois avec `update_enabled=True`), `test_ghost_recoit_l_etiquette_du_badge`, `test_sans_cle_brevo_ni_ghost_la_tache_ne_fait_rien`.
- [ ] Échec, puis code, puis PASS.

### Tâche 3 : les quatre sources automatiques

**Fichiers :**
- Modifier : `BaseBillet/triggers.py` (`demander_les_taches_d_une_adhesion_payee` : enregistrer en `on_commit` l'attribution des badges de `adhesion.price.product`), `openbadge/signals.py` (receveurs `post_save` de `Reservation`, `InscriptionBenevole`, `Booking`)
- Test : `tests/pytest/test_openbadge_sources.py`

**Consomme :** `attribuer_les_badges_de`. Statuts acquis : `Reservation` `P, PE, PN, V, FA` ; `Booking` `PA, FU, FR`. Origines : `ADHESION`, `BILLET`, `BENEVOLAT`, `RESSOURCE`. Le `detail_de_l_origine` est lisible (« Adhésion X », « Billet : Event Y », « Tâche Z, 12/12 », « Ressource R, 12/12 »). Chaque receveur commence par la liste FLUX des chemins couverts (spec §5.3).

- [ ] Tests : `test_adhesion_payee_donne_les_badges_du_produit`, `test_adhesion_sans_user_ne_plante_pas`, `test_reservation_validee_donne_les_badges_de_l_evenement_et_des_produits` (réservation créée en `V`, **billets créés après**, dans un `django_capture_on_commit_callbacks(execute=True)`), `test_reservation_gratuite_non_verifiee_ne_donne_rien` (`F`) puis `FA` donne, `test_inscription_benevole_donne_les_badges_de_la_tache_et_du_planning`, `test_ressource_payee_donne_le_badge` (`PA`), `test_ressource_gratuite_non_verifiee_donne_le_badge` (`FR`) et `test_ressource_en_attente_ne_donne_rien` (`WA`).
- [ ] Échec, code, PASS. Relancer aussi `tests/pytest/test_taches_celery_apres_commit_issue_117.py` et les tests bénévolat existants (`rg -l benevol tests/pytest`).

### Tâche 4 : l'admin (module, menu, badges, fiche utilisateur, champs des sources)

**Fichiers :**
- Créer : `Administration/admin/openbadge.py` (`BadgeAdmin`, inline des détenteurs en lecture seule, `DemandeDeBadgeAdmin`, `AttributionDeBadgeInline` pour la fiche utilisateur)
- Modifier : `Administration/admin_tenant.py` (import à effet de bord, comme `benevolat` ; `HumanUserAdmin.get_inlines` + `save_formset` → origine `ADMIN`, `attribue_par`), `Administration/admin/dashboard.py` (`MODULE_FIELDS["module_openbadge"]` : name « Badges et valorisation », slug `openbadge`, testid `dashboard-card-openbadge` ; section du menu avec « Badges » et « Demandes de badge »), les 6 admins des sources (`badges_a_donner` en `autocomplete_fields`, masqué si module éteint)
- Test : `tests/pytest/test_openbadge_admin.py`

Inline de la fiche utilisateur : `fk_name = "user"`. `BadgeAdmin.search_fields = ["nom"]`. Sources : ajouter aussi `PassProductAdmin`. Import à effet de bord de `Administration/admin/openbadge.py` dans `admin_tenant.py`.

**Produit :** `DemandeDeBadgeAdmin` actions `accepter_les_demandes` / `refuser_les_demandes`. Accepter : `attribuer_un_badge(…, DEMANDE, attribue_par=request.user)`, statut `ACCEPTEE`, `traitee_le/par`, mail court à la personne en `on_commit` (tâche `envoyer_le_mail_de_badge_accepte(uuid_de_la_demande)` dans `openbadge/tasks.py`, via `send_email_generique`).

- [ ] Tests : module (carte + section du menu, sur le modèle de `test_benevolat_module.py`), `test_champ_badges_absent_si_module_eteint` et présent sinon (sur `get_fieldsets` d'un admin source), `test_inline_badges_de_la_fiche_utilisateur_selon_module`, `test_accepter_une_demande_donne_le_badge`, `test_refuser_une_demande_ne_donne_rien`.
- [ ] Échec, code, PASS. Relancer `tests/pytest/test_admin_tableau_de_bord.py` et le test qui vérifie l'enregistrement des admins (`rg -l "E039\|enregistr" tests/pytest`).

### Tâche 5 : le rattrapage « Donner aux personnes déjà concernées »

**Fichiers :**
- Modifier : `openbadge/services.py` (`donner_le_badge_aux_personnes_deja_concernees(badge) -> int`), `Administration/admin/openbadge.py` (`actions_detail` de `BadgeAdmin`, message avec le nombre)
- Test : `tests/pytest/test_openbadge_rattrapage.py`

Sources et statuts : spec §5.9. Adhésions : `Membership.objects.filter(price__product=produit, last_contribution__isnull=False, user__isnull=False)`. Ressources : `PA, FU, FR`. Le bouton relance aussi l'envoi Brevo/Ghost de **tous** les détenteurs déjà présents. Produit : `donner_le_badge_aux_personnes_deja_concernees(badge) -> tuple[int, int]` (badges donnés, envois relancés). `detail_de_l_origine` = « Rattrapage ».

- [ ] Tests : `test_rattrapage_couvre_les_quatre_sources`, `test_rattrapage_ignore_les_statuts_non_acquis`, `test_second_rattrapage_ne_donne_rien_mais_relance_les_envois` (renvoie `(0, n)`).
- [ ] Échec, code, PASS.

### Tâche 6 : « Mon compte », la demande, le mail aux admins, le récap

**Fichiers :**
- Modifier : `BaseBillet/views.py` (`MyAccount.openbadges` GET, `MyAccount.demander_openbadge` : `@action(detail=True, methods=["POST"])` → `/my_account/<uuid_du_badge>/demander_openbadge/`), `BaseBillet/serializers.py` ou `openbadge/serializers.py` (`DemandeDeBadgeSerializer`), gabarits `pages/templates/pages/V2/vues/compte/openbadges.html`, `…/classic/vues/compte/openbadges.html`, un partial du bouton, les deux `index.html` du compte (lien), `openbadge/tasks.py` (`envoyer_le_mail_de_demande_aux_admins(uuid_de_la_demande)`, modèle `send_membership_pending_admin`), `Administration/recap_quotidien.py` (`_rubrique_demandes_de_badge`, ajoutée à `fonctions_des_rubriques`)
- Test : `tests/pytest/test_openbadge_mon_compte.py`

- [ ] Tests : `test_page_mes_badges_404_si_module_eteint`, `test_page_mes_badges_liste_les_badges_recus_et_les_reclamables`, `test_demander_un_badge_cree_la_demande_et_programme_le_mail`, `test_demander_un_badge_non_reclamable_refuse_422`, `test_demander_un_badge_deja_detenu_refuse_422`, `test_seconde_demande_en_attente_refusee_422`, `test_rubrique_du_recap_liste_les_demandes_de_la_veille`.
- [ ] Échec, code, PASS. Relancer `tests/pytest/test_recap_quotidien.py`.

### Tâche 7 : pastilles et légende sur le planning public

**Fichiers :**
- Modifier : `booking/benevolat.py` (`case_du_besoin` : chaque personne porte `badges` = liste de `{nom, couleur}` ; préchargement des attributions dans `besoins_a_venir`), `booking/templates/booking/benevolat/partials/besoin.html` (pastilles, `title`, `aria-hidden`, texte `visually-hidden`, `data-testid="benevolat-pastille-badge"`), `booking/templates/booking/benevolat/planning.html` ou `grille.html` (légende `data-testid="benevolat-legende-badges"`)
- Test : `tests/pytest/test_openbadge_planning.py`

- [ ] Tests : `test_case_du_besoin_porte_les_badges_de_la_personne`, `test_case_sans_badges_si_module_eteint`, `test_nombre_de_requetes_du_planning_ne_grossit_pas_avec_les_badges` (`django_assert_max_num_queries`).
- [ ] Échec, code, PASS. Relancer les tests du planning bénévole existants.

### Tâche 8 : CHANGELOG, vérification dans Chrome, relecture

- [ ] `CHANGELOG/2026-12-06-openbadge-badges-simples.md` (format du projet, Migration : Oui).
- [ ] Données de démo sur le tenant de dev : 3 badges (« Cuisinier », « Stagiaire », « Adhérent »), reliés à une tâche, un événement gratuit, un produit d'adhésion.
- [ ] Chrome (`https://lespass.tibillet.localhost/`), avec le compte `ADMIN_EMAIL` du `.env` : activer le module, créer un badge, le lier à chaque source, faire chaque action (adhésion, billet, inscription bénévole, ressource), vérifier la fiche utilisateur, « Mon compte » (demande), la liste des demandes (accepter), le rattrapage, le planning public (pastilles + légende).
- [ ] Relecture du code par un agent Fable (lecture seule), puis corrections.
- [ ] Rapport au mainteneur : fichiers, migrations, chaînes i18n ajoutées, messages de commit proposés, ce qui n'a pas été vérifié.
