# Point de vente Cashless retiré : tout passe par le check carte / Cashless point of sale removed: everything goes through "check card"

**Date :** 2026-12-13
**Migration :** Oui — `laboutik 0009_cacher_les_points_de_vente_cashless` (données seules).
`docker exec lespass_django poetry run python manage.py migrate_schemas laboutik`

## Resume / Summary
**Quoi / What :** le type de point de vente « Cashless » n'est plus utilisé.
- L'admin ne propose plus que Direct et Billetterie à la création d'un point de vente.
- Les points de vente Cashless existants sont cachés (`hidden=True`, migration 0009). Ils
  n'apparaissent plus ni dans la liste de l'admin, ni dans le choix des points de vente d'un
  responsable de caisse, ni dans la caisse. Ils restent en base et dans la compta : des ventes
  passées y sont rattachées.
- Le signal `post_save` d'Asset crée toujours le produit de recharge et ses 4 tarifs, mais ne le
  rattache plus aux points de vente Cashless.
- Les fixtures (`create_test_pos_data`) ne créent plus le point de vente Cashless. La démo v2
  vend ses recharges au bar. Le banc de charge recharge depuis « Accueil Festival ».
- Le code retiré est gardé **en commentaire** (gabarit de paiement, signal, fixtures) : il pourra
  servir à vendre des recharges dans le panier, par exemple une recharge et une adhésion ensemble.

/ The "Cashless" POS type is no longer used. Admin offers only Direct and Ticketing. Existing
Cashless POS are hidden (migration 0009), kept in the DB and in accounting. The Asset signal no
longer attaches top-ups to them. Fixtures no longer create one. Removed code is kept commented out
for a future "top-up in the cart" feature.

**Pourquoi / Why :** les recharges et le vidage de carte se font depuis le bouton « check carte »,
sur tous les points de vente. Le point de vente Cashless faisait doublon.
/ Top-ups and card emptying happen from the "check card" button, on every POS.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/laboutik.py` | Cashless retiré des types proposés (description en commentaire) ; PV Cashless exclus de la liste et du choix des PV d'un responsable |
| `laboutik/models.py` | Commentaire du type CASHLESS (constante gardée : des lignes « C » existent) |
| `laboutik/migrations/0009_cacher_les_points_de_vente_cashless.py` | Nouveau : `hidden=True` sur les PV « C » |
| `laboutik/templates/laboutik/partial/hx_display_type_payment.html` | Branche `comportement == "C"` mise en commentaire |
| `laboutik/serializers.py` | Docstring : types créés depuis la caisse |
| `fedow_core/signals.py` | Rattachement des recharges aux PV Cashless mis en commentaire |
| `laboutik/management/commands/create_test_pos_data.py` | PV Cashless et ses rattachements en commentaire ; retiré des responsables de démo |
| `Administration/management/commands/_demo_data_v2_ventes.py` | Recharges de démo vendues au bar |
| `Administration/management/commands/preparer_banc_de_charge.py` | Terminaux de recharge sur « Accueil Festival » |
| `tests/pytest/test_admin_point_de_vente_type.py` | Direct + Billetterie ; nouveau test : PV Cashless absent de l'admin |
| `tests/pytest/test_asset_recharge_signal.py` | Le produit n'est plus rattaché au PV Cashless |
| `tests/pytest/test_pos_models.py` | Aucun PV Cashless visible |
| `tests/pytest/test_pos_views_data.py`, `test_panneau_article_mode_gerant.py`, `test_retour_carte_recharge.py` | Ajustements (type Direct, docstrings) |
| `tests/e2e/test_check_carte_simulateur_nfc.py` | Remplace `test_pos_cashless_simulateur_nfc.py` : le check carte démarre le lecteur et lit la carte |
| `tests/e2e/test_recharge_pos_puis_qrcode.py` | La recharge passe par le check carte, sur le PV « Mix » |
| `tests/e2e/test_federation_asset_fedow_core.py` | Le produit de recharge n'est rattaché à aucun PV |

---

## Comment tester (a la main) / Manual test
### Test 1 — admin
1. Admin > Points de vente > Ajouter : seuls « Direct » et « Billetterie » sont proposés.
2. La liste des points de vente ne montre aucun point de vente Cashless.
3. Admin > Responsables de caisse > Ajouter : aucun point de vente Cashless dans le choix.

### Test 2 — caisse
1. Ouvrir la caisse : aucun point de vente « Cashless » dans la liste.
2. Sur le Bar, toucher « CHECK CARTE », poser une carte client.
3. Avec un responsable en mode recharge : les tuiles de recharge s'affichent, la recharge
   s'encaisse sur le Bar.

### Test 3 — nouvelle monnaie
1. Créer une monnaie locale dans l'admin.
2. Le produit « Recharge <nom> » existe, avec 4 tarifs, et n'est dans aucun point de vente.
3. Il apparaît dans les tuiles de recharge du check carte.

### Verifs DB
```
docker exec lespass_django poetry run python manage.py tenant_command shell -s lespass -c "
from laboutik.models import PointDeVente as P
print(list(P.objects.filter(comportement='C').values_list('name', 'hidden')))"
```
Attendu : chaque point de vente Cashless a `hidden=True`.
