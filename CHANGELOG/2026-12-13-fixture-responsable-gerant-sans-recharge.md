# Fixture : un gérant sans recharge, en tête de la liste d'ouverture / Fixture: a manager without top-up, first in the opening list

**Date :** 2026-12-13
**Migration :** Non

## Resume / Summary
**Quoi / What :** les données de démo de la caisse (`create_test_pos_data`) créent un responsable
de caisse « Admin Gérant » : mode gérant, pas de mode recharge, pas de carte NFC, tous les points
de vente. Il apparaît en premier dans la liste de l'écran d'ouverture.
/ The POS demo data now creates an "Admin Gérant" register manager: manager mode, no top-up, no
NFC card, every point of sale. It is first in the opening screen list.

**Pourquoi / Why :** aucun responsable de démo ne permettait d'ouvrir le mode gérant depuis la
liste. Le caissier de démo a la recharge, il ouvre donc seulement par sa carte.
/ No demo manager could open manager mode from the list: the demo cashier has top-up, so it
opens only with its card.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/management/commands/create_test_pos_data.py` | Nouveau cas « Admin Gérant » en tête de `cas_des_responsables_de_demo` |

---

## Comment tester (a la main) / Manual test
### Test 1 — scénario nominal
1. `docker exec lespass_django poetry run python manage.py create_test_pos_data`
2. Ouvrir la caisse, choisir « Ouvrir sans carte ».
3. « Admin Gérant » est le premier bouton de la liste.
4. Le choisir : les 6 points de vente sont proposés, le mode gérant est disponible.
5. Les tuiles de recharge et la recharge depuis le check carte sont refusées.

### Verifs DB
```
docker exec lespass_django poetry run python manage.py tenant_command shell -s lespass -c "
from laboutik.models import responsables_choisissables_dans_la_liste as l
for r in l(): print(r.nom_affiche(), r.edit_mode, r.mode_recharge, r.points_de_vente.count())"
```
Première ligne attendue : `Admin Gérant True False 6`.
