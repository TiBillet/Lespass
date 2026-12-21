# Reprise de solde des anciennes cartes / Old cards balance takeover

**Date :** 2026-12-21
**Migration :** Oui — BaseBillet 0264_moyen_reprise_de_solde (AlterField de choix seulement : aucun SQL, aucune donnée). Commande : migrate_schemas
**Documentation :** Aucune page : outil ponctuel pour un seul lieu (borne de transition)

## Resume / Summary

**Quoi / What :** Une borne (Raspberry Pi avec écran, un lecteur 125 kHz en USB et un lecteur RC522) reprend le solde des cartes d'un ancien système cashless. Le bénévole pose l'ancienne carte : la borne affiche le solde trouvé dans l'export de l'ancien système (CSV posé sur le serveur). Il pose ensuite une carte TiBillet : le solde y est crédité en monnaie locale, avec une vente réglée par un nouveau moyen, **Reprise de solde**. Chaque ancienne carte n'est reprise qu'une fois. Le Z affiche les reprises sur une ligne à part, **Reprises de solde**, hors des recharges encaissées et hors de l'argent reçu. La contrepartie comptable est le compte 471000 par défaut.
/ A kiosk (Raspberry Pi with a screen, a USB 125 kHz reader and an RC522) takes over the balances of an old cashless system's cards. The volunteer puts the old card: the kiosk shows the balance found in the old system's export (CSV on the server). Then a TiBillet card: the balance is credited in local currency, with a sale settled by a new method, "Reprise de solde". Each old card is taken over once. The Z shows takeovers on their own line, out of collected top-ups and money received. Counter-account 471000 by default.

**Pourquoi / Why :** Un lieu remplace son ancien système cashless par TiBillet. Ses clients ont encore de l'argent sur leurs anciennes cartes, que le lieu a déjà encaissé autrefois : il doit passer sur les cartes TiBillet sans apparaître comme un encaissement du jour.
/ A venue replaces its old cashless system. Customers still have money on old cards, already collected long ago: it must move to TiBillet cards without being a cash-in of the day.

### Fichiers modifiés / Modified files

| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py` | `PaymentMethod.REPRISE_SOLDE = "RS"` (« Reprise de solde ») |
| `BaseBillet/migrations/0264_moyen_reprise_de_solde.py` | Nouveau : AlterField de choix |
| `laboutik/reprise_de_solde.py` | Nouveau : lecture du CSV, état d'une ancienne carte, écriture de la reprise (crédit TLF + vente) |
| `laboutik/views_reprise_de_solde.py` | Nouveau : API de la borne (`consulter`, `reprendre`), limite 20 appels/min par clé, blocage au-delà de 30 cartes inconnues par heure |
| `laboutik/serializers.py` | `AncienneCarteSerializer`, `RepriseDeSoldeSerializer` |
| `laboutik/urls.py` | Route `reprise-solde` |
| `laboutik/plan_comptable_par_defaut.py` | Correspondance par défaut `RS` → 471000 |
| `comptabilite/rapport.py` | Reprise hors argent ; sortie des recharges encaissées et du CA par moyen ; ligne « Reprises de solde » dans l'annexe |
| `comptabilite/presentation.py` | Affichage de la ligne « Reprises de solde » (si présente) |
| `comptabilite/services.py` | `RS` rangé dans « Autres » |
| `controlvanne/Pi/reprise_solde/` | Nouveau : programme de la borne (trames, lecteur 125 kHz, client, appairage, écran tkinter, README) |
| `.gitignore` | `/reprise_solde/` (CSV des anciens soldes, données personnelles) |
| `tests/pytest/test_reprise_de_solde_*.py` | Nouveaux : moyen, CSV, écriture, rapport, API, trames (59 tests) |
| `TECH_DOC/SESSIONS/REPRISE_SOLDE/` | Spec et plan |

---

## Comment tester (à la main) / Manual test

### Mise en service (serveur)
1. `migrate_schemas` (migration de choix, sans effet sur les données).
2. Déposer l'export dans `reprise_solde/<schema_du_lieu>.csv` à la racine du projet.
   Colonnes lues : `N° Carte`, `Solde actuel` (ex. `"3,74 €"`). Seul le compte au
   numéro EXACT de la carte est repris ; les comptes « numéro + lettres » sont ceux de
   cartes rendues.
3. Admin → plan comptable : créer la correspondance **Reprise de solde** → **471000**.
   Sans elle, la borne affiche « La reprise n'est pas configurée sur le serveur ».
4. Vérifier que le lieu a une seule monnaie locale (TLF) active.
5. Admin → créer un Terminal de rôle LaBoutik, noter le PIN.

### Mise en service (borne)
Voir `controlvanne/Pi/reprise_solde/README.md` : `python3-tk`, arrêt de `tibeer` et
`kiosk`, appairage `python3 -m reprise_solde.appairage <PIN> <URL>`, lancement.

### Test 1 — reprise nominale
1. Poser une ancienne carte présente dans le CSV : la borne affiche son solde.
2. Poser une carte TiBillet : « ✔ X € crédités », nouveau solde affiché.
3. Vérifier dans l'admin la vente réglée en « Reprise de solde » et le solde de la carte.

### Test 2 — double reprise
Reposer la même ancienne carte : « Déjà reprise le … sur la carte … ». Rien n'est crédité.

### Test 3 — cas limites
- Ancienne carte absente du CSV : « Ancienne carte inconnue ».
- Pas de carte TiBillet dans les 30 s : « Temps écoulé ».
- Carte posée qui reste sur le lecteur : le parcours ne recommence pas.
- Carte TiBillet oubliée sur le RC522 : la borne affiche « Retirez la carte TiBillet » et ne crédite rien tant qu'elle n'est pas retirée.

### Test 4 — Z du jour
Faire un Z : la reprise est sur la ligne « Reprises de solde » de l'annexe ; ni les
recharges encaissées, ni l'argent reçu, ni le tiroir ne la comptent. Le FEC débite
471000 et crédite 419100 du même montant.

### Vérifs automatiques
`docker exec lespass_django poetry run pytest tests/pytest/test_reprise_de_solde_*.py -q`
