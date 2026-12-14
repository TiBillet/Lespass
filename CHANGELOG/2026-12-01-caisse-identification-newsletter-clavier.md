# Caisse : formulaire d'identification en haut de l'écran et case newsletter / POS: identification form at the top of the screen and newsletter box

**Date :** 2026-12-01
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- Le formulaire « Identifier le client » de la caisse (adhésion, billet) est calé **en haut** de l'écran, plus au centre. La touche Entrée du clavier tactile passe au champ suivant, puis valide sur le dernier champ. Un double appui (Entrée ou VALIDER) n'envoie qu'une requête : `hx-disabled-elt` de `#addition-form` grise le bouton VALIDER de la popup pendant la requête, et la soumission ne repart pas tant qu'il est grisé.
  / The POS "Identify the client" form is pinned to the top of the screen. The Enter key moves to the next field, then submits on the last one. A double press sends a single request.
- Nouvelle case « Je veux recevoir les nouvelles de <lieu> », placée au-dessus des champs (Entrée valide le formulaire et le clavier cache le bas de l'écran), affichée seulement si le panier contient une adhésion et que Ghost ou Brevo est branché (même règle et même phrase que l'adhésion en ligne, déjà traduite). Cochée, l'adhésion vendue en caisse est inscrite à la newsletter (`Membership.newsletter`) et les tâches `send_to_ghost` / `send_to_brevo` partent, sur tous les moyens de paiement (espèces, CB, chèque, NFC, complément). Décochée par défaut. Au renouvellement, un « non » n'efface pas un « oui » donné avant.
  / New "I want to receive news from <venue>" box, shown only when the cart holds a membership and Ghost or Brevo is connected. Ticked, the membership sold at the till is subscribed to the newsletter, on every payment method. Unticked by default.
- Remboursement de consigne : la tuile ESPÈCE (« Rembourser la consigne par : ») porte `data-loading-disable`, comme ses voisines. Elle est grisée pendant la requête `payer` : un double appui n'envoie plus un second paiement (le serveur le refusait déjà grâce à la clé d'idempotence, mais sa réponse pouvait remplacer l'écran de succès).
  / Deposit refund: the CASH tile now carries `data-loading-disable`. Greyed during `payer`, a double tap no longer sends a second payment.
- Contrainte découverte : sur les envois de `#addition-form` qui passent par `additionManageForm('submit')`, `hx-sync="this:drop"` ne protège pas. `htmx.process(form)` est rappelé pendant la requête ; la classe `htmx-request` change l'empreinte des attributs, htmx 2.0.6 ré-initialise le formulaire et oublie la requête en cours. Seul un bouton grisé (`hx-disabled-elt` ou `data-loading-disable`) empêche le double envoi.
  / On `additionManageForm('submit')` paths, `hx-sync="this:drop"` does not protect: `htmx.process` mid-request makes htmx forget the in-flight request. Only a greyed button prevents a double submit.

**Pourquoi / Why :** sur le Sunmi V3 Mix, le clavier tactile occupe la moitié basse de l'écran et recouvrait le formulaire centré. Et la caisse ne permettait pas l'inscription à la newsletter, contrairement à l'adhésion en ligne.
/ On the Sunmi V3 Mix the on-screen keyboard covers the bottom half and hid the centred form. The till could not subscribe members to the newsletter, unlike the online form.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/views.py` | `_contexte_newsletter_du_lieu()` (affichage de la case), `_le_client_accepte_la_newsletter()` (lecture du choix), paramètre `newsletter` de `_creer_ou_renouveler_adhesion()` passé par ses 4 appels ; contexte des 4 rendus du formulaire |
| `laboutik/templates/laboutik/partial/hx_formulaire_identification_client.html` | Classe `card-modal-haut`, case newsletter au-dessus des champs, champ caché `newsletter_adhesion`, `enterkeyhint` + touche Entrée, id `client-btn-valider` sur le bouton VALIDER, pas de 2e envoi tant qu'il est grisé |
| `laboutik/templates/cotton/addition.html` | `#client-btn-valider` ajouté à `hx-disabled-elt` de `#addition-form` |
| `laboutik/templates/laboutik/partial/hx_display_type_payment.html` | `data-loading-disable` sur la tuile ESPÈCE de la consigne (`deposit-btn-especes`) |
| `laboutik/static/css/overlay.css` | `.card-modal-haut` (popup calée en haut), `.adhesion-newsletter` (case tactile) |
| `laboutik/static/js/addition.js` | `newsletter_adhesion` effacé entre deux ventes (`CHAMPS_DU_CLIENT`) |
| `tests/pytest/test_caisse_adhesion_newsletter.py` | Nouveau : 16 tests (position, affichage selon Ghost/Brevo et selon le panier, carte anonyme, formulaire vierge, re-rendu en erreur, inscription espèces, NFC et complément espèces / seconde carte, non-inscription, renouvellement) |
| `tests/e2e/test_caisse_identification_clavier_newsletter.py` | Nouveau : 4 tests navigateur (champs dans la moitié haute de l'écran du Sunmi, touche Entrée, pas de fuite de la case vers le client suivant, double appui = une requête) |
| `tests/pytest/test_pos_retour_consigne.py` | Nouveau test : la tuile ESPÈCE de la consigne porte `data-loading-disable` |

---

## Comment tester (a la main) / Manual test

### Test 1 — le clavier ne couvre plus le formulaire
1. Sur le Sunmi V3 Mix (ou Chrome DevTools, tablette, hauteur réduite de moitié), ouvrir `https://lespass.tibillet.localhost/laboutik/caisse/`.
2. Mettre une adhésion au panier, VALIDER, choisir la saisie manuelle de l'e-mail.
3. Le formulaire s'ouvre en haut de l'écran. Le clavier s'ouvre : e-mail, prénom et nom restent visibles.
4. Taper l'e-mail puis Entrée : le curseur passe au prénom, puis au nom. Entrée sur le nom valide le formulaire.

### Test 2 — case newsletter absente sans Ghost ni Brevo
1. Admin → Newsletter : aucune clé Ghost ni Brevo.
2. Refaire le Test 1 : pas de case « Je veux recevoir les nouvelles de… ».

### Test 2 bis — case absente sans adhésion dans le panier
1. Ghost ou Brevo branché.
2. Mettre seulement un billet au panier, VALIDER, saisie manuelle de l'e-mail.
3. Pas de case « Je veux recevoir les nouvelles de… ».

### Test 3 — inscription à la newsletter
1. Admin → Newsletter → Brevo (ou Ghost) : renseigner la clé API.
2. Refaire le Test 1 : la case apparaît, décochée, avec le nom du lieu.
3. La cocher, valider, payer en espèces.
4. Admin → Adhésions : l'adhésion a « newsletter » coché. L'adhérent apparaît dans Brevo / Ghost (si la clé est réelle).

### Test 4 — pas de fuite vers le client suivant
1. Juste après le Test 3, vendre une autre adhésion à un autre client, sans cocher la case.
2. Admin → Adhésions : la nouvelle adhésion a « newsletter » décoché.

### Test 5 — erreur de saisie
1. Cocher la case, taper un e-mail invalide, VALIDER.
2. Le formulaire revient avec « Email invalide », la case est toujours cochée.

### Test 6 — double appui sur ESPÈCE au remboursement de consigne
1. Mettre un retour de consigne au panier (total négatif), VALIDER.
2. Sur « Rembourser la consigne par : », appuyer deux fois très vite sur ESPÈCE.
3. Le bouton se grise dès le premier appui. Une seule vente apparaît dans l'historique, et l'écran de succès reste affiché.

### Verifs DB / Playwright
- `docker exec lespass_django poetry run pytest tests/pytest/test_caisse_adhesion_newsletter.py -q`
- `docker exec lespass_django poetry run pytest tests/e2e/test_caisse_identification_clavier_newsletter.py -v` (serveur live requis ; la carte primaire est lue dans `DEMO_TAGID_CM`).
- `docker exec lespass_django poetry run pytest tests/pytest/test_pos_retour_consigne.py -q -k se_grise_pendant_le_paiement`
