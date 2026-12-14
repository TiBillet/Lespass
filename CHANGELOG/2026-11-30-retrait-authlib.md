# Retrait de la dépendance authlib / Removing the authlib dependency

**Date :** 2026-11-30
**Migration :** Non

## Resume / Summary

**Quoi / What :** `authlib` est retiré de `pyproject.toml` et de `poetry.lock`. Sa dépendance `joserfc` part avec lui.
/ `authlib` is removed from `pyproject.toml` and `poetry.lock`, along with its `joserfc` dependency.

**Pourquoi / Why :** plus aucun code n'utilise `authlib` depuis le retrait du SSO Communecter. La dépendance restait dans le lock et faisait remonter des alertes de sécurité (CVE-2026-96760 / GHSA-6v38-4h7w-rj9h, versions < 1.9.0) sur un code jamais appelé.
/ No code uses `authlib` since the Communecter SSO was removed. The leftover dependency triggered security alerts on code that is never called.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `pyproject.toml` | Ligne `authlib = "^1.2.1"` supprimée |
| `poetry.lock` | Blocs `authlib` et `joserfc` supprimés, `content-hash` mis à jour. Aucune autre version ne change. |

---

## Comment tester (a la main) / Manual test

### Test 1 — Django démarre sans authlib
1. `docker exec lespass_django poetry install` (retire `authlib` du venv).
2. `docker exec lespass_django poetry run python manage.py check` : aucune erreur attendue.
3. Ouvrir `https://lespass.tibillet.localhost/` et se connecter : la page répond normalement.

### Déploiement
- Après le pull, lancer `poetry install` dans le conteneur pour retirer `authlib` du venv. Sans cette étape, rien ne casse : le paquet reste installé mais inutilisé.
