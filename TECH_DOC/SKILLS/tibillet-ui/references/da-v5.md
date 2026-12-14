# DA TiBillet v5 — le texte et les valeurs

Transcription de `TECH_DOC/DESIGN/design-V2/da-tibillet v5.html` : son texte, plus les valeurs
utiles de ses blocs `<style>` (sans les images en base64). Les mentions « proposition, à
valider » sont celles de la DA elle-même. Pour écrire du code, `V2.css` fait foi : voir
`ecarts-da-code.md`.

Non repris : les maquettes en image (logos, écrans), et le CSS de mise en page du document
lui-même (sommaire, cartouches de démonstration).

## Sommaire

1. Le principe · 2. La palette · 3. Les dégradés · 4. Le ruban · 5. Le logo ·
6. La typographie · 7. Accessibilité · 8. Les fonds · 9. La carte · 10. Primary & secondary ·
11. En situation · 12. Messages · 13. Focus et états · 14. Formulaires · 15. Badges ·
16. Autres boutons · 17. Espacements et rayons · 18. Mode sombre

## 1. Le principe qui tranche

« La fête comme socle, la couleur comme accent. » La couleur apparaît aux moments qui
appartiennent à TiBillet : recharge, solde, commission qui circule, tunnel de paiement. Elle
disparaît partout où c'est le lieu qui parle : affiche, nom de l'événement, image de la soirée.
Le pop n'est pas une ambiance globale : c'est un accent réservé aux gestes-TiBillet.

L'effet « générique tech » ne vient jamais de l'absence de couleur, mais de l'absence de
dominante chaude et de respiration. Le remède : une dominante assumée sur peu de surfaces, et
du vide autour.

## 2. La palette et ses rôles

Les noms créoles sont une singularité de marque à garder.

| Couleur | Hex | Rôle |
|---|---|---|
| Letchi | `#e93363` | Action principale, dominante |
| Zanana | `#e9b322` | Alerte, accent chaud |
| Chouchou | `#259d49` | Succès, validation |
| Loséyan | `#4296cc` | Info, liens |
| Encre | `#17141a` | Texte, noir chaud |
| Piton | `#63515e` | Texte secondaire |
| Papier | `#faf8f5` | Fond clair, chaud discret |
| Sable | `#f4ede0` | Fond chaud assumé (recommandé) |
| Violet | `#8b5fb0` | Liaison bleu ↔ rose en dégradé, pas une couleur de marque |

Dosage : un écran = une dominante (Letchi le plus souvent) + du neutre. Jamais de blanc pur
`#fff` en fond de page. Fond de page en volutes ton sur ton, blocs en Papier.

À éviter : les quatre couleurs à parts égales (effet drapeau) ; colorer le contenu d'un lieu ;
une couleur hors de son rôle ; le fond gris ou blanc uniforme sans dominante (effet terminal).

## 3. Les dégradés

On ne relie en dégradé continu que deux couleurs **voisines** sur la roue. Deux opposées
passent par une zone boueuse.

- Bonnes compositions : **Chaud** Letchi → Zanana (signature) ; **Frais** Zanana → Chouchou ;
  **Calme** Loséyan → Chouchou ; **Nuit** Loséyan → Letchi via le violet, jamais via le gris.
- Interdites : Letchi → Chouchou (brun au milieu) ; Loséyan → Zanana (vert sale). Pour les
  faire cohabiter : aplats nets juxtaposés, jamais en fondu.

Fonds d'ambiance (radiaux, un par page au plus, sur un en-tête ou une rupture) :

```css
/* Fête — en-tête, lancement, temps fort */
background: radial-gradient(120% 130% at 12% 8%, #e93363 0%, #ed4960 5%, #f05a5c 10%, #f26958 15%, #f27553 20%, #f1804e 25%, #ee8a4a 30%, #eb9245 35%, #e69a41 40%, #dfa03d 45%, #d8a53a 50%, #cfa938 55%, #c5ab37 60%, #b9ad37 65%, #acae38 70%, #9dae3a 75%, #8dad3c 80%, #7baa3f 85%, #65a742 90%, #4ca246 95%, #259d49 100%);
/* Soirée — billetterie du soir, concerts */
background: radial-gradient(130% 120% at 85% 10%, #e93363 0%, #8b5fb0 45%, #4296cc 100%);
/* Lagon — adhésion, accueil, informations */
background: radial-gradient(120% 120% at 20% 90%, #259d49 0%, #4296cc 75%);
/* Soleil — dons, remerciements, recharge réussie */
background: radial-gradient(110% 100% at 50% 110%, #e9b322 0%, #e93363 75%);
/* Jardin — initiatives, contribution, chantiers */
background: radial-gradient(120% 120% at 80% 90%, #259d49 0%, #e9b322 80%);
/* Aurore — fond de section léger, newsletter */
background: radial-gradient(85% 95% at 0% 0%, rgba(233,51,99,.85) 0%, rgba(233,51,99,0) 100%), radial-gradient(85% 95% at 100% 0%, rgba(233,179,34,.85) 0%, rgba(233,179,34,0) 100%), radial-gradient(85% 95% at 100% 100%, rgba(37,157,73,.8) 0%, rgba(37,157,73,0) 100%), radial-gradient(85% 95% at 0% 100%, rgba(66,150,204,.85) 0%, rgba(66,150,204,0) 100%), radial-gradient(55% 70% at 0% 55%, rgba(139,95,176,.75) 0%, rgba(139,95,176,0) 100%), #faf8f5;
/* Nuit — mode sombre, soirée, concert */
background: radial-gradient(130% 80% at 50% 115%, rgba(233,51,99,.85) 0%, rgba(139,95,176,.6) 35%, rgba(66,150,204,.25) 62%, rgba(66,150,204,0) 80%), radial-gradient(70% 40% at 50% 0%, rgba(66,150,204,.18) 0%, rgba(66,150,204,0) 100%), #17141a;
```

Dans `V2.css` : `--grad-fete`, `--grad-soiree`, `--grad-lagon`, `--grad-soleil`,
`--grad-jardin`, `--grad-aurore`, `--grad-nuit`.

À faire : angles 120° / 135° ou radial ; un seul gros dégradé par écran. À éviter : fondre les
quatre couleurs d'un coup ; angle à 45° pile (effet Web 2.0) ; dégradé sous du texte long.

## 4. Le ruban signature

Letchi → Zanana → Chouchou → Loséyan → violet → Letchi : un ruban continu, sans zone sale, qui
reboucle. Usages : filet fin en haut d'un écran, bordure, soulignement d'un lien actif,
contour d'un bouton important, barre de progression du tunnel. Fin et long, il signe ; en
grand aplat, il devient « too much ». Dans `V2.css` : `--grad-ruban`.

## 5. Le logo

Ticket d'entrée + île (l'archipel des lieux, les origines réunionnaises), fanions pour
l'événementiel. Variantes : couleur (web, fonds simples) ; monochrome (impression, petits
formats) ; monochrome inversé (blanc sur `#000`) ; monochrome avec transparence (fonds
complexes) ; **blanc** (sur la carte TiBillet et les blocs en volutes de couleur). Formes :
icône seule, logo sobre (« corporate »).

## 6. La typographie

- **Luciole** : tout le texte courant. Police conçue pour les personnes malvoyantes (CTRDV,
  typographies.fr, labo DIPHE Lyon 2), libre depuis 2019. Choix politique : l'outil est
  accessible à tous.
- **Unbounded** (SIL OFL) : les gros titres et rien d'autre. Black 900 / ExtraBold 800,
  cadrage serré.
- On ne mélange pas : Unbounded ne descend jamais dans un paragraphe, Luciole ne monte jamais
  en énorme titre.
- Le peps s'ajoute par : (1) la couleur sur un mot ; (2) l'échelle et la graisse (un mot en
  Luciole Bold très gros) ; (3) le traitement des chiffres — prix, soldes, heures toujours
  traités de la même manière (gros, en dégradé chaud, ou en Unbounded). C'est la signature.
- Garde-fou : pas de dégradé saturé directement derrière un titre Unbounded (ça vire
  enfantin) ; pas de 3ᵉ police ; ne pas toucher à Luciole.

## 7. Accessibilité — objectif AAA (WCAG 2.2)

| Mesure | Seuil | Critère |
|---|---|---|
| Texte courant | 7:1 | 1.4.6 AAA |
| Texte large (24px, 18,66px gras) | 4,5:1 | 1.4.6 AAA |
| Éléments graphiques (bordure de champ, icône seule, focus) | 3:1 | 1.4.11 AA |
| Zone cliquable | 44 × 44 px | 2.5.5 AAA |
| Contour de focus | 2px, 3:1 | 2.4.13 AAA |
| Information par la couleur | jamais seule | 1.4.1 A |
| Présentation du texte | interligne ≥ 1,5, ≤ 80 caractères | 1.4.8 AAA |
| Animations | désactivables (`prefers-reduced-motion`) | 2.3.3 AAA |

Couleurs de texte mesurées (sur Papier `#faf8f5` / sur le fond de page `#f1eadc`) :

| Token | Valeur | Papier | Fond de page |
|---|---|---|---|
| `--color-text` | `#17141a` | 17,2:1 AAA | 15,2:1 AAA |
| `--color-text-muted` | `#63515e` | 6,9:1 AA | 6,1:1 AA |
| `--color-text-faint` | `#808080` | 3,7:1 AA large | 3,3:1 AA large |
| `--letchi-text` | `#d22e59` | 4,6:1 AA | 4,1:1 AA large |
| `--loseyan-text` | `#3578a3` | 4,5:1 AA | 4,0:1 AA large |
| `--chouchou-text` | `#1e7e3a` | 4,8:1 AA | 4,3:1 AA large |

Seule l'encre atteint l'AAA. Minimum calculé pour 7:1 (calculs, pas des couleurs validées) :
Piton `#584854`, Letchi `#991135`, Loséyan `#1f5172`, Chouchou `#155829`.

Texte blanc sur aplat : Letchi 4,1:1 (AA large), Zanana 1,9:1 (**échec**), Chouchou 3,5:1
(AA large), Loséyan 3,3:1 (AA large), Violet 4,8:1 (AA). Pas de petit texte sur un aplat de
couleur. Le logo est exempté.

À éviter : une teinte de la charte en texte sur fond clair ; du texte en dégradé pour une
information à lire ; Gris 50 % pour du texte.

## 8. Les fonds à motif (volutes)

Les SVG sont transparents : on pose la couleur derrière en CSS. Déclinaisons : Letchi, Zanana,
Chouchou, Loséyan, Violet.

Fond de page ton sur ton : volutes brun-sable `#b2a07f` à **0,04** (0,04 à 0,05) sur Sable
`#f4ede0`. Le fond défile avec la page, son échelle suit la largeur de l'écran.

Règle d'imbrication : (1) fond de page en volutes brun-sable ; (2) premier bloc en Papier,
jamais de volutes ; (3) bloc intérieur en volutes d'une des cinq couleurs. À éviter : volutes de
couleur directement sur le fond de page ; ton sur ton plus marqué que 0,04 ; troisième niveau
de volutes. Détails d'usage des SVG : `TECH_DOC/DESIGN/design-V2/README-volutes.md`.

## 9. La carte TiBillet (talisman)

Aplat plein d'une des cinq couleurs, volutes blanches à basse opacité sur toute la surface
(0,17 dans le CSS de la DA ; aucune coupure franche), logo blanc. Attribution fixe ou aléatoire d'un porteur à l'autre.
Toujours posée dans un bloc Papier, jamais directement sur le fond de page. Jamais de logo
couleur ou noir sur la carte.

## 10. Primary & secondary

Pilule, Luciole Bold, texte encre. Primary = action principale (contribuer, adhérer,
participer). Secondary = action d'une carte d'offre répétée (souscrire, s'inscrire, réserver).

```css
.btn { height: 38px; padding: 0 18px; border: 1px solid transparent; border-radius: 999px;
       font-size: 14.5px; font-weight: 700; }
.btn--primary { background: #fb4f7c; color: #17141a; }
.btn--primary:hover { background: #fa99b2; }
.btn--primary:active { background: #fa3166; transform: translateY(1px); }
.btn--secondary { background: #ffffff; color: #17141a; border-color: #ded7cd; }
.btn--secondary:hover { background: #f2f0ea; }
.btn--secondary:active { background: #e8e4db; transform: translateY(1px); }
```

Un seul primary par bloc ; jamais deux primary côte à côte ; même hauteur pour tous les
boutons d'une ligne ; pas d'Unbounded dans un bouton.

## 11. En situation

- Geste TiBillet (le solde) : TiBillet assume la couleur — solde en dégradé chaud, ruban en
  tête, bloc papier sur les volutes de la page, carte en volutes de couleur à l'intérieur.
- Contenu du lieu (ressources) : ruban en tête, image en sable sur toute la largeur ; seule
  l'action porte la couleur de l'outil et s'aligne à droite.

## 12. Messages (proposition, à valider)

Letchi est la couleur de l'action : elle ne peut pas signaler une erreur. L'erreur prend un
rouge brique `#922220`, qui ne sert qu'à ça. Chaque message : icône + titre en mots + teinte.

```css
.msg--erreur { background: #fbeaea; border: 1.5px solid #922220; color: #922220; } /* 7,3:1 */
.msg--succes { background: #e6f3ea; border: 1.5px solid #155829; color: #155829; } /* 7,5:1 */
.msg--info   { background: #e6f0f8; border: 1.5px solid #1f5172; color: #1f5172; } /* 7,3:1 */
.msg--alerte { background: #fbf2d9; border: 1.5px solid #61490a; color: #61490a; } /* 7,6:1 */
.msg__text   { color: #17141a; } /* le corps du message reste en encre */
```

Dire ce qui s'est passé et ce qui ne s'est pas passé (« aucun montant débité »).
`role="alert"` pour une erreur, `role="status"` pour le reste. Un message ne disparaît pas
tout seul avant d'avoir été lu.

## 13. Focus et états (en partie proposition)

| Élément | Normal | Survol | Actif | Focus clavier |
|---|---|---|---|---|
| Primary | `#fb4f7c` / encre | `#fa99b2` | `#fa3166`, descend de 1px | contour encre 3px à 2px |
| Secondary | `#fff`, bordure `#ded7cd` | `#f2f0ea` | `#e8e4db`, descend de 1px | contour encre 3px à 2px |
| Lien | `#3578a3` gras, souligné 1px à 2px | encre | encre, souligné 2px | contour encre 3px, coins 4px |
| Désactivé | `#f2f0ea`, texte `#584854`, bordure `#ded7cd`, curseur interdit | — | — | — |

```css
:focus-visible { outline: 3px solid #17141a; outline-offset: 2px; }
```

Les champs de formulaire n'ont pas ce contour : au focus, leur bordure passe en encre.

## 14. Formulaires (bordure : proposition)

```css
.input { height: 44px; padding: 0 14px; border: 1.5px solid #988264; /* 3,5:1 */
         border-radius: 12px; /* recherche : 999px */ background: #ffffff;
         font-size: 16px; color: #17141a; }
.input::placeholder { color: #584854; } /* 8,5:1 */
.input:focus { border-color: #17141a; }
.input[aria-invalid="true"] { border: 2px solid #922220; }
.checkbox { width: 24px; height: 24px; border: 2px solid #988264; }
.checkbox:checked { background: #17141a; } /* ligne entière cliquable, 44px */
```

Libellé visible relié par `for` ; erreur sous le champ avec icône, liée par
`aria-describedby` ; dire comment corriger ; `autocomplete` pour nom, e-mail, adresse.
À éviter : placeholder en guise de libellé ; bordure brume `#ded7cd` (1,35:1, le champ
disparaît) ; erreur signalée par la seule bordure rouge.

## 15. Badges, catégories et collections

Une catégorie appartient au contenu du lieu : jamais les couleurs de TiBillet. Neutres par
défaut (familles `--cat-*`). Le lieu peut charger, depuis son back-office, **une** collection
tirée des palettes de la plateforme.

- Palette Létireuz (`--color-tireuse-*`, texte blanc) : blue `#0F96F0`, teal `#009EB3`,
  violet `#884DFF`, green `#00A84C`, pink `#FF589F`, olive `#A89500`, brown `#9D6401`,
  orange `#FA6000`, red `#FD2629`, lime `#2CA300`, indigo `#5757FF`.
- Palette pastel (`--color-{teinte}-{100|200|300}`) :

| Teinte | 100 | 200 | 300 |
|---|---|---|---|
| blue | `#A1D9FE` | `#6BC4FE` | `#3DABF3` |
| cyan | `#B7F7FF` | `#8DF2FF` | `#42E9FF` |
| violet | `#D2BCFF` | `#B996FE` | `#B18AFF` |
| mint | `#B5FFD7` | `#8EFFC2` | `#63FFAB` |
| pink | `#F9AECE` | `#FF88BB` | `#FF589F` |
| yellow | `#FFF7B8` | `#FEEF78` | `#FFE833` |
| amber | `#FBD99C` | `#FBC86F` | `#FEB940` |
| orange | `#FFCAA9` | `#FFB181` | `#FF9655` |
| coral | `#FEB1B2` | `#FE8C8E` | `#FD686B` |
| lime | `#C4FBB0` | `#A9FE8A` | `#8FFF67` |
| indigo | `#ADADF9` | `#9292FB` | `#7676FF` |

- Quatre collections (repos → survol/actif) : **Vive** (pastel 300, texte noir → Létireuz,
  texte blanc), **Soutenue** (200 → 300), **Pastel** (100 → 200), **Très clair** (100 éclairci
  de 50 % de blanc, teintes calculées par la DA → 100). Actif = survol + contour noir 1px.
  Texte noir `#000`, sauf sur Létireuz (blanc).
- Contrastes : Soutenue, Pastel et Très clair sont en AAA partout (sauf Indigo survol 5,8:1, AA).
  **Vive au survol (Létireuz, texte blanc) est faible** : Bleu 3,2, Cyan 3,2, Menthe 3,1,
  Jaune 3,0, Orange 3,1, Corail 3,8, Citron vert 3,3 (AA large seulement), Violet 4,6, Ambre
  4,9 et Indigo 5,0 (AA), **Rose `#FF589F` 2,9:1 : échec**. Au repos, Vive est en AAA sauf
  Indigo (5,8:1, AA). Un badge fait 12,5px : seuls AA et AAA comptent.
- Filtre : pilule de 44px, `padding: 0 20px`, bordure 1,5px `#988264`, fond blanc, 15px.
  Survol `#f2f0ea`. Actif : fond encre, texte blanc, **gras** ; état par `aria-pressed` (la démo
  utilise des `<button>`).

À faire : une seule collection par lieu, choisie au back-office ; **les couleurs des palettes
telles quelles, sans nuance inventée** ; le nom écrit dans le badge ; un badge tient sur une
ligne. À éviter : deux collections sur un écran ; une couleur de marque sur une catégorie ;
du texte blanc sur un pastel ; une catégorie reconnaissable à sa seule couleur.

## 16. Autres boutons

- **Outline** : action d'appoint à côté d'un primary (« Ajouter à mon agenda »). Fond
  transparent, texte encre, bordure `#988264` ; survol `rgba(23,20,26,.05)`. Jamais seul comme
  action principale.
- **Signature · Recharger** : le geste TiBillet le plus net. Fond `--grad-fete` +
  volutes blanches (opacité 0,2), texte noir `#000` 19px gras (5,1:1 minimum). Survol : le
  dégradé glisse + halo du même dégradé (flou 8px, 0,45) ; actif : sans halo, descend de 1px.
  **Un seul par écran.** Texte blanc impossible (1,9:1 sur le jaune).
- **Pied de page** : les trois appels de la plateforme (« Faire un don à TiBillet »,
  « Créer un espace », « Contribuer au projet »). Pilule, dégradé Fête / Lagon / Jardin +
  volutes blanches (0,2), Unbounded 900 capitales centré 24px, texte noir (5,1:1 minimum sur
  Fête, 6,0:1 sur Lagon et Jardin). Survol : glisse vers la couleur de fin + halo (0,4).
  « Créer un espace » enchaîne sur Soirée au survol (sa couleur de fin, Loséyan, est celle où
  finit Soirée) : il y descend à 4,4:1 sur la partie violette, AA mais sous l'AAA. Style
  brutaliste **réservé au pied de page**.

À éviter : multiplier les boutons en dégradé (la couleur reviendrait partout).

## 17. Espacements et rayons

```css
:root {
  --space-1: 4px; --space-2: 8px; --space-3: 12px; --space-4: 16px;
  --space-5: 24px; --space-6: 32px; --space-7: 48px; --space-8: 64px;
  --radius-s: 8px; --radius-m: 12px; --radius-l: 16px; --radius-pill: 999px;
}
```

Repères : 8 à 12px entre éléments d'une ligne ; 24px dans une carte et entre cartes ; 32px
dans un grand bloc ; 64px entre deux grandes zones. 8px vignettes et logos ; 12px cartes et
champs ; 16px grands blocs ; pilule pour boutons, badges, filtres, recherche. Pas de valeurs
isolées ; pas deux rayons de carte sur un même écran.

## 18. Mode sombre (proposition, à valider)

Même règle d'imbrication. Les aplats de marque ne changent pas ; seuls neutres et couleurs de
texte basculent. Suivre `prefers-color-scheme`, puis le choix de la personne.

| Rôle | Valeur | Contraste (sur `#1f1a20`) |
|---|---|---|
| Fond de page | `#141116` + volutes `#b2a07f` à 0,06 | — |
| Papier sombre (blocs) | `#1f1a20` | — |
| Texte | `#f4ede0` (sable) | 14,7:1 |
| Texte secondaire | `#b3a2ae` | 7,1:1 |
| Liens | `#6daed7` | 7,1:1 |
| Letchi texte | `#f285a2` | 7,1:1 |
| Succès | `#2dbf59` | 7,1:1 |
| Erreur | `#e68f8d` | 7,1:1 |
| Bordure de champ | `#756371` | 3,0:1 |
| Anneau de focus | `#f4ede0` | 16:1 |

Zanana reste `#e9b322` en texte (8,9:1). À éviter : noir pur `#000` en fond ; réutiliser les
variantes « texte » du mode clair ; inverser les couleurs de la charte.
