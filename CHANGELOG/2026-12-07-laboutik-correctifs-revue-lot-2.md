# Clôture forcée et admin des tables : aucune addition perdue / Forced closure and table admin: no bill lost

**Date :** 2026-12-07
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- `abandonner_les_additions_ouvertes` relit chaque vente sous verrou (table, puis vente). Elle épargne une vente déjà réglée ou qui a un règlement (une part payée entre les contrôles de la clôture et l'abandon). Elle renvoie `{"abandonnees": int, "epargnees": [Vente]}`. / The give-up re-reads each sale under lock and spares settled or partly-paid sales.
- Clôture forcée sans aucune vente réglée : les additions sont abandonnées, les ventes en pause effacées, les tables libérées. Aucune J n'est créée, un message le dit. Sans « forcer », rien ne change (400 « Aucune vente à clôturer »). / Forced closure with no settled sale still ends the service, without a J.
- Fin de service (`CaisseViewSet._terminer_le_service`) : l'annulation des commandes OPEN et la libération des tables épargnent toute commande dont la vente est EN_ATTENTE (une table qui a commandé après les contrôles). / End of service never touches an order whose sale is still pending.
- Admin des tables (`TableAdmin`) :
  - une table qui doit quelque chose (commande non payée) ne se supprime pas, ni depuis sa page ni par suppression groupée (403) ;
  - elle ne s'archive pas non plus (erreur sur le champ) ;
  - un nom déjà pris par une table temporaire, cachée de la liste, est expliqué.
  / Table admin: a table that owes cannot be deleted or archived; a name taken by a hidden temporary table is explained.

**Pourquoi / Why :**
- Une part payée sur un autre terminal pendant une clôture forcée pouvait être annulée. Cet argent n'apparaissait alors dans aucun Z.
- Une addition réglée pendant la clôture faisait une 500 après la J.
- Une table qui commandait pendant la clôture laissait une vente EN_ATTENTE orpheline (lignes écrites, stock sorti).
- Supprimer ou archiver une table depuis l'admin rendait son addition introuvable.
- Une soirée sans vente encaissée ne libérait jamais ses tables.

/ Prevents lost paid parts, 500 errors after the J, orphan pending sales and unreachable bills.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/services_table.py` | `abandonner_les_additions_ouvertes` : verrou de la vente, ventes épargnées, table libérée seulement si elle ne doit plus rien |
| `laboutik/views.py` | `CaisseViewSet._terminer_le_service` (nouveau) ; `cloturer` : effets de fin de service même sans J quand `forcer=1` |
| `Administration/admin/laboutik.py` | `TableAdminForm` (`clean_name`, `clean_archive`) ; `TableAdmin.has_delete_permission` ; `_la_table_doit_encore_quelque_chose` |
| `tests/pytest/test_lignes_des_la_commande.py` | 5 tests : clôture forcée sans vente, sans forcer, part payée épargnée, vente réglée épargnée, table arrivée après les contrôles |
| `tests/pytest/test_admin_tables_definitives.py` | 4 tests : suppression (page et groupée), archivage, nom d'une table temporaire |

**i18n :** 4 nouvelles chaînes (msgid FR). Le workflow de traduction est à lancer par le mainteneur.

---

## Comment tester (a la main) / Manual test

### Test 1 — clôture forcée sans vente encaissée
1. Juste après une clôture (ou sur un lieu neuf), ajouter un burger à une table depuis la caisse.
2. Cliquer sur Clôturer : l'alerte « tables ouvertes » s'affiche.
3. Cliquer sur « Tout clôturer quand même » : le message « Aucune vente à clôturer. Les tables non encaissées… » s'affiche.
4. Après rechargement, la table est libre. Aucune nouvelle clôture n'apparaît dans l'admin.

### Test 2 — clôture forcée normale
1. Vendre un article au comptoir, puis ajouter un burger à une table.
2. Clôturer, puis « Tout clôturer quand même » : le Z s'affiche, la table est libre et sa vente est annulée.

### Test 3 — admin des tables
1. Ajouter un burger à une table définitive depuis la caisse.
2. Admin > Tables : ouvrir la table et cocher « archive ». L'enregistrement est refusé avec « addition non encaissée ».
3. Tenter de supprimer la table : l'accès est refusé.
4. Encaisser la table : suppression et archivage redeviennent possibles.
5. Créer en caisse une table temporaire « Table 99 », puis essayer de créer « Table 99 » dans l'admin : le message parle de la table temporaire.

### Verifs DB
```bash
poetry run python manage.py shell -c "from BaseBillet.models_vente import Vente; from laboutik.models import CommandeSauvegarde; print(CommandeSauvegarde.objects.filter(statut='OP', vente__statut=Vente.Statut.EN_ATTENTE).count())"
```
