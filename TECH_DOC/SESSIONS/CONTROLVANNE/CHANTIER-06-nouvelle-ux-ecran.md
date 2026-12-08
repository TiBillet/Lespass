# CHANTIER 06 — Nouvelle UX de l'écran de la tireuse

**Statut :** ✅ CODÉ le 2026-12-08, non commité. Voir `CHANGELOG/2026-12-08-tireuse-nouvelle-ux.md`.
Relue par Fable le 2026-12-08 : les corrections retenues sont dans la section 11.
**Source de la maquette :** dépôt `Brann-E/tibillet-tireuse`, dossier `tireuses-non-tactile/`,
commit `3d8853c` du 2026-11-19 (« Version sans contact : écrans de veille et de service refaits »).
Le code appartient à la coopérative : Brann est salarié, la maquette est une commande.
**Comparaison détaillée :** rapport d'agent du 2026-12-08 (hors dépôt). Les points utiles sont repris ici.

---

## 1. Point de départ

L'écran actuel de Lespass reprend **déjà la première version** de cette maquette (commit `a4c010c`
du dépôt de Brann, intégrée dans Lespass le 2026-09-26 : `CHANGELOG/2026-09-26-controlvanne-ecran-tireuse-sans-contact.md`).
Les classes (`beer-card`, `serve2`, `card-chip`, `step-line`) et les polices sont les mêmes.

**Ce chantier intègre seulement ce qui a changé entre la v1 et la v2 de la maquette.** On ne remplace
pas le CSS de Lespass par celui de la maquette : la maquette a une taille fixe de 1280×800, charge
Google Fonts et n'a ni les écrans refus, maintenance et liste, ni l'i18n, ni les `data-testid`.

### Ce que change la v2 de la maquette

1. **Veille :** le prix devient une liste « 25 cl / 50 cl / 1 L », avec des points fins entre la
   contenance et le prix. Les blocs ont des écarts égaux.
2. **Service :**
   - le verre disparaît ;
   - le bandeau « Prix / Solde / Soit N verres » disparaît ;
   - une boîte **Départ / Servi (cl et €) / Reste** apparaît à droite ;
   - la liste de prix est rappelée sous le prénom ;
   - le mot « Bonjour » disparaît.
3. **Étapes :** les étapes 1, 2 et 3 s'allument une par une, à 1 s d'écart. L'étape 4 s'allume
   1 s après le début du tirage. Une étape allumée le reste.
4. **« Santé ! » :** la colonne de gauche passe en « Santé ! Merci Camille, à bientôt. ». La boîte de
   droite ne bouge pas.

---

## 2. Décisions (mainteneur, 2026-12-08)

**D-1 — Aucun signal « manette relevée ».** Le seul signal de fin est le **retrait de la carte**.
L'écoulement ne permet pas de deviner la fin : la bière mousse, le client discute. Le client doit
pouvoir se resservir dans la foulée, carte posée, sans rien faire. Le serveur ne cherche donc **pas**
à détecter un arrêt du débit. Le Pi ne change pas.

**D-2 — « Santé » et le bilan ne font qu'un écran.** Dans la maquette, « Santé » s'affiche carte
posée, puis le retrait ramène tout de suite à l'accueil. Sans signal « manette relevée », le client ne
verrait jamais « Santé ». On fusionne donc :
- **carte posée** : écran de service, étapes à gauche, Départ / Servi / Reste à droite ;
- **carte retirée** : le même écran. La colonne de gauche passe en « Santé ! Merci Camille, à
  bientôt. ». La boîte de droite montre les **montants réels** : le montant débité et le solde
  restant, reçus avec `pour_end`. L'écran revient à l'accueil après 6 s.
- La phrase « N'oubliez pas votre carte » de la maquette est retirée : la carte est déjà retirée.

**D-3 — Contenances indicatives.** 25 cl est un demi, 50 cl une pinte. Le **prix au litre** est la
référence et doit rester bien visible. Ce sont les seules contenances : pas de réglage par lieu.

**D-4 — Police Sonder Sans gardée pour l'instant.** Sa licence est à vérifier auprès de Brann
(probablement la famille Sonder d'Andrew Herndon, licence web payante). Hors de ce chantier.

**D-6 — Pas d'import de l'historique du dépôt de Brann.** Le commit `3d8853c` porte une ligne
`Co-Authored-By: Claude`. On ne fusionne pas son dépôt : le delta est réécrit dans les fichiers de
Lespass (section 4). Brann est crédité par :
- un en-tête dans `tireuse.css` et dans le fichier `CHANGELOG/` (« Maquette : Brann, dépôt
  Brann-E/tibillet-tireuse, commit 3d8853c ») ;
- une ligne `Co-authored-by: Brann <adresse GitHub de Brann>` dans le message du commit, ajoutée par
  le mainteneur. Aucune mention de Claude.

**D-5 — Responsive soigné.** L'écran doit être bon sur un écran 7 pouces de Raspberry Pi comme sur
un écran 1920×1080. Voir section 5.

---

## 3. États de l'écran

| `data-etat` | Quand | Ce qui est affiché |
|---|---|---|
| `veille` | personne | fiche de la bière, liste de prix, « Présentez votre carte » |
| `service` | carte acceptée, rien versé | écran de service, étapes 1, 2 et 3 qui s'allument une par une |
| `tirage` | volume servi > 0 | écran de service, étapes 1 à 3 allumées, 4 allumée 1 s après |
| `fin` | session close avec de la bière servie : carte retirée, **ou plafond atteint carte encore posée** (le Pi envoie `pour_end`) | écran de service, colonne de gauche en « Santé », montants réels (Reste ≈ 0 au plafond) |
| `refus` | carte refusée | inchangé |
| `maintenance` | tireuse hors service ou rinçage | inchangé |

- `choisirEtat()` (`ecran_tireuse.js`) ne change pas. Une carte retirée sans bière servie revient
  directement en veille, comme aujourd'hui.
- Une nouvelle carte posée pendant `fin` passe tout de suite, comme aujourd'hui.
- Le volume d'une session s'additionne : se resservir carte posée reste en `tirage`, et Servi
  continue de monter.

---

## 4. Ce qu'on change

### 4.1 Serveur — pas de migration, pas de changement du Pi

**S-1 — Prix d'une pinte.** Ajouter `TireuseBec.prix_pinte_50cl`, sur le modèle de
`prix_verre_25cl` (`controlvanne/models.py:297`). Une propriété : les gabarits Django ne savent pas
multiplier.

**S-2 — Solde de départ dans les messages WebSocket.** Nouveau champ `solde_depart_affiche`
(« 15,00 € »), formaté par le serveur avec `formater_euros`. Le JS ne fait **aucun** calcul d'argent.
- Valeur : le solde lu à l'`authorize`. Il est déjà gardé en cache (`_cle_de_cache_du_solde`,
  `viewsets.py`).
- Envoyé par : `authorize` (valeur directe), `pour_start` et `pour_update` (lecture du cache, déjà
  faite par `pour_update`), `pour_end` et `card_removed` (lecture du cache **avant** son effacement).
- Ajouter un paramètre `solde_depart_centimes` à `_construire_payload_session`.
- Documenter le champ dans `controlvanne/ws_payloads.py`.

**S-3 — Montants de la boîte de droite.** Rien à ajouter : ils existent déjà.
- **Servi en cl** : `volume_ml`.
- **Servi en €** : `prix_servi_affiche`. Pendant le service, il est estimé avec la formule de la
  facture. À la fin, c'est le montant **réellement facturé**.
- **Reste** : `solde_affiche`. Pendant le service, c'est une estimation (solde de départ moins le prix
  servi). À la fin, c'est le **solde réel**, relu après la facture.

**S-4 — `nombre_verres`.** Il n'est plus affiché sur l'écran d'une tireuse. Le champ reste dans le
message (tests existants, aucun coût). Le JS ne l'écrit plus. Sa suppression est hors chantier.

**Connu, sans correctif :** après une reconnexion du WebSocket en plein service, le message initial
(`consumers.py`, `_construire_payload_initial`) n'a pas les soldes. Départ et Reste affichent « — »
jusqu'au `pour_update` suivant, soit 1 s au plus.

### 4.2 Gabarits

**G-1 — Nouveau partiel `partial/biere_liste_prix.html`.** Trois lignes : 25 cl, 50 cl, 1 L.
- Liste `<ul>` avec `aria-label` (« Prix »). Points fins décoratifs en `aria-hidden="true"`.
- Prix au format `floatformat:"-2"` : « 3,75 € », « 7,50 € », « 15 € ».
- Le prix au litre reste lisible et repérable (D-3). Mise en avant à régler au rendu (graisse ou
  couleur d'accent) ; en cas de doute, garder le style de la maquette.
- Rien n'est affiché si le fût n'a pas de prix (même règle que `biere_prix.html`).
- `data-testid="tireuse-liste-prix"`.
- Inclus par `etapes/veille.html` et par la puce de la carte dans `etapes/service.html`.

**G-2 — `biere_prix.html` reste**, pour la vignette de la page liste (une seule ligne, place
réduite).

**G-3 — `etapes/veille.html` :** la liste de prix remplace `biere_prix.html`. Écarts égaux entre
pastilles, description, prix et « Présentez votre carte » (maquette : `--nt-block-gap`).

**G-4 — `etapes/service.html` :**
- En-tête : nom de la bière et pastilles à gauche. À droite, la puce : prénom, « carte ·· 4F2A »,
  liste de prix. « Bonjour » est retiré.
- Bandeau `card-facts` retiré (de cet écran seulement : la vignette le garde).
- Verre et volume « / 50 cl » retirés.
- Colonne de gauche, deux blocs superposés :
  - le guide « Je me sers » et les 4 étapes (inchangés) ;
  - le bloc « Santé » : « Santé ! » puis « Merci Camille, à bientôt. ». Il porte
    `aria-live="polite"` et `data-testid="tireuse-sante"`.
- Colonne de droite, la boîte de compte :
  - Départ : `data-champ="solde-depart"`, `data-testid="tireuse-solde-depart"` ;
  - Servi : `data-champ="volume-cl"` (`tireuse-servi-cl`) et `data-champ="prix-servi"`
    (`tireuse-servi-prix`), sur fond d'accent ;
  - Reste : `data-champ="solde"` (`tireuse-reste`).
  - **Pas** d'`aria-live` sur cette boîte : les valeurs changent chaque seconde.

**G-5 — Écran de fin.** La section `etapes/service.html` est visible pour `service`, `tirage` **et**
`fin`. `etapes/fin.html` est supprimé, ainsi que son `include` dans `tireuse_ecran.html`. Le
commentaire d'en-tête de `tireuse_ecran.html` est mis à jour.

**G-6 — Prénom absent (carte anonyme).** « Merci, à bientôt. » et une puce sans nom. On garde la
règle CSS actuelle `[data-champ="prenom"]:empty` (`tireuse.css:517-518`) qui gère l'espace.

### 4.3 CSS — `tireuse.css`

- **Retirer** : le verre (`.glass-block`, `.serve__glass`, `.serve__liquid`, `.serve2__readout`),
  l'allumage actuel des étapes (`tireuse.css:611-627`), les styles de `fin` devenus inutiles.
- **Ajouter** : `.price-list`, la boîte de compte, le bloc « Santé ». Toutes les tailles en
  `--tireuse-u` avec un plancher en px, comme le reste du fichier. Aucune taille en px fixe reprise
  de la maquette (`--nt-price-chip-drop: 6.4px`, etc.).
- **Garder** `.card-facts` et `.card-fact` : la vignette de la liste les utilise.
- **Chiffres stables** : `font-variant-numeric: tabular-nums` et une largeur minimale sur les valeurs
  de la boîte. Sinon la boîte bouge à chaque `pour_update`.
- **Étapes en CSS pur, sans JS :**
  - `service` : 1, 2 et 3 s'allument à 1 s, 2 s et 3 s (`animation` avec `animation-delay` et
    `animation-fill-mode: forwards`) ;
  - `tirage` : 1, 2 et 3 allumées tout de suite, 4 allumée après 1 s ;
  - `fin` : le guide est caché, le bloc « Santé » prend sa place, sans faire bouger la mise en page ;
  - `prefers-reduced-motion` : tout s'allume sans délai (règle déjà présente vers `tireuse.css:1148`).
  - Ça marche parce qu'on ne revient jamais de `tirage` à `service` dans une session : le volume ne
    redescend pas.
- **Couleur d'accent sur « Servi »** : texte blanc sur l'accent, comme la case « Solde » actuelle.
  Le contraste faible des accents clairs est connu (`CHANGELOG/2026-10-03-palette-letireuz-tireuses.md`)
  et reste hors chantier.
- **Animations** : pas d'animation infinie ajoutée. L'icône qui pulse reste seulement en veille. Pas de
  `filter`, `blur`, `backdrop-filter` : Chromium dessine sans carte graphique sur le Pi.
- Monter `tireuse.css?v=6` à `?v=7` dans `base_tireuse.html`.

### 4.4 JS — `ecran_tireuse.js`

- Retirer `VOLUME_VERRE_PLEIN_ML` et la variable `--remplissage-verre`.
- Écrire `solde-depart` depuis `solde_depart_affiche`.
- Ne plus écrire `verres`.
- `revenirAuRepos()` efface aussi `solde-depart`.
- Le reste ne change pas : `choisirEtat()`, le minuteur de 6 s, la reconnexion.
- Mettre à jour l'en-tête du fichier (il cite `--remplissage-verre`).
- Monter `ecran_tireuse.js?v=7` à `?v=8` dans `kiosk_detail.html` et `kiosk_list.html`.

### 4.5 Ce qui ne change pas

La page liste et ses vignettes, les écrans refus, maintenance et « Aucun fût branché », le pied de
page, le bandeau de connexion, le simulateur DEMO (`simu_pi.js`), les calculs d'argent du serveur, le
client Pi.

---

## 5. Responsive

### 5.1 Écrans visés

| Écran | Taille | Remarque |
|---|---|---|
| Écran officiel Raspberry Pi 7" (v1) | 800×480 | le plus contraignant |
| Écrans 7" courants | 1024×600 | |
| Raspberry Pi Touch Display 2 (7") en paysage | 1280×720 | 16/9 |
| Référence de la maquette | 1280×800 | 16/10 |
| Écran classique | 1920×1080 | 16/9 |
| Pi tourné / écran en portrait | 720×1280, 800×1280 | |
| Téléphone (démo seulement) | 390×844 | |

### 5.2 Règles

- **Aucun défilement** et aucun débordement dans tous les cas ci-dessus, en français **et** en anglais.
- La mention légale reste visible.
- Les consignes des étapes **peuvent passer à la ligne** : on ne reprend pas le `white-space: nowrap`
  de la maquette (`style.css:922`).
- **Écran bas (paysage, hauteur ≤ 640 px)** : la liste de prix de la puce, à l'écran de service, passe
  sur une seule ligne (« 25 cl 3,75 € · 50 cl 7,50 € · 1 L 15 € »). La description de la veille garde
  sa coupure actuelle.
- **Écran très bas (hauteur ≤ 440 px)** : mêmes choix qu'aujourd'hui (`tireuse.css:786`).
- **Portrait** : la puce passe sous le nom, la boîte de compte passe sous les étapes (ou au-dessus, à
  régler au rendu).
- Noms de bière longs : les trois tailles actuelles (`beer-card__title--long`, `--tres-long`) restent.

### 5.3 Écrans 16/9 (1920×1080 et Touch Display 2)

Aujourd'hui, le cadre garde la forme 16/10 de la maquette. Sur un écran 16/9, il laisse une bande de
chaque côté : 96 px sur 1920×1080, 64 px sur 1280×720.

- **Option A (retenue le 2026-12-08) :** garder ce comportement, et vérifier que les bandes ont la couleur du
  fond. Rien à recalculer, déjà testé.
- **Option B :** le cadre remplit tout l'écran 16/9. L'unité `--tireuse-u` doit alors dépendre de la
  largeur **et** de la hauteur (`container-type: size`, `min(100cqi / 1280, 100cqb / 800)`). Toutes les
  tailles du fichier sont à revérifier.

**Décision du 2026-12-08 : option A.**

---

## 6. Textes et accessibilité

**Nouvelles chaînes (msgid en français) :** « Départ », « Servi », « Reste », « Santé ! »,
« à bientôt. », « Prix » (aria-label), « 25 cl », « 50 cl », « 1 L ».
**Chaînes qui disparaissent :** « Bonjour », « Soit », « verres », « Tu as tiré », « pour »,
« Il te reste », « encore », « Bonne soif ! ».
`makemessages` et `compilemessages` sont lancés par le mainteneur.

- Numéros d'étape en `aria-hidden="true"` (déjà le cas).
- `aria-live="polite"` sur le bloc « Santé » seulement.
- Liste de prix : `role="list"` si elle reçoit `display: contents` ou `grid`.

---

## 7. Tests

**pytest :**
1. `prix_pinte_50cl` vaut le double de `prix_verre_25cl`, et 0 sans prix.
2. `authorize`, `pour_update`, `pour_end` : le message WebSocket porte `solde_depart_affiche`, égal au
   solde lu à l'`authorize` (`tests/pytest/test_controlvanne_facturation_lot2.py`, à côté du test des
   messages existant).
3. La page `kiosk/<uuid>/` contient les `data-testid` `tireuse-liste-prix`, `tireuse-solde-depart`,
   `tireuse-servi-cl`, `tireuse-servi-prix`, `tireuse-reste`, `tireuse-sante`, et plus
   `tireuse-etape-fin`.
4. Chaque test est vu **échouer** sur une mutation volontaire avant d'être livré.

**E2E (Playwright) :** aucun test n'existe sur ces écrans. En ajouter un, avec le simulateur DEMO :
veille → carte posée → tirage → retrait → « Santé » avec montants → veille après 6 s.

**Vérification visuelle dans Chrome** (`https://lespass.tibillet.localhost/`) : chaque taille de la
section 5.1, chaque état, en français et en anglais. Avant de lancer les tests.

---

## 8. Fichiers touchés

| Fichier | Changement |
|---|---|
| `controlvanne/models.py` | `prix_pinte_50cl` |
| `controlvanne/viewsets.py` | `solde_depart_centimes` dans `_construire_payload_session`, envoyé par authorize et event |
| `controlvanne/ws_payloads.py` | champ `solde_depart_affiche` |
| `templates/controlvanne/partial/biere_liste_prix.html` | nouveau |
| `templates/controlvanne/partial/etapes/veille.html` | liste de prix, écarts |
| `templates/controlvanne/partial/etapes/service.html` | puce, boîte de compte, bloc « Santé », sans verre ni bandeau |
| `templates/controlvanne/partial/etapes/fin.html` | supprimé |
| `templates/controlvanne/partial/tireuse_ecran.html` | include de `fin.html` retiré, commentaire |
| `templates/controlvanne/base_tireuse.html`, `kiosk_detail.html`, `kiosk_list.html` | `?v=` |
| `static/controlvanne/css/tireuse.css` | voir 4.3 |
| `static/controlvanne/js/ecran_tireuse.js` | voir 4.4 |
| `tests/pytest/…`, `tests/e2e/…` | voir 7 |
| `CHANGELOG/2026-12-XX-tireuse-nouvelle-ux.md` | nouveau |

---

## 9. Hors chantier

- Détection « manette relevée » : abandonnée (D-1).
- Logo de la brasserie : il faudrait un champ et une migration sur `Product`.
- Licence de Sonder Sans (D-4).
- Ordre des pastilles (tri alphabétique dans `biere_pastilles.html`).
- Contraste des accents clairs.
- Lenteur de l'écran (pistes B et C, mesures) et envoi des journaux du Pi vers OpenObserve.
- Écrans refus, maintenance et liste : on garde leur style, sauf si Brann les redessine.

## 10. Questions ouvertes

1. Brann a-t-il des rendus pour un écran 800×480 ou en portrait ? Sinon, on suit nos règles (5.2).

## 11. Après la relecture Fable et le codage (2026-12-08)

- **Pas de veille entre le tirage et « Santé ».** Au `pour_end`, `_cloturer_session_et_facturer`
  poussait l'état de la tireuse (`present=false`, sans `session_done`) avant le message de fin :
  l'écran passait en veille le temps de relire le solde. Cet envoi est retiré. Le message de fin
  porte déjà le réservoir à jour (`tireuse.refresh_from_db`). Test : `test_09` de
  `test_controlvanne_facturation_lot2.py` (exécute les `on_commit`).
- **Plafond atteint carte posée** : « Santé » s'affiche aussi (ligne `fin` du tableau, section 3).
- **Solde de départ** : absent du message si le cache est vide, sans repli au `pour_end`.
- **Mouvement réduit** : une règle est ajoutée (`animation-duration` et `animation-delay` à 0).
- **Écrans 16/9** : option A. Le fond du `body` est déjà la couleur d'accent : rien à faire.
- **Responsive vérifié** par captures Playwright (conteneur `lespass_django`) sur les 7 tailles,
  en français et en anglais, avec une fiche complète. Corrections faites au passage : liste de
  prix sur une ligne en écran bas (écarts), boîte de compte en portrait (hauteur naturelle,
  chiffres plus grands). La description garde 4 lignes en écran bas : ça tient.
- **Non retenu** : test E2E (aucun pour l'instant) ; « 25 cl », « 50 cl », « 1 L » restent non
  traduisibles.
- **Animation des étapes retirée** (décision mainteneur, 2026-12-08, après test dans Chrome) :
  `service` allume 1, 2 et 3, `tirage` allume les 4, sans délai. Les sections 1, 3 et 4.3 qui
  décrivent l'allumage une par une ne s'appliquent plus.

