# CHANTIER 05 — Lier une carte à une personne depuis l'admin

Date : 2026-12-22. Statut : **codé et testé, non commité ; page de doc en brouillon, à publier après la mise en production**.

## 1. Besoin

La fiche d'une personne (`/admin/AuthBillet/humanuser/<uuid>/change/`) permet de déclarer
une carte perdue, pas d'en lier une. On ajoute ce formulaire, avec le même mécanisme que
le champ « Numéro de carte » de l'adhésion admin, dont on corrige aussi les défauts.

## 2. Décisions du mainteneur (2026-12-22)

- D1. On saisit seulement le **numéro imprimé**. Pas de tag NFC.
- D2. Lieu courant en V2 et carte d'un lieu V1 ou inconnu : **refus avant de lier**.
- D3. Un mail prévient la personne : « La carte <NUMÉRO> a été liée à votre compte <EMAIL>
  par un·e administrateur·ice du lieu <LIEU>. »
- D4. Carte primaire déclarée à l'ancien Fedow **seulement si la personne est responsable
  de caisse** dans ce lieu. Vaut pour la fiche, l'adhésion et le QR code.
- D5. Les corrections de l'adhésion admin sont dans ce chantier.
- D6. On ne crée **jamais** de carte chez Fedow. La copie locale est fabriquée d'après la
  fiche rendue par Fedow, comme au premier scan en caisse.

## 3. Faits vérifiés dans le code

- `GET card/{id}/` (Fedow, `CardAPI.retrieve`) cherche le tag NFC, pas le numéro.
- `card/{numero}/card_number_retrieve` rend `wallet_uuid`, `is_wallet_ephemere` et
  `origin` (avec `place.uuid` et `place.lespass_domain`). Ni tag, ni uuid.
- `wallet/linkwallet_card_number` rend la fiche complète (`CardValidator`).
- Fedow refuse une carte déjà liée (400). Il refuse une deuxième carte (409) seulement si
  le portefeuille a déjà des lignes de jetons.
- Le client `card_number_retrieve` rend `None` pour toute réponse autre que 200 : une panne
  ressemble à une carte inconnue.
- « Carte perdue » détache la carte mais ne rend pas l'argent fusionné.
- « Carte perdue » retire la carte primaire de tous les lieux (`primary_places.clear()`).
- `CarteService.lier_a_user` rattrape les adhésions anonymes dans le lieu d'origine de la
  carte. `fabriquer_le_miroir_de_la_carte` ne les rattrape pas.
- `change_form_after_template` est rendu **dans** le `<form>` de la fiche.
- L'import de cartes de Fedow accepte un numéro différent du début de l'uuid.
- Le `changeform` de l'admin est atomique : un appel réseau y serait sans retour arrière.

## 4. Conception

### 4.1 Client Fedow (`fedow_connect/fedow_api.py`)

`card_number_retrieve` : 404 en JSON -> `None` ; toute autre réponse que 200 -> exception
(même règle que `retrieve`).

### 4.2 Service commun (`QrcodeCashless/services.py`)

Imports de `BaseBillet` et `laboutik` dans les fonctions (app partagée -> apps de lieu).

`verifier_la_carte_a_lier(fedow_api, utilisateur, numero_de_carte)` — le portefeuille de la personne est déjà
déclaré par l'appelant. Lève une exception qui porte `message_pour_l_ecran` :
1. format : 8 hexadécimaux, en majuscules (même motif que `MOTIF_TAG_NFC`) ;
2. pas déjà de carte, lu chez Fedow **sans cache** (`retrieve_by_signature`) ;
3. carte connue de Fedow, et vierge (`is_wallet_ephemere`) ;
4. D2 : lieu courant V2, carte absente de la base locale, lieu d'origine V1 ou inconnu
   -> refus (réutilise `_trouver_le_lieu_d_origine`).
Fedow en panne -> `FedowInjoignable`.

`lier_la_carte_par_numero(fedow_api, utilisateur, numero_de_carte, admin, ip)` — JAMAIS dans un `atomic` :
1. `linkwallet_card_number`. En cas d'échec, relire la carte : si elle est déjà sur le
   portefeuille de la personne (réponse perdue), continuer avec la fiche de
   `retrieve_card_by_signature`. Sinon, exception avec `message_pour_l_ecran` ;
2. vider le cache `wallet_user_<uuid>` (10 s) : sans cela, la fiche montre le solde
   d'avant la liaison ;
3. `terminer_la_liaison_de_la_carte` (4.3) ;
4. journal : admin, personne, carte (identifiants courts) ;
5. mail D3 par `send_email_generique.delay`.
Rend les avertissements à montrer. Un échec des étapes 3 à 5 n'annule pas la liaison chez
Fedow : avertissement et `logger.error`.

### 4.3 Fin de liaison, commune à l'admin et au QR code

`terminer_la_liaison_de_la_carte(fedow_api, utilisateur, fiche_fedow, ip)` reprend la fin de
`ScanQrCode.lier`, qui l'appelle à son tour :
1. aligner les cartes locales sur Fedow, puis relier la copie locale ;
2. rattacher les adhésions anonymes du lieu courant qui portent ce numéro ;
3. D4 : si un `ResponsableCaisse` existe pour cette personne dans ce lieu, déclarer sa
   carte. On déplace `_declarer_la_carte_du_responsable_sans_bloquer` de
   `laboutik/views.py` vers `laboutik/carte_primaire_ancien_fedow.py`. Elle rend un
   booléen. La présence du responsable est testée avant tout appel réseau.
Rend les avertissements. Le QR code les journalise, sans les montrer.
Le `is_primary` de la fiche rendue par `linkwallet_*` concerne le lieu d'origine de la
carte : ne pas s'en servir.

### 4.4 Fiche de la personne

- `admin_my_cards` passe `fedow_a_repondu` au gabarit. Le formulaire s'affiche si
  `fedow_a_repondu` et aucune carte. Sinon, un message dit que Fedow ne répond pas.
- Deux actions POST dans `MyAccount`, droits `TenantAdminPermission`, numéro validé par un
  serializer DRF : `admin_verifier_une_carte` (rend la confirmation : numéro, email, lieu
  d'origine, avertissement sur l'argent) et `admin_lier_une_carte` (refait toutes les
  vérifications, lie).
- Retour dans un **partiel HTML**, pas par `django.messages` (deux pièges écrits dans
  `tests/PIEGES.md`) : `admin_lier_une_carte` rend `wallet_info.html` à jour, avec le
  résultat dans une zone `aria-live="polite"`.
- Le bloc est dans le `<form>` de la fiche : aucun `<form>` ajouté, boutons
  `type="button"`, Entrée neutralisée dans le champ, `hx-disabled-elt="this"`.
- La confirmation s'affiche dans une zone à part, sans remplacer le champ (la caméra
  resterait allumée).
- Champ : `CardNumberQrScanWidget().render(nom, "", attrs={"id": ...})`. L'id est
  obligatoire, le script en dérive tous les siens.
- Le formulaire va dans `wallet_info.html` (un test compte les `fieldset` de
  `right_and_wallet_info.html`). `data-testid` partout, textes `_()` en français.

### 4.5 Adhésion admin

- `clean_email` déclare le portefeuille, comme aujourd'hui, avec `self.fedowAPI` (deux
  fichiers de tests simulent `Administration.admin_tenant.FedowAPI`). Panne -> erreur de
  formulaire, plus d'erreur 500.
- `clean_card_number` appelle `verifier_la_carte_a_lier`.
- La liaison `on_commit` passe de `form.save` à `MembershipAdmin.save_model`, qui a la
  requête. Seulement à la création, et si un numéro est saisi.
- Le rappel `on_commit` attrape **toute** exception (une erreur 500 ferait renvoyer le
  formulaire et doublerait l'adhésion) : message à l'écran et `logger.error`.
- `lier_la_carte_a_l_adherent_chez_fedow` est remplacée par le service 4.2.
- Texte d'aide : « L'argent présent sur cette carte sera versé sur le compte. »

### 4.6 Bouton « Flasher »

Décision du mainteneur : le bouton reste, sur l'adhésion et aussi sur la fiche de la personne.
Le script demande le numéro imprimé à `MyAccount.admin_numero_de_la_carte` (réservé aux
admins), à partir de l'uuid du QR code. Une carte absente de la base locale garde le calcul
par les 8 premiers caractères de l'uuid : si ce numéro est faux, la vérification le refuse.

## 5. Tests

- Client Fedow : 404 JSON -> `None` ; 404 HTML et 500 -> exception.
- Service, contre le vrai Fedow de dev : cas nominal, carte absente en local, carte déjà
  liée, personne avec carte, réponse perdue, copie locale en retard, D2 (V1, inconnu, déjà
  copiée), lieu courant V1, panne, solde juste après la liaison, adhésions anonymes, mail
  (numéro, email, lieu).
- D4 : responsable, non responsable, échec ; par l'admin, `lier` et `remplacer`.
- Vues : droits, GET refusé, personne d'un autre lieu -> 404, ids du champ présents.
- Adhésion : panne Fedow -> erreur de formulaire, aucune adhésion. Le rappel `on_commit`
  est testé seul pour le message, car la fixture l'exécute après la fin de la requête.
- E2E : fiche -> saisie -> confirmation -> carte affichée. Script du champ exécuté après
  injection htmx.
- À réécrire : les deux tests de `test_membership_card_wallet_fedow.py` qui importent
  `lier_la_carte_a_l_adherent_chez_fedow`.
- Chaque test est vu échouer sur une mutation volontaire.

## 5 bis. Relecture Fable du 2026-12-22

Aucun point bloquant. Retenus : vérification qui écrivait dans un `atomic`, cache du solde,
retour par partiel, échec de l'étape 1, `on_commit` qui ne lève jamais, réutilisation de
l'existant. Écarté après essai : le texte `gettext_lazy` dans un contexte Celery, qui se
sérialise bien ici.

## 6. Hors chantier

Commande `lier_carte`, liaison en caisse (`_declarer_adherent_au_reseau`), Fedow lui-même.
Aucune migration.
