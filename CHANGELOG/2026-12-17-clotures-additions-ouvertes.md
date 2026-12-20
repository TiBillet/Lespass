# Clôtures et additions ouvertes : l'argent reçu va dans le Z du jour / Closures and open tabs: received money goes into the day's Z

**Date :** 2026-12-17
**Migration :** Oui — BaseBillet 0263_reglement_cloture_de_l_avance (AddField, non destructive) ; laboutik 0011_compte_avances_sur_additions (données : compte 419800). Commande : migrate_schemas
**Documentation :** https://doc.tibillet.coop/docs/cloture-automatique-et-manuelle

## Resume / Summary

**Quoi / What :** La clôture du soir (à la main ou automatique) ne bloque plus quand une addition de table est ouverte ou partagée. L'argent déjà reçu sur ces additions (parts payées) est compté dans le Z du jour où il est reçu, sous les lignes « reçu sur des additions ouvertes » et « reçu les jours précédents ». Le chiffre d'affaires et la TVA restent au jour du solde. À la clôture, le gérant choisit **Clôturer en gardant les additions ouvertes** ou **Clôturer et abandonner**. Un bouton **Offrir le reste** solde une addition dont une partie est déjà payée. Un règlement déjà couvert par une clôture ne se modifie plus et ne se supprime plus. Le FEC porte les avances au compte 419800, et l'archive LNE exporte un fichier `avances.csv`.
/ The evening closure (manual or automatic) no longer blocks when a table tab is open or split. Money already received on those tabs (paid shares) is counted in the Z of the day it is received, under the lines "received on open tabs" and "received on previous days". Revenue and VAT stay on the day of settlement. At closure the manager chooses to keep the open tabs or to abandon them. An "Offer the rest" button settles a tab that is partly paid. A payment already covered by a closure can no longer be edited or deleted. The FEC books advances on account 419800 and the LNE archive exports an `avances.csv` file.

**Pourquoi / Why :** « On doit pouvoir clôturer automatiquement le soir sans fermer la facture non payée. » Une table peut payer une partie le soir et le reste le lendemain : l'argent encaissé doit apparaître dans le Z du jour où il entre dans le tiroir ou en banque, sans fermer l'addition.
/ "We must be able to close automatically in the evening without closing the unpaid bill." A table may pay part in the evening and the rest the next day: the cash taken must appear in the Z of the day it is received, without closing the tab.

**TVA :** la TVA d'une part est déclarée le mois du solde de l'addition (décision D9). / VAT of a share is declared in the month the tab is settled (decision D9).

**Rapport temps réel de l'admin :** dès que les bornes de période sont envoyées (**Appliquer**), le rapport passe en mode calendaire. / The admin real-time report switches to calendar mode once the period bounds are submitted.

### Fichiers modifiés / Modified files

| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models_vente.py` | `Reglement.cloture_de_l_avance`, `est_couvert_par_une_cloture()`, gardes de `save` et de suppression |
| `BaseBillet/migrations/0263_reglement_cloture_de_l_avance.py` | Nouveau : AddField (clé étrangère vers la clôture) |
| `BaseBillet/services_vente.py` | Annulation refusée si un règlement existe ; `part_offerte` pour « Offrir le reste » |
| `comptabilite/rapport.py` | Deux modes (service / calendaire), argent reçu sur les additions ouvertes, section « additions ouvertes », « dont offert en partie » |
| `comptabilite/presentation.py` | Phrase et tableau de réconciliation, bloc « Additions ouvertes » |
| `comptabilite/tasks.py` | Clôtures J / H / M / A avec avances, marqueur d'avance, service en cours |
| `comptabilite/integrite.py` | Contrôles tenant compte des avances |
| `comptabilite/admin.py` | Rapport temps réel (mode calendaire) |
| `comptabilite/fec.py` | Écritures des avances (compte 419800), J sans vente |
| `comptabilite/ventilation.py` | Ventilation lisant les avances |
| `comptabilite/ventes_a_facturer.py` | Route `sales` : comportement avec avances documenté |
| `laboutik/plan_comptable.py` | Compte 419800 « Avances sur additions » |
| `laboutik/plan_comptable_par_defaut.py` | Compte 419800 dans le plan par défaut |
| `laboutik/migrations/0011_compte_avances_sur_additions.py` | Nouveau : ajoute le compte 419800 aux lieux qui ont déjà un plan |
| `laboutik/printing/formatters.py` | Tickets X et Z : lignes de réconciliation, bloc additions ouvertes |
| `laboutik/serializers.py` | `forcer` (garder / abandonner), `OffrirLeResteSerializer` |
| `laboutik/views.py` | Clôture : alerte garder / abandonner ; action `offrir_le_reste` |
| `laboutik/services_table.py` | Abandon seulement si choisi ; reste et déjà reçu par addition |
| `laboutik/services_addition_partagee.py` | `repartir_le_reste_offert` ; plus de refus de clôture pendant un partage |
| `laboutik/templates/laboutik/partial/hx_cloture_tables_ouvertes.html` | Alerte : boutons garder / abandonner / retour, additions du comptoir |
| `laboutik/templates/laboutik/partial/hx_partage_addition.html` | Bouton « Offrir le reste » |
| `laboutik/static/css/overlay.css` | Boutons de l'alerte empilés |
| `laboutik/archivage.py` | Archive LNE : `avances.csv`, clé `avances`, compteur |
| `laboutik/management/commands/remettre_a_zero_les_ventes.py` | Détache les avances avant de supprimer les clôtures |
| `Administration/admin/tableau_de_bord.py` | Chiffres du tableau de bord lisent les avances |
| `Administration/management/commands/_demo_data_v2_ventes.py` | Données de démo : détache les avances |
| `api_v2/views.py`, `api_v2/serializers.py`, `api_v2/openapi-schema.yaml` | API comptable : J avec avances, message mis à jour |
| `laboutik/templates/laboutik/partial/hx_recap_en_cours.html` | Écran Ventes : bouton de clôture proposé sans vente réglée tant qu'une addition ou une vente en pause reste ouverte ; `scope="col"` sur les tableaux |
| `laboutik/static/css/partage_addition.css` | Façon de payer choisie : `aria-pressed` |
| `laboutik/templates/laboutik/partial/hx_fond_de_caisse.html`, `hx_sortie_succes.html` | Montants écrits à la française (`12,00 €`) |
| `laboutik/management/commands/create_test_pos_data.py` | Démo : mode tables sur « Restaurant » (tables 1 à 3, catégorie « Salle ») ; « Terrasse » et « Mix » retirés (cachés dans une base existante) |
| `Administration/management/commands/preparer_banc_de_charge.py` | Terminaux du banc répartis sur les quatre points de vente restants |

### Captures / Screenshots

![L'alerte de clôture : une table et une addition partagée du comptoir avec « reste · déjà reçu », puis Clôturer en gardant les additions ouvertes / Clôturer et abandonner / Retour](images/2026-12-17-clotures-additions-ouvertes/01-alerte-garder-ou-abandonner.jpg)
/ To do: the closure alert with the keep / abandon buttons.

![L'écran de clôture de la caisse : tiroir espèces, bloc Additions ouvertes (Table 1 : total 23 €, déjà reçu 12 €, reste 11 €) et phrase de rapprochement avec « + reçu sur des additions ouvertes » et « − reçu les jours précédents »](images/2026-12-17-clotures-additions-ouvertes/02-z-additions-ouvertes.jpg)
/ To do: a Z report with the "received on open tabs" / "received on previous days" lines and the "Open tabs" block.

![L'écran de partage après une part payée (Pizza, 12 € en espèces) : bouton Offrir le reste (11,00 €) en mode gérant](images/2026-12-17-clotures-additions-ouvertes/03-offrir-le-reste.jpg)
/ To do: the split-bill screen with the "Offer the rest" button.

### Documentation

Nouvelle partie dans la page de clôture : la clôture ne bloque plus quand une addition est ouverte, le gérant choisit de garder ou d'abandonner, et le ticket Z montre l'argent reçu sur des additions ouvertes.
/ New section in the closure page: closing no longer blocks on an open tab, the manager chooses to keep or abandon, and the Z shows money received on open tabs.

Texte prêt à ajouter : `TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-10-DOC-BROUILLON.md`. La page n'est pas encore publiée sur doc.tibillet.coop ; les captures sont à faire.

---

## Comment tester (a la main) / Manual test

### Test 1 — part le soir, J, solde le lendemain
1. À la caisse (mode gérant), ouvrir une table, commander pour 38 €.
2. Ouvrir le partage d'addition, payer une part de 20 € en espèces. L'addition reste ouverte.
3. Ventes → **Clôturer toutes les caisses**. Une alerte propose de garder ou d'abandonner. Choisir **Clôturer en gardant les additions ouvertes**.
4. Vérifier le Z du soir : argent reçu +20 €, ligne **reçu sur des additions ouvertes** 20 €, chiffre d'affaires inchangé, bloc **Additions ouvertes** (1 addition, reste 18 €, déjà reçu 20 €).
5. Le lendemain, solder le reste (18 €). Clôturer : chiffre d'affaires 38 €, argent reçu 18 €, ligne **reçu les jours précédents** 20 €. La somme des deux Z donne 38 € d'argent et 38 € de chiffre d'affaires.
6. Vérifier que la TVA de la vente est déclarée le mois du solde.

### Test 2 — garder / abandonner
1. Ouvrir deux tables, payer une part sur l'une, rien sur l'autre. Mettre aussi une vente en pause.
2. Clôturer en choisissant **Clôturer et abandonner** : l'addition sans part payée est annulée (stock en perte), la vente en pause est supprimée, l'addition avec une part payée reste ouverte.
3. Refaire avec **Clôturer en gardant les additions ouvertes** : rien n'est annulé, tout est gardé.
4. Appuyer deux fois de suite sur **garder** : la deuxième requête répond « Aucune vente à clôturer », sans effet.

### Test 3 — offrir le reste
1. Sur une addition partagée avec une part payée, en mode gérant, toucher **Offrir le reste**.
2. L'addition est soldée, le reste est compté comme offert (ligne « dont offert en partie » dans le Z).
3. Sans mode gérant, le bouton est absent et le serveur refuse (« Seul le mode gérant peut offrir le reste. »).
4. Sans aucune part payée : message « Aucune part n'est payée : utilisez « Offrir ». ».

### Test 4 — règlement intouchable après clôture
1. Dans l'admin, essayer de supprimer ou de modifier un règlement couvert par une clôture : refus.
2. Essayer d'annuler une vente qui a un règlement : refus (faire un avoir).

### Test 5 — FEC et archive
1. Exporter le FEC du mois d'une addition avec avance : une écriture au compte **419800** pour la part reçue le soir, soldée au jour du solde.
2. Exporter l'archive LNE de la période : `avances.csv` présent, listé dans `hash.json`, compteur `avances` dans `meta.json`.

### Test 6 — abandonner une table sans aucune vente
1. Après une clôture, sans aucune vente réglée : ouvrir **Restaurant**, une table, un Burger, **Ajouter et envoyer**.
2. Ventes : « Aucune vente depuis la dernière clôture », et le bouton **Clôturer toutes les caisses** est là.
3. **Clôturer en gardant les additions ouvertes** : « Aucune vente à clôturer », la table reste occupée.
4. **Clôturer et abandonner** : la table est libre, sa vente annulée (stock en perte), aucun Z n'est créé.
5. Les messages de montant de la caisse (part payée, addition changée, fond de caisse, sortie de caisse) s'écrivent « 12,00 € ».

### Verifs DB / Playwright
- `Reglement.objects.filter(cloture_de_l_avance__isnull=False).count()` : parts marquées par une J.
- Playwright : `tests/e2e/test_caisse_clotures_additions_ouvertes.py` (scénarios a à h, famille `caisse`).
