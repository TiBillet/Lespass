# « Badges et valorisation » devient « Groupes et reconnaissance » / "Badges" module renamed "Groups and recognition"

**Date :** 2026-12-13
**Migration :** Oui, libellés seulement (aucun changement de table) :
`openbadge/0002_libelles_groupes_et_reconnaissance`, `BaseBillet/0256_libelles_groupes_et_reconnaissance`.
Commande : `docker exec lespass_django poetry run python manage.py migrate_schemas`.
`booking/0014_libelles_groupes_et_reconnaissance` (libellés des 3 champs `badges_a_donner`).

## Resume / Summary
**Quoi / What :** seuls les textes visibles changent : admin, « Mon compte », e-mails, récap du matin,
planning des bénévoles, README. Un badge s'appelle maintenant un « groupe ». Une demande de badge
devient une « demande de reconnaissance ». Le code (app `openbadge`, modèles `Badge`,
`AttributionDeBadge`, `DemandeDeBadge`, champ `badges_a_donner`), les URL et les `data-testid` ne changent pas.
/ Only visible texts change: a badge is now shown as a "group", a badge request as a "recognition
request". Code, URLs and test ids are unchanged.

**Pourquoi / Why :** le mot « badge » ne parlait pas aux lieux. On range les personnes en groupes,
et une personne demande à être reconnue dans un groupe.
/ "Badge" did not speak to venues: people are sorted into groups and ask for recognition.

### Libellés / Labels
| Avant / Before | Après / After |
|---|---|
| Badges et valorisation | Groupes et reconnaissance |
| Badge, Badges | Groupe, Groupes |
| Badge reçu / Badges reçus | Groupe rejoint / Groupes rejoints |
| Demande(s) de badge | Demande(s) de reconnaissance |
| Badges à donner | Groupes à rejoindre |
| Peut être réclamé par tous les utilisateurs | Ouvert aux demandes de reconnaissance |
| Détenteurs | Membres |
| Donné automatiquement par | Ajout automatique depuis |
| Donner aux personnes déjà concernées | Ajouter les personnes déjà concernées |
| Donné par un admin / Reçu le / Attribué par | Ajouté par un admin / Ajouté le / Ajouté par |
| Mes badges | Mes groupes |
| Badges à demander / Je veux ce badge | Demander une reconnaissance / Demander la reconnaissance |
| Ajouter un badge (onglet admin) | Ajouter un groupe |

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `openbadge/apps.py`, `openbadge/models.py` | Nom de l'app et libellés des modèles |
| `openbadge/serializers.py`, `openbadge/tasks.py` | Messages d'erreur et e-mails |
| `openbadge/templates/openbadge/partials/*.html` | « Mes groupes », bouton « Demander la reconnaissance » |
| `pages/templates/pages/{V2,classic}/vues/compte/openbadges.html`, `index.html` | Titre et raccourci « Mes groupes » |
| `Administration/admin/openbadge.py`, `Administration/templates/admin/openbadge/badges_a_donner_before.html` | Admin : onglets, colonnes, action, messages ; la colonne de l'onglet « Groupes » des fiches source affiche « Groupe » (au lieu du nom technique « Badge » de la table de liaison) |
| `Administration/admin/dashboard.py` | Menu et carte du module (icône `groups` pour la liste des groupes) |
| `Administration/recap_quotidien.py` | Rubrique « Demandes de reconnaissance » |
| `BaseBillet/models.py`, `booking/models.py` | Libellés de `module_openbadge`, `badges_a_donner`, `brevo_folder_id` |
| `booking/templates/booking/benevolat/partials/zone.html` | Légende « Groupes des bénévoles » |
| `openbadge/management/commands/create_openbadge_fixtures.py` | Messages de la commande |
| `README.md`, `README.en.md` | Ligne du module |

Chaînes traduisibles : toutes les chaînes ci-dessus ont un nouveau msgid FR. Le workflow i18n
(makemessages + i18n-translate) est à lancer par le mainteneur.

---

## Comment tester (a la main) / Manual test

### Test 1 — admin
1. Admin → Tableau de bord : la carte s'appelle « Groupes et reconnaissance ».
2. Menu : section « Groupes et reconnaissance », entrées « Groupes » et « Demandes de reconnaissance ».
3. Fiche d'un groupe : colonnes « Membres », champ « Ajout automatique depuis », action « Ajouter les personnes déjà concernées ».
4. Fiche d'un produit, d'un événement, d'une tâche, d'un planning ou d'une ressource : onglet « Groupes », lien « Ajouter un groupe ».
5. Fiche d'un utilisateur : onglet « Groupes ».

### Test 2 — Mon compte
1. Se connecter, aller dans « Mon compte » : raccourci « Mes groupes ».
2. La page affiche « Groupes rejoints » puis « Demander une reconnaissance ».
3. Cliquer « Demander la reconnaissance » : « Demande envoyée ». Re-cliquer impossible.
4. Mail admin : « nouvelle demande de reconnaissance ». Accepter dans l'admin : mail « Tu fais maintenant partie du groupe … ».

### Test 3 — planning des bénévoles
1. Ouvrir un planning avec des inscrits membres d'un groupe : la légende est lue « Groupes des bénévoles » par un lecteur d'écran.

### Verifs DB / Playwright
- Pas de changement de table. `manage.py check` doit rester vert.
- Tests : `tests/pytest/test_openbadge_*.py`, `booking/tests/test_benevolat_semaine_type.py`.
