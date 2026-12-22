# Wizard court : 4 écrans, sans recherche Tiers-Lieux

**Statut :** validé par le mainteneur le 2026-12-22.

## Pourquoi
Le wizard de création d'un lieu est trop long et trop compliqué. L'essentiel doit tenir
sur un seul écran. Le reste se remplit dans l'admin, une fois le lieu créé.

## Approches
- **A. Retirer seulement la recherche Tiers-Lieux.** Toujours 6 écrans. Écartée.
- **B. 4 écrans. Retenue.**
- **C. Une seule page, code compris.** Formulaire long, code au milieu de la saisie. Écartée.

## Ce qui est construit
1. **Vous** : prénom, nom, e-mail (une seule fois), CGU, anti-spam.
2. **Code** : 6 chiffres.
3. **Votre lieu** : nom, adresse web, adresse sur la carte (facultative), puis « Créer mon espace ».
4. **Création** : attente, puis lien vers l'admin.

### Règle de l'adresse
- Rue, code postal et ville vides : pas d'adresse. Un point posé par erreur est ignoré.
- Un seul des trois rempli : erreur claire, les trois sont demandés.
- Les trois remplis sans point sur la carte : adresse gardée, sans coordonnées.

### Retiré
- Étapes « Adresse » (fusionnée), « Présentation » et « Évènements » : vues, routes, gabarits, serializers, tests.
- Recherche Tiers-Lieux : wizard, proposition d'évènement, `BaseBillet/services/tiers_lieux.py`, `tierslieux_search.js`.

### Gardé
- Les champs et les valeurs `STEP_*` de `WaitingConfiguration` : aucune migration.
- Un brouillon arrêté sur une étape retirée reprend à « Votre lieu ».
- `onboard/tasks.py` recopie encore textes, logo et évènements : des brouillons en cours peuvent
  les porter. À supprimer dans une version suivante.
- Dans la proposition d'évènement : recherche parmi les adresses du lieu, création d'un lieu, carte.
