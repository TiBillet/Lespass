# CHANTIER-10 — Articles pour tireuses connectées : catégorie, TVA et place dans l'admin

**Date :** 2027-01-01. **Migration :** non. **Décisions :** Jonas, 2027-01-01.

## Problème

- Un article de tireuse (`Product.FUT`) n'a aucun écran pour choisir sa catégorie, sa TVA
  ou son prix d'achat.
- Son compte comptable vient de sa catégorie. Sans catégorie, l'export FEC est refusé.
- Il est rangé loin des articles de caisse, et les catégories ne sont visibles que si le
  module Caisse est actif.

## Décisions

1. **Nom** : « Articles pour tireuses connectées », comme le module « Tireuses connectées ».
   « Fût » reste le mot pour ce qui est branché sur une tireuse (« Fût actif »).
2. **Menu** : caisse et tireuses actives, la page est dans le module Caisse, sous les articles
   de caisse. Caisse éteinte, elle reste dans Tireuses, avec les catégories. Une page n'est
   que dans un seul module à la fois.
3. **Fiche** : mêmes champs que l'article de caisse (catégorie, TVA, prix d'achat). Les blocs
   de l'écran de la tireuse et le prix au litre restent propres à cette fiche.
4. **Catégorie obligatoire** sur un article de tireuse. Aucun nom de catégorie n'est imposé.
   Elle reste facultative sur un article de caisse.
5. **Compte comptable jamais obligatoire** : beaucoup de lieux n'ont pas de comptabilité en
   partie double.
6. **TVA** : la catégorie est un raccourci. Un article enregistré SANS TVA prend celle de sa
   catégorie, et un message le dit. Une TVA déjà choisie n'est jamais remplacée.
7. **Compte** : il reste sur la catégorie seulement. Une correction du comptable vaut alors
   pour tous les articles de la catégorie.
8. **Fiche catégorie** : l'aide de la TVA explique la démarche. Le bouton « Synchroniser la
   TVA » est placé juste sous le champ TVA.

## Approches écartées

- Une seule liste pour tous les articles : deux formulaires derrière une même liste.
- Fusionner les deux types d'article : toucherait la tireuse, le stock et la caisse.
- Copier le compte sur l'article : migration, et un compte corrigé sur la catégorie ne
  suivrait plus.

## Correction jointe

`PointDeVenteForm` : un seul `.exclude()` avec deux conditions n'excluait que les produits
qui remplissent les deux. Recharges et articles de tireuse étaient proposés.

## Limites

- Les articles de tireuse existants n'ont pas de catégorie tant que le lieu n'a pas ouvert
  leur fiche. L'export FEC passe ensuite, anciens tirages compris.
- Les tirages déjà enregistrés gardent leur TVA.
