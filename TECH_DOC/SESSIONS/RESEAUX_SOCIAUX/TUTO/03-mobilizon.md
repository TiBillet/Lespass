# Mobilizon

[Mobilizon](https://joinmobilizon.org) est un agenda libre et fédéré. Un événement publié
dans un groupe Mobilizon est visible sur l'instance du groupe et sur tout le fédivers
(Mastodon compris).

Mobilizon ne reçoit pas d'annonces : il reçoit **une copie de chaque événement** du lieu,
dans le groupe Mobilizon du lieu.

- La copie est créée quand l'événement est publié, dans les 10 minutes.
- Elle est mise à jour à chaque enregistrement de l'événement : nom, date, description,
  image, adresse.
- Elle est **annulée** (pas supprimée) si l'événement est dépublié, archivé ou supprimé
  avant son début.
- Une fois l'événement commencé, plus rien n'est envoyé.
- Le bouton de participation de Mobilizon renvoie vers la billetterie TiBillet.

Le statut de com' n'a aucun effet sur Mobilizon : la copie suit seulement la publication de
l'événement.

**Événements jamais copiés :**

- les événements marqués **Évènement non fédéré** (bloc « Publier » de l'événement) ;
- les sous-événements ;
- les événements externes.

**Ce qu'il faut :** un compte sur une instance Mobilizon (par exemple
[mobilizon.fr](https://mobilizon.fr)), avec un profil. Le groupe peut être créé depuis
TiBillet.

## 1. Renseigner l'instance

1. Dans l'administration du lieu : **Réseaux sociaux**, **Configuration**, onglet
   **Mobilizon**.
2. **Adresse de l'instance Mobilizon** : par exemple `https://mobilizon.fr`.
3. Enregistrez. La page revient sur le premier onglet : rouvrez l'onglet **Mobilizon**.
   Le bouton **Connecter Mobilizon** est maintenant actif.

![L'onglet Mobilizon, avant la connexion](captures/30-mobilizon-onglet.jpg)

## 2. Connecter le compte

1. Cliquez sur **Connecter Mobilizon**.
2. Vous partez sur votre instance. Connectez-vous avec le compte du lieu.
3. Mobilizon demande d'autoriser TiBillet : cliquez sur **Autoriser**.

![L'écran d'autorisation de Mobilizon](captures/31-mobilizon-autoriser.jpg)

4. Vous revenez dans TiBillet : « Mobilizon connecté. »

## 3. Choisir ou créer le groupe

TiBillet lit les groupes où votre compte peut publier : ceux dont vous êtes créateur,
administrateur ou modérateur. Un simple membre ne peut pas publier pour le groupe.

- **Un seul groupe** : il est choisi d'office.
- **Plusieurs groupes** : choisissez-le dans **Groupe Mobilizon où publier**, puis
  enregistrez.
- **Aucun groupe** : cliquez sur **Créer le groupe « nom du lieu »**. TiBillet crée le groupe
  sur votre instance, avec le nom, la description courte et l'adresse du lieu. Votre profil
  en devient l'administrateur.

![Plusieurs groupes : choisissez celui où publier](captures/32b-mobilizon-choisir-groupe.jpg)

![Aucun groupe : le bouton Créer le groupe](captures/32-mobilizon-creer-groupe.jpg)

Dès que le groupe est choisi, les événements publiés et à venir y sont copiés.

![Le compte Mobilizon connecté et son groupe](captures/33-mobilizon-connecte.jpg)

## 4. Suivre les copies

Chaque copie apparaît dans la page **Publications** (réseau « Mobilizon », format
« Événement ») et dans l'onglet **Réseaux sociaux** de l'événement, avec son lien « Voir ».
Une copie annulée affiche « Annulée sur Mobilizon ».

![Les copies dans la page Publications](captures/35-mobilizon-publications.jpg)

![L'événement copié sur Mobilizon, avec le bouton « Aller à la réservation »](captures/34-mobilizon-copie.jpg)

**En cas d'échec**, les admins du lieu reçoivent un e-mail avec le message d'erreur.

**La connexion** est renouvelée chaque nuit. Si le renouvellement échoue, le récap du matin
le dit : cliquez à nouveau sur **Connecter Mobilizon**.

## Changer d'instance ou de groupe

- Changer d'instance efface la connexion. Les événements déjà copiés ne sont pas recopiés
  sur la nouvelle : enregistrez-les à nouveau.
- Changer de groupe : les nouveaux événements vont dans le nouveau groupe. Les copies déjà faites
  restent dans l'ancien ; leur prochaine mise à jour peut échouer (message dans l'onglet).
