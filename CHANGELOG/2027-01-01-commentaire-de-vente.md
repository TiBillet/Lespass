# Commentaire d'une vente / Sale comment

**Date :** 2027-01-01
**Migration :** Oui : `BaseBillet.0268` et `laboutik.0016` (`manage.py migrate_schemas`), à appliquer **avant** de redémarrer
**Documentation :** https://doc.tibillet.coop/docs/imprimer-un-ticket

## Résumé / Summary

**Quoi / What :** La caisse permet d'écrire un commentaire sur la vente : un prénom, un numéro de bipper, une consigne. Il s'imprime sur le bon de préparation et reste sur la vente.
/ The register lets you write a comment on the sale: a first name, a pager number, an instruction. It prints on the preparation ticket and stays on the sale.

**Pourquoi / Why :** Au comptoir, il faut savoir à qui donner la commande. En cuisine, il faut lire les consignes du client.
/ At the counter, staff need to know who the order is for. The kitchen needs the customer's instructions.

- Le bouton « Commentaire » est dans le panier et sur l'écran de choix du paiement, sur tous les points de vente, avec ou sans imprimante. / The button is in the cart and on the payment screen, on every point of sale.
- Un commentaire compte 60 caractères au plus. / 60 characters at most.
- Il s'affiche à la fin du paiement (« aucun » s'il est vide), dans le détail de la vente et dans l'administration. / Shown at the end of the payment, in the sale details and in the admin.
- Sur une table, chaque envoi en préparation porte son commentaire. La vente les garde tous, un par ligne. / On a table, each send has its own comment; the sale keeps them all.
- Une vente en pause garde son commentaire. Il aide à la retrouver dans l'écran Ventes, et revient dans le panier à la reprise. / A paused sale keeps its comment.
- Le commentaire ne s'imprime pas sur le ticket de caisse du client. / Not printed on the customer receipt.

**À l'installation / Deployment :** migrer **hors des heures de service**, puis redémarrer **aussitôt** Gunicorn, Daphne et Celery. Dans un lieu déjà migré, l'ancien code ne peut plus créer **aucune vente**, à la caisse comme en ligne, jusqu'au redémarrage : il ne connaît pas la nouvelle colonne obligatoire. Ensuite, lancer `collectstatic` (nouveaux fichiers `commentaire.js` et `commentaire.css`) ; lancer le workflow de traduction.
/ Migrate outside opening hours, then restart Gunicorn, Daphne and Celery right away: in between, the old code cannot create any sale in a migrated venue. Then run `collectstatic`, then the translation workflow.

### Fichiers modifiés / Modified files

| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models_vente.py`, migration `0268` | `Vente.commentaire` |
| `laboutik/models.py`, migration `0016` | `EnvoiEnPreparation.commentaire` |
| `BaseBillet/services_vente.py`, `laboutik/services_table.py`, `services_addition_partagee.py`, `services_ventes_en_pause.py` | Le commentaire passe du panier à la vente, à l'envoi et à la pause |
| `laboutik/views.py` | Lecture du commentaire, écrans du paiement, écran de fin |
| `laboutik/printing/` | Commentaire sur le bon et sur son double (ESC/POS et Sunmi) |
| `laboutik/templates/cotton/bouton_commentaire.html`, `partial/_fenetre_commentaire.html` | Neufs : le bouton et la fenêtre de saisie |
| `laboutik/static/js/commentaire.js`, `css/commentaire.css` | Neufs |
| `laboutik/static/js/addition.js` | Commentaire vidé avec le panier, remis à la reprise d'une pause |
| `Administration/admin_tenant.py` | Commentaire sur la fiche d'une vente, s'il existe |
| `tests/` | `test_commentaire_de_vente.py` et `test_caisse_commentaire.py` (neufs), et les tests des ventes |

### Captures / Screenshots

![Le commentaire dans le panier](images/2027-01-01-commentaire-de-vente/01-commentaire-dans-le-panier.jpg)
![Le commentaire à la fin du paiement](images/2027-01-01-commentaire-de-vente/02-paiement-reussi.jpg)

### Documentation

Nouvelle partie « Ajouter un commentaire : prénom, bipper, consigne », avec une capture du panier.
/ New part about adding a comment to a sale, with a screenshot of the cart.

---

## Comment tester (à la main) / Manual test

### Test 1 : du panier au bon
1. Ajouter un article dont la catégorie a une imprimante de préparation.
2. Toucher **Commentaire**, écrire « Sophie », toucher **Valider**.
3. Toucher **VALIDER**, puis payer en espèces.
4. Le bon porte « Commentaire : Sophie ». L'écran de fin aussi. Le ticket de caisse, non.
5. Toucher **OK** : le panier suivant affiche « aucun ».

### Test 2 : la deuxième chance
1. Toucher **VALIDER** sans commentaire : l'écran du paiement affiche « aucun ».
2. Toucher **Commentaire** sur cet écran, écrire, valider, payer : le commentaire est gardé.

### Test 3 : une table
1. Envoyer un premier plat avec « allergie noix », puis un second avec « bien cuit ».
2. Chaque bon ne porte que son commentaire. Le détail de la vente, après paiement, affiche les deux.

### Test 4 : une pause
1. Écrire « Sophie », mettre la vente en pause, ouvrir **Ventes** : « Sophie » est dans la liste.
2. Reprendre la vente : le commentaire est revenu dans le panier.

### Tests automatiques
- `make test impression`
- `make e2e ARGS="tests/e2e/test_caisse_commentaire.py tests/e2e/test_caisse_ventes_en_pause.py"`

À essayer sur une vraie imprimante : la taille du commentaire sur le bon.
