# Le bouton « Valider » d'une adhésion marche pour un superuser / The membership "Validate" button works for a superuser

**Date :** 2026-12-16
**Migration :** Non
**Documentation :** Aucune page : correction de droits, l'écran ne change pas.

## Resume / Summary
**Quoi / What :** les boutons de la fiche adhésion dans l'admin (« Valider », édition des champs du formulaire) suivent maintenant la même règle que l'admin : superuser, ou admin actif du lieu.
/ Membership admin buttons now follow the admin's own rule: superuser, or active venue admin.

**Pourquoi / Why :** un superuser qui n'est pas admin du lieu ouvrait la fiche, mais chaque clic sur « Valider » renvoyait un 403 sans rien afficher. Il a recliqué 8 fois en 30 secondes, et CrowdSec a banni son adresse IP pendant 24 h sur tous les lieux.
/ A superuser who is not a venue admin could open the membership page, but every "Validate" click got a silent 403. Eight clicks in 30 seconds made CrowdSec ban the IP for 24 h.

**Ce qui reste / Still open :** l'admin n'affiche toujours rien quand htmx reçoit une erreur. Un admin dont la session a expiré peut donc encore recliquer sur un bouton muet, et se faire bannir de la même façon.
/ The admin still shows nothing on an htmx error response: an expired session can still lead to the same ban.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/views.py` | `MembershipMVT` : suppression du contrôle plus strict dans `admin_accept` et de `_check_tenant_admin` (5 appels). Le seul contrôle est `get_permissions` (`TenantAdminPermission`), la règle de l'admin Unfold |
| `tests/pytest/test_membership_actions_admin_superuser.py` | Nouveau : superuser, admin du lieu, compte connecté non admin, visiteur anonyme |

---

## Comment tester (a la main) / Manual test

### Test 1 — superuser qui n'est pas admin du lieu
1. Se connecter avec un compte superuser absent des admins du lieu.
2. Ouvrir une adhésion au statut « en attente de validation » dans l'admin.
3. Cliquer sur « Valider ».
4. Attendu : le message de succès s'affiche, l'adhésion passe en « validée par l'admin », le mail de paiement part.

### Test 2 — compte non admin
1. Avec un compte connecté qui n'est ni superuser ni admin du lieu, envoyer `POST /memberships/<uuid>/admin_accept/`.
2. Attendu : 403, le statut ne change pas.

### Verifs automatiques
```bash
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest /DjangoFiles/tests/pytest/test_membership_actions_admin_superuser.py -v"
```
