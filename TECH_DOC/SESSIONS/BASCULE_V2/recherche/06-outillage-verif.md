# Exploration 6 : l'outillage pour prouver une migration d'argent (rapport en lecture seule)

Je n'ai rien écrit, rien lancé sur une base, rien lu de personnel. Pas de git d'écriture.

## 0. Résumé

1. **`verify_transactions` est l'outil central, mais il est faux aujourd'hui.** Ses règles de débit et de crédit ne suivent plus celles de `services.py`. C'est le bloquant B1 de l'audit. La correction est prévue au ROADMAP, mais elle n'est pas faite.
2. **Le test de conservation de la monnaie n'existe pas dans le code**, alors que `TESTS-STRATEGIE.md` le présente comme le test central.
3. **Il n'existe aucun test de concurrence sur l'argent.** Le seul test à plusieurs fils porte sur des `get_or_create`.
4. **Rien n'existe encore pour comparer l'ancien Fedow et `fedow_core`.** La fiche du banc de charge le note comme reste à faire.
5. **La méthode de répétition du chantier 05-R est très solide et réutilisable** : pile isolée, passage à blanc, rapports chiffrés, contrôles SQL avant et après, nuit chronométrée.
6. **Les deux moteurs ne comptent pas les mêmes choses** (audit B4). Il faut donc comparer les soldes des **portefeuilles de personnes** et ne pas rejouer les transactions telles quelles.

---

## 1. Les invariants monétaires (vérifié sauf mention)

| Outil | Ce qu'il prouve | Angles morts |
|---|---|---|
| `fedow_core/management/commands/verify_transactions.py` | Trois contrôles : trous dans les identifiants, en simple avertissement (l.116-169). `Token.value` égal à la somme des crédits moins la somme des débits (l.171-258). Asset autorisé pour le lieu de la transaction (l.260-330). | Voir la liste juste après ce tableau. |
| `laboutik/management/commands/verify_integrity.py` | Chaîne HMAC des ventes réglées et des clôtures, pour chaque lieu (l.7-30). Code 1 en cas d'anomalie (l.80-83). | Ne touche pas `fedow_core` : aucun solde, aucune transaction monétaire. `get_solo()` peut créer la ligne du singleton (l.17-19). |
| `laboutik/management/commands/verifier_archive.py` | HMAC des fichiers d'une archive fiscale ZIP. Code 1 sinon (l.108-111). | **Il écrit en base** : une entrée de journal par `creer_entree_journal` (~l.86-90). Il ne voit pas la monnaie. |
| Fedow `reconcile_tokens` | Recalcule le solde attendu de chaque token selon les vraies règles de `save()`. Passage à blanc par défaut, `--apply` pour créer des transactions `CORRECTION`. | **N'existe plus sur disque.** Ajouté par le commit `fbe0c47` (2026-06-10), supprimé « obsolète » par `b70431c` (2026-11-11). Lisible par `git show fbe0c47:fedow_core/management/commands/reconcile_tokens.py`. Ne tient pas compte des `CORRECTION` déjà écrites. |
| `Fedow/TECH_DEV/DRIFT/README.md` | La méthode : effets exacts de chaque action (§8.1, l.192-201). L'équation « encaissé − versé = reste dû », validée au centime contre LaBoutik (§8.2). Les requêtes de dérive en ORM et en SQL brut (§10.1-10.2, l.245-291), la détection des embranchements de la chaîne (§10.3), le récapitulatif d'un lieu (§10.4). | Écrit pour l'asset FED. La formule « attendu » de §10.1 **ignore `COR`** (ajoutée après, `models.py:802-811`). Elle donnerait une fausse dérive dès qu'une `CORRECTION` existe. |

**Angles morts de `verify_transactions`** (vérifié) :
- **REFILL et BANK_TRANSFER faux.** Il traite comme « sans débit » seulement `[FIRST, CREATION]` (l.204). `services.py` y met aussi `REFILL` et `BANK_TRANSFER` (l.843-848). `BANK_TRANSFER` ne crédite pas non plus le receveur (l.867-870).
  - Conséquence : de fausses erreurs sur chaque portefeuille de lieu, déjà constatées (`CHARGE/CONSTATS-2026-12-02-distant.md` §8, l.153-159 : 214 100, 29 100 et 20 900 centimes).
- **`--fix-tokens` fabriquerait de la monnaie** (audit `02-audit-profond.md`, B1).
  - Il écrit sans verrou ni transaction atomique (l.350-357).
  - Correction prévue (`ROADMAP.md:181`) mais pas faite. Le tableau du ROADMAP déclare pourtant C-B « couvert » (`ROADMAP.md:25`).
  - Le test « BANK_TRANSFER → 0 divergence » est absent : `test_verify_transactions.py` n'utilise que `CREATION` (l.194, 284).
- **Le code de sortie vaut toujours 0** (l.101-109, aucune `CommandError`). Le banc lit donc le texte (`benchmark/scripts/mesurer.py:743-748`).
- **`--tenant` fausse les monnaies fédérées.** Les tokens sont filtrés par `asset.tenant_origin` (l.187-191), les transactions par `tx.tenant` (l.195-197). Une monnaie dépensée dans d'autres lieux (cas CLAF) donne de fausses divergences.
- **La cohérence lieu/asset ignore `Federation.tenants`** (l.300-306 ; `tests/PIEGES.md` piège 74, l.1667). Faux positifs possibles.
- **Pas de contrôle global par asset** (somme des tokens contre émissions et destructions).
- **Ne voit pas les mouvements sans token** : la boucle part des tokens (l.206). Un portefeuille qui a des transactions mais aucune ligne `Token` passe inaperçu.
- **Deux agrégats par token** (l.212-228) : très lent sur un gros volume.
- **Aucune photo cohérente.** Lancé pendant que la base vit, il peut donner de faux écarts.
- **`Transaction.hash` est nul en V2** (`fedow_core/models.py` ~l.488). Aucune empreinte ne prouve qu'une transaction importée n'a pas été modifiée.

**Contraintes de base qui aident** (vérifié) :
- `unique_token_per_wallet_asset` (`fedow_core/models.py:374`).
- `Transaction.uuid` unique, « conservé pour les imports depuis l'ancien Fedow » (l.479-485) : une clé d'idempotence naturelle.
- **Absente** : aucune `CheckConstraint value >= 0` sur `Token` (l.362-366, un solde négatif est admis).

## 2. Les tests existants

**Le test de conservation de la monnaie n'existe pas** (vérifié). Il est décrit dans `TESTS-STRATEGIE.md` C-B.1. `grep conservation` ne trouve que l'archivage fiscal. Il n'y a ni hypothesis, ni rafale aléatoire sur `fedow_core`.

**Le stress test de 2 000 transactions (C-B.3) n'existe pas** (vérifié).

**Concurrence** (vérifié) :
- Un seul modèle existe : `tests/pytest/test_get_or_create_concurrents.py`. Fils séparés, connexions séparées, sans `django_db`, noms uniques, nettoyage (l.1-35).
- Aucun test de double débit, de recharge pendant une fusion, ni de double webhook sur `fedow_core`.

**Tests utiles déjà en place** (nombre de tests par fichier) :
- `test_fedow_core.py` 8, `test_verify_transactions.py` 4, `test_bank_transfer_service.py` 9.
- `test_fedow_solde_depensable.py` 9, `test_caisse_vider_carte_deux_fedow.py` 33.
- `test_c2_legacy_repartition.py` 4 (fonction pure de répartition FED/TLF).
- `test_cascade_sans_monnaie_archivee.py` 3, `test_verrou_moteur_legacy.py` 36.
- `test_bascule_vers_v2.py` 24.

**La bascule en un clic n'est pas une migration** (vérifié). `test_bascule_vers_v2.py` prouve qu'un lieu **retenu** ne bascule pas : sept raisons, dont la raison 2 « LaBoutik V1 » et la raison 5 « monnaie propre » (l.12-25). Il ne prouve rien sur le transfert de soldes. Le futur script devra lever ce verrou pour les lieux migrés.

**Parler au Fedow de dev depuis un test** (vérifié) :
- Uniquement en HTTP, par `FedowAPI`, avec `FedowConfig.get_solo().can_fedow()` vrai sur `lespass`.
- Il faut `override_settings(DEBUG=True)` à cause du certificat auto-signé (`tests/pytest/test_wallet_carte_fedow_integration.py:22-33`).
- La marque `fedow_integration` de la stratégie **n'existe pas**. On utilise `integration` (`pytest.ini`).
- Aucun test ne lit directement la base SQLite de Fedow.
- **Payloads réels enregistrés : inexistants** (aucun JSON de réponse Fedow dans `tests/`).
- Ces tests ne s'annulent pas : ils remuent l'argent du Fedow de dev (`tests/README.md` §« Ce qui parle aux services RÉELS »).

**E2E de fédération** (vérifié). La spec 14 annonce « rien n'est codé », mais les fichiers existent : `tests/e2e/test_federation_asset_fedow_core.py` et `tests/e2e/test_federation_asset_legacy_inter_lieux.py`. Le suivi les marque prouvés, mutations jouées (`CHANTIER-15-10-14-SUIVI.md` §3, sessions 14-1 et 14-2).

**Pièges à relire** (`tests/PIEGES.md`) :
- 12.9 « Deux moteurs de monnaie qui ne se voient pas » (l.3425) : même portefeuille, monnaies différentes. Utiliser `use_cache=False`.
- Piège 74 (l.1667).
- Schémas de test clonés (l.3941).
- Schéma de connexion périmé (l.3985).
- Rapatriement des cartes (l.4009) : un tag hexadécimal inconnu déclenche un vrai appel réseau.
- Pièges du suivi 05 §8 : une mutation qui retire `django_db` écrit pour de vrai ; ne jamais lancer deux pytest en même temps.

## 3. Copie de production et répétition (vérifié, sauf mention)

**La procédure 05-R** (`COMPTABILITE/CHANTIER-05-R-copie-prod.md` §3-§5) :
- Pile à part, réseau `internal: true`, sans Celery, clé Fernet neuve.
- Neutralisation SQL avant tout `manage.py`.
- Mailpit en capteur, dont le total est surveillé.
- Code monté en lecture seule.
- `copie_prod.sh demarrer|charger|compter_avant|neutraliser|migrer|compter|detruire`.
- Tableau « ceinture ET bretelles » : 2 à 5 protections par sortie possible (§4).
- **`db-prod/copie_prod.sh`, `docker-compose.copie-prod.yml` et `neutraliser_copie_prod.sql` ne sont plus sur disque** (vérifié par `find`). Il faut les recréer.

**La pile de répétition plus récente** : `scripts/montee_postgres_17/` (`preparer_repetition.sh`, `repetition.yml` en réseau interne, `montee.sh`).

**L'empreinte `scripts/montee_postgres_17/empreinte.sql`** :
- Une ligne par table : nombre de lignes et md5 du contenu, indépendant de l'ordre. Une ligne par séquence, une par schéma.
- Comparaison par `diff` avant et après (`montee.sh:551-624`). Aucune donnée personnelle.
- Directement réutilisable pour prouver « rien d'autre n'a bougé ».
- Supposé : `db-prod/pg17/empreinte-mutation.txt` laisse penser que l'empreinte a été éprouvée par mutation. Ce n'est documenté nulle part.

**Contrôles SQL de la nuit** (`scripts/nuit_de_bascule/controle_avant.sql`, `controle_apres_migration.sql`, `controle_apres_reprise.sql`) : `default_transaction_read_only = on`, nombres seulement, « STOP si ≠ 0 ».

**Le modèle de la commande de reprise** (`CHANTIER-05-R-reprise-ventes.md` §9-§10, §13) :
- Passage à blanc par défaut, `--executer` pour écrire.
- Rapport par lieu : totaux selon l'ancien calcul et le nouveau, anomalies par type, sans donnée personnelle.
- « La commande ne devine rien » : chaque type d'anomalie devient une règle décidée avec le mainteneur, puis testée.
- Une transaction par vente, clé d'idempotence `reprise-`, rejouable.
- Garde-fou : refus si le lieu a déjà vendu hors reprise.
- Aucun appel réseau, aucune tâche Celery.

**Ce qui a été répété puis joué** (`CHANTIER-05-R-nuit-procedure.md`) :
- R1-R15 chronométrés sur la copie.
- En production : comptage avant égal à l'export (76 784 = 76 784) ; « ancien = nouveau hors QR 492 751,78 € » ; chaîne valide ; `verify_clotures` sans anomalie.
- Sauvegarde à froid `database_avant_bascule` : le retour arrière se fait par simple échange de dossiers.
- Un STOP par étape, un tableau « Si une étape plante », un point de non-retour explicite.

**Le garde-fou « script destructif »** (`settings.DEBUG and settings.TEST`, mémoire `feedback_script_destructif_debug_test.md`) vise les purges de dev. **Il ne convient pas à un script qui doit tourner en prod.** Pour celui-ci, le modèle est celui de la reprise : passage à blanc par défaut, refus explicites, idempotence, une transaction par unité.

**Anonymisation des trois bases à la fois** (`seo/scripts_observatoire/anonymiser_dump.py:1-48`) :
- Lespass, Fedow (SQLite) et LaBoutik V1 dans **une même commande** : les faux e-mails restent cohérents entre les trois.
- Les tables d'argent sont gardées. Seules sont vidées les sessions, le journal de l'admin et les jetons d'authentification (l.292-339).
- `comment` et `metadata` des transactions Fedow sont protégés pour garder la chaîne de hash (l.341-348).
- Utile pour une répétition sur des données réalistes. Supposé : les montants et UUID ne sont pas modifiés (non relu en entier).

## 4. Banc de charge (`TECH_DOC/SESSIONS/CHARGE/`, `benchmark/`)

- **Réutilisable** : pile `charge`, ancien Fedow V1 réel sur SQLite (`benchmark/fedow/`), faux Stripe, scénarios Locust (S1 caisse, S5 tireuses), contrôles d'après-mesure. Ces contrôles lancent `verify_integrity` et `verify_transactions` dans un conteneur jetable (`mesurer.py:704-760`). Il y a aussi un historique JSON.
- **Limites** (vérifié) :
  - Le banc est en pause.
  - La variante sans ancien Fedow ne tourne pas : l'ouverture de caisse demande toujours la carte primaire à l'ancien Fedow (`CONSTATS-2026-12-02-distant.md` §7).
  - Les fixtures créent des lieux V2 neufs, pas un lieu **migré**.
  - « Rapprochement des soldes et de l'ancien Fedow » est listé comme reste à faire (`CHARGE/INDEX.md`, chantier 06).
- **Pour une caisse basculée** : il faut ajouter au banc une préparation « lieu legacy avec de l'argent dans l'ancien Fedow du banc », puis la migration, puis la charge. La lecture de `verify_transactions` ne sera utile qu'une fois B1 corrigé.
- **À connaître** : la course sur l'horodatage de l'ancien Fedow (§6, `Fedow/fedow_core/models.py:641`) fait échouer environ 0,05 % des ventes sous charge, sans perte d'argent. Elle compte pour toute vente faite pendant le gel ou la migration.

## 5. La méthode rodée, en règles réutilisables

Sources : `COMPTABILITE/CHANTIER-05-SUIVI.md` §1-§2 et §8, `FEDOW_IMPORT/CHANTIER-15-10-14-SUIVI.md` §1-§3, `CHANTIER-05-briefs/MODELE.md`.

1. **Rôles fixes.** L'orchestrateur (Opus) n'écrit jamais de code. Il écrit les briefs, prouve le rouge, joue les mutations, lit `git diff` et tient le SUIVI. L'ouvrier exécute un seul brief, puis s'arrête. Le relecteur Fable relit chaque fiche (diff, CHANGELOG, sorties) sans corriger. Le mainteneur tranche et commite.
2. **Le SUIVI est la mémoire durable**, mis à jour à chaque étape. « Un message est une impulsion, un fichier est un contrat. »
3. **Le brief commence par la règle git**, puis la règle de lisibilité (`djc`, `GUIDELINES.md`). Il donne un périmètre de fichiers fermé. « Ce que la spec ne dit pas : ne pas inventer, STOP. »
4. **Boucle LIRE, BRIEF, ROUGE, DÉLÉGUER, PROUVER, OBSERVER, CLORE, RELIRE.** Le rouge est relancé par l'orchestrateur lui-même. Un test déjà vert ne prouve rien.
5. **Mutations à la main**, une par assertion structurante.
   - Restauration par Edit inverse ou par `shutil.copy` suivi de `touch`, puis `sha256sum` identique.
   - Compter seulement `FAILED` / `ERROR`, avec `grep -a`.
   - Attendre trois réponses 200 du serveur avant les tests HTTP.
   - Une mutation qui casse un import se prouve sur une copie hors du dossier surveillé.
6. **`git diff --stat` est comparé à la fiche** : un fichier non annoncé arrête la session.
7. **Relecture Opus avant les briefs**, relecture Fable en fin de fiche. Leurs constats deviennent une session « -bis ».
8. **Copie de prod** : jamais de lecture de donnée personnelle (comptages agrégés seulement). Toute écriture sur la copie est lancée par le mainteneur. Chaque commande longue est chronométrée et sa sortie gardée.
9. **Tests** : jamais deux pytest en parallèle. Suite complète seulement avec l'accord du mainteneur. `ulimit` et `tee`. Aucun `pytest.skip` silencieux.

## 6. Contrôle croisé côté ancien Fedow

**Par l'API** (vérifié) :
- `GET /asset/<uuid>/` donne `total_token_value`, `total_in_place` et `total_in_wallet_not_place` (`Fedow/fedow_core/serializers.py:360-378`). Cache de 5 s si `DEBUG` est faux.
- `retrieve_total_by_place` et `total_by_place_with_uuid` (`views.py:150-190`), cache de 30 s.
- **Aucune route ne donne la liste des soldes par portefeuille.**
- `list_by_asset` **exclut `CREATION`** (`views.py:1663`).

**Par une lecture directe de la SQLite** (indépendant du script, vérifié possible) :
- Ouvrir une **copie** en `immutable=1`, comme le fait `Fedow/backup/verifier_sqlite.py`. Elle n'écrit aucun octet.
- Puis lancer les requêtes du DRIFT §10, complétées de `COR`.
- Trois chiffres indépendants par asset local :
  - (a) somme des `token.value` des portefeuilles **qui ne sont pas des lieux** (`wallet.place IS NULL`), portefeuilles éphémères de carte compris ;
  - (b) liste `(wallet_uuid, value)` ;
  - (c) solde reconstruit depuis les transactions, avec les règles de `save()`.

**Équation de conservation d'un asset local dans l'ancien Fedow** (déduite de `save()`, vérifiée à la lecture : `models.py:649-811`) :

  somme des tokens = Σ`CRE` − Σ`RFD` − Σ`BNK` ± Σ`COR`

- `REF`, `SAL`, `QRS` et `FUS` déplacent la valeur sans la créer ni la détruire.
- `RFD` sur une monnaie locale ne crédite pas le lieu (l.762-781).

**La comparaison doit porter sur les portefeuilles de personnes, pas sur tous les tokens** (vérifié) :
- Dans l'ancien Fedow, `REFILL` débite le lieu (l.682-703). En V2, il ne le débite pas (`services.py:843-848`).
- Dans l'ancien Fedow, `REFUND` sur une monnaie locale ne crédite pas le lieu. En V2, il crédite le receveur (`services.py:867-870`).
- Les soldes « lieu » ne veulent donc pas dire la même chose. Contrôle juste : la liste (b) de l'ancien Fedow doit être égale, ligne par ligne, à la liste des tokens `fedow_core` des mêmes portefeuilles. Les portefeuilles de lieu sont traités à part, avec une règle écrite.

**LaBoutik V1 n'est pas une source indépendante pour les soldes** (vérifié) : `Assets.qty` est un miroir effacé et réécrit à chaque scan, « Fedow fait foi » (`LaBoutik/fedow_connect/validators.py:134-170`). Pour les flux, il fait foi : la somme des `ArticleVendu` a servi de référence fiable dans le DRIFT §8.2.

---

## 7. Ce qui manque pour prouver une migration

1. **Corriger B1.**
   - `verify_transactions` doit importer les règles de `services.py`.
   - Code de sortie 1 en cas d'erreur.
   - `--fix-tokens` verrouillé et atomique, ou retiré.
   - Tests REFILL, BANK_TRANSFER et REFUND à zéro divergence, vus rouges sur l'ancien code.
   - Corriger aussi le filtre `--tenant` des monnaies fédérées et le chemin `Federation.tenants`.
2. **Un invariant global par asset** dans `fedow_core` : somme des tokens égale aux émissions moins les destructions selon les règles V2. Plus un contrôle « mouvement sans token ».
3. **Une commande de réconciliation entre les deux bases, en lecture seule.** Elle compare la liste (b) de l'ancien Fedow à `fedow_core` pour chaque asset et chaque portefeuille. Elle rend des nombres et des empreintes md5, jamais de nom. Code 1 si un écart existe.
4. **Un recalcul de dérive préalable dans l'ancien Fedow** (B5) : `token.value` égal au solde reconstruit, `COR` compris, pour chaque asset migré. C'est la condition de départ.
   - Supposé : `reconcile_tokens` a tourné en prod avant sa suppression. Aucune trace écrite ne le prouve.
5. **Le test de conservation de la monnaie** (C-B.1) : une rafale aléatoire d'opérations V2, puis l'invariant. Et le même principe pour la migration : un ancien Fedow fabriqué, migré, puis égalité des listes.
6. **Des tests de propriété du script** :
   - un rejeu ne double rien (clé `Transaction.uuid` ou clé dédiée) ;
   - le passage à blanc n'écrit rien ;
   - un asset fédéré avec un lieu resté legacy est refusé (B3) ;
   - portefeuilles éphémères, cartes perdues, monnaies archivées, soldes nuls et négatifs.
7. **Des tests de concurrence argent** (C-B.2), sur le modèle de `test_get_or_create_concurrents.py` : double débit, vente pendant la migration, double clic sur la bascule.
8. **Le gel de l'écriture côté ancien Fedow** pendant la migration d'un lieu, et sa preuve : nombre et dernier identifiant de transaction de l'asset identiques avant et après.
9. **Une empreinte avant et après** des tables `fedow_core_*` et des tables du lieu (réutiliser `empreinte.sql`), et des tables de l'ancien Fedow non concernées.
10. **Des payloads réels enregistrés** (C-C.1), s'il faut une API.
11. **Un banc pour la caisse basculée** : préparation « lieu legacy plus argent », la migration, puis Locust S1 et les contrôles corrigés.
12. **Le rapprochement des flux pour LaBoutik V1** : ventes LaBoutik V1 contre `SAL` de l'ancien Fedow sur la période (DRIFT §10.4-10.5), avant la bascule de la caisse.
13. **Recréer `copie_prod.sh` et ses fichiers** (absents du disque), en y ajoutant la copie SQLite de Fedow et la base de LaBoutik V1.

## 8. Procédure de vérification à plusieurs couches proposée

1. **Couche 0 — Outils sains.** B1 corrigé et prouvé par mutation. Invariant global par asset. Commande de réconciliation en lecture seule. Tests rouge puis vert, mutations jouées, relecture Fable.
2. **Couche 1 — Avant de toucher.** Ancien Fedow : dérive nulle sur les assets du lieu (DRIFT §10 plus `COR`) et équation de conservation tenue. LaBoutik V1 : flux égaux aux `SAL` de l'ancien Fedow. Contrôle SQL d'avant, en lecture seule : nombres notés, STOP si une valeur sort de l'attendu.
3. **Couche 2 — Gel.** L'ancien Fedow n'écrit plus sur ces assets, la caisse V1 est fermée. On note le nombre et le dernier identifiant de transaction. Empreinte « avant ».
4. **Couche 3 — Passage à blanc du script.** Rapport par asset : nombre de portefeuilles, somme à migrer, anomalies par type, sans donnée personnelle. Aucune anomalie bloquante, sinon STOP et règle décidée avec le mainteneur.
5. **Couche 4 — Écriture.** Une transaction par portefeuille, clé d'idempotence, rejouable, sans réseau ni Celery.
6. **Couche 5 — Contrôles après, indépendants du script.**
   - (a) Liste ancien Fedow (SQLite en `immutable=1`) égale à la liste `fedow_core`, portefeuille par portefeuille.
   - (b) Sommes égales.
   - (c) `verify_transactions` corrigé à 0, invariant global par asset tenu.
   - (d) Empreinte « après » : seules les tables attendues changent.
   - (e) Ancien Fedow : nombre et dernier identifiant inchangés pendant la fenêtre.
   - (f) `verify_integrity` sans anomalie.
7. **Couche 6 — Répétitions.** D'abord sur le dev (fixture « pont »), puis sur la copie anonymisée des trois bases, puis sur une copie de prod en pile isolée, chronométrée, exactement comme la nuit 05-R. Puis le banc de charge sur la caisse basculée.
8. **Couche 7 — Production.** Sauvegarde à froid des bases Lespass **et Fedow**, et retour arrière par échange de dossiers. Une étape à la fois, sorties collées, point de non-retour explicite. Après la réouverture : contrôles de la couche 5 rejoués, première vente de test, surveillance la première heure.

## 9. Supposé ou non vérifié

- `reconcile_tokens` a été appliqué en prod (sa suppression le suggère, aucune trace écrite).
- Le Fedow de prod a le même code que le commit du banc (`CONSTATS-2026-12-02` §6 le dit lui-même).
- L'anonymiseur garde les montants et les UUID intacts : seules les tables vidées ont été relues.
- `empreinte-mutation.txt` est la trace d'une épreuve par mutation de l'empreinte.
- Je n'ai pas lu `11-spec-cc-segment-legacy.md`, `15-spec-verrou-moteur-legacy.md` en entier, ni `02b-audit-findings-detail.md` en entier. Les 10 constats « migration de données » restés « non vérifiés » de l'audit (`02-audit-profond.md:48`) sont à relire avant d'écrire la spec du script.
