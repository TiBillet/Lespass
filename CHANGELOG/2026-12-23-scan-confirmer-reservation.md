# Application Scan 1.2.1 : confirmer avant de valider les autres billets d'une réservation / Scan app 1.2.1: confirm before validating the other tickets of a reservation

**Date :** 2026-12-23
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/application-de-scan-telecharger-appairer-scanner

## Resume / Summary
**Quoi / What :** dans l'application Scan, le bouton « Valider les N autres billets » pose maintenant une question : « Faire entrer les N autres billets ? ». « Oui, valider » fait entrer le groupe, « Non » revient au bouton. L'application passe en version 1.2.1.
/ In the Scan app, the "Validate the N other tickets" button now asks for confirmation first. The app moves to version 1.2.1.

**Pourquoi / Why :** un seul toucher faisait entrer toute la réservation, sans retour possible. Un toucher par erreur validait des billets pas encore présentés.
/ A single tap let the whole reservation in, with no way back. A mistaken tap validated tickets that had not been shown yet.

Un double toucher sur le bouton ne valide rien : « Oui, valider » ignore un toucher qui arrive moins de 500 ms après l'ouverture de la question.
/ A double tap validates nothing: "Yes" ignores a tap within 500 ms of the question opening.

Contribution de Joël (jojo27888), PR #546. / Contributed by Joël (jojo27888), PR #546.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `scan-app/scan-app/www/scanner.html` | Bloc de confirmation, caché au départ |
| `scan-app/scan-app/www/js/scanner.js` | Ouverture et fermeture de la question, protection contre le double toucher |
| `scan-app/scan-app/www/js/decisions.js` | `questionDeLaConfirmationDeLaReservation()` : texte de la question |
| `scan-app/scan-app/www/css/theme-tibillet.css` | Mise en page de la question, bouton à contour pour « Non » |
| `scan-app/scan-app/config.xml`, `package.json`, `package-lock.json` | Version 1.2.1 |
| `tests/e2e/test_scan_app_contrat_v1_2.py` | Le test de la réservation passe par « Non », puis « Oui, valider » |

### Captures / Screenshots
![Le bouton, puis la question avant de valider](images/2026-12-23-scan-confirmer-reservation/01-question-avant-validation.jpg)

### Documentation

La partie « Faire entrer toute une réservation » explique la question posée avant de valider le groupe, avec une nouvelle capture.
/ The "Let a whole reservation in" part explains the question asked before validating the group, with a new screenshot.

La partie « Télécharger l'application de Scan » pointe vers la 1.2.1, publiée le 2026-12-23 (release `scan-v1.2.1`) : QR code, nom du fichier, consignes de mise à jour. La note « Version 1.2 en test » est retirée.

---

## Comment tester (a la main) / Manual test

### Test 1 — scenario nominal
1. Installer l'application 1.2.1 par-dessus la version déjà installée (à partir de la 1.1.2). L'appairage doit être conservé.
2. Scanner un billet d'une réservation d'au moins 3 billets.
3. Toucher « Valider les N autres billets ». Attendu : la question « Faire entrer les N autres billets ? ».
4. Toucher « Non ». Attendu : le bouton revient, aucun autre billet n'est validé.
5. Toucher le bouton, puis « Oui, valider ». Attendu : « N autres billets validés », et le compteur augmente.

### Test 2 — cas limites
1. Toucher deux fois très vite « Valider les N autres billets ». Attendu : la question reste affichée, rien n'est validé.
2. Réservation avec un seul autre billet. Attendu : « Faire entrer l'autre billet ? ».
3. Question ouverte, toucher ailleurs sur l'écran. Attendu : l'écran se ferme, rien n'est validé, le scan reprend.

### Verifs DB / Playwright
- `make e2e scan`
