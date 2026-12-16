# Les fusions de wallet ne s'affichent plus dans l'historique / Wallet merges hidden from transaction history

**Date :** 2026-12-16
**Migration :** Non

## Resume / Summary
**Quoi / What :** quand une carte anonyme chargée est liée à un compte, son solde rejoint le wallet de la personne par une transaction de fusion (`FUS`). Cette ligne n'apparaît plus dans **Mon compte › Historique**, ni dans la fiche de la personne vue par l'admin du lieu. Les autres transactions sont inchangées. Les journaux d'audit (admin `fedow_core` › Transactions, transactions par monnaie) gardent les fusions.
/ When a loaded anonymous card is linked to an account, its balance joins the person's wallet through a merge transaction (`FUS`). That row is no longer shown in My account › History nor in the admin's profile of the person. Audit logs keep merges.
**Pourquoi / Why :** issue #153. Une fusion n'est ni un achat, ni une recharge : l'argent de la personne n'a pas bougé. La ligne s'affichait à moitié vide (« Liaison d'email », sans montant ni lieu) et prêtait à confusion.
/ Issue #153: a merge is not a money movement for the person; the half-empty row was confusing.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/views.py` | `MyAccount.admin_my_cards` et `MyAccount.transactions_table` : les transactions `FUS` sont retirées avant le rendu |
| `pages/templates/pages/classic/vues/compte/partials/transaction_history.html` | Retrait des conditions `tr.action != "FUS"`, devenues inutiles |
| `pages/templates/pages/V2/vues/compte/partials/transaction_history.html` | Idem |
| `Administration/templates/admin/membership/wallet_info.html` | Idem |
| `tests/pytest/test_historique_sans_fusion_de_wallet.py` | Nouveau : les deux vues ne transmettent pas la fusion ; sans fusion, l'historique ressort entier |

**Limite connue / Known limit :** Mon compte ne lit que la première page de Fedow (10 lignes). Une page qui contient une fusion affiche une ligne de moins.

---

## Comment tester (a la main) / Manual test

### Test 1 — scenario nominal
1. Charger une carte anonyme à une caisse (n'importe quel montant non nul).
2. Lier cette carte à un compte (scan du QR code de la carte, puis connexion).
3. Ouvrir **Mon compte › Historique** : la recharge et les achats apparaissent, aucune ligne « Liaison d'email ».
4. Dans l'admin du lieu, ouvrir la fiche de cette personne, bloc des transactions : même résultat.

### Test 2 — cas limites
- Carte **vide** liée à un compte : Fedow ne crée aucune fusion, rien ne change.
- Admin `fedow_core` › Transactions (lieu V2) : la fusion est toujours listée, avec l'action « Fusion ».

### Verifs DB / Playwright
- Pytest : `docker exec lespass_django poetry run pytest tests/pytest/test_historique_sans_fusion_de_wallet.py -v`
- Pas de scénario Playwright : le filtre est côté serveur.
