# CHANTIER-09 — État de la tireuse, carte gérant et étalonnage en une tirée

**Date :** 2026-12-14
**Statut :** CODÉ 2026-12-14, NON commité — SPEC v2 validée (sélecteur à 3 positions, contrôles sur `/controlvanne/kiosk/`, minuteur
du Pi), relue par Fable
**Migration :** Oui (`controlvanne` 0005), destructive sur les données de maintenance.
Aucune tireuse en production : on casse proprement, sans reprise des données de
maintenance.

---

## 1. Pourquoi

La maintenance et la calibration actuelles sont trop compliquées :

- une carte à part (`CarteMaintenance`) avec sa liste de tireuses, son produit, ses notes ;
- une calibration par « séries » : `?depuis=`, « Nouvelle série », polling toutes les 8 s,
  case « ignorer », moyenne de plusieurs versements, au moins 3 versements de ~50 cl ;
- la tireuse doit être désactivée pour calibrer ;
- le plafond d'un rinçage vaut le reste du fût : un rinçage s'arrête tout seul quand le fût
  est presque vide ;
- trois entrées de menu (cartes de maintenance, historique de maintenance, calibration).

Avec de la bière, personne ne fera 3 versements de 50 cl. Avec de l'eau, on n'étalonne pas
le vrai liquide (une turbine ne compte pas pareil l'eau et une bière gazeuse).

## 2. Ce qu'on veut (décisions du mainteneur, 2026-12-14)

1. **Un sélecteur à 3 positions par tireuse** remplace la case « En service » (`enabled`) :
   **En service / Rinçage / Maintenance**. Il se règle sur `/controlvanne/kiosk/` et dans la
   liste des tireuses de l'admin.
2. **La carte gérant remplace la carte de maintenance.** Une carte est « gérant » si le
   compte de la carte a un `ResponsableCaisse` avec `edit_mode=True` (« Mode gérant »).
   Pas de condition sur les points de vente du responsable.
3. **La carte ne change jamais l'état de la tireuse.** C'est le sélecteur qui décide de ce
   que fait la carte gérant (§3).
4. **Étalonnage en une tirée**, depuis `/controlvanne/kiosk/` (ordinateur ou téléphone de
   l'admin) : boutons 25, 33, 50 cl. Le Pi sert la dose et coupe. Le gérant lit le verre
   doseur et règle le volume lu avec « − volume + ». Le facteur est corrigé tout de suite.
5. **L'écran du Pi change de vue par WebSocket** (état de la tireuse, étalonnage).
6. **En service, la bière servie à la carte gérant sort du fût** et est enregistrée comme
   un article offert, motif dans `LigneArticle.metadata`. Au rinçage, rien n'est compté.
7. **Pas de plafond « reste du fût »** pour la carte gérant.
8. **Minuteur de 5 minutes** sur le Pi : sans débit pendant 5 min, la vanne se ferme
   (elle chauffe). Pour tous les services.
9. **Le menu de l'admin perd ses trois entrées** « Cartes de maintenance »,
   « Historique de maintenance », « Calibration ». Tout se fait sur une seule page :
   `/controlvanne/kiosk/`, avec une couleur par état.
10. Page et contrôles **réservés à l'admin du lieu** (`is_superuser or
    is_current_tenant_admin()`).

## 3. Les règles

### 3.1 Ce que fait chaque carte

| État de la tireuse | Carte client | Carte gérant | Écran du Pi au repos |
|---|---|---|---|
| **En service** | Service payant (inchangé) | **Offert** : vanne ouverte sans plafond, fût décrémenté, vente offerte, stock décrémenté. **Étalonnage** si une demande est active (§4) | Écran normal (vert) |
| **Rinçage** | Refus « Tireuse en rinçage » | **Rinçage** : vanne ouverte sans plafond, rien de compté (ni fût, ni vente, ni stock) | « Rinçage — posez une carte gérant » (orange) |
| **Maintenance** | Refus « Tireuse en maintenance » | Refus « Tireuse en maintenance » | « Tireuse en maintenance » (rouge), tout est verrouillé |

- « Sans plafond » = `allowed_ml = 0`. Le Pi lit déjà 0 comme « pas de limite »
  (`tibeer_controller.py:281`, simulateur `simu_pi.js:349`). La vanne coule tant que la
  carte est posée, dans la limite du minuteur (§6).
- **Un changement d'état vaut au badge suivant.** Le Pi n'écoute le serveur qu'à
  `authorize` : une tirée en cours finit avec le mode de sa session. L'écran pousse le
  nouvel état tout de suite, mais une session ouverte garde son écran. **Ce n'est pas le
  cas aujourd'hui** : `ecran_tireuse.js:84` fait passer `maintenance` avant `present`, et
  le snapshot d'une tireuse désactivée force `present: False` sans lire la session
  ouverte (`signals.py:113-122`, `consumers.py:233-242`). Le §5.5 corrige les deux.
- **L'étalonnage n'existe qu'en service.** Passer en Rinçage ou Maintenance annule la
  demande d'étalonnage en cours.

### 3.2 Le mode d'une session

`RfidSession.mode` : `CLIENT` / `OFFERT` / `RINCAGE` / `ETALONNAGE`.

| Effet | Condition |
|---|---|
| Argent : facture, solde lu/affiché, prix affiché, cache du solde | `mode == CLIENT` |
| Réservoir décrémenté | `mode in (CLIENT, OFFERT, ETALONNAGE)` |
| Article offert + stock | `mode in (OFFERT, ETALONNAGE)` |
| Volume « rincé » affiché | `mode == RINCAGE` |

Cette table remplace **tous** les tests sur `is_maintenance` de `viewsets.py` (`:264, 269,
382, 398, 1152, 1174`). Sans elle, `:1174` relirait le solde à chaque `pour_update` d'un
gérant (rien en cache pour lui), ancien Fedow compris, et `:269` afficherait un prix sur un
service offert.

### 3.3 Formule de l'étalonnage

```
nouveau_facteur = facteur_actuel × volume_mesuré_par_le_pi / volume_lu_sur_le_verre
```

On compare au volume **mesuré par le Pi** (`volume_delta_ml` reçu au `pour_end`), jamais à
la dose demandée.

Exemple : facteur 6,5, le Pi a mesuré 252 ml, le verre contient 240 ml →
6,5 × 252 / 240 = 6,825.

Une tirée donne environ ±3 % (lecture à ±1 cl sur 33 cl). Pour affiner : refaire un
étalonnage plus tard. Chaque correction part du dernier facteur.

**Biais connu, accepté :** au plafond, le Pi lit le volume puis ferme la vanne
(`tibeer_controller.py:280-288`). Ce qui coule pendant la fermeture est dans le verre, pas
dans la mesure : petit biais systématique (le facteur sort un peu trop bas).

## 4. L'étalonnage

### 4.1 L'état d'étalonnage se lit en base, pas dans les messages

L'écran est reconstruit par plusieurs chemins : `card_removed` sans session
(`viewsets.py:1046-1063`), reconnexion WebSocket (`consumers.py:255-274`), tout `save()` de
la tireuse (`signals.py:320`), refus (`viewsets.py:110-138`). Si l'état d'étalonnage n'était
que dans un message, le premier de ces chemins l'effacerait (le gérant retire toujours sa
carte avant de régler le volume).

Donc **une seule fonction** `etat_d_etalonnage(tireuse)` (dans `viewsets.py`, près de
`_construire_payload_session`) calcule l'état depuis la base. Les quatre constructeurs de
payload l'appellent et ajoutent `etalonnage`, `dose_ml` et `volume_mesure_ml` au payload.
Le panneau de contrôle (§5.4) l'appelle aussi.

Champs sur `TireuseBec` :
- `etalonnage_demande_ml` : `PositiveIntegerField(null=True)` — la dose demandée ;
- `etalonnage_demande_le` : `DateTimeField(null=True)` — l'heure de la demande.

Une demande est **active** si elle existe et a moins de **15 minutes**. Une demande
expirée vaut « pas de demande » (aucune tâche de nettoyage : on la lit comme absente, et le
prochain clic l'écrase).

`etat_d_etalonnage(tireuse)` renvoie, avec `derniere` = la dernière session `ETALONNAGE`
de la tireuse commencée après `etalonnage_demande_le`, **sans compter les sessions
fermées à 0 ml** (carte reposée puis retirée sans tirer : la mesure d'avant reste) :

| Situation | État |
|---|---|
| Pas de demande active | `None` (écran normal) |
| Demande active, pas de `derniere` | `"attente"` — « Étalonnage N cl : posez votre carte gérant » |
| `derniere` ouverte | `"service"` — volume servi / N cl |
| `derniere` terminée, volume > 0, sans volume lu | `"saisie"` — « Le Pi a mesuré X cl. Lisez le verre doseur » |

`etat_d_etalonnage` renvoie toujours `None` si la tireuse n'est pas en service.

L'étape `etalonnage` ne prend l'écran que **si aucune carte n'est posée, ou si la session
posée est en mode `ETALONNAGE`**. Un client qui se sert pendant une demande voit son
service normal (volume, solde), pas « posez votre carte gérant ». Ordre complet : §5.5.

### 4.2 Le déroulé, côté barman

L'ordre est **d'abord le bouton, ensuite la carte**. Le Pi n'apprend son plafond qu'au
badge (`authorize`).

1. L'admin ouvre `/controlvanne/kiosk/` (menu « Écran des tireuses », ou bouton
   au-dessus de la liste des tireuses de l'admin). Sous chaque tireuse : le sélecteur
   d'état et le panneau d'étalonnage.
2. Il clique « 25 cl » sur une tireuse en service. Le serveur écrit la demande (250,
   maintenant) par `.update()`, puis pousse l'état. L'écran du Pi affiche « Étalonnage
   25 cl : posez votre carte gérant ».
3. Il pose sa carte gérant (déjà posée : il la retire et la repose). `authorize` voit une
   demande active : session `ETALONNAGE`, `allowed_ml = 250`. **La demande n'est PAS
   effacée ici** : si le Pi relance `authorize` (réponse perdue `tibeer_controller.py:193-207`,
   carte non relue `:222-227`), le second appel trouve encore la demande et coupe aussi à
   250.
4. Le Pi sert, coupe à 250 ml mesurés, envoie `pour_end`. Le serveur ferme la session,
   décrémente le fût, enregistre l'article offert et le stock. L'état passe à `"saisie"` ;
   il reste affiché après le retrait de la carte.
5. Le panneau affiche « Le Pi a mesuré 25,2 cl » et le réglage **« − [25,2] cl + »**,
   prérempli avec le volume mesuré par le Pi, pas de 0,5 cl. Un `pour_end` perdu (session
   close au `card_removed` avec le dernier `pour_update`, jusqu'à 1 s de débit en moins) se
   voit comme un écart avec la dose.
6. Le barman règle le volume lu sur le verre (24 cl) et valide. Le serveur prend `derniere`
   et exige : terminée, volume > 0, sans volume lu. Sinon 422 (« Le service n'est pas
   terminé » / « Aucune tirée mesurée »). Il calcule, écrit le facteur et vide la demande
   **par `.update()`**, écrit le volume lu sur la session, puis pousse l'état (écran
   normal). Le panneau affiche « 6,5 → 6,825 (+5 %) ».
7. Le nouveau facteur part au Pi au badge suivant (inchangé : `calibration_factor` dans la
   réponse d'`authorize`).

- **Annuler** : vide la demande (`.update()`), pousse l'état.
- **Double validation** : la demande est vide après la première → 422, le facteur ne bouge
  pas deux fois.
- **Tirée ratée** (mousse, verre renversé) : le gérant repose sa carte, la demande est
  toujours active, nouvelle session `ETALONNAGE`, c'est elle que la validation prendra.
- **Carte client** posée pendant une demande : **refusée** (« Étalonnage en cours »), la demande
  reste. Décision du mainteneur au test (2026-12-14) : seule la carte gérant sert la dose.
- **Clic sans badge** : la demande expire au bout de 15 min, l'écran redevient normal à la
  prochaine reconstruction (badge, reconnexion).

## 5. Changements serveur

### 5.1 Modèles (`controlvanne/models.py`, migration 0005)

**Supprimés :**
- `TireuseBec.enabled` ;
- `CarteMaintenance` (et sa table) ;
- les proxys `SessionCalibration` et `HistoriqueMaintenance` ;
- sur `RfidSession` : `is_maintenance`, `is_calibration`, `carte_maintenance`,
  `produit_maintenance_snapshot`.

**Ajoutés :**
- `TireuseBec.etat` : `CharField` à choix `EN_SERVICE` / `RINCAGE` / `MAINTENANCE`, défaut
  `EN_SERVICE`. La migration recopie `enabled=True → EN_SERVICE`, `False → MAINTENANCE`
  avant de supprimer `enabled` (bases de dev et de test).
- `RfidSession.mode` (§3.2), défaut `CLIENT`.
- `TireuseBec.etalonnage_demande_ml` et `etalonnage_demande_le` (§4.1), non éditables dans
  le formulaire de l'admin.

**Gardés :** `RfidSession.volume_reel_ml`, `TireuseBec.flow_calibration_factor`.

En-tête du module (`models.py:9-13`) à mettre à jour.

**Usages de `enabled` à remplacer** (tous cassent en `TypeError` ou `FieldError` à la
suppression du champ) : `consumers.py:233`, `signals.py:113`,
`viewsets.py:641` (clé `enabled` de la réponse au ping, que le Pi ne lit pas : remplacée
par `etat`), `752, 781, 1052-1057, 1460`, `admin.py:247-282`,
`partial/tireuse_ecran.html:32`, `partial/tireuse_vignette.html:26`,
`partial/etapes/maintenance.html:8`,
`Administration/management/commands/preparer_banc_de_charge.py:573`,
`benchmark/pi_simule/preparer.py:77`, et les tests (§7).

### 5.2 `authorize` (`controlvanne/viewsets.py`)

Remplacer la branche maintenance (`viewsets.py:733-831`) :

1. Après la lecture de la carte : `responsable = responsable_de_la_carte(carte)`
   (`laboutik/models.py:1177`). Carte gérant = `responsable is not None and
   responsable.edit_mode`.
2. `etat == MAINTENANCE` → refus pour toutes les cartes.
3. `etat == RINCAGE` → carte gérant : session `RINCAGE`, `allowed_ml = 0` ; sinon refus.
4. `etat == EN_SERVICE` :
   - carte gérant + demande active → `ETALONNAGE`, `allowed_ml = etalonnage_demande_ml` ;
   - carte gérant sinon → `OFFERT`, `allowed_ml = 0` ;
   - carte client → inchangé.
5. La réponse au Pi garde les clés `authorized`, `session_id`, `allowed_ml`,
   `liquid_label`, `calibration_factor`, `message`. La clé `is_maintenance` disparaît (le Pi
   ne la lit pas : vérifié dans `controlvanne/Pi/`).

### 5.3 Clôture et enregistrement (`viewsets.py` + `billing.py`)

`_cloturer_session_et_facturer` :
- `CLIENT` : inchangé (réservoir + facture).
- `OFFERT` et `ETALONNAGE` : réservoir décrémenté, puis
  `enregistrer_tirage_offert(session, tireuse, volume_ml)` (nouveau, `billing.py`) si le
  volume > 0 et qu'un fût est branché.
- `RINCAGE` : ni réservoir, ni vente, ni stock.

`enregistrer_tirage_offert` reprend la structure de `facturer_tirage`, **sans débit
d'argent, avec trois différences obligatoires** :
1. **Quantité = volume servi, sans plafonnement.** `facturer_tirage` prend
   `min(servi, session.allowed_ml_session)` (`billing.py:516-518`) : avec un plafond à 0, la
   quantité serait 0, et la ligne ne serait ni offerte ni comptée.
2. **Fût sans tarif au litre** (`prix_obj` vaut `None`, `billing.py:695`) : réservoir
   décrémenté, **pas de vente**, un `logger.warning`. Le client est protégé par le refus
   « Prix non configuré » (`viewsets.py:877`), pas le gérant : sans ce test, `prix_obj.prix`
   plante dans l'atomic de clôture, la session ne se ferme jamais, et chaque événement
   suivant répond 500.
3. **Étapes explicites reprises** : `ouvrir_vente(origine=TIREUSE, nature=VENTE,
   point_de_vente, operateur=gérant, client=gérant, carte)` → `ajouter_article(fût, litres
   servis, prix au litre, offert_en_totalite=True, …)` (le service pose lui-même la source
   `OFFRIR` et le règlement FREE, `services_vente.py:518-534`, `605-610`) →
   `encaisser_vente` → `StockService.decrementer_pour_vente` et `session.ligne_article`,
   comme `billing.py:813` et `:830-854`. Le stock n'est PAS décrémenté par
   `ajouter_article` ni par `encaisser_vente`.

La ligne porte le produit du fût, entièrement offerte, avec
`metadata={"motif": "offert_gerant"}` ou `{"motif": "etalonnage"}`.

### 5.4 Contrôles sur `/controlvanne/kiosk/` (remplace `calibration_views.py` et `templates/calibration/`)

**`/controlvanne/kiosk/` est une page d'admin** (le Pi n'ouvre que la page d'une tireuse,
`Pi/main.py:107`). Elle montre **toutes les tireuses**, quel que soit leur état
(aujourd'hui `filter(enabled=True)`, `viewsets.py:1460`), avec les contrôles. Elle est
**réservée à l'admin du lieu**, avec la même règle que les routes du panneau
(`_refuser_si_pas_admin_du_lieu`) : la session kiosk d'un Pi n'y entre plus (relecture
Fable du code, 2026-12-14).

Elle charge HTMX : `base_tireuse.html` ne charge aucun script et ne pose pas de
`hx-headers` (`:26`, `:29`). `kiosk_list.html` ajoute `django_htmx/htmx.min.js` (2.0.7,
comme `calibration/page.html:36`), le jeton CSRF (`hx-headers` sur `<body>`) et le
listener des 422.

Dans chaque vignette (`<article class="vignette">`), un partial
`partial/panneau_gerant.html` (HTMX, rendu serveur). Le panneau est **dans** l'article
(pour `from:closest article`), et ne porte ni `data-tireuse-uuid` ni `data-etat`
(`ecran_tireuse.js:107` les cherche).

1. **Sélecteur d'état** : trois boutons « En service » (vert), « Rinçage » (orange),
   « Maintenance » (rouge), celui de l'état courant enfoncé (`aria-pressed`). La pastille
   d'état de la vignette prend la même couleur.
2. **Étalonnage** (seulement en service), selon `etat_d_etalonnage` :
   - `None` : facteur actuel + boutons 25 / 33 / 50 cl ;
   - `"attente"` : « Posez votre carte gérant sur la tireuse » + « Annuler » ;
   - `"service"` : « Service en cours… » ;
   - `"saisie"` : « Le Pi a mesuré X cl », « − [X] cl + », « Valider », « Annuler » ;
   - après validation : « 6,5 → 6,825 (+5 %) ».

Nouveau fichier `controlvanne/controles_tireuse_views.py` (l'ancien `calibration_views.py`
est supprimé). La fonction `_refuser_si_pas_admin_du_lieu` (`calibration_views.py:142`) y
est **déplacée**. Toutes les routes : admin du lieu seul, réponse = le panneau re-rendu
(`hx-target` = le panneau, `hx-swap="outerHTML"`).

| Route | Méthode | Rôle |
|---|---|---|
| `kiosk/<uuid>/panneau/` | GET | Re-rend le panneau |
| `kiosk/<uuid>/etat/` | POST `etat` | Change l'état ; hors service, vide aussi la demande |
| `kiosk/<uuid>/etalonnage/demander/` | POST `dose_ml` ∈ {250, 330, 500} | Écrit la demande ; 422 si pas en service |
| `kiosk/<uuid>/etalonnage/annuler/` | POST | Vide la demande |
| `kiosk/<uuid>/etalonnage/saisir/` | POST `volume_lu_cl` | Calcule et applique ; 422 sinon (§4.2, étape 6) |

Toutes les écritures sur `TireuseBec` passent par `.update()` puis une poussée explicite de
l'état (comme le ping, `viewsets.py:629`) : un `save()` relance `post_save`, qui pousse
aussi. Deux poussées pour une action sont inutiles.

**Rafraîchir le panneau quand le Pi avance** : le WebSocket `/ws/rfid/all/` reçoit déjà
tous les payloads (`groupes_ws.py:97-102`). `ecran_tireuse.js` émet un événement
`tireuse-panneau` sur la vignette dans deux cas seulement :
- `payload.etalonnage` passe à `"service"` ou à `"saisie"` (le Pi a avancé) ;
- `payload.etat_tireuse` change (changement fait ailleurs, par exemple par `list_editable`
  dans l'admin).

Le panneau porte `hx-get=".../panneau/" hx-trigger="tireuse-panneau from:closest article"`
(valide en htmx 2). Pas de polling. L'événement ne part **pas** quand l'étalonnage
redevient vide : sinon le GET re-rendrait les boutons par-dessus le résultat
« 6,5 → 6,825 » renvoyé par la validation.

Validation par des `serializers.Serializer` (état parmi les 3 ; dose parmi les 3 ; volume
de 1 à 200 cl, virgule acceptée). Réponses 422 swappées (listener `htmx:beforeSwap`, repris
de la page de calibration actuelle). La page `kiosk_list.html` porte le jeton CSRF
(`hx-headers` sur `<body>` de `base_tireuse.html`) et charge HTMX, si ce n'est pas déjà le
cas.

**En DEMO**, `kiosk_detail.html` garde son simulateur : on y badge la carte gérant (§7,
E2E).

Fichiers touchés en plus : `controlvanne/urls.py:29-49` (imports et routes),
`controlvanne/admin.py:379` (`calibration_url`, retiré),
`templates/admin/controlvanne/tireusebec_before.html:23-30` (« Étalonner le débitmètre »
retiré), `templates/base.html` (ne servait qu'à la calibration : supprimé si plus rien ne
l'étend).

### 5.5 Écran du Pi (`ecran_tireuse.js`, `partial/etapes/`)

- Le payload remplace le booléen `maintenance` par **`etat_tireuse`**
  (`"service"` / `"rincage"` / `"maintenance"`) et ajoute **`mode`** de la session
  (`CLIENT` / `OFFERT` / `RINCAGE` / `ETALONNAGE`, absent sans session). `ws_payloads.py` :
  ajouter aussi `etalonnage` (str ou absent), `dose_ml`, `volume_mesure_ml`,
  `carte_a_retirer` (§6).
- **Un seul snapshot** (`_snapshot_for_bec`, `signals.py:110`, et celui de
  `consumers.py:233-242`) pour les trois états : il lit toujours la session ouverte et
  ajoute `etat_tireuse`. `_construire_payload_session` porte aussi `etat_tireuse` à chaque
  message : la mémoire du JS (`tireuse.en_maintenance`, réécrite à chaque message, `:157`)
  devient `tireuse.etat_tireuse`.
- **Ordre de `choisirEtat`** (`ecran_tireuse.js:83-93`) :
  1. `refus` ;
  2. carte posée, selon `mode` : `etalonnage` (mode `ETALONNAGE`), `rincage` (mode
     `RINCAGE`, avec volume rincé), sinon `service` / `tirage` (`OFFERT` : « Service
     gérant — offert », sans solde ni prix) ;
  3. `carte_a_retirer` : « Retirez la carte » (§6) ;
  4. `fin` (inchangé) ;
  5. repos : `etalonnage` si l'état d'étalonnage n'est pas vide, sinon selon
     `etat_tireuse` : `veille`, `rincage`, `maintenance`.
- Étapes : `veille` (en service), **`rincage`** (nouvelle : « Rinçage — posez une carte
  gérant » au repos, volume rincé pendant la session), `maintenance` (« Tireuse en
  maintenance », plus de volume), **`etalonnage`** (nouvelle : vues `"attente"`,
  `"service"`, `"saisie"`), **`retirer`** (nouvelle : « Vanne fermée. Retirez la carte »).
  L'actuelle `etapes/maintenance.html` est coupée en deux. Inclusions dans
  `tireuse_ecran.html:36-39`.
- Vignette : la pastille n'a que 6 libellés (`tireuse_vignette.html:36-41`) et le CSS
  n'affiche que 6 états (`tireuse.css:278-283`, `:1019-1028`) : ajouter `rincage`,
  `etalonnage`, `retirer`, et les sélecteurs `stage--*` correspondants.
- `tireuse.css` : couleur de la pastille d'état par `data-etat` (vert / orange / rouge),
  sans liseré ni fond teinté décoratif.

### 5.6 Admin et menu

**Liste des tireuses** (`TireuseBecAdmin`) : `list_editable = ("fut_actif", "etat")` à la
place de `enabled`, `list_filter` sur `etat`. Un `list_before_template`
(`admin/controlvanne/tireusebec_list_before.html`) affiche **au-dessus de la liste** un
bouton « Gérer les tireuses (rinçage, maintenance, étalonnage) » vers
`/controlvanne/kiosk/`.

**Supprimés** : `CarteMaintenanceAdmin`, `HistoriqueMaintenanceAdmin` (+ export CSV
`admin.py:814`), `SessionCalibrationAdmin`.

**Menu** (`Administration/admin/dashboard.py`) : le groupe tireuses garde « Écran public des
tireuses », « Taps », « Keg products », « Historique des tirages », « Server
configuration ». Retirés : blocs 821-828 (Maintenance cards) et 844-859 (Maintenance
history, Calibration), descriptions 1595, 1598, 1602, permissions 1674, 1677, 1681.

`HistoriqueTireuseAdmin` (`admin.py:664`, « Historique des tirages ») montre **tous les
modes**, avec une colonne et un filtre `mode` : c'est la seule trace des rinçages (ils ne
font ni vente ni stock). `RfidSessionAdmin` affiche et filtre `mode`.

## 6. Le Pi : minuteur d'inactivité

Seule modification du Pi (`controlvanne/Pi/controllers/tibeer_controller.py`) :

- Constante `DELAI_SANS_DEBIT_AVANT_FERMETURE_S = 300`.
- `self.dernier_debit_ts` et `self.dernier_volume_vu_ml` : posés à l'ouverture de la vanne.
  À chaque tour, si le volume servi dépasse `dernier_volume_vu_ml`, les deux sont remis à
  jour.
- Nouvelle méthode `_fermer_si_inactif(now)`, appelée à chaque tour de service **après**
  `_fermer_si_plafond_atteint()`, et seulement si `is_serving` est encore vrai (le plafond
  a pu fermer la vanne dans le même tour). Si `now - dernier_debit_ts >= 300` : fermer la
  vanne, `is_serving = False`, déposer `pour_end` avec le volume servi et
  `carte_a_retirer: true`, journaliser le motif. L'envoyeur
  (`envoyeur_d_evenements.py:57`) et `backend_client.py:197` acceptent ce champ en plus.
- La carte restée posée ne rouvre pas la vanne tant qu'elle n'a pas été retirée
  (`run()`, `tibeer_controller.py:146-158`). Au retrait, `card_removed` ne renvoie pas de
  second `pour_end` (`_handle_card_removal`). Le serveur ferme la session au `pour_end`,
  sans double facture (verrou `viewsets.py:345-355`) ; un `pour_end` perdu est clos au
  `card_removed` avec le dernier volume (`:368-370`).
- Écran : sans le drapeau, la fin n'apparaît que si du volume a été servi
  (`ecran_tireuse.js:91`), et seulement 6 s (`DELAI_RETOUR_APRES_FIN_MS`, `:37`). Le serveur
  recopie `carte_a_retirer` dans le payload ; l'étape `retirer` reste affichée jusqu'au
  `card_removed`, qui remet l'écran au repos (`viewsets.py:1046-1062`).
- Pour tous les modes (client, offert, rinçage, étalonnage). L'état de la tireuse ne change
  pas tout seul : remettre en service après un rinçage reste un geste de l'admin.
- `simu_pi.js` (DEMO) : pas de minuteur (le simulateur ne chauffe pas).

Ne changent pas : la lecture d'`allowed_ml` (0 = sans limite), de `calibration_factor` à
chaque badge, l'envoyeur d'événements.

## 7. Tests

**Supprimés :** `test_controlvanne_admin_carte_maintenance.py` ; dans
`test_controlvanne_ecran_calibration.py`, les tests 08 à 14 et 19-20 et la fixture
`tireuse_calibration` (`:151-185`), en-tête du fichier corrigé ;
`test_controlvanne_facturation_lot2.py::test_08_carte_maintenance_limitee_a_une_autre_tireuse`.

**À adapter :** `test_controlvanne_models.py::test_08_authorize_carte_maintenance` et
`:57, 96, 269-307, 477-497` (`enabled`) ; `test_controlvanne_ws.py:54`,
`test_controlvanne_facturation_lot2.py:425`, `test_controlvanne_billing.py:170`,
`test_controlvanne_review_fixes.py:150, 341`, `test_controlvanne_ecran_calibration.py:100,
425`, `test_tireuse_ancien_fedow.py:326`, `test_stock_desactivation.py:501` (`enabled`) ;
`test_controlvanne_api.py:109, 282, 383` (`data["tireuse"]["enabled"]` du ping) ;
`test_controlvanne_api.py:485` (`data["is_maintenance"]`) ;
`test_controlvanne_facturation_lot2.py:226` (`is_maintenance=False`) ;
`test_controlvanne_pi_controleur.py:201` (clé morte dans un faux
`authorize`) ; `test_admin_sidebar_kiosk_tireuses.py:127-129` ;
`test_admin_filtre_produit_liste_deroulante.py:124-125`.

**Nouveaux** (`tests/pytest/test_controlvanne_carte_gerant.py`) :
1. carte gérant, tireuse en service → `OFFERT`, `allowed_ml = 0` ;
2. carte gérant, tireuse en rinçage → `RINCAGE`, `allowed_ml = 0` ;
3. carte client, tireuse en rinçage → refus ;
4. carte gérant et carte client, tireuse en maintenance → refus toutes les deux ;
5. carte d'un responsable SANS `edit_mode` → traitée comme un client ;
6. `pour_end` `OFFERT` 400 ml → réservoir −400, une vente réglée, une ligne de 0,4 L
   entièrement offerte (source `OFFRIR`, motif dans `metadata`), stock décrémenté, aucun
   débit d'argent ;
7. `pour_end` `OFFERT` sur un fût sans tarif au litre → session fermée, réservoir
   décrémenté, aucune vente, pas d'exception ;
8. `pour_end` `RINCAGE` → réservoir et stock inchangés, aucune vente ;
9. `pour_update` `OFFERT` → aucune lecture de solde (mock de la lecture : jamais appelé) ;
10. demande 250 puis badge gérant → `ETALONNAGE`, `allowed_ml = 250` ; second `authorize`
    de la même carte → encore 250 ;
11. demande puis badge client → refus, demande gardée ;
12. demande de plus de 15 min puis badge gérant → `OFFERT` ;
13. saisie 24 cl après un `pour_end` de 252 ml, facteur 6,5 → 6,825, demande vidée ;
14. seconde saisie → 422, facteur inchangé ;
15. saisie avant `pour_end`, ou après une session à 0 ml → 422, facteur inchangé ;
16. `etat_d_etalonnage` : `attente` / `service` / `saisie` / `None` selon le tableau §4.1,
    et le payload de `card_removed` sans session porte `etalonnage="saisie"` ;
17. demande sur une tireuse en rinçage ou en maintenance → 422 ; passage en rinçage → demande
    vidée ;
18. contrôles : visiteur → connexion, admin d'un autre lieu → 403 ; la liste montre les
    tireuses en maintenance ;
19. Pi (`test_controlvanne_pi_controleur.py`) : 300 s sans débit → vanne fermée, `pour_end`
    déposé avec `carte_a_retirer`, carte toujours posée → vanne non rouverte ; un débit à
    299 s repousse la fermeture ;
20. snapshot d'une tireuse passée en rinçage pendant une session ouverte → `present` vrai,
    `mode` et `etat_tireuse` présents ; payload de `pour_update` d'un client pendant une
    demande d'étalonnage → `mode="CLIENT"`.

Chaque test est vu échouer sur une mutation volontaire avant d'être livré.

**E2E** (Playwright, DEMO) : ajouter la carte `DEMO_TAGID_CM` (déjà `edit_mode=True`,
`create_test_pos_data.py:1419`) aux `demo_tags` (`viewsets.py:1511-1516`). Scénario :
sur `/controlvanne/kiosk/`, clic 25 cl → panneau « posez votre carte » ; sur
`kiosk/<uuid>/`, badge gérant au simulateur puis retrait → écran « saisie » toujours là ;
retour à la page de gestion → « − + », valider → nouveau facteur affiché et qui reste,
écran normal. Second scénario : sélecteur « Maintenance » → pastille rouge, badge client
refusé. Troisième : badge client pendant une demande → écran de service normal.
Détail connu : `simu_pi.js:271` affiche « NaN € » sans `solde_centimes` (à corriger pour la
carte gérant).

## 8. Documentation

- `controlvanne/README.md` : sections maintenance (tableau carte client / carte
  maintenance) et calibration réécrites ; minuteur de 5 min.
- `controlvanne/Pi/README.md` et `tireuses-FAQ.md` : minuteur.
- `CHANGELOG/2026-12-14-tireuse-carte-gerant-etalonnage.md`.
- `TECH_DOC/SESSIONS/CONTROLVANNE/INDEX.md` : ligne CHANTIER-09 ; la « simplification
  calibration » des PRs déférées de Mike est close par ce chantier.
- Chaînes traduisibles nouvelles : à signaler au mainteneur (pas de `makemessages`).

## 9. Questions tranchées (mainteneur, 2026-12-14)

- **Article offert** : la ligne porte le produit du fût, entièrement offerte, motif dans
  `LigneArticle.metadata`.
- **Accès** : admin du lieu seul.
- **Sélecteur à 3 positions** plutôt qu'un booléen « rinçage / offert » à côté
  d'`enabled` : avec le booléen, une carte client posée pendant un rinçage aurait tiré (et
  payé) le produit de nettoyage.
- **Menu** : les trois entrées de maintenance et de calibration disparaissent ; tout se fait
  sur `/controlvanne/kiosk/`, une couleur par état.
- **Minuteur** : côté Pi, pour tous les services ; l'état de la tireuse ne bouge pas tout
  seul.

- **Écran en JSON, panneau en HTMX** : l'écran du Pi garde ses messages JSON par
  WebSocket (`ecran_tireuse.js`), le Pi en dépend. Seul le panneau de l'admin passe par
  HTMX.

**Pour plus tard (hors chantier)** : rendre l'écran cohérent avec le reste du projet, en
poussant du HTML par le WebSocket (extension `ws` de htmx 2) à la place du JSON lu par
`ecran_tireuse.js`. À prototyper et tester sur un Pi réel avant d'en faire un chantier.

## 10. Non vérifié

- Bruit du débitmètre vanne ouverte : des impulsions parasites repousseraient le minuteur
  (matériel).
- GET du panneau et POST d'un bouton qui se croisent : raisonné, non testé.

- Rendu réel des étapes (`tireuse.css`, `partial/etapes/*.html`), étape `service` sans solde.
- Place du panneau dans la grille `tireuses-grille` sur un petit écran (téléphone).
- Effet d'une vente TIREUSE entièrement offerte (opérateur = client = gérant) dans les
  rapports et clôtures de caisse ; signaux de `LigneArticle` sur une ligne à total net 0.
- Temps de fermeture de la vanne (ampleur du biais du §3.3).
- `benchmark/pi_simule/` au-delà d'une recherche de motifs.
