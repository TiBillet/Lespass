# Caisse : créer un tarif depuis le panneau article / POS: create a price from the article panel

**Date :** 2026-12-13
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/modifier-la-caisse-depuis-la-caisse (section 3, « Les tarifs »)
**Spec :** `TECH_DOC/SESSIONS/MODE_EDITION_CAISSE/CHANTIER-04-nouveau-tarif.md`

## Résumé / Summary
**Quoi / What :** panneau article, écran « Tarifs » : un cadre « Nouveau tarif » crée un tarif en euros, avec un montant fixe ou un **prix libre** (le montant saisi est alors le minimum). Le nom est fabriqué (« 3,50 € » ou « Prix libre »). Le tarif apparaît tout de suite sur la tuile. Pour un article vendu **au poids ou au volume** (fût compris), le cadre devient « Nouveau tarif €/L » (ou €/kg), sans prix libre, et le tarif créé est au poids ou au volume (« 15,00 €/L »). Une **adhésion** n'a pas ce cadre (son tarif est aussi vendu en ligne et demande une durée) : renvoi à l'administration. Un texte d'aide renvoie à l'administration pour tout le reste (nom, points ou temps, poids, contenance, réservé aux adhérents, archivage). / "Prices" screen: a minimal "new price" form (euro amount, open price yes/no); everything else stays in the admin.

**Pourquoi / Why :** ajouter un tarif en plein service sans quitter la caisse, sans exposer toutes les options de l'admin. / Add a price from the POS, without the admin's complexity.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/serializers.py` | `PanneauArticleNouveauTarifSerializer` (hérite du champ `prix`, ajoute `free_price`) |
| `laboutik/views.py` | `ArticlePanelViewSet.tarif_creer` ; `_contexte_tarifs(nouveau_tarif_en_erreur=...)` |
| `laboutik/urls.py` | POST sur `/laboutik/article-panel/<uuid>/tarifs/` |
| `laboutik/templates/laboutik/partial/article_panel_tarifs.html` | cadre « Nouveau tarif », aide « administration » |
| `laboutik/static/css/articles.css` | `.panel-tarif-nouveau`, `.panel-case-a-cocher` |
| `tests/pytest/test_panneau_article_mode_gerant.py` | +9 tests, +1 cas 403 (fixe, prix libre, erreur, aide, au litre, prix libre au volume refusé, fût, adhésion) |

Nouvelles chaînes à traduire (msgid FR) : « Nouveau tarif », « Ajouter », « Prix libre », « le client choisit le montant ; celui saisi est le minimum », « Tarif « %(nom)s » créé », « Tarif « %(nom)s » créé : %(prix)s € minimum », le texte d'aide « Ici, un tarif se crée en euros… administration. », le texte d'aide raccourci « Les ventes déjà faites gardent leur prix… au nouveau. », « Nouveau tarif €%(unite)s », « le client paie la quantité servie, saisie à chaque vente », « Un tarif au poids ou au volume ne peut pas être en prix libre. », « Le tarif d'une adhésion se crée dans l'administration… ».


### Captures / Screenshots

Le cadre « Nouveau tarif » / The « Nouveau tarif » box :

![Le cadre « Nouveau tarif »](images/2026-12-12-caisse-mode-edition/04-tarifs.jpg)

### Documentation

Sous-section « Les tarifs » : changer un prix, créer un tarif fixe, en prix libre ou au poids et au volume.
/ Subsection on prices: change a price, create a fixed, open or per-weight/volume price.

---

## Comment tester (à la main) / Manual test

### Test 1 — tarif fixe
1. Caisse, « Modifier », toucher « Coca », « Tarifs ».
2. « Nouveau tarif » : 4,50, « Ajouter » : message « Tarif « 4,50 € » créé », la ligne « 4,50 € » apparaît, la tuile Coca montre deux pastilles de prix.

### Test 2 — prix libre
1. Même écran : 1, cocher « Prix libre », « Ajouter » : « Tarif « Prix libre » créé : 1,00 € minimum ». En vente, toucher Coca propose le prix libre (minimum 1 €).

### Test 2 bis — au litre
1. « Vin en vrac » (vendu au litre), « Tarifs » : « Nouveau tarif €/L », pas de case « Prix libre ».
2. 15, « Ajouter » : « Tarif « 15,00 €/L » créé ». En vente, le tarif demande la quantité en cl ; 25 cl = 3,75 €.

### Test 2 ter — adhésion
1. Une tuile d'adhésion, « Tarifs » : pas de « Nouveau tarif », un texte renvoie à l'administration.

### Test 3 — erreur
1. Saisir « abc », « Ajouter » : « Montant invalide », le cadre passe en rouge, aucun tarif créé.

### Nettoyage
Archiver les tarifs de test dans l'administration (fiche de l'article).

### Tests automatiques
- `tests/pytest/test_panneau_article_mode_gerant.py -k tarif`
