# CHANTIER 10 — Clôtures et additions ouvertes — Plan d'implémentation

> **Pour les agents :** sous-skill requis : `superpowers:subagent-driven-development`
> (recommandé) ou `superpowers:executing-plans`. Les étapes utilisent des cases (`- [ ]`).

**Objectif :** l'argent reçu sur une addition encore ouverte entre dans le Z du jour où
il est reçu ; le chiffre d'affaires et la TVA restent au jour du solde ; aucune clôture ne
ferme une addition ; « Offrir le reste » solde une addition à part payée.

**Architecture :** un marqueur `Reglement.cloture_de_l_avance` (posé par la J qui compte
la part comme avance) rend le décompte exact ; `RapportDesVentes` reçoit un mode
explicite (`service` / `calendaire`) ; le FEC passe la part par un compte d'avances
(419800) ; le bouton de clôture propose « garder » / « abandonner ».

**Stack :** Django 4 + django-tenants, DRF (`viewsets.ViewSet`, `serializers.Serializer`),
HTMX, PostgreSQL. Tests pytest dans le conteneur `lespass_django`.

**Spec (à lire AVANT chaque tâche) :**
`TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-10-clotures-et-additions-ouvertes.md`
(décisions D1-D10 en §3, règle R1/R2/R3 en §4, fichiers en §5, tests en §9).

## Contraintes globales

- **Git : ne JAMAIS commiter, pousser, `add`, `merge`, `rebase`, `stash`, `checkout --`,
  `reset --hard`, `clean -f`.** Chaque tâche se termine par un message de commit
  **proposé** au mainteneur, sans aucune mention de Claude ni `Co-Authored-By`.
- Charger le skill `djc` (FALC, commentaires bilingues FR/EN, noms verbeux, pas de
  sucre, `serializers.Serializer`, msgid en **français**, `aria-*`, `data-testid`).
  Admin : skill `unfold`. Tests : skill `tibillet-test`.
- Tests : `ulimit -v 8000000; timeout 3000 docker exec lespass_django poetry run pytest
  <cible> -q` (ulimit sur l'hôte, jamais dans le conteneur ; jamais `-n` ; jamais
  `-p no:cacheprovider`). Jamais `poetry`/`pytest`/`ruff` depuis l'hôte.
- Chaque nouveau test est **vu en échec** sur une mutation volontaire avant d'être livré.
- `ruff format` / `ruff check --fix` : seulement sur les fichiers **neufs**.
- Ne pas lancer `makemessages` / `compilemessages` : lister les nouvelles chaînes dans le
  rapport de fin.
- Après la migration de la tâche 1 : les schémas `test_*` sont périmés ; leur purge
  (skill `tibillet-test` §3) est **destructive → demander l'accord du mainteneur**.
- Montants toujours en **centimes entiers**. Laisser planter : pas de `try/except` qui
  étouffe une erreur.
- Constantes : `MODE_SERVICE = "service"`, `MODE_CALENDAIRE = "calendaire"`
  (`comptabilite/rapport.py`) ; compte **419800** « Avances reçues sur additions », clé
  `avances_sur_additions` ; `forcer` ∈ {`garder`, `abandonner`, `1`}.

## Points de vigilance (non couverts par la spec, à tester dans la tâche indiquée)

1. Une part payée **puis** une clôture **puis** une autre part sur la même addition le
   même soir : la 2ᵉ part est dans la J suivante, la 1ʳᵉ n'est pas recomptée (tâche 4,
   test `test_deux_parts_de_part_et_d_autre_d_une_j`).
2. Une part rendue en partie (règlement CASH négatif de rendu de monnaie sur une part) :
   R2 la compte en net (tâche 2, `test_part_avec_monnaie_rendue_comptee_en_net`).
3. Deux lieux : le marqueur et R2 ne lisent jamais un autre schéma (tâche 4,
   `test_marqueur_reste_dans_son_lieu` — FastTenantTestCase, deux schémas).
4. « Garder » cliqué deux fois (double appui) : une seule J (tâche 6,
   `test_garder_deux_fois_ne_cree_qu_une_j` — la 2ᵉ requête répond « Aucune vente à
   clôturer »).
5. « Offrir le reste » sur une addition dont tout est déjà payé sauf 0 € : refus propre,
   pas de règlement FREE à 0 (contrainte `reglement_montant_non_nul`) (tâche 7,
   `test_offrir_le_reste_a_zero_est_refuse`).

---

### Tâche 1 : marqueur, gardes des règlements, `annuler_vente`

**Fichiers :**
- Modifier : `BaseBillet/models_vente.py` (classe `Reglement`, l.303-412)
- Créer : `BaseBillet/migrations/0263_reglement_cloture_de_l_avance.py` (numéro : le
  suivant au moment du travail, vérifier `ls BaseBillet/migrations | tail`)
- Modifier : `BaseBillet/services_vente.py:2113` (`annuler_vente`)
- Modifier : `laboutik/management/commands/remettre_a_zero_les_ventes.py` (avant l.382),
  `Administration/management/commands/_demo_data_v2_ventes.py` (avant l.966),
  `tests/pytest/test_export_comptable.py:74`, `test_profils_csv_comptable.py:71`,
  `test_comptabilite_verify.py:257`
- Tests : `tests/pytest/test_reglement_couvert_par_une_cloture.py` (nouveau),
  `tests/pytest/test_vente_service.py:938-943` (réécrit)

**Interfaces :**
- Produit : `Reglement.cloture_de_l_avance` (FK nullable → `comptabilite.ClotureCaisse`,
  `on_delete=PROTECT`, `related_name="avances"`, `verbose_name=_("Clôture de l'avance")`) ;
  `Reglement.est_couvert_par_une_cloture() -> bool` (marqueur non nul **ou**
  `self.datetime < fin de la dernière J du lieu`) ; `annuler_vente` lève `ValueError` si
  la vente a un règlement.

- [ ] **1.1 Tests en échec** (`test_reglement_couvert_par_une_cloture.py`, fixtures de
  `tests/pytest/test_rapport_unique.py`) :
  `test_modifier_un_reglement_couvert_par_une_j_est_refuse` (save → `ValueError`) ;
  `test_supprimer_un_reglement_couvert_par_une_j_est_refuse` (delete → `ProtectedError`) ;
  `test_supprimer_un_reglement_marque_est_refuse` ;
  `test_supprimer_un_reglement_avant_toute_j_est_permis` ;
  `test_supprimer_un_reglement_d_une_vente_reglee_non_couverte_est_permis` (la garde ne
  regarde PAS le statut de la vente, §5.5) ;
  `test_annuler_une_vente_qui_a_un_reglement_est_refuse` ;
  `test_remettre_a_zero_passe_avec_un_reglement_marque` (appelle
  `supprimer_les_ventes_et_la_caisse` sur un lieu avec une J qui a marqué un règlement).
- [ ] **1.2** Lancer : échec attendu (`FieldError` / pas de refus).
- [ ] **1.3** Champ + migration (`AddField`, non destructive) ; `est_couvert_par_une_cloture`
  (import paresseux de `comptabilite.models.ClotureCaisse` ; dernière J =
  `ClotureCaisse.derniere_journaliere()`) ; garde dans `Reglement.save` (en plus de la
  garde « vente REGLEE ») ; `pre_delete` sur `Reglement` sur le patron de
  `refuser_la_suppression_d_un_article_d_une_vente_reglee` (BaseBillet/models.py) ;
  refus dans `annuler_vente` ; `Reglement.objects.update(cloture_de_l_avance=None)` avant
  la suppression des clôtures dans les deux commandes et les trois tests cités.
- [ ] **1.4** Réécrire `test_encaisser_vente_annulee_refuse` (`test_vente_service.py:938`)
  sans règlement avant l'annulation (le test vérifie l'encaissement d'une vente annulée).
- [ ] **1.5** Lancer les tests de la tâche + `test_vente_service.py`,
  `test_remettre_a_zero_les_ventes.py`, `test_export_comptable.py`,
  `test_profils_csv_comptable.py`, `test_comptabilite_verify.py` : PASS.
  `manage.py check` et `makemigrations --check` : OK.
- [ ] **1.6** Proposer le message : `feat(comptabilite): marqueur d'avance sur les règlements et garde des règlements clôturés`.

### Tâche 2 : `RapportDesVentes` en deux modes, R2 / R3, sections d'argent

**Fichiers :**
- Modifier : `comptabilite/rapport.py` (`__init__` l.439, querysets l.452-482, 725-738,
  `section_reglements` l.1297 / `_bloc_argent` l.1317, `section_caisse_especes` l.1419,
  `section_reconciliation` l.1514)
- Modifier (passer le mode) : `comptabilite/rapport.py:430`, `comptabilite/tasks.py:514`
  (`MODE_SERVICE`) et `:636` (`MODE_CALENDAIRE`), `comptabilite/admin.py:363`,
  `Administration/admin/tableau_de_bord.py:321` (`MODE_CALENDAIRE`),
  `laboutik/views.py:5167`, `:5835`, `:7038` (`MODE_SERVICE`) ; tous les appels dans
  `tests/` (`rg -n "RapportDesVentes\(" tests/`)
- Tests : `tests/pytest/test_rapport_avances.py` (nouveau) ;
  `tests/pytest/test_rapport_unique.py::test_vente_en_attente_hors_rapport` (réécrit,
  renommé `test_vente_en_attente_hors_ca_mais_argent_compte`)

**Interfaces :**
- Consomme : `Reglement.cloture_de_l_avance` (tâche 1).
- Produit : `RapportDesVentes(debut, fin, *, mode)` — `mode` obligatoire, `ValueError` si
  autre que `MODE_SERVICE` / `MODE_CALENDAIRE` ; `rapport.uuids_des_avances_recues() ->
  list[UUID]` (R2, lu **une fois** et figé dans l'instance) ;
  `rapport._reglements_recus_sur_additions_ouvertes()` (R2) et
  `rapport._reglements_recus_avant_la_periode()` (R3) ; nouvelles clés :
  `reconciliation["recu_sur_additions_ouvertes_en_centimes"]`,
  `reconciliation["recu_les_jours_precedents_en_centimes"]`,
  `reconciliation["detail_des_avances"]` (liste de dicts `uuid`, `vente`, `moyen`,
  `montant_en_centimes`, `datetime` ISO), seulement en mode service.

Règle (spec §4.2 / §4.4) — argent seulement (exclusion de `_reglements_d_argent`), ventes
en euros, `origine=LABOUTIK`, nature VENTE :
- service : R2 = non marqués, `datetime < fin`, vente pas encaissée avant `fin`
  (`datetime_encaissement` nul ou ≥ fin), vente non ANNULEE ; R3 = règlements marqués des
  ventes de R1.
- calendaire : R2 = `datetime ∈ [debut, fin[`, vente pas encaissée avant `fin` ;
  R3 = règlements des ventes de R1 avec `datetime < debut`.

- [ ] **2.1 Tests en échec** (`test_rapport_avances.py`) — valeurs du §9 de la spec :
  `test_part_du_soir_comptee_en_argent_pas_en_ca` (addition 38 €, part CASH 20 € :
  `argent_recu` = 2000, tiroir `especes_recues` = 2000, R2 = 2000, CA TTC = 0) ;
  `test_comptoir_identique_a_avant` (vente comptoir : R2 = R3 = 0, sections identiques à
  un calcul de référence) ; `test_cashless_jamais_en_avance` (règlement NFC daté avant
  fin, vente encaissée après : R2 = 0) ; `test_part_avec_monnaie_rendue_comptee_en_net` ;
  `test_calendaire_part_le_31_solde_le_1er_comptee_une_fois` (M de décembre R2 = 2000, M
  de janvier R1 = 3800 et R3 = 2000 → argent janvier = 1800) ;
  `test_r2_lu_une_seule_fois` (un règlement créé entre deux appels de section n'apparaît
  ni dans les totaux ni dans `detail_des_avances` : mock de la première lecture) ;
  `test_admin_bornes_libres_comptent_la_part_une_fois` (rapport temps réel de l'admin,
  fenêtre couvrant la J de la part et celle du solde, mode calendaire : argent = 3800) ;
  `test_mode_obligatoire` (`RapportDesVentes(d, f)` → `TypeError`) ;
  `test_mode_inconnu_refuse` (`ValueError`).
- [ ] **2.2** Lancer : échec.
- [ ] **2.3** Implémenter le mode, R2/R3, les trois sections ; les cinq termes de la
  réconciliation restent sur R1 et `argent_recu` = cinq termes + R2 − R3 ; le CA par moyen
  reste sur R1. Passer le mode à tous les appelants.
- [ ] **2.4** Réécrire `test_vente_en_attente_hors_rapport` (CA exclu, argent compté en R2).
- [ ] **2.5** Lancer `test_rapport_avances.py`, `test_rapport_unique.py`,
  `test_ventes_remontent_au_ticket_z.py`, `test_rapport_cloture_lisible.py`,
  `test_rapport_temps_reel.py`, `test_admin_tableau_de_bord_chiffres.py`,
  `test_recap_en_cours_coherence_admin.py` et les autres fichiers listés par
  `rg -l "RapportDesVentes\(" tests/` : PASS.
- [ ] **2.6** Proposer : `feat(comptabilite): le rapport compte l'argent reçu sur les additions ouvertes`.

### Tâche 3 : section « additions ouvertes » et lecteurs du rapport

**Fichiers :**
- Modifier : `comptabilite/rapport.py` (`section_additions_ouvertes`, ajout à
  `toutes_les_sections` en mode service et à `rapport_x`) ; section des offerts
  (l.1616-1622, 2217-2222 : libellé « dont offert en partie », D10)
- Modifier : `comptabilite/presentation.py:1252-1349` (réconciliation : deux nouvelles
  lignes, et la section), `laboutik/printing/formatters.py` (tickets X et Z),
  `comptabilite/admin.py`, gabarit de l'écran Ventes, récap du matin
  (`Administration/recap_quotidien.py`)
- Tests : `tests/pytest/test_rapport_additions_ouvertes.py` (nouveau)

**Interfaces :**
- Consomme : R2 / R3 (tâche 2).
- Produit : clé `additions_ouvertes` : `{"nombre", "total_en_centimes",
  "deja_recu_en_centimes", "additions": [{"vente", "table", "reste_en_centimes",
  "deja_recu_en_centimes"}], "ventes_en_pause": int}` ; toute lecture d'un Z utilise
  `.get(..., 0)` / `.get(..., [])` pour les anciens Z.

Règle (spec §5.1) : ventes `origine=LABOUTIK`, VENTE, EN_ATTENTE, avec une table **ou** un
règlement ; créées avant `fin`, non encaissées avant `fin`, non annulées au calcul ;
lignes et règlements datés avant `fin`. Pauses : `services_ventes_en_pause.ventes_en_pause`.

- [ ] **3.1 Tests en échec** : `test_additions_ouvertes_liste_table_et_partage_du_comptoir`
  (2 additions : nombre 2, totaux, déjà reçu) ;
  `test_panier_en_ligne_abandonne_absent` (vente LESPASS EN_ATTENTE avec lignes) ;
  `test_vente_creee_apres_la_fin_absente` ; `test_absente_des_h_m_a` ;
  `test_ancien_z_sans_nouvelles_cles_s_affiche` (rapport_json sans les clés →
  présentation et ticket Z sans erreur) ;
  `test_offerts_affiche_dont_offert_en_partie`.
- [ ] **3.2** Échec ; **3.3** implémenter ; **3.4** PASS + `test_cloture_caisse.py`,
  `test_rapport_cloture_lisible.py`, tests des tickets (`rg -l formatters tests/pytest`).
- [ ] **3.5** Proposer : `feat(comptabilite): le Z liste les additions ouvertes`.

### Tâche 4 : clôtures J / H / M / A, marqueur, service en cours

**Fichiers :**
- Modifier : `comptabilite/tasks.py` (`_enregistrer_la_cloture` l.334, J sans vente
  l.507-509, début de la première J l.495-502, `_creer_la_cloture_d_une_periode` l.573,
  `_periodes_finies_a_cloturer` l.952), `comptabilite/integrite.py:110`
  (`verifier_continuite_des_journees`, l.156-160), `laboutik/views.py`
  (`_calculer_datetime_ouverture_service` l.6288-6296, `_section_du_tiroir_du_service_en_cours`
  l.7032-7038), `comptabilite/admin.py:333-342` (début par défaut)
- Tests : `tests/pytest/test_cloture_avances.py` (nouveau)

**Interfaces :**
- Consomme : `RapportDesVentes(..., mode=MODE_SERVICE).uuids_des_avances_recues()` (tâche 2).
- Produit : `existe_une_avance_non_cloturee(fin) -> bool` dans `comptabilite/tasks.py`
  (R2 du mode service non vide) — utilisée par la J, le début du service et la vue.

- [ ] **4.1 Tests en échec** : `test_j_du_soir_marque_la_part` ;
  `test_j_du_solde_soustrait_la_part_marquee` (J1 argent 2000, J2 CA 3800 argent 1800,
  Σ argent = Σ CA = 3800) ; `test_j_creee_avec_une_part_seule` ;
  `test_premiere_j_du_lieu_prend_une_part_anterieure` ;
  `test_filet_garde_l_addition_ouverte_et_compte_la_part` ;
  `test_addition_ouverte_trois_jours_comptee_une_fois` (pas de J les jours sans activité) ;
  `test_course_reglement_invisible_compte_dans_la_j_suivante` (créer la J, écrire le
  règlement, `.update(datetime=<avant f>)` : non marqué, compté une fois ensuite) ;
  `test_pose_du_marqueur_incomplete_plante` (le nombre mis à jour ≠ détail → erreur, rien
  enregistré) ; `test_deux_parts_de_part_et_d_autre_d_une_j` ;
  `test_marqueur_reste_dans_son_lieu` ; `test_chaines_saines_apres_marquage_et_solde`
  (`verifier_chaine_ventes`, `verifier_chaine_clotures`) ;
  `test_tiroir_et_x_du_lendemain_sans_la_part_marquee` ;
  `test_ecran_ventes_et_x_avec_une_part_seule` ;
  `test_continuite_avec_j_sans_vente`.
- [ ] **4.2** Échec ; **4.3** implémenter (pose du marqueur : `filter(uuid__in=…,
  cloture_de_l_avance__isnull=True).update(...)` dans la transaction de l'enregistrement,
  comparer le nombre à `len(détail)`) ; **4.4** PASS + `test_cloture_unique.py`,
  `test_cloture_caisse.py`, `test_comptabilite_celery.py`, `test_reprise_clotures.py`.
- [ ] **4.5** Proposer : `feat(comptabilite): les clôtures marquent les avances reçues sur les additions`.

### Tâche 5 : FEC, compte d'avances 419800, API comptable

**Fichiers :**
- Modifier : `laboutik/plan_comptable_par_defaut.py` (`COMPTE_PAR_DEFAUT` l.179-191 :
  clé `avances_sur_additions` ; `COMPTES_DU_PLAN_PAR_DEFAUT`),
  `laboutik/plan_comptable.py` (avertir si 419800 existe avec un autre libellé, l.144-181)
- Créer : migration de données `laboutik/migrations/00NN_compte_avances_sur_additions.py`
  (patron « TENANT_APPS : rien dans public », skill djc)
- Modifier : `comptabilite/ventilation.py` (`ventiler_cloture` l.337 / filtre l.422-427,
  `date_de_debut_de_service` l.489-498, `_journees_datees_dans_la_periode` l.542-548,
  `ecritures_de_l_export` l.599-633, `journees_datees_entre` l.711-717),
  `comptabilite/tasks.py:763-790` (`journees_a_importer`), `api_v2/views.py:2043-2049`
  (`ClosureViewSet`), `comptabilite/ventes_a_facturer.py:449-453`
- Tests : `tests/pytest/test_fec_avances.py` (nouveau)

**Interfaces :**
- Consomme : marqueur (tâche 1), `cloture.avances` ; J sans vente (tâche 4).
- Produit : « J qui a des avances » = `cloture.avances.exists()` ; les filtres
  `numero_premiere_vente__isnull=False` deviennent « plage **ou** avances ».

Écritures (spec §5.6) : J de la part → débit compte du moyen / crédit 419800 ; J du solde
→ règlements marqués : débit 419800 au lieu du moyen. Journal = celui de la vente.
Date d'une J sans vente = début de la J (fuseau figé).

- [ ] **5.1 Tests en échec** : `test_fec_j_de_la_part_equilibre` ;
  `test_fec_j_du_solde_debite_les_avances` ; `test_fec_j_sans_vente_produit_et_date` ;
  `test_fec_mois_avec_j_sans_vente` ; `test_api_comptable_liste_une_j_d_avances` (+ export
  200) ; `test_solde_419800_egal_deja_recu_des_additions_ouvertes` ;
  `test_detail_du_z_egal_aux_avances_marquees` ;
  `test_compte_419800_deja_pris_avertit_sans_ecraser` ; `test_lieu_neuf_a_le_compte`.
- [ ] **5.2** Échec ; **5.3** implémenter ; **5.4** PASS + `test_fec_equilibre.py`,
  `test_export_comptable.py`, `test_api_v2_ventes_comptables.py`, tests de ventilation
  (`rg -l ventilation tests/pytest`).
- [ ] **5.5** Proposer : `feat(comptabilite): avances sur additions au FEC (419800)`.

### Tâche 6 : bouton de clôture « garder » / « abandonner »

**Fichiers :**
- Modifier : `laboutik/serializers.py:213-231` (`ClotureSerializer` : `forcer =
  serializers.ChoiceField(choices=["garder", "abandonner", "1"], required=False)`),
  `laboutik/views.py` (`cloturer` l.4759 : supprimer le refus l.4850-4867, lire `forcer`
  par le serializer ; `_terminer_le_service` l.4711 : paramètre `abandonner: bool`),
  `laboutik/services_addition_partagee.py` (supprimer `une_addition_est_en_cours_de_partage`,
  en-tête l.29-32), `laboutik/templates/laboutik/partial/hx_cloture_tables_ouvertes.html`
- Tests : `tests/pytest/test_cloture_garder_ou_abandonner.py` (nouveau) ;
  `test_addition_partagee.py:646` et `test_lignes_des_la_commande.py:632` (remplacés)

**Interfaces :**
- Consomme : `existe_une_avance_non_cloturee` (tâche 4), `montants_du_partage_de_la_vente`
  (`laboutik/services_table.py:266`).
- Produit : `data-testid="cloture-garder"` (bouton principal, `hx-vals`
  `{"uuid_pv": …, "forcer": "garder"}`), `data-testid="cloture-abandonner"`.

Textes (msgid FR, spec §5.4) : « Clôturer en gardant les additions ouvertes », « Clôturer
et abandonner », « Garder : les additions restent ouvertes et passent à demain. »,
« Abandonner : les additions sans part payée sont annulées (stock en perte), les ventes en
pause supprimées. » ; par addition « reste · déjà reçu ».

- [ ] **6.1 Tests en échec** : `test_cloture_pendant_un_partage_n_est_plus_refusee` ;
  `test_garder_cree_la_j_et_garde_additions_pauses_tables` ;
  `test_abandonner_comportement_actuel` ; `test_forcer_1_vaut_abandonner` ;
  `test_forcer_inconnu_400` ; `test_alerte_liste_les_additions_partagees_du_comptoir` ;
  `test_garder_sans_rien_a_cloturer_repond_aucune_vente` ;
  `test_garder_deux_fois_ne_cree_qu_une_j`.
- [ ] **6.2** Échec ; **6.3** implémenter ; **6.4** PASS + `test_addition_partagee.py`,
  `test_lignes_des_la_commande.py`, `test_ventes_en_pause.py`,
  `test_resto_addition_table.py`, `test_cloture_caisse.py`.
- [ ] **6.5** Vérifier l'alerte dans Chrome (`https://lespass.tibillet.localhost/`) ;
  capture pleine résolution dans `CHANGELOG/images/<date>-clotures-additions-ouvertes/`.
- [ ] **6.6** Proposer : `feat(laboutik): clôturer en gardant ou en abandonnant les additions ouvertes`.

### Tâche 7 : « Offrir le reste »

**Fichiers :**
- Modifier : `BaseBillet/services_vente.py:618` (`appliquer_le_paiement_a_un_article(ligne,
  taux_tva, part_en_jetons=0, offert_en_totalite=False, part_offerte=None)` ;
  `ValueError` si `part_offerte` et `offert_en_totalite`),
  `laboutik/views.py` (`PartageViewSet.offrir_le_reste`, `@action(detail=False,
  methods=["post"], url_path="offrir_le_reste")`), `laboutik/serializers.py` (serializer
  de l'action : `uuid_pv`, `uuid_vente`, `reste_annonce_centimes`,
  `cle_idempotence_paiement`), `laboutik/templates/laboutik/partial/hx_partage_addition.html`
  (bouton, mode gérant, seulement si une part est payée)
- Tests : `tests/pytest/test_offrir_le_reste.py` (nouveau)

**Interfaces :**
- Consomme : `_lignes_encore_dues_de_la_vente(vente, verrouiller=True)`
  (`services_addition_partagee.py:112`), `montants_du_partage_de_la_vente`,
  `encaisser_et_valider`, `cloturer_l_addition`, `_executer_avec_cle_idempotence`,
  `PartRefusee`.
- Produit : `repartir_le_reste_offert(vente, reste_en_centimes) -> list[tuple[LigneArticle,
  int]]` dans `laboutik/services_addition_partagee.py` (ordre `datetime`, `uuid` ; plafond
  par article = `total_catalogue − valeur des unités payées par PartDesArticles` ;
  Σ = reste) ; `data-testid="partage-offrir-le-reste"`.

Règles (spec §5.10, D10) : TVA 0 si l'article est offert en entier, sinon `ligne.vat` ;
`source_offert=OFFRIR` sur tout article touché ; un règlement FREE du reste (uuid = clé) ;
encaisser, libérer la table ; refus par `PartRefusee` / reste annoncé ; mode gérant requis.

- [ ] **7.1 Tests en échec** : `test_offrir_le_reste_solde_la_vente` (38 €, part 20 € la
  veille : vente REGLEE, offert 1800 réparti dans l'ordre d'écriture, FREE 1800, CA net
  2000, R3 = 2000 dans la J du solde, égalités vérifiées par `verifier_egalites`) ;
  `test_unites_payees_par_articles_non_offertes` ;
  `test_article_offert_en_partie_garde_sa_tva` ; `test_article_offert_en_entier_tva_zero` ;
  `test_refuse_sans_mode_gerant` ; `test_meme_cle_une_seule_ecriture` ;
  `test_reste_annonce_different_refuse` ; `test_offrir_le_reste_a_zero_est_refuse` ;
  `test_part_offerte_et_offert_en_totalite_exclusifs`.
- [ ] **7.2** Échec ; **7.3** implémenter ; **7.4** PASS + `test_addition_partagee.py`,
  `test_addition_payee_en_nfc_et_offerte.py`, `test_hors_argent_offerts.py`,
  `test_vente_service.py`.
- [ ] **7.5** Vérifier l'écran de partage dans Chrome, capture.
- [ ] **7.6** Proposer : `feat(laboutik): offrir le reste d'une addition partagée`.

### Tâche 8 : archivage LNE

**Fichiers :** modifier `laboutik/archivage.py` (bloc « avances » : règlements dont
`cloture_de_l_avance` est une J de la période, avec date et vente) ; test
`tests/pytest/test_archivage_avances.py`.

- [ ] **8.1** Test en échec `test_archive_exporte_les_avances_de_la_periode` ; **8.2**
  échec ; **8.3** implémenter ; **8.4** PASS + tests d'archivage existants
  (`rg -l archivage tests/pytest`).
- [ ] **8.5** Proposer : `feat(laboutik): l'archive LNE exporte les avances sur additions`.

### Tâche 9 : CHANGELOG, documentation, vérification d'ensemble

- [ ] **9.1** `CHANGELOG/<date>-clotures-additions-ouvertes.md` (format djc : Migration
  Oui — BaseBillet 0263 + migration du plan comptable ; Documentation ; captures des
  tâches 6 et 7 ; tests manuels : part le soir, J, solde le lendemain, garder / abandonner,
  offrir le reste). Mentionner : TVA d'une part déclarée le mois du solde (D9).
- [ ] **9.2** Mettre à jour `TECH_DOC/SESSIONS/COMPTABILITE/INDEX.md` (ligne 10 : CODÉ),
  la note D29 du chantier 05 (renvoi ici), le statut de la spec.
- [ ] **9.3** Page de doc de la clôture sur doc.tibillet.coop (skill `emdash-cli`,
  Portable Text brut) : « reçu sur des additions ouvertes », garder / abandonner, offrir le
  reste.
- [ ] **9.4** Avec l'accord du mainteneur : la suite pytest complète
  (`tee` dans un fichier, timeout ≥ 3000 s) ; sinon tous les fichiers cités dans les
  tâches 1 à 8.
- [ ] **9.5** Rapport final : fichiers modifiés, tests lancés et résultats, mutations
  vérifiées, nouvelles chaînes i18n, ce qui n'a pas été vérifié, messages de commit
  proposés.
