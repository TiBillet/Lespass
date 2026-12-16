# Le reçu PDF d'une adhésion ne s'ouvre plus qu'avec son uuid / Membership PDF receipt only opens with its uuid

**Date :** 2026-12-16
**Migration :** Non
**Documentation :** Aucune page : correction de sécurité, l'écran ne change pas.

## Resume / Summary
**Quoi / What :** le lien du reçu PDF d'une adhésion utilise l'uuid de l'adhésion à la place de son numéro. L'ancienne adresse `/memberships/<numéro>/invoice/` répond « page introuvable ».
/ The membership PDF receipt link now uses the membership uuid instead of its number. The old numbered URL returns 404.

**Pourquoi / Why :** la page du reçu est publique, pour que l'adhérent l'ouvre depuis son mail sans se connecter. Avec un numéro qui se suit (1, 2, 3...), n'importe qui pouvait parcourir les reçus de tous les adhérents d'un lieu : nom, e-mail et montant. L'uuid ne se devine pas.
/ The receipt page is public. With a sequential number, anyone could walk through every member's receipt (name, email, amount). A uuid cannot be guessed.

**Effet sur les anciens mails / Old emails :** le bouton « REQUEST RECEIPT » des mails envoyés avant ce correctif ne marche plus. L'adhérent demande son reçu au lieu, qui l'envoie depuis la fiche adhésion (bouton « Envoyer le reçu »).
/ The receipt button in emails sent before this fix no longer works. Members ask the venue, which resends it from the admin.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/views.py` | `MembershipMVT.invoice` cherche l'adhésion par uuid ; un identifiant qui n'est pas un uuid donne un 404 |
| `BaseBillet/tasks.py` | Lien « REQUEST RECEIPT » du mail de confirmation : uuid |
| `Administration/templates/admin/membership/actions_panel.html` | Bouton « Reçu PDF » de la fiche adhésion : uuid |
| `tests/pytest/test_membership_recu_pdf_par_uuid.py` | Nouveau : uuid → 200, numéro → 404, uuid inconnu → 404 |
| `tests/pytest/test_caisse_effets_adhesion.py` | Le lien attendu dans le mail porte l'uuid |

---

## Comment tester (a la main) / Manual test

### Test 1 — le bouton de l'admin
1. Ouvrir une adhésion dans l'admin.
2. Cliquer sur « Reçu PDF ».
3. Attendu : le PDF s'ouvre, l'adresse contient l'uuid de l'adhésion.

### Test 2 — l'ancienne adresse
1. Sans être connecté, ouvrir `/memberships/1/invoice/`.
2. Attendu : page introuvable (404), aucun PDF.

### Test 3 — le mail
1. Faire une adhésion payée.
2. Dans le mail de confirmation, cliquer sur « REQUEST RECEIPT » depuis un navigateur non connecté.
3. Attendu : le PDF s'ouvre.

### Verifs automatiques
```bash
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest /DjangoFiles/tests/pytest/test_membership_recu_pdf_par_uuid.py /DjangoFiles/tests/pytest/test_caisse_effets_adhesion.py -v"
```
