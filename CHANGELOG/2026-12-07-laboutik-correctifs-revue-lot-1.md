# Additions de table : plus de table bloquée ni d'erreur 500 à l'encaissement / Table bills: no more stuck tables or 500 errors at checkout

**Date :** 2026-12-07
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- Les anciennes routes de `CommandeViewSet` (`ouvrir`, `ajouter`, `annuler`, `payer`) refusent (400) toute commande rattachée à l'addition d'une table, et `ouvrir` refuse une table qui a une addition. / Old order routes refuse (400) orders tied to a table bill, and opening an order on a table with a bill.
- L'addition d'une table ne compte que les commandes rattachées à sa vente. Une commande sans vente (anciennes routes) reste à part, et se paie par `payer_commande`. / A table bill only counts orders tied to its sale.
- `EgaliteDeVenteRompue` est attrapée dans `payer()`, `payer_complementaire()` et le paiement d'une part : message « vente incohérente » (409, ou 400 sur la page du partage) au lieu d'une erreur 500. / Broken sale equality now returns a message, never a 500.
- `reprendre_la_vente_de_l_addition` refuse (AdditionModifiee) une vente qui a déjà un règlement : un paiement de toute l'addition ne s'ajoute plus à une part déjà payée sur un autre terminal. / Paying the whole bill is refused under lock once a part is paid.
- TODO posé sur `MOYENS_D_UNE_ADDITION_DE_TABLE` : le NFC est désactivé temporairement pour les additions, ses branches restent en place. / NFC temporarily disabled for table bills; its branches stay.

**Pourquoi / Why :** depuis l'écriture des lignes dès la commande, les anciennes routes pouvaient créer, compléter ou annuler une commande sans toucher aux lignes de la vente. Les règlements ne valaient plus la somme des lignes : chaque encaissement en espèces, CB ou chèque finissait en erreur 500, et la table restait bloquée. / Old routes could desync orders and sale lines, making the table unpayable.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/views.py` | `CommandeViewSet._refus_si_commande_d_une_addition` (ajouter, payer, annuler) ; garde d'`ouvrir_commande` ; `_reponse_vente_incoherente` ; `except EgaliteDeVenteRompue` dans `payer`, `payer_complementaire`, `PartageViewSet._payer_une_part` ; TODO NFC |
| `laboutik/services_table.py` | `_articles_a_payer_de_la_table` : seulement les commandes avec vente ; `cloturer_l_addition` : seulement les commandes de la vente payée ; `reprendre_la_vente_de_l_addition` : refus si règlement |
| `tests/pytest/test_resto_addition_table.py` | 6 tests : refus des 3 anciennes routes, commande sans vente hors addition, vente incohérente (409), part déjà payée |
| `tests/pytest/test_addition_partagee.py` | 1 test : dernière part incohérente, page du partage sans 500 |

**i18n :** 3 nouvelles chaînes (msgid FR) — workflow de traduction à lancer par le mainteneur.

---

## Comment tester (a la main) / Manual test

### Test 1 — anciennes routes sur une addition
1. Caisse resto : choisir une table, ajouter un burger, « Ajouter à la table ».
2. Récupérer l'uuid de la commande (admin ou shell).
3. `POST /laboutik/commande/annuler/<uuid>/` (session caissier) → 400 « Cette commande fait partie de l'addition de la table ».
4. Même chose avec `/laboutik/commande/ajouter/<uuid>/` → 400.
5. L'addition s'encaisse normalement en espèces.

### Test 2 — commande sans vente à côté d'une addition
1. Shell : créer une `CommandeSauvegarde` OPEN sur une table libre, sans vente, avec un café.
2. Depuis la caisse, ajouter un burger à cette table.
3. Le bandeau affiche seulement le burger (14 €). Encaisser en espèces → succès.
4. La commande du café reste OPEN, la table reste occupée.

### Test 3 — partage puis paiement classique
1. Table à 34 €, « Partager » : payer une part de 10 € en espèces.
2. Sur un autre terminal (ou en rejouant un POST `payer` avec le total complet) : message « L'addition a changé », aucune erreur 500, un seul règlement en base.

### Verifs DB
```bash
poetry run python manage.py shell -c "from BaseBillet.models_vente import Vente, Reglement; print(Vente.objects.filter(statut=Vente.Statut.EN_ATTENTE).count(), Reglement.objects.count())"
```
