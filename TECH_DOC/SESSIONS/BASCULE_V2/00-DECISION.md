# 00 — Décision : on migre les anciens lieux vers le moteur V2

**Date :** 2026-12-13
**Décideur :** le mainteneur.
**Statut :** actée. Elle complète la décision S6 du 2026-06-10 (`../FEDOW_IMPORT/INDEX.md`).

---

## 1. Ce qui change par rapport à S6

S6 disait : « aucune migration de données ». Les anciens lieux restaient sur l'ancien
Fedow et sur LaBoutik V1. Seuls les nouveaux lieux utilisaient le moteur V2.

**On ajoute maintenant la suite du scénario S3** (`../FEDOW_IMPORT/03-scenarios-coexistence.md`) :

1. Aujourd'hui : mode hybride. Les lieux V2 acceptent le FED de l'ancien Fedow (fait).
2. **Ce chantier** : on migre les anciens lieux un par un. On migre leur monnaie locale,
   leur monnaie cadeau et leur caisse LaBoutik V1.
3. Plus tard, dans un chantier à part : on migre le FED, en dernier, puis on éteint
   l'ancien Fedow.

## 2. Les décisions du mainteneur

### Le périmètre

| # | Décision |
|---|---|
| D-01 | On migre les monnaies TLF (locale), TNF (cadeau), TIM (temps) et FID (fidélité). Le FED reste sur l'ancien Fedow jusqu'à la fin. |
| D-02 | On importe **tout l'historique** des transactions de l'ancien Fedow, pas seulement les soldes. L'usager a le droit de savoir ce qui s'est passé, et on a le devoir légal de le lui montrer. |
| D-03 | La création (CREATION) d'une monnaie est celle de l'ancien Fedow. |
| D-04 | Une monnaie garde **le même uuid** dans les deux moteurs. |
| D-05 | On importe **absolument tout** LaBoutik V1 : catalogue (articles, catégories, points de vente, TVA, tables…), **toutes les ventes depuis le début**, et les membres **avec** leurs données personnelles. |
| D-06 | Les montants TTC importés correspondent **au centime** à ceux de LaBoutik V1. |

### La méthode

| # | Décision |
|---|---|
| D-07 | On migre **lieu par lieu** : le lieu, sa caisse et sa monnaie propre. |
| D-08 | **CLAF** migre en **une seule nuit**, tous ses lieux ensemble. Aucun lieu CLAF n'utilise LaBoutik V1 : on y paie uniquement par QR code. |
| D-09 | Hors CLAF, une monnaie partagée entre plusieurs lieux est **isolée** avant la migration. On la retire de ses fédérations, et seul son lieu d'origine l'accepte. Les partenaires ne s'en servent qu'à la marge. Elle migre ensuite comme une monnaie propre. |
| D-10 | Les monnaies cadeau (TNF) partagées ne passent jamais dans la cascade de paiement. Aucun lieu ne fédère ses cadeaux. |
| D-11 | L'ancien Fedow **peut être modifié**. On y ajoute une action « Migration vers V2 », qui met à 0 les jetons migrés. |
| D-12 | Une seule instance Lespass, multi-tenant. Plusieurs noms de domaine (dont `.re`) pointent vers le même moteur. Le constat B7 de l'audit de juin (« deux instances ») était faux. |
| D-13 | Tous les LaBoutik V1 sont reliés à l'ancien Fedow. La source des soldes est donc toujours l'ancien Fedow. |

### La comptabilité

| # | Décision |
|---|---|
| D-14 | On **casse la chaîne fiscale** des lieux migrés. C'est assumé : la chaîne n'est pas encore officielle, et intégrer les ventes passées est le but principal de la migration. |
| D-15 | On renumérote toutes les ventes du lieu dans l'ordre du temps (LaBoutik V1 et V2 ensemble). On réécrit les empreintes. On **relance toutes les clôtures J une par une**. Les numéros de clôture repartent à 1. **Pas de J « reprise ».** Aucun lieu n'a branché de logiciel comptable, et aucun FEC n'a été envoyé. |
| D-16 | Seul impératif : **aucun doublon** pour les ventes déjà enregistrées dans les deux moteurs (billets, adhésions, ventes en ligne). On les rapproche par uuid ou par hash. |
| D-17 | Les tables jamais soldées et les paiements fractionnés qu'on ne peut rattacher à aucune vente ne sont **pas importés**. Ils sont listés dans le rapport d'import. |
| D-18 | Le cashback (`HB`) est importé : c'est une vente payée par CB et une sortie d'espèces. Les ventes Oceco deviennent des recharges cadeau. Les badges sont ignorés (inutilisés). |
| D-19 | La TVA suit la règle V2 (calcul par ligne, en centimes, D6 du chantier 05). Le TTC est égal au centime. Le HT et la TVA peuvent différer de quelques centimes des anciens tickets Z V1. |

### Les chantiers induits

| # | Décision |
|---|---|
| D-20 | Le **paiement QR en V2** est **prioritaire** et se lance au plus vite. `QrCodeScanPay` n'a aucune branche V2 aujourd'hui. C'est un prérequis de la nuit CLAF. |
| D-21 | On construit dans `fedow_core` l'outil des **créances entre lieux** (remise en banque). On ne solde pas toutes les créances avant la nuit : trop de lieux, trop de travail. |

### La règle de conception

| # | Décision |
|---|---|
| D-22 | **Pas de sur-ingénierie.** On ne corrige pas un cas qui n'arrive pas sur le terrain. Chaque garde-fou de la SPEC cite le cas réel qui le justifie, avec sa preuve dans le code. Une supposition seule ne suffit pas. |

## 3. Ce qui reste à confirmer

| # | Question | Proposition |
|---|---|---|
| Q-01 | D1 du chantier de rapatriement des cartes : une carte d'un lieu encore legacy, sans copie locale, est refusée au scan d'un lieu V2, même pour payer en FED. | Lever ce refus quand la raison 6 de la bascule est réécrite (voir SPEC §6). |

## 4. Ce qui est écarté, et pourquoi

| Idée | Raison |
|---|---|
| Généraliser le cran legacy aux monnaies partagées, avec une route Fedow multi-monnaies (F2) | Remplacée par D-08 et D-09. |
| Registre séparé pour l'historique V1 | Remplacé par D-14 et D-15. |
| J « reprise » qui couvre la période avant la bascule | Remplacée par D-15. |
| Corriger une adhésion V1 envoyée au montant du panier entier | Le cas n'existe pas : LaBoutik V1 ne permet pas une recharge et une adhésion dans le même panier. |
| Solder toutes les créances avant la nuit CLAF | Remplacé par D-21. |
| Importer seulement les soldes | Remplacé par D-02. |
