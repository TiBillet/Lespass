# Tag de carte et email hors des URL / Card tag and email out of URLs

**Date :** 2026-12-13
**Migration :** Non

## Resume / Summary
**Quoi / What :** deux requêtes GET qui portaient une donnée personnelle passent en POST.
- Caisse, paiement complémentaire, bouton « 2ᵉ CARTE » (`lire_nfc_complement`) : le tag de la
  1re carte, le détail de son débit et le total partaient dans l'URL. Le bouton poste
  maintenant les champs cachés de `#complement-form` (`hx-include`).
- Assistant de proposition d'événement, détection d'instance (`check-instance`) : l'email saisi
  partait dans l'URL. Le champ poste maintenant son seul email (`hx-post` + `hx-params`).
Les deux vues refusent le GET (405).

/ Two GET requests carrying personal data are now POST: the 2nd card button of the
complementary payment, and the instance check of the event proposal wizard. Both views
refuse GET (405).

**Pourquoi / Why :** une URL finit dans les journaux d'accès du serveur et du proxy.
/ A URL ends up in the server and proxy access logs.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/views.py` | `lire_nfc_complement` en POST |
| `laboutik/templates/laboutik/partial/hx_complement_paiement.html` | Bouton « 2ᵉ CARTE » : `hx-post` + `hx-include` |
| `BaseBillet/views.py` | `EventWizard.check_instance` en POST |
| `BaseBillet/templates/fonctionnel/event_wizard/_form_lieu.html` | Champ email : `hx-post` + `hx-params="email_proposeur"` |
| `tests/pytest/test_paiement_complementaire.py` | 405 en GET, données de la carte 1 reçues en POST |
| `tests/pytest/test_popups_paiement_v2.py` | Le bouton poste, sans tag dans l'URL |
| `tests/pytest/test_tiers_lieux.py` | `check-instance` en POST, 405 en GET |

---

## Comment tester (a la main) / Manual test
### Test 1 — 2ᵉ carte
1. Caisse : vendre un article plus cher que le solde d'une carte, payer en NFC.
2. Sur l'écran du complément, toucher « 2ᵉ CARTE ».
3. Onglet réseau : `lire_nfc_complement/` est un POST, sans paramètre dans l'URL.
4. Poser la 2ᵉ carte : le paiement se termine.

### Test 2 — assistant d'événement
1. Activer l'agenda participatif et la proposition anonyme (admin > Fédération).
2. En navigation privée, ouvrir `/event/wizard/place/?modifier=1`.
3. Saisir l'email d'un admin d'instance, sortir du champ.
4. Onglet réseau : `check-instance/` est un POST, son corps ne contient que `email_proposeur`.
5. L'encart « instance trouvée » s'affiche.
