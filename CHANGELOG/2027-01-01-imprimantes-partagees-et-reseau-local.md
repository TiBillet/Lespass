# Imprimantes : partagées entre caisses, Epson en réseau local, tickets de commande numérotés / Printers: shared between registers, local network Epson, numbered order tickets

**Date :** 2027-01-01
**Migration :** Oui : `laboutik.0013_impression_reseau_et_envois_en_preparation` et `laboutik.0014_imprimante_integree_et_largeur_du_papier` (`manage.py migrate_schemas`)
**Documentation :** https://doc.tibillet.coop/docs/imprimer-un-ticket

## Résumé / Summary

**Quoi / What :** Les imprimantes Sunmi Cloud impriment de nouveau. Une caisse peut imprimer sur une imprimante du réseau local : Epson et compatibles (ESC/POS), ou Sunmi. Les tickets de commande portent un numéro du jour et le nom de la personne qui a pris la commande, en une ou plusieurs copies. Un ticket qui ne sort pas alerte la caisse qui l'a demandé, et elle seule. Plusieurs caisses peuvent partager l'imprimante intégrée d'une tablette. Une tablette Sunmi qu'on appaire reçoit son imprimante toute seule. Les commandes à préparer se règlent sur la fiche de l'imprimante.
/ Sunmi Cloud printers work again. A register can print on a local network printer: Epson and compatible (ESC/POS), or Sunmi. Order tickets carry a daily number and the name of who took the order, in one or more copies. A ticket that fails to print alerts only the register that asked for it. Several registers can share a tablet's built-in printer. Pairing a Sunmi tablet creates its printer. Preparation orders are set on the printer's page.

**Pourquoi / Why :** L'admin enregistrait les identifiants Sunmi Cloud en clair, alors que l'impression les attend chiffrés. Les refus de Sunmi passaient pour des succès. L'impression en réseau local partait du serveur, qui ne voit pas le réseau du lieu.
/ The admin stored Sunmi Cloud credentials in plain text while printing expects them encrypted. Sunmi refusals were seen as successes. Local printing was sent by the server, which cannot see the venue's network.

**À l'installation / Deployment :**
- nouvelle dépendance `python-escpos` : reconstruire l'image / new dependency, rebuild the image ;
- redémarrer Celery, Daphne et Gunicorn / restart them ;
- **seul le réseau local** demande un nouvel APK LaBoutik / only local network printing needs a new APK ;
- après la migration, ouvrir les imprimantes **Sunmi Inner** utilisées par plusieurs caisses, ou par aucune, et choisir la **Tablette qui porte l'imprimante**. Sans elle, rien ne sort / after migrating, choose the host tablet of built-in printers used by several registers or none.

### Fichiers modifiés / Modified files

| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/laboutik.py` | Identifiants Sunmi chiffrés ; fiche imprimante selon le type |
| `laboutik/models.py`, migration `0013` | Type `EP`, copies, `EnvoiEnPreparation` ; chiffrement des valeurs en clair |
| `laboutik/printing/sunmi_cloud_printer.py` | Délai de 10 s, réponse de Sunmi lue |
| `laboutik/printing/reseau_local.py`, `escpos_reseau.py`, `sunmi_lan.py` | Impression par la tablette |
| `laboutik/printing/alertes.py`, `tasks.py` | Alerte ciblée, copies, numéro |
| `laboutik/printing/formatters.py`, `laboutik/services_table.py`, `laboutik/views.py` | Numéro du jour, terminal demandeur |
| `wsocket/consumers.py`, `wsocket/routing.py` | Canal `ws/impression-reseau/` |
| `laboutik/static/js/impressionReseauLocal.js`, `laboutik/templates/laboutik/base.html` | File d'attente de la tablette. Chargé sur tous les appareils : un Raspberry Pi, qui ne sait pas imprimer sur le réseau local, signale l'échec et la caisse est alertée |
| `tests/e2e/test_impression_alerte_sans_plugin.py` | Un Raspberry Pi signale le ticket qu'il ne peut pas imprimer |
| `laboutik/static/css/alerte_impression.css` | Style des alertes, sorti du CSS restaurant : visible sur toutes les caisses |
| `laboutik/management/commands/create_test_pos_data.py` | Démo : imprimantes Mock de cuisine et de bar pour le Restaurant |
| `laboutik/printing/appairage.py`, `discovery/views.py` | Imprimante créée à l'appairage d'une Sunmi |
| `Administration/admin/products.py` | Le bloc des imprimantes quitte la fiche catégorie |
| `Makefile`, `scripts/lancer_tests.sh`, `pytest.ini` | Famille de tests `make test impression` |
| `laboutik_client_android_v2/cordova_local_plugins/cordova-plugin-imprimante-reseau/` | Nouveau plugin Android |
| `TECH_DOC/SESSIONS/IMPRESSION/CHANTIER-07-…md` | Plan complet, avec la suite |

### Captures / Screenshots

![Fiche d'une imprimante Epson du réseau local](images/2027-01-01-imprimantes-partagees-et-reseau-local/01-fiche-imprimante-reseau-local.jpg)
![Fiche d'une imprimante intégrée, avec ses commandes à préparer](images/2027-01-01-imprimantes-partagees-et-reseau-local/02-fiche-imprimante-commandes.jpg)
![Alerte « Ticket non imprimé » sur l'écran qui a envoyé la commande](images/2027-01-01-imprimantes-partagees-et-reseau-local/03-alerte-ticket-non-imprime.jpg)

### Documentation

Nouveau comparatif des appareils (ordinateur, Android, Sunmi, Raspberry Pi) et des imprimantes, avec les plans pour fabriquer sa caisse. La page « Imprimer un ticket » explique aussi les bons de commande en cuisine et l'alerte « Ticket non imprimé ».
/ New comparison of devices and printers, with plans to build your own register. The printing page now covers kitchen order tickets and the "not printed" alert.

Pages modifiées le 2027-01-01 : `choisir-un-appareil-compatible-avec-laboutik`, `imprimer-un-ticket`, `appairer-un-appareil`, `prendre-des-commandes`, `ajouter-des-tables`, `le-mode-kiosk-un-tpe-stripe-pour-les-recharges-federee`.

À faire après la mise en production : dans `imprimer-un-ticket`, retirer la phrase « Certains réglages de cette page arrivent avec la prochaine mise à jour ». À faire à la sortie de l'application Android : remplacer les « Bientôt ». Capture à refaire : la liste des imprimantes.

---

## Comment tester (à la main) / Manual test

### Test 1 — Sunmi Cloud
1. **Paramètres de caisse**, bloc **Sunmi Cloud** : saisir l'App ID et l'App Key, enregistrer.
2. La page affiche **Identifiants enregistrés** en vert, et jamais les valeurs.
3. Liste **Imprimantes**, action **Imprimer un ticket de test** : le ticket sort.

### Test 2 — Epson en réseau local (nouvel APK)
1. Créer une imprimante **Réseau local : ESC/POS (Epson et compatibles)** avec son adresse IP.
2. La choisir sur un terminal, puis relancer l'application de ce terminal.
3. Faire une vente, puis **Imprimer** : accents, « € », QR code et coupe sont corrects.
4. Éteindre l'imprimante, recommencer : l'alerte s'affiche sur cette caisse seulement.

### Test 3 — Commande de table
1. Régler **Copies des tickets de commande** sur 2 pour l'imprimante de la cuisine.
2. Envoyer une commande : deux tickets sortent, avec le même numéro et le nom du responsable.
3. Réimprimer : le numéro ne change pas. L'envoi suivant prend le numéro d'après.

### Test 4 — Imprimante intégrée partagée
1. Appairer un V2s : son imprimante apparaît dans **Imprimantes**, avec un avertissement.
2. Ouvrir sa fiche, vérifier **Largeur du papier**, enregistrer : l'avertissement disparaît.
3. Sur la fiche d'une deuxième caisse, choisir cette imprimante.
4. Vendre et imprimer depuis la deuxième caisse : le ticket sort une seule fois, sur le V2s.

### Test 5 — Commandes sur la fiche imprimante
1. Fiche d'une imprimante, bloc **Commandes à préparer** : ajouter une catégorie et un point de vente.
2. Ajouter le même couple sur une autre imprimante : refus, avec le nom de la première.

### Test 6 — Commande avec les données de démo, sans matériel
1. Suivre les tickets : `tail -f logs/celery.logs`.
2. Caisse, point de vente **Restaurant**, **Table 1** : un Burger et un Coca, puis **Ajouter et envoyer**.
3. Deux tickets sortent, avec le même numéro : le Burger sur **Cuisine (mock)**, le Coca sur **Comptoir bar (mock)**.
4. Panne : admin, imprimante **Cuisine (mock)**, choisir le type **Sunmi Cloud** avec un numéro de série inventé, puis renvoyer un Burger. Après trois nouveaux essais (1 min 30), l'alerte s'affiche sur cet écran, et pas dans un autre navigateur. Remettre ensuite le type **Mock**.

### Tests automatiques
`make test impression` : le journal affiche chaque scénario et ses tickets.
