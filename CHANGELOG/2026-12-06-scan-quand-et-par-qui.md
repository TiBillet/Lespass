# Scan : quand et par qui un billet a été scanné / Scan: when and by whom a ticket was scanned

**Date :** 2026-12-06
**Migration :** Oui — `BaseBillet/migrations/0249_ticket_scanned_at_scanned_by_user.py`
(deux champs vides autorisés, sans reprise de données). Commande :
`docker exec lespass_django poetry run python manage.py migrate_schemas`

## Resume / Summary

**Quoi / What :** Un billet scanné garde l'heure du scan (`Ticket.scanned_at`) et son
auteur. Scan par l'application Scan : l'appareil (`scanned_by`, déjà existant). Scan depuis
l'admin : le compte connecté (nouveau champ `scanned_by_user`). L'API Scan renvoie
`scanned_at` et `scanned_by_name` (nom de l'appareil, ou e-mail du compte admin) au scan,
dans `check_ticket`, la liste et la recherche. L'admin affiche « date — auteur » dans la
colonne « Scan » de la liste des billets et sur la fiche du billet. Dé-scanner un billet
depuis l'admin efface l'heure et l'auteur.
/ A scanned ticket keeps the scan time and who scanned it (Scan device or admin account),
returned by the Scan API and shown in the admin. Unscanning clears them.

**Pourquoi / Why :** Savoir à quelle heure et par quelle entrée chaque billet est passé.
L'application Scan n'a pas de compte (seulement une clé d'appareil appairée par QR code) :
l'auteur d'un scan par l'application est l'appareil, nommé dans l'admin.
/ Know when and through which entrance each ticket was scanned.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py` | `Ticket.scanned_at`, `Ticket.scanned_by_user`, méthode `nom_de_qui_a_scanne()` |
| `BaseBillet/migrations/0249_ticket_scanned_at_scanned_by_user.py` | Migration des deux champs |
| `BaseBillet/views_scan.py` | Heure gardée au scan ; `scanned_at` et `scanned_by_name` dans les réponses |
| `Administration/admin_tenant.py` | Scan admin : compte + heure ; dé-scan : efface ; affichage liste et fiche |
| `tests/pytest/test_scan_quand_et_par_qui.py` | 7 tests |
| `TECH_DOC/SESSIONS/TODO/API-v2-statistiques-billetterie.md` | L'heure de scan existe désormais |

### Limite / Limit
Les billets scannés avant cette version n'ont ni heure ni auteur de compte. L'admin
affiche « Scanné (heure et auteur inconnus) » (ou le nom de l'appareil s'il était connu).

---

## Comment tester (a la main) / Manual test

### Test 1 — scan par l'application
1. Application Scan : scanner un billet valide.
2. Admin → Billets : la colonne « Scan » du billet affiche « JJ/MM/AAAA HH:MM — <nom de l'appareil> ».
3. Ouvrir la fiche du billet : même texte dans « Scan ».

### Test 2 — scan depuis l'admin
1. Admin → Billets : cliquer « SCAN 1 » sur un billet valide.
2. Attendu : « JJ/MM/AAAA HH:MM — <e-mail du compte admin> ».

### Test 3 — dé-scan
1. Cocher le billet scanné → action « Unscan selected tickets ».
2. Attendu : le bouton « SCAN 1 » revient ; en base, `scanned_at`, `scanned_by` et `scanned_by_user` sont vides.

### Test 4 — billet scanné avant cette version
1. Un billet déjà scanné avant la migration.
2. Attendu : « Scanné (heure et auteur inconnus) », ou seulement le nom de l'appareil.

### Verifs DB
```bash
docker exec lespass_django poetry run python manage.py tenant_command shell -s lespass -c \
  "from BaseBillet.models import Ticket; t=Ticket.objects.filter(status='S', scanned_at__isnull=False).order_by('-scanned_at').first(); print(t.scanned_at, t.nom_de_qui_a_scanne())"
```
