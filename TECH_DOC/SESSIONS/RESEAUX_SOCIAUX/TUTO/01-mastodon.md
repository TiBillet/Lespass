# Mastodon

TiBillet publie sur le compte Mastodon du lieu :

- un post quelques jours avant l'événement (7 jours par défaut), avec ses images ;
- une relance le jour J.

Le compte peut être sur n'importe quelle instance (mastodon.social, piaille.fr, etc.).

## 1. Créer une application sur votre instance

1. Connectez-vous à Mastodon avec le compte du lieu.
2. Ouvrez **Préférences**, puis **Développement**.
3. Cliquez sur **Nouvelle application**.
4. **Nom de l'application** : `TiBillet` (ou ce que vous voulez).
5. Dans **Portées**, cochez seulement ces trois cases :
   - `read:accounts`
   - `write:statuses`
   - `write:media`

   Décochez les autres portées cochées par défaut (`read`, `write`, `follow`, `profile`).
6. Cliquez sur **Envoyer**.
7. Ouvrez l'application créée. Copiez **Votre jeton d'accès**.

Ce jeton donne le droit de publier sur votre compte. Ne le donnez à personne d'autre.

## 2. Coller le jeton dans TiBillet

1. Dans l'administration du lieu : **Réseaux sociaux**, **Configuration**, onglet **Mastodon**.
2. **Adresse de l'instance Mastodon** : l'adresse de votre instance, par exemple
   `https://mastodon.social`.
3. **Nouveau jeton Mastodon** : collez le jeton.
4. Enregistrez.

![L'onglet Mastodon de la configuration](captures/10-mastodon-onglet.jpg)

TiBillet vérifie le jeton auprès de votre instance :

- **Jeton accepté** : le message « Compte Mastodon connecté : … » s'affiche, avec le nom du
  compte. La limite de caractères de votre instance est lue aussi.
- **Jeton refusé** : un message d'erreur s'affiche. Le jeton n'est pas enregistré.
  Vérifiez l'adresse de l'instance et les trois portées.

Le jeton n'est jamais réaffiché : le champ reste vide. Laissez-le vide pour garder le jeton
actuel.

![Le compte Mastodon connecté](captures/11-mastodon-connecte.jpg)

## 3. Et ensuite ?

Préparez l'annonce dans l'onglet **Réseaux sociaux** de l'événement, puis passez son statut
de com' à **Com' à faire** : voir la page [Réseaux sociaux](https://notes.liiib.re/docs/889a3159-a3c9-4cef-92c1-7b03a94c4837/).

**Les mentions** s'écrivent avec l'instance : `@artiste@mastodon.social`.

**La longueur** : TiBillet refuse d'enregistrer un texte plus long que la limite de votre
instance (souvent 500 caractères), mentions comprises.

## Changer d'instance

Changer l'adresse de l'instance efface l'ancien jeton et le nom du compte. Collez le jeton du
nouveau compte en même temps.
