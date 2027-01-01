# Flush de démo : plus de mail aux comptes fictifs / Demo flush: no more mail to fake accounts

**Date :** 2026-12-27
**Migration :** Non
**Documentation :** Aucune page : données de démonstration, sans effet pour les lieux.

## Résumé / Summary

**Quoi / What :** `demo_data_v2` n'envoie plus de mail de connexion aux comptes fictifs (`@example.org`) des budgets contributifs. / `demo_data_v2` no longer sends a login mail to the fake accounts (`@example.org`) of the crowdfunding budgets.

**Pourquoi / Why :** avec un vrai serveur SMTP, l'adresse est refusée et Celery marque le compte `email_error=True`. `get_or_create_user` renvoie alors `None`, `create_booking_fixtures` plante, et le flush s'arrête avant de poser les images et les sites de démo. En dev, Mailpit accepte toutes les adresses : le problème n'apparaît pas. / With a real SMTP server the address is refused and Celery sets `email_error=True`. `get_or_create_user` then returns `None`, `create_booking_fixtures` crashes, and the flush stops before the demo images and websites. Mailpit accepts every address, so dev never shows it.

### Fichiers modifiés / Modified files

| Fichier / File | Changement / Change |
|---|---|
| `Administration/management/commands/demo_data_v2.py` | `send_mail=False` à la création des comptes des budgets contributifs |

---

## Comment tester (à la main) / Manual test

### Test 1 — flush sur un serveur avec un vrai SMTP

**Attention :** `docker compose down -v` efface définitivement les bases Lespass et Fedow. À faire seulement sur un serveur de démo.

1. `docker compose down -v`, puis `docker compose up -d` (avec le fichier compose du serveur).
2. Attendre que le site réponde.
3. `docker exec lespass_django ./flush.sh --no-runserver`
4. La sortie contient `Assignation des images de demo…`, puis un `✓` pour chaque site de démonstration.
5. L'accueil et l'agenda de `lespass` affichent leurs images.

### Test 2 — aucun mail aux comptes fictifs, en dev

1. Faire un flush en dev.
2. Dans Mailpit, chercher `example.org` : aucun mail de confirmation pour `zaphod@example.org` ni `douglas.adams@example.org`.

### Vérification en base / Database check

Dans `manage.py shell`, après le flush :

```python
from AuthBillet.models import TibilletUser
TibilletUser.objects.filter(email__endswith="@example.org", email_error=True).count()  # 0
```
