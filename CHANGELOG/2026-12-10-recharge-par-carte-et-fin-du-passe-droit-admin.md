# Caisse : la recharge exige la carte posée, et plus de passe-droit admin / POS: top-up requires the card, no more admin bypass

**Date :** 2026-12-10
**Migration :** Oui — `laboutik.0008_mode_recharge_aide_carte_obligatoire` (texte d'aide de
`ResponsableCaisse.mode_recharge`, aucun SQL). Commande :
`docker exec lespass_django poetry run python manage.py migrate_schemas`

## Résumé / Summary
**Quoi / What :**
- Un responsable en « Mode recharge » n'est plus dans la liste de l'écran d'ouverture : il
  ouvre la caisse seulement en posant sa carte NFC primaire. Un POST forcé est refusé. /
  A top-up manager is no longer listed: they open the register only with their card.
- Plus de passe-droit admin : un admin du lieu sans responsable en session est renvoyé vers
  l'écran d'ouverture, comme un terminal. Il ouvre par badge, ou par la liste s'il y est. /
  No more admin bypass: a venue admin needs a manager in session, like a terminal.
- Le bouton « Charger le plan par défaut » de l'admin comptable a sa propre route d'admin
  (`CompteComptableAdmin`), au lieu d'une route de la caisse. / The "Load the default plan"
  button now has its own admin route.

**Pourquoi / Why :** la recharge crée de l'argent sur une carte. Avec l'ouverture sans carte,
un bénévole pouvait choisir un responsable en mode recharge dans la liste et recharger. Un
admin, lui, ouvrait la caisse par l'adresse, hors de toutes les règles des responsables
(tous les points de vente, clôture, « carte NFC uniquement » ignorée). /
Top-up creates money; anyone could pick a top-up manager in the list. Admins bypassed all
manager rules.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/models.py`, `0008_*` | `responsables_choisissables_dans_la_liste()` ; aide de `mode_recharge` |
| `laboutik/views.py` | Liste et ouverture par la liste : même fonction ; branches « admin sans responsable » supprimées (opérateur, PV, clôture, Offrir, recharge, carte qui signe, vidage) ; `card.peut_cloturer` remplacé par `card.mode_gerant` ; action `charger_plan_comptable` retirée |
| `laboutik/permissions.py` | Plus d'exception pour l'admin du lieu ; `est_admin_du_lieu` supprimée |
| `laboutik/templates/laboutik/partial/hx_recap_en_cours.html` | `card.mode_gerant` |
| `Administration/admin/laboutik.py`, `templates/admin/comptable/changelist_before.html` | Route `charger-le-plan-par-defaut/` dans `CompteComptableAdmin` |
| `Administration/admin/laboutik.py` (`LaboutikConfigurationAdmin`) | Section « Ouverture de la caisse » : la case « Ouvrir la caisse sans carte » (chantier 01) manquait dans l'admin. Décochée, tout le monde ouvre par badge |
| `laboutik/management/commands/create_test_pos_data.py` | « Bénévole Avec Carte » sans mode recharge (reste dans la liste) |
| `tests/pytest/fabriques_responsable_caisse.py` | `ouvrir_la_caisse_pour_ce_compte` |
| `tests/pytest/test_caisse_responsable_ouverture.py` | Mode recharge hors liste ; admin sans responsable renvoyé |
| `tests/e2e/conftest.py`, `test_caisse_liste_detail_ventes.py` | Le Caissier Démo ouvre par badge (lecteur simulé) |

---

## AVANT LE DÉPLOIEMENT (prod) / Before deploying

Compter, par lieu, les responsables en mode recharge sans carte (ils ne pourront plus
ouvrir) et les lieux où AUCUN responsable n'est choisissable dans la liste (une panne de
l'ancien Fedow y empêcherait toute ouverture) :

```bash
docker exec lespass_django poetry run python manage.py shell -c "
from Customers.models import Client
from django_tenants.utils import tenant_context
from laboutik.models import ResponsableCaisse, responsables_choisissables_dans_la_liste
for lieu in Client.objects.exclude(schema_name='public').exclude(categorie=Client.WAITING_CONFIG):
    try:
        with tenant_context(lieu):
            total = ResponsableCaisse.objects.count()
            if not total:
                continue
            recharge_sans_carte = 0
            for responsable in ResponsableCaisse.objects.filter(mode_recharge=True):
                if responsable.carte_primaire() is None:
                    recharge_sans_carte += 1
            choisissables = responsables_choisissables_dans_la_liste().count()
        if recharge_sans_carte or not choisissables:
            print(lieu.schema_name, 'responsables :', total,
                  '/ recharge sans carte :', recharge_sans_carte,
                  '/ choisissables dans la liste :', choisissables)
    except Exception as erreur:
        print(lieu.schema_name, 'ERREUR', erreur)
"
```

Parade sur place : créer un responsable sans mode recharge. Prévenir les admins qui ouvraient
la caisse dans leur navigateur : ils doivent avoir une fiche de responsable.

## Comment tester (à la main) / Manual test

### Test 1 — Mode recharge hors de la liste
1. Écran d'ouverture → « Choisir un·e responsable » : Caissier Démo et Gérante Carte Seule
   n'y sont pas ; Bénévole Avec Carte et Bénévole Sans Carte y sont.
2. Simulateur → « Carte primaire » : la caisse s'ouvre (Caissier Démo), les tuiles de
   recharge sont là.

### Test 2 — Plus de passe-droit admin
1. Connecté en admin, sans ouvrir la caisse, aller sur
   `/laboutik/caisse/point_de_vente/?uuid_pv=<uuid>` → retour à l'écran d'ouverture.

### Test 2 bis — Imposer le badge à tout le monde
1. Admin → Configuration de la caisse → section « Ouverture de la caisse » → décocher
   « Ouvrir la caisse sans carte ».
2. Écran d'ouverture : plus de bouton « Choisir un·e responsable ». Seul le badge ouvre.

### Test 3 — Plan comptable
1. Admin → Plan comptable → « Charger le plan par défaut » → message « N compte(s)
   ajouté(s) », sans caisse ouverte.

Spec : `TECH_DOC/SESSIONS/RESPONSABLE_CAISSE/CHANTIER-02-recharge-par-carte-et-fin-du-passe-droit-admin.md`
