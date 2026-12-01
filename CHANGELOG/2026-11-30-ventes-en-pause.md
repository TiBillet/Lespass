# Ventes en pause / Paused sales

**Date :** 2026-11-30
**Migration :** Oui — `laboutik/migrations/0004_commande_en_pause.py` (nouveau choix de
statut `EN_PAUSE` sur `CommandeSauvegarde`). `docker exec lespass_django poetry run python manage.py migrate_schemas`

## Resume / Summary
**Quoi / What :** Un bouton « Mettre en pause » dans l'en-tête du ticket (service direct,
et mode resto sans table) met le panier de côté. Les ventes en pause apparaissent en
haut de l'écran Ventes dans un encadré repliable « N ventes en attente » : heure, point
de vente, nombre d'articles, total, articles dépliables, boutons « Reprendre » et
« Supprimer ». Reprendre rouvre la caisse de la vente avec ses articles dans le panier.
La clôture liste les ventes en pause avec les tables ; « Tout clôturer quand même » les
supprime.
/ A "Pause" button puts the cart aside; paused sales are listed at the top of the Sales
screen (foldable box) with Resume / Delete; the closure alert lists them too.

**Pourquoi / Why :** Mettre une vente de côté (client qui cherche sa carte, commande à
finir) et servir quelqu'un d'autre sans perdre le panier.
/ Put a sale aside and serve someone else without losing the cart.

Règles :
- Une vente en pause = un panier sauvegardé : `CommandeSauvegarde` EN_PAUSE, sans table ni
  vente, avec ses `ArticleCommandeSauvegarde`. Rien en compta, stock intact.
- Refusés comme pour une table : points, consigne, prix libre, poids/volume, recharge,
  adhésion, billet. Pas de pause avec une table.
- Reprendre redirige vers la caisse de la vente avec `?reprendre=<uuid>`. C'est la caisse
  qui lit la vente en pause, remet ses lignes dans le panier et la supprime : elle reste en
  base tant que la caisse n'est pas servie, et un rechargement ne la remet pas deux fois.
  Pas de session. Prix du moment à l'encaissement. Un article qui n'est plus vendable sur
  ce point de vente est signalé.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/models.py` + migration 0004 | Statut `EN_PAUSE` |
| `laboutik/services_ventes_en_pause.py` | Nouveau : pause, liste, reprise, suppression |
| `laboutik/views.py`, `laboutik/urls.py` | `VentesEnPauseViewSet` (route `pause/`), écran Ventes, reprise par `?reprendre=<uuid>`, clôture |
| `cotton/addition.html` | Bouton « Mettre en pause » |
| `partial/_ventes_en_pause.html`, `partial/_reprendre_la_vente.html` | Nouveaux |
| `partial/hx_recap_en_cours.html`, `partial/hx_cloture_tables_ouvertes.html`, `views/common_user_interface.html`, `views/restaurant_interface.html` | Inclusions, alerte |
| `static/js/addition.js` | `additionReprendreLaVente`, état du bouton pause |
| `static/css/ventes.css`, `addition.css`, `overlay.css` | Styles |
| `tests/pytest/test_ventes_en_pause.py` | Nouveau (17 tests) |

---

## Comment tester (a la main) / Manual test

### Test 1 — pause et reprise
1. Comptoir : 2 bières et 1 burger dans le panier, « Mettre en pause » : message, panier vidé.
2. Écran Ventes : « 1 vente en attente » replié. Cliquer : la vente, son total ; la déplier : ses articles.
3. « Reprendre » : la caisse s'ouvre avec les 3 articles (quantités et total justes, badges des tuiles).
4. Encaisser normalement.

### Test 2 — supprimer
1. Mettre une vente en pause, écran Ventes, « Supprimer » puis « Confirmer » : l'encadré disparaît.

### Test 3 — cas refusés
1. Avec une table choisie : pas de bouton pause.
2. Un retour de consigne ou un article au poids dans le panier : refus avec la raison.

### Test 4 — clôture
1. Une vente en pause, lancer la clôture : l'alerte liste « 1 vente en pause ».
2. « Tout clôturer quand même » : le Z est fait, la vente en pause a disparu.

### Verifs DB / Playwright
- `poetry run pytest tests/pytest/test_ventes_en_pause.py -v`
- Scénario Playwright à écrire : la reprise remplit le panier (JS non testé par pytest).
