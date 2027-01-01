# CHANTIER 09 — Le commentaire d'une vente

> Spec écrite, relue et validée par le mainteneur le 2027-01-01.
> Plan : [PLAN-09](./PLAN-09-commentaire-de-vente.md).
> Dépend du [CHANTIER 08](./CHANTIER-08-bon-de-preparation-en-vente-directe.md).

## Le besoin

La cuisine doit savoir à qui va la commande : un prénom, un numéro de bipper. En restaurant, le
même champ porte une consigne (« sans oignons »). Le commentaire reste sur la vente : il aide à
retrouver ce qui s'est passé en cas de souci.

## Décisions du mainteneur

| Sujet | Décision |
|---|---|
| Nom | « Commentaire ». Pas « Note » : en restauration, c'est la note à payer ou la note de frais. |
| Nombre de champs | Un seul, facultatif. |
| Où le saisir ? | Un bouton dans le panier, avant VALIDER, en vente directe et en restaurant. |
| Deuxième chance | Le même bouton sur l'écran de choix du paiement. |
| Écran de fin | Le commentaire est affiché, **même vide**, pour rappeler un oubli. |
| Où le garder ? | Sur **la vente**, pour toutes les ventes, pas seulement celles en pause. |
| Vente en pause | Le commentaire est gardé, et revient dans le panier à la reprise. |
| Quand montrer le bouton ? | Toujours, sur tous les points de vente, avec ou sans imprimante. |

## Hors périmètre

- Modifier le commentaire après l'encaissement : une vente réglée ne se modifie plus.
- Un commentaire différent pour chaque article.
- Une liste de bippers, ou le suivi des bippers rendus.
- Chercher une vente par son commentaire.

## Approches étudiées

**Où saisir :**

1. **Un bouton dans le panier (choisie).** Un seul emplacement pour les deux modes, et le bon part
   dès le paiement.
2. Un champ sur « Paiement réussi ». Écartée : le bon devrait attendre ce champ, et le restaurant
   envoie ses commandes sans paiement.

**Où garder :**

1. Sur l'envoi seul. Écartée : une vente en pause, ou sans article à préparer, n'a pas d'envoi. Son
   commentaire serait perdu.
2. Sur la vente seule. Écartée : une table envoie plusieurs commandes. Le bon des desserts
   porterait le « sans oignons » du plat.
3. **Sur la vente, et sur chaque envoi (choisie).** La vente garde tout. L'envoi garde le texte de
   son bon, pour l'imprimer et le réimprimer à l'identique.

## Conception

### 1. Modèles

- `Vente.commentaire` (migration `BaseBillet.0268`) : texte, vide par défaut. Comme `Vente.raison`, le commentaire
  n'entre ni dans l'empreinte ni dans l'archive : ce n'est pas de l'argent.
- `EnvoiEnPreparation.commentaire` (migration `laboutik.0016`) : 60 caractères au plus, vide par défaut.

### 2. Qui écrit quoi

| Moment | `Vente.commentaire` | `EnvoiEnPreparation.commentaire` |
|---|---|---|
| Paiement direct | posé à l'ouverture de la vente | même texte |
| Paiement direct sans article à préparer | posé à l'ouverture de la vente | pas d'envoi |
| 1ʳᵉ part d'une addition au comptoir | posé à l'ouverture de la vente | même texte |
| Mise en pause | posé à l'ouverture de la vente | pas d'envoi |
| Envoi de table | le texte est **ajouté**, une ligne par envoi | le texte de cet envoi |
| Paiement d'une table en une fois | un commentaire encore dans le panier est **ajouté** | pas de nouvel envoi |
| Partage de l'addition d'une table | un commentaire encore dans le panier est **ajouté**, à la 1ʳᵉ part seulement | pas de nouvel envoi |

- `ouvrir_vente` (`BaseBillet/services_vente.py`) reçoit un paramètre `commentaire`, vide par défaut. Le
  garde-fou des ventes réglées impose ce moment : après l'encaissement, `save()` refuse.
- Ses appelants du panier le passent tous : `_ouvrir_la_vente_de_caisse`, `_payer_par_nfc` (vente et
  recharge cadeau seule), `_rembourser_consigne_par_nfc`, les deux blocs de
  `_executer_paiement_complementaire`, `ouvrir_l_addition_du_panier`, `ouvrir_la_vente_en_pause`.
- Table : `ouvrir_l_addition_de_la_table` ajoute la ligne, sous le verrou de la table qu'elle prend
  déjà. Deux terminaux qui envoient en même temps ne s'effacent pas leurs commentaires.
  `reprendre_la_vente_de_l_addition` fait de même au paiement, avant l'encaissement.
- `lancer_l_envoi_en_preparation` (chantier 08) pose le commentaire de l'envoi.
- Une seule fonction lit le commentaire du POST : `.strip()[:60]`. Le champ a `maxlength="60"`. Un texte trop
  long est coupé, jamais refusé : un commentaire ne doit pas bloquer un paiement.

### 3. La saisie

```
Panier
┌──────────────────────────────┐
│ Ticket             3 articles│
│ 1 x Burger            9,00 € │
│ 2 x Frites            5,00 € │
│ Commentaire : aucun       ✎  │
│ [        VALIDER 14,00 €    ]│
└──────────────────────────────┘

Choix du paiement
          14,00 €
   Commentaire : bipper 7    ✎
   [ESPÈCE]  [CB]  [CARTE TIBILLET]
```

- Un appui ouvre une petite fenêtre : un champ texte, « Effacer », « Valider ». Clavier de la
  tablette.
- La valeur vit dans un champ caché `commentaire` de `#addition-form` (`cotton/addition.html`). Ouvrir,
  modifier ou effacer ne fait **aucune requête**.
- Les deux boutons lisent et écrivent ce même champ. Un seul composant, inclus deux fois.
- L'écran de choix du paiement est rendu par **deux** vues : `moyens_paiement` et l'écran « client
  identifié », après une carte scannée. Les deux passent le commentaire reçu.
  Sinon le caissier lirait « aucun » alors qu'un commentaire est saisi.
- `#complement-form` inclut déjà `#addition-form` : le commentaire suit le paiement complémentaire.
- Le formulaire de partage (`partial/hx_partage_addition.html`) n'inclut que les champs `repid-*` :
  ajouter `#addition-form input[name='commentaire']` à son `hx-include`, au comptoir comme pour une table.
  Le serveur ne le lit qu'à la 1ʳᵉ part : sinon chaque part l'ajouterait de nouveau.

**Vider le champ.** `additionReset()` ne supprime que les champs `repid-*`, `custom-*` et `weight-*`,
puis vide une liste écrite à la main. Le commentaire doit y être ajouté, sinon le client suivant reçoit le
bipper du précédent. Cette fonction sert déjà à la fin d'une vente, après un envoi de table, après
la 1ʳᵉ part d'un partage et après une mise en pause. Un paiement refusé garde le commentaire.

### 4. Mise en pause et reprise

- La mise en pause écrit le commentaire sur la vente en pause.
- L'encadré « ventes en attente » l'affiche à côté de l'heure : « Sophie » se retrouve mieux que
  « 12:34 ».
- La reprise lit le commentaire, puis efface la vente en pause, comme aujourd'hui pour les articles.
  `reprendre_la_vente_en_pause` rend le commentaire avec les lignes. Le gabarit
  `partial/_reprendre_la_vente.html` le porte en `data-commentaire`. `additionReprendreLaVente()` le remet
  dans le panier.
- Le paiement crée ensuite la vente définitive, avec son commentaire.

### 5. Quand montrer le bouton

Toujours : dans le panier et sur l'écran de choix du paiement, tables comprises. Pour une table au
moment de payer, les bons sont déjà partis : le texte est gardé sur la vente, il ne va pas en cuisine.

### 6. L'affichage

- **Bon et double du terminal** : « Commentaire : bipper 7 » sous le numéro de commande, en gros. C'est le
  commentaire de l'envoi. Rien s'il est vide. Nouvelle clé `commentaire` dans `header`, écrite par
  `printing/escpos_builder.py` et `printing/sunmi_inner.py`.
- **Écran de fin** : « Commentaire : bipper 7 », ou « Commentaire : aucun ». C'est le commentaire de la vente, relu en
  base. Toujours affiché, même quand rien ne part en préparation.
- **Détail d'une vente**, caisse et admin : le commentaire, avec ses retours à la ligne pour une table.

### 7. Données personnelles

Un prénom est une donnée personnelle. Le commentaire n'apparaît ni sur le ticket de caisse, ni dans les
exports, ni dans les journaux. Il est hors empreinte : on peut l'effacer plus tard en base sans
casser la chaîne des ventes.

## Tests

1. Commentaire saisi, vente payée : sur la vente et sur le bon, pour chaque parcours de paiement.
2. Commentaire sur une vente sans article à préparer : gardé sur la vente, aucun envoi.
3. Commentaire vide : le bon sort sans la ligne, l'écran de fin dit « aucun ».
4. Commentaire trop long : coupé, paiement accepté.
5. Deux envois de table, deux commentaires : chaque bon porte le sien, même réimprimé ; la vente porte
   les deux.
6. Pause puis reprise : le commentaire est dans l'encadré, puis dans le panier, puis sur la vente payée.
7. Le commentaire ne change pas l'empreinte de la vente.
8. Table payée avec un commentaire encore dans le panier : il est sur la vente.
9. Table partagée en trois parts : le commentaire est sur la vente une seule fois.
10. Point de vente sans imprimante de préparation : le bouton est là, le commentaire est gardé.
11. E2E : saisir dans le panier, changer au choix du paiement, payer, lire sur l'écran de fin. Puis
    une 2ᵉ vente : le commentaire est vide.
12. E2E : paiement refusé, le commentaire est toujours là.
13. E2E : carte scannée pour identifier le client, le commentaire reste affiché.
14. E2E : addition partagée au comptoir, le commentaire est sur le bon de la 1ʳᵉ part. Un test pytest ne
    verrait pas un champ oublié dans le formulaire.

## Documentation

Page `prendre-des-commandes`, plus un fichier `CHANGELOG/` avec capture.
