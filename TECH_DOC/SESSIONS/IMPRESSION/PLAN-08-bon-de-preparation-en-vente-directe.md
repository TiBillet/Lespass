# Bon de préparation en vente directe — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Une vente directe payée envoie ses bons en cuisine et au bar, avec un numéro de commande que le caissier voit et peut réimprimer.

**Architecture:** Le mécanisme des tables (`EnvoiEnPreparation` + tâche `imprimer_commande`) sert aussi aux paiements directs. Une fonction commune, `lancer_l_envoi_en_preparation`, est appelée en fin de transaction par chaque parcours de paiement. Le bon et son double sur le terminal lisent les mêmes groupes d'articles, rangés par imprimante.

**Tech Stack:** Django multi-tenant, DRF `ViewSet`, HTMX, Celery, ESC/POS, admin Unfold, pytest, Playwright.

**Spec:** `TECH_DOC/SESSIONS/IMPRESSION/CHANTIER-08-bon-de-preparation-en-vente-directe.md`

## Global Constraints

- **Git :** jamais `add`, `commit`, `push`, `merge`, `rebase`, `checkout --`, `restore`, `stash`, `reset --hard`, `clean -f`. Jamais de mention de Claude ou d'IA. À la fin d'une tâche : proposer le message, puis s'arrêter. Le mainteneur commite.
- Charger le skill `djc` avant d'écrire du code, et `unfold` avant de toucher à `Administration/`.
- Commentaires FALC bilingues, au présent. Noms longs. Textes visibles en français dans `_()`. `data-testid` et `aria-*` sur tout élément nouveau.
- Jamais `makemessages`, jamais `ruff format` sur un fichier existant, jamais `www/static/`.
- Le bon part à la **validation** du paiement, jamais au choix du moyen.
- L'appel d'envoi est **dans** la transaction, **en dernier**, après l'encaissement.
- Les impressions partent après le commit, avec `robust=True`.
- Le ticket de caisse, les tickets X et Z et le billet gardent leur contenu.
- Des fichiers de `git status` appartiennent à un autre agent (`locale/`, `seo/`, `controlvanne/`, `TECH_DOC/SKILLS/`, tests de TVA) : ne pas y toucher.

**Lancer un test** (toujours ainsi, un seul pytest à la fois, sortie lisible en cours de route) :

```bash
(ulimit -v 8000000; timeout 600 docker exec lespass_django poetry run pytest <fichier> -q 2>&1 | tee <scratchpad>/tests.txt)
```

Chaque test doit être vu **échouer** avant le code. S'il passe tout de suite, casser le code exprès pour vérifier qu'il échoue, puis remettre le code.

## Review Focus

1. **Broker Celery injoignable pendant un paiement** : la vente est encaissée, l'écran de fin s'affiche (200), rien n'est encaissé deux fois. → Tâche 3.
2. **1ʳᵉ part refusée** (le reste a changé) : ni envoi, ni numéro consommé, ni bon. → Tâche 4.
3. **Panier mélangé**, un article à préparer et un autre non : un seul bon, sans l'autre article, et le double ne le montre pas non plus. → Tâche 3 et tâche 5.
4. **Réimprimer une vente qui n'a aucun envoi** (ancienne vente, uuid inconnu) : un message, pas d'erreur 500. → Tâche 7.
5. **Réimprimer depuis un terminal sans imprimante** : les bons repartent en cuisine, sans double et sans erreur. → Tâche 7.

## Fichiers

| Fichier | Rôle dans ce chantier |
|---|---|
| `laboutik/models.py`, `laboutik/migrations/0015_…` | le lien envoi → vente, la case du point de vente |
| `laboutik/services_table.py` | grouper les articles d'un envoi par imprimante, résumer un envoi |
| `laboutik/printing/formatters.py` | contenu du bon et du double |
| `laboutik/printing/escpos_builder.py`, `sunmi_inner.py` | la ligne « Vente n° » de l'en-tête |
| `laboutik/printing/tasks.py` | `imprimer_commande` utilise les groupes et le numéro de vente |
| `laboutik/views.py` | fonction commune, appelants, écran de fin, réimpression |
| `laboutik/affichage_des_ventes.py` + gabarits `partial/` | numéro de commande dans les listes et le détail |
| `Administration/admin_tenant.py`, `Administration/admin/laboutik.py` | colonne « Commande », case du point de vente |
| `tests/pytest/test_impression_vente_directe.py` (neuf) | tous les tests serveur de ce chantier |
| `tests/e2e/test_caisse_bon_de_preparation.py` (neuf) | le parcours dans le navigateur |

---

### Task 1 : Le modèle et sa migration

**Files:**
- Modify: `laboutik/models.py:869` (`PointDeVente`), `laboutik/models.py:1106` (`EnvoiEnPreparation`)
- Create: `laboutik/migrations/0015_bon_de_preparation_en_vente_directe.py`
- Modify: `laboutik/services_table.py:567`, `laboutik/views.py:19273`
- Modify: `Administration/admin/laboutik.py:372` (fieldset « Options »)
- Test: `tests/pytest/test_impression_vente_directe.py`

**Interfaces:**
- Produces: `EnvoiEnPreparation.vente` (FK `BaseBillet.Vente`, `null=True, blank=True`, `on_delete=CASCADE`, `related_name="envois_en_preparation"`) ; `PointDeVente.imprimer_le_bon_sur_le_terminal: bool` ; `enregistrer_l_envoi_en_preparation(uuid_de_l_envoi, operateur, vente=None) -> EnvoiEnPreparation`.

- [ ] **Step 1 : créer le fichier de test.** Classe `TestBonEnVenteDirecte(FastTenantTestCase)`, schéma `test_bon_vente_directe`, `pytestmark = pytest.mark.impression`. Reprendre le `setUp` et les outils de `tests/pytest/test_impression_scenarios.py:112-330` (imprimantes Mock, `TicketsSortis`, tâches lancées tout de suite). Importer `TicketsSortis` depuis ce fichier ; recopier les outils d'instance dont la classe a besoin. `_vendre_au_comptoir` y devient `_payer(caisse, articles, moyen="espece", **champs)`, qui poste dans `captureOnCommitCallbacks(execute=True)` et rend la réponse.

```python
def test_l_envoi_d_une_table_connait_sa_vente(self):
    self._brancher(self.cuisine, self.plats, self.salle)
    self._commander(self._creer_une_caisse("Caisse A"), [self.burger])
    envoi = EnvoiEnPreparation.objects.get()
    self.assertEqual(envoi.vente, LigneArticle.objects.latest("datetime").vente)
    self.assertFalse(self.comptoir.imprimer_le_bon_sur_le_terminal)
```

- [ ] **Step 2 : lancer.** Attendu : échec, `EnvoiEnPreparation` n'a pas d'attribut `vente`.
- [ ] **Step 3 : écrire les deux champs et la migration** (`makemigrations laboutik -n bon_de_preparation_en_vente_directe`). Libellé de la case : « Imprimer aussi le bon sur le terminal ». Aide : « Quand une commande part en préparation, le terminal qui l'a prise imprime un double avec tous les articles. » Vérifier que la migration ne contient que ces deux `AddField`.
- [ ] **Step 4 : passer la vente** depuis `_ajouter_le_panier_et_envoyer`, et ajouter la case après `accepte_cheque` dans `PointDeVenteAdmin.fieldsets`.
- [ ] **Step 5 : appliquer** avec `docker exec lespass_django poetry run python manage.py migrate_schemas`. Si des schémas `test_*` restent sans la colonne (`column … does not exist`), **demander l'accord du mainteneur** avant de les purger.
- [ ] **Step 6 : lancer** le nouveau fichier, `test_impression_reseau_local.py` et `test_impression_scenarios.py`. Attendu : tout passe.
- [ ] **Step 7 : proposer le message** `feat(laboutik): lier un envoi en préparation à sa vente`, puis s'arrêter.

---

### Task 2 : Le contenu du bon

**Files:**
- Modify: `laboutik/services_table.py` (après `enregistrer_l_envoi_en_preparation`)
- Modify: `laboutik/printing/formatters.py:105-300` et `:445`
- Modify: `laboutik/printing/escpos_builder.py:86`, `laboutik/printing/sunmi_inner.py:84`
- Modify: `laboutik/printing/tasks.py:193`
- Test: `tests/pytest/test_impression_vente_directe.py`, `tests/pytest/test_impression_corrections.py:180`, `tests/pytest/test_ticket_client_imprime.py:1184`

**Interfaces:**
- Produces:
  - `articles_par_imprimante_de_preparation(uuid_de_l_envoi) -> list[dict]` dans `services_table.py`. Un dict par imprimante, dans l'ordre des lignes : `{"printer": Printer, "lignes": [LigneArticle]}`. **Les imprimantes désactivées y sont.** Chaque ligne est lue avec `vente__table`, `point_de_vente`, `pricesold__price`, `pricesold__productsold__event`, `pricesold__productsold__product__categorie_pos` et `…__stock_inventaire`.
  - `articles_du_bon(lignes) -> list[dict]` dans `formatters.py` : `{"name", "qty", "price": 0, "total": 0}`.
  - `formatter_ticket_commande(..., numero_de_vente=None)` : nouveau dernier paramètre.
  - Clé `header["numero_de_vente"]` : « Vente n° 1873 », ou `""`.

- [ ] **Step 1 : écrire les tests.**

```python
def test_le_bon_porte_le_tarif_et_jamais_deux_fois_le_meme_nom(self):
    # « Burger » a le tarif « Normal ». « Frites » a un tarif nommé « Frites ».
    ...
    self.assertIn("1 x Burger Normal", ticket)
    self.assertIn("1 x Frites", ticket)
    self.assertNotIn("Frites Frites", ticket)

def test_une_pesee_garde_son_poids_sur_le_bon(self):
    # articles_du_bon() sur une ligne de 0,350 kg
    self.assertEqual(articles[0]["qty"], "0,350 kg")

def test_le_bon_d_une_table_n_a_pas_de_numero_de_vente(self):
    self.assertNotIn("Vente n°", ticket)
```

  Dans `test_impression_corrections.py`, passer `numero_de_vente=1873` et attendre « Vente n° 1873 » dans les deux traductions. Dans le test de parité, ajouter `ticket["header"]["numero_de_vente"] = "Vente n° 1873"`.

- [ ] **Step 2 : lancer.** Attendu : échec sur le tarif, le poids et la ligne « Vente n° ».
- [ ] **Step 3 : écrire `articles_du_bon`.** Elle réutilise `articles_de_la_vente_pour_l_affichage(lignes, "")` : pesée → `quantite_lisible` (« 0,350 kg »), sinon un entier. Le nom vient d'une petite fonction `nom_du_produit_et_du_tarif(article_affiche) -> str`, sortie de `formatter_ticket_vente` et appelée aux deux endroits : la règle n'existe qu'une fois.
- [ ] **Step 4 : écrire la ligne de l'en-tête** dans les deux traducteurs, juste après `numero`, centrée, sans gras.
- [ ] **Step 5 : brancher `imprimer_commande`** sur `articles_par_imprimante_de_preparation`. La tâche garde ses propres filtres : imprimante active, imprimante déjà servie. Elle garde aussi son abandon « envoi introuvable ». `numero_de_vente` = `vente.numero`, relu à chaque essai.
- [ ] **Step 6 : lancer** les trois fichiers de test, plus `test_impression_scenarios.py` et `test_formatters_fuseau_du_lieu.py`. Attendu : tout passe.
- [ ] **Step 7 : proposer le message** `feat(impression): tarif, poids et numéro de vente sur le bon de préparation`, puis s'arrêter.

---

### Task 3 : Le bon part au paiement direct

**Files:**
- Modify: `laboutik/views.py` : fonction commune après `demandeur_du_ticket` (`:10365`) ; appels après `:12583` (CB, chèque, offert), `:12874` (espèces), `:13992` (carte TiBillet), `:15486` et `:16400` (complément) ; `:19264-19290` (table)
- Test: `tests/pytest/test_impression_vente_directe.py`, `tests/pytest/test_paiement_complementaire.py`

**Interfaces:**
- Consumes: `enregistrer_l_envoi_en_preparation(uuid, operateur, vente)`.
- Produces:
  - `demander_les_tickets_de_l_envoi(request, envoi) -> None` : lance `imprimer_commande.delay(str(envoi.uuid_de_l_envoi), schéma, **demandeur_du_ticket(request))`. Laisse remonter l'erreur d'un broker injoignable. La tâche 5 y ajoute le double.
  - `lancer_l_envoi_en_preparation(request, vente, uuid_de_l_envoi) -> EnvoiEnPreparation | None` : ne fait rien si `l_envoi_demande_une_preparation` est faux ; sinon enregistre l'envoi, puis `on_commit(demander_les_tickets_de_l_envoi, robust=True)`.

- [ ] **Step 1 : écrire les tests.**

```python
def test_chaque_moyen_simple_envoie_un_seul_bon(self):
    # subTest pour "espece", "carte_bancaire", "CH", "gift"
    self.assertEqual(EnvoiEnPreparation.objects.count(), nombre_avant + 1)
    self.assertIn(f"Vente n° {vente.numero}", ticket)
    self.assertIn(f"Commande n° {envoi.numero_du_jour}", ticket)

def test_un_panier_melange_n_envoie_que_ce_qui_se_prepare(self): ...
def test_un_article_sans_imprimante_pour_ce_point_de_vente_n_envoie_rien(self): ...
def test_choisir_un_moyen_n_envoie_rien(self): ...          # POST moyens_paiement
def test_payer_une_table_n_envoie_pas_de_nouveau_bon(self): ...
def test_un_retour_de_consigne_en_especes_n_envoie_rien(self): ...
def test_la_meme_cle_deux_fois_n_envoie_qu_un_bon(self): ...
def test_une_table_puis_une_vente_directe_ont_des_numeros_qui_se_suivent(self): ...
def test_une_pause_n_envoie_rien_et_la_reprise_payee_envoie_un_bon(self): ...

def test_un_broker_injoignable_ne_casse_pas_le_paiement(self):
    with mock.patch.object(imprimer_commande, "delay", side_effect=ConnectionError):
        reponse = self._payer(caisse, [self.burger])
    self.assertEqual(reponse.status_code, 200)
    self.assertEqual(vente.statut, Vente.Statut.REGLEE)
```

  Dans `test_paiement_complementaire.py`, avec une imprimante de préparation : carte suffisante → un envoi ; carte insuffisante → **aucun** envoi avant le complément, puis un seul après les espèces ; même chose avec une 2ᵉ carte.

- [ ] **Step 2 : lancer.** Attendu : échec, aucun envoi créé.
- [ ] **Step 3 : écrire les deux fonctions**, puis les cinq appels, chacun juste après l'encaissement et sous `if vente is not None`. CB et espèces : aussi sous `not consigne_dans_panier`. Identifiant : `uuid_transaction` du paiement.
- [ ] **Step 4 : `_ajouter_le_panier_et_envoyer`** appelle la fonction commune à la place de son bloc. `l_envoi_part_en_preparation` devient `envoi is not None`. Garder le commentaire qui explique `robust=True`, déplacé dans la fonction commune.
- [ ] **Step 5 : lancer** les deux fichiers, plus `test_resto_addition_table.py`, `test_ventes_en_pause.py` et `test_impression_scenarios.py`. Attendu : tout passe.
- [ ] **Step 6 : proposer le message** `feat(laboutik): envoyer le bon de préparation au paiement d'une vente directe`, puis s'arrêter.

---

### Task 4 : L'addition partagée au comptoir

**Files:**
- Modify: `laboutik/views.py:18235` (`_payer_une_part`)
- Test: `tests/pytest/test_addition_partagee.py`

**Interfaces:**
- Consumes: `lancer_l_envoi_en_preparation(request, vente, uuid_de_l_envoi)`.
- Produces: le message de la 1ʳᵉ part porte « Commande n° 42 ».

- [ ] **Step 1 : écrire les tests** à côté de `_premiere_part_au_comptoir` (`:593`).

```python
def test_le_bon_part_a_la_premiere_part_et_pas_aux_suivantes(self): ...
    # 1 envoi après la 1re part, toujours 1 après la dernière
    # le message de la 1re part contient « Commande n° 1 »
def test_le_bon_de_la_premiere_part_n_a_pas_de_numero_de_vente(self): ...
def test_une_premiere_part_refusee_n_envoie_rien(self):
    # reste annoncé faux → PartRefusee
    self.assertEqual(EnvoiEnPreparation.objects.count(), 0)
def test_une_part_sur_une_table_n_envoie_rien_de_nouveau(self): ...
```

- [ ] **Step 2 : lancer.** Attendu : échec, aucun envoi.
- [ ] **Step 3 : écrire.** Garder l'uuid passé à `_ecrire_les_lignes_dans_la_vente` dans `uuid_des_lignes_du_panier` (`None` si l'addition existait déjà). Après l'étape g, appeler la fonction commune si cet uuid existe. Ajouter au message : « Part payée : 10,00 € en espèces. Commande n° 42. »
- [ ] **Step 4 : lancer** le fichier. Attendu : tout passe.
- [ ] **Step 5 : proposer le message** `feat(laboutik): envoyer le bon à la première part d'une addition partagée`, puis s'arrêter.

---

### Task 5 : Le double du terminal

**Files:**
- Modify: `laboutik/printing/formatters.py` (après `formatter_ticket_commande`)
- Modify: `laboutik/views.py` (`demander_les_tickets_de_l_envoi`)
- Test: `tests/pytest/test_impression_vente_directe.py`

**Interfaces:**
- Consumes: `articles_par_imprimante_de_preparation`, `articles_du_bon`, `imprimante_du_terminal(user)`, `imprimer_async(printer_pk, ticket_data, schema_name)`.
- Produces: `formatter_double_du_terminal(envoi, groupes) -> dict`. Même forme que le bon. Titre : « Commande n° 42 » (le numéro sort en gros). `numero` vide. Une ligne `{"name": "CUISINE", "texte_seul": True}` ouvre chaque groupe.

- [ ] **Step 1 : écrire les tests.**

```python
def test_le_double_range_tous_les_articles_par_imprimante(self):
    (double,) = self.tickets.de(self.imprimante_du_comptoir)
    self.assertLess(double.index("CUISINE"), double.index("Burger Normal"))
    self.assertLess(double.index("Burger Normal"), double.index("BAR"))
    self.assertLess(double.index("BAR"), double.index("Bière pression Normal"))
    self.assertNotIn("14.00", double)
def test_le_double_ne_montre_pas_un_article_sans_preparation(self): ...
def test_pas_de_double_si_la_case_est_decochee(self): ...
def test_pas_de_double_si_tout_sort_deja_sur_le_terminal(self): ...
def test_un_envoi_de_table_a_aussi_son_double(self): ...
def test_une_imprimante_desactivee_garde_sa_section_sur_le_double(self): ...
def test_le_double_sort_une_seule_fois_meme_avec_deux_copies(self): ...
def test_pas_de_double_sans_terminal(self): ...   # navigateur d'un admin
```

- [ ] **Step 2 : lancer.** Attendu : échec, aucun ticket sur l'imprimante du comptoir.
- [ ] **Step 3 : écrire.** La case est lue sur le point de vente **des lignes de l'envoi**. Le ticket reçoit `demandeur_du_ticket(request)`, sans `impression_meta` : ce n'est pas un justificatif, il ne compte pas comme duplicata.
- [ ] **Step 4 : lancer** le fichier. Attendu : tout passe.
- [ ] **Step 5 : proposer le message** `feat(impression): imprimer un double du bon sur le terminal`, puis s'arrêter.

---

### Task 6 : L'écran « Paiement réussi »

**Files:**
- Modify: `laboutik/services_table.py`, `laboutik/views.py` (contextes à `:12643`, `:12933`, `:14169`, `:15629`, `:16552`, `:18634`)
- Modify: `laboutik/templates/laboutik/partial/hx_return_payment_success.html`
- Test: `tests/pytest/test_impression_vente_directe.py`, `tests/pytest/test_addition_partagee.py`

**Interfaces:**
- Produces:
  - `resume_de_l_envoi(envoi) -> dict` (`services_table.py`) : `{"numero_du_jour": int, "noms_des_imprimantes": list[str], "noms_des_imprimantes_desactivees": list[str]}`. La 1ʳᵉ liste ne contient que les imprimantes actives.
  - `_commande_de_l_ecran_de_fin(uuid_transaction, vente_du_partage=None) -> dict | None` (`views.py`) : cherche par `uuid_de_l_envoi`, ou par la vente si `vente_du_partage` est donnée. Clé de contexte : `commande_envoyee`.

- [ ] **Step 1 : écrire les tests.**

```python
self.assertContains(reponse, 'data-testid="paiement-succes-commande"')
self.assertContains(reponse, "Commande n° 1")
self.assertContains(reponse, "Envoyée : CUISINE, BAR")
self.assertContains(reponse, "Ticket caisse")
# bar désactivé :
self.assertContains(reponse, "Aucun ticket pour : BAR (imprimante désactivée)")
# sans envoi, et pour le paiement d'une table :
self.assertNotContains(reponse, "paiement-succes-commande")
```

  Dans `test_addition_partagee.py` : dernière part au comptoir → le bloc est là ; dernière part d'une table → il est absent.

- [ ] **Step 2 : lancer.** Attendu : échec, bloc absent.
- [ ] **Step 3 : écrire.** Le bloc se place après « Payé en », avec les classes `.card-confirm-row` existantes. Si toutes les imprimantes sont désactivées, la ligne « Envoyée » n'apparaît pas. `_rendre_le_succes` ne passe `vente_du_partage` que si `addition["table"]` est `None`. Le `data-testid="btn-imprimer-ticket"` ne change pas.
- [ ] **Step 4 : chercher l'ancien libellé** (`rg '"Imprimer"' tests/`) et corriger les tests qui le lisent sur cet écran.
- [ ] **Step 5 : lancer** les deux fichiers et `test_ticket_client_imprime.py`. Attendu : tout passe.
- [ ] **Step 6 : proposer le message** `feat(laboutik): numéro de commande sur l'écran de fin de paiement`, puis s'arrêter.

---

### Task 7 : Les listes et la réimpression

**Files:**
- Modify: `laboutik/views.py:5926` (`liste_ventes`), `:6102` (`detail_vente`), `:6535`, et une action après `imprimer_ticket` (`:17376`)
- Modify: `laboutik/affichage_des_ventes.py:327`, `partial/_ligne_vente.html`, `partial/hx_detail_vente.html:133-162`
- Modify: `Administration/admin_tenant.py:3286`
- Test: `tests/pytest/test_impression_vente_directe.py`, `tests/pytest/test_menu_ventes.py`, `tests/pytest/test_admin_vente.py`

**Interfaces:**
- Consumes: `demander_les_tickets_de_l_envoi(request, envoi)`.
- Produces:
  - `numeros_de_commande_en_clair(vente) -> str` (`affichage_des_ventes.py`) : `""`, « Commande 42 » ou « Commandes 12, 15 ». Lit `vente.envois_en_preparation.all()`, trié en Python par jour puis numéro : un `order_by` perdrait le préchargement.
  - Route `POST /laboutik/paiement/reimprimer_bon/`, nom `laboutik-paiement-reimprimer_bon`, champ `uuid_vente`.

- [ ] **Step 1 : écrire les tests.**

```python
def test_la_liste_et_le_detail_montrent_la_commande(self): ...   # data-testid="vente-commande"
def test_deux_envois_de_table_donnent_deux_numeros(self): ...    # « Commandes 1, 2 »
def test_reimprimer_le_bon_d_une_table_payee_porte_le_numero_de_vente(self): ...
def test_reimprimer_relance_chaque_envoi_et_le_double(self): ...
def test_reimprimer_depuis_un_terminal_sans_imprimante(self): ...  # bons relancés, aucun double
def test_reimprimer_sans_envoi_ou_uuid_inconnu_donne_un_message(self): ...  # 200, aucun ticket
def test_reimprimer_avec_un_broker_injoignable_previent_le_caissier(self): ...
def test_le_bouton_n_existe_que_si_la_vente_a_un_envoi(self): ...  # btn-reimprimer-bon
```

  `test_menu_ventes.py` et `test_admin_vente.py:547` : le nombre de requêtes est le même avec 1 et 5 ventes qui ont chacune un envoi. Admin : la colonne « Commande » est dans la liste et dans la fiche.

- [ ] **Step 2 : lancer.** Attendu : échec, route et textes absents.
- [ ] **Step 3 : écrire l'action.** Modèles : `imprimer_ticket` pour la lecture de la vente, `vente_imprimable_a_la_caisse` et `hx_print_feedback.html` ; `CommandeViewSet.reimprimer` pour le broker. Textes : « Bon relancé », « Cette vente n'a pas de bon de préparation », « Les tickets n'ont pas pu être envoyés aux imprimantes. Réessayez dans un instant. »
- [ ] **Step 4 : écrire l'affichage.** `prefetch_related("envois_en_preparation")` dans `liste_ventes`, `detail_vente` et `VenteAdmin.get_queryset`. Dans la liste de caisse, le texte est en petit sous le bouton du numéro. Admin : méthode `commande_affichee`, « — » si vide, sans recherche ni tri.
- [ ] **Step 5 : lancer** les trois fichiers. Attendu : tout passe.
- [ ] **Step 6 : proposer le message** `feat(laboutik): retrouver une vente par sa commande et réimprimer son bon`, puis s'arrêter.

---

### Task 8 : Parcours dans le navigateur et documentation

**Files:**
- Create: `tests/e2e/test_caisse_bon_de_preparation.py` (marqueur `caisse`)
- Create: `CHANGELOG/<date du jour>-bon-de-preparation-en-vente-directe.md` et ses images
- Modify: `TECH_DOC/SESSIONS/IMPRESSION/INDEX.md`

- [ ] **Step 1 : écrire l'E2E.** Données et `_ouvrir_la_caisse` sur le modèle de `tests/e2e/test_caisse_ventes_en_pause.py` : un article neuf, sa catégorie, une imprimante Mock branchée sur « Bar », retirés à la fin. Parcours : payer en espèces, lire le numéro dans `paiement-succes-commande`, le retrouver dans `vente-commande` de la liste, ouvrir le détail, toucher `btn-reimprimer-bon`, lire le message.
- [ ] **Step 2 : relancer le serveur et Celery**, qui gardent l'ancien code : `rsp` dans le pane du serveur (l'identifier avant), puis `supervisorctl … restart celery`.
- [ ] **Step 3 : lancer** `make e2e ARGS="tests/e2e/test_caisse_bon_de_preparation.py"`, puis `make test impression`. Attendu : tout passe. Ne pas lancer la suite complète sans l'accord du mainteneur.
- [ ] **Step 4 : vérifier à l'œil** dans Chrome, sur `https://lespass.tibillet.localhost/` : écran de fin, liste, détail, fiche du point de vente, en largeur de tablette et de petit terminal. Garder deux captures floutées pour le CHANGELOG.
- [ ] **Step 5 : écrire le CHANGELOG** (migration `laboutik.0015`, à appliquer **avant** de redémarrer) et préparer les textes des pages `prendre-des-commandes` et `imprimer-un-ticket`. **Demander l'accord** avant de publier la doc.
- [ ] **Step 6 : rendre compte** : nouvelles chaînes à traduire, ce qui reste à essayer sur une vraie imprimante, message `docs: bon de préparation en vente directe`. S'arrêter.
