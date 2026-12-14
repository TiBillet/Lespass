# CHANTIER 01 — Ouverture de la caisse sans carte NFC, responsable de caisse

**Date :** 2026-12-09
**Statut :** spec validée par le mainteneur (décisions §3), relue par Fable (§11), codée le 2026-12-09 (non commitée).

## 1. Le problème

Deux défauts, liés aux mêmes objets.

1. **Le tag NFC de la carte primaire circule dans les URL.** Après l'ouverture, le serveur
   redirige vers `point_de_vente/?uuid_pv=…&tag_id_cm=<TAG>`. Ensuite, chaque requête renvoie
   `tag_id_cm` : 15 gabarits, `articles.js`, 34 fonctions de `laboutik/views.py`. Le tag finit dans
   l'historique du navigateur, les journaux du proxy et Sentry. Avec un terminal appairé et ce tag,
   on se fait passer pour un gérant. L'admin dit pourtant « le tag NFC est secret ».
2. **On ne peut pas ouvrir la caisse sans carte NFC.** Un lieu sans lecteur, ou un admin dans son
   navigateur, est bloqué.

Défauts trouvés en chemin (même cause : le navigateur dit quelle carte est utilisée) :

3. **Sans `tag_id_cm`, aucune restriction.** Un terminal (TermUser) qui n'envoie pas le paramètre
   accède à tous les points de vente, même cachés, et peut clôturer. Le code pensait « sans carte =
   session admin », mais le terminal passe aussi.
4. **Opérateur incohérent.** La vente enregistre le porteur de la carte. La clôture, la sortie de
   caisse, le fond de caisse et les corrections enregistrent `request.user` (le terminal).

## 2. Ce que dit le droit (résumé de l'avis juridique)

- Identifier l'opérateur n'est **pas obligatoire** (loi, BOFiP §50 et §130, référentiel LNE),
  **sauf en mode école** (BOFiP §150, LNE exigence 5). Le mode école est désactivé aujourd'hui.
- Aucune source primaire n'exige de **PIN**. Choisir son nom dans une liste est défendable.
  Ce qui compte : **enregistrer** qui encaisse.
- NF525 (Infocert) : référentiel payant, non lu.
- Hors périmètre, déjà noté dans `TODO/COMPTABILITE-certification-NF525.md` : `Vente.operateur`
  n'entre pas dans l'empreinte HMAC.

## 3. Décisions (mainteneur, 2026-12-09)

| # | Décision |
|---|---|
| D1 | Nouveau modèle `ResponsableCaisse`. **Un compte utilisateur est obligatoire.** Il porte les droits : points de vente, mode gérant, mode recharge. |
| D2 | **Le modèle `CartePrimaire` disparaît.** La carte primaire d'un responsable est **la carte NFC de son compte** (`CarteCashless.user`). Une carte n'est primaire que si elle est liée à un compte qui est responsable. C'est un calcul, pas une table. |
| D3 | La création d'un responsable passe par un formulaire d'admin : email → `get_or_create_user` **sans mail de code**, portefeuille, puis **mail d'invitation** qui envoie vers la connexion du lieu (guichet SSO, retour sur la page du lieu). |
| D4 | `LaboutikConfiguration.ouverture_sans_carte`, **cochée par défaut** : affiche le bouton « Choisir un responsable » sur l'écran d'ouverture. |
| D5 | **La session remplace `tag_id_cm`.** Le paramètre disparaît des URL, des formulaires, du JS et des serializers. |
| D6 | **Pas de PIN** pour l'instant. |
| D7 | **Le responsable est enregistré partout** comme opérateur : vente, clôture, sortie de caisse, fond de caisse, correction de paiement, commande. |
| D8 | Carte qui signe sur l'ancien Fedow (débit FED, vidage) : la carte du responsable (c'est la carte badgée, une carte par compte), sinon la carte primaire la plus ancienne du lieu (même règle que la tireuse). |
| D9 | Un admin du lieu **sans responsable choisi** garde l'accès d'aujourd'hui (tous les points de vente, clôture permise, ni Offrir ni Recharge). Un terminal sans responsable choisi est renvoyé vers l'écran d'ouverture. |

Réponse à la question « un admin connecté peut-il ouvrir depuis son navigateur ? » : rien ne
l'empêchait côté droits (`HasLaBoutikTerminalAccess` accepte l'admin du lieu). Seule la carte NFC
manquait : un navigateur n'a pas de lecteur, hors mode démo. Avec le bouton « Choisir un
responsable », l'admin ouvre la caisse en se choisissant.

## 4. Modèle de données

### 4.1 `laboutik.ResponsableCaisse` (nouveau, TENANT_APPS)

| Champ | Type | Note |
|---|---|---|
| `uuid` | UUIDField pk | |
| `user` | OneToOneField(TibilletUser, CASCADE) | Obligatoire. Un compte = un responsable par lieu. |
| `points_de_vente` | M2M(PointDeVente, `related_name="responsables"`, blank) | Repris de `CartePrimaire`. |
| `edit_mode` | Boolean, défaut False | Mode gérant. Repris tel quel (même nom, même sens). |
| `mode_recharge` | Boolean, défaut False | Repris tel quel. |
| `datetime` | DateTimeField auto_now_add | Sert à trouver « la plus ancienne » (D8). |

Méthodes, explicites :
- `carte_primaire()` → `CarteCashless.objects.filter(user=self.user).order_by("pk").first()`.
  La règle « une seule carte par compte » est vérifiée à la liaison (anti-vol,
  `BaseBillet/views.py:1010`, `fedow_core`). Des données anciennes peuvent en avoir deux :
  on prend la première, et **toutes** ouvrent la caisse (on remonte de la carte au compte).
- `nom_affiche()` → prénom + nom du compte, sinon son email. Affiché sur le bouton de la liste.

Fonctions du module (pas de proxy, pas de manager) :
- `responsable_de_la_carte(carte)` → le `ResponsableCaisse` du compte de la carte, ou None.
- `carte_primaire_la_plus_ancienne_du_lieu()` → la carte du plus ancien responsable qui a une
  carte, ou None. Remplace `controlvanne.billing.carte_primaire_de_la_tireuse()`.

### 4.2 `LaboutikConfiguration.ouverture_sans_carte`

Boolean, défaut True. Libellé : « Ouvrir la caisse sans carte ». Aide : « Affiche un bouton
pour choisir le responsable dans une liste, à l'ouverture de la caisse. Décoché : seule la carte
NFC d'un responsable ouvre la caisse. »

### 4.3 Migrations (`laboutik`)

Trois fichiers, pour ne pas mélanger schéma et données dans une même transaction Postgres :

1. `0005_responsable_caisse` : crée `ResponsableCaisse`, ajoute `ouverture_sans_carte`.
2. `0006_cartes_primaires_vers_responsables` (RunPython, garde `schema == public` → return) :
   pour chaque `CartePrimaire` dont la carte a un compte, `get_or_create` le responsable de ce
   compte. Plusieurs cartes du même compte : **union** des points de vente, **OU** des deux
   cases, `datetime` = la plus ancienne. Une carte primaire **sans compte** ne peut pas être
   reprise (D1) : elle est **listée** dans la sortie de la migration (numéro imprimé, jamais le
   tag). `reverse_code = noop`.
3. **Reportée au déploiement suivant** : `DeleteModel(CartePrimaire)`. Entre `migrate` et le
   redémarrage, l'ancien code tourne encore et lit cette table. La classe reste dans
   `laboutik/models.py` avec un TODO ; plus aucun code ne la lit ni ne l'écrit.

**Risque de prod (à vérifier AVANT le déploiement) :** un lieu dont toutes les cartes primaires
sont anonymes perd l'ouverture par carte, et n'a aucun responsable pour la liste. Commande de
contrôle fournie dans le fichier CHANGELOG. Les cartes anonymes restent déclarées primaires sur
l'ancien Fedow : sans effet, Lespass ne les utilise plus pour signer.

## 5. Session d'ouverture

Une clé dans `request.session` (`laboutik_responsable_uuid`), posée à l'ouverture, retirée par
`GET /laboutik/caisse/` (l'écran d'ouverture). Le bridge du terminal redirige vers cet écran :
une reconnexion du terminal vide donc aussi la clé.

Un seul lecteur : `responsable_de_la_session(request)`. Il **relit le responsable en base à
chaque requête** : un droit retiré dans l'admin, ou un responsable supprimé, s'applique tout de
suite.

## 6. Écran d'ouverture

`GET /laboutik/caisse/` (`ask_primary_card.html`) :
- lecteur NFC, comme aujourd'hui ;
- si `ouverture_sans_carte` : bouton « Choisir un responsable » → `GET liste_responsables`
  (partiel : un bouton par responsable, triés par nom, bouton Retour) ;
- clic sur un nom → `POST ouvrir_par_responsable` (`responsable_uuid`) → redirection vers son
  premier point de vente visible.

`POST carte_primaire` (badge) :
1. rapatriement de la carte depuis l'ancien Fedow (inchangé) ;
2. carte → compte → responsable. Sinon « Carte inconnue » / « Carte non primaire ». Si la
   carte est encore dans l'ancienne table `CartePrimaire` (carte sans compte non reprise) :
   « Carte primaire mais non liée à un responsable. Merci de créer un responsable dans
   l'administration. » Ce cas disparaît avec la table ;
3. l'ancien Fedow confirme que la carte est primaire pour ce lieu (inchangé). Sinon refus,
   **sans rien supprimer** (il n'y a plus de table). Message : « Cette carte n'est pas déclarée
   comme carte primaire auprès de Fedow. Un admin doit enregistrer à nouveau ce responsable. » ;
4. session posée, redirection vers le premier point de vente.

`POST ouvrir_par_responsable` : **refusé côté serveur** si `ouverture_sans_carte` est décochée.
La carte du responsable, s'il en a une, est déclarée à l'ancien Fedow **sans bloquer**
(idempotent) : une carte liée au compte après la création du responsable doit pouvoir signer.
Le badge, lui, ne déclare rien : une carte posée que Fedow ne confirme pas (perte, VOID) est
refusée.

Chaque ouverture écrit un `logger.info` : responsable (uuid court), méthode (carte / liste),
terminal (uuid court du compte connecté).

## 7. Contrôles côté serveur

### 7.1 Nouvelle permission `HasResponsableCaisseEnSession` (`laboutik/permissions.py`)

Ajoutée à `CaisseViewSet`, `PaiementViewSet`, `CommandeViewSet`, `ArticlePanelViewSet`, **après**
`HasLaBoutikTerminalAccess`. Elle laisse passer :
- les actions d'ouverture : `list`, `carte_primaire`, `liste_responsables`, `ouvrir_par_responsable` ;
- le superuser et l'admin du lieu (`is_superuser or is_current_tenant_admin()`), même sans
  responsable (D9) ;
- toute requête dont la session porte un responsable existant.

Sinon : refus. Le `handle_exception` des 4 ViewSets renvoie alors un compte connecté vers
l'écran d'ouverture (redirection, ou `HX-Redirect` pour une requête htmx) au lieu d'un 403 que
htmx n'afficherait pas, en gardant `type_app` (sans lui, Android ne charge pas cordova.js).
Un visiteur non connecté garde son 403.

### 7.2 Helpers réécrits (ils prennent `request`, plus jamais un tag)

| Avant | Après |
|---|---|
| `_charger_carte_primaire(tag)` | `_trouver_le_responsable_de_la_carte(tag)` → (responsable, carte, erreur) |
| `_valider_carte_primaire_pour_pv(tag, uuid_pv)` | `_valider_acces_au_point_de_vente(request, uuid_pv)` |
| `_carte_primaire_peut_recharger(tag)` | `_le_responsable_peut_recharger(request)` |
| `_panier_peut_etre_offert(articles, tag)` | `_panier_peut_etre_offert(articles, request)` |
| `_operateur_de_la_caisse(request, tag)` | `_operateur_de_la_caisse(request)` : compte du responsable, sinon `request.user` |
| `_verifier_carte_primaire_aupres_de_l_ancien_fedow(carte_primaire_obj)` | même nom, reçoit une `CarteCashless`, ne supprime plus rien |
| — | `_carte_qui_signe(request)` / `_tag_de_la_carte_qui_signe(request)` : ordre de D8. |
| `_construire_params_ventes(uuid_pv, tag, type_app)` | `_construire_params_ventes(uuid_pv, type_app)` |
| `card_dict` construit deux fois (point_de_vente, ventes) | `_construire_card_dict(request)` : `name`, `mode_gerant`, `peut_cloturer`, `pvs_list`. Plus de `tag_id`. |

Comportements conservés :
- **Clôture** : responsable en mode gérant, ou admin sans responsable (D9). Opérateur = §7.2.
- **Vider une carte** : le responsable doit avoir accès au point de vente. On ne vide pas la
  carte qui signe. La carte qui signe vient de `_tag_de_la_carte_qui_signe`.
- **Débit FED** (`_debiter_legacy`) : signature inchangée, l'appelant passe le tag de §7.2.
- Gabarits : `{% if card.mode_gerant or not card.tag_id %}` devient `{% if card.peut_cloturer %}`.

## 8. Admin

- `ResponsableCaisseAdmin` remplace `CartePrimaireAdmin` (menu, `dashboard.py`).
- **Ajout** (`ResponsableCaisseAddForm`, ModelForm d'admin) : email, prénom, nom (facultatifs),
  points de vente, mode gérant, mode recharge.
  1. compte : `get_or_create_user(email, send_mail=False)` ; un compte non humain avec cet
     email → erreur du champ ;
  2. compte déjà responsable dans ce lieu → erreur du champ ;
  3. portefeuille Fedow : même code que `connexion_retour` (étape 6), sans bloquer ;
  4. si le compte a une carte et que le lieu est relié à l'ancien Fedow : déclaration de la
     carte primaire (code actuel de `CartePrimaireAdminForm.clean`, erreur affichée en tête) ;
  5. après l'enregistrement (`on_commit`) : mail d'invitation. Lien :
     `https://<domaine du lieu>/connexion/` (guichet SSO, retour sur la page du lieu).
     Pas de code, pas de lien magique.
- **Modification** : compte en lecture seule, **numéro imprimé** de sa carte (lecture seule, ou
  « Aucune carte »), points de vente, cases. Chaque enregistrement redéclare la carte à l'ancien
  Fedow (réponse 208 si déjà déclarée) : c'est le geste de réparation après un changement de
  carte.
- **Suppression** (unitaire et groupée) : retire la carte de l'ancien Fedow (code actuel).
- Droits : `TenantAdminPermissionWithRequest`, comme aujourd'hui.

## 9. Ce qui change ailleurs

| Fichier | Changement |
|---|---|
| `kiosk/views.py` `acces_admin` | carte → compte → responsable existe |
| `controlvanne/billing.py` | `carte_primaire_la_plus_ancienne_du_lieu()` ; plus de suppression locale |
| `QrcodeCashless/services.py` `retirer_la_carte_des_cartes_primaires` | supprimée avec ses 3 appels : une carte détachée de son compte n'est plus primaire, par calcul |
| `fedow_core/services.py` (vider et délier) | ligne `CartePrimaire...delete()` retirée, même raison |
| `laboutik/carte_primaire_ancien_fedow.py` | inchangé (reçoit une carte) ; doc mise à jour |
| `declarer_cartes_primaires_ancien_fedow` | parcourt les responsables qui ont une carte |
| `create_test_pos_data`, `demo_data_v2`, `preparer_banc_de_charge` | créent des responsables (compte + carte liée) |
| `benchmark/locust/commun.py` | ne renvoie plus `tag_id_cm` (le cookie de session suffit) |
| Tests | helper `ouvrir_la_caisse_en_session(client, responsable, carte=None)` ; fixture E2E `pos_page` ouvre par `POST ouvrir_par_responsable` |

## 10. Hors périmètre

- PIN, journal chaîné des ouvertures, `Vente.operateur` dans l'empreinte HMAC.
- Bouton « Changer de responsable » dans le header (revenir à `/laboutik/caisse/` suffit).
- Droits du panneau article (stock) : aucun contrôle de mode gérant aujourd'hui, inchangé.

## 11. Relecture Fable (2026-12-09)

Retenu et appliqué :
- **Carte liée après la création du responsable** jamais déclarée à l'ancien Fedow : déclarée à
  l'ouverture par la liste (sans bloquer), et à chaque enregistrement dans l'admin.
- **`type_app` perdu** sur la redirection « caisse fermée » et sur « Fermer la caisse » après
  clôture : gardé.
- **Refus muet** hors `CaisseViewSet` (htmx n'affiche pas un 403) : redirection sur les 4 ViewSets.
- **`DeleteModel` reporté** au déploiement suivant.
- `demo_data_v2` importait l'ancien helper : corrigé.
- Formulaire d'ajout : adresse en erreur → erreur de champ ; prénom et nom écrits seulement
  pour un compte neuf (un compte est partagé entre lieux).
- **Sur-ingénierie** : la clé de session de la carte badgée est retirée (la carte badgée est
  la carte du compte).

Non retenu, signalé au mainteneur :
- **Élévation de droits par défaut** : avec `ouverture_sans_carte` cochée par défaut (D4), tout
  bénévole devant un terminal appairé peut choisir un gérant dans la liste. Avant, il fallait la
  carte physique. Décision D4 conservée en attendant l'arbitrage.
- **Tireuse** : plus d'« auto-réparation » par suppression. Si la carte du plus ancien
  responsable n'est pas déclarée chez l'ancien Fedow, le FED est ignoré sur la tireuse
  (`logger.error`). Réparation : enregistrer ce responsable dans l'admin, ou l'ouvrir par la liste.
- Routes sans contrôle gérant (exports fiscaux, plan comptable, fond de caisse, correction de
  moyen de paiement) : existant, hors périmètre.
