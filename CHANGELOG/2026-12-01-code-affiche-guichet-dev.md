# Code de connexion affiché sur le guichet en dev / Login code shown on the desk in dev

**Date :** 2026-12-01
**Migration :** Non

## Resume / Summary
**Quoi / What :** sur un serveur lancé avec `DEBUG=1` **et** `TEST=1`, l'étape « code » du
guichet affiche le code envoyé par mail, et un bouton pour redemander un code avec l'email
admin (`ADMIN_EMAIL` du `.env`).
/ With `DEBUG=1` **and** `TEST=1`, the desk code step shows the emailed code, and a button
to ask a code for the admin email (`ADMIN_EMAIL`).

**Pourquoi / Why :** la connexion par code a supprimé l'ancien lien « TEST MODE ». En dev et
en démo, on devait lire le code dans le journal du serveur.
/ The code login removed the old "TEST MODE" link; in dev the code was only in the server log.

Le verrou `DEBUG and TEST` est vérifié deux fois : à l'écriture du code en clair dans le cache,
et à sa lecture par le guichet. Un seul des deux réglages ne suffit pas.
/ The `DEBUG and TEST` gate is checked on write and on read.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `AuthBillet/connexion_par_code.py` | Clé `code_en_clair_dev` écrite si DEBUG et TEST ; `lire_le_code_a_afficher_en_dev()` |
| `AuthBillet/views_sso.py` | `rendre_l_etape_code()` passe le code et l'email admin au gabarit |
| `AuthBillet/templates/sso/partials/etape_code.html` | Encart « Mode dev » + bouton email admin |
| `tests/pytest/test_sso_guichet.py` | 6 tests (affichage, bouton admin, verrou à l'écriture et à la lecture) |

---

## Comment tester (a la main) / Manual test
### Test 1 — code affiché
1. Serveur de dev (`DEBUG=1`, `TEST=1`), aller sur `https://lespass.tibillet.localhost/`.
2. « Se connecter », taper un email quelconque, demander le code.
3. L'étape 2 affiche « Mode dev : le code est XXXXXX ». Le taper : connecté, retour sur le lieu.

### Test 2 — connexion admin
1. À l'étape 2, cliquer sur l'email admin sous « Pour être admin, connectez-vous avec cet email ».
2. Un nouveau code est demandé pour l'admin ; l'encart affiche ce code.
3. Le taper : connecté en admin.

### Test 3 — production
1. Avec `TEST=0` (ou `DEBUG=0`), refaire le test 1 : aucun encart « Mode dev ».
