# Réseaux sociaux

Le module « Réseaux sociaux » annonce vos événements à votre place.

- Sur **Instagram** : un post quelques jours avant, une story la veille, une story le jour J.
- Sur **Mastodon** : un post quelques jours avant, une relance le jour J.
- Sur **Mobilizon** : une copie de l'événement dans le groupe du lieu, tenue à jour.

Vous préparez les textes et les images une fois. TiBillet publie aux bonnes dates.

Une page par réseau explique comment le connecter :

- [Mastodon](https://notes.liiib.re/docs/9501285b-713a-49a6-a821-d2cb850a7620/) : le plus simple, 5 minutes.
- [Instagram](https://notes.liiib.re/docs/668e276e-a6a8-47ff-94f0-08f9add2f936/) : il faut créer une « app » chez Meta, 20 à 30 minutes.
- [Mobilizon](https://notes.liiib.re/docs/942e2354-aa64-41d0-912e-cbf2fa978565/) : 5 minutes.

## 1. Allumer le module

1. Ouvrez l'administration de votre lieu, puis le **Tableau de bord**.
2. Le module est encore en test : il est caché. Allumez **Découvrir plus de modules**, au-dessus
   de la liste des modules.
3. Dans le domaine **Réseau**, allumez **Réseaux sociaux**, puis confirmez avec
   **J'ai compris et je teste !**

![Le module Réseaux sociaux dans le tableau de bord](captures/01-module.jpg)

Une entrée **Réseaux sociaux** apparaît dans le menu, section **Réseau**. Elle mène à deux pages :

- **Configuration** : vos comptes, le rythme des annonces et les modèles de texte ;
- **Publications** : ce qui est prévu, publié ou en échec.

![Les deux pages du module](captures/01b-pages-du-module.jpg)

## 2. La page Configuration

Elle a six onglets.

| Onglet | Ce qu'on y fait |
|---|---|
| Mastodon | Connecter le compte Mastodon du lieu |
| Instagram | Connecter le compte Instagram du lieu |
| Mobilizon | Connecter le compte Mobilizon et choisir le groupe |
| Rythme | Choisir les jours et les heures des annonces |
| Images | Choisir la mise en forme des images par défaut |
| Modèles de texte | Écrire les textes de départ de chaque annonce |

![La page Configuration, onglet Rythme](captures/02-rythme.jpg)

**Le rythme, par défaut :**

| Annonce | Quand |
|---|---|
| Post Instagram et post Mastodon | 7 jours avant, à 12 h |
| Story Instagram de la veille | la veille, à 16 h |
| Story Instagram du jour J | le jour J, à 10 h |
| Relance Mastodon | le jour J, à 10 h |

Les heures sont celles de votre lieu.

**Les modèles de texte** servent de point de départ. Ils peuvent contenir des mots entre
accolades, remplacés par les informations de l'événement :

| Mot | Remplacé par |
|---|---|
| `{nom}` | le nom de l'événement |
| `{date}` et `{heure}` | la date et l'heure de début |
| `{lieu}` | le nom de l'adresse de l'événement |
| `{lien}` | le lien vers la page de l'événement |
| `{mentions}` | les comptes à mentionner, tapés dans l'événement |
| `{description_courte}` | la description courte de l'événement |
| `{description_longue}` | la description longue de l'événement |

![L'onglet Modèles de texte](captures/03-modeles.jpg)

**Les images** : l'onglet **Images** choisit la mise en forme par défaut des images Instagram
(« Fond flouté » au départ). Chaque événement peut en changer.

![L'onglet Images](captures/02b-images.jpg)

## 3. Préparer l'annonce d'un événement

Ouvrez l'événement dans l'administration, puis son onglet **Réseaux sociaux**.

![L'onglet Réseaux sociaux d'un événement](captures/04-onglet-evenement.jpg)

1. **Les comptes à mentionner.** Tapez-les séparés par des espaces.
   - Instagram : `@artiste @partenaire`
   - Mastodon, avec leur instance : `@artiste@mastodon.social`
2. **Les textes.** Ils sont déjà remplis à partir des modèles. Relisez-les et corrigez-les.
   La case **Régénérer les textes depuis le modèle** les remet à zéro à l'enregistrement.
3. **Les images** (Instagram seulement). Par défaut, c'est l'image de l'événement.
   Vous pouvez en mettre une autre pour le post et pour la story.
   Sous chaque image, deux aperçus :
   - **Recadrée** : l'image remplit le cadre, ses bords sont coupés ;
   - **Fond flouté** : l'image reste entière, sur un fond fait de la même image floutée.

   Choisissez avec le bouton sous l'aperçu.

![Les deux aperçus d'une image : recadrée et fond flouté](captures/05-apercus.jpg)

4. **Enregistrez.**

## 4. Lancer la programmation

Dans l'événement, bloc **Interne (non publié)**, passez le **Statut de la com'** à
**Com' à faire**, puis enregistrez.

![Le statut de la com'](captures/06-statut.jpg)

TiBillet vérifie que tout est prêt :

- l'événement est publié ;
- au moins un réseau est connecté ;
- les textes ne sont pas vides ;
- une image est là pour Instagram.

Sinon, un message en rouge dit ce qui manque, et le statut reste à « Com' à faire ».
Corrigez, puis enregistrez à nouveau.

![Un message quand rien n'est connecté](captures/06b-statut-erreur.jpg)

Si tout est prêt, le statut passe à **Programmée** : les annonces partiront aux bonnes dates.

![Le statut Programmée](captures/06c-statut-programmee.jpg)

Quand toutes les annonces sont parties, le statut passe à **Faite**.

**Bon à savoir :**

- Vous changez la date de l'événement : les annonces sont reprogrammées.
- Vous dépubliez ou archivez l'événement : les annonces prévues sont retirées, le statut
  revient à « Com' à faire ».
- Vous programmez tard : un post « avant l'événement » dont la date est passée part tout de
  suite. Une story ou une relance dont la date est passée n'est pas créée.

## 5. Suivre les publications

La page **Publications** liste toutes les annonces du lieu : date, événement, réseau, état
(Prévue, En cours, Publiée, Échec), lien « Voir » et message d'erreur.

![La liste des publications](captures/07-publications.jpg)

La même liste, limitée à l'événement, est en bas de son onglet **Réseaux sociaux**.

**En cas d'échec du post « avant l'événement »**, les admins du lieu reçoivent un e-mail
avec le message d'erreur et un bouton vers l'événement.

**Le récap du matin** signale aussi un compte Instagram ou Mobilizon à reconnecter.
