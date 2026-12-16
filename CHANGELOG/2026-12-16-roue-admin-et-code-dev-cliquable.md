# Roue crantée pour l'admin, blocs dev du guichet cliquables et en arc-en-ciel / Gear icon for admin, clickable rainbow dev blocks at the desk

**Date :** 2026-12-16
**Migration :** Non
**Documentation :** Aucune page : icône de la barre et aide réservée aux serveurs de dev et de démo.

## Resume / Summary
**Quoi / What :** Le lien vers l'administration, dans la barre du haut, montre une roue crantée au lieu d'un cadenas ouvert. Au guichet de connexion, en dev et en démo, le code à 6 chiffres affiché se clique pour se connecter, comme l'email admin. Les deux aides sont placées au-dessus du champ à remplir, avec un contour arc-en-ciel qui défile (comme le service offert de la tireuse) et des étincelles qui clignotent autour.
/ The admin link in the top bar shows a gear instead of an open padlock. At the login desk, in dev and demo, the shown 6-digit code is clickable to log in, like the admin email. Both helpers sit above the input, with a scrolling rainbow border (like the tap's free service) and twinkling sparkles.

**Pourquoi / Why :** La roue crantée dit « réglages, administration » ; le cadenas faisait penser à une connexion. Un clic sur le code évite de le recopier pendant les démos ; l'arc-en-ciel rend ces aides repérables et amusantes en démonstration.
/ A gear reads as "settings, administration"; the padlock suggested a login. Clicking the code avoids retyping it during demos; the rainbow makes these helpers easy to spot and fun in demos.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `pages/templates/pages/V2/partials/navbar.html` | SVG roue crantée à la place du cadenas ouvert |
| `AuthBillet/templates/sso/partials/etape_email.html` | Texte d'accueil sorti du formulaire ; bloc « email admin » (dev) placé entre ce texte et le champ « Adresse email » |
| `AuthBillet/templates/sso/partials/etape_code.html` | Bloc « code » (dev) devenu un formulaire : un clic envoie le code à `/sso/code/verifier/` |
| `AuthBillet/templates/sso/guichet.html` | Style des blocs dev (`.sso-mode-dev`, `.sso-etincelle`) : contour arc-en-ciel en bandes qui défilent, étincelles ; coupés si « réduire les animations » |
| `tests/pytest/test_sso_guichet.py` | Deux tests lisent le code dans le champ caché `code` |

### Captures / Screenshots
![Barre du haut : la roue crantée mène à l'administration](images/2026-12-16-roue-admin-et-code-dev-cliquable/01-navbar-roue-crantee.jpg)
![Guichet en dev : l'email admin à cliquer, dans un contour arc-en-ciel](images/2026-12-16-roue-admin-et-code-dev-cliquable/02-guichet-mode-dev-arc-en-ciel.jpg)

---

## Comment tester (a la main) / Manual test
### Test 1 — roue crantée
1. Se connecter avec un compte admin du lieu, ouvrir `https://lespass.tibillet.localhost/`.
2. En haut à droite : une roue crantée. Un clic ouvre `/admin/`.

### Test 2 — guichet en dev (DEBUG et TEST)
1. Se déconnecter, cliquer « Réserver » ou « Mon espace » pour arriver au guichet.
2. Le bloc « Mode dev » avec l'email admin est au-dessus du champ email. Le cliquer.
3. Étape du code : le bloc « Mode dev » est au-dessus du champ code. Cliquer le code.
4. Attendu : connexion directe, retour sur le lieu.
5. Les deux blocs dev ont un contour arc-en-ciel qui défile et des étincelles qui clignotent. Avec « réduire les animations » activé dans le système, plus rien ne bouge.

### Verifs automatiques
- `tests/pytest/test_sso_guichet.py` (48 tests).
