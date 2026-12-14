# CHANTIER 08 — Un rapport de clôture lisible

> Rédigé le 2026-12-13. Statut : 📋 **SPEC RÉDIGÉE, relue Fable** (2026-12-13, findings
> intégrés, voir §9). Validée par le mainteneur le 2026-12-13 (9 colonnes, encaissements
> dans le corps du rapport, ajout des indicateurs §2.12). **Codé le 2026-12-13**, non
> commité.
>
> Prérequis : chantier 05 (rapport unique, `comptabilite/rapport.py` +
> `comptabilite/presentation.py`), en production depuis le 2026-10-12.

## 0. La demande

Le rapport de clôture (fiche de l'admin, rapport X, PDF joint au mail, Excel, CSV,
écran Z de la caisse) est trop chargé pour un bénévole, et il répète des chiffres.
Le mainteneur demande :

1. retirer de l'en-tête « dont avoirs », « dont cartes vidées », « dont corrections »,
   « dont ventes gratuites » et « Nombre de ventes perpétuel », **dans la mesure des
   obligations légales** ;
2. retirer le cadre « Règlements », qui répète les moyens de paiement ; mettre le
   cashless dans le tableau « Par moyen de paiement » du chiffre d'affaires, **avec le
   nom de la monnaie** ; idem pour l'offert ;
3. dans le tiroir (« Caisse espèces ») : retirer la ligne « Corrections » ; **garder**
   « Espèces rendues » (ce sont des remboursements) ; **rendre visibles les recharges
   payées en espèces** ;
4. la réconciliation va dans une annexe **visible** (pas repliée) ;
5. « Offerts » : retirer la ligne « Quantité offerte » (un total de quantités tous
   articles confondus ne dit rien) ; expliquer la différence entre valeur catalogue et
   coût d'achat ;
6. « Détail des ventes » : remonté avant les annexes, **ouvert** ; présenté comme le
   tableau de LaBoutik V1 (par catégorie, sous-totaux, quantités vendues / offertes,
   achat unitaire, prix unitaire, coûts, TVA, chiffre d'affaires, marge) ;
7. la marge brute visible par article et en somme par catégorie, **en disant qu'elle
   est hors taxes** ;
8. retirer « Intégrité » et « Points » ;
9. une **aide à la lecture** repliable au-dessus de chaque section un peu compliquée.

Le mainteneur ajoute : « peut-être que ce que je veux supprimer a sa place dans une
partie annexe ». Cette spec le prend au mot : **rien n'est perdu**. Ce qui quitte le
corps du rapport va dans une annexe, sauf quand l'information existe déjà ailleurs
dans le rapport (§3).

## 1. Le cadre légal : ce qui doit rester

Sources (résumées dans `CHANTIER-05-diagnostic.md` §5) : article 286 I 3° bis du CGI,
BOI-TVA-DECLA-30-10-30, référentiel LNE v1.7.

- Une clôture porte le **total de la période** et le **total perpétuel** (cumul jamais
  remis à zéro), avec une **numérotation continue** des clôtures et un **chaînage**
  (`hmac_hash`, `previous_hmac`).
- Les corrections et les avoirs sont des opérations « plus » et « moins »
  (exigence 4). Ils sont tracés dans les ventes (`Vente`, `Reglement`,
  `CorrectionPaiement`), pas sur l'affichage du Z.
- **Aucune obligation** d'afficher sur le Z le nombre d'avoirs, de corrections, de
  cartes vidées, de ventes gratuites, ni le nombre de ventes perpétuel. Aucune
  obligation de ventiler par moyen ni par taux dans la clôture.

**Conséquences :**

- On garde dans l'en-tête : lieu, mentions légales, niveau, numéro de clôture, début,
  fin, plage des ventes, opérations numérotées, **total perpétuel**.
- Le champ `ClotureCaisse.nombre_ventes_perpetuel` reste en base et dans le JSON
  scellé. Seul son affichage change de place (annexe « Contrôle », §2.11).
- **Les clôtures déjà scellées ne changent pas.** L'HMAC porte sur le `rapport_json`
  stocké (`comptabilite/integrite.py`) ; il n'est jamais recalculé. Tout ce chantier
  agit sur l'affichage, plus quelques **clés ajoutées** au rapport des clôtures
  futures (§4). Aucune clé n'est retirée du JSON, aucun calcul existant n'est changé.

Réserve : ce résumé du référentiel date du chantier 05. Ni l'auteur ni la relecture
Fable ne l'ont revérifié sur les textes sources pour ce chantier.

## 2. Le nouvel ordre

Toutes les sections sont **ouvertes** (fin des `<details>` repliés), sauf les deux
sections du rapport X (habitus des cartes, opérateurs), qui restent repliées.

| # | Section | Changement |
|---|---|---|
| 1 | En-tête | allégé (§2.1) |
| 2 | Chiffre d'affaires | par moyen : cashless avec le nom de la monnaie ; offert hors somme (§2.2) |
| 2b | Indicateurs | nombre de paniers, panier moyen, panier médian, cartes NFC utilisées (§2.12) |
| 2c | Encaissements par moyen | ex-« Règlements », dans le corps du rapport (§2.8) |
| 3 | Caisse espèces | ventes / recharges / espèces rendues ; sans « Corrections » (§2.3) |
| 4 | Offerts | sans la quantité totale (§2.4) |
| 5 | Détail des ventes | ouvert, un tableau par catégorie, façon V1 (§2.5) |
| 6 | Marge brute (hors taxes) | ouverte, juste après le détail (§2.6) |
| A1 | Annexe — Réconciliation | ouverte (§2.7) |
| A3 | Annexe — Avoirs, recharges, écarts, corrections | ouverte, inchangée sauf une ligne (§2.9) |
| A4 | Annexe — Ventes en points ou en temps | seulement s'il y en a (§2.10) |
| A5 | Annexe — Contrôle | perpétuels, ventes gratuites, intégrité (§2.11) |
| X | Habitus des cartes, Opérateurs | rapport X seulement, inchangés, repliés |

La section « Règlements » et la section « Intégrité » disparaissent du corps du
rapport. La section « Points » devient l'annexe A4.

L'écran Z de la caisse (`laboutik/views.py` `_contexte_de_l_ecran_du_z`) lit les
sections par leur clé. Il garde : chiffre d'affaires, caisse espèces, phrase de
réconciliation. Le mini-tableau « Règlements » y est **remplacé par « Encaissements par moyen »** (clé
`encaissements`) : c'est à la fermeture que le gérant compare au ticket du terminal de
paiement (relecture Fable, I5).

### 2.1 En-tête

Lignes retirées : « dont avoirs », « dont cartes vidées », « dont corrections »,
« dont ventes gratuites », « Nombre de ventes perpétuel ».

Où retrouver l'information :

| Retiré | Où |
|---|---|
| nombre d'avoirs | A3, tableau « Avoirs », colonne Nombre |
| nombre de cartes vidées | A3, tableau « Recharges et cartes », ligne « Cartes vidées » |
| nombre de corrections | A3, tableau « Corrections de moyen de paiement » (une ligne par correction) |
| nombre de ventes gratuites | A5 « Contrôle » |
| nombre de ventes perpétuel | A5 « Contrôle » |

Une ligne est **ajoutée** à l'en-tête, seulement quand la chaîne des ventes a des
anomalies : « Intégrité : N anomalies, voir l'annexe Contrôle », en rouge. Sinon une
anomalie en dernière page du PDF passerait inaperçue.

### 2.2 Chiffre d'affaires — par moyen de paiement

**Le cashless avec le nom de la monnaie, sans nouveau calcul.** Le nom est déjà dans
le rapport stocké : `reglements.cashless.par_moyen[<code>].par_monnaie[<uuid>].nom`
(depuis le chantier 05 : les anciennes clôtures l'ont aussi).

Règle d'affichage, pour chaque moyen cashless de `chiffre_affaires.par_moyen` : le
libellé devient « <moyen> — <monnaie> » (ex. « Monnaie locale — TiBeer »). S'il y a
plusieurs monnaies sous ce moyen, leurs noms sont séparés par des virgules. **Le
montant ne change pas** et l'invariant « Σ par moyen = CA TTC » reste vérifié comme
aujourd'hui. Clé absente : libellé inchangé.

Le montant par monnaie n'est pas affiché ici : la ligne cashless du chiffre d'affaires
retire la part hors chiffre d'affaires (un écart de tirage de la tireuse, payé en
cashless), les règlements la comptent. Le détail par monnaie reste dans « Encaissements par moyen », tableau
« Cashless » (relecture Fable, M6).

Les tickets X/Z imprimés et l'écran « Ventes » de la caisse lisent
`chiffre_affaires.par_moyen` sans les règlements : ils n'affichent pas le nom de la
monnaie. Hors périmètre.

**L'offert, hors de la somme.** Sous les lignes des moyens, une dernière ligne
« Offert (non compté dans le chiffre d'affaires) », montant = `offerts.valeur_catalogue_en_centimes`
(le bouton OFFRIR, comme la section 4). Elle n'entre pas dans le calcul de l'alerte
« les lignes par moyen ne recomposent pas le chiffre d'affaires TTC ».

> Choix : la valeur du **bouton OFFRIR** (section 4), pas l'offert des règlements, qui
> additionne aussi les recharges cadeau (`reglements.hors_argent.offert_en_centimes`).
> La recharge cadeau n'est pas une vente offerte : elle est déjà en A3, « Cadeau émis ».

### 2.3 Caisse espèces (le tiroir)

| Ligne | Calcul (montants signés, l'argent qui sort est négatif) |
|---|---|
| Fond de caisse | inchangé |
| Ventes en espèces | espèces reçues + corrections − recharges en espèces |
| **Recharges en espèces** | recharges cashless payées en espèces au tiroir (§4.1) |
| Espèces rendues | inchangé : cartes vidées et avoirs rendus en espèces (≤ 0) |
| Sorties de caisse | inchangé |
| Solde théorique | inchangé |

- « Espèces rendues » ne veut **pas** dire la monnaie rendue sur un billet (elle n'est
  enregistrée nulle part : le règlement vaut le prix). Ce sont des remboursements.
  Le libellé reste « Espèces rendues » : le ticket imprimé n'a que 32 caractères par
  ligne, montant compris (`laboutik/printing/formatters.py`). La précision va dans
  l'aide (§5).
- La ligne « Corrections » disparaît : une correction de moyen de paiement corrige une
  vente, son net en espèces est compté dans « Ventes en espèces ». Le solde théorique
  ne change pas (même somme, rangée autrement).
- Ces lignes sont écrites par `lignes_du_tiroir` (`comptabilite/presentation.py`), la
  seule écriture du tiroir. Elle est aussi lue par le ticket X/Z imprimé
  (`laboutik/printing/formatters.py`), l'écran « Ventes » de la caisse et l'écran de
  sortie de caisse : **ils changent tous ensemble**, c'est voulu.
- Ancienne clôture sans la clé des recharges en espèces : une seule ligne « Ventes et
  recharges en espèces » = espèces reçues + corrections. Le solde reste exact et la
  signature de `lignes_du_tiroir(section_caisse_especes)` ne change pas (la sortie de
  caisse et l'écran « Ventes » n'ont pas l'annexe sous la main).
- « Ventes en espèces » du tiroir n'est pas la ligne « Espèces » du chiffre
  d'affaires : les avoirs sont dans « Espèces rendues », les ventes déclarées dans
  l'admin ne passent pas par le tiroir. L'aide le dit.
- Une correction d'une autre période peut rendre « Recharges en espèces » négative
  (docstring de `_recharges_par_moyen`). Rare, accepté.

### 2.4 Offerts

- Retirée : la ligne « Quantité offerte » (total tous articles).
- Gardés : « Valeur catalogue offerte », « Coût d'achat », et le tableau par produit
  (avec sa quantité, qui a un sens par produit).
- Aide (§5) : la différence entre valeur catalogue et coût d'achat.
- Le ticket imprimé garde sa ligne « Offerts : N art. »
  (`_lignes_des_offerts_du_rapport`) : le ticket est hors périmètre.

### 2.5 Détail des ventes, façon V1

**Un tableau par catégorie** (titre du tableau = nom de la catégorie), puis un petit
tableau « Total ». La dernière ligne de chaque tableau de catégorie est
« Sous-total ». Aucun changement de gabarit, d'Excel ni de CSV : ce sont des tableaux
comme les autres (relecture Fable, I8). Catégories triées par nom, produits par nom.

Neuf colonnes (relecture Fable, Q5) :

| Colonne | Calcul (par produit et par unité, comme aujourd'hui) |
|---|---|
| Article | nom du produit |
| Qté vendue | `quantite` − `quantite_offerte` |
| Qté offerte | `quantite_offerte` (nouvelle clé, §4.2) |
| Prix moyen TTC | (`total_ttc` + `offert`) ÷ `quantite` = total catalogue ÷ quantité |
| Achat unitaire | `cout_achat` ÷ `quantite_au_cout_connu` (nouvelle clé) |
| Coût d'achat | `cout_achat` (vendu + offert, existe) |
| Total HT | `total_ht` (existe) |
| Total TTC | `total_ttc` (existe) |
| Marge HT | Total HT − coût d'achat |

- **Pas de colonne Taux ni TVA** : la TVA par taux est déjà dans le chiffre
  d'affaires. Un taux par produit tromperait le comptable quand une part est payée en
  jetons (TVA ≠ taux × HT, `BaseBillet/services_vente.py`).
- **Pas de coût vendu / coût offert séparés** : le coût de l'offert est en section 4.
- **Prix moyen** : un produit peut avoir plusieurs tarifs (demi, pinte) ou un prix
  libre. Le prix affiché est une moyenne, et son nom le dit. Vente au poids ou au
  volume : prix au kg ou au litre. Les billets ont déjà leur tableau par tarif.
- **Division par zéro** : quantité nulle (vente et avoir complet dans la même
  période) ou aucun coût connu → « — ».
- **Coût inconnu** : un produit `au_cout_inconnu` (nouvelle clé, même règle que
  `section_marge_brute`) affiche « — » en achat unitaire et en marge. Un sous-total ou
  le total garde ses montants (HT, TTC, coûts connus) ; sa marge est « — » si un de
  ses produits est au coût inconnu. Si aucun coût d'achat n'existe dans tout le
  rapport, les colonnes Achat unitaire, Coût d'achat et Marge HT sont retirées.
  À savoir : billets et adhésions payants n'ont presque jamais de prix d'achat
  (`cout_achat` vide dès que `prix_achat` vaut 0) : leur marge sera « — », et donc
  celle du total aussi dès qu'il y en a. La marge globale reste en section 6, avec son
  alerte « marge incomplète ».
- **Sous-totaux** : Qté vendue et Qté offerte seulement si tous les produits ont la
  même unité, sinon « — » ; Prix moyen et Achat unitaire : « — ».
- **Anciennes clôtures** : Prix moyen calculable (TTC + offert, clés existantes).
  Qté vendue et Qté offerte séparées, Achat unitaire : « — » (Qté vendue = quantité
  totale, sous le titre « Quantité »). Marge = HT − coût, sans le « — » par produit
  (une ancienne clôture ne sait pas quel produit est au coût inconnu).
- Les tableaux « Billets » (par événement et tarif) et « Adhésions » restent, au-dessus
  des tableaux par catégorie.

### 2.6 Marge brute (hors taxes)

- Titre : « Marge brute (hors taxes) ».
- Contenu inchangé : CA HT, coût d'achat, marge brute, alerte « marge incomplète ».
- Placée juste après le détail, ouverte.
- Aide : la marge se calcule sur le **HT**. La TVA n'est pas une recette du lieu : elle
  est reversée à l'État. « Prix de vente TTC − prix d'achat » surestime la marge.
  « Hors taxes » n'est vrai que si le prix d'achat est saisi HT : `Product.prix_achat`
  ne dit ni HT ni TTC. L'aide le dit (pas de changement de modèle).
- À savoir : le total de cette section compte aussi le coût des articles vendus **en
  points** (D21, `_articles_servis`). Le détail des ventes ne compte que les ventes en
  euros. S'il y a des ventes en points, la somme des marges du détail diffère de ce
  total du coût de ces articles. L'aide le dit.

### 2.7 Annexe A1 — Réconciliation

Contenu inchangé (phrase + termes). Section ouverte, titre « Annexe — Réconciliation ».
La clé reste `reconciliation` : l'écran Z de la caisse continue d'afficher la phrase.

### 2.8 Encaissements par moyen (ex-« Règlements »), clé `encaissements`

Pourquoi ne pas tout supprimer : le tableau « Par moyen de paiement » du chiffre
d'affaires ne compte **que le chiffre d'affaires**. L'argent réellement encaissé par
carte bancaire comprend aussi les **recharges payées par carte**. C'est ce total-là
que le gérant compare au ticket du TPE, et le comptable au relevé de banque. Le
supprimer obligerait à additionner « CA carte bancaire » + « recharges carte
bancaire » (A3) à la main.

Contenu : deux tableaux du rapport stocké, inchangés : « Argent »
(`reglements.argent`) et « Cashless » par moyen et par monnaie
(`reglements.cashless`). L'offert est dans le chiffre d'affaires (§2.2), les points en
A4.

Périmètre (à dire dans l'aide) : natures VENTE, AVOIR, CORRECTION, **toutes origines**
(caisse, admin, en ligne) ; les cartes vidées n'y sont pas. « Espèces » n'est donc pas
le tiroir, et « Carte bancaire » compte aussi les ventes déclarées dans l'admin.

Aussi affichée sur l'écran Z de la caisse, à la place de « Règlements » (§2).

**Décision du mainteneur (2026-12-13)** : dans le corps du rapport, après les
indicateurs, comme le conseille la relecture Fable (le comptable fait son
rapprochement bancaire avec). Titre « Encaissements par moyen », sans « Annexe ».

### 2.9 Annexe A3 — Avoirs, recharges, écarts, corrections

Ouverte. Contenu inchangé (y compris « dont espèces rendues » sous « Cartes vidées » :
ce sont des remboursements, on les garde). Le tableau « Corrections de moyen de
paiement » reste : il dit qui a changé quel moyen, sur quelle vente. C'est une donnée
de contrôle utile au gérant et au comptable.

### 2.10 Annexe A4 — Ventes en points ou en temps

L'ancienne section « Points », renommée. **Affichée seulement s'il y a des ventes en
points** (aujourd'hui, elle affiche « Aucune vente en points ou en temps. »). Sans
elle, ces ventes ne seraient visibles nulle part : elles ne sont ni dans le chiffre
d'affaires ni dans le détail (ventes en euros seulement).

### 2.11 Annexe A5 — Contrôle

Une petite annexe, toujours affichée sur une J, H, M, A (le rapport X n'a ni
perpétuel ni intégrité) :

| Ligne | Source |
|---|---|
| Nombre de ventes perpétuel | `en_tete.nombre_de_ventes_perpetuel` |
| dont ventes gratuites (sur la période) | `en_tete.nombre_de_ventes_gratuites` |
| Intégrité de la chaîne des ventes | « OK », ou « N anomalies » en rouge |

S'il y a des anomalies, le tableau des anomalies (numéro de vente, raison) suit, en
rouge, comme aujourd'hui, et l'en-tête le signale (§2.1). Une H, M, A ne stocke pas
l'intégrité (chaque J l'a vérifiée) : la ligne est absente. Le rapport X n'a ni
perpétuel ni intégrité : il n'a pas A5, et n'affiche donc plus le nombre de ventes
gratuites. Accepté.

**Pourquoi ne pas supprimer l'intégrité** : une cassure de la chaîne des ventes est un
signal de fraude ou de bug grave. Si elle n'est plus affichée, personne ne la voit.
Quand tout va bien, elle ne prend qu'une ligne, en fin de rapport.

### 2.12 Indicateurs (ajout du mainteneur, 2026-12-13)

Nouvelle section `indicateurs` du rapport (`RapportDesVentes.section_indicateurs`),
stockée dans les J, H, M, A et calculée au rapport X :

| Ligne | Définition |
|---|---|
| Nombre de paniers | ventes de nature VENTE dont le chiffre d'affaires TTC est > 0 |
| Panier moyen | Σ des paniers ÷ nombre, centimes arrondis demi-haut |
| Panier médian | le panier du milieu (pair : moyenne des deux du milieu) |
| Cartes NFC utilisées | cartes des ventes VENTE en euros (`Vente.carte` et `Reglement.carte` cashless), une fois chacune — même règle que l'habitus des cartes (`_cartes_nfc_des_ventes`, partagée) |

Un panier ne compte que le chiffre d'affaires : une recharge n'en fait pas partie, et
une vente à 0 € (recharge seule, offert, billet gratuit) n'est pas un panier.
L'habitus des cartes du rapport X avait déjà un « Panier moyen », par carte : il est
renommé « Dépense moyenne par carte » pour ne pas confondre. Une ancienne clôture n'a
pas cette section : elle n'est pas affichée.

## 3. Récapitulatif : rien n'est perdu

| Élément retiré du corps | Devient |
|---|---|
| 4 lignes « dont … » de l'en-tête | A3 (avoirs, cartes vidées, corrections), A5 (gratuites) |
| Nombre de ventes perpétuel | A5 |
| Section « Règlements », bloc argent | « Encaissements par moyen » (et écran Z) |
| Section « Règlements », bloc cashless | « Encaissements par moyen » ; le nom de la monnaie aussi dans le CA par moyen (§2.2) |
| Section « Règlements », offert | §2.2 (ligne « Offert », bouton OFFRIR) ; la recharge cadeau reste en A3 « Cadeau émis » |
| Section « Règlements », points par monnaie | A4 |
| Ligne « Corrections » du tiroir | comptée dans « Ventes en espèces » ; le détail des corrections reste en A3 |
| « Quantité offerte » (total) | retirée (le détail par produit reste en section 4 et 5) |
| Section « Points » | A4, seulement s'il y en a |
| Section « Intégrité » | A5 |

## 4. Les changements du calcul (`comptabilite/rapport.py`)

Seulement des **clés ajoutées**, pour les clôtures futures. Aucune clé retirée, aucune
valeur existante modifiée : les tests qui vérifient les montants actuels restent
valables.

### 4.1 `section_caisse_especes` : les recharges en espèces

Nouvelle clé `recharges_en_especes_en_centimes` =
`self._recharges_par_moyen(self._articles_de_recharge_encaissees())`, lue à la clé
`PaymentMethod.CASH`, 0 si absente. Aucun nouveau calcul : c'est le montant de
l'annexe, recopié dans la section du tiroir pour que `lignes_du_tiroir` le lise sans
changer de signature.

Pas de filtre « point de vente » : aucun chemin n'écrit une recharge payée en espèces
hors d'un point de vente (relecture Fable, Q1 : API v2 `wallet-refill` = offerte,
règlement FREE ; webhook V1 = adhésion ; admin = billets et adhésions ; en ligne =
Stripe). Seule exception : la reprise d'historique (`BaseBillet/reprise_des_ventes_ecriture.py`),
dont les ventes n'ont pas de point de vente, déjà scellée dans la J de reprise.
**Le chantier BASCULE_V2 devra y penser** s'il reprend des recharges en espèces.

### 4.2 `_detail_des_ventes_par_produit` : les colonnes V1

Dans la **même requête** (`.annotate`), des sommes filtrées en plus :

- `quantite_offerte` : `Sum("qty", filter=Q(source_offert=OFFRIR))`. Une ligne
  offerte l'est toujours en totalité (`offert_en_totalite`, `laboutik/views.py`) ;
  `JETONS` n'est écrit nulle part (les jetons passent par `part_en_jetons`) ;
- `quantite_au_cout_connu` : `Sum("qty", filter=Q(cout_achat__isnull=False))` ;
- `au_cout_inconnu` : vrai s'il existe une ligne vendue (`vente__nature=VENTE`,
  `qty > 0`) au `cout_achat` vide et `total_catalogue` ≠ 0 (même règle que
  `section_marge_brute`).

Pas de clé pour la TVA ni le total catalogue : les contraintes de `LigneArticle`
(`total_ttc = total_ht + total_tva`, `total_ttc = total_catalogue − part_offerte`) les
déduisent des clés existantes. Qté vendue, prix moyen, achat unitaire et marge sont
calculés à l'affichage.

## 5. L'aide à la lecture

Chaque section peut porter une **aide** : quelques phrases courtes (FALC) qui
expliquent les mots du métier.

- Forme : une nouvelle clé `aide` dans le dictionnaire de section
  (`presentation.py` `_section`), une liste de paragraphes, vide par défaut.
- **Admin (fiche de clôture et rapport X)** : un `<details>` « Comment lire cette
  section ? », replié, **au-dessus** du contenu de la section
  (`_sections_rapport.html` / `_contenu_section_rapport.html`). `data-testid`
  `comptabilite-aide-<section>`.
- **PDF (et donc mail)** : un PDF ne se déplie pas. Les aides sont regroupées dans une
  dernière page « Comment lire ce rapport », une entrée par section. Le corps du
  rapport reste compact.
- **Excel, CSV, écran Z de la caisse, tickets** : pas d'aide.

Les textes (msgid en français, à traduire) :

| Section | Aide |
|---|---|
| Chiffre d'affaires | Le chiffre d'affaires compte les ventes, avoirs déduits. Il ne compte pas les recharges de cartes cashless : une recharge est de l'argent gardé pour le client, pas une vente. Une bière payée avec une carte rechargée compte dans le chiffre d'affaires, sous la monnaie de la carte. L'offert vaut 0 € de chiffre d'affaires ; sa valeur est donnée à part. |
| Caisse espèces | Ce que le tiroir devrait contenir. Fond de caisse + ventes en espèces + recharges en espèces − espèces rendues − sorties de caisse = solde théorique. Les espèces rendues sont des remboursements (cartes vidées, avoirs) ; la monnaie rendue sur un billet n'apparaît pas, car la caisse enregistre le prix payé. Seules les ventes faites à la caisse passent par le tiroir. Comptez le tiroir et comparez au solde théorique. |
| Offerts | La valeur catalogue est le prix de vente des articles offerts : ce qu'on aurait encaissé. Le coût d'achat est ce que le lieu a payé ces articles : la vraie perte. Exemple : 10 bières vendues 5 € et achetées 1,20 € donnent 50 € de valeur catalogue et 12 € de coût d'achat. |
| Détail des ventes | Le prix moyen et l'achat unitaire sont des moyennes : un article peut avoir plusieurs tarifs (demi, pinte) ou un prix libre. Le coût d'achat compte les articles vendus et offerts. La marge HT est le total HT moins le coût d'achat. « — » veut dire qu'un prix d'achat manque : la marge ne peut pas être calculée. |
| Marge brute (hors taxes) | La marge se calcule sans la TVA, car la TVA est reversée à l'État. Elle compte le coût des articles offerts et des articles vendus en points. Pour qu'elle soit juste, renseignez le prix d'achat de chaque produit : hors taxes si le lieu récupère la TVA, TTC sinon. |
| Annexe — Réconciliation | Vérifie que l'argent reçu correspond aux ventes, aux recharges et aux remboursements. Une phrase fausse signale un problème à regarder. |
| Encaissements par moyen | Tout l'argent encaissé par moyen, recharges comprises, pour toutes les origines (caisse, admin, en ligne). Le total « Carte bancaire » se compare au ticket de fin de journée du terminal de paiement (les ventes déclarées dans l'admin y sont aussi). Pour les espèces, voir « Caisse espèces » : les cartes vidées ne sont pas ici. |
| Annexe — Avoirs, recharges, écarts, corrections | Un avoir rembourse une vente. Un écart d'encaissement est une différence entre ce qui a été servi et ce qui a été payé (une tireuse, un paiement en ligne). Une correction change le moyen de paiement d'une vente déjà faite. |
| Annexe — Contrôle | Le nombre de ventes perpétuel ne revient jamais à zéro. L'intégrité vérifie qu'aucune vente n'a été modifiée ou supprimée après coup. |

## 6. Fichiers touchés

| Fichier | Changement |
|---|---|
| `comptabilite/rapport.py` | clés ajoutées (§4.1, §4.2) |
| `comptabilite/presentation.py` | ordre, sections, en-tête, tiroir, CA par moyen, détail groupé, annexes, `aide`, plus de `repliee=True` hors rapport X |
| `comptabilite/templates/comptabilite/admin/_sections_rapport.html`, `_contenu_section_rapport.html` | le `<details>` d'aide |
| `comptabilite/templates/comptabilite/pdf/rapport_comptable.html` | page « Comment lire ce rapport » (déjà en A4 paysage) |
| `laboutik/views.py` | `_contexte_de_l_ecran_du_z` lit `encaissements` au lieu de `reglements` ; docstrings |
| `laboutik/templates/laboutik/partial/hx_cloture_rapport.html` | le mini-tableau « Règlements » devient « Encaissements par moyen » |
| tests (~14 fichiers) | `test_comptabilite_admin`, `test_comptabilite_exports`, `test_rapport_unique`, `test_rapport_temps_reel`, `test_cloture_unique`, `test_cloture_enrichie`, `test_cloture_caisse`, `test_vente_en_points`, `test_rapports_cheque`, `test_caisse_vider_carte_deux_fedow`, `test_demo_data_ventes`, `test_caisse_une_ligne_par_article`, `test_recap_en_cours_coherence_admin`, `test_tireuse_et_qr_une_ligne` ; `tests/e2e/conftest.py` lit `especes_recues_en_centimes` (clé gardée) |
| `CHANGELOG/2026-12-13-rapport-cloture-lisible.md` | nouveau |

Pas de migration. Nouvelles chaînes traduisibles : workflow i18n à lancer par le
mainteneur.

## 7. Tests à écrire

- en-tête sans les 5 lignes ; total perpétuel présent ;
- CA par moyen : libellé « moyen — monnaie(s) » ; ligne « Offert » hors de l'alerte
  d'invariant ;
- tiroir : recharge en espèces visible ; ventes + recharges + rendues − sorties + fond
  = solde ; ancienne clôture (JSON sans la nouvelle clé) → « Ventes et recharges en
  espèces », solde inchangé ;
- détail : un tableau par catégorie, sous-total = somme des produits ; marge « — »
  avec un coût inconnu, et sur le sous-total ; quantité nulle → « — » ; colonnes de
  coût retirées sans aucun coût ; ancienne clôture → prix moyen calculé, achat
  unitaire « — » ;
- A4 absente sans vente en points ; A5 en rouge avec une anomalie, et la ligne
  d'alerte dans l'en-tête ;
- aide présente dans l'admin, page d'aide dans le PDF ;
- écran Z de la caisse : « Encaissements par moyen » à la place de « Règlements » ;
- ticket X/Z : lignes du tiroir nouvelles.
- Vérification par mutation (mémoire du projet) : chaque test vu échouer une fois.

## 8. Questions de la relecture : réponses

1. Recharge en espèces hors point de vente : **non** (§4.1).
2. A2 : **utile**, seul endroit où « Carte bancaire » compte les recharges. Placée dans le corps du rapport (décision du mainteneur) et
   affichée sur l'écran Z (§2.8).
3. « Par catégorie » du chiffre d'affaires : redondant pour le gérant, pas pour le
   comptable, qui lit la première page. **Gardé.**
4. Prix moyen : honnête s'il s'appelle « Prix moyen TTC ». Une ligne par tarif
   changerait la clé de `ventes_par_produit` : hors périmètre.
5. Douze colonnes : trop. **Neuf** (§2.5).

## 9. Relecture Fable (2026-12-13) : ce qui a été pris

| Finding | Décision |
|---|---|
| I1 calcul « tiroir seulement » inutile | pris : §4.1 relit `_recharges_par_moyen` |
| I2 repli ancienne clôture change la signature de `lignes_du_tiroir` | pris : ligne « Ventes et recharges en espèces » |
| I3 marge « — » presque partout | pris : « — » par produit, colonnes retirées sans aucun coût |
| I4 clés TVA et total catalogue redondantes | pris : retirées de §4.2 |
| I5 écran Z perd le rapprochement TPE | pris : A2 sur l'écran Z |
| I6 aide A2 trop large | pris : périmètre dit dans l'aide |
| I7 « hors taxes » dépend de la saisie du prix d'achat | pris : phrase dans l'aide |
| I8 tableau groupé sans mise en forme | pris : un tableau par catégorie |
| M1 libellé trop long pour le ticket | pris |
| M2 division par zéro | pris |
| M3 colonne Taux trompeuse | pris : ni Taux ni TVA |
| M4 tiroir ≠ « Espèces » du CA | pris : aide |
| M5, M7, M9 tickets / écran Ventes / rapport X | écrits, hors périmètre |
| M6 sous-lignes « dont monnaie » | pris : noms dans le libellé, montants en A2 |
| M8 alerte d'intégrité en fin de PDF | pris : ligne dans l'en-tête |
| M10, M11, M12 renvoi, tests oubliés, A4 paysage | corrigés |
| A2 dans le corps du rapport | validé : dans le corps |
| Neuf colonnes au lieu des douze de la V1 | validé |
