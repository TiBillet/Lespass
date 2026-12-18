# CHANTIER 10 — Brouillon de documentation (NON PUBLIÉ)

Texte à ajouter à la page https://doc.tibillet.coop/docs/cloture-automatique-et-manuelle
(slug à garder). À publier par le mainteneur en Portable Text brut (skill `emdash-cli`),
après les captures. Rien n'a été envoyé à doc.tibillet.coop.

Emplacement conseillé : après « La clôture automatique », avant « Retrouver les clôtures ».
La section « Peut-on corriger après une clôture ? » gagne la dernière phrase ci-dessous.

---

## Quand une addition est encore ouverte

Une table peut payer une partie de l'addition le soir et le reste le lendemain. La clôture
ne bloque pas dans ce cas. Si des additions de table, des additions partagées du comptoir
ou des ventes en pause sont encore ouvertes, la caisse affiche une alerte. Elle liste chaque
addition avec **reste** (ce qu'il y a encore à payer) et **déjà reçu** (ce qui est déjà payé).

Deux boutons :

- **Clôturer en gardant les additions ouvertes** : les additions restent ouvertes et passent
  au lendemain. C'est le choix du soir ordinaire.
- **Clôturer et abandonner** : les additions sans part payée sont annulées (le stock est
  compté en perte) et les ventes en pause sont supprimées. Une addition qui a déjà une part
  payée n'est jamais annulée.

Le bouton **Retour** ferme l'alerte sans rien clôturer.

La clôture automatique de nuit garde toujours les additions ouvertes. Elle ne libère pas
les tables.

## Lire l'argent reçu sur des additions ouvertes

Une part payée le soir est de l'argent réellement reçu : elle est comptée dans le ticket Z
du jour où elle est reçue, même si l'addition n'est pas soldée. Le chiffre d'affaires et la
TVA, eux, sont comptés le jour où l'addition est soldée.

Le ticket Z montre donc deux lignes de rapprochement, seulement quand elles ne sont pas à zéro :

- **Reçu sur des additions ouvertes** : l'argent reçu ce jour sur des additions pas encore
  soldées. Il est en plus du chiffre d'affaires du jour.
- **Reçu les jours précédents** : l'argent reçu un jour précédent pour des additions soldées
  aujourd'hui. Il est déjà compté, il se retranche donc de l'argent reçu aujourd'hui pour
  retrouver le chiffre d'affaires.

Exemple : une table de 38 €. Le soir, elle paie 20 € en espèces. Le Z du soir montre
20 € **reçus sur des additions ouvertes**. Le lendemain, elle paie les 18 € restants. Le Z
du lendemain montre un chiffre d'affaires de 38 €, 18 € reçus, et 20 € **reçus les jours
précédents**. Sur les deux jours : 38 € d'argent reçu, 38 € de chiffre d'affaires.

Le bloc **Additions ouvertes** du ticket Z (et du ticket X) liste, au moment de la clôture :
le nombre d'additions, leur **total**, ce qui est **déjà reçu** et le **reste à encaisser**.
Il y a aussi une ligne **Ventes en pause**.

La ligne **Dont offert en partie** compte les articles dont seule une part a été offerte.

Le rapport en temps réel de l'administration passe en mode calendaire dès que vous
envoyez les dates de la période avec **Appliquer**.

## Offrir le reste d'une addition

Sur une addition partagée dont une partie est déjà payée, un gérant peut toucher
**Offrir le reste**. L'addition est soldée : ce qui n'est pas payé est compté comme offert.
Ce bouton demande le **Mode gérant**. S'il n'y a encore aucune part payée, utilisez plutôt
**Offrir**.

## Peut-on corriger après une clôture ? (à ajouter à la fin de la section)

Les parts payées sur une addition ouverte sont elles aussi scellées par la clôture : un
règlement déjà couvert par un ticket Z ne se modifie plus et ne se supprime plus. Pour
rectifier, faites un **avoir**.

## Pour le comptable

Les parts reçues sur une addition non soldée sont écrites au **compte 419800 « Avances sur
additions »** du FEC, puis soldées le jour où l'addition est soldée. L'archive de conformité
contient un fichier `avances.csv` avec ces parts.

---

## Captures à refaire / à faire

1. L'alerte de clôture (deux boutons, additions avec reste et déjà reçu).
2. Un ticket Z avec les lignes **reçu sur des additions ouvertes** et **reçu les jours précédents**, et le bloc **Additions ouvertes**.
3. L'écran de partage avec le bouton **Offrir le reste**.
