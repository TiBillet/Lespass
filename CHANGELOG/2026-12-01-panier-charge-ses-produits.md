# La caisse ne charge que les produits du panier / The POS only loads the cart's products

**Date :** 2026-12-01
**Migration :** Non

## Resume / Summary
**Quoi / What :** `_extraire_articles_du_panier` (`laboutik/views.py`) ne charge plus tous les
produits du point de vente (avec leurs tarifs) à chaque vente : seulement ceux du panier
(`uuid__in`). Les contrôles ne changent pas : un produit d'un autre point de vente ou un tarif
non vendable reste refusé. Un identifiant qui n'est pas un UUID est écarté avant la requête,
puis refusé comme avant.
/ Only the cart's products are loaded, not the whole point of sale. Same checks.

**Pourquoi / Why :** au banc de charge, cette fonction prenait 10,6 % du processeur des
workers (elle tourne deux fois par vente). Voir
`TECH_DOC/SESSIONS/CHARGE/CHANTIER-11-panier-charge-ses-produits.md`.
/ 10.6% of worker CPU under load.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/views.py` | `_extraire_articles_du_panier` : filtre `uuid__in` sur les produits du panier ; dictionnaire renommé `produits_du_panier_presents_dans_le_pv` |
| `tests/pytest/test_caisse_panier_charge_seulement_ses_produits.py` | nouveau : 3 tests |
| `TECH_DOC/SESSIONS/CHARGE/CHANTIER-11-panier-charge-ses-produits.md` | fiche du chantier, mesure avant / après |

---

## Comment tester (a la main) / Manual test
1. `docker exec lespass_django poetry run pytest tests/pytest/test_caisse_panier_charge_seulement_ses_produits.py -v`
   -> 3 passés.
2. En dev, en caisse : un panier de 2 articles, puis VALIDER, puis payer en espèces et par carte.
   La vente aboutit, avec les bons prix.
