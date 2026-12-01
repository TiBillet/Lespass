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

### 2026-12-01 — Les partages commencés au comptoir rejoignent la liste
/ Started counter sharings join the list

- Une addition du comptoir dont une part est payée apparaît dans l'encadré « ventes en
  attente » : « Partage commencé », déjà payé, reste, articles dépliables. Un seul bouton,
  « Reprendre » : la caisse de son point de vente s'ouvre avec `?partage=<uuid>` et sa
  page de partage se rouvre. Pas de Supprimer (de l'argent est encaissé).
- La page de partage se quitte toujours (« Reprendre plus tard »), au comptoir aussi.
- La caisse ne rouvre plus d'elle-même un partage au chargement : la liste suffit.
- Le titre « N ventes en attente » compte les ventes en pause et les partages commencés.
- Fichiers : `services_addition_partagee.py` (`additions_partagees_en_cours`, remplace
  `addition_sans_table_en_cours`), `views.py` (`point_de_vente` lit `?partage=`,
  `_additions_partagees_pour_l_ecran_ventes`, `PartageViewSet`), `_ventes_en_pause.html`,
  `_reprendre_le_partage.html`, `hx_partage_addition.html`, `ventes.css`,
  `partage_addition.css`, tests `test_addition_partagee.py` et `test_ventes_en_pause.py`.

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

### Test 5 — partage commencé au comptoir
1. Comptoir : panier → PARTAGER → payer 10 € → « Reprendre plus tard » : la caisse est libre.
2. Recharger la caisse : le partage ne se rouvre pas tout seul.
3. Écran Ventes : la ligne « Partage commencé, 10,00 € déjà payé », « Reste … ».
4. « Reprendre » : la caisse s'ouvre et la page de partage avec elle. Payer le reste.

### Verifs DB / Playwright
- `poetry run pytest tests/pytest/test_ventes_en_pause.py -v`
- Scénario Playwright à écrire : la reprise remplit le panier (JS non testé par pytest).
