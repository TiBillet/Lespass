# Les liens « Documentation » mènent à doc.tibillet.coop / "Documentation" links lead to doc.tibillet.coop

**Date :** 2026-12-15
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/

## Resume / Summary
**Quoi / What :** tous les liens vers la documentation (admin, site vitrine, embarquement, pages
d'erreur, mails) mènent à `https://doc.tibillet.coop/` au lieu de l'ancienne page notes.liiib.re.
/ All documentation links now lead to https://doc.tibillet.coop/ instead of the former
notes.liiib.re page.

**Pourquoi / Why :** la documentation a déménagé sur doc.tibillet.coop (EmDash).
/ The documentation moved to doc.tibillet.coop (EmDash).

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `TiBillet/settings.py` | `DOCUMENTATION_URL = "https://doc.tibillet.coop/"` (seule écriture de l'adresse) |
| `laboutik/views.py` | `URL_DOCUMENTATION_APPLICATION_ANDROID` → `https://doc.tibillet.coop/docs/installer-lapplication-laboutik` (page « caisse refusée, télécharger l'application ») |

---

## Comment tester (a la main) / Manual test

1. Admin d'un lieu : bouton « Documentation ». Attendu : `https://doc.tibillet.coop/`.
2. Site vitrine (schéma public) : menu « Documentation ».
3. Pages d'erreur : liens utiles.
