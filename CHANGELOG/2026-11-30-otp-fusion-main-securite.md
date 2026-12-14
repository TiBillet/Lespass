# Fusion de main dans OTP et durcissements avant production / Merging main into OTP and pre-production hardening

**Date :** 2026-11-30
**Migration :** Oui — `AuthBillet/0026_jeton_de_session_defaut_en_base` (SQL brut, schéma `public` seulement)

## Resume / Summary

**Quoi / What :**
- Fusion de `main` dans `OTP` (commit `224a97fd`) : conflits Sentry et `views.py` résolus ; logs d'OTP mis à la règle de main (aucun e-mail, UUID courts) ; formulaire de contact de main envoyé au guichet.
  / Merged `main` into `OTP`: conflicts resolved, OTP logs follow main's no-email rule, contact form sends anonymous people to the login desk.
- `AuthBillet 0026` : défaut `''` en base sur `jeton_de_session`. Sans lui, l'ancien code plante (500) sur chaque création de compte pendant `migrate_schemas`.
  / DB default on `jeton_de_session`: the old code no longer crashes on user creation during deployment.
- Sentry : pour la tâche du mail de code, les variables locales de la pile sont retirées (le code y était en clair, dans `smtplib` notamment). Le filtre vit dans `TiBillet/sentry_filtres.py`, testé.
  / Sentry: stack locals dropped for the login-code mail task.
- `/my_account/refund_online/` : POST seulement (CSRF exigé). Un GET pouvait être déclenché par une image piégée sur la page d'un autre lieu.
  / Refund is POST-only: a GET could be triggered by a trapped image.
- Scan de carte (`/qr/<uuid>/`) : pages dans l'habillage du guichet (couleurs du lieu) ; « carte liée à un autre compte » en page dédiée (plus de redirection vers « Mon compte » qui laissait croire à un succès) ; bouton « Remplacer mon ancienne carte par celle-ci » quand la personne a déjà une carte ; bouton « Me connecter avec un autre e-mail » (déconnexion de partout, puis guichet).
  / Card scan: full-page "linked to another account" error; "Replace my old card" button; "Log in with another email" button.

**Pourquoi / Why :** mise en production d'OTP ; relectures sécurité Opus et Fable 5.2.
/ OTP goes to production; security reviews.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `AuthBillet/migrations/0026_jeton_de_session_defaut_en_base.py` | Nouveau : `SET DEFAULT ''` en base |
| `TiBillet/sentry_filtres.py` | Nouveau : filtre `before_send` (arguments + variables locales de la tâche du code) |
| `TiBillet/settings.py` | Importe le filtre ; ajoute `code_otp`, `contexte_email`, `sujet`, `corps_texte` aux noms masqués |
| `BaseBillet/views.py` | `refund_online` en POST |
| `pages/templates/pages/V2/vues/compte/index.html`, `BaseBillet/templates/htmx/views/my_account/tirelire_remboursement.html` | Bouton de remboursement en `hx-post` |
| `BaseBillet/views.py` (ScanQrCode) | Page d'erreur pleine ; actions `remplacer` et `autre_compte` (POST) |
| `BaseBillet/templates/fonctionnel/lier_la_carte.html` | Supprimé : remplacé par le partiel `partials/scan_carte_lier.html` |
| `BaseBillet/templates/fonctionnel/partials/scan_carte_lier.html` | Nouveau : « Lier » ou « Remplacer », bouton « autre e-mail » |
| `BaseBillet/templates/fonctionnel/partials/scan_carte_d_un_autre_compte.html` | Nouveau : « carte liée à un autre compte » |
| `AuthBillet/templates/sso/guichet_V2.html`, `guichet_reunion.html`, `guichet_faire_festival.html` | Titre de la carte variable (`titre_de_la_carte`, « Vérification » par défaut) : les pages du scan de carte s'affichent dans l'habillage du guichet. V2 : bouton `.btn-outline-dark` à l'encre (texte et bordure), V2.css rendant la bordure des `.btn` transparente |
| `BaseBillet/templates/fonctionnel/partials/scan_carte_autre_compte.html` | Nouveau : bouton « Me connecter avec un autre e-mail » |
| `tests/pytest/test_scan_qrcode_par_le_guichet.py` | Page d'erreur, Remplacer (ordre, refus Fedow, GET, anonyme), autre e-mail |
| `tests/e2e/test_remplacer_sa_carte_par_le_qrcode.py` | Nouveau : Remplacer contre le vrai Fedow |
| `TECH_DOC/SESSIONS/OTP/CHANTIER-07-qrcode-par-le-guichet.md` | §3.3 : décision prise et codée |
| `QrcodeCashless/admin.py` | Fiche carte (superuser) : le dessin du QR code devient un lien `https://<domaine du lieu d'origine>/qr/<uuid>/` (`adresse_de_scan`), sans lire `detail.base_url` |
| `tests/pytest/test_carte_cashless_admin.py` | Suit le lien d'adresse de scan |
| `laboutik/management/commands/create_test_pos_data.py` | Démo : `base_url` = `https://<domaine du lieu>/qr/` (au lieu de `test.tibillet.localhost`) |
| `tests/pytest/test_sentry_filtres.py` | Nouveau : le code ne part pas chez Sentry |
| `tests/pytest/test_balance_soldes_et_recharge.py` | Remboursement en POST ; GET refusé (405) ; POST sans CSRF refusé (403) |
| `tests/pytest/test_mon_espace_v2_boutons_qrcode.py` | Marqueur `hx-post` |
| `booking/tests/test_booking_form_prices.py` | L'anonyme part au guichet (règle OTP) |
| `tests/pytest/test_verrou_moteur_legacy.py` | Un module de 2 pages ou moins n'a plus d'onglets (règle de main, `4f3b8577`) |

---

## Comment tester (a la main) / Manual test

### Test 1 — Remboursement en ligne
1. Se connecter avec un compte qui a un solde fédéré (FED).
2. Mon compte → Tirelire → « Rembourser » → « Send request ».
3. Attendu : message de succès, solde remis à zéro.
4. Ouvrir `https://lespass.tibillet.localhost/my_account/refund_online/` dans la barre d'adresse : réponse 405, rien n'est remboursé.

### Test 1 bis — Scan de carte
1. Connecté, scanner (ouvrir `/qr/<uuid>/`) la carte de quelqu'un d'autre : page « Cette carte est liée à un autre compte », sans redirection.
2. Cliquer « Me connecter avec un autre e-mail » : retour au guichet, qui redemande l'e-mail.
3. Connecté avec une carte A, scanner une carte B vierge : la page affiche le numéro de A et le bouton « Remplacer ». Cliquer : retour sur « Mon compte », la carte B paie, la carte A ne paie plus.

### Test 2 — Défaut en base
```bash
docker exec lespass_django poetry run python manage.py sqlmigrate AuthBillet 0026
```
Attendu : `ALTER TABLE "AuthBillet_tibilletuser" ALTER COLUMN "jeton_de_session" SET DEFAULT '';`

### Déploiement en production (ordre à respecter)
1. `pull`
2. `migrate_schemas --shared` (pose `0025` et `0026` sur `public`, quelques secondes)
3. tout de suite : `supervisorctl restart gunicorn daphne celery`
4. ensuite seulement : `migrate_schemas` complet

Avant la bascule, en lecture seule :
- `Client.objects.get(schema_name='public').get_primary_domain()` n'est pas `None` (sinon chaque « Se connecter » donne une 500).
- `SELECT count(*) FROM "AuthBillet_tibilletuser" WHERE username<>email OR email<>lower(email);`
