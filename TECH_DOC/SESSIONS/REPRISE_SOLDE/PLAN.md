# Reprise de solde — plan d'implémentation

> **Pour les agents :** exécuter tâche par tâche (superpowers:executing-plans). Cases à
> cocher `- [ ]`. **Aucun commit** : le mainteneur commite. Chaque tâche finit par un
> message de commit PROPOSÉ, sans mention de Claude.

**But :** une borne Pi 3 reprend le solde d'une ancienne carte 125 kHz (lu dans un CSV
posé sur le serveur) et le crédite en TLF sur une carte TiBillet, avec une vente
« Reprise de solde » hors encaissement.

**Architecture :** côté Lespass, un module `laboutik/reprise_de_solde.py` (lecture du
CSV + écriture de la reprise), un ViewSet JSON à deux actions protégé par la clé
LaBoutik, un nouveau moyen `PaymentMethod.REPRISE_SOLDE`, et une ligne à part dans le
rapport. Côté Pi, un programme `tkinter` qui lit les deux lecteurs et appelle l'API.

**Pile :** Django 4 / DRF / django-tenants, `fedow_core` (V2), `comptabilite/rapport.py` ;
Pi : Python 3, `pyserial`, `mfrc522`, `requests`, `tkinter`.

**Spec :** `TECH_DOC/SESSIONS/REPRISE_SOLDE/SPEC.md` (la lire avant toute tâche).

## Contraintes globales

- FALC : noms verbeux, commentaires FR (FALC) + résumé EN, `LOCALISATION :` en tête.
- `viewsets.ViewSet` explicite, `serializers.Serializer`, jamais `ModelViewSet`.
- Textes visibles : `_()` avec msgid **en français**. Ne PAS lancer
  `makemessages`/`compilemessages`.
- Montants en **centimes entiers** partout.
- Moyen : `PaymentMethod.REPRISE_SOLDE = "RS"`, libellé `_("Reprise de solde")`.
- Clé de vente : `f"reprise-solde-{ancien_uid}"`, `ancien_uid` normalisé (majuscules,
  sans espaces).
- Compte de contrepartie par défaut : `471000`.
- Limite de débit : `20/min` par clé LaBoutik (consulter + reprendre = 2 appels par client).
- Pas de nouveau modèle, pas de migration de données. Seule migration : le
  `AlterField` de choix généré par `makemigrations` pour `RS`.
- `ruff format` / `ruff check --fix` : seulement sur les fichiers **neufs**.
- Tests : `ulimit -v 8000000; timeout 600 docker exec lespass_django poetry run pytest <fichier> -q`
  (`ulimit` sur l'hôte, avant `docker exec`). Fichiers ciblés seulement ; la suite
  complète se lance sur accord du mainteneur.
- Chaque test nouveau est vu ÉCHOUER (mutation volontaire) avant d'être déclaré bon.

## Points à surveiller (non couverts par la spec, testés dans la tâche indiquée)

1. Ligne du CSV avec un solde illisible (`abc`, vide) ou plus de 2 décimales → la carte
   est traitée comme « inconnue » et l'erreur est journalisée, jamais de crash 500 (T2).
2. CSV en BOM UTF-8 (export Excel) ou séparateur `,` au lieu de `;` → lu quand même (T2).
3. Même ancienne carte présente deux fois dans le CSV → refus explicite, pas de choix
   arbitraire (T2).
4. Trame série coupée en deux lectures (`0119107C3` puis `7\r`, observé sur le vrai
   lecteur) → un seul UID reconstitué (T6).
5. Ancienne carte qui reste posée (trame répétée toutes les ~1,4 s) → le parcours ne
   repart pas (T6).

---

### Tâche 1 : le moyen de paiement « Reprise de solde »

**Fichiers :**
- Modifier : `BaseBillet/models.py:92-110` (`PaymentMethod`)
- Créer : migration(s) de choix (`makemigrations BaseBillet` ; vérifier qu'elle ne
  contient que des `AlterField` de `choices`)
- Modifier : `comptabilite/rapport.py:136-142` (`MOYENS_HORS_ARGENT`)
- Modifier : `laboutik/reports.py:102` (son propre `MOYENS_HORS_ARGENT`, lu par
  `laboutik/views.py:6279` et `Administration/admin/laboutik.py:1683, 2556`)
- Modifier : `comptabilite/services.py:461-465` (`CATEGORIES_PAIEMENT_AFFICHAGE`, mettre
  `"RS"` dans `autres`)
- Modifier : `laboutik/plan_comptable_par_defaut.py:221-232` (ligne
  `{"moyen": "RS", "libelle": "Reprise de solde", "numero": "471000"}` ; mettre à jour le
  commentaire au-dessus si nécessaire)
- Test : `tests/pytest/test_reprise_de_solde_moyen.py`

**NE PAS toucher** : `moyens_sans_ecriture_d_argent` (`laboutik/plan_comptable.py:499`),
`MOYENS_OFFERTS` et `MOYENS_HORS_ENCAISSEMENT` (`BaseBillet/services_vente.py:77-83`).

**Interfaces — produit :** `PaymentMethod.REPRISE_SOLDE` (`"RS"`).

- [ ] **Étape 1 : tests qui échouent**
  - `test_le_moyen_reprise_de_solde_existe` : `PaymentMethod.REPRISE_SOLDE == "RS"`,
    libellé `"Reprise de solde"`.
  - `test_la_reprise_de_solde_n_est_pas_de_l_argent` :
    `PaymentMethod.REPRISE_SOLDE in MOYENS_QUI_NE_SONT_PAS_DE_L_ARGENT` et pas dans
    `MOYENS_CASHLESS`.
  - `test_la_reprise_a_un_compte_par_defaut` : la ligne `RS` du plan par défaut a le
    numéro `"471000"`.
  - `test_la_reprise_ne_deplace_pas_les_moyens_offerts` : `"RS"` absent de
    `MOYENS_OFFERTS` et de `moyens_sans_ecriture_d_argent()` (ou de la constante
    qu'elle lit).
- [ ] **Étape 2 :** lancer, voir échouer (`AttributeError: REPRISE_SOLDE`).
- [ ] **Étape 3 :** ajouter la valeur et les lignes listées ; `makemigrations BaseBillet`
  (et toute autre app que Django signale) ; relire la migration.
- [ ] **Étape 4 :** relire les autres lecteurs du moyen listés en SPEC §5.4
  (`laboutik/reports.py`, `laboutik/ventilation.py`, `laboutik/integrity.py`,
  `laboutik/archivage.py`, `Administration/admin/tableau_de_bord.py`) : un code inconnu ne doit rien casser ni être
  compté comme encaissé. Noter ce qui a été vérifié dans le rapport de tâche.
- [ ] **Étape 5 :** tests verts + `docker exec lespass_django poetry run python manage.py check`.
- [ ] **Étape 6 :** proposer le message : `feat(comptabilite): moyen de paiement « Reprise de solde », hors argent`.

### Tâche 2 : lecture du CSV des anciens soldes

**Fichiers :**
- Créer : `laboutik/reprise_de_solde.py`
- Modifier : `.gitignore` (ajouter `/reprise_solde/`, avec le `/` initial : sans lui,
  le motif ignorerait aussi `controlvanne/Pi/reprise_solde/`)
- Test : `tests/pytest/test_reprise_de_solde_csv.py`

**Interfaces — produit :**
- `DOSSIER_DES_CSV_DE_REPRISE: pathlib.Path` = `Path(settings.BASE_DIR) / "reprise_solde"`
  (les tests le remplacent par `monkeypatch` vers `tmp_path`).
- `chemin_du_csv_du_lieu() -> Path` : `DOSSIER / f"{connection.schema_name}.csv"`.
- `class FichierDeRepriseAbsent(Exception)`.
- `normaliser_l_ancien_uid(texte: str) -> str` : `strip()`, majuscules, espaces retirés.
- `lire_le_solde_d_une_ancienne_carte(ancien_uid: str) -> int | None` : centimes, ou
  `None` si la carte n'est pas dans le fichier (ou si sa ligne est illisible).
  Lève `FichierDeRepriseAbsent` si le fichier n'existe pas. Relit le fichier à chaque
  appel.

**Format provisoire** : en-tête `ancien_uid;solde`, solde en euros `23,50` (virgule ou
point). Lu en `utf-8-sig`, séparateur détecté entre `;` et `,`
(`csv.Sniffer().sniff(..., delimiters=";,")`). Conversion par `Decimal`, refus si plus de
2 décimales.

- [ ] **Étape 1 : tests qui échouent** (fichier écrit dans `tmp_path`) :
  - `test_un_solde_en_euros_est_lu_en_centimes` : `0119107C37;23,50` → `2350`.
  - `test_l_uid_est_compare_sans_casse_ni_espaces` : ligne ` 0119107c37 ` trouvée par
    `"0119107C37"`.
  - `test_une_carte_absente_rend_none`.
  - `test_pas_de_fichier_leve_fichier_de_reprise_absent`.
  - `test_un_solde_illisible_rend_none_et_journalise` (`abc`, vide, `1,234`) — `caplog`.
  - `test_un_fichier_excel_bom_et_virgule_est_lu` (BOM + séparateur `,` + solde `12.00`).
  - `test_une_carte_en_double_dans_le_csv_rend_none_et_journalise`.
- [ ] **Étape 2 :** voir échouer (`ModuleNotFoundError`).
- [ ] **Étape 3 :** écrire le module (fichier neuf : `ruff check --fix` + `ruff format`
  autorisés).
- [ ] **Étape 4 :** tests verts.
- [ ] **Étape 5 :** proposer le message : `feat(laboutik): lecture du CSV des anciens soldes`.

### Tâche 3 : écrire une reprise (crédit TLF + vente)

**Fichiers :**
- Modifier : `laboutik/reprise_de_solde.py`
- Test : `tests/pytest/test_reprise_de_solde_ecriture.py`

**Interfaces :**
- Consomme : T1 `PaymentMethod.REPRISE_SOLDE` ; T2 `lire_le_solde_d_une_ancienne_carte`,
  `normaliser_l_ancien_uid`, `FichierDeRepriseAbsent`.
- Produit :
  - `cle_de_la_vente_de_reprise(ancien_uid: str) -> str` → `"reprise-solde-<UID>"`.
  - `@dataclass EtatDeLAncienneCarte` : `statut: str` (`"inconnue"` | `"deja_reprise"` |
    `"a_reprendre"` | `"solde_nul"`), `montant_en_centimes: int | None`,
    `date_de_reprise: datetime | None`, `numero_de_la_carte_creditee: str | None`.
  - `etat_de_l_ancienne_carte(ancien_uid: str) -> EtatDeLAncienneCarte` : n'écrit rien.
    Une vente avec la clé existe → `deja_reprise` (date = `datetime_creation` de la
    vente, numéro = `carte.number` de son règlement `RS`), avant même de lire le CSV.
  - `class RepriseRefusee(Exception)` avec attribut `code: str` parmi
    `"ancienne_carte_inconnue"`, `"deja_reprise"`, `"solde_nul"`,
    `"carte_tibillet_inconnue"`, `"configuration_incomplete"`.
  - `@dataclass ResultatDeReprise` : `montant_en_centimes: int`,
    `numero_de_la_carte: str`, `nouveau_solde_tlf_en_centimes: int`, `uuid_de_la_vente`.
  - `reprendre_le_solde(ancien_uid: str, tag_id: str, ip: str) -> ResultatDeReprise` :
    lève `RepriseRefusee`.

**Ordre imposé dans `reprendre_le_solde`** (SPEC §5.2-5.3), dans un `transaction.atomic()` :
1. état de l'ancienne carte (refus `deja_reprise` / `ancienne_carte_inconnue` / `solde_nul`) ;
2. lire avant d'écrire, sinon `configuration_incomplete` :
   - le TLF **du lieu** : `Asset.objects.filter(tenant_origin=connection.tenant,
     category=Asset.TLF, active=True, archive=False)` — exactement un, sinon refus
     (`obtenir_assets_accessibles` inclut les assets fédérés d'autres lieux) ;
   - le produit `methode_caisse="RE", asset=tlf` et son tarif « Libre » ;
   - le compte : `compte_pour_reglement(PaymentMethod.REPRISE_SOLDE, None)`
     (`laboutik/plan_comptable.py`), `CompteComptableManquant` → refus ;
3. `CarteCashless` par `tag_id` (majuscules) avec `detail` — sinon
   `carte_tibillet_inconnue` ; wallet par `CarteService.scanner_carte(carte,
   carte.detail.origine, ip)` (JAMAIS `_obtenir_ou_creer_wallet`) ;
4. `ouvrir_vente(origine=SaleOrigin.LABOUTIK, nature=Vente.Nature.VENTE, unite="EUR",
   carte=carte, idempotency_key=cle)` puis **vérifier qu'elle est neuve** :
   `statut == EN_ATTENTE` et aucune `LigneArticle` ni `Reglement` — sinon
   `deja_reprise` (course perdue contre un autre appel : `get_or_create`,
   `services_vente.py:397`) ;
5. `TransactionService.creer_recharge(sender_wallet=tlf.wallet_origin,
   receiver_wallet=wallet, asset=tlf, montant_en_centimes=..., tenant=..., ip=ip,
   comment="Reprise de solde <UID>")` ;
6. `ajouter_article(vente, pricesold=<pricesold du tarif Libre>, quantite=Decimal("1"),
   prix_unitaire=montant, taux_tva=Decimal("0"), hors_chiffre_affaires=True,
   asset=tlf.uuid, status=LigneArticle.VALID)`. Le `pricesold` :
   `obtenir_ou_creer_produit_vendu(produit, None)` (`services_vente.py:2191`), puis
   `PriceSold` de ce `productsold` et du tarif Libre, comme `laboutik/views.py:9005-9023`.
   **Pas** `get_or_create_pricesold_refund` (tarif « Refund ») ;
7. `ajouter_reglement(vente, moyen=PaymentMethod.REPRISE_SOLDE, montant=montant,
   carte=carte, wallet=wallet, fedow_transaction_uuid=<transaction>.uuid)` —
   **sans `asset`** : `compte_pour_reglement` lit d'abord le compte de la monnaie ;
   avec l'asset TLF, un lieu qui a mappé son TLF sur 419100 écrirait débit 419100 /
   crédit 419100, et le 471000 ne serait jamais touché ;
8. `encaisser_vente(vente)` en dernier ; `logger.info` (UID, tag, montant, vente) ;
9. nouveau solde : `WalletService.obtenir_solde(wallet, tlf)`.

Fixtures : copier le modèle de `tests/pytest/test_virement_recu_vente.py` (lieu `lespass`
via `tenant_context`, `django_db`) et `fabriques_vente.py`. Créer le `MappingMoyenDePaiement`
`RS` dans la fixture. Une carte de test avec `detail` (voir les fabriques existantes).

- [ ] **Étape 1 : tests qui échouent**
  - `test_une_reprise_credite_le_tlf_de_la_carte` : solde TLF +2350.
  - `test_une_reprise_ecrit_une_vente_reglee_hors_chiffre_d_affaires` : vente `REGLEE`,
    clé `reprise-solde-0119107C37`, un article `hors_chiffre_affaires=True` taux 0, un
    règlement `RS` de 2350 avec `carte` et `fedow_transaction_uuid`.
  - `test_une_seconde_reprise_est_refusee_sans_rien_ecrire` : `RepriseRefusee` code
    `deja_reprise` ; solde inchangé ; 1 seule vente.
  - `test_une_vente_creee_pendant_la_reprise_empeche_le_credit` : simuler la course
    perdue en créant la vente concurrente (clé + un article) **entre** l'étape 1 et
    l'étape 4, via un `monkeypatch` de `CarteService.scanner_carte` qui la crée puis
    appelle l'original → refus `deja_reprise`, **aucune `Transaction` fedow créée**.
    (Créée avant l'appel, l'étape 1 répondrait déjà : la garde ne serait pas testée.)
  - `test_une_carte_tibillet_inconnue_est_refusee`.
  - `test_une_ancienne_carte_absente_du_csv_est_refusee`.
  - `test_un_solde_nul_est_refuse`.
  - `test_sans_compte_de_contrepartie_la_reprise_est_refusee_sans_ecrire` (pas de
    mapping `RS`) → `configuration_incomplete`, aucune vente.
  - `test_l_etat_d_une_carte_deja_reprise_donne_la_date_et_la_carte`.
  - `test_deux_anciennes_cartes_s_additionnent_sur_la_meme_carte_tibillet`.
  - `test_une_carte_d_un_autre_lieu_est_acceptee`.
  - `test_seul_le_tlf_du_lieu_est_credite` (un TLF d'un autre lieu existe aussi).
  - `test_l_etat_d_une_vente_sans_reglement_rs_rend_un_numero_vide` (pas de crash).
  - `test_la_chaine_des_ventes_reste_valide` (`laboutik.integrity.verifier_chaine_ventes`).
- [ ] **Étape 2 :** voir échouer.
- [ ] **Étape 3 :** implémenter.
- [ ] **Étape 4 :** tests verts ; mutation : retirer la vérification « vente neuve » →
  `test_une_vente_creee_pendant_la_reprise...` doit échouer ; remettre.
- [ ] **Étape 5 :** proposer le message : `feat(laboutik): reprise de solde — crédit TLF et vente « Reprise de solde »`.

### Tâche 4 : la reprise dans le rapport (ligne à part)

**Fichiers :**
- Modifier : `comptabilite/rapport.py` (`_articles_de_recharge_encaissees` ~l.545,
  `_annexe_recharges_et_cartes` ~l.2213)
- Modifier : `comptabilite/presentation.py` (~l.1646, lignes des recharges)
- Vérifier : `laboutik/views.py:7053` (synthèse type × moyen), tickets X/Z
  (`laboutik/printing/formatters.py`), exports PDF/CSV du rapport : ajouter la ligne là
  où les recharges et cartes sont listées.
- Test : `tests/pytest/test_reprise_de_solde_rapport.py`

**Interfaces :**
- Consomme : T3 `reprendre_le_solde` (pour fabriquer une reprise en test).
- Produit : `_articles_de_reprise_de_solde()` (méthode du rapport) et, dans
  `section_annexe()["recharges_et_cartes"]`, la clé
  `"reprises_de_solde": {"nombre": int, "total_en_centimes": int}`.

Règles :
- `_articles_de_recharge_encaissees()` exclut les articles dont la vente a un règlement
  `RS` (`.exclude(vente__reglements__moyen=PaymentMethod.REPRISE_SOLDE)`) ;
  `_articles_de_reprise_de_solde()` = même base, restreinte à ces ventes. Libellé :
  `_("Reprises de solde")`.
- **`_chiffre_affaires_par_moyen` (`rapport.py:1084-1127`)** : la vente de reprise n'a
  aucun moyen d'argent ; sa part hors CA (2350) partirait en −23,50 € sous « Plusieurs
  moyens ». Exclure ces ventes de `hors_chiffre_affaires_par_vente` (l.1091-1098) avec le
  même `.exclude`.
- Médiane « recharges par carte » (`rapport.py:2901`) : la reprise en sort (cohérent
  avec l'option a) ; le noter en commentaire.
- **Anciennes clôtures** : leur `rapport_json` n'a pas la clé `reprises_de_solde`.
  `presentation.py` et les tickets (`laboutik/printing/formatters.py:788`) la lisent
  avec `.get(...)` et n'affichent la ligne que si elle est présente et non nulle.

- [ ] **Étape 1 : tests qui échouent** (une recharge espèces de 1000 via les fabriques
  existantes + une reprise de 2350, même période) :
  - `test_la_reprise_n_est_pas_dans_les_recharges_encaissees` : total recharges = 1000.
  - `test_la_reprise_a_sa_ligne_dans_l_annexe` : `reprises_de_solde == {"nombre": 1,
    "total_en_centimes": 2350}`.
  - `test_la_reprise_ne_change_pas_l_argent_recu_ni_les_ventes_payees_en_argent` :
    réconciliation identique à celle d'un rapport sans la reprise.
  - `test_la_presentation_affiche_la_ligne_reprises_de_solde`.
  - `test_la_ventilation_de_la_reprise_est_equilibree` : écritures de la clôture
    (`comptabilite/ventilation.py`) : débit 471000 = crédit 419100 = 2350, **même avec un
    `MappingMonnaie` posé sur le TLF**.
  - `test_le_chiffre_d_affaires_par_moyen_reste_juste_avec_une_reprise` : Σ `par_moyen`
    = CA TTC, pas de clé « plusieurs moyens ».
  - `test_une_ancienne_cloture_sans_la_cle_s_affiche` : présentation d'un rapport sans
    `reprises_de_solde` → pas d'erreur, pas de ligne.
- [ ] **Étape 2 :** voir échouer.
- [ ] **Étape 3 :** implémenter ; relancer `tests/pytest/test_rapport_unique.py`
  (non-régression).
- [ ] **Étape 4 :** tests verts.
- [ ] **Étape 5 :** proposer le message : `feat(comptabilite): les reprises de solde ont leur ligne dans le rapport, hors recharges encaissées`.

### Tâche 5 : l'API de la borne

**Fichiers :**
- Créer : `laboutik/views_reprise_de_solde.py` (`RepriseDeSoldeViewSet`,
  `RepriseDeSoldeThrottle`)
- Modifier : `laboutik/serializers.py` (2 serializers d'entrée)
- Modifier : `laboutik/urls.py` (`router.register(r"reprise-solde", RepriseDeSoldeViewSet,
  basename="laboutik-reprise-solde")`)
- Test : `tests/pytest/test_reprise_de_solde_api.py`

**Interfaces :**
- Consomme : T3 `etat_de_l_ancienne_carte`, `reprendre_le_solde`, `RepriseRefusee` ;
  T2 `FichierDeRepriseAbsent`.
- Produit (pour le Pi, T6) :
  - `POST /laboutik/reprise-solde/consulter/` `{"ancien_uid": str}` → 200
    `{"statut", "montant_en_centimes", "date_de_reprise", "numero_de_la_carte_creditee"}`.
  - `POST /laboutik/reprise-solde/reprendre/` `{"ancien_uid": str, "tag_id": str}` →
    200 `{"statut": "reprise_faite", "montant_en_centimes", "numero_de_la_carte",
    "nouveau_solde_tlf_en_centimes"}` ; refus → 409 `{"statut": <code de RepriseRefusee>}`.
  - Pas de CSV → 404 sur les deux. Entrée invalide → 400. Trop d'appels → 429.
  - En-tête : `Authorization: Api-Key <clé>`.

Permission : `HasLaBoutikTerminalAccess`. Throttle : copier `AuthorizeTireuseThrottle`
(`controlvanne/viewsets.py:653`), `rate = "20/min"`, identifiant par
`request.laboutik_api_key.prefix` (posé par `BaseBillet/permissions.py:113`), lieu dans la
clé de cache. `consulter` sur une carte inconnue → `logger.warning`. Serializers :
`ancien_uid` = 10 caractères hexadécimaux après normalisation ; `tag_id` non vide.

Fixtures : clé LaBoutik d'un terminal — copier le modèle de
`tests/pytest/test_hardware_auth_bridge.py` ou `test_discovery_claim_creates_termuser.py`.

- [ ] **Étape 1 : tests qui échouent**
  - `test_consulter_sans_cle_est_refuse` (401/403).
  - `test_consulter_une_carte_a_reprendre_rend_le_montant`.
  - `test_reprendre_rend_le_nouveau_solde`.
  - `test_reprendre_une_carte_deja_reprise_rend_409_deja_reprise`.
  - `test_sans_csv_les_deux_routes_rendent_404`.
  - `test_un_ancien_uid_mal_forme_rend_400`.
  - `test_au_dela_de_20_appels_par_minute_la_cle_est_freinee` (429).
  - `test_consulter_une_carte_inconnue_journalise_un_avertissement` (`caplog`).
  - Fixture `autouse` qui vide le cache avant chaque test (toutes les requêtes partagent
    la même clé : sinon 429 aléatoires).
- [ ] **Étape 2 :** voir échouer.
- [ ] **Étape 3 :** implémenter (fichier neuf : ruff autorisé ; `serializers.py` et
  `urls.py` existants : ni `ruff format` ni `--fix`).
- [ ] **Étape 4 :** tests verts.
- [ ] **Étape 5 :** proposer le message : `feat(laboutik): API de la borne de reprise de solde`.

### Tâche 6 : le programme de la borne (Pi 3)

**Fichiers :**
- Créer : `controlvanne/Pi/reprise_solde/trames.py` (`AssembleurDeTrames`, **sans
  aucun import matériel** : testable dans le conteneur)
- Créer : `controlvanne/Pi/reprise_solde/lecteur_ancienne_carte.py`
- Créer : `controlvanne/Pi/reprise_solde/appairage.py` (POST `/api/discovery/claim/`,
  écrit `SERVER_URL` et `API_KEY` dans un `.env` propre à la borne :
  `make claim` sort en erreur sans `tireuse_uuid`, `claim.sh:104`, et le PIN serait
  consommé pour rien)
- Créer : `controlvanne/Pi/reprise_solde/client_reprise.py`
- Créer : `controlvanne/Pi/reprise_solde/borne.py` (point d'entrée `python3 -m
  reprise_solde.borne` depuis `controlvanne/Pi/`)
- Créer : `controlvanne/Pi/reprise_solde/README.md` (installation : `python3-tk`, groupe
  `dialout`, appairage par `python3 -m reprise_solde.appairage <PIN> <URL>`, lancement)
- Test : `tests/pytest/test_reprise_de_solde_trame.py` (import par `sys.path`, modèle
  `tests/pytest/test_controlvanne_pi_controleur.py:31-34` ; lancé dans le conteneur)

**Interfaces :**
- Consomme : T5 (routes et JSON ci-dessus) ; l'URL du serveur et la clé dans
  `controlvanne/Pi/reprise_solde/.env` (`SERVER_URL`, `API_KEY`, `SSL_VERIFY`, mêmes noms
  que `controlvanne/Pi/config/settings.py`), écrit par `appairage.py` ; `hardware/rfid_reader.RFIDReader().read_uid()` pour le RC522.
- Produit :
  - `class AssembleurDeTrames` : `ajouter(octets: bytes) -> list[str]` rend les UID
    complets (10 hex, majuscules) au fil des `\r`, garde le reste partiel, ignore les
    trames invalides.
  - `class LecteurAncienneCarte(port="/dev/ttyUSB0", vitesse=9600)` :
    `lire_un_uid(delai_max_en_secondes: float) -> str | None`.
  - `class ClientReprise(url_du_serveur, cle_api)` : `consulter(ancien_uid) -> dict`,
    `reprendre(ancien_uid, tag_id) -> dict` (le `statut` du JSON ; erreurs réseau →
    `{"statut": "serveur_injoignable"}` ; 429 → `{"statut": "trop_d_essais"}`).

Écran `tkinter` plein écran (SPEC §5.8) : états `attente` → `solde_trouve` (30 s max
pour poser la carte TiBillet) → `succes` / `erreur` (5 s) → `attente`. Les lectures
matérielles tournent dans un thread, l'écran est mis à jour par `root.after`. Après un
succès ou une erreur, le même ancien UID est ignoré tant qu'il reste posé (pas de trame
depuis 3 s = retiré).

- [ ] **Étape 1 : tests qui échouent** (`AssembleurDeTrames`, sans matériel) :
  - `test_une_trame_complete_donne_un_uid` : `b"0119107C37\r"` → `["0119107C37"]`.
  - `test_une_trame_coupee_en_deux_donne_un_seul_uid` : `b"0119107C3"` puis `b"7\r"`.
  - `test_une_trame_invalide_est_ignoree` : `b"\x00\x98\xe0\r"` → `[]`.
  - `test_deux_trames_dans_une_lecture`.
- [ ] **Étape 2 :** voir échouer (dans le conteneur, comme les autres tests pytest).
- [ ] **Étape 3 :** écrire les trois modules + README (fichiers neufs : ruff autorisé).
- [ ] **Étape 4 :** tests verts. Essai réel côté hôte (pas de RC522) : lancer
  `LecteurAncienneCarte` sur `/dev/ttyUSB0` et afficher les UID lus, si le lecteur est
  branché. L'essai sur Pi avec écran et RC522 est fait par le mainteneur.
- [ ] **Étape 5 :** proposer le message : `feat(controlvanne): borne Pi de reprise de solde (lecteur 125 kHz + RC522 + écran)`.

### Tâche 7 : CHANGELOG

**Fichiers :** Créer `CHANGELOG/2026-12-21-reprise-de-solde.md` (format du skill djc :
migration Oui — nom de la migration de T1 ; `**Documentation :** Aucune page : outil
ponctuel pour un lieu` ; pas de section `### Documentation` ; mise en service :
créer à la main le `MappingMoyenDePaiement` `RS` → 471000 du lieu dans l'admin (plan
comptable), déposer le CSV dans `reprise_solde/<schema>.csv` ; tests manuels :
appairage, parcours nominal, double reprise, Z du jour). Pas de capture d'écran
(écran `tkinter` sur Pi, à faire par le mainteneur sur le vrai matériel).

- [ ] **Étape 1 :** écrire le fichier.
- [ ] **Étape 2 :** signaler au mainteneur les chaînes `_()` ajoutées (workflow i18n à
  lancer par lui).
