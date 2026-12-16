# Une seule vente, étape 6 : la vente en pause est une vente en attente / One sale, step 6: a paused sale is a pending sale

**Date :** 2026-12-09
**Migration :** Non / No

## Resume / Summary
**Quoi / What :**
- **Mettre en pause écrit une `Vente` EN_ATTENTE sans table, et ses lignes O** (`VentesEnPauseViewSet.mettre_en_pause`). Les lignes sont écrites au prix du moment, comme une commande de table, par `_ecrire_les_lignes_dans_la_vente` (nouvelle fonction, partagée avec la table et le partage). Plus aucune `CommandeSauvegarde` EN_PAUSE n'est créée.
  - Rien n'est encaissé : pas de numéro, pas d'empreinte, pas de règlement. Le stock n'est **pas sorti**, mais il est **réservé** : une autre caisse ne peut pas vendre ce qui est mis de côté. Les pastilles de stock des caisses sont mises à jour.
  - Nouveau refus : un stock insuffisant refuse la pause (mêmes messages que l'encaissement).

  / Pausing writes a pending sale and its CREATED lines; stock is reserved, not taken out.
- **La règle qui reconnaît une pause** est dans une seule fonction, `ventes_en_pause_du_lieu()` (`laboutik/services_ventes_en_pause.py`) : vente de caisse (LABOUTIK), nature VENTE, EN_ATTENTE, sans table, sans règlement, avec au moins une ligne. Elle écarte l'addition d'une table (elle a sa table), un partage commencé au comptoir (il a un règlement), une vente en ligne (autre origine) et un vidage de carte (autre nature). / One function holds the deduced rule.
- **Reprendre** ne change pas pour le caissier (décision du 09/12) : sous verrou, les lignes repartent dans le panier de la caisse, modifiable avec + et −, puis les lignes et la vente en pause sont effacées. Le paiement écrit une nouvelle vente, aux prix du moment, avec tous les moyens. Deux lignes du même tarif reviennent en une seule ligne de panier. / Resume is unchanged for the cashier.
- **Supprimer** une pause et **la clôture forcée** effacent ses lignes O puis sa vente, sous verrou de la vente : la règle est relue après le verrou (une autre caisse a pu la reprendre). Le stock réservé redevient disponible. / Delete and forced closure erase lines then sale, under lock.
- L'écran Ventes envoie `uuid_vente` au lieu de `uuid_commande` (Reprendre, Supprimer).
- Texte d'aide de la clôture corrigé : « Leur stock réservé redevient disponible. » (avant : « Les articles des tables restent sortis du stock. », faux depuis l'étape 1).

**Pourquoi / Why :** la pause ne dépend plus des commandes. Il ne reste que les routes historiques et l'écriture en double des commandes de table, à retirer à l'étape 7. / Pauses no longer depend on orders.

**À savoir / Good to know :**
- Une pause plus ancienne que le délai de vérification apparaît dans le filtre « Ventes à vérifier » de l'admin (vente EN_ATTENTE sans paiement Stripe). C'est une vente en attente : ce n'est pas faux. / An old pause shows in the admin "to check" filter.
- Aucune reprise de données : les commandes EN_PAUSE existantes (dev seulement) ne sont plus lues. / Old paused orders are no longer read.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/services_ventes_en_pause.py` | Réécrit sur `Vente` + `LigneArticle` : `ventes_en_pause_du_lieu`, `ouvrir_la_vente_en_pause`, reprise et suppression sous verrou ; `mettre_le_panier_en_pause` et `commandes_en_pause` retirés |
| `laboutik/views.py` | `_ecrire_les_lignes_dans_la_vente` (nouveau) ; `VentesEnPauseViewSet` sur la vente (contrôle du stock, `uuid_vente`) ; commentaires de la reprise et de la fin de service |
| `laboutik/templates/laboutik/partial/_ventes_en_pause.html` | `uuid_vente` |
| `laboutik/templates/laboutik/partial/hx_cloture_tables_ouvertes.html` | Texte d'aide corrigé |
| `tests/pytest/test_ventes_en_pause.py` | Tests sur la vente ; nouveaux : la pause réserve son stock, un partage commencé / une table / une vente en ligne ne sont pas des pauses |
| `tests/e2e/test_caisse_ventes_en_pause.py` | La fixture efface les ventes en pause |

**i18n :** 1 nouvelle chaîne (msgid FR) : « Tout clôturer quand même annule les additions des tables et supprime les ventes en pause : elles ne seront jamais encaissées. Leur stock réservé redevient disponible. » L'ancienne (« … Les articles des tables restent sortis du stock. ») n'est plus utilisée. Le workflow de traduction est à lancer par le mainteneur.

---

## Comment tester (a la main) / Manual test
1. Au comptoir, panier de 2 bières et 1 burger, « Mettre en pause ». Le panier se vide.
2. Admin, Ventes : une vente « En attente », sans table, avec 3 articles en statut O. Le stock de la bière n'a pas bougé.
3. Si la bière a un stock bloquant de 3 : mettre en pause 2 bières, puis essayer de vendre 2 bières sur une autre caisse → refus de stock.
4. Écran Ventes : « 1 vente en attente », le total, les articles. « Reprendre » ouvre la caisse, panier rempli. Modifier le panier, payer (espèces, CB, ou carte NFC). Dans l'admin, la vente en pause a disparu, une nouvelle vente est réglée.
5. Recharger la page de reprise : bandeau « n'est plus disponible », panier vide.
6. Mettre en pause, puis « Supprimer » (deux clics) : la vente et ses lignes disparaissent de l'admin, le stock réservé est libéré.
7. Mettre en pause, puis clôturer la caisse : l'alerte liste la pause ; « Tout clôturer quand même » l'efface et fait le Z.
8. Un partage commencé au comptoir (une part payée, « Reprendre plus tard ») apparaît toujours comme « Partage commencé », jamais comme une pause.
9. E2E : `tests/e2e/test_caisse_ventes_en_pause.py`.
