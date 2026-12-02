# Scan : refus des billets annulés, et instruction au scan d'un tarif / Scan: cancelled tickets refused, and per-price scan instruction

**Date :** 2026-12-01
**Migration :** Oui — `BaseBillet/migrations/0248_tarif_instruction_au_scan.py`
(`docker exec lespass_django poetry run python manage.py migrate_schemas`)

## Resume / Summary

**Quoi / What :**
1. L'API de l'application Scan (`POST /scan/ticket/`) accepte seulement un billet valide et
   pas encore scanné. Un billet annulé, non payé ou inactif est refusé (`success: false`,
   message « Ticket canceled » ou « Ticket not valid ») et garde son statut.
   / The Scan API only accepts a valid, unscanned ticket; cancelled or unpaid ones are refused.
2. Nouveau champ texte sur le tarif : « Instruction au scan » (ex. « Billet -12 ans »).
   L'API Scan le renvoie dans `ticket.scan_instruction` (scan, vérification, liste,
   recherche). L'application Scan l'affiche sur un écran orange, jusqu'au toucher.
   / New price field shown in orange by the Scan app when the ticket is accepted.

**Pourquoi / Why :**
1. Un billet annulé passait en « scanné » et entrait. / A cancelled ticket used to get in.
2. Transmettre une consigne de contrôle à l'entrée (âge, justificatif…).
   / Pass an entrance check instruction to the scanning person.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/views_scan.py` | Refus des billets non `NOT_SCANNED` ; clé `scan_instruction` dans les 4 vues |
| `BaseBillet/models.py` | Champ `Price.instruction_au_scan` |
| `BaseBillet/migrations/0248_tarif_instruction_au_scan.py` | Migration du champ |
| `Administration/admin/products.py` | Champ dans les inlines tarif billet et tarif pass |
| `tests/pytest/test_scan_billet_annule.py` | Tests du refus |
| `tests/pytest/test_scan_instruction_au_scan.py` | Tests de l'instruction |
| Dépôt `Scan` : `js/scanner.js`, `js/list.js`, `css/style.css`, `scanner.html` | Écran orange, instruction dans l'alerte de validation depuis la liste |

---

## Comment tester (a la main) / Manual test

### Test 1 — billet annulé refusé
1. Admin : annuler un billet d'un événement.
2. Application Scan : scanner son QR code.
3. Attendu : « ❌ Billet refusé : Ticket canceled ». En admin, le billet reste « Annulé ».

### Test 2 — instruction au scan
1. Admin : produit billet > tarif « Enfant » > « Instruction au scan » = « Billet -12 ans ».
2. Réserver un billet à ce tarif, puis le scanner avec l'application.
3. Attendu : écran orange « ⚠️ Billet -12 ans », « Toucher pour continuer ». Le scan ne
   reprend qu'après le toucher.
4. Scanner un billet d'un tarif sans instruction : écran vert habituel, masqué après 2 s.

### Test 3 — validation depuis la liste de l'application
1. Liste des billets > valider le billet « Enfant ».
2. Attendu : alerte « ✅ Billet validé ! » suivie de « ⚠️ Billet -12 ans ».

### Limite connue
En mode hors ligne, l'application n'a pas la réponse du serveur : l'instruction ne
s'affiche pas.
