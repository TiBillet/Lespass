# Badges et valorisation : badges simples / Badges: simple badges

**Date :** 2026-12-06
**Migration :** Oui
- `openbadge/migrations/0001_initial.py` (nouvelle app)
- `BaseBillet/migrations/0250_module_openbadge_et_badges_a_donner.py`
- `booking/migrations/0012_badges_a_donner.py`

Commande : `docker exec lespass_django poetry run python manage.py migrate_schemas`
(en prod : `--executor=multiprocessing`, puis redémarrer gunicorn, daphne ET celery).

## Resume / Summary

**Quoi / What :** nouvelle app `openbadge` et module « Badges et valorisation ». Un lieu
crée des badges (nom, description, couleur). Un badge est donné à une personne à la main
(fiche utilisateur), automatiquement (achat d'un billet, adhésion payée, inscription
bénévole, réservation de ressource) ou sur demande (« Je veux ce badge » dans « Mon compte »,
accepté par un admin). Chaque badge reçu pousse la personne vers une liste Brevo et une
étiquette Ghost du même nom, pour écrire par groupe. Une pastille de couleur et une légende
s'affichent sur le planning public des bénévoles.
/ New `openbadge` app and "Badges" module. Badges are given by hand, automatically after an
action, or on request. Each award pushes the person to a Brevo list and a Ghost label. Colour
dots and a legend appear on the public volunteer planning.

**Dans l'admin / In the admin :** les badges à donner se choisissent dans un **onglet
« Badges »** des fiches billet, pass, adhésion, événement, tâche, planning et ressource. Il
n'existe que si le module est actif. La fiche utilisateur a aussi son onglet « Badges ».
Les réglages du récap du matin sont montés dans « Configuration générale », sous
« Comptes utilisateur ». Le menu s'appelle « Rapports et alertes » : sa page porte les
onglets « Envoi des rapports » et « Alertes » (chantier ALERTES_ADMIN, fiche
`2026-12-07-alertes-admin.md`).
/ Badges are chosen in a "Badges" tab, only when the module is on. The morning recap
settings moved to "Configuration générale", under the user accounts, in the menu entry
"Rapports et alertes".

**Tableau de bord / Dashboard :** tant que personne ne reçoit le récap du matin, l'encart
« Ce qu'il reste à faire » invite à ajouter un destinataire (lien vers « Envoi des
rapports »). L'encart « Besoin d'aide ? » des fiches ne s'affiche plus que dans l'onglet
« General ».
/ The "what's left to do" notice asks for a recap recipient while the list is empty. The
"Need help?" box only shows in the "General" tab.

**Pourquoi / Why :** reconnaître ce que les personnes font avec le lieu (une reconnaissance
gardée à vie, au sens d'OpenBadge) et pouvoir leur écrire par groupe : « tous les cuisiniers »,
« tous les bénévoles du festival ». Premier pas vers le standard Open Badges
(voir `TECH_DOC/SESSIONS/OPENBADGE/`).
/ Recognise what people do with the venue, and write to them by group. First step towards
Open Badges.

### Fichiers modifies / Modified files

| Fichier / File | Changement / Change |
|---|---|
| `openbadge/` (nouveau) | Modèles `Badge`, `AttributionDeBadge`, `DemandeDeBadge` ; service d'attribution et rattrapage ; signaux (billet, inscription bénévole, ressource, envoi Brevo/Ghost) ; tâches Celery (Brevo, Ghost, mails) ; serializer de la demande ; gabarits « Mes badges » |
| `TiBillet/settings.py` | `openbadge` dans `TENANT_APPS` |
| `BaseBillet/models.py` | `Configuration.module_openbadge`, `BrevoConfig.brevo_folder_id`, `Product.badges_a_donner`, `Event.badges_a_donner` |
| `booking/models.py` | `badges_a_donner` sur `TacheBenevole`, `PlanningBenevole`, `Resource` |
| `BaseBillet/triggers.py` | Badges du produit d'adhésion après le paiement (`donner_les_badges_d_une_adhesion_payee`) |
| `BaseBillet/views.py` | `MyAccount.openbadges` et `MyAccount.demander_openbadge` |
| `Administration/admin/openbadge.py` (nouveau) | `BadgeAdmin` (+ rattrapage, « Donné automatiquement par », onglet « Détenteurs »), `DemandeDeBadgeAdmin` (accepter / refuser, statut en pastille), onglet « Badges » de la fiche utilisateur, onglet « Badges » des fiches sources (`BadgesADonnerInline` + `inlines_avec_l_onglet_badges`) |
| `Administration/templates/admin/openbadge/badges_a_donner_before.html` (nouveau) | Encadré d'explication en haut de l'onglet « Badges », lien « Ajouter un badge » |
| `Administration/templates/admin/human_user/right_and_wallet_info.html` | Le bloc « Droits » ne s'affiche que dans l'onglet « General » |
| `Administration/admin_tenant.py` | Import à effet de bord ; `HumanUserAdmin` : onglet « Badges » + `save_formset` ; `EventAdmin` : onglet « Badges » |
| `Administration/admin/products.py`, `resources.py`, `benevolat.py` | Onglet « Badges » sur billets, pass, adhésions, ressources, tâches et plannings |
| `Administration/admin/dashboard.py` | Carte du module et section du menu ; réglages des envois déplacés dans « Configuration générale » (menu « Rapports et alertes ») ; tâche « Choisir qui reçoit le récap du matin » dans l'encart « Ce qu'il reste à faire » |
| `Administration/templates/admin/partials/dashboard_taches.html` | Lien propre à une tâche ; bouton « Compléter ma configuration » seulement si une tâche s'y règle |
| `Administration/templates/admin/help/change_form_with_help.html` | Encart « Besoin d'aide ? » seulement dans l'onglet « General » |
| `openbadge/management/commands/create_openbadge_fixtures.py` (nouveau) | Badges de démo : planning « Festival », tâche « Tenir le bar », adhésions associatives, « Journée apprenante », « Atelier de réparation », un badge à demander, rattrapage |
| `Administration/management/commands/demo_data_v2.py` | Module allumé dans les lieux de démo ; appel de `create_openbadge_fixtures` après le booking |
| `Administration/recap_quotidien.py` | Rubrique « Demandes de badge » |
| `booking/benevolat.py`, partials `besoin.html` / `zone.html`, `benevolat.css` | Pastilles et légende sur le planning public |
| `pages/templates/pages/{V2,classic}/vues/compte/` | Page « Mes badges » et lien sur l'accueil du compte |
| `tests/pytest/test_openbadge_*.py` (7 fichiers) | 53 tests |
| `tests/pytest/test_menu_rapports.py` | Les réglages des envois (menu « Rapports et alertes ») sous « Comptes utilisateur » |
| `tests/pytest/test_admin_tableau_de_bord.py` | Invitation à ajouter un destinataire du récap (sans destinataire / avec) |
| `tests/pytest/test_pass_multi_evenements.py`, `test_securite_textes_riches_et_personnalisation.py`, `booking/tests/test_benevolat_semaine_type.py` | Leurs POST écrits à la main envoient le formulaire de gestion de l'onglet « Badges », comme un navigateur |

---

## Comment tester (a la main) / Manual test

### Test 1 — activer le module et créer un badge
1. Admin → Tableau de bord → activer « Badges et valorisation ».
2. Le menu montre la section « Badges et valorisation » (Badges, Demandes de badge).
3. Badges → Ajouter : nom « Cuisinier », une couleur, « Peut être réclamé » décoché.

### Test 2 — attribution automatique
1. Fiche d'une tâche bénévole « Cuisine » → onglet « Badges » → « Ajouter un badge » → « Cuisinier ».
   Module éteint : l'onglet n'existe pas.
2. Sur le planning public, s'inscrire à un créneau de cette tâche.
3. Admin → Comptes utilisateur → la personne : la liste « Badges » montre « Cuisinier »,
   origine « Bénévolat ».
4. Même chose avec un événement (billet gratuit), un produit d'adhésion, une ressource.

### Test 3 — planning public
1. Sur le planning, à côté du prénom de la personne : une pastille de la couleur du badge.
2. Sous la grille : la légende (pastille + nom du badge).

### Test 4 — demande de badge
1. Créer un badge « Stagiaire », cocher « Peut être réclamé par tous les utilisateurs ».
2. Connecté avec un compte : Mon compte → Mes badges → « Je veux ce badge ».
3. Le bouton devient « Demande envoyée ». Les admins reçoivent un mail.
4. Admin → Demandes de badge → cocher la demande → action « Accepter ».
5. La personne reçoit un mail, et voit le badge dans « Mes badges ».
6. Le lendemain matin, le récap contient la rubrique « Demandes de badge ».

### Test 5 — rattrapage
1. Ajouter un badge à un produit d'adhésion qui a déjà des adhérents.
2. Fiche du badge → bouton « Donner aux personnes déjà concernées ».
3. Message : « N badge(s) donné(s)… ». Les détenteurs apparaissent dans la fiche du badge.

### Test 6 — Brevo / Ghost
1. Avec une clé Brevo : après une attribution, un dossier « TiBillet » et une liste au nom du
   badge existent chez Brevo, avec le contact dedans.
2. Avec Ghost configuré : le membre porte l'étiquette au nom du badge.
3. Retirer un badge dans l'admin ne retire RIEN chez Brevo ni Ghost (à faire à la main).

### Test 7 — données de démo et menu
1. `create_openbadge_fixtures` (lancée par `demo_data_v2`, ou à la main, voir l'en-tête du
   fichier) : six badges, reliés au planning « Festival », à la tâche « Tenir le bar », aux
   adhésions associatives, à la « Journée apprenante » et à l'« Atelier de réparation ».
2. Planning public « Festival » : pastilles « Bénévole du festival » et « Équipe du bar ».
3. Demandes de badge : une demande « Cuisinier·e » d'Arthur, en attente.
4. Menu : « Rapports et alertes » est sous « Comptes utilisateur ».
5. « Rapports et alertes », onglet « Envoi des rapports » : vider les destinataires → le tableau de bord affiche « Choisir qui
   reçoit le récap du matin » et son lien ; ajouter un e-mail → la tâche disparaît.
6. Fiche d'une adhésion → onglet « Badges » : pas d'encart « Besoin d'aide ? ».

### Verifs DB / Playwright
- `docker exec lespass_django poetry run python manage.py shell` puis, dans le lieu :
  `from openbadge.models import AttributionDeBadge; AttributionDeBadge.objects.values("badge__nom", "user__email", "origine")`
- Tests : `tests/pytest/test_openbadge_*.py` (53 tests).
- Playwright à écrire : clic « Je veux ce badge » (swap HTMX), pastilles et légende du planning.
