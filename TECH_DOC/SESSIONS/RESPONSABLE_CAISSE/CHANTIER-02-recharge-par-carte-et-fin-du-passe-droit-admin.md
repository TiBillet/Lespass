# CHANTIER 02 — Recharge seulement après un badge, et fin du passe-droit admin

**Date :** 2026-12-10
**Statut :** spec, à relire (Fable), puis à coder après la suite complète en cours.
**Suite de :** `CHANTIER-01-ouverture-sans-carte.md` (commité dans `a413b48a`).

---

## 1. Le problème

Deux trous restent après le chantier 01.

**1.1. N'importe qui peut recharger en choisissant un nom dans la liste.** L'option
« Ouvrir la caisse sans carte » est cochée par défaut. Devant une tablette, un bénévole
choisit un responsable en « mode recharge » dans la liste, et recharge des cartes : il
crée de l'argent sur une carte, sans avoir la carte primaire de ce responsable.

**1.2. Un admin du lieu ouvre la caisse sans être responsable.** La permission
`HasResponsableCaisseEnSession` laisse passer un admin du lieu sans responsable en
session (`laboutik/permissions.py:55`). Il suffit de taper l'adresse
`/laboutik/caisse/point_de_vente/?uuid_pv=…`. Dans ce mode, aucune règle de responsable
ne s'applique :

| | Admin sans responsable, aujourd'hui |
|---|---|
| Points de vente | tous (`_valider_acces_au_point_de_vente` ne restreint rien) |
| Clôture | oui (`_construire_card_dict` : `peut_cloturer: True`) |
| Opérateur enregistré | son compte (`_operateur_de_la_caisse`, repli `request.user`) |
| Carte NFC obligatoire | ignorée : un admin responsable « carte seule » contourne sa règle |

## 2. Les décisions du mainteneur (2026-12-10)

- **D1.** Un responsable en « mode recharge » ouvre la caisse **seulement avec sa carte
  NFC primaire**. Il est traité comme un responsable « Ouverture par carte NFC
  uniquement » : absent de la liste, et un POST forcé est refusé. S'il n'a pas de carte,
  il ne peut pas ouvrir : c'est voulu, ça le force à faire une carte.
- **D2.** Le vidage de carte reste possible pour tout bénévole (rembourser les clients).
  Rien ne change.
- **D3.** Plus de passe-droit admin. Toute requête de caisse a un responsable en session.
  Un admin ouvre comme tout le monde (badge, ou liste s'il est choisissable). Un admin
  qui n'est pas responsable crée sa fiche dans l'admin.
- **D4.** La déclaration de la carte à l'ancien Fedow à l'ouverture par la liste
  (`_declarer_la_carte_du_responsable_sans_bloquer`) reste telle quelle. Une panne part
  dans le journal (Sentry) : on veut le savoir, pas le cacher. Pas de tâche Celery, pas
  de délai d'attente réduit (sur-ingénierie).
- **D5.** Rejetés : bloquer l'enregistrement d'un responsable dans l'admin quand Fedow
  est en panne (on garde le blocage actuel), et refuser « carte NFC uniquement » pour un
  compte sans carte.

## 3. Les changements de code

### 3.1. Qui est choisissable dans la liste (D1)

`laboutik/models.py` — une fonction de module, à côté de `responsable_de_la_carte` :

```python
def responsables_choisissables_dans_la_liste():
    """Les responsables qu'on peut choisir sans poser de carte : ni « carte NFC
    uniquement », ni « mode recharge » (la recharge crée de l'argent : elle exige la
    carte primaire posée). Lue par la liste ET par l'ouverture : les deux doivent
    dire la même chose, sinon un POST forcé ouvrirait ce que la liste cache."""
    return ResponsableCaisse.objects.select_related("user").filter(
        carte_nfc_obligatoire=False,
        mode_recharge=False,
    )
```

Une fonction et non deux filtres recopiés : la liste et l'ouverture sont une seule règle
de sécurité. Si elles divergent, un POST forcé passe.

`laboutik/views.py` :
- `liste_responsables` : `responsables_choisissables_dans_la_liste()`.
- `ouvrir_par_responsable` : `responsables_choisissables_dans_la_liste().filter(uuid=…).first()`.

`laboutik/models.py` — `help_text` de `ResponsableCaisse.mode_recharge` complété :
« … Un responsable en mode recharge ouvre la caisse seulement avec sa carte NFC
primaire. » Migration `laboutik 0008` (AlterField, aucun SQL).

### 3.2. Fin du passe-droit admin (D3)

Toute requête de caisse a un responsable en session. Les branches « admin sans
responsable » disparaissent :

| Endroit | Aujourd'hui | Après |
|---|---|---|
| `laboutik/permissions.py:55` | `if est_admin_du_lieu(user): return True` | supprimé. `est_admin_du_lieu` n'a plus d'appelant hors `views.py:3578` → supprimée aussi |
| `views.py:3578` `_renvoyer_vers_l_ecran_d_ouverture_si_caisse_fermee` | un admin n'est pas renvoyé | supprimé : tout compte connecté sans responsable est renvoyé vers l'écran d'ouverture |
| `_valider_acces_au_point_de_vente` | sans responsable : aucune restriction | la branche « sans responsable » est supprimée (la permission garantit le responsable) |
| `_construire_card_dict` | `responsable is None` → `peut_cloturer: True` | branche supprimée |
| `_operateur_de_la_caisse` | repli `request.user` | renvoie `responsable.user` |
| `_le_responsable_peut_recharger`, `_panier_peut_etre_offert`, `_carte_qui_signe` | branches `responsable is None` | à relire une par une : supprimer celles qui ne servent qu'à l'admin |
| `views.py:3977` `point_de_vente()` | `responsable is not None and responsable.mode_recharge` | appelle `_le_responsable_peut_recharger(request)` |
| `views.py:4200` `cloturer()` | `if responsable is not None and not responsable.edit_mode` | `if not responsable.edit_mode` (commentaire `:4194` à corriger) |
| `views.py:14822` `vider_carte` | `if responsable is not None:` avant le contrôle du PV | contrôle sans condition |

**Branche `None` À GARDER :** `_construire_state(..., responsable=None)` (`views.py:367`)
est appelée sans responsable par l'écran d'ouverture (`:3678`) et d'autres écrans
(`:4111`, `:9848`, `:6525`). La supprimer ferait planter l'écran d'ouverture.

**Docstrings à corriger :** `laboutik/permissions.py:9-18`, `views.py:1423`, `:2754-2758`,
`:3490`, `tests/pytest/fabriques_responsable_caisse.py:11-12`.

**Route utilisée par l'admin Django : `charger_plan_comptable`.** Le bouton « Charger le
plan par défaut » de la liste du plan comptable poste vers `/laboutik/caisse/charger-plan-comptable/`
(`Administration/admin/laboutik.py:2196`, `Administration/templates/admin/comptable/changelist_before.html:105`).
Sans caisse ouverte, il serait refusé et l'admin renvoyé vers `/laboutik/caisse/`. On
déplace donc l'action dans `CompteComptableAdmin.get_urls()` (à côté de
`verifier-le-plan`, `Administration/admin/laboutik.py:2199`), avec la permission de
l'admin du lieu, et on la retire du `CaisseViewSet`. Test à adapter :
`tests/pytest/test_plan_comptable_unique.py:1010`.

**Règle d'écriture :** pas de garde « au cas où » sur `responsable is None` là où la
permission le garantit. Si une route échappe à la permission par erreur, on veut le
plantage (Sentry), pas un comportement silencieux.

**À vérifier pendant le codage :**
- les actions de `ACTIONS_DE_L_ECRAN_D_OUVERTURE` (`list`, `carte_primaire`,
  `liste_responsables`, `ouvrir_par_responsable`) n'appellent aucun helper qui suppose un
  responsable ;
- les exports (`export_fiscal`, `export_fec`, `export_csv_comptable`) et
  `imprimer_duplicata_z` ne sont appelés que depuis les écrans de la caisse
  (`ClotureCaisseAdmin` de `Administration/admin/laboutik.py:1563` n'est pas enregistré,
  `comptabilite/admin.py:128` a sa propre route). Ils exigeront donc une caisse ouverte.
  `charger_plan_comptable` est l'exception, traitée ci-dessus ;
- une clé API (`HasLaBoutikTerminalAccess`) sans session était déjà refusée par
  `HasResponsableCaisseEnSession` : rien ne change pour elle.

### 3.3. Fixtures de démo (`create_test_pos_data`)

| Responsable | Carte | mode_recharge | Dans la liste |
|---|---|---|---|
| Caissier Démo | `A49E8E2A` | oui | **non** (D1) : ouvre par badge |
| Gérante Carte Seule | `CA15E001` | oui | non |
| Bénévole Avec Carte | `CA15E002` | **non** (était oui) | oui |
| Bénévole Sans Carte | aucune | non | oui |
| Ancienne carte primaire sans compte | `CA15E003` | — | — |

« Bénévole Avec Carte » perd le mode recharge : sinon la liste ne garderait aucun cas
« avec carte ». Le cas « recharge par badge » est couvert par le Caissier Démo.
`get_or_create` n'écrase pas une ligne existante : après un flush, rien à faire ; sur une
base non vidée, `mode_recharge` de « Bénévole Avec Carte » reste à oui (acceptable en
dev, le mainteneur flushe). Le commentaire `create_test_pos_data.py:1404` (« ouvre par sa
carte ET par la liste ») devient faux : à corriger.

## 4. Les tests

### 4.1. Nouveaux tests (`tests/pytest/test_caisse_responsable_ouverture.py`)

1. Un responsable en mode recharge n'est pas dans la liste, et un POST forcé
   `ouvrir_par_responsable` n'ouvre pas la caisse.
2. Un admin du lieu sans responsable en session est renvoyé vers l'écran d'ouverture
   (`point_de_vente`) et reçoit un refus sur une action de paiement (`moyens_paiement`).
3. Inverser ou supprimer les tests existants du cas « admin sans responsable », y compris
   dans les fichiers qui ouvrent déjà une session : `rg "sans responsable" tests/pytest`.
   Déjà repérés : `test_retour_carte_recharge.py:425`, `test_caisse_ecrit_la_vente.py:1691`,
   `test_paiement_complementaire.py:158`, `test_rapatriement_carte_points_de_scan.py:433`,
   `test_plan_comptable_unique.py:1010`.

Vérification par mutation : retirer `mode_recharge=False` du filtre → le test 1 échoue ;
remettre la ligne admin dans la permission → le test 2 échoue.

### 4.2. Tests existants : environ 40 fichiers pytest à adapter

Environ 40 fichiers appellent la caisse avec un client admin, sans session de responsable
(`test_avoirs_ecrivent_la_vente.py`, `test_lecteurs_montants_entiers.py`,
`test_pos_retour_consigne.py`, `test_stock_negatif.py`, `test_paiement_especes_cb.py`, …).
**Il n'y a pas de fixture commune** : chaque fichier fabrique son client (`force_login`)
dans son propre helper. L'adaptation se fait donc fichier par fichier.

Outil, dans `tests/pytest/fabriques_responsable_caisse.py` :

```python
def ouvrir_la_caisse_pour_ce_compte(client, compte, mode_recharge=False):
    """Fait du compte un responsable de caisse (get_or_create : le compte peut déjà
    l'être ; mode gérant ; TOUS les points de vente qui existent à cet instant) et
    l'ouvre dans la session du client.
    À appeler APRÈS la création des points de vente du test : un point de vente créé
    ensuite n'est pas dans la liste du responsable (403)."""
```

- `get_or_create` : `ResponsableCaisse.user` est un OneToOne. Un `create` planterait au
  deuxième appel pour le même compte.
- `mode_recharge=False` par défaut : l'ancien admin sans responsable ne pouvait pas
  recharger. Avec `True`, les tuiles de recharge apparaîtraient dans 44 fichiers.
- Mode gérant à oui : l'ancien admin pouvait clôturer. Une dizaine de tests vérifient
  `operateur == admin` (ex. `test_corrections_fond_sortie.py:238`) : ils restent justes,
  l'opérateur est le compte du responsable.
- **Pas de rollback partout.** Les tests en `django_db` sont annulés à la fin. Mais
  `admin_user` est le VRAI compte `ADMIN_EMAIL`, et `admin_client` est de portée session
  (`tests/pytest/conftest.py:240-266`). `test_caisse_navigation.py` et
  `test_billetterie_pos.py` l'utilisent sans `django_db`. Pour eux : une fixture `yield`
  qui ouvre la caisse puis, à la fin, supprime le responsable créé et retire la clé de
  session. Sinon le vrai admin reste responsable dans `lespass`, et la session de caisse
  fuit vers les tests suivants (un `GET /laboutik/caisse/` la referme : résultat
  dépendant de l'ordre).
- Un terminal (TermUser) ne passe pas par ce helper : garder
  `creer_un_responsable_de_caisse` + `ouvrir_la_caisse_en_session` pour les terminaux.

Méthode : un agent Sonnet passe fichier par fichier (les 44 fichiers de
`rg -l "/laboutik/|laboutik-caisse|laboutik-paiement|laboutik-commande"` qui n'ouvrent pas
encore de session), ajoute l'appel juste après la connexion et la création des points de
vente, et lance le fichier. Puis on lance les 60 fichiers qui touchent la caisse. Brief : règle git en tête, `djc`, pas de
changement de logique de test.

### 4.3. E2E

- `tests/e2e/conftest.py::ouvrir_la_caisse_comme_caissier_de_demo` : le Caissier Démo
  n'est plus dans la liste. Il ouvre **par badge**, avec le simulateur : clic sur
  `.nfc-toggle-simu .touch`, saisie de `DEMO_TAGID_CM` dans `#nfc-simu-manual-input`,
  puis Entrée (même méthode que `test_caisse_vraie_interface.py:414-416`). Ce chemin appelle le vrai
  ancien Fedow (vérification de la carte) : il doit tourner en dev.
- Renommer le helper ? Non : il ouvre toujours « comme caissier de démo ». Sa docstring
  change.
- `test_addition_bouton_valider_grise.py` et `test_garde_stock_au_clic.py` vont sur la
  caisse sans `pos_page` ni le helper d'ouverture : à brancher sur le helper.
  `test_caisse_liste_detail_ventes.py:143` : à vérifier. `test_recharge_pos_puis_qrcode.py`
  ouvre déjà la caisse.

## 5. Ce qui ne change pas

- Le vidage de carte (D2), le check carte, la vente d'articles, le paiement NFC.
- La carte qui signe chez l'ancien Fedow (carte du responsable, sinon celle du plus
  ancien responsable du lieu) et la déclaration à l'ouverture par la liste (D4).
- La tireuse (`controlvanne/billing.py`) : elle n'a pas de responsable.

## 6. Risques et déploiement

- **Admins habitués à ouvrir la caisse dans leur navigateur :** après le déploiement,
  ils arrivent sur l'écran d'ouverture. S'ils ne sont pas responsables, ils doivent
  créer leur fiche. À écrire dans le CHANGELOG.
- **Responsables en mode recharge sans carte :** ils ne peuvent plus ouvrir. Commande de
  comptage à mettre dans le CHANGELOG (responsables `mode_recharge=True` dont le compte
  n'a aucune carte), à lancer avant le déploiement.
- **Lieux sans aucun responsable choisissable dans la liste (D1 + D3 cumulés).** Les
  responsables repris des anciennes cartes primaires ont souvent le mode recharge. Si
  TOUS les responsables d'un lieu l'ont, la caisse ne s'ouvre plus que par badge. Or le
  badge exige l'ancien Fedow joignable (`views.py:1362-1395`). Panne de Fedow = plus
  aucune ouverture, même pour vendre en espèces, et plus de passe-droit admin. La
  commande de comptage liste aussi ces lieux. Parade sur le terrain : créer un
  responsable sans mode recharge.
- **Limite assumée de D1 :** D1 protège l'ouverture, pas la session. Une tablette
  ouverte par badge par un responsable en mode recharge recharge toute la soirée. Et si
  un admin coche « mode recharge » sur un responsable déjà ouvert par la liste, ce
  responsable recharge sans avoir badgé (le droit est relu en base à chaque requête).
  Pas de correction prévue : ce serait de la sur-ingénierie.
- **Migration 0008 :** AlterField du `help_text`, aucun SQL.

## 7. Ordre de travail

1. Attendre la fin de la suite complète en cours (sur `a413b48a` + corrections de la
   relecture).
2. Coder 3.1, 3.2, 3.3. `manage.py check`.
3. Tests 4.1 + mutations.
4. Adapter les tests existants (4.2, agent Sonnet), puis les E2E (4.3).
5. Suite pytest complète, E2E caisse.
6. CHANGELOG `CHANGELOG/2026-12-10-recharge-par-carte-et-fin-du-passe-droit-admin.md`,
   INDEX, mémoire.

## 8. Relecture Fable (2026-12-10), intégrée

- **Bug corrigé dans la spec :** `charger_plan_comptable` est appelé par l'admin Django →
  déplacé dans `CompteComptableAdmin.get_urls()` (§3.2).
- **Bug corrigé dans la spec :** le helper de test écrivait dans la base de dev sans
  rollback pour les fichiers sans `django_db` → `get_or_create` + fixture de nettoyage
  (§4.2).
- **Oublis ajoutés :** 3 branches « admin sans responsable » (`point_de_vente`,
  `cloturer`, `vider_carte`), la branche `None` à garder (`_construire_state`), les
  docstrings, les tests « sans responsable » des fichiers qui ouvrent déjà une session,
  2 fichiers E2E, le clic du simulateur, un commentaire de fixture.
- **Défaut du helper :** `mode_recharge=False`.
- **Risques ajoutés (§6) :** lieux sans responsable choisissable + panne de Fedow ; limite
  de D1 (session, case cochée en cours de service).
- **Gardé :** la fonction unique `responsables_choisissables_dans_la_liste()` (justifiée),
  la migration 0008 (l'éviter dupliquerait le texte, et `makemigrations` la générerait
  quand même).
