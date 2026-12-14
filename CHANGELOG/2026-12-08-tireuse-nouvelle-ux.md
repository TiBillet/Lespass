# Tireuse : nouvel écran de service et « Santé » / Tap: new service screen and "Cheers"

**Date :** 2026-12-08
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- Écran de veille : une liste de prix 25 cl / 50 cl / 1 L, avec des points fins, remplace la ligne de prix. Les blocs de la fiche ont des écarts égaux.
- Écran de service : le verre et le bandeau Prix / Solde / Verres sont retirés. Une boîte **Départ / Servi (cl et €) / Reste** les remplace. Les prix sont rappelés sous le prénom. « Bonjour » est retiré.
- Les étapes 1, 2 et 3 sont allumées à la pose de la carte, les 4 pendant le tirage. Pas d'animation (la maquette les allumait une par une : retiré, décision mainteneur). CSS seul, sans JS.
- **« Santé » et le bilan ne font qu'un écran.** Quand la session se termine (carte retirée, ou plafond atteint), la colonne de gauche affiche « Santé ! Merci Camille, à bientôt. ». La boîte de droite montre le montant réellement débité et le solde réel. L'accueil revient après 6 s. L'ancien écran de bilan (`fin.html`) est supprimé.
- Le serveur envoie un nouveau champ `solde_depart_affiche` (solde à la pose de la carte). Nouvelle propriété `TireuseBec.prix_pinte_50cl`.
- La fin de service n'envoie plus l'état de la tireuse avant le message de fin : l'écran passait en veille une fraction de seconde avant le bilan.
- Maquette : Brann (dépôt `Brann-E/tibillet-tireuse`, dossier `tireuses-non-tactile/`, commit `3d8853c`). Seuls ses changements ont été repris, réécrits dans les fichiers de Lespass.

/ Idle screen: 25 cl / 50 cl / 1 L price list. Service screen: the glass and the price/balance/glasses strip are replaced by a start / served / left box; prices are recalled under the name. Steps are lit by state, without animation. "Cheers" and the summary are now one screen, shown when the session ends, with the real billed amount and balance. New WS field `solde_depart_affiche`, new property `prix_pinte_50cl`. The end of service no longer pushes the tap state before the end message (idle flash). Mockup by Brann (commit 3d8853c), changes rewritten into Lespass files.

**Pourquoi / Why :** nouvelle maquette de l'écran non tactile. Aucun signal « manette relevée » n'existe : seul le retrait de la carte termine un service, et le client peut se resservir carte posée. Spec : `TECH_DOC/SESSIONS/CONTROLVANNE/CHANTIER-06-nouvelle-ux-ecran.md`.
/ New non-touch screen mockup. No "lever up" signal exists: only removing the card ends a service.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `controlvanne/models.py` | `prix_pinte_50cl` |
| `controlvanne/viewsets.py` | `solde_depart_centimes` dans `_construire_payload_session`, envoyé par `authorize`, `pour_start`, `pour_update`, `pour_end` / `card_removed`. Plus d'envoi de l'état de la tireuse dans `_cloturer_session_et_facturer`. |
| `controlvanne/signals.py` | Docstring de `pousser_etat_de_la_tireuse` |
| `controlvanne/ws_payloads.py` | Champ `solde_depart_affiche` |
| `controlvanne/templates/controlvanne/partial/biere_liste_prix.html` | Nouveau : liste 25 cl / 50 cl / 1 L |
| `controlvanne/templates/controlvanne/partial/etapes/veille.html` | Liste de prix |
| `controlvanne/templates/controlvanne/partial/etapes/service.html` | Puce, boîte de compte, bloc « Santé » ; visible aussi en `fin` |
| `controlvanne/templates/controlvanne/partial/etapes/fin.html` | Supprimé |
| `controlvanne/templates/controlvanne/partial/tireuse_ecran.html`, `biere_prix.html` | Commentaires, include de `fin.html` retiré |
| `controlvanne/static/controlvanne/css/tireuse.css` | Verre retiré ; liste de prix, boîte de compte, « Santé », étapes allumées selon l'état ; règles écran bas et portrait adaptées |
| `controlvanne/static/controlvanne/js/ecran_tireuse.js` | Écrit `solde-depart` ; plus de verre ni de `verres` |
| `base_tireuse.html`, `kiosk_detail.html`, `kiosk_list.html` | `tireuse.css?v=8`, `ecran_tireuse.js?v=8` |
| `tests/pytest/test_controlvanne_facturation_lot2.py` | `test_08` (solde de départ), `test_09` (pas de veille avant la fin) |
| `tests/pytest/test_controlvanne_ecran_service.py` | Nouveau : prix d'une pinte, rendu de l'écran |

### Traductions / Translations
Nouvelles chaînes : « Départ », « Servi », « Reste », « Santé ! », « Merci<strong data-champ="prenom"></strong>, à bientôt. ». La balise `<strong data-champ="prenom">` doit rester telle quelle dans la traduction. `makemessages` reste à lancer par le mainteneur.

---

## Comment tester (a la main) / Manual test

Page : `https://lespass.tibillet.localhost/controlvanne/kiosk/<uuid>/`, connecté en admin du lieu (simulateur DEMO visible).

### Test 1 — scenario nominal
1. Veille : la liste 25 cl / 50 cl / 1 L s'affiche, avec les prix du fût.
2. Simulateur : poser une carte avec du solde. Les étapes 1, 2 et 3 sont allumées tout de suite. Départ = solde de la carte, Servi = 0 cl, Reste = Départ.
3. Mettre du débit. Servi monte et Reste baisse chaque seconde. L'étape 4 s'allume avec le premier volume.
4. Couper le débit, carte posée : l'écran reste en service. Remettre du débit : Servi continue de monter.
5. Retirer la carte. « Santé ! Merci <prénom>, à bientôt. » s'affiche, avec le montant débité et le solde réel. **Pas de flash de la fiche bière avant.** Retour à l'accueil après 6 s.

### Test 2 — cas limites
- Carte anonyme : « Merci, à bientôt. », sans espace en trop.
- Plafond atteint (petit solde) : « Santé » s'affiche carte encore posée, Reste ≈ 0,00 €.
- Carte posée puis retirée sans tirer : retour direct à l'accueil, sans « Santé ».
- Nouvelle carte pendant « Santé » : l'écran de service repart.
- Fût sans prix : pas de liste de prix.

### Test 3 — tailles d'écran
800×480, 1024×600, 1280×720, 1280×800, 1920×1080, 720×1280, 390×844 : aucun défilement, mention légale visible, en français et en anglais. Vérifié automatiquement le 2026-12-08 (captures Playwright, fiche avec nom long, 3 pastilles, description de 4 paragraphes, étiquette).

### Verifs DB / Playwright
- `pytest tests/pytest/test_controlvanne_ecran_service.py tests/pytest/test_controlvanne_facturation_lot2.py`
- Pas de test E2E sur ces écrans.
