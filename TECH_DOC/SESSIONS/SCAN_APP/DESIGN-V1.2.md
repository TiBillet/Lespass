# App Scan V1.2 — direction artistique

Issue #532 « Design beau et joli — reprise charte graphique Lespass, mobile first ».

Ce document dit à quoi ressemble l'app Scan et pourquoi. Il s'appuie sur la direction
artistique TiBillet (`TECH_DOC/DESIGN/design-V2/da-tibillet v5.html` et
`README-volutes.md`). Quand ce document et la DA ne disent pas la même chose, la DA gagne,
sauf pour les écarts listés et justifiés ici (section 12).

**Fichiers livrés :**

| Fichier | Rôle |
|---|---|
| `scan-app/design/css/theme-tibillet.css` | Le thème complet : jetons, mode sombre, composants. |
| `scan-app/design/fonts/` | Luciole Regular et Bold, Unbounded variable, et leurs licences. |
| `scan-app/design/img/` | Volutes (blanc, sable, nuit), logo blanc, 16 icônes SVG. |
| `scan-app/design/maquettes/` | 10 écrans statiques + `index.html` qui les montre côte à côte. |
| `scan-app/design/maquettes/revue.css` | Pour la revue seulement (faux flux caméra, grille d'index). Ne va pas dans l'app. |

Le dossier `scan-app/design/` reproduit l'arborescence de `www/` (`css/`, `fonts/`, `img/`).
Les chemins du thème (`../fonts/`, `../img/`) marchent donc tels quels après la copie.

---

## 1. Le terrain décide

Les personnes qui scannent sont des bénévoles à l'entrée d'un lieu. Il fait souvent nuit.
Elles vont vite, portent parfois des gants, tiennent un téléphone bon marché ou un terminal
Sunmi. La salle est parfois très claire, parfois noire. La file d'attente regarde l'écran
par-dessus leur épaule.

Cinq principes en découlent. Ils passent avant tout effet visuel.

1. **Un coup d'œil suffit.** Le résultat d'un scan se lit à deux mètres : un aplat qui couvre
   tout l'écran, une icône de forme différente, un mot en très grand.
2. **La couleur n'est jamais seule.** Chaque état porte aussi un mot et une forme. Une
   personne daltonienne, ou un écran délavé au soleil, doit donner la même réponse.
3. **Des cibles larges.** 48 px minimum pour tout ce qui se touche, 56 px pour l'action
   principale et les champs. Rien sous 15 px pour le texte.
4. **Pas de réseau, pas de problème.** Aucune police ni image ne vient d'Internet. Le thème
   est entièrement local.
5. **La marque claque là où TiBillet agit.** La couleur sert au geste TiBillet : la carte
   d'accueil, le résultat du scan, l'action principale. Le contenu du lieu (nom du lieu, nom
   de l'événement, consigne d'un tarif) reste en encre et papier. C'est la règle de la DA :
   « elle claque là où TiBillet agit, elle s'efface là où le lieu parle ».

---

## 2. Palette : quelle couleur pour quel sens

| Sens | Couleur | Texte posé dessus | Forme qui double la couleur |
|---|---|---|---|
| **VALIDE** (scan accepté) | Chouchou `#259d49`, plein écran | Encre `#17141a` | Rond avec une coche |
| **VALIDE (hors ligne)** | Chouchou `#259d49`, plein écran | Encre `#17141a` | Rond coché + pastille encre « Hors ligne » avec un nuage barré |
| **REFUSÉ** | Rouge brique `#922220`, plein écran | Blanc | Octogone avec une croix (panneau stop) |
| **CONSIGNE** (accepté avec une instruction) | Zanana `#e9b322`, plein écran | Encre `#17141a` | Triangle avec un point d'exclamation |
| Action principale | Rose de la DA `#fb4f7c` | Encre | Bouton pilule |
| Action qui efface (changer de lieu) | Rouge brique `#922220` | Blanc | Bouton pilule, libellé « Oui, … » |
| Hors ligne (entête) | Encre pleine (papier en sombre) | Papier (encre en sombre) | Nuage barré + mot « Hors ligne » |
| En ligne (entête) | Fond vert pâle, trait `#155829` | `#155829` | Nuage coché + mot « En ligne » |
| Neutre (blocs, listes) | Papier `#faf8f5` sur fond Sable `#f4ede0` | Encre | — |

**Pourquoi trois aplats si différents en clarté.** La luminance relative du vert vaut 0,25,
celle du rouge brique 0,07, celle du jaune 0,50. Même sans percevoir les teintes, on voit
« moyen », « sombre » ou « clair ». Le vert foncé `#155829` aurait offert du texte blanc à
8,5:1, mais il est aussi sombre que le rouge brique : une personne deutéranope ne les
distinguerait plus. Il a été écarté.

**Pourquoi pas Letchi pour l'erreur.** La DA l'interdit : Letchi est la couleur de l'action.
Un écran rose « Refusé » se confondrait avec un bouton. Le rouge brique `#922220` ne sert
qu'à l'erreur et au danger.

**Pourquoi le jaune Zanana pour la consigne, et pas un orange inventé.** La spec dit
« orange ». La charte n'a pas d'orange : Zanana est sa couleur d'alerte. Elle donne 9,5:1
avec l'encre, et reste très loin du vert et du rouge en clarté.

**Pourquoi « hors ligne » garde le vert.** La personne peut entrer : c'est un vrai « oui ».
Un autre aplat ferait croire à un refus. La différence se dit par une pastille encre très
visible, un nuage barré et une phrase qui explique ce que le téléphone n'a pas pu vérifier.

---

## 3. Contrastes calculés

Formule WCAG 2.2 (luminance relative). Seuils : texte courant AA 4,5:1 et AAA 7:1 ; texte
large (24 px, ou 18,66 px gras) AA 3:1 et AAA 4,5:1 ; élément non textuel 3:1.

### Mots du résultat de scan (exigence AAA)

Les mots « Valide », « Refusé », « Consigne » font 40 à 64 px en Unbounded 900 : ce sont des
textes larges, seuil AAA 4,5:1. Les volutes blanches à 0,04 éclaircissent un peu l'aplat :
la colonne de droite donne le pire cas.

| Couple | Ratio | Avec volutes | Niveau |
|---|---|---|---|
| Encre sur Chouchou (VALIDE) | 5,21:1 | 5,50:1 | AAA texte large |
| Blanc sur rouge brique (REFUSÉ) | 8,50:1 | 7,85:1 | AAA, même en texte courant |
| Encre sur Zanana (CONSIGNE) | 9,50:1 | 9,75:1 | AAA, même en texte courant |
| Papier sur encre (pastille « Hors ligne », bouton sur aplat) | 15,66:1 | — | AAA |
| Écarté : blanc sur Chouchou | 3,50:1 | — | échoue en AA texte courant |

Sur l'aplat vert, tout le texte fait au moins 19 px gras (texte large) : le 5,2:1 y est AAA.
Les petits libellés (« Titulaire », 15 px gras) sont en AA (4,5:1 dépassé).

### Mode clair

| Couple | Ratio | Niveau |
|---|---|---|
| Encre `#17141a` sur papier `#faf8f5` | 17,21:1 | AAA |
| Encre sur sable `#f4ede0` | 15,66:1 | AAA |
| Texte secondaire `#584854` sur papier | 8,02:1 | AAA |
| Texte secondaire sur le sable le plus sombre des volutes `#f1eadc` | 7,10:1 | AAA |
| Encre sur bouton principal `#fb4f7c` | 5,66:1 | AAA (19 px gras = texte large) |
| Encre sur bouton principal, survol `#fa99b2` | 8,91:1 | AAA |
| Encre sur bouton principal, actif `#fa3166` | 4,95:1 | AAA texte large |
| Blanc sur bouton danger `#922220` | 8,50:1 | AAA |
| Texte désactivé `#584854` sur `#f2f0ea` | 7,46:1 | AAA |
| Placeholder `#584854` sur champ blanc | 8,50:1 | AAA |
| Bordure de champ `#988264` sur papier | 3,47:1 | non textuel, passe 3:1 |
| Bordure de champ sur sable | 3,16:1 | non textuel, passe 3:1 |
| Message erreur `#922220` sur `#fbeaea` | 7,31:1 | AAA |
| Message succès `#155829` sur `#e6f3ea` | 7,47:1 | AAA |
| Message alerte `#61490a` sur `#fbf2d9` | 7,63:1 | AAA |
| Message info `#1f5172` sur `#e6f0f8` | 7,34:1 | AAA |
| Blanc sur la carte Letchi `#ea3b69` (avec volutes) | 3,77:1 | AA texte large seulement : le texte de la carte fait 28 px |

### Mode sombre (mesuré sur le papier sombre `#1f1a20`)

| Couple | Ratio | Niveau |
|---|---|---|
| Texte `#f4ede0` | 14,70:1 | AAA |
| Texte secondaire `#b3a2ae` | 7,09:1 | AAA |
| Succès `#2dbf59` | 7,10:1 | AAA |
| Erreur `#e68f8d` | 7,07:1 | AAA |
| Alerte `#e9b322` | 8,91:1 | AAA |
| Info `#6daed7` | 7,08:1 | AAA |
| Texte sur champ `#17141a` | 15,66:1 | AAA |
| Placeholder `#b3a2ae` sur champ | 7,55:1 | AAA |
| Désactivé `#b3a2ae` sur `#2a242b` | 6,28:1 | AA (un bouton désactivé n'est pas soumis au seuil) |
| Bordure de champ `#756371` sur le champ | 3,28:1 | non textuel, passe 3:1 |
| Bouton principal `#fb4f7c` contre la surface sombre | 5,31:1 | non textuel, passe 3:1 |

Les aplats du résultat de scan et le bouton principal ne changent pas en sombre (règle de la
DA : les aplats de marque restent identiques). Leurs ratios sont donc ceux du mode clair.

---

## 4. Typographie

Deux polices, pas une de plus, comme dans la DA.

- **Luciole** (Regular 400, Bold 700) porte tout le texte : paragraphes, libellés, boutons,
  noms, champs. Elle est conçue pour les personnes malvoyantes. Licence Creative Commons
  Attribution 4.0 : on peut l'embarquer dans l'APK, en gardant `Luciole-LICENCE.txt` à côté.
- **Unbounded** (variable 300 à 900, sous-ensemble latin) porte les titres d'écran, les mots
  du résultat de scan, les chiffres du compteur et les heures. Licence SIL OFL 1.1 :
  embarquement autorisé, en gardant `Unbounded-OFL.txt`.

Les fichiers viennent de `pages/static/V2/fonts/` (déjà auto-hébergés pour le skin V2).
Poids total : 138 Ko. Si un fichier manque, le repli système (`system-ui`, Roboto) garde
l'esprit : une linéale lisible.

**Échelle** (en `rem`, donc elle suit le réglage de taille du téléphone) :

| Jeton | Taille | Usage |
|---|---|---|
| `--taille-petit` | 15 px | dates, détails, libellés sur aplat, badges |
| `--taille-normal` | 17 px | texte courant (taille de la DA) |
| `--taille-fort` | 19 px | boutons, noms de billet, nom d'événement de l'entête |
| `--taille-titre-2` | 22 px | sous-titre (Luciole gras) |
| `--taille-titre-1` | 26 px | titre d'écran (Unbounded 800) |
| `--taille-chiffre` | 40 px | nombre de billets scannés (Unbounded 800) |
| `--taille-mot-retour` | 40 à 64 px (14vw) | « Valide », « Refusé » (Unbounded 900, capitales) |
| `--taille-mot-retour-long` | 36 à 52 px (11vw) | « Consigne » (8 lettres) |

Champs de saisie : 18 px (au-dessus de 16 px, Android ne zoome pas).

**La signature des chiffres.** La DA fait des chiffres un geste de marque. Ici : le compteur
(« 47 / 120 ») et les heures (« 21:42 ») sont en Unbounded, via la classe `.heure`.

**Les mots du résultat sont écrits en minuscules dans le HTML** (« Refusé ») et passés en
capitales par le CSS. Un lecteur d'écran lit ainsi un mot, pas une suite de lettres.

**Aucun titre en italique.** Les titres restent droits.

---

## 5. Espaces, rayons, cibles

Échelle de la DA, sans valeur isolée : 4, 8, 12, 16, 24, 32, 48, 64 px
(`--espace-1` à `--espace-8`).

Rayons : 8 px (petit), 12 px (lignes, champs, cartes), 16 px (grands blocs, panneau du bas,
cadre de visée), pilule (boutons, badges, recherche, pastilles).

Cibles tactiles : `--cible-minimum` 48 px (bouton de ligne, bouton rond de l'entête),
`--cible-principale` 56 px (boutons pleine largeur, champs, « Touchez pour continuer »).
Pendant la conception, un script Playwright (hors dépôt) a vérifié qu'aucun bouton, lien ou
champ des maquettes ne fait moins de 48 px, et qu'aucun libellé de bouton ne passe à la
ligne à 360 px.

---

## 6. Composants

### Entête « lieu · événement »

Deux lignes. Ligne 1 : bouton retour (rond, 48 px, `aria-label`), nom du lieu avec une
icône de repère (une ligne, points de suspension si trop long), pastille réseau à droite.
Ligne 2 : nom de l'événement, date et heure, sur toute la largeur, deux lignes au plus.
Un filet de 4 px du ruban signature court en haut : c'est le seul endroit coloré de
l'entête. L'entête reste collé en haut quand on fait défiler.

Sur l'écran des événements et sur « Changer de lieu », la ligne 2 n'existe pas.

### Pastille réseau

Toujours une icône et un mot. « En ligne » : fond vert pâle, trait vert foncé, nuage coché.
« Hors ligne » : encre pleine (inversée en sombre), nuage barré. L'état hors ligne est le
plus voyant des deux, parce que c'est lui qui change le comportement de l'app.

### Boutons

Pilule, Luciole gras 19 px, jamais Unbounded. Un seul bouton principal par écran.

| Classe | Usage |
|---|---|
| `bouton bouton--principal` | L'action principale (scanner le QR d'appairage, confirmer une validation). |
| `bouton bouton--secondaire` | Action répétée ou secondaire (« Valider » dans une ligne, « Liste des billets », « Annuler »). Bordure `#988264` à 3,5:1. |
| `bouton bouton--danger` | Une seule fois dans l'app : « Oui, changer de lieu ». |
| `bouton bouton--sur-aplat` | Bouton posé sur un aplat de résultat (« Valider les 2 autres billets »). Encre et papier. |
| `bouton bouton--discret` | Action rare, texte souligné (« Changer de lieu » en bas de la liste). |
| `bouton--bloc` | Pleine largeur. |
| `bouton--compact` | 48 px, dans une ligne de liste. |
| `bouton-icone` | Rond, 48 px, une icône, toujours un `aria-label`. |
| `groupe-boutons` | Deux boutons côte à côte, même hauteur. |

États : survol, `:focus-visible` (contour 3 px encre, ou papier en sombre, à 2 px), actif
(descend de 1 px), `disabled` / `aria-disabled="true"` (lisible, gris chaud), chargement
(`aria-busy="true"` : un anneau tourne devant le libellé ; le JS pose aussi `disabled`).

Les libellés tiennent sur une ligne à 360 px. Si un libellé passe à la ligne (grande taille
de police), le bouton grandit : il n'a pas de hauteur fixe.

### Ligne de liste avec badge d'état

`li.billet` : nom (19 px gras), détail (tarif, e-mail ou réservation, 15 px gris), puis une
rangée avec le badge d'état à gauche et, si le billet peut entrer, le bouton « Valider » à
droite. Le badge reprend le champ `state` de l'API :

| `state` | Classe du badge | Icône | Mot | Bouton |
|---|---|---|---|---|
| `not_scanned` | `badge--non-scanne` | cercle pointillé | « Non scanné » | « Valider » |
| `scanned` | `badge--scanne` | rond coché | « Scanné à 21:42 » | aucun |
| `canceled` | `badge--annule` | octogone croix | « Annulé » | aucun |
| `not_valid` | `badge--non-paye` | horloge | « Non payé » | aucun |
| (hors ligne, en attente d'envoi) | `badge--en-attente` | horloge | « En attente d'envoi » | aucun |

Confirmation dans la ligne (U4) : la ligne prend `billet--confirmation`, et le bouton
« Valider » est remplacé par `div.billet__confirmation` (question + « Oui, valider » en
principal + « Non » en secondaire, 48 px chacun).

Événements : chaque événement est un vrai `<button class="evenement">`, 80 px de haut au
moins. L'événement en cours porte `evenement--choisi`, `aria-current="true"` et le badge
`badge--choisi` « En cours de scan ». Un événement non publié porte `badge--neutre`
« Non publié » (information, pas alerte).

### Bandeau (remplace les `alert()`)

`div.bandeau.bandeau--erreur|succes|alerte|info` : icône + titre en mots + texte, et un
bouton rond « Fermer le message » si on peut le fermer. Option : un bouton d'action dans le
corps (`bandeau__action`, par exemple « Réessayer l'envoi »).
`role="alert"` pour une erreur ou un risque de perte, `role="status"` pour le reste.
Le bandeau ne disparaît jamais tout seul : on le ferme, ou un nouveau message le remplace.

Pour une panne réseau pendant le chargement d'une liste (U5), utiliser un bandeau d'erreur
avec un bouton « Réessayer », jamais le texte de liste vide (`liste-vide`).

### Retour de scan plein écran

`section.retour-scan.retour-scan--valide|refuse|consigne`, `role="alert"`, posée au-dessus
de tout (`position: fixed`).

1. `retour-scan__tete` : icône de 88 px, mot en très grand, raison en une phrase (24 px gras).
2. Option : `retour-scan__mention` (pastille « Hors ligne »), `retour-scan__consigne`
   (cadre épais avec l'instruction du tarif), `retour-scan__note` (explication).
3. `dl.retour-scan__details` : couples libellé / valeur (titulaire, tarif, réservation,
   scanné le, par).
4. `retour-scan__actions`, collé en bas : bouton de lot si besoin, puis
   `button.retour-scan__continuer`. C'est un vrai bouton : le clavier et le lecteur d'écran
   peuvent fermer l'écran, pas seulement le doigt. Le JS peut en plus écouter le toucher sur
   toute la section.

Comportement attendu (spec, section 3 lot D) : le rouge et le jaune restent jusqu'au
toucher ; le vert peut se fermer seul après un court délai, **sauf** s'il porte le bouton
« Valider les N autres billets ». Le délai exact est laissé à l'agent de l'app.

Raisons proposées pour les codes de l'API (la table complète code → phrase est le travail
J7 de l'agent app) :

| `code` | Écran | Raison affichée |
|---|---|---|
| `ticket_scanned` | VALIDE | « Billet scanné, bonne soirée » |
| `ticket_scanned` + `scan_instruction` | CONSIGNE | « Billet validé, à vérifier avant d'entrer » |
| (hors ligne, signature valide) | VALIDE + Hors ligne | « Signature du billet vérifiée sur ce téléphone » |
| `ticket_already_scanned` | REFUSÉ | « Billet déjà scanné » + quand + par quel appareil |
| `ticket_canceled` | REFUSÉ | « Billet annulé » |
| `ticket_not_valid` | REFUSÉ | « Billet non payé » |
| `wrong_event` | REFUSÉ | « Billet pour un autre événement » + nom et date de `ticket_event` |
| `invalid_signature`, `invalid_qrcode` | REFUSÉ | « QR code faux ou abîmé » |
| `ticket_not_found` | REFUSÉ | « Billet inconnu dans ce lieu » |
| (hors ligne, uuid déjà vu) | REFUSÉ | « Déjà scanné sur ce téléphone » |

### Compteur « X / Y scannés » (#538)

`div.compteur` : le nombre scanné en Unbounded 40 px, « / 120 » plus petit et gris, le
libellé « billets scannés », puis une jauge. La jauge est un `<progress>` natif : pas de
style en ligne (la CSP l'interdit), et son remplissage est le ruban signature (la DA le
prévoit pour une « barre de progression »). Le « / » est caché au lecteur d'écran et
remplacé par « sur ». La zone porte `aria-live="polite"`.

Hors ligne : `compteur--perime`. Chiffres et jauge passent en gris, et
`compteur__mention` dit « Non à jour · N billets en attente d'envoi ».

### Champ avec libellé

`div.champ` : `label.champ__libelle` (toujours visible, relié par `for`), aide optionnelle
`champ__aide`, `input.champ__saisie` (56 px, 18 px). Au focus, la bordure passe en encre et
s'épaissit, sans contour en plus. Erreur : `aria-invalid="true"` sur le champ, et
`p.champ__erreur` avec une icône, relié par `aria-describedby`.

Recherche : `div.recherche` (pilule, loupe à l'intérieur) contenant
`input.recherche__saisie` en `type="search"`, dans un `form role="search"`. Le placeholder
donne un exemple (« Nom, prénom ou e-mail »), jamais le libellé.

### Icônes

`<span class="icone icone--NOM" aria-hidden="true"></span>`. Le dessin est un fichier SVG
de `img/icones/` utilisé comme masque : l'icône prend la couleur du texte autour. Le
JavaScript pose une classe, sans `innerHTML` ni SVG à construire.
`icone--petite` : 18 px au lieu de 24.

Noms disponibles : `valide`, `refuse`, `consigne`, `hors-ligne`, `en-ligne`, `retour`,
`recherche`, `scan`, `liste`, `lieu`, `info`, `attente`, `non-scanne`, `fermer`, `synchro`,
`chevron`.

Aucun emoji ne porte de sens dans l'app.

### Caméra (écran de scan)

Le plugin QRScanner affiche la caméra **derrière** la WebView. La page doit donc être
transparente : `<body class="ecran ecran--camera">`. Le cadre de visée (`camera__cadre`,
240 × 240) assombrit tout autour de lui avec une seule ombre géante : plus besoin des quatre
masques actuels. Quatre coins blancs de 6 px. La consigne « Visez le QR code du billet » est
posée sur une pastille encre, lisible sur n'importe quelle image. En dessous,
`section.panneau-scan` (papier, coins arrondis en haut) porte le compteur et les actions.

---

## 7. Mode sombre

Le thème suit le réglage du téléphone (`prefers-color-scheme: dark`). Les valeurs viennent
de la section 18 de la DA (« propositions calculées, à valider ») :

- fond de page `#141116` avec les volutes brun-sable à 0,06 (`tibillet-volutes-fond-nuit.svg`,
  copie du fichier sable avec l'opacité changée, comme le prévoit `README-volutes.md`) ;
- blocs `#1f1a20`, texte sable `#f4ede0`, texte secondaire `#b3a2ae` ;
- bordures de champ `#756371`, anneau de focus `#f4ede0` ;
- messages : fond du bloc, trait et titre dans la variante claire de chaque couleur ;
- boutons secondaires transparents avec bordure `#756371` ;
- les aplats du résultat de scan, la carte Letchi et le bouton principal ne changent pas.

Le choix manuel (« puis le choix de la personne », DA §18) n'est pas fait en V1.2 : un
bouton de thème demanderait du JS et un réglage enregistré. À ajouter plus tard si les
bénévoles le demandent.

---

## 8. Volutes

| Où | Fichier | Opacité | Fond derrière |
|---|---|---|---|
| Fond de page, mode clair | `tibillet-volutes-fond-sable.svg` | 0,04 (dans le fichier) | Sable `#f4ede0` |
| Fond de page, mode sombre | `tibillet-volutes-fond-nuit.svg` | 0,06 (dans le fichier) | `#141116` |
| Carte de marque (accueil) | `tibillet-volutes-blanc.svg` | 0,04 (CSS) | Letchi `#ea3b69` |
| Résultat de scan (vert, rouge, jaune) | `tibillet-volutes-blanc.svg` | 0,04 (CSS) | l'aplat |

La règle d'imbrication de la DA est tenue : fond de page en volutes, blocs en papier
(sans volutes) posés dessus, carte en couleur à l'intérieur. Sur l'écran de scan, il n'y a
pas de volutes : la caméra occupe le fond.

Le rouge brique n'est pas une des cinq couleurs de carte. Les volutes blanches y sont posées
quand même, pour que les trois résultats de scan forment une même famille. Elles ne changent
pas le contraste de façon mesurable (8,50 → 7,85:1).

---

## 9. Mouvement

Court, et jamais de rebond.

- Retour de scan : apparition en fondu de 180 ms, l'icône grandit de 85 % à 100 %.
- Boutons : fond en 150 ms, descente de 1 px à l'appui.
- Chargement : anneau qui tourne (800 ms par tour).
- `prefers-reduced-motion: reduce` coupe toutes les animations et transitions. L'anneau de
  chargement reste visible, immobile.
- Le contour de focus apparaît sans animation.

---

## 10. Classes à adopter, écran par écran

| Écran (fichier actuel) | Classes à poser |
|---|---|
| Accueil / appairage (`index.html`, `pairing.html`) | `body.ecran` · `main.ecran__contenu` · `section.carte-marque` (+ `img.carte-marque__logo`, `h1.carte-marque__titre`) · `section.bloc` · `h2.sous-titre` · `ol.etapes > li.etapes__item` · `div.bandeau.bandeau--erreur` · `footer.ecran__pied` · `button.bouton.bouton--principal.bouton--bloc` · `span.icone.icone--scan` |
| Événements (`events.html`) | `header.entete` (`p.entete__lieu`, `p.reseau.reseau--en-ligne` ou `--hors-ligne`) · `h1.titre-ecran` · `p.texte-aide` · `ul.liste-evenements > li > button.evenement` (+ `evenement--choisi`, `evenement__textes`, `evenement__nom`, `evenement__date`, `span.heure`, `evenement__badges`, `badge--choisi`, `badge--neutre`, `evenement__chevron`) · `button.bouton.bouton--discret.bouton--bloc` |
| Scan (`scanner.html`) | `body.ecran.ecran--camera` · `header.entete` avec `a.bouton-icone` + `p.entete__evenement` · `main.camera` (`p.camera__consigne`, `div.camera__cadre` et ses 4 `span.camera__coin--…`) · `section.panneau-scan` · `div.compteur` (`compteur__chiffres`, `compteur__nombre`, `compteur__total`, `compteur__libelle`, `progress.compteur__jauge`, `compteur__mention`, variante `compteur--perime`) · `div.bandeau.bandeau--alerte` (billets hors ligne refusés) · `a.bouton.bouton--secondaire.bouton--bloc` |
| Retour de scan (dans `scanner.html`, remplace `#scan-feedback`) | `section.retour-scan.retour-scan--valide`, `--refuse` ou `--consigne` · `retour-scan__tete`, `retour-scan__icone` + `icone--valide/refuse/consigne`, `h1.retour-scan__mot`, `retour-scan__raison`, `retour-scan__mention`, `retour-scan__consigne`, `retour-scan__note`, `dl.retour-scan__details > div.retour-scan__ligne > dt.retour-scan__libelle + dd.retour-scan__valeur`, `retour-scan__actions`, `button.bouton.bouton--sur-aplat.bouton--bloc`, `button.retour-scan__continuer` |
| Liste des billets (`list.html`) | `header.entete` · `div.compteur` · `form.champ[role=search]` (`label.champ__libelle`, `div.recherche`, `input.recherche__saisie`) · `div.bandeau.bandeau--succes` ou `--erreur` · `ul.liste-billets > li.billet` (`billet__textes`, `billet__nom`, `billet__detail`, `billet__etat`, `badge--non-scanne/scanne/annule/non-paye/en-attente`, `button.bouton.bouton--secondaire.bouton--compact`, variante `billet--confirmation` avec `billet__confirmation`, `billet__question`, `groupe-boutons`) · `p.liste-vide` · `button.bouton.bouton--secondaire.bouton--bloc` (afficher plus) |
| Changer de lieu (nouvel écran ou panneau) | `header.entete` · `h1.titre-ecran` · `section.bloc` · `div.bandeau.bandeau--alerte` avec `button.bandeau__action.bouton.bouton--secondaire.bouton--compact` · `footer.ecran__pied` · `button.bouton.bouton--danger.bouton--bloc` · `a.bouton.bouton--secondaire.bouton--bloc` |

Pour masquer un élément, le JS pose l'attribut `hidden` (le thème le force à
`display: none`). Aucun `style=""` : la CSP l'interdit.

Les `data-testid` des maquettes suivent `<écran>-<élément>` : `entete-lieu`,
`entete-reseau`, `compteur-scannes`, `retour-scan`, `retour-scan-mot`,
`retour-scan-continuer`, `billet-<uuid>`, `billet-<uuid>-valider`, `bandeau`, etc. L'état
courant est aussi exposé en `data-etat` (`valide`, `refuse`, `consigne`,
`valide-hors-ligne` ; `not_scanned`, `scanned`… sur une ligne de billet) pour les tests E2E.

### Brancher le thème dans l'app

1. Copier `scan-app/design/css/theme-tibillet.css` dans `www/css/`, `scan-app/design/fonts/`
   dans `www/fonts/`, `scan-app/design/img/` dans `www/img/` (les fichiers existants de
   `www/img/` ne sont pas touchés).
2. Dans chaque page, remplacer `css/style.css` par `css/theme-tibillet.css`.
   Ne pas charger `maquettes/revue.css`.
3. Poser les classes du tableau ci-dessus, puis supprimer `style.css` quand plus rien ne
   l'utilise.

La CSP prévue (`default-src 'self'; style-src 'self'; img-src 'self' data:`) suffit : les
polices passent par `default-src`, les masques d'icônes par `img-src`. Les maquettes
portent cette CSP et s'affichent sans aucune violation.

---

## 11. À ne pas faire

- Mettre Letchi (ou le rose du bouton) sur une erreur : il se confondrait avec l'action.
- Signaler un état par la couleur seule, une bordure seule, ou un emoji.
- Écrire « VALIDE » en capitales dans le HTML : le CSS s'en charge.
- Fermer seul l'écran rouge ou l'écran jaune : il reste jusqu'au toucher.
- Faire disparaître un bandeau d'erreur tout seul.
- Afficher « Aucun résultat » quand le chargement a échoué : c'est un bandeau d'erreur.
- Utiliser le placeholder comme libellé.
- Ajouter une troisième police, mettre Unbounded dans un paragraphe ou un bouton.
- Poser du texte blanc sur Zanana (1,9:1) ou en petit sur Letchi (3,8:1).
- Mettre des volutes sur un bloc papier, ou monter le fond de page au-dessus de 0,04 (0,06
  en sombre) : il devient du papier peint.
- Charger une police ou une image depuis Internet.
- Écrire une couleur en dur hors du bloc de jetons : ajouter un jeton nommé.
- Animer autre chose que l'opacité et la position, ou animer quand le système demande moins
  de mouvement.
- Deux boutons principaux sur le même écran.

---

## 12. Choix écartés et écarts à la DA

| Option | Décision | Raison |
|---|---|---|
| Fond vert foncé `#155829` + texte blanc pour VALIDE | Écarté | Aussi sombre que le rouge : vert et rouge deviennent indistincts pour une personne deutéranope. |
| Blanc sur Chouchou | Écarté | 3,5:1, sous le seuil AAA du texte large (4,5:1). |
| Un aplat différent pour « hors ligne » (bleu, gris) | Écarté | Ferait croire à un refus ; la personne peut entrer. Pastille encre à la place. |
| Écran de résultat en carte blanche partielle (v1.1) | Écarté | Revue U1 : illisible à distance. |
| Quatre masques autour du cadre caméra (v1.1) | Remplacé | Une ombre géante sur le cadre fait la même chose avec un seul élément. |
| Bouton secondaire avec bordure `#ded7cd` (DA) | Écart | 1,4:1, le bouton disparaît la nuit. Bordure des champs `#988264` (3,5:1) à la place. |
| Boutons de 38 px de la DA | Écart | Terrain et gants : 56 px (principal) et 48 px (ligne). Police à 19 px, comme le bouton AAA de la DA. |
| Nom barré pour un billet annulé ou non payé | Écarté | Rend le nom difficile à lire, alors que le portier doit le retrouver. Le badge dit déjà pourquoi. |
| Bouton de thème clair/sombre | Reporté | Demande du JS et un réglage enregistré ; le réglage du système suffit pour la V1.2. |
| `aspect-ratio`, `:has()`, `inset` | Évités | Pour rester compatible avec les WebView un peu anciennes (Sunmi). |

---

## 13. Ce qui n'a pas été vérifié

- **Aucun essai sur un vrai téléphone ni sur un Sunmi.** Les maquettes ont été rendues par
  Chromium (Playwright) à 360 × 780, en clair et en sombre. `gap` en flexbox n'existe qu'à
  partir de Chromium 84 : pour une WebView plus ancienne, l'app pose la classe
  `sans-gap-flex` sur `<html>` (`www/js/index.js`) et le thème espace les éléments avec des
  marges (`www/css/theme-tibillet.css`, section 19). `mask-image` est utilisé avec son
  préfixe `-webkit-`. À contrôler sur le Sunmi : la version de la WebView
  (`navigator.userAgent`) et les espacements.
- La lisibilité réelle en plein soleil et dans une salle noire, et l'éblouissement de l'aplat
  vert en salle noire.
- Le rendu de la jauge `<progress>` dans une vieille WebView.
- Le poids des volutes SVG en fond (26 Ko, avec métadonnées C2PA) sur un téléphone lent.
- La transparence de la page au-dessus de la caméra avec le plugin QRScanner réel.
- Les sons distincts (succès, refus, consigne) : hors du périmètre du thème.
- Les valeurs du mode sombre et des couleurs de message sont des propositions calculées de
  la DA, pas encore validées par le mainteneur.
