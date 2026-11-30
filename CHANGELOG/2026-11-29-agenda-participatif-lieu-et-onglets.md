# Agenda participatif : lieu du lieu par défaut et mentions ; pages de module sans onglets / Participatory agenda: venue's address by default and mentions; module pages without tabs

**Date :** 2026-11-29
**Migration :** Oui : `BaseBillet 0242_federationconfiguration_autoriser_un_autre_lieu`. Commande : `docker exec lespass_django poetry run python manage.py migrate_schemas`

## Les évènements prennent l'adresse du lieu par défaut / Events get the venue's address by default
**Quoi / What :** le formulaire d'évènement (`/event/propose/`) ne commence plus par l'étape « Lieu » : les évènements prennent l'adresse du lieu (`Configuration.postal_address`), et la personne arrive directement à l'étape « Évènements ». Nouvelle case `FederationConfiguration.autoriser_un_autre_lieu` (« Permettre de choisir ou de créer un autre lieu »), dans les Options de l'agenda participatif, **décochée par défaut** :
- décochée : l'adresse du lieu est imposée, sans lien « Modifier » ; la carte et le recensement Tiers-Lieux renvoient à l'adresse du lieu ;
- cochée : un lien « Modifier » (`/event/wizard/place/?modifier=1`) ouvre le formulaire de sélection ou de création d'un lieu.
La règle est la même pour le staff et pour le public. Un lieu sans adresse postale affiche le formulaire de lieu d'abord. L'e-mail d'une personne non connectée est demandé à l'étape « Évènements » quand le formulaire de lieu n'a pas été rempli. / Events get the venue's address; new option (off by default) to choose or create another place via "Modifier"; same rule for staff and public.
**Pourquoi / Why :** la plupart des évènements ont lieu au lieu lui-même. / Most events happen at the venue itself.

## Comptes à mentionner dans la proposition / Accounts to mention in the proposal
**Quoi / What :** quand le module « Réseaux sociaux » est allumé, l'étape « Évènements » a un champ facultatif par réseau CONNECTÉ dans la configuration des réseaux sociaux : « Comptes Instagram à mentionner », « Comptes Mastodon à mentionner ». Seul Mastodon connecté : seul le champ Mastodon apparaît, et inversement. S'ils sont remplis, l'évènement créé reçoit tout de suite sa préparation de com' (onglet « Réseaux sociaux » de l'admin) : ces comptes, et les textes tirés des modèles du lieu. / Two optional fields per event; filled ones create the event's social networks preparation.

## Pages de module sans onglets jusqu'à deux pages / Module pages without tabs up to two pages
**Quoi / What :** un module de deux pages ou moins (`NOMBRE_DE_PAGES_SANS_ONGLETS`) n'a plus d'onglets Gérer / Configurer / Analyser : sa page liste toutes ses pages, et chaque ligne garde la couleur de sa catégorie (`data-categorie` posé sur chaque ligne). Les singletons de ces modules (par exemple « Configuration du site », « Options » de la fédération) n'ont plus la barre d'onglets. / Modules with two pages or fewer: one list, per-row category colour, no tab bar.

## Pages de configuration : plus de bouton « Enregistrer et ajouter un nouveau » / Configuration pages: no more "Save and add another"
**Quoi / What :** les pages de configuration (`SingletonAdmin`) cachent aussi `_addanother`. Il apparaissait sur « Options » de la fédération, qui donne le droit d'ajout. « Enregistrer » garde son comportement : il reste sur la page. / Singleton pages also hide "_addanother"; "Save" still stays on the page.
**Pourquoi / Why :** un singleton n'a jamais de deuxième ligne. / A singleton never gets a second row.

| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py`, `BaseBillet/migrations/0242_…` | Champ `autoriser_un_autre_lieu` |
| `Administration/admin_tenant.py` | Le champ dans les Options de l'agenda participatif |
| `BaseBillet/views.py` | `EventWizard._le_lieu_est_impose`, `_sauter_l_etape_lieu`, `_adresse_pour_modifier_le_lieu` ; e-mail à l'envoi ; préparation de com' créée avec les mentions ; un champ de mentions par réseau connecté |
| `BaseBillet/validators.py` | `WizardEventSerializer` : `mentions_instagram`, `mentions_mastodon` |
| `BaseBillet/templates/fonctionnel/event_wizard/_events_inner.html`, `step2_event.html` | Champs de mentions, champ e-mail, « Modifier » / « Précédent » seulement si un autre lieu est autorisé |
| `Administration/admin/dashboard.py`, `Administration/templates/admin/module_page.html`, `static/css/tibillet-admin.css` | Module sans onglets, couleur par ligne |
| `Administration/admin/base.py`, `tests/pytest/test_admin_boutons_enregistrement.py` | `SingletonAdmin.change_view` cache `_addanother` ; test sur la page de la fédération |

## Comment tester (à la main) / Manual test
1. Agenda participatif allumé, propositions anonymes autorisées, case « Permettre de choisir ou de créer un autre lieu » décochée. Déconnecté, ouvrir `/event/propose/` : on arrive directement à l'étape « Évènements », sans « Modifier » ni « Précédent ». Ajouter un évènement, saisir son e-mail en bas, envoyer : la proposition est créée à l'adresse du lieu. Même chose connecté en admin.
2. Cocher la case : l'étape « Évènements » a un lien « Modifier » qui ouvre le formulaire de sélection ou de création d'un lieu.
3. Module « Réseaux sociaux » allumé, seul Mastodon connecté : seul le champ Mastodon apparaît. Instagram connecté aussi : les deux champs. Proposer un évènement avec `@artiste` : dans l'admin, l'onglet « Réseaux sociaux » de l'évènement montre `@artiste`.
4. `/admin/module/federation/` : pas d'onglets, deux lignes (« Options » en orange, « Espaces » en vert). La page « Options » n'a plus la barre d'onglets.
5. `/admin/BaseBillet/federationconfiguration/` : un seul bouton « Enregistrer ». Cliquer : on reste sur la page, message « Modifications enregistrées. ».
- `docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest -q tests/pytest/test_event_wizard_unifie.py tests/pytest/test_admin_page_de_module.py tests/pytest/test_admin_barre_de_module.py"`
