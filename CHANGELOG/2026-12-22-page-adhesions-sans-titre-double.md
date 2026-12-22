# Page Adhésions : un seul titre / Memberships page: a single title

**Date :** 2026-12-22
**Migration :** Non
**Documentation :** Aucune page : simple retrait d'un titre répété.

## Resume / Summary
**Quoi / What :** la page publique des adhésions n'affiche plus le sous-titre « Adhésions » ni la phrase « Une relation d'appartenance, pas seulement un service ». / The public memberships page no longer shows the repeated "Adhésions" subtitle and its tagline.
**Pourquoi / Why :** le titre de la page, réglable dans l'admin, dit déjà la même chose. La phrase était écrite en dur : un lieu ne pouvait pas la changer. / The page title, set in the admin, already says it. The tagline was hardcoded.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `pages/templates/pages/V2/vues/adhesions.html` | Phrase et filet retirés, `<h2>` gardé pour les lecteurs d'écran seulement. Bloc « Réservations » commenté supprimé |
| `pages/templates/pages/V2/vues/services.html` | Supprimé : aucune vue ne l'affichait / Deleted: rendered by no view |
| `pages/templates/cotton/V2/ressource_card.html` | Commentaire d'en-tête : mention de `services.html` retirée |

### Captures / Screenshots
![La page Adhésions avec son seul titre](images/2026-12-22-page-adhesions-sans-titre-double/01-page-adhesions.jpg)

---

## Comment tester (a la main) / Manual test
1. Ouvrir `/memberships/` sur un lieu avec le skin V2.
2. Le titre de la page est affiché une seule fois, suivi directement des cartes.
3. Dans l'admin, changer le nom du menu des adhésions : le titre de la page suit.
