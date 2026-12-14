# Responsable de caisse : ouverture sans carte NFC, plus de tag dans les URL / Register manager: opening without an NFC card, no more tag in URLs

**Date :** 2026-12-09
**Migration :** Oui — `laboutik.0005_responsable_caisse` (modèle `ResponsableCaisse`, champ
`LaboutikConfiguration.ouverture_sans_carte`) et `laboutik.0006_cartes_primaires_vers_responsables`
(reprise des cartes primaires), puis `laboutik.0007_responsable_carte_nfc_obligatoire` (champ
`ResponsableCaisse.carte_nfc_obligatoire`). Commande : `docker exec lespass_django poetry run python manage.py migrate`.
La suppression de la table `CartePrimaire` est reportée au déploiement suivant (TODO dans `laboutik/models.py`).

## Résumé / Summary

**Quoi / What :**
- Nouveau modèle **Responsable de caisse** : un compte utilisateur, ses points de vente, ses
  modes gérant et recharge. Sa carte primaire est **la carte NFC de son compte** : ce n'est
  plus un objet en base. L'admin « Cartes primaires » devient « Responsables de caisse ».
  La création se fait par email (compte créé si besoin, portefeuille, mail d'invitation vers
  la connexion du lieu, sans code).
- La caisse s'ouvre **par badge** ou **par un bouton « Choisir un responsable »** (option
  `Ouvrir la caisse sans carte`, cochée par défaut, refusée côté serveur si décochée).
- **Le tag NFC ne circule plus** : `tag_id_cm` disparaît des URL, des formulaires, du JS et
  des serializers. Le responsable est rangé dans la **session** à l'ouverture et relu en base
  à chaque requête.
- Nouvelle permission : un terminal sans responsable est renvoyé vers l'écran d'ouverture
  (avant, sans `tag_id_cm`, il voyait tous les points de vente et pouvait clôturer).
- Le **responsable** est enregistré comme opérateur partout : vente, clôture, sortie et fond
  de caisse, correction, commande, impression, mouvement de stock.
- New register manager model, opening by badge or by picking a name, session instead of the
  `tag_id_cm` parameter, manager recorded as operator everywhere.

**Pourquoi / Why :**
- Le tag de la carte primaire finissait dans l'historique, les journaux et Sentry : avec un
  terminal appairé, il suffisait pour se faire passer pour un gérant.
- Un lieu sans lecteur NFC, ou un admin dans son navigateur, ne pouvait pas ouvrir la caisse.
- Avis juridique (BOFiP, référentiel LNE 1.8) : identifier l'opérateur n'est pas obligatoire
  hors mode école ; choisir son nom sans PIN est défendable, l'important est de l'enregistrer.
- The tag leaked in URLs; registers without a reader could not open.

Spec : `TECH_DOC/SESSIONS/RESPONSABLE_CAISSE/CHANTIER-01-ouverture-sans-carte.md`.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/models.py` | `ResponsableCaisse`, `responsable_de_la_carte`, `carte_primaire_la_plus_ancienne_du_lieu`, `ouverture_sans_carte` ; `CartePrimaire` marquée à supprimer |
| `laboutik/migrations/0005_*`, `0006_*` | Modèle + reprise des cartes primaires (cartes sans compte listées, non reprises) |
| `laboutik/session_caisse.py` (neuf) | Ouvrir / fermer / lire la session de caisse |
| `laboutik/permissions.py` (neuf) | `HasResponsableCaisseEnSession` |
| `laboutik/views.py` | Ouverture (badge, liste), helpers par la session, carte qui signe sur l'ancien Fedow, opérateur, redirection « caisse fermée » sur les 4 ViewSets |
| `laboutik/serializers.py` | `OuvertureParResponsableSerializer` |
| `laboutik/tasks.py` | Mail d'invitation du responsable |
| `laboutik/templates/...` (15 gabarits), `laboutik/static/js/articles.js`, `overlay.css` | Plus de `tag_id_cm` ; bouton et liste des responsables ; `card.peut_cloturer` |
| `laboutik/static/js/ask_primary_card.js` | Plus d'erreur JS quand il n'y a pas de fichier de config (navigateur d'un admin) |
| `BaseBillet/templates/emails/invitation_responsable_caisse.html` (neuf) | Mail d'invitation |
| `Administration/admin/laboutik.py`, `dashboard.py` | `ResponsableCaisseAdmin` (ajout par email, numéro imprimé de la carte, déclaration / retrait à l'ancien Fedow) |
| `kiosk/views.py` | Accès admin de la borne : carte d'un responsable |
| `controlvanne/billing.py` | La tireuse signe avec la carte du plus ancien responsable |
| `QrcodeCashless/services.py`, `BaseBillet/views.py`, `fedow_core/services.py` | Plus de suppression de CartePrimaire (une carte détachée n'est plus primaire, par calcul) |
| `create_test_pos_data`, `demo_data_v2`, `preparer_banc_de_charge`, `declarer_cartes_primaires_ancien_fedow`, `benchmark/locust/commun.py` | Responsables au lieu de cartes primaires |
| `tests/pytest/fabriques_responsable_caisse.py`, `test_caisse_responsable_ouverture.py` (neufs), tests adaptés, `tests/e2e/conftest.py` | Ouverture en session ; E2E ouvre par la liste (« Caissier Démo ») |
| `Administration/admin/laboutik.py` (formulaire) | Champs email / prénom / nom avec les widgets Unfold (ils étaient invisibles) ; plus de menu « ajouter / modifier un point de vente » sur la fiche responsable |
| `Administration/admin/dashboard.py`, `templates/admin/module_page.html`, `static/css/tibillet-admin.css` | Module « Caisse & Restaurant » en une seule liste sans onglets (`MODULES_EN_UNE_SEULE_LISTE`) : catégories, produits, points de vente, responsables, puis réglages (orange) et historique du fond de caisse (bleu), séparés par un espace. L'espace entre catégories vaut pour toute liste sans onglets |
| `laboutik/static/css/overlay.css`, `hx_liste_responsables.html` | Marge des boutons ; « OU » avant « Choisir un·e responsable » ; liste limitée à 40 % de l'écran, « Retour » toujours visible sous la liste |
| `laboutik/models.py`, `0007_*`, `views.py`, admin | Option « Ouverture par carte NFC uniquement » : responsable absent de la liste, POST forcé refusé |
| `TiBillet/settings.py`, `demo_data_v2.py`, `create_test_pos_data.py`, `laboutik/views.py` (simulateur) | 3 cartes de démo (`DEMO_TAGID_CM_CARTE_SEULE`, `_BENEVOLE`, `_SANS_COMPTE`) et 3 responsables de démo ; cartes du simulateur créées une à une chez l'ancien Fedow ; cartes primaires de démo déclarées à chaque lancement |

---

## AVANT LE DÉPLOIEMENT (prod) / Before deploying

Une carte primaire **sans compte** ne devient pas responsable (un responsable a toujours un
compte). Un lieu dont toutes les cartes primaires sont anonymes n'aura **aucun responsable** :
seul un admin pourra ouvrir sa caisse, depuis son navigateur. Compter avant de déployer :

```bash
docker exec lespass_django poetry run python manage.py shell -c "
from Customers.models import Client
from django_tenants.utils import tenant_context
from laboutik.models import CartePrimaire
for lieu in Client.objects.exclude(schema_name='public').exclude(categorie=Client.WAITING_CONFIG):
    try:
        with tenant_context(lieu):
            total = CartePrimaire.objects.count()
            sans_compte = CartePrimaire.objects.filter(carte__user__isnull=True).count()
        if total:
            print(lieu.schema_name, 'cartes primaires :', total, '/ sans compte :', sans_compte)
    except Exception as erreur:
        print(lieu.schema_name, 'ERREUR', erreur)
"
```

La migration 0006 affiche aussi, par lieu, les numéros des cartes non reprises.
Sur le terrain, une de ces cartes badgée à la caisse affiche : « Carte primaire mais non liée
à un responsable. Merci de créer un responsable dans l'administration. » Ce message lit la
table `CartePrimaire` : il disparaît avec elle (`DeleteModel` du déploiement suivant).
Pendant le déploiement, les tablettes ouvertes perdent leur responsable (plus de `tag_id_cm`) :
au premier clic, elles reviennent à l'écran d'ouverture. Il suffit de badger à nouveau.

## Comment tester (à la main) / Manual test

### Test 1 — Créer un responsable
1. Admin → Caisse → **Responsables de caisse** → Ajouter.
2. Saisir un email neuf, un prénom, cocher deux points de vente et « Mode gérant ».
3. Vérifier : le responsable apparaît, « Aucune carte » dans la colonne carte ; un mail
   « vous êtes responsable de caisse » part (Mailcatcher en dev) avec un bouton vers `/connexion/`.
4. Ajouter un email déjà responsable : erreur « déjà responsable de caisse dans ce lieu ».

### Test 2 — Ouvrir par badge (mode démo)
1. Ouvrir `https://lespass.tibillet.localhost/laboutik/caisse/` connecté en admin.
2. Simuler la carte primaire de démo (bouton « Carte primaire » du mode démo).
3. Vérifier : la caisse s'ouvre ; **l'URL ne contient que `uuid_pv` et `type_app`**.
4. Vérifier : la tuile OFFRIR est là (Caissier Démo est gérant), l'onglet Ventes et la
   clôture sont disponibles.

### Test 3 — Ouvrir par la liste
1. Revenir sur `/laboutik/caisse/` (la session de caisse est fermée).
2. « Choisir un responsable » → cliquer un nom → la caisse s'ouvre sur son premier point de vente.
3. Avec un responsable non gérant : pas de tuile OFFRIR, bouton de clôture désactivé.
4. Admin → Configuration de la caisse → décocher « Ouvrir la caisse sans carte » → le bouton
   disparaît de l'écran d'ouverture.

### Test 3 bis — Les responsables de démo (après flush)
Boutons du simulateur NFC sur l'écran d'ouverture :
| Bouton | Attendu |
|---|---|
| « Carte primaire » | ouvre (Caissier Démo : gérant, recharge, tous les PV) |
| « Carte primaire (carte seule) » | ouvre (Gérante Carte Seule : gérante, recharge, 4 PV) ; elle n'est PAS dans la liste |
| « Carte primaire bénévole » | ouvre (Bénévole Avec Carte : recharge seulement, Bar + Cashless) |
| « Carte primaire sans compte » | refus : « Carte primaire mais non liée à un responsable… » |

« Choisir un·e responsable » liste : Bénévole Avec Carte, Bénévole Sans Carte (Bar seul, aucun
droit), Caissier Démo.

### Test 4 — Terminal sans responsable
1. Sur une tablette appairée, ouvrir directement `/laboutik/caisse/point_de_vente/?uuid_pv=<uuid>`.
2. Vérifier : retour à l'écran d'ouverture.

### Test 5 — Opérateur
1. Ouvrir par la liste avec le responsable du test 1, encaisser une vente en espèces, faire une
   sortie de caisse.
2. Admin → Ventes : l'opérateur est ce responsable, pas le terminal.

### Vérifs automatiques
- `tests/pytest/test_caisse_responsable_ouverture.py` (13 tests, vus échouer sur mutation :
  permission, opérateur, garde de l'option).
- E2E : la fixture `pos_page` ouvre par la liste (`ouvrir_la_caisse_comme_caissier_de_demo`).
- Lancés le 2026-12-09 : 30 fichiers pytest modifiés (788 passed, 1 xfail déjà présent) ;
  73 fichiers pytest caisse / tireuse / kiosque / cartes (1167 passed, 1 xfail) ; E2E caisse
  (26 passed) et recharge (1 passed). Non lancés : suite complète, E2E avec vrai ancien Fedow
  ou Stripe.

### Après le déploiement
- Redémarrer Celery (nouvelle tâche `envoyer_l_invitation_au_responsable_de_caisse`).
- Nouvelles chaînes traduisibles : lancer le workflow i18n.
