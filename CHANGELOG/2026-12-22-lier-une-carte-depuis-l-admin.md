# Lier une carte à une personne depuis l'admin / Link a card to a person from the admin

**Date :** 2026-12-22
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/carte-perdue

## Resume / Summary
**Quoi / What :** la fiche d'une personne sans carte propose maintenant de lui lier une carte, par le numéro imprimé ou en flashant le QR code. La personne reçoit un mail. / The page of a person without a card now lets an admin link one, by printed number or by scanning the QR code. The person gets an email.

**Pourquoi / Why :** l'admin pouvait déclarer une carte perdue, mais pas en donner une nouvelle. Il fallait que la personne scanne elle-même le QR code. / Admins could declare a card lost, but not give a new one.

### Ce qui change aussi / Also changed
- **Adhésion créée dans l'admin :** le numéro de carte suit les mêmes contrôles. Un problème s'affiche à l'écran. Si Fedow ne répond pas, le formulaire affiche une erreur et l'adhésion n'est pas enregistrée.
- **Responsable de caisse :** quand sa carte est liée (admin, adhésion ou QR code), elle devient sa carte primaire chez Fedow. Rien n'est fait pour les autres personnes.
- **Bouton « Flasher le QR code » :** il écrit le vrai numéro imprimé quand la carte est connue du serveur.
- **Lieu en V2 :** une carte d'un lieu V1, ou d'un lieu inconnu, est refusée si le serveur ne la connaît pas déjà.
- **Aucune carte n'est créée :** un numéro inconnu de Fedow est refusé.

/ Admin memberships use the same checks and show problems on screen. A register manager's card becomes their primary card. The scan button writes the printed number. V2 venues refuse unknown cards from V1 venues. No card is ever created.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `QrcodeCashless/services.py` | Vérifier, lier et terminer la liaison : un seul code pour l'admin, l'adhésion et le QR code |
| `BaseBillet/views.py`, `BaseBillet/validators.py` | Actions de la fiche, numéro lu depuis le QR code, fin de liaison commune |
| `Administration/admin_tenant.py` | Adhésion : contrôles communs, messages à l'écran, liaison après l'enregistrement |
| `Administration/templates/admin/membership/wallet_info.html`, `lier_carte_confirmation.html` | Formulaire et confirmation |
| `Administration/templates/admin/widgets/card_number_qr_scan.html` | Vrai numéro imprimé, caméra éteinte quand le champ disparaît |
| `fedow_connect/fedow_api.py` | Une panne de Fedow ne passe plus pour une carte inconnue |
| `laboutik/carte_primaire_ancien_fedow.py`, `laboutik/views.py` | Déclaration de la carte primaire, déplacée pour être partagée |

### Captures / Screenshots
![L'admin vérifie le numéro, puis confirme la liaison](images/2026-12-22-lier-une-carte-depuis-l-admin/01-verifier-puis-lier.jpg)

![La carte est liée et apparaît sur la fiche](images/2026-12-22-lier-une-carte-depuis-l-admin/02-carte-liee.jpg)

### Documentation

Nouvelle sous-section « Depuis l'administration » dans « Lier une nouvelle carte » : comment lier une carte à une personne depuis sa fiche.
/ New subsection: how to link a card to a person from their admin page.

La page est enregistrée en **brouillon**. Elle est à publier après la mise en production.

---

## Comment tester (a la main) / Manual test
### Test 1 — lier une carte
1. Ouvrir la fiche d'une personne sans carte (Comptes utilisateur·ice).
2. Cliquer sur « Récupérer les informations de tirelire et de carte ».
3. Taper le numéro imprimé d'une carte vierge, puis « Vérifier la carte ».
4. Vérifier le numéro, le lieu d'origine et l'adresse mail, puis « Lier cette carte ».
5. La carte apparaît, le formulaire disparaît, et le mail arrive.

### Test 2 — refus
- Numéro inconnu, carte déjà liée, numéro mal écrit : un message, et rien n'est lié.
- Personne qui a déjà une carte : le formulaire n'apparaît pas.

### Test 3 — responsable de caisse
1. Lier une carte à une personne responsable de caisse.
2. La carte ouvre la caisse.

### Test 4 — bouton « Flasher » avec une vraie caméra
1. Flasher le QR code d'une carte depuis un téléphone.
2. Le champ contient le numéro imprimé au dos, et la caméra s'éteint.

### Verifs DB / Playwright
- `tests/pytest/test_lier_une_carte_depuis_l_admin.py`
- `tests/e2e/test_lier_une_carte_depuis_l_admin.py`
