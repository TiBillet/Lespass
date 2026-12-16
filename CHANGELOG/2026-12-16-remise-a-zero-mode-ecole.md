# Remise à zéro des ventes d'un lieu (fin du mode école) / Reset a venue's sales (end of training mode)

**Date :** 2026-12-16
**Migration :** Non
**Documentation :** Aucune page : commande interne lancée par l'équipe technique, pas par un lieu.

## Resume / Summary
**Quoi / What :** nouvelle commande `manage.py remettre_a_zero_les_ventes <schema_name>`. Elle remet à zéro, catégorie par catégorie, les ventes et la caisse, les billets et réservations, les adhésions, les réservations de ressources, les inscriptions de bénévoles, les consommations des tireuses, les jetons V2 du lieu (hors FED) et le stock. Chaque catégorie affiche un décompte détaillé (nombres, dates, totaux, premiers e-mails) et demande un « OUI » exact. Une confirmation globale (retaper le schéma) précède la suppression, faite dans une seule transaction.
/ New command that resets, category by category, a venue's sales, tickets, memberships, bookings, volunteer sign-ups, tap sessions, V2 tokens (not FED) and stock, with a detailed count, an exact "OUI" per category, a global confirmation and one transaction.

**Pourquoi / Why :** un lieu qui a utilisé TiBillet « pour de faux » avant d'ouvrir doit repartir d'une base propre : chaîne des ventes et des clôtures au n° 1, sans toucher aux comptes, portefeuilles, cartes, produits ni événements.
/ A venue that trained on TiBillet before opening needs a clean start: sales and closure chains restart at 1; accounts, wallets, cards, products and events stay.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/management/commands/remettre_a_zero_les_ventes.py` | Nouvelle commande : un décompte et une suppression par catégorie, verrous du lieu, décompte refait sous verrou, vérifications avant validation |
| `tests/pytest/test_remettre_a_zero_les_ventes.py` | 13 tests (refus, dépendances, confirmation, vente pendant la lecture, ordre Stripe/vente, chaîne au n° 1, jetons, FED, blocages, stock, jamais touché, e-mails) |
| `TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-09-remise-a-zero-mode-ecole.md` | Fiche du chantier, relue par Fable, statut « codé » |

### Points d'attention / Caveats
- **Commande de production**, sans le garde-fou « DEBUG et TEST » des scripts de démo : choix du mainteneur. Ses garde-fous : OUI par catégorie, confirmation globale, une transaction, décompte refait sous les verrous du lieu, vérifications (chaînes d'empreintes, soldes des jetons, comptes / portefeuilles / cartes / produits / événements intacts).
- **Ce qu'elle ne peut pas défaire** (le décompte l'affiche en « ARGENT RÉEL ») : FED débité sur l'ancien Fedow, virements reçus de la coopérative, paiements Stripe réels, abonnements Stripe (à annuler dans Stripe AVANT), mails et archives déjà partis.
- **Stock :** les mouvements sont supprimés ; chaque `Stock` reste, à 0 et non suivi, avec son unité et son seuil. Supprimer la ligne casserait le prix des articles vendus au litre. Le suivi se reprend par « Reprendre le suivi » (admin du stock) ou par clic long sur l'article en caisse.

---

## Comment tester (a la main) / Manual test

### Avant, en production
1. Annuler dans Stripe les abonnements listés par le décompte des adhésions.
2. `pg_dump -n <schema_name>` du lieu.
3. Lancer la nuit, caisses fermées, tireuses à l'arrêt.

### Test 1 — décompte seul (rien n'est supprimé)
1. `docker exec -it lespass_django poetry run python manage.py remettre_a_zero_les_ventes lespass`
2. Répondre Entrée à chaque question.
3. Attendu : un décompte par catégorie ; « Billets », « Adhésions », « Réservations de ressources » et « Jetons » ne sont pas proposés (ils dépendent des ventes, gardées) ; fin : « Aucune catégorie acceptée : rien n'est supprimé. »

### Test 2 — remise à zéro complète (base de dev seulement)
1. Relancer, taper `OUI` à chaque catégorie, puis retaper `lespass`.
2. Attendu : « REMISE À ZÉRO FAITE », les nombres supprimés par catégorie, « Vérifications passées ».
3. Encaisser une vente en caisse : elle porte le n° 1. Dans l'admin, les stocks sont à 0, non suivis, et « Reprendre le suivi » fonctionne.

### Test 3 — confirmation globale fausse
1. `OUI` partout, puis taper autre chose que le schéma.
2. Attendu : « Confirmation différente : rien n'est supprimé. »

### Tests automatiques
```
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 \
    poetry run pytest tests/pytest/test_remettre_a_zero_les_ventes.py -v"
```
Chaque test tourne dans une transaction annulée : rien n'est supprimé pour de vrai dans la base de dev.
