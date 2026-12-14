# Instagram

TiBillet publie sur le compte Instagram du lieu :

- un post quelques jours avant l'événement (7 jours par défaut) ;
- une story la veille ;
- une story le jour J.

Instagram n'accepte pas de lien cliquable dans un post. Le modèle de texte dit donc
« Infos et billets : lien dans la bio ». Mettez le lien de votre billetterie dans la bio.

**Ce qu'il faut :**

- un compte Instagram **professionnel** (Créateur ou Entreprise). Un compte personnel ne
  marche pas. La conversion se fait dans les paramètres d'Instagram et se défait. Pas
  besoin de Page Facebook.
- un compte Facebook pour ouvrir la console Meta (« Meta for Developers »).
- 20 à 30 minutes, une seule fois.

**Pourquoi créer une « app » ?** Pour publier, Instagram exige une application déclarée chez
Meta. Chaque lieu crée la sienne : une app commune à tous les lieux partagerait les mêmes
limites, et Meta pourrait la couper pour tout le monde.

## 1. Récupérer l'adresse de retour

Dans l'administration du lieu : **Réseaux sociaux**, **Configuration**, onglet **Instagram**.
Copiez l'**Adresse de retour à déclarer chez Meta**. Elle servira à l'étape 4.

![L'onglet Instagram et l'adresse de retour](captures/20-instagram-onglet.jpg)

Elle est sur le domaine principal de votre lieu. Si ce domaine change, il faudra la
redéclarer chez Meta.

## 2. Le mode développement, en deux mots

Une app Meta naît en **mode développement**. Dans ce mode, elle ne marche qu'avec les comptes
déclarés dans ses rôles : ici, le compte Instagram du lieu. Ça suffit pour publier pour de vrai.

Ce que le mode développement **ne demande pas** :

- pas d'examen de l'app par Meta (« App Review ») ;
- pas de vérification d'entreprise ;
- pas de portefeuille business.

Ces étapes ne servent qu'à ouvrir l'app à des comptes inconnus. Le lieu publie seulement sur
son propre compte : il reste en mode développement.

**Les consoles Meta changent souvent.** Si un libellé ne correspond plus, gardez la logique :
le bon identifiant (étape 4), toutes les autorisations (étape 4), l'adresse de retour à
l'identique (étape 4), le rôle de testeur (étape 5).

## 3. Créer l'app dans la console Meta

1. Ouvrez [developers.facebook.com/apps](https://developers.facebook.com/apps) et
   connectez-vous avec Facebook. À la première visite, Meta vous fait créer un compte
   développeur et accepter ses conditions.
2. Cliquez sur **Créer une application**.
   Une fenêtre « Il existe une nouvelle façon de créer des applications avec Meta » peut
   bloquer la page sans se fermer : cliquez sur son propre bouton **Créer une application**.
3. **Détails** : un nom (par exemple « TiBillet Mon Lieu ») et votre e-mail.
   Ce nom s'affiche sur l'écran d'autorisation d'Instagram. Il se change plus tard.
4. **Cas d'utilisation** : cochez **Gérer les messages et les contenus sur Instagram**.
   Ne prenez pas un cas centré sur « Facebook Login » : ses autorisations ne conviennent pas.
5. **Entreprise** : choisissez **Je ne veux pas associer de portefeuille business pour le
   moment**.
6. **Conditions requises** : en mode développement, Meta affiche « Aucune exigence
   identifiée ».
7. Terminez la création. Le dernier bouton vaut acceptation des conditions de Meta.

## 4. Configurer l'app

Dans le tableau de bord de l'app, ouvrez **Cas d'utilisation**, puis la ligne **Instagram**.

**a. Les autorisations.** Onglet **Autorisations et fonctionnalités**.
TiBillet utilise `instagram_business_basic` et `instagram_business_content_publish`.
Mais Meta vérifie **toutes** les autorisations du cas d'utilisation, pas seulement celles que
TiBillet demande : une seule autorisation non ajoutée bloque la connexion.
Cliquez donc sur **Ajouter** sur **chaque** ligne de la liste, jusqu'à ce qu'elles soient toutes
« Prête pour le test ».

- Le bouton « Ajouter toutes les autorisations requises » n'en ajoute qu'une partie.
  Vérifiez ligne par ligne.
- Une autorisation marquée « Trouvé dans 2 cas d'utilisation » ouvre une fenêtre de
  confirmation. Validez-la, sinon rien n'est enregistré.

**b. L'adresse de retour.** Onglet **Configuration de l'API avec connexion Instagram**,
étape **Configurez la connexion professionnelle Instagram**, bouton **Configurer** : collez
l'adresse de retour copiée à l'étape 1, **à l'identique** (même `https://`, pas de `/` en
plus ou en moins).

**c. Les identifiants.** Sur le même onglet, relevez :

- l'**ID d'app Instagram** ;
- la **Clé secrète de l'app Instagram** (bouton « Afficher »).

**Attention, piège :** la console affiche deux identifiants. L'« ID de l'app » en haut de la
console (celui qu'on voit dans l'adresse de la page) **n'est pas** le bon. Il faut l'**ID
d'app Instagram**, affiché dans le cas d'utilisation Instagram. Les confondre donne une erreur
d'autorisation peu claire.

## 5. Déclarer le compte du lieu comme testeur

Sans cette étape, l'autorisation échoue, même si tout le reste est juste.

1. Console Meta : **Rôles dans l'application**, puis **Ajouter des personnes**.
2. Section « Rôles supplémentaires », choisissez **Testeur(se) Instagram**, puis tapez le
   nom du compte Instagram du lieu (sans `@`).
3. Cliquez **deux fois** sur **Ajouter** : le premier clic valide le nom, le second envoie
   l'invitation. Le statut passe à « En attente ».
4. Dans Instagram, connecté avec le compte du lieu : **Paramètres**, **Applications et sites
   Web**, onglet **Invitations à tester**, puis **Accepter**.
   Accepter vaut acceptation des conditions de Meta. On peut se retirer depuis la même page.

## 6. Connecter le compte dans TiBillet

1. Revenez dans l'onglet **Instagram** de la configuration.
2. **ID de l'app Instagram** : collez l'ID d'app Instagram.
3. **Nouvelle clé secrète de l'app Instagram** : collez la clé secrète.
4. Enregistrez. La case **Clé secrète enregistrée** est cochée. Tant que l'ID et la clé ne
   sont pas enregistrés, le bouton **Connecter Instagram** reste grisé.
5. Cliquez sur **Connecter Instagram**.
6. Instagram s'ouvre : connectez-vous avec le compte du lieu et autorisez l'app.
   L'écran liste les accès demandés, chacun avec un interrupteur, tous allumés.
   **N'éteignez aucun interrupteur**, sinon la connexion échoue.
7. Vous revenez dans TiBillet : « Compte Instagram connecté. »

![Le compte Instagram connecté](captures/21-instagram-connecte.jpg)

La clé secrète n'est jamais réaffichée. Laissez le champ vide pour garder la clé actuelle.

## Le renouvellement

La connexion Instagram dure 60 jours. TiBillet la renouvelle tout seul. Si le renouvellement
échoue, le récap du matin dit « Le jeton Instagram n'a pas pu être renouvelé : reconnectez le
compte ». Cliquez alors à nouveau sur **Connecter Instagram**.

## Si la connexion échoue

- Le compte Instagram est-il **professionnel** ?
- L'invitation de testeur est-elle **acceptée** dans Instagram ?
- L'ID collé est-il l'**ID d'app Instagram**, pas l'ID de l'app Meta ?
- L'adresse de retour est-elle déclarée **à l'identique** chez Meta ?
- Toutes les autorisations du cas d'utilisation sont-elles « Prête pour le test » ?
- Un interrupteur a-t-il été éteint sur l'écran d'autorisation ?

Changer l'ID de l'app efface la clé secrète enregistrée : recollez-la.
