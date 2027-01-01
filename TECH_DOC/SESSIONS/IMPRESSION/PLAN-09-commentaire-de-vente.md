# Le commentaire d'une vente — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Le caissier écrit un commentaire (prénom, bipper, consigne) dans le panier ; il sort sur le bon et reste sur la vente.

**Architecture:** La valeur vit dans un champ caché de `#addition-form` et part avec chaque POST du panier. Le serveur la lit à un seul endroit, l'écrit sur la vente à son ouverture, et sur l'envoi en préparation. Une table ajoute une ligne par envoi.

**Tech Stack:** Django multi-tenant, HTMX, JavaScript de la caisse (`addition.js`), django-cotton, pytest, Playwright.

**Spec:** `TECH_DOC/SESSIONS/IMPRESSION/CHANTIER-09-commentaire-de-vente.md`

**Dépend de :** `PLAN-08-bon-de-preparation-en-vente-directe.md`, entièrement terminé.

## Global Constraints

- Les contraintes du plan 08 s'appliquent toutes : git réservé au mainteneur, skills `djc` et `unfold`, FALC, commande de test, test vu échouer, pas de `makemessages`.
- Le mot est « **Commentaire** » partout, dans le code comme à l'écran. Jamais « note » ni « repère ».
- Un seul champ, facultatif, **60 caractères**. Un texte trop long est coupé, jamais refusé.
- Le bouton est **toujours** affiché : tables comprises, avec ou sans imprimante.
- Ouvrir, modifier ou effacer le commentaire ne fait **aucune requête**.
- C'est une donnée personnelle : absente du ticket de caisse, des exports, des journaux, de l'empreinte et de l'archive.

## Review Focus

1. **Touche Entrée dans le champ** : elle valide le commentaire, elle ne lance pas le paiement. → Tâche 4.
2. **Apostrophes, guillemets et chevrons** (`L'oncle "Bob" <3`) : gardés tels quels à l'écran, dans le champ et sur le bon, sans casser la page. → Tâche 4.
3. **Bouton « Vider » du panier** : il vide aussi le commentaire. Sinon le client suivant hérite du bipper. → Tâche 4.
4. **Envoi de table sans commentaire après un envoi avec** : le 2ᵉ bon n'en porte pas, et la vente ne gagne pas de ligne vide. → Tâche 2.
5. **Double appui sur « Ajouter et envoyer »** : le commentaire n'est ajouté qu'une fois à la vente. → Tâche 2.

## Fichiers

| Fichier | Rôle dans ce chantier |
|---|---|
| `BaseBillet/models_vente.py`, migration `BaseBillet.0268` | `Vente.commentaire` |
| `laboutik/models.py`, migration `laboutik.0016` | `EnvoiEnPreparation.commentaire` |
| `BaseBillet/services_vente.py` | `ouvrir_vente(commentaire=…)` |
| `laboutik/services_table.py`, `services_addition_partagee.py`, `services_ventes_en_pause.py` | écrire, ajouter, rendre le commentaire |
| `laboutik/views.py` | le lire une fois, le passer partout |
| `laboutik/printing/` | la ligne du bon et du double |
| `cotton/bouton_commentaire.html` (neuf), `partial/_fenetre_commentaire.html` (neuf), `static/js/commentaire.js` (neuf), `static/css/commentaire.css` (neuf) | la saisie |
| `tests/pytest/test_commentaire_de_vente.py` (neuf) | tests serveur |
| `tests/e2e/test_caisse_commentaire.py` (neuf) | tests du navigateur |

---

### Task 1 : Les champs et la vente directe

**Files:**
- Modify: `BaseBillet/models_vente.py:220`, `laboutik/models.py:1106`, `BaseBillet/services_vente.py:326`
- Create: `BaseBillet/migrations/0268_vente_commentaire.py`, `laboutik/migrations/0016_envoienpreparation_commentaire.py`
- Modify: `laboutik/views.py` : `:11352`, `:13043`, `:13772`, `:14465`, `:15265`, `:16121`, `:18312`, et `lancer_l_envoi_en_preparation`
- Modify: `laboutik/services_addition_partagee.py:234`, `laboutik/services_table.py:567`
- Test: `tests/pytest/test_commentaire_de_vente.py`, `tests/pytest/test_paiement_complementaire.py`

**Interfaces:**
- Produces:
  - `LONGUEUR_MAXIMALE_DU_COMMENTAIRE = 60` dans `laboutik/models.py`.
  - `Vente.commentaire` : `TextField(blank=True, default="")`. `EnvoiEnPreparation.commentaire` : `CharField(max_length=60, blank=True, default="")`.
  - `lire_le_commentaire_du_panier(donnees_post) -> str` dans `views.py` : `.strip()[:60]`, `""` si absent. Seule lecture du POST.
  - `ouvrir_vente(..., commentaire="")`, `ouvrir_l_addition_du_panier(point_de_vente, operateur, commentaire="")`, `enregistrer_l_envoi_en_preparation(uuid_de_l_envoi, operateur, vente=None, commentaire="")`.

- [ ] **Step 1 : écrire les tests.** Même base que `test_impression_vente_directe.py` (plan 08), schéma `test_commentaire`.

```python
def test_le_commentaire_est_sur_la_vente_et_sur_l_envoi(self):
    # subTest pour "espece", "carte_bancaire", "CH", "gift"
    self.assertEqual(vente.commentaire, "bipper 7")
    self.assertEqual(envoi.commentaire, "bipper 7")
def test_sans_article_a_preparer_le_commentaire_reste_sur_la_vente(self): ...  # aucun envoi
def test_un_commentaire_trop_long_est_coupe_et_le_paiement_passe(self):
    self.assertEqual(vente.commentaire, "x" * 60)
def test_la_premiere_part_au_comptoir_pose_le_commentaire_une_fois(self): ...
def test_le_commentaire_ne_change_pas_l_empreinte(self):
    empreinte = calculer_hmac_vente(vente, cle)      # laboutik/integrity.py:174
    Vente.objects.filter(pk=vente.pk).update(commentaire="autre")
    self.assertEqual(calculer_hmac_vente(vente_relue, cle), empreinte)
```

  Dans `test_paiement_complementaire.py` : carte TiBillet, complément en espèces et 2ᵉ carte gardent le commentaire. Ajouter aussi la recharge cadeau seule et le retour de consigne par carte.

- [ ] **Step 2 : lancer.** Attendu : échec, champ `commentaire` inconnu.
- [ ] **Step 3 : écrire les champs et les migrations.** Commentaire du modèle sur le modèle de `raison` : hors empreinte, hors archive, effaçable. Vérifier que `Vente.commentaire` n'entre dans aucune liste de champs de l'archive ou des exports (`rg '"raison"'`).
- [ ] **Step 4 : passer le commentaire** aux sept ouvertures de vente ci-dessus. `lancer_l_envoi_en_preparation` le lit du POST pour l'envoi. Ne pas toucher aux ventes `CORRECTION` et vidage de carte.
- [ ] **Step 5 : appliquer les migrations**, comme dans la tâche 1 du plan 08, puis lancer les deux fichiers et `test_addition_partagee.py`. Attendu : tout passe.
- [ ] **Step 6 : proposer le message** `feat(laboutik): garder un commentaire sur la vente et son envoi`, puis s'arrêter.

---

### Task 2 : Les tables

**Files:**
- Modify: `laboutik/services_table.py:321` et `:706`
- Modify: `laboutik/views.py:11401`, `:13763`, `:15256`, `:16112`, `:18305`, `:19245`
- Test: `tests/pytest/test_commentaire_de_vente.py`

**Interfaces:**
- Consumes: `lire_le_commentaire_du_panier`.
- Produces:
  - `ajouter_un_commentaire(vente, commentaire) -> bool` (`services_table.py`) : ajoute une ligne en mémoire, sans `save`. Rend `False` et ne change rien si le texte est vide.
  - Paramètre `commentaire=""` en dernier sur `ouvrir_l_addition_de_la_table` et `reprendre_la_vente_de_l_addition`.

- [ ] **Step 1 : écrire les tests.**

```python
def test_deux_envois_de_table_gardent_chacun_leur_commentaire(self):
    self.assertEqual(vente.commentaire, "sans oignons\nbien cuit")
    self.assertEqual([envoi_1.commentaire, envoi_2.commentaire], ["sans oignons", "bien cuit"])
def test_un_envoi_sans_commentaire_n_ajoute_pas_de_ligne_vide(self): ...
def test_le_double_appui_n_ajoute_le_commentaire_qu_une_fois(self): ...   # même cle_idempotence_envoi
def test_payer_la_table_ajoute_le_commentaire_du_panier(self): ...
def test_une_table_partagee_en_trois_parts_garde_un_seul_commentaire(self): ...
    # le champ est posté aux trois parts
```

- [ ] **Step 2 : lancer.** Attendu : échec.
- [ ] **Step 3 : écrire.** À l'envoi : relire la vente sous le verrou de la table, qui existe déjà, puis `save(update_fields=["commentaire"])`. Au paiement : ajouter `"commentaire"` à `champs_modifies`. Au partage d'une table : ajouter seulement si `montants["deja_paye_centimes"] == 0`, après le contrôle du reste.
- [ ] **Step 4 : vider le panier après la 1ʳᵉ part d'une table.** Aujourd'hui, `vider_le_panier` n'est vrai qu'au comptoir. Le commentaire resterait dans le panier et partirait avec le prochain envoi de la table. Le rendre vrai aussi à la 1ʳᵉ part d'une table : son panier est vide, puisque le partage est refusé avec un panier en cours.
- [ ] **Step 5 : lancer** le fichier, `test_resto_addition_table.py` et `test_addition_partagee.py`. Attendu : tout passe.
- [ ] **Step 6 : proposer le message** `feat(laboutik): un commentaire par envoi de table`, puis s'arrêter.

---

### Task 3 : Le bon, l'écran de fin et le détail

**Files:**
- Modify: `laboutik/printing/formatters.py`, `escpos_builder.py:86`, `sunmi_inner.py:84`, `tasks.py:193`
- Modify: `laboutik/views.py` (contextes de l'écran de fin), `hx_return_payment_success.html`, `hx_detail_vente.html:26`
- Modify: `Administration/admin_tenant.py:3286` (`get_fieldsets`, `readonly_fields`)
- Test: `tests/pytest/test_commentaire_de_vente.py`, `test_impression_corrections.py`, `test_ticket_client_imprime.py:1184`, `test_admin_vente.py`

**Interfaces:**
- Produces: `header["commentaire"]` (« Commentaire : bipper 7 », ou `""`), écrit en gras et double hauteur (Sunmi : `size` 2), sous le numéro de commande ; `formatter_ticket_commande(..., commentaire="")` ; clé de contexte `commentaire_de_la_vente`.

- [ ] **Step 1 : écrire les tests.**

```python
def test_le_bon_et_le_double_portent_le_commentaire_de_leur_envoi(self): ...
def test_reimprimer_garde_le_commentaire_de_chaque_envoi(self): ...
def test_sans_commentaire_le_bon_n_a_pas_la_ligne(self): ...
def test_l_ecran_de_fin_affiche_toujours_le_commentaire(self):
    self.assertContains(reponse, 'data-testid="paiement-succes-commentaire"')
    self.assertContains(reponse, "bipper 7")      # puis « aucun » sans commentaire
def test_le_ticket_de_caisse_ne_porte_pas_le_commentaire(self): ...
def test_le_detail_garde_les_retours_a_la_ligne(self): ...     # <br> avec |linebreaksbr
```

  Ajouter la clé aux deux tests qui comparent ESC/POS et Sunmi. Admin : « Commentaire » dans la fiche, seulement s'il n'est pas vide, comme `raison`.

- [ ] **Step 2 : lancer.** Attendu : échec.
- [ ] **Step 3 : écrire.** L'écran de fin lit `Vente.commentaire` **en base**, par `uuid_vente`, pour tous ses rendus : `:12643`, `:12933`, `:13107`, `:14169`, `:14516`, `:15629`, `:16552`, `:18671`. Panier vide, donc aucune vente : « aucun ».
- [ ] **Step 4 : lancer** les quatre fichiers et `make test impression`. Attendu : tout passe.
- [ ] **Step 5 : proposer le message** `feat(impression): commentaire sur le bon, l'écran de fin et le détail`, puis s'arrêter.

---

### Task 4 : La saisie dans la caisse

**Files:**
- Create: `laboutik/templates/cotton/bouton_commentaire.html`, `laboutik/templates/laboutik/partial/_fenetre_commentaire.html`, `laboutik/static/js/commentaire.js`, `laboutik/static/css/commentaire.css`
- Modify: `cotton/addition.html:119-166`, `cotton/addition_footer.html`, `partial/hx_display_type_payment.html`, `partial/hx_partage_addition.html:74`, `base.html:15` (feuille de style), `views/common_user_interface.html` (script et fenêtre)
- Modify: `laboutik/static/js/addition.js:712` (`additionReset`)
- Modify: `laboutik/views.py:8616` et `:11883` (contexte `commentaire`)
- Test: `tests/e2e/test_caisse_commentaire.py`, `tests/pytest/test_commentaire_de_vente.py`

**Interfaces:**
- Consumes: le serveur lit le champ POST `commentaire`.
- Produces:
  - champ caché `#addition-commentaire`, `name="commentaire"`, dans `#addition-form` ;
  - `commentaireEcrire(texte)` dans `commentaire.js` : écrit le champ, puis met à jour **tous** les boutons `[data-commentaire-affiche]` ; utilisée par la fenêtre, `additionReset()` et la tâche 5 ;
  - `data-testid` : `bouton-commentaire-panier`, `bouton-commentaire-paiement`, `commentaire-champ`, `commentaire-valider`, `commentaire-effacer`.

- [ ] **Step 1 : écrire le test serveur.** Les deux vues qui rendent le choix du paiement (`moyens_paiement` et l'écran « client identifié ») affichent le commentaire reçu, et « aucun » sans commentaire. Le bouton existe sur un point de vente sans imprimante, et sur une table.
- [ ] **Step 2 : écrire les E2E** (marqueur `caisse`), sur le modèle de `test_caisse_ventes_en_pause.py`.

```python
def test_saisir_changer_payer_puis_le_client_suivant_n_herite_de_rien(...): ...
def test_vider_le_panier_vide_le_commentaire(...): ...
def test_entree_valide_le_commentaire_sans_payer(...): ...
    # la fenêtre se ferme, #messages reste vide, aucune requête POST
def test_les_caracteres_speciaux_restent_intacts(...): ...      # L'oncle "Bob" <3
def test_un_paiement_refuse_garde_le_commentaire(...): ...      # espèces insuffisantes
def test_identifier_le_client_garde_le_commentaire(...): ...
def test_la_premiere_part_au_comptoir_porte_le_commentaire(...): ...  # lu sur l'envoi, en base
```

- [ ] **Step 3 : lancer.** Attendu : échec, bouton introuvable.
- [ ] **Step 4 : écrire.** La fenêtre est **hors** de `#addition-form`, une seule fois dans la page, et reprend les classes `.card-modal`. Elle doit passer au-dessus de l'écran de paiement, qui est aussi une `.card-modal`. Le texte s'écrit avec `textContent` et `value`, jamais `innerHTML`. `maxlength="60"`. Le champ reçoit le focus à l'ouverture ; Échap ferme sans rien changer.
- [ ] **Step 5 : `hx_partage_addition.html`.** `hx-include` contient toujours `#addition-form input[name='commentaire']`, et garde les `repid-` sous sa condition actuelle.
- [ ] **Step 6 : vider.** `additionReset()` appelle `commentaireEcrire('')`.
- [ ] **Step 7 : lancer** les deux fichiers, puis `test_caisse_ventes_en_pause.py` et `test_caisse_vraie_interface.py` (E2E). Attendu : tout passe.
- [ ] **Step 8 : vérifier à l'œil** dans Chrome, en largeur de tablette et de petit terminal : le bouton ne pousse pas VALIDER hors de l'écran.
- [ ] **Step 9 : proposer le message** `feat(laboutik): saisir un commentaire dans le panier et au choix du paiement`, puis s'arrêter.

---

### Task 5 : La mise en pause

**Files:**
- Modify: `laboutik/services_ventes_en_pause.py:85`, `:116` et `:241`, `laboutik/views.py:4328-4357` et `:18845`
- Modify: `partial/_ventes_en_pause.html`, `partial/_reprendre_la_vente.html`, `static/js/addition.js` (`additionReprendreLaVente`)
- Test: `tests/pytest/test_ventes_en_pause.py`, `tests/e2e/test_caisse_commentaire.py`

**Interfaces:**
- Consumes: `commentaireEcrire(texte)`, `lire_le_commentaire_du_panier`.
- Produces: `ouvrir_la_vente_en_pause(point_de_vente, operateur, commentaire="")` ; clé `commentaire` dans chaque dict de `ventes_en_pause()` ; `reprendre_la_vente_en_pause(...) -> (lignes, noms_ecartes, commentaire) | None`.

- [ ] **Step 1 : écrire les tests.** pytest : le commentaire est sur la vente en pause, dans l'encadré, puis dans `data-commentaire`. E2E : saisir « Sophie », mettre en pause (le panier oublie le commentaire), lire « Sophie » dans l'encadré, reprendre, lire « Sophie » dans le panier, payer, lire « Sophie » sur l'écran de fin.
- [ ] **Step 2 : lancer.** Attendu : échec.
- [ ] **Step 3 : écrire.** Corriger les appels existants qui lisent deux valeurs : `views.py:4346` et `test_ventes_en_pause.py:564-567`.
- [ ] **Step 4 : lancer** les deux fichiers. Attendu : tout passe.
- [ ] **Step 5 : proposer le message** `feat(laboutik): garder le commentaire d'une vente en pause`, puis s'arrêter.

---

### Task 6 : CHANGELOG et documentation

**Files:**
- Create: `CHANGELOG/<date du jour>-commentaire-de-vente.md` et ses images
- Modify: `TECH_DOC/SESSIONS/IMPRESSION/INDEX.md`

- [ ] **Step 1 : lancer** `make test impression`, puis les fichiers pytest et E2E de ce plan, un par un. Attendu : tout passe. Proposer la suite complète au mainteneur, sans la lancer.
- [ ] **Step 2 : deux captures** : le panier avec son commentaire, l'écran de fin. Prénom fictif.
- [ ] **Step 3 : écrire le CHANGELOG** (migrations `BaseBillet.0268` et `laboutik.0016`, à appliquer **avant** de redémarrer) et préparer le texte de la page `prendre-des-commandes`. **Demander l'accord** avant de publier.
- [ ] **Step 4 : rendre compte** : nouvelles chaînes à traduire, `collectstatic` à lancer en production pour les deux fichiers statiques neufs, essais matériels restants. Message : `docs: commentaire d'une vente`. S'arrêter.
