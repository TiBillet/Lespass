# Recherche de l'app Scan lente et qui clignote / Slow, flickering search in the Scan app

**Date :** 2026-12-07
**Migration :** Non
**Issue :** TiBillet/Lespass#517

## Résumé / Summary

**Quoi / What :**
- Lespass : la liste (`POST /scan/list_tickets/`) et la recherche (`POST /scan/search_ticket/`)
  chargent la clé privée de l'événement une seule fois par requête, et non une fois par
  billet. `Ticket.qrcode()` accepte la clé déjà chargée (`cle_privee_de_l_evenement`).
  / The Scan list and search load the event's private key once per request, not per ticket.
- App Scan (dépôt `TiBillet/Scan`, `scan-app/www/js/list.js`) : la recherche part 300 ms
  après la dernière touche, demande au moins 2 caractères, et ignore la réponse d'une
  recherche dépassée.
  / The app searches 300 ms after the last key, with at least 2 characters, and drops stale responses.

**Pourquoi / Why :**
Charger la clé privée chiffrée coûte environ 50 ms. Une recherche renvoie jusqu'à 50 billets :
plusieurs secondes par requête (mesuré en dev : 2,46 s avant, 0,09 s après pour 50 billets ;
en prod, 2,3 à 2,7 s pour une page de la liste). L'app envoyait une requête à chaque lettre,
et chaque réponse redessinait la liste, parfois dans le désordre : ça « touille et clignote ».
/ Loading the encrypted key per ticket made each search take seconds; the app fired one
request per keystroke and rendered responses out of order.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py` | `Ticket.qrcode(cle_privee_de_l_evenement=None)` |
| `BaseBillet/views_scan.py` | `list_tickets` et `search_ticket` : clé chargée une fois avant la boucle, `select_related` de `rsa_key` |
| `tests/pytest/test_scan_cle_privee_chargee_une_fois.py` | 3 tests (neuf) |
| `../Scan/scan-app/www/js/list.js` | délai de frappe, 2 caractères minimum, réponses périmées ignorées |

---

## Comment tester (à la main) / Manual test

### Test 1 — recherche dans l'app Scan
1. Événement avec au moins 50 billets. Ouvrir la liste dans l'app Scan.
2. Taper vite un nom (« dupont »).
3. Attendu : une seule recherche part, la liste se met à jour une fois, sans clignoter.
4. Taper une seule lettre : rien ne part. Vider le champ : la liste complète revient.

### Test 2 — validation depuis la liste
1. Chercher un billet, cliquer « Valider ».
2. Attendu : « Billet validé ! », puis la recherche se relance.
3. Le QR code renvoyé est toujours valide : scanner le billet PDF ensuite le refuse comme déjà scanné.

### Vérifs
- `docker exec lespass_django poetry run pytest tests/pytest/test_scan_cle_privee_chargee_une_fois.py -q`
- Supervision : durée des `POST` de l'app Scan (`acces_web`, `chemin = '/scan/:jeton/'`,
  user-agent `Dalvik`) sous 500 ms.
