# L'identifiant NFC ne s'affiche plus nulle part / The NFC id is no longer shown anywhere

**Date :** 2026-11-30
**Migration :** Non

## Resume / Summary
**Quoi / What :** L'identifiant NFC (tag) d'une carte ne s'affiche plus à l'écran, dans l'admin, dans les messages ni dans les logs. Le numéro imprimé le remplace. Seul un superuser voit l'identifiant NFC et le QR code, sur la fiche d'une carte.
/ The card's NFC id (tag) is no longer shown on screens, in the admin, in messages or in logs. The printed number replaces it. Only a superuser sees the NFC id and the QR code, on a card's page.

**Pourquoi / Why :** L'identifiant NFC est secret : qui le connaît peut copier la puce et payer avec la carte d'un autre. L'adresse du QR code permet de lier une carte anonyme à son compte.
/ The NFC id is secret (chip cloning). The QR code address allows claiming an anonymous card.

Ce qui reste volontairement / What is kept on purpose :
- La recherche par identifiant NFC, dans les admins : elle demande de déjà le connaître.
- Le tag dans les metadata (Stripe pour la borne, Fedow pour le paiement NFC) : Fedow en a besoin. Le numéro imprimé y est ajouté.
- Les logs qui écrivaient déjà `carte_courte(tag)` (4 premiers caractères) : convention du projet, inchangée.
- Le tag dans les URL GET de la caisse : chantier à part, voir `TECH_DOC/SESSIONS/TODO/CAISSE-mode-gerant-et-tag-nfc-en-post.md` (partie B, inventaire du 2026-11-30).

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `QrcodeCashless/admin.py` | Colonne `tag_id` retirée de la liste ; fiche : `tag_id` et QR code pour un superuser seulement |
| `controlvanne/admin.py` | Cartes de maintenance : colonne « Card (tag_id) » retirée, le numéro imprimé reste |
| `Administration/admin/laboutik.py` | Cartes primaires : messages d'erreur avec le numéro imprimé ; logs avec `carte_courte(numéro)` |
| `laboutik/views.py` | Écrans caisse (carte anonyme, succès, retour carte, fonds insuffisants, complément) : numéro imprimé ; nom des nouveaux wallets « Wallet carte <numéro> » |
| `laboutik/templates/laboutik/partial/_succes_carte.html`, `hx_vider_carte_confirm.html`, `hx_card_feedback.html`, `hx_complement_paiement.html`, `hx_funds_insufficient.html` | Numéro imprimé au lieu du tag (ou de ses 4 derniers caractères) |
| `kiosk/views.py`, `kiosk/validators.py` | « Carte inconnue. » sans le tag (écran public) |
| `kiosk/models.py` | Metadata Stripe : ajout de `numero_imprime` |
| `BaseBillet/views.py` | Paiement NFC : `numero_imprime` ajouté à `metadata['nfc']` |
| `controlvanne/billing.py`, `fedow_core/services.py` | Logs : `carte_courte(numéro)` au lieu du tag entier |
| `fedow_core/exceptions.py` | `NoEligibleTokens(numero_imprime_de_la_carte=...)` : le message porte le numéro |
| `tests/pytest/test_carte_cashless_admin.py`, `tests/pytest/test_card_refund_service.py`, `tests/pytest/test_popups_paiement_v2.py`, `tests/pytest/test_retour_carte_recharge.py` | Tests ajoutés / adaptés : le numéro imprimé est affiché, plus les 4 derniers caractères du tag |

**i18n :** 5 chaînes changent ou apparaissent (`Carte inconnue.`, messages des cartes primaires avec `%(numero)s`, `Aucun solde remboursable sur la carte {numero}.`). Le workflow i18n est à lancer.

**Données existantes :** les wallets déjà créés par la caisse s'appellent encore « Wallet carte <tag> » (7 en dev). Renommage noté dans le TODO ci-dessus.

---

## Comment tester (a la main) / Manual test

### Test 1 — admin des cartes
1. En admin du lieu, ouvrir `/admin/QrcodeCashless/cartecashless/` : pas de colonne « Identifiant NFC ».
2. Ouvrir une fiche, ex. `/admin/QrcodeCashless/cartecashless/896/change/` : ni « Identifiant NFC », ni QR code.
3. Même page en superuser : « Identifiant NFC » et « QR code » (dessin + adresse `…/qr/<uuid>`). Scanner le QR code au téléphone : il ouvre la page de scan de la carte.

### Test 2 — admin tireuse
1. Ouvrir l'admin des cartes de maintenance des tireuses : colonnes « carte », produit, notes. Pas de colonne tag.

### Test 3 — caisse
1. Carte anonyme, panier, VALIDER : le récapitulatif affiche « Carte anonyme » et le numéro imprimé.
2. Paiement NFC réussi : « Carte <numéro imprimé> ».
3. Check carte : « carte <numéro imprimé> ». Carte inconnue : message d'erreur seul.
4. Solde insuffisant : « carte <numéro imprimé> ».
5. Paiement en complément : « Payé par la carte <numéro imprimé> », et le détail par monnaie avec le numéro.
6. Vider une carte : l'aperçu affiche « Carte <numéro imprimé> ».

### Test 4 — borne
1. Poser une carte inconnue : « Carte inconnue. », sans le tag.

Attention en dev : les cartes de démo (`demo_data_v2`) ont un numéro imprimé égal au tag_id. Pour voir la différence, utiliser une carte où les deux diffèrent. Ce n'est pas le cas en production.

### Tests auto
```
docker exec lespass_django poetry run pytest -q tests/pytest/test_carte_cashless_admin.py tests/pytest/test_card_refund_service.py tests/pytest/test_carte_primaire_ancien_fedow.py tests/pytest/test_controlvanne_admin_carte_maintenance.py tests/pytest/test_paiement_complementaire.py tests/pytest/test_kiosk_ecrans.py
```
