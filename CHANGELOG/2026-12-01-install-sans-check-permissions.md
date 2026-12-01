# `install` marche sur l'image de prod ; articles de commande visibles en admin / `install` works on the prod image; order articles visible in admin

**Date :** 2026-12-01
**Migration :** Non

## Resume / Summary
**Quoi / What :**
1. La commande `check_permissions` est supprimée, avec son appel dans `install`. Elle effaçait
   toutes les permissions Django, les recréait avec `update_permissions` (paquet
   `django_extensions`), puis remplissait le groupe `staff`. Aucun code ne lit plus ces
   permissions ni ce groupe : chaque admin écrit ses droits avec
   `TenantAdminPermissionWithRequest`. Django crée déjà les permissions à chaque `migrate`.
   Même décision que sur la branche `V2` (commits `a7beab0c` et `aef40c5e`).
2. L'inline des articles d'une commande de restaurant (`ArticleCommandeSauvegardeInline`)
   écrit maintenant ses quatre droits. Sans `has_view_permission`, Django demandait la
   permission native `laboutik.view_articlecommandesauvegarde`, qu'aucun admin de lieu n'a :
   les articles étaient invisibles, sauf pour le superuser. Lecture seule, comme avant.
/ `check_permissions` removed (dead code, needed `django_extensions`, absent from the prod
image). The restaurant order articles inline is now visible to venue admins, read-only.

**Pourquoi / Why :** depuis que l'image de prod n'installe plus le groupe dev de Poetry,
`manage.py install` plantait : `CommandError: Unknown command: 'update_permissions'`. Seule une
installation neuve est touchée (`install` s'arrête si un domaine existe déjà). Trouvé en
préparant le banc de charge sur un serveur distant.
/ `install` crashed on the prod image since the dev group was removed from it.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/management/commands/check_permissions.py` | supprimé |
| `Administration/management/commands/install.py` | appel `call_command('check_permissions')` et import `call_command` retirés |
| `Administration/admin/laboutik.py` | `ArticleCommandeSauvegardeInline` : `has_view_permission` (admin du lieu) et `has_change_permission` (refusé) |
| `tests/pytest/test_admin_commande_restaurant_visible.py` | nouveau : 2 tests |

---

## Comment tester (a la main) / Manual test
1. `docker exec lespass_django poetry run pytest tests/pytest/test_admin_commande_restaurant_visible.py -v`
   -> 2 passés.
2. En dev, connecté avec un admin de lieu qui n'est pas superuser : admin, Commandes de
   restaurant, ouvrir une commande. Les articles s'affichent, sans bouton d'ajout ni de suppression.
