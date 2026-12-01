# Code de connexion affiché sur le guichet en dev / Login code shown on the desk in dev

**Date :** 2026-12-01
**Migration :** Non

## Resume / Summary
**Quoi / What :** sur un serveur lancé avec `DEBUG=1` **et** `TEST=1`, l'étape « email » du
guichet propose l'email admin (`ADMIN_EMAIL` du `.env`) : un clic demande un code pour lui.
L'étape « code » affiche ensuite le code envoyé par mail, quel que soit l'email.
/ With `DEBUG=1` **and** `TEST=1`, the desk email step offers the admin email (one click asks
a code for it), and the code step shows the emailed code.

**Pourquoi / Why :** la connexion par code a supprimé l'ancien lien « TEST MODE ». En dev et
en démo, on devait lire le code dans le journal du serveur.
/ The code login removed the old "TEST MODE" link; in dev the code was only in the server log.

Le verrou `DEBUG and TEST` est vérifié deux fois : à l'écriture du code en clair dans le cache,
et à sa lecture par le guichet. Un seul des deux réglages ne suffit pas.
Le code en clair est effacé dès qu'il ne peut plus servir (bon code, ou trop d'essais).
/ The `DEBUG and TEST` gate is checked on write and on read. The plain code is deleted
once it can no longer be used.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `AuthBillet/connexion_par_code.py` | Clé `code_en_clair_dev` écrite si DEBUG et TEST ; `lire_le_code_a_afficher_en_dev()`, `lire_l_email_admin_a_afficher_en_dev()`, `effacer_le_code_affiche_en_dev()` |
| `AuthBillet/views_sso.py` | L'étape email reçoit l'email admin, l'étape code reçoit le code |
| `AuthBillet/templates/sso/partials/etape_email.html` | Bouton « Mode dev » avec l'email admin |
| `AuthBillet/templates/sso/partials/etape_code.html` | Encart « Mode dev » avec le code |
| `tests/pytest/test_sso_guichet.py` | 7 tests (lien admin, code affiché, verrous à l'écriture et à la lecture, code déjà utilisé) |

---

## Comment tester (a la main) / Manual test
### Test 1 — code affiché
1. Serveur de dev (`DEBUG=1`, `TEST=1`), aller sur `https://lespass.tibillet.localhost/`.
2. « Se connecter », taper un email quelconque, demander le code.
3. L'étape 2 affiche « Mode dev : le code est XXXXXX ». Le taper : connecté, retour sur le lieu.

### Test 2 — connexion admin
1. À l'étape email, cliquer sur l'email admin dans l'encart « Mode dev ».
2. L'étape du code s'affiche, avec le code de l'admin.
3. Le taper : connecté en admin, `/admin/` s'ouvre.

### Test 3 — production
1. Avec `TEST=0` (ou `DEBUG=0`), refaire les tests 1 et 2 : aucun encart « Mode dev », ni
   d'email admin.
