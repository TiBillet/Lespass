# Nombre d'utilisations des codes promo / Promo code usage count

**Date :** 2026-12-07
**Migration :** Oui — `BaseBillet/migrations/0251_remove_promotionalcode_usage_count.py`
(suppression du champ `PromotionalCode.usage_count`).
Commande : `docker exec lespass_django poetry run python manage.py migrate_schemas`

## Resume / Summary

**Quoi / What :** l'admin des codes promo affiche enfin le nombre d'utilisations de chaque
code (colonne et champ « Utilisations »). Le compte est calculé à partir des lignes de vente
qui portent le code : billets payés ou confirmés, remboursements déduits. Il inclut toutes
les ventes passées. La limite d'utilisation (`usage_limit`) est maintenant appliquée.
/ The promo code admin now shows each code's usage count, computed from the sale lines
carrying the code (paid or confirmed tickets, refunds deducted, past sales included). The
usage limit is now enforced.

**Pourquoi / Why :** le champ `usage_count` n'était incrémenté par aucun parcours de vente.
Il affichait toujours 0, et la limite d'utilisation ne bloquait jamais (issue #493).
/ `usage_count` was never incremented: it always showed 0 and the usage limit never blocked.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py` | `PromotionalCode` : champ `usage_count` supprimé, méthode `nombre_d_utilisations()` ; `is_usable()` et `remaining_uses()` l'utilisent |
| `BaseBillet/migrations/0251_remove_promotionalcode_usage_count.py` | Suppression du champ |
| `Administration/admin/prices.py` | Colonne et champ en lecture seule « Utilisations » |
| `tests/pytest/test_code_promo_nombre_d_utilisations.py` | Nouveaux tests du compte et de la limite |
| `tests/pytest/test_panier_session.py` | Cas « code épuisé » : une vraie ligne de vente remplace `usage_count=1` |
| `TECH_DOC/SESSIONS/PANIER/SPEC.md` | Point C6 marqué corrigé |

---

## Comment tester (a la main) / Manual test

### Test 1 — compte d'un code utilisé
1. Admin > Codes promotionnels : créer un code -100 % sur un produit billet.
2. Réserver 2 billets de ce produit avec le code (commande gratuite).
3. Revenir à la liste des codes : la colonne « Utilisations » affiche 2.
4. Ouvrir la fiche du code : le champ « Utilisations » affiche 2, en lecture seule.

### Test 2 — limite d'utilisation
1. Mettre la limite du code du test 1 à 2.
2. « Utilisations restantes » affiche 0.
3. Essayer de réserver avec le code : il est refusé.

### Test 3 — remboursement
1. Un code utilisé sur 3 billets payés.
2. Rembourser 1 billet depuis l'admin.
3. La colonne « Utilisations » passe à 2.

### Test 4 — panier non payé
1. Ajouter un billet avec le code, aller jusqu'à Stripe, ne pas payer.
2. Le compte ne bouge pas.

### Verifs DB / Playwright
- Tests automatiques : `make test ARGS="tests/pytest/test_code_promo_nombre_d_utilisations.py"`
- En shell : `PromotionalCode.objects.get(name="…").nombre_d_utilisations()`
