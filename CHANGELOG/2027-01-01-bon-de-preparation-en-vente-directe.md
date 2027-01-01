# Bon de préparation en vente directe / Preparation ticket for direct sales

**Date :** 2027-01-01
**Migration :** Oui : `laboutik.0015_bon_de_preparation_en_vente_directe` (`manage.py migrate_schemas`), à appliquer **avant** de redémarrer
**Documentation :** https://doc.tibillet.coop/docs/imprimer-un-ticket

## Résumé / Summary

**Quoi / What :** Une vente payée au comptoir envoie maintenant ses bons en cuisine et au bar, comme une table. La commande porte un numéro, affiché à la fin du paiement et dans la liste des ventes. Le bon peut être réimprimé, et un double peut sortir sur le terminal.
/ A sale paid at the counter now sends its tickets to the kitchen and the bar, like a table. The order has a number, shown at the end of the payment and in the sales list. The ticket can be reprinted, and a copy can print on the terminal.

**Pourquoi / Why :** Seules les commandes de table partaient en préparation. Au comptoir, le client et la cuisine n'avaient aucun numéro en commun.
/ Only table orders were sent to preparation. At the counter, the customer and the kitchen shared no number.

- Le bon part quand le paiement est validé, jamais quand le moyen de paiement est choisi. Pour une addition partagée au comptoir, il part à la première part payée. / The ticket leaves when the payment is confirmed. For a shared bill at the counter, it leaves with the first share.
- Un article part si sa catégorie a une imprimante pour ce point de vente. C'est la règle des tables. / An item is sent if its category has a printer for this point of sale, as for tables.
- Les numéros sont communs aux tables et au comptoir. Ils repartent à 1 chaque jour de service. / Tables and counter share the same numbers, restarting at 1 each service day.
- Le bon affiche le tarif de chaque article, le poids d'une pesée, et le numéro de la vente quand il existe. / The ticket shows each item's rate, the weight of weighed items, and the sale number when there is one.
- Nouvelle case « Imprimer aussi le bon sur le terminal » sur la fiche d'un point de vente, décochée par défaut. Elle vaut aussi pour les tables. / New checkbox on a point of sale, off by default. It also applies to tables.
- Une imprimante désactivée est nommée à l'écran, au paiement comme à la réimpression. / A disabled printer is named on screen, when paying and when reprinting.
- À la fin du paiement, le bouton « Imprimer » s'appelle maintenant « Ticket caisse ». / On the end screen, the "Imprimer" button is now called "Ticket caisse".

**À l'installation / Deployment :**
- **avant la mise en production, lister les lieux concernés** avec la commande ci-dessous / before going live, list the venues concerned with the command below ;
- appliquer la migration, puis redémarrer **aussitôt** Gunicorn, Daphne et Celery. Entre les deux, créer un point de vente avec l'ancien code échoue : il ne connaît pas la nouvelle colonne obligatoire / migrate, then restart Gunicorn, Daphne and Celery right away: in between, the old code cannot create a point of sale ;
- lancer le workflow de traduction : les nouveaux textes sont en français seulement / run the translation workflow.

**Tout point de vente, Direct ou Restaurant, dont une catégorie a une imprimante imprime aussi ses ventes sans table**, dès la mise à jour. Le lieu n'a pas forcément choisi ces réglages : la migration `laboutik.0010` a pu les reprendre automatiquement de l'ancienne imprimante de catégorie. Pour ne pas imprimer ces bons, retirer la ligne de ce point de vente dans « Commandes à préparer », sur la fiche de l'imprimante. Attention : pour un point de vente Restaurant, cela arrête aussi les bons de ses tables.
/ Any point of sale, Direct or Restaurant, whose category has a printer now also prints its sales without a table. Migration `laboutik.0010` may have copied these settings from the old category printer. Removing the line also stops table tickets.

Cette commande ne fait que lire. Elle marche avec l'ancien code, donc avant la mise à jour. Une ligne par réglage : lieu, point de vente, type, catégorie, imprimante. / Read-only, works before the update.

```bash
docker exec -i lespass_django poetry run python manage.py shell <<'EOF'
from django_tenants.utils import tenant_context
from Customers.models import Client
from laboutik.models import ImprimanteDeCategorie

# Les emplacements vides (WAITING_CONFIG) ne sont pas des lieux : leur base peut être incomplète.
lieux = Client.objects.exclude(schema_name="public").exclude(categorie=Client.WAITING_CONFIG)
for lieu in lieux.order_by("name"):
    with tenant_context(lieu):
        lignes = ImprimanteDeCategorie.objects.select_related(
            "point_de_vente", "categorie", "printer"
        ).order_by("point_de_vente__name", "categorie__name")
        for ligne in lignes:
            print(
                lieu.name,
                ligne.point_de_vente.name,
                ligne.point_de_vente.get_comportement_display(),
                ligne.categorie.name,
                ligne.printer.name,
                sep=" | ",
            )

EOF
```

### Fichiers modifiés / Modified files

| Fichier / File | Changement / Change |
|---|---|
| `laboutik/models.py`, migration `0015` | `EnvoiEnPreparation.vente`, `PointDeVente.imprimer_le_bon_sur_le_terminal`, texte d'aide du point de vente d'une commande à préparer |
| `laboutik/views.py` | Envoi des bons au paiement, double du terminal, réimpression, message des imprimantes désactivées |
| `laboutik/services_table.py` | Articles d'un envoi rangés par imprimante, résumé pour l'écran de fin |
| `laboutik/printing/formatters.py`, `tasks.py` | Tarif, poids, numéro de vente, double du terminal |
| `laboutik/printing/escpos_builder.py`, `sunmi_inner.py` | Écriture du numéro de vente sur le papier |
| `laboutik/affichage_des_ventes.py` | Numéros de commande d'une vente |
| `laboutik/templates/laboutik/partial/` | Écran de fin, liste et détail des ventes |
| `laboutik/static/css/ventes.css` | Numéro de commande en petit dans la liste ; boutons du détail à la ligne sur un petit écran |
| `Administration/admin/laboutik.py`, `admin_tenant.py` | Case du point de vente, colonne et champ « Commande » des ventes, bloc « Commandes à préparer » de l'imprimante (sans « mode restaurant ») |
| `tests/pytest/` | `test_impression_vente_directe.py` (neuf), et les tests des ventes, de l'addition partagée et du ticket |
| `tests/e2e/test_caisse_bon_de_preparation.py` | Neuf : payer, lire le numéro, le retrouver, réimprimer |

### Captures / Screenshots

![Le numéro de commande à la fin du paiement](images/2027-01-01-bon-de-preparation-en-vente-directe/01-paiement-reussi.jpg)
![La commande et le bouton « Réimprimer le bon » dans le détail d'une vente](images/2027-01-01-bon-de-preparation-en-vente-directe/02-detail-de-la-vente.jpg)

### Documentation

Le bon de commande est expliqué pour les ventes au comptoir, en plus des tables : quand il sort, comment donner un double au client et comment le réimprimer.
/ The order ticket is now explained for counter sales too: when it prints, how to give a copy and how to reprint it.

---

## Comment tester (à la main) / Manual test

### Préparation
1. Créer une imprimante **CUISINE** et une imprimante **BAR**.
2. Sur chaque fiche, dans **Commandes à préparer**, choisir une catégorie et le point de vente du comptoir.

### Test 1 : une vente au comptoir
1. Ajouter un plat et une boisson, toucher **VALIDER**, choisir **ESPÈCE**, puis toucher **Valider**.
2. L'écran affiche « Commande n° … » et « Envoyée : … » avec les deux imprimantes.
3. Un bon sort en cuisine avec le plat, un autre au bar avec la boisson. Ils portent le même numéro.
4. Recommencer par carte bancaire, puis par carte TiBillet.

### Test 2 : retrouver et réimprimer
1. Ouvrir **Ventes**, puis **Historique de commande** : « Commande … » est sous le numéro de la vente.
2. Toucher la ligne, puis **Réimprimer le bon** : « Bon relancé ». Les bons ressortent avec le même numéro.
3. Désactiver l'imprimante du bar, recommencer : le message ajoute « Aucun ticket pour : BAR (imprimante désactivée) ».

### Test 3 : le double du terminal
1. Cocher **Imprimer aussi le bon sur le terminal** sur la fiche du point de vente.
2. Vendre un plat et une boisson depuis un terminal qui a une imprimante : un seul double sort, avec les articles rangés par imprimante et sans prix.

### Test 4 : ce qui n'envoie rien
1. Vendre un article dont la catégorie n'a pas d'imprimante : pas de numéro, pas de bon.
2. Mettre une vente en pause : rien ne sort. La reprendre et la payer : le bon part.
3. Payer une table déjà envoyée : aucun nouveau bon.

### Test 5 : addition partagée au comptoir
1. Partager une addition et payer la première part : le bon sort, le message donne le numéro.
2. Payer les autres parts : aucun nouveau bon. L'écran de fin rappelle le numéro.

### Tests automatiques
- `make test impression`
- `make e2e ARGS="tests/e2e/test_caisse_bon_de_preparation.py"`

À essayer sur une vraie imprimante : la mise en page du bon et du double (ESC/POS et Sunmi intégrée).
