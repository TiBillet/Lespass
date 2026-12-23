# Mails immédiats de l'équipe / Immediate team mails

**Date :** 2026-12-23
**Migration :** Oui — `comptabilite 0008_mails_immediats` (quatre cases). `docker exec lespass_django poetry run python /DjangoFiles/manage.py migrate_schemas`. Redémarrer Celery : quatre nouvelles tâches.
**Documentation :** https://doc.tibillet.coop/docs/comprendre-les-rapports-comptables

## Resume / Summary
**Quoi / What :**
- FR : Un mail part tout de suite quand le public propose un évènement depuis l'agenda, connecté ou anonyme. Trois autres mails immédiats sont disponibles, décochés par défaut : nouvelle adhésion, nouvelle réservation de billets, nouvelle contribution payée. Tout se règle dans « Envoi des rapports ». Le récap du matin ne change pas.
- EN: A mail is sent right away when the public proposes an event from the agenda, logged in or anonymous. Three more immediate mails are available, off by default: new membership, new ticket booking, new paid contribution. All are set in the mail settings page. The morning recap is unchanged.

**Pourquoi / Why :**
- FR : une proposition d'évènement attendait le récap du lendemain pour être vue.
- EN: an event proposal had to wait for the next morning's recap to be noticed.

**À savoir / Note :** seules les personnes de la liste **Destinataires** reçoivent ces mails. Liste vide : aucun mail, même avec la case cochée. / Only the recipient list gets these mails. Empty list: no mail.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `comptabilite/models.py`, `comptabilite/admin.py`, `comptabilite/migrations/0008_mails_immediats.py` | Quatre cases dans « Envoi des rapports » |
| `BaseBillet/tasks.py` | Quatre tâches `notifier_*` et leur envoi commun |
| `BaseBillet/templates/emails/notification_equipe.html` | Mail générique, avec le lien vers les réglages en pied de page |
| `BaseBillet/views.py` | `EventWizard` : mail à l'envoi d'une proposition |
| `BaseBillet/triggers.py` | `trigger_A` : mail pour une nouvelle adhésion en ligne |
| `BaseBillet/signals.py` | `reservation_paid` : mail à la première confirmation |
| `crowds/views.py`, `ApiBillet/views.py` | Mail quand Stripe confirme une contribution |
| `tests/pytest/test_mails_immediats.py` | Tests |

### Captures / Screenshots
![Les cases des mails immédiats dans « Envoi des rapports »](images/2026-12-23-mails-immediats/01-reglages.jpg)
![Le mail reçu pour une proposition d'évènement](images/2026-12-23-mails-immediats/02-mail-proposition.jpg)

### Documentation

La section « Recevoir les rapports par mail » présente les quatre mails immédiats, avec une capture refaite. La page sur l'agenda participatif explique qui est prévenu par mail à chaque proposition.
/ The "receive reports by mail" section now covers the four immediate mails, with a new screenshot. The participatory agenda page explains who is notified of each proposal.

Seconde page modifiée : https://doc.tibillet.coop/docs/proposer-a-vos-utilisateur-rices-de-suggerer-des-evenements. Les deux pages sont publiées depuis le 2026-12-24, avant la mise en production.

---

## Comment tester (a la main) / Manual test
### Test 1 — proposition d'évènement
1. Admin → **Envoi des rapports** : ajouter une personne dans **Destinataires**. La case **Proposition d'évènement : mail immédiat** est déjà cochée.
2. Allumer l'agenda participatif et les propositions anonymes.
3. Dans une fenêtre privée, proposer deux évènements en un seul envoi.
4. Un seul mail arrive, avec les deux évènements et l'e-mail de la personne.

### Test 2 — adhésion, réservation, contribution
1. Cocher les trois autres cases.
2. Prendre une adhésion, réserver un billet et payer une contribution en ligne.
3. Un mail arrive pour chacune.
4. Vendre une adhésion en caisse : aucun mail immédiat.

### Test 3 — liste vide
1. Vider **Destinataires**, puis proposer un évènement : aucun mail.

### Tests automatiques
`tests/pytest/test_mails_immediats.py`
