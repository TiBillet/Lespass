# CHANTIER 05 — Calendrier des disponibilités dans le formulaire de proposition

> **Hub :** [INDEX.md](INDEX.md) · suite de
> [CHANTIER-03-formulaire-unifie.md](CHANTIER-03-formulaire-unifie.md)
> **Date :** 2026-12-10
> **Statut :** spec validée en discussion, pas encore codée.
> **Contraintes projet :** aucune opération git de l'assistant · pas de
> `makemessages`/`compilemessages` · `ruff format` seulement sur les fichiers neufs ·
> serveur tenu par le mainteneur dans byobu · conventions FALC (skill `djc`).

## 1. Intention

Sur `/event/propose/` (agenda participatif), une personne **anonyme ou connectée**
propose un ou plusieurs évènements. Aujourd'hui, elle tape une date à l'aveugle
(un seul champ `datetime-local`, `_events_inner.html:129`). Elle ne sait pas si le
lieu a déjà quelque chose à ce moment-là. L'admin découvre le conflit à la modération.

**Ce qu'on veut :** la personne voit les créneaux déjà pris **avant** de choisir,
et ne peut pas proposer un créneau qui chevauche un évènement existant.

## 2. Objectifs, non-objectifs, anti-objectifs

**Objectifs**
- Un calendrier par mois, dans l'étape « Évènements » du formulaire, qui montre les
  jours occupés. Un clic sur un jour affiche ce qui l'occupe, heure par heure.
- Une **date de fin** dans le formulaire.
- Le serveur **refuse** une proposition publique dont le créneau chevauche un
  évènement existant.

**Non-objectifs**
- **Les ressources (`booking.Resource`) ne sont pas concernées.** Le formulaire ne
  lit ni ne bloque aucune ressource. `Event.ressource_bloquee` reste réservé à l'admin.
- L'admin Django (Unfold) n'est pas modifié. Son avertissement de conflit
  (`admin_tenant.py:4821`) reste tel quel.
- Pas de marge entre deux évènements (installation, rangement).
- Pas de nouveau contrôle à l'approbation d'une proposition par l'admin.

**Anti-objectifs (ce qui serait un échec même si ça marche)**
- Un calendrier en JavaScript qui lit du JSON (`window.xxx`). Le calendrier est
  rendu par le serveur et change de mois en HTMX.
- Un calendrier inutilisable au clavier, sur mobile, ou au lecteur d'écran.
- Montrer au public le nom d'un évènement non publié ou d'une proposition.

## 3. Règles métier (décidées avec le mainteneur)

### 3.1 Qui est bloqué

| Qui | Comportement |
|---|---|
| Public (anonyme ou connecté) | Voit le calendrier. Un créneau qui chevauche est **refusé** par le serveur. |
| Staff (`EventWizard._est_staff`) | Voit le même calendrier, avec les noms. Il **n'est pas bloqué** : il reçoit un avertissement, et l'évènement est quand même ajouté. |

### 3.2 Ce qui occupe un créneau

Un évènement **occupe** le créneau `[datetime, fin effective[` s'il remplit toutes
ces conditions :
- `archived=False` ;
- `parent` vide : un sous-évènement est déjà couvert par son parent ;
- `categorie` différente de `Event.ACTION` (bénévolat), comme l'avertissement de
  l'admin (`admin_tenant.py:4830`) *(choix de l'assistant)* ;
- publié ou non, proposition ou non. Une proposition en attente occupe donc le
  créneau. Sinon, deux personnes pourraient demander le même.

Une proposition **refusée** (supprimée ou archivée) libère le créneau, car elle ne
remplit plus ces conditions.

### 3.3 La fin effective d'un évènement

- `end_datetime` renseigné : c'est la fin.
- `end_datetime` vide : l'évènement occupe **jusqu'à la fin de son jour de début**,
  donc jusqu'à minuit (heure du lieu). Choix du mainteneur.

Il faut ce cas : sur le lieu de dev `lespass`, 65 évènements actifs sur 79 n'ont pas de
date de fin.

Deux autres règles de « fin » existent déjà dans le code et **ne changent pas** :
- `Event.est_termine()` (`models.py:3094`) : sans fin, l'évènement dure 24 h (vente).
- l'avertissement de l'admin (`admin_tenant.py:4822`) : sans fin, l'évènement est
  instantané (`Coalesce('end_datetime', 'datetime')`).
La nouvelle fonction de service porte un commentaire qui signale cette différence.

### 3.4 Le chevauchement

Deux créneaux `[a, b[` et `[c, d[` se chevauchent si `a < d` et `c < b`. Un évènement
qui finit à 18 h et un autre qui commence à 18 h **ne se chevauchent pas**.

### 3.5 Ce que voit le public

- Évènement **publié** : son nom et ses heures.
- Évènement **non publié** ou **proposition** : « Occupé » et ses heures, sans le nom.
- Le staff voit tous les noms.

### 3.6 La date de fin dans le formulaire

- **Obligatoire** pour tout le monde (staff et public), dans le formulaire du front
  seulement : un seul serializer, et l'agenda gagne des fins fiables pour les
  propositions suivantes *(choix de l'assistant)*. Les tests staff existants qui
  créent un évènement sans fin sont à adapter (`test_event_wizard_unifie.py`,
  `tests/e2e/test_event_quick_create_duplicate.py`).
- Elle doit être **après** le début.
- Un évènement peut durer plusieurs jours (festival) : il occupe alors tous ces jours.
- Public seulement : un début dans le passé est refusé. Le staff peut saisir un
  évènement passé *(choix de l'assistant)*.
- L'évènement créé reçoit `end_datetime`. Le brouillon en session la garde
  (`_build_draft`, `_creer_event_depuis_brouillon`).

### 3.7 Quand le serveur contrôle

1. **À l'ajout d'un brouillon** (`events_add`) : comparaison avec les évènements en
   base **et** avec les autres brouillons de la même session.
2. **À l'envoi final, public seulement** (POST de l'étape « Évènements », dans le
   bloc `atomic` de création) : nouvelle vérification de chaque brouillon. Le staff
   n'est pas revérifié : il n'est jamais bloqué. Quelqu'un a pu prendre le
   créneau entre-temps. En cas de refus, rien n'est créé, les brouillons restent en
   session, et un message nomme le brouillon en cause.
3. **En direct, pendant la saisie** (HTMX) : un message dit si le créneau saisi est
   libre. Ce contrôle aide la personne. Il ne remplace pas les deux contrôles
   ci-dessus.

**L'avertissement du staff** à l'ajout s'affiche dans le partial re-rendu (un bandeau
au-dessus de la liste des brouillons), pas par `messages` : ce partial HTMX ne les
affiche pas *(choix de l'assistant)*.

**Risques acceptés :**
- Deux envois simultanés sur le même créneau peuvent tous deux passer (pas de
  verrou). Ce sont des propositions modérées. Attention : l'avertissement de l'admin
  ne voit pas tous les conflits (il traite un évènement sans fin comme instantané),
  et l'approbation (`admin_tenant.py:5381`) ne passe pas par lui.
- Il n'existe pas d'action « refuser » : une proposition que l'admin ne traite pas
  occupe son créneau jusqu'à ce qu'il la supprime ou l'archive.

## 4. Approches envisagées

1. **Mois, puis détail du jour** — **retenue.** Grille mois rendue par le serveur,
   navigation par mois en HTMX, clic sur un jour = détail du jour + date pré-remplie.
   Les champs restent des champs natifs (accessibilité, mobile).
2. **Grille semaine × heures**, sur le modèle de `booking/partials/resource_semaine.html`.
   Écartée : découpage en cases fixes, évènements sur plusieurs jours mal affichés,
   lourd sur mobile, pas de vue d'ensemble du mois.
3. **Champs seuls, plus la liste du jour saisi.** Écartée : on ne voit rien avant
   d'avoir choisi une date, alors que le besoin est de *voir* les disponibilités.

## 5. Ce que voit la personne

```
 ‹  Décembre 2026  ›
 L  M  M  J  V  S  D
 .  .  ●  .  ●  .  .        ● = au moins un évènement ce jour-là
 ...                         jours passés grisés, non cliquables

 ── Vendredi 11 décembre ──────────
 14:00 – 18:00  Expo photo
 20:00 – minuit Occupé

 Début  [11/12/2026] [__:__]
 Fin    [11/12/2026] [__:__]
 ⚠ Ce créneau chevauche « Expo photo » (14:00 – 18:00).   ← zone aria-live
```

- Le calendrier est placé au-dessus des champs de date, dans le formulaire d'ajout
  d'un évènement (`_events_inner.html`).
- Le mois affiché au départ est le mois en cours. On ne peut pas revenir avant.
- Un clic sur un jour : le détail du jour s'affiche, et la date de début est remplie
  avec ce jour. La date de fin est remplie avec le même jour si elle est vide ou
  antérieure.
- Un jour sans évènement affiche « Rien de prévu ce jour-là ».

## 6. Forme technique décidée

- **Champs :** quatre champs natifs — `date_debut` (`type="date"`), `heure_debut`
  (`type="time"`), `date_fin`, `heure_fin`. Ils remplacent l'unique `datetime-local`.
  Le serializer `WizardEventSerializer` les combine en `datetime` et `end_datetime`,
  dans le fuseau du lieu (même conversion que le champ `datetime` actuel ; un
  middleware de fuseau existe déjà, voir `tests/pytest/test_timezone_middleware.py`).
- **Une fonction de service unique** dit quels évènements occupent un intervalle,
  avec leur fin effective (règles 3.2 et 3.3). Elle sert au calendrier, au contrôle
  en direct et aux deux contrôles serveur. Emplacement proposé : un module neuf
  `BaseBillet/agenda_disponibilites.py`.
- **Trois actions HTMX** sur `EventWizard`, chacune protégée par `_garde_acces` :
  - le mois (`?mois=AAAA-MM`) : renvoie la grille ;
  - le jour (`?jour=AAAA-MM-JJ`) : renvoie le détail du jour ;
  - la vérification (les quatre champs) : renvoie le message de la zone `aria-live`.
- **Le JavaScript se limite** à recopier la date du jour cliqué dans les champs de
  date (`data-date` sur le bouton du jour). Aucune logique métier en JS.
- La grille du mois est construite en Python simple (module `calendar`), avec **une
  seule requête** pour les évènements qui chevauchent le mois affiché.
- Accessibilité : chaque jour est un `<button>` avec un `aria-label` complet (« Vendredi
  11 décembre, 2 évènements ») ; le détail du jour et le message de vérification sont
  dans des zones `aria-live="polite"` ; `data-testid` sur la grille, chaque jour, le
  détail et le message.
- i18n : textes source en français. Signaler au mainteneur les nouvelles chaînes.

## 7. Laissé au constructeur

- Les noms exacts des actions, des URL et des gabarits partiels.
- Comment le bouton « Ajouter » se désactive pendant un chevauchement (attribut posé
  par le partial de vérification, ou swap hors-bande du bouton), ou s'il reste actif
  et que seul le refus serveur s'applique.
- Le style de la grille, en Bootstrap 5, compatible avec les skins.

## 8. Tests attendus

**pytest** (`tests/pytest/`, avec `django_db`) :
- La fonction de service : chevauchement, bords qui se touchent (pas de
  chevauchement), évènement sans fin qui occupe jusqu'à minuit, évènement sur
  plusieurs jours, archivé ignoré, sous-évènement ignoré, proposition en attente
  comptée.
- `events_add` public : créneau qui chevauche → refusé, message dans le formulaire,
  brouillon non ajouté. Créneau libre → accepté.
- `events_add` public : deux brouillons de la même session qui se chevauchent → le
  second est refusé.
- `events_add` staff : créneau qui chevauche → accepté, avec avertissement.
- Envoi final : un évènement créé entre l'ajout et l'envoi → rien n'est créé.
- Date de fin manquante ou avant le début → refusée.
- Le partial du jour ne montre pas le nom d'une proposition au public, mais le
  montre au staff.
- L'évènement créé porte bien `end_datetime`.
- Chaque test est vu échouer sur une mutation volontaire avant d'être livré.

**E2E** (`tests/e2e/`) :
- Clic sur un jour → détail affiché, date de début remplie.
- Saisie d'un créneau qui chevauche → message affiché.
- Changement de mois en HTMX.

Le fichier existant `tests/pytest/test_event_wizard_unifie.py` doit être adapté aux
quatre nouveaux champs.

## 9. Livrables

- Code + tests ci-dessus.
- `CHANGELOG/2026-12-10-calendrier-disponibilites-proposition.md` (format du skill `djc`).
- Une ligne « 05 » dans [INDEX.md](INDEX.md).
