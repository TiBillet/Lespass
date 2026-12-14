# OPENBADGE — Chantier 01 : badges simples

**Date :** 2026-12-06
**Statut :** spec validée par le mainteneur le 2026-12-06 ; chantier codé (voir PLAN-01.md).
**App :** `openbadge/` (nouvelle app de lieu, dans `TENANT_APPS`)

---

## 1. Intention

Un lieu veut reconnaître les personnes qui font des choses avec lui. Il veut aussi pouvoir
leur écrire **en groupe** : « tous les cuisiniers », « tous les bénévoles du festival »,
« tous les stagiaires de la formation ».

Il crée donc des **badges** avec des noms libres. Un badge est donné à une personne :
- à la main, par un admin ;
- tout seul, quand la personne agit : elle achète un billet, prend une adhésion, s'inscrit
  à une tâche bénévole ou réserve une ressource ;
- sur demande : la personne clique « Je veux ce badge », un admin accepte.

Exemples donnés par le mainteneur :
- La tâche « Cuisine » donne le badge « Cuisinier ».
- L'inscription gratuite à une formation donne « Stagiaire ».
- L'adhésion à l'association donne « Adhérent ».

**Le badge est une reconnaissance, gardée à vie.** C'est le sens d'un OpenBadge. Rien ne le
retire tout seul : ni la fin d'une adhésion, ni un désistement. Seul un admin peut le retirer.

**Les messages envoyés aux détenteurs d'un badge sont des messages pratiques**, du même type
que des messages transactionnels. Ce n'est pas de la newsletter. La personne donne son accord
en faisant l'action qui donne le badge (s'inscrire, acheter, adhérer). Aucune case
« newsletter » n'est demandée.

Ce chantier ouvre la future app « Badges et valorisation ». Plus tard, elle reprendra ce que
fait `~/Gits/OpenBadge` : export OB 3.0, endossement entre lieux, critères, parcours.

## 2. Objectifs, non-objectifs, anti-objectifs

**Objectifs du chantier 01**
1. Le lieu crée ses badges : un nom, une description et une couleur.
2. Un champ « Badges à donner » sur les fiches admin des produits (billets et adhésions), des
   événements, des tâches bénévoles, des plannings de bénévoles et des ressources.
3. L'attribution automatique, au bon moment, pour chacune de ces sources.
4. L'attribution et le retrait à la main, dans la fiche utilisateur de l'admin.
5. Chaque attribution pousse la personne vers Brevo (une liste par badge) et vers Ghost (une
   étiquette au nom du badge).
6. « Mon compte » affiche les badges de la personne. Elle peut y demander les badges ouverts
   à la demande.
7. Une demande de badge envoie tout de suite un mail aux admins. Elle apparaît aussi dans le
   récap du matin.
8. Sur le planning public des bénévoles, une pastille de couleur s'affiche à côté du prénom,
   avec une légende.
9. Un bouton « Donner aux personnes déjà concernées » sur la fiche d'un badge : le rattrapage
   du passé (§5.9).
10. Un module « Badges et valorisation » (`module_openbadge`), éteint par défaut, avec sa
   section dans le menu de l'admin.

**Non-objectifs (plus tard)**
- Le format Open Badges : JSON-LD, signature, image « bakée », page publique de vérification.
- L'endossement entre lieux, les critères, les niveaux et les parcours (voir FossBadge).
- L'image ou l'icône du badge : la couleur suffit pour ce chantier.
- La gestion des abonnements Ghost (newsletter générale ou « infos pratiques »).
- Les badges partagés entre lieux : chaque lieu a les siens.
- L'API v2 pour les badges.
- Le retrait automatique d'un badge.
- Le retrait côté Brevo et Ghost quand un admin retire un badge : il se fait à la main dans
  Brevo ou Ghost (décision du mainteneur, 2026-12-06).
- Les sources qui ne passent par aucun déclencheur : l'ancienne caisse V1 via Fedow
  (`fedow_connect/views.py`) et l'import d'adhésions (`Administration/importers/`).

**Anti-objectifs (ce chantier serait raté si…)**
- … l'attribution d'un badge pouvait faire échouer une vente, une adhésion ou une
  inscription. Le badge vient **après** : un échec de Brevo ou de Ghost ne casse rien.
- … une personne recevait deux fois le même badge, ou deux fois le même envoi Brevo/Ghost.
- … un lieu sans le module voyait un champ, un menu ou une pastille de badge.
- … le code devenait illisible à cause d'une mécanique générique. On reste FALC : on écrit
  explicitement chaque source, et on ne passe jamais par une `GenericForeignKey`.

## 3. Contraintes du projet

- **Multi-tenant.** Les comptes (`TibilletUser`) vivent dans le schéma `public` : ils sont
  communs à tous les lieux. Les badges, eux, sont dans le schéma du lieu. Un badge appartient
  donc à un seul lieu. La FK vers `settings.AUTH_USER_MODEL` depuis une app de lieu existe
  déjà : c'est le cas d'`InscriptionBenevole.user`.
- **Le mot « badge » est déjà pris** pour la badgeuse (la pointeuse) :
  - `Product.BADGE = 'G'` ;
  - la vue `BaseBillet/views.py:5091` `class Badge`, sur la route `badge` ;
  - `adhesion_badge_callback` ;
  - `partials/badge_switch.html`.

  Le nouveau code ne réutilise aucun de ces noms. L'app s'appelle `openbadge`. Dans
  « Mon compte », l'action s'appelle `openbadges`.
- **Le modèle `Tag`** (étiquettes des événements et des produits) n'a aucun rapport avec les
  badges. On n'y touche pas.
- **Conventions :** FALC, `viewsets.ViewSet` explicite, serializers DRF dans les vues, HTMX,
  i18n avec un texte source en français, `aria-*`, `data-testid`. Dans l'admin Unfold, les
  styles sont écrits en ligne (inline). Un fichier `CHANGELOG/` est obligatoire.
- **Droits :** `request.user.is_superuser or request.user.is_current_tenant_admin()`.
  `is_staff` n'est jamais utilisé.
- **Les tâches Celery partent après le commit**, avec `transaction.on_commit`. Le projet a un
  piège connu à ce sujet (issue 117, voir `tests/pytest/test_taches_celery_apres_commit_issue_117.py`).

## 4. Approches envisagées

Le vrai choix porte sur la façon de relier un badge à ce qui le donne.

1. **Retenue : un champ ManyToMany `badges_a_donner` sur chaque source** (Product, Event,
   TacheBenevole, PlanningBenevole, Resource).
   - Dans l'admin, c'est un champ natif avec autocomplétion. Le code d'attribution se lit
     d'une traite : `tache.badges_a_donner.all()`.
   - Coût : une migration dans `BaseBillet` et une dans `booking`.
2. **Écartée : tout côté badge** (« donné par ces produits, ces tâches… »).
   - Les migrations restent dans `openbadge`.
   - Mais afficher l'option dans la fiche du produit, comme le veut le mainteneur, demande un
     champ de formulaire écrit à la main, avec son enregistrement, dans 5 admins.
3. **Écartée : une table générique de règles** (badge, type d'objet, id).
   - Elle repose sur une `GenericForeignKey`, que l'admin gère mal. C'est de la magie, que
     FALC refuse.

Choix du mainteneur : **approche 1** (2026-12-06).

## 5. Ce qui est décidé

### 5.1 Les modèles (`openbadge/models.py`)

**`Badge`** — la définition, propre au lieu.

| Champ | Type | Rôle |
|---|---|---|
| `uuid` | UUID, clé primaire | |
| `nom` | CharField(100), unique | Affiché partout. C'est aussi l'étiquette Ghost et le nom de la liste Brevo. |
| `description` | TextField, vide permis | Ce que reconnaît le badge. Affichée dans « Mon compte ». |
| `couleur` | CharField(7), un code hexadécimal | La pastille du planning et de « Mon compte ». |
| `peut_etre_reclame` | Boolean, False par défaut | Libellé : « Peut être réclamé par tous les utilisateurs ». |
| `brevo_list_id` | Integer, vide permis, non modifiable dans l'admin | Rempli au premier envoi vers Brevo. |
| `created_at` | DateTime auto | |

**`AttributionDeBadge`** — la personne X a reçu le badge Y.

| Champ | Type | Rôle |
|---|---|---|
| `uuid` | UUID, clé primaire | |
| `badge` | FK Badge, `PROTECT` | Un badge déjà donné ne se supprime pas par accident. |
| `user` | FK `AUTH_USER_MODEL`, `PROTECT` | Même choix qu'`InscriptionBenevole.user`. |
| `attribue_le` | DateTime auto | |
| `origine` | CharField, avec des choix | `ADMIN`, `DEMANDE`, `ADHESION`, `BILLET`, `BENEVOLAT`, `RESSOURCE`. |
| `detail_de_l_origine` | CharField(255), vide permis | Un texte lisible, par exemple « Tâche Cuisine, mardi 12/12 ». Il deviendra plus tard la « preuve » (evidence) OB. |
| `attribue_par` | FK user, vide permis | L'admin, pour `ADMIN` et `DEMANDE`. |

Contrainte : une seule attribution par couple (`badge`, `user`).

**`DemandeDeBadge`** — « Je veux ce badge ».

| Champ | Type | Rôle |
|---|---|---|
| `uuid` | UUID, clé primaire | |
| `badge` | FK Badge, `CASCADE` | |
| `user` | FK user, `PROTECT` | |
| `statut` | Choix `EN_ATTENTE` / `ACCEPTEE` / `REFUSEE` | |
| `created_at` | DateTime auto | Sert aussi au récap du matin. |
| `traitee_le` | DateTime, vide permis | |
| `traitee_par` | FK user, vide permis | |

Contrainte : une seule demande `EN_ATTENTE` par couple (`badge`, `user`). C'est une contrainte
conditionnelle (`UniqueConstraint` avec une `condition`).

**Le champ `badges_a_donner`** est un `ManyToManyField("openbadge.Badge", blank=True,
related_name=…)` sur ces 5 modèles :
- `BaseBillet.Product` (billets et adhésions) ;
- `BaseBillet.Event` ;
- `booking.TacheBenevole` ;
- `booking.PlanningBenevole` ;
- `booking.Resource`.

**Configuration**
- `Configuration.module_openbadge` : un BooleanField, `False` par défaut.
- `BrevoConfig.brevo_folder_id` : un Integer, vide permis. C'est le dossier Brevo « TiBillet »
  dans lequel on range les listes.

### 5.2 Une seule fonction pour attribuer un badge (`openbadge/services.py`)

```
attribuer_un_badge(user, badge, origine, detail_de_l_origine="", attribue_par=None)
```

Ce que fait cette fonction :
- Elle ne fait rien si le module est éteint, ou si `user` est `None`.
- Elle fait un `get_or_create` sur (`badge`, `user`). Si la personne a déjà le badge, rien ne
  change : on garde la première origine.
- Elle ne lance **pas** l'envoi vers Brevo et Ghost : c'est le `post_save` décrit juste
  en dessous qui le fait, pour tous les chemins.

Et une petite fonction pour une source :
```
attribuer_les_badges_de(objet_source, user, origine, detail_de_l_origine)
```
Elle appelle la première pour chaque badge de `objet_source.badges_a_donner`.

**L'attribution à la main dans l'admin** (inline, §5.6) ne passe pas par
`attribuer_un_badge`. Un `post_save` sur `AttributionDeBadge` (`created=True`) programme donc
l'envoi Brevo/Ghost : c'est **le seul** endroit qui lance cet envoi, quel que soit le chemin.
`attribuer_un_badge` se contente de créer la ligne.

### 5.3 Quand le badge est donné automatiquement

Le code a plusieurs chemins par source. Le repérage du 2026-12-06 donne les points d'accroche
suivants. Pour chaque source, on choisit **un seul** point, qui couvre tous les chemins.

| Source | Point d'accroche | Badges donnés | À qui |
|---|---|---|---|
| **Adhésion** | `BaseBillet/triggers.py` `demander_les_taches_d_une_adhesion_payee` (appel explicite). Ce point couvre l'admin (même une adhésion offerte), la caisse V2, l'API v2, le 0 €, Stripe et les renouvellements. | `adhesion.price.product.badges_a_donner` | `adhesion.user` (on ne fait rien si `None`) |
| **Billet** | Un `post_save` sur `Reservation`, dans `openbadge/signals.py`. Il n'agit que si le statut fait partie des « réservations acquises » : `P`, `PE`, `PN`, `V`, `FA`. Il faut un signal, car plusieurs chemins créent une réservation directement en `V`, sans passer par la machine à états (admin, caisse, API v2). **Le receveur lit les billets en `transaction.on_commit`**, jamais tout de suite : voir l'encadré ci-dessous. | `reservation.event.badges_a_donner`, et les `badges_a_donner` des produits des billets (`ticket.pricesold.productsold.product`) | `reservation.user_commande` |
| **Inscription bénévole** | Un `post_save` sur `InscriptionBenevole` (`created=True`). Il couvre la vue publique, l'inscription par l'équipe, l'API v2 et les commandes de démo. | `besoin.tache.badges_a_donner` et `besoin.planning.badges_a_donner` | `inscription.user` |
| **Réservation de ressource** | Un `post_save` sur `booking.Booking`. Il n'agit que si le statut est acquis : `PA`, `FU` ou `FR`. (`AU` existe dans les choix, mais aucun code ne le pose.) Il couvre le gratuit, Stripe (`trigger_C`), l'admin et le panier. | `booking.resource.badges_a_donner` | `booking.user` |

Ce qui ne donne **pas** de badge : `F` (billet gratuit, email pas encore vérifié), les statuts
d'attente et les annulations. Quand l'email est vérifié, le billet passe à `FA` : le badge
part à ce moment-là.

**Ressource gratuite, email non vérifié (`FR`) : le badge part tout de suite.** Pour une
ressource, `FR` ne passe jamais à `FU` : la vérification de l'email (`activator_free_reservation`,
`BaseBillet/signals.py`) ne traite que les `Reservation`. Le moteur compte déjà `FR` comme une
place occupée. Sans badge en `FR`, la personne ne l'aurait jamais. *(Choix de l'auteur de la spec.)*

Pourquoi des signaux ici, alors que le projet préfère les appels explicites : pour les billets
et les ressources, il n'existe aucune fonction unique de confirmation (une dizaine de chemins
pour les billets, quatre pour les ressources). Un signal par modèle reste le seul point
unique. Chaque receveur commence par un commentaire FLUX qui liste les chemins couverts.

Le `get_or_create` rend les signaux sans danger : une réservation enregistrée plusieurs fois
ne donne le badge qu'une fois.

**Contrainte : le receveur de `Reservation` lit les billets après le commit.** Sur les chemins
« directement en `V` », la réservation est enregistrée **avant** ses billets :
- la caisse : `laboutik/views.py:9054` (`Reservation.objects.create(status=VALID)`, puis les billets) ;
- l'admin : `Administration/admin_tenant.py:5644-5660` (`super().save()`, puis `Ticket.objects.create`).

Lu tout de suite, `reservation.tickets` serait vide. Les badges des produits seraient alors
perdus, en caisse sans email. Le receveur programme donc l'attribution en
`transaction.on_commit`. Ce report protège aussi la vente : une erreur d'attribution ne peut
plus l'annuler (anti-objectif 1). Pour la même raison, les quatre sources attribuent en
`on_commit`.

Le test « réservation passée en `V` sans la machine à états » crée les billets **après** la
réservation. Sinon, il serait vert à tort.

**Inscription bénévole : le badge part dès la création.** `InscriptionBenevole` n'a pas de
statut. Contrairement aux billets `F` et aux ressources `FR`, on n'attend pas la vérification
de l'email : la personne est connue de l'équipe du lieu. *(Choix de l'auteur de la spec.)*

**Un badge retiré peut revenir.** Si la personne refait une action qui donne ce badge (un
renouvellement d'adhésion, un nouvel achat, une nouvelle inscription), elle le reçoit à
nouveau. Le retrait n'est pas mémorisé. C'est cohérent avec « une action = le badge ».
*(Choix de l'auteur de la spec.)*

**Les billets donnent le badge à l'acheteur seulement** (`user_commande`). Les autres
personnes nommées sur les billets n'ont pas de compte.

### 5.4 L'envoi vers Brevo et Ghost (`openbadge/tasks.py`)

Une tâche Celery `envoyer_le_badge_vers_brevo_et_ghost(uuid_de_l_attribution)`, lancée en
`on_commit` par le `post_save` de `AttributionDeBadge`.

**Ghost.** Si `GhostConfig` est rempli :
`send_to_ghost_email(user.email, nom, etiquettes_en_plus=[badge.nom])`. C'est la fonction qui
existe déjà (`BaseBillet/tasks.py`) : elle crée le membre, ou ajoute l'étiquette qui manque.
On ne touche pas aux abonnements. Une personne absente de Ghost y est créée avec l'abonnement
par défaut : c'est accepté pour ce chantier.

**Brevo.** Si `BrevoConfig.api_key` est rempli :
1. Le dossier : si `brevo_folder_id` est vide, on crée le dossier « TiBillet »
   (`ContactsApi.create_folder(CreateUpdateFolder(name="TiBillet"))`) et on garde son id. Chez Brevo, une liste doit être dans un
   dossier : `folder_id` est obligatoire dans `CreateList`.
2. La liste : si `badge.brevo_list_id` est vide, on crée une liste au nom du badge
   (`create_list`) et on garde son id.

   **Contrainte :** le rattrapage lance des centaines de tâches à la fois, et Brevo accepte
   deux dossiers ou deux listes du même nom. Les étapes 1 et 2 se font donc dans une
   transaction, sous `select_for_update` de la ligne `BrevoConfig`, puis de la ligne `Badge`.
   Une seule tâche crée ; les autres relisent l'id. Chaque enregistrement passe par
   `save(update_fields=[…])`, pour ne jamais réécrire un id avec une valeur périmée.
3. Le contact : `create_contact(CreateContact(email=…, list_ids=[badge.brevo_list_id],
   update_enabled=True))`. Cet appel crée le contact, ou le met à jour s'il existe. Il
   l'ajoute à la liste sans le retirer des autres.

On utilise le SDK `sib_api_v3_sdk` 7.6.0, déjà installé. Le résultat est écrit dans
`BrevoConfig.last_log` (`save(update_fields=["last_log"])`), comme le fait aujourd'hui
`send_to_brevo`. La clé est chiffrée : on la lit avec `brevo_config.get_api_key()`. En cas d'erreur de l'API,
la tâche lève l'exception : elle remonte dans Sentry. La vente ou l'inscription est déjà
enregistrée, elle n'est pas touchée.

Le `send_to_brevo` actuel des adhésions (contact créé, sans liste, si la case newsletter est
cochée) **reste tel quel**. Il relève de la newsletter, et non des badges.

### 5.5 « Mon compte »

- Nouvelle action `MyAccount.openbadges` → `/my_account/openbadges/`. Elle n'existe que si le
  module est actif (sinon 404).
- Un lien vers cette page sur l'accueil du compte, dans les deux skins
  (`pages/templates/pages/V2/vues/compte/index.html` et `classic/vues/compte/index.html`),
  avec la même condition que `module_benevolat`.
- La page a deux blocs :
  1. **Mes badges** : la pastille, le nom, la description, la date et l'origine lisible.
  2. **Badges à demander** : les badges `peut_etre_reclame=True` que la personne n'a pas
     encore. Chacun a un bouton « Je veux ce badge » (`hx-post`). Après le clic, le bouton
     devient « Demande envoyée ». Si une demande est déjà en attente, le bouton affiche
     directement « Demande envoyée ».
- `POST /my_account/<uuid_du_badge>/demander_openbadge/` : une `@action(detail=True,
  methods=["POST"])` de `MyAccount`, comme `cancel_reservation`. MyAccount est enregistré par
  le routeur DRF : ses actions de détail ont la forme `/my_account/<pk>/<action>/`.
  La validation passe par un serializer DRF.
  Le badge doit pouvoir être réclamé, la personne ne doit pas l'avoir, et aucune demande ne
  doit être en attente. La vue crée la `DemandeDeBadge`, puis programme en `on_commit` le
  mail aux admins.

### 5.6 L'admin

- **Section du menu « Badges et valorisation »**, visible si `module_openbadge` est actif.
  Elle contient deux entrées : « Badges » et « Demandes de badge ».
- **`BadgeAdmin`** : liste avec le nom, la couleur, le nombre de détenteurs et « réclamable ».
  Sur la fiche, un champ en lecture seule « Donné automatiquement par » liste les fiches qui
  donnent le badge, et un onglet « Détenteurs » (lecture seule) liste les détenteurs (nom,
  date, origine).
- **`DemandeDeBadgeAdmin`** : liste filtrée par défaut sur `EN_ATTENTE`, statut en pastille
  de couleur. Deux actions :
  « Accepter » et « Refuser ».
  - **Accepter** : `attribuer_un_badge(…, origine=DEMANDE, attribue_par=request.user)`, la
    demande passe en `ACCEPTEE`, et un court mail part à la personne.
  - **Refuser** : la demande passe en `REFUSEE`. Aucun mail n'est envoyé.
- **Emplacement :** `Administration/admin/openbadge.py`. Il est importé pour son effet de bord
  dans `Administration/admin_tenant.py`, comme `benevolat`. Sans cet import, les admins ne sont
  pas enregistrés, et l'autocomplétion des sources plante (`admin.E039`).
  `BadgeAdmin.search_fields = ["nom"]` est requis par l'autocomplétion.
- **`HumanUserAdmin`** (`Administration/admin_tenant.py:1335`) : un onglet « Badges »
  (`AttributionDeBadge`, avec `fk_name = "user"` : le modèle a deux FK vers l'utilisateur)
  qu'on peut modifier, avec l'autocomplétion sur le badge. On peut
  ajouter et supprimer des lignes. Elle n'apparaît que si le module est actif (`get_inlines`,
  comme `EventAdmin` le fait pour `module_reseaux_sociaux`). Une ligne ajoutée ici a
  l'origine `ADMIN` et `attribue_par` = l'admin, posés dans `save_formset`.
- **L'onglet « Badges »** sur `TicketProductAdmin`, `MembershipProductAdmin`,
  `PassProductAdmin` (un pass est un produit billet), `EventAdmin`, `TacheBenevoleAdmin`,
  `PlanningBenevoleAdmin` et `ResourceAdmin` (décision du mainteneur, 2026-12-07 : un onglet
  plutôt qu'une section du formulaire). C'est une inline Unfold `tab = True` sur la table de
  liaison du champ `badges_a_donner` (`BadgesADonnerInline`, une classe fille par modèle),
  avec l'autocomplétion sur le badge. Elle est ajoutée par `get_inlines`
  (`inlines_avec_l_onglet_badges`) seulement si le module est actif : module éteint, pas
  d'onglet. Le champ lui-même n'est jamais dans le formulaire. En haut de l'onglet, un encadré
  reprend le texte d'aide du champ (« Ces badges sont donnés à la personne quand elle
  [achète / adhère / s'inscrit / réserve]. ») et rappelle l'usage Brevo/Ghost.
- **Le module** : une entrée `module_openbadge` dans `MODULE_FIELDS`
  (`Administration/admin/dashboard.py`). La bascule passe par le mécanisme existant
  (`module_toggle`). Les tests du tableau de bord lisent `MODULE_FIELDS` sans liste codée en
  dur (`tests/pytest/test_admin_tableau_de_bord.py`). Modèle de test à suivre :
  `tests/pytest/test_benevolat_module.py`.

### 5.7 Le mail immédiat et le récap du matin

- **Mail aux admins** à chaque nouvelle demande. On suit le modèle de
  `send_membership_pending_admin` (`BaseBillet/tasks.py:663`) : les adresses viennent de
  `client_admin=connection.tenant`, avec un repli sur `Configuration.email`, et l'envoi passe
  par `send_email_generique`. Le mail dit « Prénom Nom demande le badge X », avec un lien vers
  la liste des demandes.
- **Le récap du matin** : une nouvelle rubrique « Demandes de badge », construite par
  `_construire_la_rubrique` sur les `DemandeDeBadge` créées la veille, et ajoutée à
  `fonctions_des_rubriques` dans `rubriques_de_la_veille`
  (`Administration/recap_quotidien.py`). Une ligne de cette rubrique : « Prénom Nom → Badge »,
  avec un lien vers la demande. La rubrique n'apparaît que si le module est actif.

### 5.8 Le planning public des bénévoles

- `booking/benevolat.py` `case_du_besoin` ajoute à chaque personne la liste de ses badges dans
  ce lieu (le nom et la couleur). La requête des inscriptions précharge les attributions,
  pour éviter une requête par personne.
- `booking/templates/booking/benevolat/partials/besoin.html` affiche, à côté du prénom, une
  pastille de couleur par badge, avec `title` = le nom du badge. Pour les lecteurs d'écran, la
  pastille a `aria-hidden="true"` et le nom est donné en texte `visually-hidden`.
- Sous la grille, une **légende** liste les badges présents sur la page (la pastille et le nom).
  La légende est dans `partials/zone.html` : chaque action sur un besoin (« Je viens », « Me
  retirer ») renvoie toute la zone, et la légende est recalculée avec la grille.
- Les badges de toutes les personnes de la semaine sont lus en **une** requête
  (`badges_des_personnes_inscrites`), puis passés à `case_du_besoin`.
- Rien ne s'affiche si le module est éteint.

### 5.9 Le rattrapage : « Donner aux personnes déjà concernées »

Le cas : un lieu crée « Adhérent » et l'ajoute à son adhésion, alors qu'il a déjà 300
adhérents. Ou il ajoute « Cuisinier » à une tâche qui a déjà 30 inscrits. Sans rattrapage,
la liste Brevo démarre vide. (Décision du mainteneur, 2026-12-06.)

- Un bouton sur la fiche admin du badge (une action de fiche Unfold, `actions_detail`).
- Il parcourt les sources liées à ce badge et donne le badge à chaque personne concernée. Il
  applique les **mêmes règles** qu'en temps réel (§5.3) :
  - produits d'adhésion : `Membership.objects.filter(price__product=produit,
    last_contribution__isnull=False, user__isnull=False)`. C'est le critère « a payé » déjà
    utilisé par le projet (`AuthBillet/serializers.py`). Il inclut les adhésions annulées
    après paiement (cohérent avec « à vie ») et celles de l'ancienne caisse V1. Les adhésions
    importées n'ont pas de `last_contribution` : elles ne sont pas rattrapées ;
  - produits de billet et événements : les `Reservation` dans un statut acquis, à
    l'acheteur ;
  - tâches et plannings : les `InscriptionBenevole` de leurs besoins ;
  - ressources : les `Booking` en `PA`, `FU` ou `FR`.
- Chaque attribution passe par `attribuer_un_badge` (`origine` = celle de la source,
  `detail_de_l_origine` = « Rattrapage »). Le `get_or_create` ignore les personnes qui ont
  déjà le badge. Le bouton peut donc être cliqué plusieurs fois sans danger.
- Les envois vers Brevo et Ghost partent un par un, en tâche de fond, par le `post_save`
  habituel (§5.2), pour les nouveaux détenteurs.
- **Le bouton renvoie aussi vers Brevo et Ghost tous les détenteurs déjà présents.** Ces
  appels sont sans danger quand on les répète (`update_enabled=True`, étiquette déjà posée).
  C'est la façon de rattraper un envoi qui a échoué (erreur de Brevo, quota) : la tâche ne
  se relance pas toute seule.
- Un message dans l'admin donne le nombre de badges donnés et le nombre d'envois lancés.
- Le parcours tourne dans la requête de l'admin. Les volumes d'un lieu (quelques milliers de
  lignes au plus) le permettent.

## 6. Tests attendus

pytest (`tests/pytest/`) :
- `attribuer_un_badge` : création, aucun doublon, aucun effet si le module est éteint ou si
  `user` est `None`.
- Chaque source donne ses badges : adhésion payée (admin et 0 €), réservation passée en `V`
  sans la machine à états, réservation `F` qui ne donne rien puis `FA` qui donne, inscription
  bénévole (tâche et planning), ressource `FU` / `PA`. Le test des billets crée les billets
  après la réservation (§5.3).
- La tâche Brevo/Ghost, avec le SDK et `requests` simulés (mock) : dossier et liste créés une
  seule fois, `update_enabled=True`, l'étiquette Ghost envoyée.
- Une demande : validation (badge non réclamable, badge déjà détenu, demande déjà en
  attente), mail aux admins programmé, acceptation qui donne le badge.
- La rubrique du récap.
- Le rattrapage : il donne le badge aux personnes des quatre sources, ignore les statuts non
  acquis, et un second clic ne crée rien.
- L'admin : l'inline et les champs absents quand le module est éteint, présents quand il est
  actif.
- Vérification par mutation (règle du projet) : chaque test est vu échouer sur une mutation
  volontaire.

E2E (Playwright) : le bouton « Je veux ce badge » dans « Mon compte » (swap HTMX), et les
pastilles et la légende sur le planning public.

## 7. Laissé au constructeur

- Les noms exacts des `related_name` et l'ordre des champs dans les fieldsets.
- Le texte exact des mails et de l'origine lisible.
- La validation du format de la couleur (`RegexValidator` sur `#RRGGBB`), et un contraste
  suffisant si la couleur sert de fond à du texte.
- Le découpage en migrations, dans le respect de l'ordre de dépendance : `openbadge` d'abord,
  puis `BaseBillet` et `booking`.
- Le domaine du module dans `MODULE_FIELDS`, et son icône.
- Le plan d'implémentation, découpé en étapes testables.
