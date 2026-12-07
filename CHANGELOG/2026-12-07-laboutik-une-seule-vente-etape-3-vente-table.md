# Une seule vente, étape 3 : la vente connaît sa table / One sale, step 3: the sale knows its table

**Date :** 2026-12-07
**Migration :** Oui — `BaseBillet/migrations/0231_vente_table.py` (ajout d'un champ, sans reprise de données)

## Resume / Summary
**Quoi / What :**
- **Nouveau champ `Vente.table`** : FK vers `laboutik.Table`, facultative, `related_name="ventes"`, **PROTECT**. Il est hors empreinte : la table est un lieu de service, pas une donnée de la vente encaissée. / New nullable `Vente.table` FK (PROTECT), outside the fingerprint.
- **Écrit en double** : `ouvrir_vente(..., table=None)` reçoit la table.
  - La vente d'une addition ouverte au 1ᵉʳ envoi à une table la porte (`services_table.py`).
  - Une table payée directement depuis le panier, sans addition, porte aussi sa table, sur les quatre ouvertures de vente qui lisent la table postée (`views.py`).
  - Les lectures passent encore par `CommandeSauvegarde`. Elles basculent sur `Vente.table` à l'étape 4.

  / Written alongside the existing orders; reads switch at step 4.
- **PROTECT** : une table qui a eu une addition ne se supprime plus en base. Elle s'archive, comme le fait déjà la caisse (`supprimer_la_table`). Sinon, son addition en cours perdrait sa table et ressemblerait à une vente en pause (règle déduite de l'étape 6). / A table with a bill is archived, never deleted.

**Pourquoi / Why :**
- C'est le socle de la fusion : la vente d'une table se retrouvera par `Vente.table`, et non plus par ses commandes. / Groundwork to find a table's sale without the order objects.

**Pas de reprise de données** : le mode table n'est utilisé qu'en dev. / No data migration: tables are dev-only.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models_vente.py` | Champ `table` (PROTECT, hors empreinte) |
| `BaseBillet/migrations/0231_vente_table.py` | Nouvelle migration |
| `BaseBillet/services_vente.py` | `ouvrir_vente(..., table=None)` |
| `laboutik/services_table.py` | La vente de l'addition est ouverte avec sa table |
| `laboutik/views.py` | Les 4 ouvertures de vente qui suivent `_addition_de_table_postee` passent la table |
| `tests/pytest/test_lignes_des_la_commande.py` | 3 tests : une seule vente par table sur plusieurs envois, table payée sans addition, suppression refusée (ProtectedError) |

**i18n :** aucune nouvelle chaîne. Le libellé « Table » existe déjà. / No new string.

**Admin :** la suppression d'une table qui a eu une vente est refusée par Django, sur la page « objets protégés ». La garde de l'admin des tables est réécrite à l'étape 4.

---

## Comment tester (a la main) / Manual test
1. Appliquer la migration : `poetry run python manage.py migrate_schemas --executor=multiprocessing`.
2. Envoyer un article à une table, puis un 2ᵉ envoi.
3. Dans un shell Django : `Vente.objects.filter(table=<la table>)` rend **une** vente EN_ATTENTE.
4. Encaisser la table. La vente est REGLEE et porte toujours la table.
5. Admin > Tables : supprimer cette table. Django refuse (objets protégés). Archiver reste possible.
