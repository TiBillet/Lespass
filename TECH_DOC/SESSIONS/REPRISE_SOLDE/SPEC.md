# Reprise de solde des anciennes cartes — conception

**Date :** 2026-12-21
**Statut :** conception relue (Fable, 2026-12-21), corrigée, en attente de validation
du mainteneur avant plan.
**Lieu concerné :** un seul lieu, en moteur V2 (`fedow_core`). Outil ponctuel, non généralisé.

## 1. Intention

Un lieu remplace son ancien système cashless par TiBillet. Ses clients ont encore de
l'argent sur leurs anciennes cartes (puces 125 kHz). Le lieu **a déjà encaissé cet
argent** du temps de l'ancien système.

On installe au bar une **borne de reprise** : un Raspberry Pi 3 avec un écran et deux
lecteurs. Un bénévole ou le barman la pilote :

1. il pose l'ancienne carte du client sur le lecteur 125 kHz ;
2. la borne affiche le solde trouvé ;
3. il pose une carte TiBillet (Mifare Classic 1K) sur le lecteur RC522 ;
4. Lespass crédite ce solde en **token local euro (TLF)** sur la carte TiBillet.

Chaque reprise laisse une **trace comptable**, comme une recharge TLF faite à la caisse
LaBoutik, avec un moyen de paiement à part : **« Reprise de solde »**. Ce moyen n'est
**pas** de l'argent encaissé : il ne doit pas apparaître dans les encaissements du Z.

## 2. Objectifs, non-objectifs, anti-objectifs

**Objectifs**
- Transférer chaque ancien solde, une seule fois, vers une carte TiBillet.
- Une trace comptable juste : recharge TLF visible dans les rapports, hors encaissement.
- Un montant décidé par le serveur, jamais par le boîtier.

**Non-objectifs**
- Pas de nouveau modèle Django, pas d'import dans l'admin (décision du mainteneur :
  l'outil ne sert qu'à un lieu).
- **Pas d'annulation d'une reprise**, ni depuis la borne ni depuis l'admin.
- Pas de prise en charge des lieux sur l'ancien Fedow (moteur legacy).
- Pas de reprise partielle d'un solde.

**Anti-objectifs** (l'outil serait raté même s'il « marche »)
- Le Z annonce des espèces ou de la CB qui ne sont pas dans la caisse.
- Une ancienne carte est créditée deux fois.
- Une clé de borne volée permet de créer de l'argent.

## 3. Ce qu'on sait du matériel

**Lecteur des anciennes cartes** — testé le 2026-12-21 sur un portable :
- Carte « uRFID-USB », module soudé marqué « P1D μrfid ». Aucune documentation trouvée.
- Vu par l'USB comme un adaptateur série **FTDI FT232R** (`0403:6001`) →
  `/dev/ttyUSB0`, pilote `ftdi_sio` du noyau (présent dans Raspberry Pi OS).
- **9600 bauds, 8N1.** Le lecteur parle seul, sans commande.
- Trame : **10 caractères hexadécimaux ASCII + `\r`**, ex. `0119107C37\r`.
  Répétée environ toutes les 1,4 s tant que la carte est posée (il faut parfois la
  retirer et la reposer pour déclencher la lecture).
- Format 40 bits : très probablement des puces **EM4100/EM4102, 125 kHz** (déduit).
- Une carte Mifare 1K posée dessus ne donne **rien** : lecteur 125 kHz seul.
- Accès au port : l'utilisateur du Pi doit être dans le groupe `dialout`.

**Lecteur des cartes TiBillet** : RC522, déjà géré par
`controlvanne/Pi/hardware/rfid_reader.py` (lib `mfrc522`).

## 4. Approches considérées

| Approche | Pour | Contre | Décision |
|---|---|---|---|
| A. CSV sur le Pi, le Pi envoie le montant | le plus simple | le serveur croit le boîtier : une clé volée crée de l'argent ; double reprise mal protégée | écartée |
| B. CSV importé dans un modèle Lespass | registre visible dans l'admin | modèle + migration + import, pour un seul lieu | écartée par le mainteneur |
| **B'. CSV posé sur le disque du serveur, lu à la demande** | montant décidé par le serveur ; pas de modèle ; verrou par la vente | le CSV se dépose à la main sur le serveur | **retenue** |
| C. Mode « reprise » dans l'écran de caisse LaBoutik | pas de borne dédiée | LaBoutik tourne dans un navigateur, le lecteur 125 kHz est un port série : passerelle trop lourde | écartée |

Écran : un écran tireuse (page Lespass dans Chromium + WebSocket) a été écarté au profit
d'une **fenêtre locale `tkinter`** sur le Pi : beaucoup moins de code pour un outil ponctuel.

## 5. Conception retenue

### 5.1 Le CSV, sur le disque du serveur

- Un fichier par lieu, déposé à la main sur le serveur, **hors git**. Chemin dérivé du
  schéma du lieu (ex. `<BASE_DIR>/reprise_solde/<schema_name>.csv`). Le dossier exact
  est laissé au développeur, il doit être monté dans le conteneur `lespass_django`.
- **Format réel** (export « Solde des comptes » reçu le 2026-12-21, 3703 lignes,
  17 274,92 €) : `N° Carte,Nom Client,Solde actuel,Dernier passage,Encours autorisé`,
  séparateur virgule, solde `"3,74 €"`. Seules `N° Carte` et `Solde actuel` sont lues.
- **Seul le compte au numéro EXACT de la carte lue est repris** (décision du
  mainteneur, 2026-12-21). L'ancien système renomme en « numéro + lettres »
  (`…FFF`, `…AAA`, `…JKL`) le compte d'un client qui a rendu sa carte : ces comptes
  suffixés et les lignes sans numéro lisible (1 877,16 € au total) ne sont pas
  repris par la borne. Repris possibles : 2936 comptes exacts, 15 397,76 €.
- Le fichier est relu à chaque appel (pas de cache) : on peut le corriger sans
  redémarrer.
- Comparaison des identifiants : majuscules, espaces retirés.
- Le montant est converti en **centimes entiers** dès la lecture.
- **Pas de fichier → les endpoints répondent 404.** Les autres lieux ne voient rien.

### 5.2 Le verrou anti-double reprise, sans modèle

La vente de reprise porte `idempotency_key = "reprise-solde-<ANCIEN_UID>"`.
`Vente.idempotency_key` a une contrainte d'unicité en base
(`BaseBillet/models_vente.py:246`, `unique_vente_idempotency_key`).

- Avant d'écrire : une vente avec cette clé existe → **déjà reprise**. On renvoie sa
  date et la carte créditée (lue sur son règlement), sans rien écrire.
- **Piège :** `ouvrir_vente` fait un `get_or_create` sur la clé
  (`BaseBillet/services_vente.py:397`). Un second appel simultané ne lève donc PAS
  d'erreur : il reçoit la vente du premier. Pour éviter un double crédit, la reprise
  **ouvre la vente AVANT de créditer**, et vérifie qu'elle vient d'être créée par cet
  appel. Le plus sûr : faire un `Vente.objects.create(...)` qui lève `IntegrityError`
  sur la contrainte d'unicité, ou relire `ouvrir_vente` et ne créditer que si la vente
  n'a encore ni article ni règlement. Tout se fait dans une seule
  `transaction.atomic()` : une erreur annule aussi le crédit.
- Test obligatoire : deux reprises de la même ancienne carte → un seul crédit.

La trace comptable sert donc aussi de registre des reprises.

### 5.3 L'écriture d'une reprise

Modèle à copier : `ecrire_la_vente_d_un_virement_recu`
(`BaseBillet/services_vente.py:2595`), une vente sans caisse. Dans une transaction :

1. Rejeu : une vente porte déjà la clé → réponse `deja_reprise`, rien n'est écrit.
2. Lire **avant toute écriture** : l'asset TLF du lieu, le produit de recharge TLF
   (`methode_caisse="RE"`, `asset=tlf`, créé par `fedow_core/signals.py:56`) et son
   tarif **« Libre »** (le produit a 4 tarifs : 1, 5, 10, Libre —
   `fedow_core/signals.py:40-43`), et le compte de contrepartie du moyen (§5.4).
   Un élément manque → erreur explicite, rien n'est écrit.
3. Trouver la carte TiBillet : `CarteCashless.objects.get(tag_id=...)`. Inconnue →
   refus (pas de création de carte). Toute carte connue est acceptée, même d'origine
   d'un autre lieu (le TLF crédité reste celui de ce lieu). Son wallet :
   `CarteService.scanner_carte(...)` (`fedow_core/services.py:1371`, 100 % V2 ; il lit
   `carte.detail.origine` : une carte sans `detail` est refusée comme inconnue).
   **Ne pas** utiliser `_obtenir_ou_creer_wallet` de LaBoutik : son étape 3 interroge
   l'ancien Fedow.
4. Ouvrir la vente (`nature=VENTE`, `unite="EUR"`, `idempotency_key=...`), en
   s'assurant qu'elle est neuve (§5.2).
5. Créditer : `TransactionService.creer_recharge(sender_wallet=asset.wallet_origin,
   receiver_wallet=wallet_de_la_carte, asset=tlf, montant_en_centimes=..., tenant=...)`.
6. `ajouter_article` : tarif « Libre », quantité 1, prix = solde, TVA 0, **hors
   chiffre d'affaires**, asset TLF, ligne validée.
7. `ajouter_reglement` : moyen **`PaymentMethod.REPRISE_SOLDE`**, montant = solde,
   carte et wallet du client, uuid de la transaction fedow.
8. `encaisser_vente` **en dernier**.

Une carte TiBillet qui a déjà un solde : les montants s'additionnent. Plusieurs
anciennes cartes peuvent créditer la même carte TiBillet (une seule fois chacune).
Un solde à 0 € dans le CSV : refusé (« rien à reprendre »).

### 5.4 Le nouveau moyen de paiement « Reprise de solde »

- Nouvelle valeur dans `PaymentMethod` (`BaseBillet/models.py:92`). Code de 2 lettres
  libre, à choisir (ex. `RS`), libellé source en français : « Reprise de solde ».
- **Seule migration du chantier** : un `AlterField` de choix généré par Django, sans
  SQL ni donnée. Inévitable : `UK` (inconnu) est compté comme de l'argent dans le Z, et
  `NA` (offert) dit « offert » et n'a pas de contrepartie.
- Il doit être **hors argent** dans le rapport. Liste relevée le 2026-12-21 (à
  revérifier au moment du code) :
  - `comptabilite/rapport.py` : `MOYENS_HORS_ARGENT` / `MOYENS_QUI_NE_SONT_PAS_DE_L_ARGENT`
    (~l.138-142), `_bloc_argent`, `_bloc_hors_argent` (ne lit que FREE et NM),
    `nom_du_moyen_de_paiement` ;
  - `comptabilite/services.py` : `CATEGORIES_PAIEMENT_AFFICHAGE` ;
  - `comptabilite/presentation.py` (ordre d'affichage) ;
  - `laboutik/reports.py`, `laboutik/ventilation.py`, `laboutik/integrity.py`,
    `laboutik/archivage.py`, `Administration/admin/tableau_de_bord.py` : vérifier
    qu'un code inconnu ne casse rien et n'est pas compté comme encaissé.
- **À NE PAS toucher**, malgré leur nom :
  - `moyens_sans_ecriture_d_argent` (`laboutik/plan_comptable.py:499`) : y mettre le
    moyen ferait rendre `None` au compte, donc aucun débit : l'écriture serait
    déséquilibrée, exactement ce que le compte 471000 doit éviter ;
  - `MOYENS_OFFERTS` (`BaseBillet/services_vente.py:77`) : romprait la seconde égalité
    d'`encaisser_vente` (`services_vente.py:2073-2090`) ;
  - `MOYENS_HORS_ENCAISSEMENT` (`services_vente.py:83`) : sans lecteur, à retirer.
- **Le rapport suppose « recharge payante = argent »** (`comptabilite/rapport.py:1883`) :
  voir §5.7, ajouter le moyen aux listes ne suffit pas.
- **Compte de contrepartie** : sans lui, `compte_pour_reglement` lève
  `CompteComptableManquant` (`laboutik/plan_comptable.py:525`) et la ventilation
  (`comptabilite/ventilation.py:203`) refuse l'écriture de la clôture. Ajouter la ligne
  au plan par défaut (`laboutik/plan_comptable_par_defaut.py:221-232`) avec **471000**
  (compte d'attente). Ce plan n'est chargé que pour un lieu sans aucun compte
  (`s_assurer_que_le_plan_existe`) : **le lieu existant ne la recevra pas**. Le
  `MappingMoyenDePaiement` du lieu est créé **à la main dans l'admin** (plan comptable)
  avant la mise en service, et la reprise **refuse d'écrire** tant qu'il manque (§5.3,
  étape 2). Attention : 471000 porte déjà « Moyen inconnu (à reclasser) » ; les reprises
  s'y mélangeraient. Le comptable peut choisir un sous-compte dédié.

### 5.5 Authentification de la borne

Le Pi est **appairé comme une caisse LaBoutik** (code PIN → `TermUser` rôle `LB` +
`LaBoutikAPIKey`, `discovery/views.py`). Pas de nouveau rôle de terminal.

Les endpoints de reprise utilisent `HasLaBoutikTerminalAccess`
(`BaseBillet/permissions.py:117`) : refuse les lieux legacy et sans module caisse. La
clé d'API du Pi passe par son repli `HasLaBoutikAccess` (`permissions.py:163`).
Une clé de caisse pourrait donc appeler la reprise. L'argent n'est pas créé (montant
lu sur le serveur, une seule reprise par ancienne carte), mais il peut être
**détourné** : avec une clé volée, balayer des UID EM4100 proches et verser les soldes
non repris sur une seule carte.

**Décision (mainteneur) : limite de débit, pas de révocation.** La clé reste active
environ un an (durée de la transition). Les deux endpoints ont une limite de débit
(throttle DRF, comme la tireuse : `controlvanne/viewsets.py`, `get_cache_key`), de
**20 appels par minute et par clé** (consulter + reprendre = 2 appels par client).
Ordre de grandeur (calculé) : balayer au hasard les 16¹⁰ UID prendrait ~209 000 ans ;
balayer 100 000 UID voisins d'une carte connue, ~3,5 jours à 20/min, chaque essai journalisé.
Risque jugé acceptable. Chaque appel à `consulter` sur une carte inconnue est aussi
journalisé (`logger.warning`), pour repérer un balayage.

**Ajout (relecture du code, décision du mainteneur 2026-12-21) :** les identifiants
réels sont groupés par lots (7 préfixes de 4 caractères couvrent tout le fichier) :
à 20/min, le fichier se balaierait en ~18 jours. Une clé qui voit plus de **30 cartes
inconnues en une heure** est bloquée (429 `trop_de_cartes_inconnues`) sur les deux
routes, compteur en cache par lieu et par clé.

### 5.6 Les deux endpoints

Placés dans l'app `laboutik` (même clé, même permission), `viewsets.ViewSet` explicite,
validation par `serializers.Serializer`. Réponses JSON (client = script Python, pas
d'interface HTMX).

- `POST .../reprise-solde/consulter/` `{ancien_uid}` → l'état de l'ancienne carte :
  `inconnue` | `deja_reprise` (date, numéro de la carte créditée) |
  `a_reprendre` (montant en centimes). N'écrit rien.
- `POST .../reprise-solde/reprendre/` `{ancien_uid, tag_id}` → exécute 5.3. Réponses :
  `reprise_faite` (montant, numéro de carte, nouveau solde TLF de la carte) |
  `deja_reprise` | `ancienne_carte_inconnue` | `carte_tibillet_inconnue` |
  `solde_nul`.

Chaque reprise est journalisée (`logger.info`) : ancien UID, tag, montant, uuid de vente.

### 5.7 La reprise dans le rapport (Z, X, rapport temps réel)

Le rapport suppose « recharge payante = argent » : la réconciliation fait
`ventes_payees_en_argent = argent_des_ventes − recharges − écarts`
(`comptabilite/rapport.py:1900`), et `recharges` vient de
`_articles_de_recharge_encaissees` (`rapport.py:545`), qui filtre sur l'article, pas
sur le moyen. Laissée telle quelle, une reprise de 23,50 € ferait baisser de 23,50 €
les « ventes payées en argent ».

**Décision (mainteneur) : option a — une ligne à part.**
- Les ventes réglées en « Reprise de solde » sont **exclues** des « recharges
  encaissées » (`_articles_de_recharge_encaissees` et ce qui en dépend :
  réconciliation, `_recharges_par_moyen`, périmètre « en_ligne » `rapport.py:1443-1455`).
- Elles apparaissent sur **une ligne à part, « Reprises de solde »** : nombre et
  montant, sans argent en face. La réconciliation ne change pas.
- À répercuter dans la présentation du rapport (admin, tickets X/Z, PDF/CSV s'ils
  listent les sections) : le développeur relève les sorties qui affichent les recharges.
- Test : un Z avec une recharge espèces de 10 € et une reprise de 23,50 € → argent reçu
  10 €, ventes payées en argent inchangées, ligne « Reprises de solde » = 23,50 €.

Écarté : option b (garder la reprise dans les recharges et ajouter un terme à la
réconciliation) — touche davantage au calcul du Z.

### 5.8 Le programme du Pi

- Python 3, sur Raspberry Pi OS. Dépendances : `pyserial`, `mfrc522`, `requests`,
  `tkinter` (paquet système `python3-tk`).
- Lecteur 125 kHz : `serial.Serial("/dev/ttyUSB0", 9600, timeout=...)`, `readline()`
  sur `\r`, garder les trames de 10 caractères hex valides. Le port est configurable.
- Lecteur RC522 : réutiliser la lecture d'UID de `controlvanne/Pi/hardware/rfid_reader.py`.
- Appairage au premier lancement : le PIN saisi, `POST /api/discovery/claim/`, la clé
  et l'URL du serveur gardées dans un fichier local (même logique que la tireuse).
- Emplacement proposé : `controlvanne/Pi/reprise_solde/` (proche du code RC522 réutilisé).

**Écran** (`tkinter` plein écran, gros caractères, lisible à un mètre) :

```
Attente      : « Posez l'ANCIENNE carte »
Solde trouvé : « Ancienne carte 0119107C37 — Solde : 23,50 €
                 Posez la carte TiBillet… »          (30 s, puis retour à l'attente)
Succès       : « ✔ 23,50 € crédités sur la carte TiBillet n° XXXX
                 Nouveau solde : 41,00 € »           (quelques secondes, puis attente)
Erreurs      : ancienne carte inconnue / déjà reprise le JJ/MM à HH:MM sur la carte n° XXXX /
               carte TiBillet inconnue / solde nul / serveur injoignable
```

Pas de bouton « Valider » : le bénévole lit le montant, puis pose la carte TiBillet.
Une ancienne carte qui reste posée (trame répétée) ne relance pas le parcours.

## 6. Tests

- pytest : reprise nominale (crédit TLF, vente encaissée, règlement « Reprise de
  solde », hors CA) ; seconde reprise de la même ancienne carte refusée sans écriture ;
  carte inconnue ; solde nul ; pas de CSV → 404 ; deux reprises simultanées → un seul
  crédit ; correspondance de compte manquante → refus sans écriture ; Z du jour (§5.7) ;
  ventilation/FEC équilibrés avec le compte de contrepartie ; limite de débit atteinte
  → 429.
- Pi : test manuel avec le vrai matériel (la logique de lecture des trames peut avoir
  un petit test unitaire).

## 7. Laissé au développeur

- Chemin exact du dossier CSV et son montage Docker.
- Code à 2 lettres du moyen de paiement.
- Noms des routes, `SaleOrigin` de la vente (le plus proche de LaBoutik).
- Découpage du programme du Pi.

## 8. Questions ouvertes

- Format réel du CSV (identifiant et solde) : à adapter quand il arrivera.
- Compte de contrepartie définitif : 471000 par défaut, à confirmer par le comptable.
