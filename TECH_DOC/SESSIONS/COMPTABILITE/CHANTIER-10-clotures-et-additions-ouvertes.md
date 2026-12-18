# CHANTIER 10 — Clôtures et additions ouvertes : l'argent reçu va dans le Z du jour

> Rédigé le 2026-12-16. Statut : ✅ **CODÉ 2026-12-17, non commité** (voir `CHANGELOG/2026-12-17-clotures-additions-ouvertes.md`).
> Historique de la spec : 📋 **SPEC RÉDIGÉE, relue Fable** (2026-12-16, corrections
> intégrées, §11) ; questions Q1-Q5 tranchées par le mainteneur le 2026-12-16 (§10) ;
> 2ᵉ relecture Fable intégrée (§11) ; C1 tranchée (option A). **Prête pour le plan.**
> Orientation validée par le mainteneur le 2026-12-16 (§3).
>
> Prérequis : chantier 05 (Vente / Règlement / clôture unique, en production depuis le
> 2026-10-12) et PR #544 (mode table, ventes en pause, addition partagée, fusionnée le
> 2026-12-16 : commits `580144843` et `e924ba459`).

## 0. La demande

« On doit pouvoir clôturer automatiquement le soir sans fermer la facture non payée. »

Le mode table (PR #544) laisse une addition ouverte sur plusieurs services : une table
commande, une partie des convives paie sa part (addition partagée), le reste paie plus
tard, ou le lendemain. Le mainteneur veut :

1. que la clôture du soir (automatique ou demandée) passe **sans fermer** une addition
   non soldée ;
2. que l'argent déjà reçu sur cette addition soit **dans le Z du jour où il est reçu** :
   le tiroir du soir doit être juste ;
3. que le bouton de clôture ne soit plus bloqué par un partage en cours.

## 1. Ce que fait le code aujourd'hui

| Sujet | Code | Comportement |
|---|---|---|
| Ce que lit le rapport | `comptabilite/rapport.py` `RapportDesVentes._ventes_reglees` (l.452), `_reglements_des_ventes_en_euros` (l.480) | Uniquement les ventes `REGLEE` dont `datetime_encaissement` est dans [debut, fin[, leurs articles, **leurs** règlements. Aucune section ne lit `Reglement.datetime`. |
| Clôture automatique (filet J) | `comptabilite/tasks.py` `_creer_la_cloture_journaliere(seuil_du_filet=…)` (l.428), cron horaire | Ne ferme rien, ne bloque rien (décision D29, chantier 05). Pas de J si aucune vente réglée dans la période (l.507-509). |
| Bouton de clôture | `laboutik/views.py` `CaisseViewSet.cloturer` (l.4759) | Refus 400 pendant un partage (`une_addition_est_en_cours_de_partage`), même avec `forcer=1`. Sinon : alerte `hx_cloture_tables_ouvertes.html` s'il reste des additions ou des pauses ; `forcer=1` → J puis `_terminer_le_service` (abandon des additions **sans part payée**, stock en perte, suppression des pauses). |
| Tiroir espèces | `rapport.py` `section_caisse_especes` (l.1419) | Solde théorique = fond + espèces reçues/rendues des ventes réglées de la période + corrections − sorties. |
| Garde des règlements | `BaseBillet/models_vente.py` `Reglement.save` (l.391) | Refuse une modification **seulement si la vente est REGLEE**. Aucune garde sur `delete()`. |
| Date d'un règlement | `Reglement.datetime` (`auto_now_add`, l.376) | Existe, posée à l'écriture du règlement. Lue seulement par l'archivage (colonne), jamais pour rattacher à une période. |
| Test qui fige l'actuel | `tests/pytest/test_rapport_unique.py::test_vente_en_attente_hors_rapport` (l.1353) | Une vente EN_ATTENTE avec un règlement CASH de 500 : ni CA, ni argent. |

**Conséquence aujourd'hui.** 20 € payés en espèces à 22 h sur une addition ouverte ne sont
dans aucun Z ce soir-là (solde théorique du tiroir faux de 20 €), puis tombent en entier
dans le Z du jour où l'addition est soldée.

## 2. Ce que font les autres, et le cadre légal

Recherche du 2026-12-16 (sources dans le rapport de session ; résumé) :

| Caisse | Additions ouvertes au soir | Paiement partiel |
|---|---|---|
| Odoo PdV (code 16-18) | Fermeture **bloquée** (« Pay or cancel ») ; fermeture toujours manuelle | Sous-commande par convive, payée en entier |
| Dolibarr TakePOS (code) | Facture brouillon, ne bloque pas | Paiement daté du jour reçu (`datep`), compté ce jour-là |
| Toast | Restent ouvertes indéfiniment (défaut) | Parts payées gardées, jamais écrasées |
| Square restaurants | Exclues du rapport du jour, ne bloquent pas | — |
| Lightspeed K | **Reportées** au jour suivant (« carried forward / over ») | Comptées le jour reçu |

**Certain** (BOFiP BOI-TVA-DECLA-30-10-30 §170-180 ; référentiel LNE/BYCYB rév. 1.8) :
clôture journalière obligatoire, **automatique permise** ; totaux (grand total, total
perpétuel) sur le **chiffre d'affaires** ; une période clôturée ne se modifie plus
(exigence 6) ; chaque règlement garde sa date (exigence 3) ; justificatif provisoire puis
justificatifs après paiement dont la somme = le provisoire (exigence 9).
**Aucun texte n'impose de solder les additions au Z.**
**Incertain** : la consommation sur place est une prestation de services, TVA exigible à
l'encaissement (CGI art. 269-2-c). Le mainteneur a tranché : TVA au jour du solde (D9, §10).

## 3. Décisions (validées par le mainteneur le 2026-12-16)

- **D1 — Aucune clôture ne ferme une addition d'elle-même.** Une addition non soldée
  passe au jour suivant. La clôture automatique garde le comportement D29.
- **D2 — L'argent reçu va dans le Z du jour où il est reçu.** Les sections d'argent
  (règlements, tiroir espèces, rapprochement, `total_argent_recu`) comptent les
  règlements par leur date de réception (§4), y compris les parts payées sur une
  addition encore ouverte.
- **D3 — Le chiffre d'affaires et la TVA restent au jour où l'addition est soldée.**
  `total_general`, total perpétuel, ventilation par taux / catégorie / origine : inchangés
  (ventes REGLEE par `datetime_encaissement`). Un Z clôturé ne bouge jamais.
- **D4 — Deux lignes de rapprochement sur le Z** : « reçu sur des additions encore
  ouvertes » et « reçu les jours précédents sur des additions soldées aujourd'hui ».
- **D5 — Le Z liste les additions ouvertes à sa fin** : nombre, total, déjà reçu (J et
  rapport X ; pas H/M/A).
- **D6 — Une part payée devient intouchable dès qu'un Z couvre sa date** (exigence 6) :
  ni modification, ni suppression.
- **D7 — Le bouton de clôture ne refuse plus pendant un partage.** L'alerte des ventes
  non terminées propose deux choix : « **Clôturer en gardant les additions ouvertes** »
  (nouveau, mis en avant) et « **Clôturer et abandonner** » (comportement actuel). Une
  addition qui a une part payée n'est jamais abandonnée (déjà le cas).
- **D8 — « Offrir le reste »** (Q1) : en mode gérant, une addition qui a déjà une part
  payée peut être soldée en offrant ce qui reste dû (§5.10). C'est la sortie d'une
  addition à part payée jamais soldée.
- **D10 — Article offert en partie** (C1) : il porte la mention « offert » (`source_offert`) ;
  la section des offerts du Z précise « dont offert en partie » (quantité = l'article entier,
  valeur offerte juste).
- **D9 — La TVA reste au jour du solde** (Q5, tranché par le mainteneur) : confirme D3.
  Conséquence à dire au comptable et dans la doc : une part reçue le 31 et soldée le
  1ᵉʳ déclare sa TVA le mois du solde.

## 4. La règle de rattachement d'un règlement à une période

### 4.1 Le marqueur : le Z qui a compté la part comme avance

Un règlement reçu sur une addition encore ouverte est **marqué** par la J qui le compte
comme avance : nouveau champ `Reglement.cloture_de_l_avance` (FK nullable vers
`comptabilite.ClotureCaisse`, PROTECT, hors empreinte de la vente). Il est posé par
`_enregistrer_la_cloture`, sous le verrou des clôtures, pour exactement les règlements
listés dans la section « reçu sur des additions ouvertes » de cette J.

**Pourquoi un marqueur et pas une comparaison de dates (relecture E1).** `Reglement.datetime`
est posé à l'écriture (`auto_now_add`), hors du verrou des ventes ; la J est calculée hors
verrou (`comptabilite/tasks.py:512-514`). Une règle « par date » peut perdre un règlement
écrit avant la fin `f` d'une J mais commité après son calcul : absent de la J (invisible),
puis soustrait dans la J suivante (daté avant son début). Avec le marqueur, on ne soustrait
plus jamais que ce qui a **réellement** été ajouté avant. Un règlement non vu par une J est
simplement compté dans la suivante. Écarté : prendre le verrou du lieu dans
`ajouter_reglement` (service central, ~40 appelants, risque d'appel réseau sous verrou).

### 4.2 La formule (J)

Pour une J [d, f[ :

```
argent(J) = R1 + R2 − R3

R1 = règlements des ventes REGLEE dont datetime_encaissement ∈ [d, f[      (l'actuel)
R2 = règlements d'ARGENT (même exclusion que `_reglements_d_argent` : ni cashless, ni FREE,
     ni NM, `rapport.py:122-134` et 725-738), NON MARQUÉS, d'une vente en euros d'une
     addition (§4.3), datés avant f
     (Reglement.datetime < f), dont la vente n'est pas encaissée avant f
     (datetime_encaissement nul ou ≥ f)                  → « reçu sur additions ouvertes »
     → ils reçoivent le marqueur de cette J à son enregistrement.
R3 = règlements des ventes de R1 qui portent un marqueur (cloture_de_l_avance non nul ;
     un marqueur n'est posé que sur de l'argent, donc R3 n'est que de l'argent)
                                                         → « reçu les jours précédents »
```

- **Chaque règlement est compté exactement une fois.** Marqué = déjà compté dans une J
  passée, donc retiré au solde. Non marqué = jamais compté, donc compté au solde (R1) ou
  dans la prochaine J tant que l'addition reste ouverte (R2).
- **R2 n'a pas de borne basse** : un règlement reçu avant la première J du lieu, ou
  avant le déploiement, ou commité trop tard pour une J, est pris par la J suivante
  (relecture E5, E13). Plus de cas particulier pour la première J.
- **Comptoir** : règlement et encaissement dans la même transaction. Presque toujours
  R2 = R3 = 0. Seul cas : la fin `f` d'une J tombe entre l'écriture du règlement et
  l'encaissement, et le calcul de la J voit le commit. Le règlement est alors en R2 (et
  marqué) dans cette J, puis en R3 dans la J de l'encaissement : compté une fois. Si le
  calcul ne voit pas le commit, il est simplement en R1 de la J suivante.
- **R2 est lu une seule fois par rapport** (relecture 2, I1) : la liste des uuid de R2 est
  figée à la première lecture dans l'instance de `RapportDesVentes`. Toutes les sections
  et le détail partent de cette liste. Sinon un règlement commité entre deux requêtes
  serait dans le détail (donc marqué) sans être dans les totaux.
- **Le détail de R2 est écrit dans le Z** (uuid du règlement, vente, moyen, montant, date) :
  l'empreinte de la clôture le scelle (relecture E10). C'est aussi ce qui permet de
  reconstruire le marqueur en cas de doute.

### 4.3 Quelles ventes sont des « additions » pour R2

Vente `origine=LABOUTIK`, nature VENTE, statut EN_ATTENTE (ou REGLEE encaissée après f),
qui a au moins un règlement. Les paniers en ligne abandonnés (EN_ATTENTE pour toujours,
D16) n'ont pas de règlement : ils ne sont jamais concernés (relecture E6). Une vente
ANNULEE n'entre jamais dans R2 : `annuler_vente` refuse désormais une vente qui a un
règlement (§5.8, relecture E4).

### 4.4 Deux façons de lire une période : « service » et « calendaire » (relecture 2, B2)

`RapportDesVentes(debut, fin)` ne sait pas aujourd'hui à quoi sert la période. La règle
du §4.2 n'est juste que si la période commence à la fin de la dernière J. Nouveau
paramètre explicite, obligatoire, à deux valeurs :

| Mode | Règle | Utilisé par |
|---|---|---|
| **service** | §4.2 (marqueur) | J ; tiroir en cours (`laboutik/views.py`, `_section_du_tiroir_du_service_en_cours`) ; ticket X ; écran Ventes ; rapport temps réel de l'admin avec ses bornes par défaut (début = fin de la dernière J) |
| **calendaire** | par date, sans marqueur : R2 = règlements d'argent d'une addition **datés dans [d, f[** dont la vente n'est pas encaissée avant f ; R3 = règlements d'argent des ventes de R1 **datés avant d** | H / M / A ; rapport temps réel de l'admin avec des bornes saisies |

- Le mode calendaire est juste pour toute fenêtre. La course E1 ne le touche pas : une
  H / M / A est calculée des heures après sa fin, après la J du filet
  (`tasks.py:1030-1037`).
- Seul le mode service, et seulement pour une J, pose un marqueur.
- Écart possible entre une M et la somme de ses J aux bornes (part reçue le 31 à 23 h
  dans la J du 31-1ᵉʳ) : même logique que la découpe actuelle des ventes d'une J de
  soirée par leur date d'encaissement (CHANTIER-05-F §3.1).

### 4.5 Ce qui reste sur R1

`section_chiffre_affaires.par_moyen` (attribution du CA aux moyens, son invariant Σ = CA TTC
reste vrai, `rapport.py:868-874`) et les cinq termes de la réconciliation (§5.1).

## 5. Changements, fichier par fichier

### 5.1 `comptabilite/rapport.py`

- Nouveaux querysets dans `RapportDesVentes` : `_reglements_recus_sur_additions_ouvertes`
  (R2) et `_reglements_recus_avant_la_periode` (R3), règle du §4 selon le mode (§4.4),
  argent seulement (même exclusion que `_reglements_d_argent`), R2 lu une fois (§4.1).
- `section_reglements` (l.1297 ; argent par moyen dans `_bloc_argent`, l.1317) : R1 + R2 − R3
  par moyen.
  Le bloc cashless reste sur R1 (pas de part cashless : `MOYENS_D_UNE_PART`).
- `section_caisse_especes` : `especes_recues` / `especes_rendues` sur R1 + R2 − R3 (moyen
  CASH). Le solde théorique devient juste le soir de la part.
- `section_reconciliation` : les cinq termes actuels restent sur R1 (ventes, avoirs,
  vidages, recharges, écarts, `rapport.py:1541-1601`). Deux termes nouveaux :
  `recu_sur_additions_ouvertes` (R2, +) et `recu_les_jours_precedents` (R3, −).
  `argent_recu` = cinq termes + R2 − R3. Le test qui fige « argent reçu = somme des
  termes » (`test_rapport_unique.py:1626`) reste vrai avec les deux termes ajoutés (D4).
- **Détail de R2** dans la section (uuid, vente, moyen, montant, date) : scellé par
  l'empreinte de la clôture, et source du marqueur (§4.1).
- Nouvelle section `section_additions_ouvertes` (J et rapport X, pas H/M/A ; D5) — à
  ajouter dans `toutes_les_sections` (mode service seulement) et dans `rapport_x` :
  - additions = ventes `origine=LABOUTIK`, nature VENTE, EN_ATTENTE, avec une table **ou**
    au moins un règlement (jamais les paniers en ligne abandonnés, D16) ; les ventes en
    pause dans un compte à part (`services_ventes_en_pause.ventes_en_pause`) ;
  - « à l'instant f » (une J du filet se calcule après f, relecture E7) : ventes créées
    avant f, non encaissées avant f, non annulées au moment du calcul ; lignes et
    règlements datés avant f ;
  - par addition : reste dû, déjà reçu ; en tout : nombre, total, déjà reçu ;
  - contrôle : Σ « déjà reçu » des additions ouvertes = solde du compte d'avances au FEC
    à la fin de la J (test §9) ;
  - nom, place et libellés : au builder, en suivant le chantier 08 (rapport lisible).
- Les sections du CA, des offerts, de l'annexe, des points, de la marge et du détail ne
  changent pas.
- **Lecteurs du rapport à mettre à jour** (relecture E9) : `comptabilite/presentation.py`
  (phrase et tableau de réconciliation, l.1252-1349), `laboutik/printing/formatters.py`
  (tickets X et Z), `comptabilite/admin.py`, l'écran Ventes, le récap du matin. Les Z déjà
  enregistrés n'ont pas les nouvelles clés : toujours les lire avec une valeur par défaut
  (0 / liste vide).

### 5.2 `comptabilite/tasks.py`

- Condition « pas de J sans vente » (l.507-509 et `_creer_la_cloture_d_une_periode`) : une
  période est aussi à clôturer s'il existe des règlements R2. Sinon l'argent reçu sur une
  addition un jour sans aucune autre vente ne serait dans aucun Z.
- Début de la toute première J (aucune J avant) : le plus ancien entre la première vente
  réglée et le premier règlement R2 (aujourd'hui : première vente réglée seulement,
  `tasks.py:495-502`). Même règle dans `_periodes_finies_a_cloturer` et dans
  `laboutik/views.py:_section_du_tiroir_du_service_en_cours` (relecture E5).
- **Le service est « en cours » s'il existe un R2**, même sans vente réglée depuis la
  dernière J (relecture 2, I4) : `_calculer_datetime_ouverture_service`
  (`laboutik/views.py:6288-6296`) ne rend plus `None` dans ce cas ; l'écran Ventes
  (l.5823-5833) et le ticket X (l.5151-5161) affichent la part ; même règle pour le début
  par défaut du rapport temps réel de l'admin (`comptabilite/admin.py:333-342`).
- `_enregistrer_la_cloture` : `total_argent_recu` suit la nouvelle réconciliation ;
  `total_general` et les perpétuels ne changent pas (D3). **Pose le marqueur**
  (`Reglement.objects.filter(uuid__in=<détail R2>, cloture_de_l_avance__isnull=True)
  .update(cloture_de_l_avance=cloture)`), dans la même transaction que l'enregistrement,
  sous le verrou des clôtures (§4.1). Le nombre de lignes mises à jour doit valoir la
  taille du détail : sinon, laisser planter (erreur visible, rien n'est enregistré).
  Seules les J posent un marqueur.
- `comptabilite/integrite.py:verifier_continuite_des_journees` saute le contrôle des
  numéros quand une J n'a pas de vente (l.156-160). Avec des J sans vente plus fréquentes,
  comparer à la dernière J qui a une plage (relecture E11).

### 5.3 `laboutik/views.py` — `CaisseViewSet.cloturer`

- Supprimer le refus « Une addition est en cours de partage » (§3 bis, l.4851-4867).
  `une_addition_est_en_cours_de_partage` devient inutile si plus rien ne l'appelle : la
  supprimer (et son test de refus, remplacé, §9). Mettre à jour l'en-tête de
  `laboutik/services_addition_partagee.py` (l.29-32, « bloque la clôture ») et les tests
  `test_addition_partagee.py:646`, `test_lignes_des_la_commande.py:632`.
- Le paramètre `forcer` devient un champ facultatif de `ClotureSerializer`
  (`laboutik/serializers.py:213-231`, qui ne valide aujourd'hui que `uuid_pv`) : choix
  `garder`, `abandonner`, `1`. Plus de lecture brute de `request.POST`.
  - `garder` : la J est créée ; rien n'est annulé ni supprimé ; additions et ventes en
    pause restent ; les tables qui ont une vente EN_ATTENTE restent occupées, les autres
    redeviennent libres (règle actuelle de `_terminer_le_service`, point 3).
  - `abandonner` : comportement actuel de `forcer=1` (abandon des additions sans part
    payée, stock en perte, suppression des pauses, tables libérées).
  - Ancienne valeur `forcer=1` (page ouverte avant le déploiement) : traitée comme
    `abandonner`.
- Sans choix : l'alerte s'affiche comme aujourd'hui, s'il reste des additions, des
  additions partagées du comptoir (sans table, avec une part payée : aujourd'hui elles ne
  sont ni dans `additions_de_tables_non_encaissees` ni dans `ventes_en_pause`) ou des
  pauses.
- `garder` alors que rien n'est à clôturer (ni vente réglée, ni R2) : réponse actuelle
  « Aucune vente à clôturer », sans effet.

### 5.4 `laboutik/templates/laboutik/partial/hx_cloture_tables_ouvertes.html`

Deux boutons au lieu de « Tout clôturer quand même » :

```
┌ Des ventes ne sont pas terminées. ─────────────────────────┐
│ Table 4 · 38,00 € · déjà reçu 20,00 €                       │
│ Table 7 · 12,50 €                                            │
│ 1 vente en pause                                             │
│                                                              │
│ Garder : les additions restent ouvertes et passent à demain. │
│ Abandonner : les additions sans part payée sont annulées     │
│ (stock en perte), les ventes en pause supprimées.            │
│                                                              │
│ [Retour]  [Clôturer et abandonner]  [Clôturer en gardant…]   │
└──────────────────────────────────────────────────────────────┘
```

- « Clôturer en gardant les additions ouvertes » : bouton principal
  (`data-testid="cloture-garder"`), `hx-vals` `{"forcer": "garder"}`.
- « Clôturer et abandonner » : bouton secondaire (`data-testid="cloture-abandonner"`).
- Par addition : « reste · déjà reçu » (`montants_du_partage_de_la_vente`).
- msgid en français, `aria-*`, `data-testid` (skill djc).

### 5.5 `BaseBillet/models_vente.py` — garde des règlements (D6)

- `Reglement.save` : refuser aussi une modification si une clôture J couvre la date du
  règlement (`Reglement.datetime < fin de la dernière J`), même si la vente est encore
  EN_ATTENTE.
- « Couvert par une J » = le règlement porte un marqueur, **ou** sa date est avant la fin
  de la dernière J du lieu.
- Garde de suppression (`pre_delete`, lever `ProtectedError` comme le patron
  `refuser_la_suppression_d_un_article_d_une_vente_reglee`, BaseBillet/models.py) :
  **seulement** « couvert par une J ». PAS « vente REGLEE » : `remettre_a_zero_les_ventes`
  (étape 3, l.386-388) et `Administration/management/commands/_demo_data_v2_ventes.py:970`
  suppriment les règlements de ventes encore réglées ; elles suppriment les clôtures avant
  (étape 2), donc la garde les laisse passer. L'empreinte de la vente couvre déjà les
  règlements d'une vente réglée (`laboutik/integrity.py`).
- **Les purges détachent le marqueur avant de supprimer les clôtures** (relecture 2, B1) :
  le marqueur est en PROTECT, supprimer une J qui a marqué un règlement lève
  `ProtectedError`. Ajouter `Reglement.objects.update(cloture_de_l_avance=None)` juste
  avant la suppression des clôtures dans `remettre_a_zero_les_ventes.py` (avant l.382) et
  `_demo_data_v2_ventes.py` (avant l.966), et dans les tests qui suppriment des clôtures
  (`test_export_comptable.py:74`, `test_profils_csv_comptable.py:71`,
  `test_comptabilite_verify.py:257`).
- Import paresseux de `comptabilite.models` dans la garde (pas d'import circulaire).
- Aucun code de production ne modifie un règlement existant ; aucune cascade n'en
  supprime (clés PROTECT). `.update()` contourne la garde : seul `_enregistrer_la_cloture`
  (marqueur) et la reprise des ventes (`reprise_des_ventes_ecriture.py:259`) l'utilisent.

### 5.6 FEC — `comptabilite/ventilation.py`

Une part reçue avant la vente est, en comptabilité, une **avance client** :

| Période | Écriture |
|---|---|
| J du jour de la part (R2) | Débit compte du moyen (caisse 53…, banque 512… selon le plan) / Crédit **compte d'avances sur additions** |
| J où l'addition est soldée (R3) | Les règlements R3 débitent le **compte d'avances** au lieu du compte du moyen ; le reste de l'écriture de la vente est inchangé |

- **Une J sans vente réglée doit produire ses écritures** (relecture E2). Aujourd'hui la
  ventilation lit les ventes par plage de numéros et écarte une J sans plage à cinq
  endroits : `ecritures_de_l_export` (`ventilation.py:620-633`),
  `_journees_datees_dans_la_periode` (l.542-548), `journees_datees_entre` (balance,
  l.711-717), `date_de_debut_de_service` (`Vente.objects.get(numero=None)`, l.498),
  `journees_a_importer` (API comptable, `comptabilite/tasks.py:786-790`) ; et trois de plus
  (relecture 2, I3) : `ventiler_cloture` (filtre `numero__gte=numero_premiere_vente`,
  `ventilation.py:422-427`, plante sur `None`), `api_v2/views.py:2043-2049`
  (`ClosureViewSet`, 404 sur une J sans plage), `comptabilite/ventes_a_facturer.py:449-453`
  (même filtre : rendre une liste vide). Ces huit points acceptent une J qui n'a que des
  avances. « J qui a des avances » = `cloture.avances.exists()` ; les filtres
  `numero_premiere_vente__isnull=False` deviennent « plage **ou** avances ».
- Date d'écriture d'une J sans vente : date locale du **début de la J** (pas du premier
  règlement : R2 n'a pas de borne basse, un règlement peut être daté avant le début), dans
  le fuseau figé de son rapport. Nom du fichier : même règle que l'actuel (date de fin,
  `ventilation.py:629-633`). Journal d'une avance : celui de sa vente
  (`journal_pour(vente.point_de_vente, vente.origine)`) — l'avance et le solde se
  soldent dans le même journal.
- Les écritures d'avance se lisent par le marqueur (`cloture.avances` pour la J de la part,
  règlements marqués des ventes de la J pour le solde), jamais par date : le FEC est
  recalculé à chaque export, il doit retrouver exactement ce que le Z a compté. Le détail
  R2 du Z sert de scellé ; un test vérifie que les deux sont égaux.
- Le compte : nouveau compte du plan comptable unique, distinct de **419100** (recharges
  offertes). Ajouts : une **nouvelle** clé dans `COMPTE_PAR_DEFAUT` (`avances_sur_additions` ;
  la clé `avances_clients` existe déjà pour 419100, l.183) (`laboutik/plan_comptable_par_defaut.py:179-191`),
  une entrée dans `COMPTES_DU_PLAN_PAR_DEFAUT` (lue par `laboutik/0002_preparer_chaque_lieu`
  pour les lieux neufs), une migration de données pour les lieux existants. Le numéro
  (419800, Q2) est unique et chargé par `get_or_create` (`laboutik/plan_comptable.py:144-152`) : si le
  numéro choisi est déjà pris dans un lieu par un autre compte, avertir et ne rien
  écraser (comme la TVA, l.165-181). `get_or_create` par numéro ne voit pas un numéro
  déjà pris : comparer le libellé et avertir s'il diffère.
- `EcritureDesequilibree` doit rester impossible : la J de la part est équilibrée (débit
  moyen = crédit avances), la J du solde aussi (débit avances + débit moyens = crédit
  ventes + TVA).

### 5.7 Archivage LNE — `laboutik/archivage.py`

L'archive exporte déjà tout le `rapport_json` des clôtures (`archivage.py:398`), donc le
détail R2. En plus, un bloc à part : les règlements dont `cloture_de_l_avance` est une J
de la période, avec leur date et leur vente (exigence 3 : tout
règlement enregistré dès qu'un justificatif est possible). Les ventes réglées et leurs
règlements : inchangé.

### 5.8 `BaseBillet/services_vente.py` — `annuler_vente`

Refuser l'annulation d'une vente qui a au moins un règlement (relecture E4). Sinon une
part comptée en R2 ne ressortirait jamais par R3, et le FEC divergerait du Z. Aucun des six
appelants de production (webhook et signal Stripe, commande, booking, reprise, table) ne touche une vente qui a un règlement. Deux tests montent ce cas et sont à réécrire :
`test_vente_en_attente_hors_rapport` et `test_vente_service.py:938-943`
(`test_encaisser_vente_annulee_refuse`). L'abandon à la clôture épargne déjà ces ventes (D7).

### 5.9 Migrations

- `BaseBillet` : `AddField Reglement.cloture_de_l_avance` (nullable, FK
  `comptabilite.ClotureCaisse`, PROTECT, `related_name="avances"`). Non destructive.
- Données : le compte d'avances dans le plan comptable de chaque lieu (§5.6).

### 5.10 « Offrir le reste » (D8)

- **Où** : écran de partage de l'addition (`hx_partage_addition.html`,
  `PartageViewSet`), bouton « Offrir le reste », visible seulement en mode gérant (même
  règle que OFFRIR sur une table : responsable de la session en mode gérant). Nouvelle
  action `PartageViewSet.offrir_le_reste`, avec clé d'idempotence (même mécanisme que
  `payer_une_part` : la clé devient l'uuid du règlement), `handle_exception` déjà présent.
- **Ce qu'elle fait**, dans une transaction, sous le verrou de la table puis de la vente
  (même ordre que les paiements) :
  1. relit le reste dû (`montants_du_partage_de_la_vente`) ; reste = 0 → refus ;
  2. répartit le reste en **part offerte** sur les lignes, dans l'ordre d'écriture
     (`datetime`, `uuid`), en sautant la valeur des unités déjà payées par une part
     « articles » (`PartDesArticles`) ; chaque ligne reçoit au plus
     `total_catalogue − valeur des unités déjà payées` ; Σ des parts offertes posées = reste ;
  3. recalcule chaque ligne touchée par `appliquer_le_paiement_a_un_article` avec sa
     `part_offerte`. **Taux de TVA** (relecture 2, I5) : ligne offerte en entier → taux 0,
     comme OFFRIR (`_taux_tva_de_la_ligne_de_caisse`) ; ligne offerte en partie → son taux
     actuel (`ligne.vat`), sinon la TVA de la part payée serait effacée.
     `source_offert=OFFRIR` sur tout article touché, même offert en partie (C1, option A) ;
     la section des offerts affiche « dont offert en partie » pour ces articles.
     Aujourd'hui la fonction ne connaît que `offert_en_totalite` : ajouter un paramètre
     `part_offerte` explicite (le calcul des montants l'accepte déjà entre 0 et le total
     catalogue, `services_vente.py:255-261`) ; `part_offerte` et `offert_en_totalite` sont
     exclusifs (ValueError si les deux) ;
  4. ajoute un règlement FREE du montant offert (hors argent, hors CA, comme OFFRIR) ;
  5. encaisse la vente (`encaisser_et_valider`) et libère la table
     (`cloturer_l_addition`), comme la dernière part.
- **Effet comptable** : les parts déjà payées sont des avances (R3 au solde) ; la part
  offerte sort du CA (net vendu) et apparaît dans la section des offerts. Le FEC du solde
  débite le compte d'avances pour les parts déjà reçues.
- Refus : même mécanisme que `payer_une_part` (`PartRefusee` et reste annoncé
  `reste_annonce_centimes` comparé sous verrou, `views.py:18167-18185`) ; pas en mode
  gérant → refus. Bouton visible seulement si une part est déjà payée (sinon OFFRIR
  existe déjà). Un seul règlement FREE du reste, écrit par la vue, la clé comme uuid
  (`_executer_avec_cle_idempotence` le reconnaît déjà, l.7467-7469).
- Lignes à des taux de TVA différents : l'ordre d'écriture décide (arbitraire, mais
  déterministe).

## 6. Ce qui ne change pas (non-objectifs)

- Le chiffre d'affaires, la TVA, le grand total, le total perpétuel, la chaîne des
  clôtures et celle des ventes (D3).
- La clôture automatique ne ferme rien (D29) — elle compte désormais l'argent reçu.
- Le partage d'addition lui-même (services_addition_partagee) : pas de nouvelle règle de
  paiement.
- Aucun comptage physique du tiroir (n'existe pas aujourd'hui, hors périmètre).
- Les anciennes clôtures `laboutik.ClotureCaisse` (V1) : non touchées.

**Anti-objectifs (ce qui serait un échec même si « ça marche ») :**
- Un règlement compté deux fois (dans deux Z) ou jamais.
- Un Z déjà clôturé dont un total change après coup.
- Un FEC déséquilibré, ou une part comptée comme chiffre d'affaires avant le solde.
- Une addition fermée ou abandonnée par la clôture automatique.

## 7. Déploiement

- Migration de données : le compte d'avances (§5.6) dans le plan comptable de chaque
  lieu. Pas de `RemoveField` ni `DeleteModel` : pas de contrainte d'ordre particulière.
- Les J déjà enregistrées ne sont pas recalculées (immuables).
- Une part reçue **avant** le déploiement sur une addition encore ouverte n'a pas de
  marqueur : elle sera en R2 de la première J après le déploiement (si l'addition est
  encore ouverte), ou en R1 sans R3 de la J de son solde. Comptée une fois dans les deux
  cas : pas de reprise de données nécessaire.

## 8. Documentation et CHANGELOG

- `CHANGELOG/AAAA-MM-JJ-clotures-additions-ouvertes.md` (format djc), avec captures :
  l'alerte à deux boutons, le Z avec les lignes de rapprochement et les additions
  ouvertes.
- Page de doc de la clôture de caisse sur doc.tibillet.coop : expliquer « reçu sur des
  additions ouvertes » et le choix garder / abandonner.
- Mettre à jour `INDEX.md` (ligne 10) et la note D29 du chantier 05 (renvoi ici).

## 9. Tests (chacun vu en échec sur une mutation)

`tests/pytest/` (FastTenantTestCase ou fixtures de `test_rapport_unique.py`) :

1. Part de 20 € en espèces sur une addition ouverte, J du soir : `argent_recu` +20,
   tiroir +20, `recu_sur_additions_ouvertes` = 20, CA inchangé, addition toujours
   EN_ATTENTE.
2. Le lendemain, addition soldée (reste 18 €) : J du lendemain = CA 38, argent reçu 18,
   `recu_les_jours_precedents` = 20. Somme des deux J = 38 en argent, 38 en CA.
3. Comptoir ordinaire : R2 = R3 = 0, rapport identique à l'actuel (non-régression).
4. Borne de J entre l'écriture d'un règlement et l'encaissement : compté une seule fois
   sur les deux J.
5. J créée un jour sans aucune vente réglée mais avec une part reçue (§5.2).
6. Clôture automatique (filet) avec une addition partagée ouverte : J créée, addition
   intacte, part comptée.
7. Bouton : pendant un partage, plus de refus ; `forcer=garder` garde additions, pauses,
   tables occupées ; `forcer=abandonner` = comportement actuel ; `forcer=1` = abandonner ;
   valeur inconnue = 400 (serializer).
8. Garde D6 : modifier ou supprimer un règlement couvert par une J → refus ; avant la J
   → permis ; `remettre_a_zero_les_ventes` passe toujours, **avec un règlement marqué**
   (sinon le test ne prouve rien, B1).
9. FEC : J de la part et J du solde équilibrées, compte d'avances débité / crédité du même
   montant.
10. Section `additions_ouvertes` : nombre, total, déjà reçu.
11. `test_vente_en_attente_hors_rapport` : réécrit (CA exclu, argent compté en R2) — son
    nom et sa docstring changent de sens.
12. Archivage : la part R2 est exportée.
13. Course E1 : un règlement écrit avant f mais invisible au calcul de la J n'est pas
    marqué, et il est compté une fois dans la J suivante (R1 ou R2, jamais R3). Sans deux
    connexions : créer la J, écrire le règlement, puis `.update(datetime=<avant f>)`.
14. Σ « déjà reçu » des additions ouvertes à la fin d'une J = solde du compte d'avances.
15. FEC d'une J qui n'a que des avances : produit, équilibré, daté du début de la J (§5.6).
16. `annuler_vente` refuse une vente qui a un règlement.
17. Additions partagées du comptoir listées dans l'alerte de clôture.
18. « Offrir le reste » : addition 38 € avec une part de 20 € reçue la veille → vente
    réglée, part offerte totale 18 € répartie dans l'ordre d'écriture, règlement FREE 18 €,
    CA = 20 € net, R3 = 20 € ; refusé sans mode gérant ; même clé deux fois = une seule
    écriture ; égalités de la vente vérifiées.
19. « Offrir le reste » avec une part « articles » : les unités déjà payées ne reçoivent
    pas d'offert.
20. H/M/A (mode calendaire) : part le 31, solde le 1ᵉʳ, comptée une seule fois sur les
    deux mois.
21. Addition ouverte trois jours : la part n'est comptée que dans la 1ʳᵉ J ; les jours
    suivants, sans autre activité, aucune J n'est créée.
22. Tiroir en cours et rapport X le lendemain du marquage : n'affichent que le nouvel argent.
23. Rapport temps réel de l'admin avec des bornes libres couvrant la part et le solde
    (mode calendaire) : la part comptée une fois.
24. `verifier_chaine_ventes` et `verifier_chaine_clotures` sains après marquage, puis après
    solde.
25. Un Z enregistré avant le chantier (sans les nouvelles clés) s'affiche (valeurs par
    défaut).
26. FEC d'un mois contenant une J sans vente ; API comptable : une J d'avances seule est
    listée et exportable.
27. « Offrir le reste » : une ligne offerte en partie garde son taux de TVA.
28. Écran Ventes et ticket X avec une part seule (I4).
29. Un règlement cashless écrit au comptoir juste avant f n'entre jamais en R2 (I2).
30. Pose du marqueur : nombre de lignes mises à jour ≠ taille du détail → erreur, rien
    d'enregistré (I1).

Vérifier aussi : `test_cloture_unique.py`, `test_ventes_remontent_au_ticket_z.py`,
`test_rapport_cloture_lisible.py`, `test_addition_partagee.py`,
`test_lignes_des_la_commande.py` (clôtures), E2E de la caisse touchant la clôture.

## 10. Questions au mainteneur — tranchées le 2026-12-16

- **Q1 — Addition avec une part payée, jamais soldée** → « Offrir le reste » en mode
  gérant (D8, §5.10).
- **Q2 — Compte d'avances** → **419800 « Avances reçues sur additions »** (419200 est déjà
  utilisé comme compte de monnaie locale dans les tests). Si le numéro est pris dans un
  lieu : avertir, ne rien écraser (§5.6).
- **Q3 — Marqueur plutôt que verrou** → oui (§4.1).
- **Q4 — `annuler_vente` refuse une vente qui a un règlement** → oui (§5.8).
- **Q5 — TVA** → au jour du solde (D9).
- **C1 — Article offert en partie : que montre la section des offerts ?** → **option A**
  (tranché le 2026-12-16).
  `source_offert` est dans l'empreinte de la vente (`integrity.py:227`) : définitif une
  fois écrit. Option A (recommandée) : `OFFRIR` sur toute ligne touchée ; valeur offerte
  juste, quantité = la ligne entière, expliquée par un libellé « dont offert en partie ».
  Option B : `OFFRIR` seulement sur les lignes offertes en entier ; la valeur offerte de
  la section ne vaut plus le FREE des règlements.

## 11. Relecture

Relecture Fable du 2026-12-16 : 3 bloquants, 7 importants, 4 mineurs, tous intégrés.
- E1 (course à la borne de J) → marqueur `Reglement.cloture_de_l_avance` (§4.1).
- E2 (FEC d'une J sans vente) → §5.6. E3 (garde qui cassait la remise à zéro) → §5.5.
- E4 (`annuler_vente`) → §5.8. E5 (première J) → §4.2 et §5.2. E6/E7 (additions
  ouvertes) → §4.3 et §5.1. E8 (compte déjà pris) → §5.6 et Q2. E9 (réconciliation et
  lecteurs) → §5.1. E10 (date non scellée) → détail R2 dans le Z (§4.2).
- E11 (continuité) → §5.2. E12 (numéros de ligne) → §1. E13 (déploiement) → §7.
- E14 (simplification R1 − R3 par date) : sans objet avec le marqueur.
Réponses du mainteneur : §10 (2026-12-16).

2ᵉ relecture Fable du 2026-12-16 : 2 bloquants, 7 importants, 14 mineurs, intégrés.
- B1 (marqueur PROTECT contre les purges) → §5.5. B2 (période libre, H/M/A) → modes
  « service » / « calendaire », §4.4.
- I1 (R2 lu une fois, pose contrôlée) → §4.1, §5.2. I2 (argent strict) → §4.2. I3 (FEC :
  trois points de plus) → §5.6. I4 (service en cours avec une part seule) → §5.2.
  I5 (TVA d'une ligne offerte en partie) → §5.10. I6 (quantités des offerts) → C1.
  I7 (tests) → §9, tests 20-30.
- Mineurs : §2, §3, §5.1, §5.3, §5.6, §5.7, §5.8, §5.10, §7, §9 corrigés.
- Verdict du relecteur : prête à découper en plan après ces corrections et C1, sans
  nouvelle relecture complète.
