# Rapport de clôture lisible / Readable closure report

**Date :** 2026-12-13
**Migration :** Non

## Resume / Summary

**Quoi / What :** le rapport des ventes (fiche de clôture, rapport X, PDF joint au mail,
Excel, CSV, écran Z de la caisse) est réorganisé pour un bénévole. En-tête allégé ;
indicateurs (panier moyen, panier médian, cartes NFC utilisées) ; encaissements par moyen
(rapprochement avec le terminal de paiement) à la place de « Règlements » ; cashless avec
le nom de sa monnaie ; tiroir avec les recharges payées en espèces ; détail des ventes
façon LaBoutik V1 (un tableau par catégorie, sous-totaux, prix moyen, achat unitaire,
marge HT) ; annexes ouvertes (réconciliation, avoirs, points, contrôle) ; aide à la
lecture repliable dans l'admin, page « Comment lire ce rapport » dans le PDF.
/ The sales report is reorganised for volunteers: lighter header, indicators, collections
by method, cash top-ups in the drawer, V1-like sales detail with margin excluding VAT,
open appendices, reading help.

**Pourquoi / Why :** le rapport répétait des chiffres et cachait l'essentiel dans des
blocs repliés. Rien n'est perdu : ce qui quitte le corps du rapport va dans une annexe.
Les clôtures déjà scellées ne changent pas (l'HMAC porte sur le JSON stocké) ; le rapport
des clôtures futures gagne seulement des clés.
/ The report repeated figures and hid the essentials. Nothing is lost; sealed closures
are untouched, future reports only gain keys.

Spec : `TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-08-rapport-cloture-lisible.md` (relue Fable).

### Fichiers modifies / Modified files

| Fichier / File | Changement / Change |
|---|---|
| `comptabilite/rapport.py` | `section_indicateurs` (paniers, cartes NFC), `_cartes_nfc_des_ventes` (partagée avec l'habitus), clé `recharges_en_especes_en_centimes` du tiroir, clés `quantite_offerte` / `quantite_au_cout_connu` / `au_cout_inconnu` du détail par produit |
| `comptabilite/tasks.py` | les H, M, A stockent aussi les indicateurs |
| `comptabilite/presentation.py` | nouvel ordre, en-tête allégé, encaissements, indicateurs, tiroir, détail par catégorie, annexes ouvertes, annexe « Contrôle », aides (`section["aide"]`) |
| `comptabilite/templates/comptabilite/admin/_contenu_section_rapport.html` | aide repliable en tête de section |
| `comptabilite/templates/comptabilite/admin/_sections_rapport.html` | docstring : sections ouvertes |
| `comptabilite/templates/comptabilite/pdf/rapport_comptable.html` | page finale « Comment lire ce rapport » |
| `laboutik/views.py`, `laboutik/templates/laboutik/partial/hx_cloture_rapport.html` | l'écran Z montre « Encaissements par moyen » au lieu de « Règlements » |

Chaînes traduisibles nouvelles (msgid en français) : le workflow i18n est à lancer.

---

## Comment tester (a la main) / Manual test

### Test 1 — une journée de bar
1. À la caisse : vendre des bières en espèces, en carte bancaire et en monnaie locale ;
   recharger une carte en espèces ; offrir une bière ; vider une carte en espèces.
2. Clôturer (Ventes → « Clôturer toutes les caisses »).
3. Écran Z : « Encaissements par moyen » est affiché, plus « Règlements ».
4. Admin → Rapports → la clôture :
   - en-tête sans « dont avoirs… » ni « Nombre de ventes perpétuel » ;
   - « Par moyen de paiement » : « Monnaie locale — <nom de la monnaie> », ligne « Offert
     (non compté dans le chiffre d'affaires) » ;
   - « Indicateurs » : nombre de paniers, panier moyen, panier médian, cartes NFC ;
   - « Caisse espèces » : ventes en espèces, recharges en espèces, espèces rendues ;
     fond + lignes − sorties = solde théorique ;
   - « Détail des ventes » : un tableau par catégorie avec « Sous-total », puis
     « Total » ; marge « — » pour un produit sans prix d'achat ;
   - annexes ouvertes ; « Annexe — Contrôle » : perpétuel, ventes gratuites,
     intégrité OK ;
   - chaque « Comment lire cette section ? » se déplie.
5. Télécharger le PDF : dernière page « Comment lire ce rapport ».

### Test 2 — une ancienne clôture
1. Ouvrir une clôture créée avant ce chantier.
2. Le tiroir montre « Ventes et recharges » ; le détail affiche « — » pour la quantité
   offerte et l'achat unitaire ; pas de section « Indicateurs ». Le solde ne change pas.

### Test 3 — le rapport X
Admin → rapport temps réel : « Indicateurs » présent, pas d'annexe « Contrôle »,
« Habitus des cartes » et « Opérateurs » repliés ; l'habitus dit « Dépense moyenne par
carte ».

### Verifs DB / Playwright
- `tests/pytest/test_rapport_cloture_lisible.py` (nouveau, 15 tests sur des rapports
  écrits à la main : en-tête, monnaie, offert hors somme, tiroir, détail par catégorie,
  annexes, ordre et aides).
- `tests/pytest/test_rapport_unique.py` : indicateurs (paniers, cartes NFC), recharges
  en espèces du tiroir, quantité offerte et coût inconnu du détail par produit.
- 10 fichiers de tests existants adaptés au nouvel affichage (sections, libellés du
  tiroir, détail par catégorie, écran Z).
- Domaine rapport / clôture : `pytest` sur 24 fichiers, tous verts.
