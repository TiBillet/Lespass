# Lecture de carte NFC depuis une table / NFC card reading from a table

**Date :** 2027-01-01
**Migration :** Non
**Documentation :** Aucune page : correction d'un bug, l'usage ne change pas.

## Résumé / Summary

**Quoi / What :** La caisse lit de nouveau les cartes NFC quand une table est choisie, avec « Check carte » et pour payer. / The POS reads NFC cards again once a table is chosen, for the card check and for payments.

**Pourquoi / Why :** Le lien d'une table ne transmettait pas `type_app`. La page de la table ne chargeait donc pas `cordova.js`, et le lecteur NFC ne démarrait pas. La valeur perdue se propageait ensuite aux autres pages de la caisse. / The table link dropped `type_app`, so the table page never loaded `cordova.js` nor started the NFC reader.

**Sécurité / Security :** Le logo et le bouton « Tables » de l'en-tête encodent `type_app`. Un lien piégé pouvait faire exécuter du JavaScript dans la caisse quand on touchait l'un des deux. / The header logo and "Tables" button now URL-encode `type_app`, closing a reflected XSS.

### Fichiers modifiés / Modified files

| Fichier / File | Changement / Change |
|---|---|
| `laboutik/templates/cotton/tables_definition.html` | Le lien de chaque table transmet `type_app`, encodé |
| `laboutik/templates/cotton/header.html` | `type_app` est encodé dans les deux `onclick` |
| `laboutik/templates/laboutik/partial/win_bottom_left.html` | Supprimé : plus inclus nulle part |
| `laboutik/static/css/win_bottom_left.css` | Supprimé : ne servait qu'au gabarit ci-dessus |
| `laboutik/templates/laboutik/partial/hx_choose_pv.html` | Supprimé : appelé nulle part |
| `laboutik/templates/laboutik/views/tables.html` | Supprimé : aucune vue ne le rendait, la grille s'affiche par-dessus l'écran de vente |
| `laboutik/README.md`, `TECH_DOC/SESSIONS/TODO/CAISSE-mode-gerant-et-tag-nfc-en-post.md` | Ne citent plus les gabarits supprimés |
| `laboutik/templates/laboutik/views/common_user_interface.html` | Le commentaire ne cite plus le gabarit supprimé |
| `tests/pytest/test_resto_touches_et_tables.py` | Trois tests : `type_app` est gardé, encodé dans les liens, encodé dans l'en-tête |

---

## Comment tester (à la main) / Manual test

### Test 1 — application Android, point de vente Restaurant

1. Ouvrir la caisse, puis toucher une table existante dans la grille.
2. Toucher « CHECK CARTE » et approcher une carte : ses informations s'affichent.
3. Ajouter un article, l'envoyer, puis encaisser en cashless : la carte est lue.
4. Toucher « Changer », choisir une autre table, refaire un « CHECK CARTE » : la carte est lue.

### Test 2 — sans table

1. Dans la grille, toucher « Continuer sans table ».
2. « CHECK CARTE » lit toujours la carte.

### Test 3 — imprimante intégrée Sunmi

Depuis une table, imprimer un ticket : l'impression part (`manageSunmiPrint.js` dépend aussi de `type_app`).
