# Fiche utilisateur admin : plus de fausse erreur sur une URL sans UUID / Admin user page: no false error on a non-UUID URL

**Date :** 2026-11-29
**Migration :** Non

## Resume / Summary
**Quoi / What :** la page `/admin/AuthBillet/humanuser/<x>/change/` n'écrit plus d'erreur dans les logs quand `<x>` n'est pas un UUID (ex : `export`). Django redirige toujours vers l'accueil de l'admin avec « cet objet n'existe pas ».
/ The admin user change page no longer logs an error when the object id is not a UUID. Django still redirects to the admin index.

**Pourquoi / Why :** `HumanUserAdmin` n'a pas de page d'export. Une visite de `/humanuser/export/` est redirigée par Django vers `/humanuser/export/change/`. Le calcul des encarts évènements/adhésions levait alors une `ValidationError`, logguée en erreur et remontée dans Sentry (issue BILLETTERIE-COOP-WB).
/ `/humanuser/export/` falls back to the change view; the bookings/memberships panels raised a `ValidationError`, logged as an error and sent to Sentry.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin_tenant.py` | `HumanUserAdmin.changeform_view`, bloc 2 : `except ValidationError: pass` avant le `except Exception` qui loggue |
| `tests/pytest/test_admin_fiche_utilisateur_url_invalide.py` | Nouveau test : redirection 302 et aucune erreur logguée |

---

## Comment tester (a la main) / Manual test
### Test 1 — URL sans UUID
1. Se connecter à l'admin d'un lieu.
2. Ouvrir `https://lespass.tibillet.localhost/admin/AuthBillet/humanuser/export/`.
3. Vérifier : redirection vers l'accueil de l'admin, message « n'existe pas ».
4. Vérifier dans les logs du serveur : aucune ligne `encarts évènements/adhésions indisponibles`.

### Test 2 — fiche normale
1. Ouvrir la fiche d'un utilisateur qui a des réservations et des adhésions.
2. Vérifier : les encarts évènements et adhésions s'affichent comme avant.

### Verifs DB / Playwright
- Test auto : `make test ARGS="tests/pytest/test_admin_fiche_utilisateur_url_invalide.py"`
