# Suppression complète de Formbricks / Formbricks fully removed

**Date :** 2026-12-15
**Migration :** Oui — `BaseBillet/migrations/0258_supprimer_formbricks.py`
(`DeleteModel` FormbricksConfig + FormbricksForms). **Irréversible** : les tables et leurs
lignes sont effacées dans chaque lieu ; un retour arrière recrée des tables vides.
Commande : `python manage.py migrate_schemas --executor=multiprocessing`

## Résumé / Summary

**Quoi / What :** Formbricks est retiré de bout en bout : vues publiques (adhésion et
réservation), script chargé dans les squelettes, admin, onglets, duplication de produit,
données de démo, client d'API, modèles et tables.
/ Formbricks is removed end to end: public views, shell script, admin, tabs, product
duplication, demo data, API client, models and tables.

**Pourquoi / Why :** Formbricks ne devait plus être utilisé, mais seule l'entrée du menu
admin avait été retirée. Les produits encore liés à un formulaire Formbricks affichaient ce
formulaire au lieu de rediriger vers Stripe. Le cloud Formbricks répondant en erreur
(`t.get().workspace is undefined`), la personne restait bloquée et l'adhésion ou la
réservation restait en attente, sans paiement. Copie de prod du 2026-12-02 : 5 lieux avaient
des produits publiés bloqués (dont La Compagnie des Tiers-Lieux : 5 adhésions 2026). Par
ailleurs, 301 lieux chargeaient le script Formbricks sur chaque page publique, pour rien.
/ Only the admin menu entry had been removed. Products still linked to a Formbricks form
showed it instead of redirecting to Stripe; Formbricks errored, so people were stuck.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/views.py` | Retrait des branches Formbricks de `MembershipMVT.create` et de la réservation (`EventMVT`) ; retrait de `formbricks_api_host` dans `get_context()` |
| `BaseBillet/templates/fonctionnel/adhesion/formbricks.html` | Supprimé |
| `BaseBillet/templates/fonctionnel/event/formbricks.html` | Supprimé |
| `pages/templates/pages/{V2,classic,faire_festival}/shell.html`, `BaseBillet/templates/fonctionnel/blank_base.html` | Retrait du `<script formbricks.umd.cjs>` |
| `BaseBillet/templates/commun/adhesion/form.html` | Cible htmx `#target_formbricks` renommée `#adhesion-reponse` |
| `BaseBillet/models.py` | Suppression de `FormbricksForms` et `FormbricksConfig` |
| `BaseBillet/migrations/0258_supprimer_formbricks.py` | Nouvelle migration (suppression des deux tables) |
| `BaseBillet/external_tools/` | Dossier supprimé (client `FormbricksAPI`, inutilisé) |
| `Administration/admin_tenant.py` | Suppression de `FormbricksConfigAdmin` et `FormbricksFormsAdmin` |
| `Administration/admin/dashboard.py` | Suppression de la barre d'onglets « Formulaires / Réglages » |
| `Administration/admin/products.py` | La duplication de produit ne copie plus de formulaire Formbricks |
| `Administration/management/commands/demo_data.py`, `demo_data_v2.py` | Retrait des données de démo Formbricks |
| `Administration/importers/ticket_exporter.py` | Commentaire seulement (les colonnes exportées sont inchangées) |
| `TiBillet/settings.py`, `env_example` | Commentaire ; retrait des variables `TEST_FORMBRICKS_*` |
| `tests/pytest/test_pages_admin_apercu.py` | Retrait du test « l'aperçu ne charge pas Formbricks » (sans objet) |
| `tests/pytest/test_mon_espace_v2_boutons_qrcode.py`, `test_admin_configuration_onglets.py` | Retrait des mentions de `FormbricksConfig` |

Volontairement conservés : `Administration/nettoyage_des_lieux.py` et
`seo/scripts_observatoire/anonymiser_dump.py` lisent des copies SQL brutes, parfois
antérieures à la migration. Le second vide la clé API Formbricks des anciennes copies : c'est
une protection de secret. Une table absente est simplement sautée.
/ Kept on purpose: both scripts read raw SQL dumps, possibly older than the migration.

---

## Comment tester (à la main) / Manual test

### Test 1 — adhésion payante sur un produit qui avait un formulaire Formbricks
1. Sur la copie de prod (ou un lieu de dev), prendre une adhésion publiée qui avait un
   `FormbricksForms` (ex. La Compagnie des Tiers-Lieux, « J'adhère en tant que SYMPATHISANT.E »).
2. Remplir le formulaire d'adhésion et valider.
3. Attendu : redirection directe vers Stripe. Aucun message « Formbricks » dans la console.

### Test 2 — adhésion gratuite et adhésion à validation manuelle
1. Valider une adhésion gratuite : le message de confirmation s'affiche dans le panneau.
2. Valider une adhésion à validation manuelle : le message « en attente » s'affiche dans le panneau.
   (Les deux partiels arrivent dans `#adhesion-reponse`.)

### Test 3 — réservation
1. Réserver un billet payant : redirection vers Stripe.
2. Réserver une réservation gratuite : redirection vers « Mes réservations ».

### Test 4 — pages publiques
1. Ouvrir la page d'accueil d'un lieu, onglet Réseau des outils de développement.
2. Attendu : aucune requête vers `app.formbricks.com`.

### Test 5 — admin
1. `/admin/BaseBillet/formbricksforms/` et `/admin/BaseBillet/formbricksconfig/` : 404.
2. Dupliquer un produit : la duplication fonctionne.

### Vérifs DB
```bash
docker exec lespass_django poetry run python manage.py showmigrations BaseBillet | tail -2
# [X] 0258_supprimer_formbricks
```

### Tests automatiques lancés
`test_admin_configuration_onglets`, `test_pages_admin_apercu`, `test_mon_espace_v2_boutons_qrcode`,
`test_membership_create`, `test_adhesion_erreurs_dans_le_formulaire`,
`test_membership_gabarits_attributs`, `test_membership_pages_publiques`,
`test_reservation_create`, `test_reservation_erreurs_dans_le_formulaire`,
`test_reservation_gratuite_redirection`, `test_reservation_gratuite_validee_tout_de_suite`,
`test_duplication_produit_issue_459` : 117 passed. E2E non lancés.
