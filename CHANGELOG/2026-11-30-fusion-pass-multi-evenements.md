# Fusion du pass multi-événements avec la connexion par code / Merging multi-event passes with code login

**Date :** 2026-11-30
**Migration :** Oui — les migrations de la PR #507 sont renumérotées : `BaseBillet 0243_pass_multi_evenements`, `0244_event_annulation_par_le_client_desactivee`, `0245_proxy_pass_product`, `0246_pass_au_pluriel_invariable`, `0247_tarif_vendu_seulement_accompagne`. Commande : `docker exec lespass_django poetry run python manage.py migrate_schemas`

## Resume / Summary

**Quoi / What :**
- Fusion de la PR #507 de Joris (pass multi-événements, annulation refusée au client, tarif « ne peut pas être vendu seul ») dans main, après le chantier OTP.
  / PR #507 merged into main, after the OTP work.
- Le réglage « Se connecter avant de réserver » de la PR est retiré : avec la connexion par code, toute réservation exige déjà d'être connecté, et un anonyme qui clique « Réserver » passe par le guichet puis revient sur l'événement, formulaire ouvert, panier disponible.
  / The "log in before booking" setting is dropped: the login desk already does it for every venue.
- Les migrations de la PR sont renumérotées après `0242_federationconfiguration_autoriser_un_autre_lieu` de main.
  / The PR migrations are renumbered after main's 0242.
- « Au moins un tarif » : la règle commune des produits ne compte plus les tarifs cochés « supprimer ». Elle vaut pour les billets, les pass, les ressources et les adhésions. La caisse et les fûts restent exemptés (la caisse masque un article sans tarif, la tireuse refuse un fût sans prix au litre).
  / "At least one price": the shared rule ignores prices marked for deletion. POS and kegs stay exempt.

**Pourquoi / Why :** la PR a été écrite avant la connexion par code ; ses migrations entraient en collision avec celles de main.
/ The PR predates code login; its migrations collided with main's.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py` | Retrait de `Configuration.connexion_obligatoire_pour_reserver` |
| `BaseBillet/migrations/0246_connexion_obligatoire_pour_reserver.py` | Supprimée |
| `BaseBillet/migrations/0243` à `0247` | Renumérotées (anciennement 0241 à 0245) |
| `Administration/admin_tenant.py` | Retrait du réglage dans l'onglet Réglages de la Configuration |
| `Administration/admin/products.py` | `ProductAdminCustomForm.clean` appelle `verifier_qu_il_reste_un_tarif` ; appels en double retirés des formulaires billet et pass |
| `tests/pytest/test_connexion_avant_de_reserver.py`, `CHANGELOG/2026-11-27-connexion-avant-de-reserver.md` | Supprimés |
| `tests/pytest/test_admin_configuration_onglets.py` | Retrait du champ |
| `tests/pytest/test_annulation_client_refusee.py` | La page de l'événement est chargée connecté (un anonyme n'a plus « booking-submit ») |
| `tests/pytest/test_pass_multi_evenements.py` | Nouveaux tests : ressource et adhésion refusées sans tarif |
| `CHANGELOG/2026-11-20-*`, `2026-11-22-*`, `2026-11-27-tarif-*` | Numéros de migration à jour |
| `BaseBillet/models.py`, `BaseBillet/tasks.py`, `admin_tenant.py`, `panier_item.html`, `evenements_du_pass_before.html`, `test_pass_multi_evenements_caisse.py` | Conformité au skill `djc` : commentaires au présent, `LOCALISATION`, `data-testid` du prix du pass au panier |

---

## Comment tester (a la main) / Manual test

### Test 1 — Réserver un pass sans être connecté
1. Se déconnecter. Ouvrir un événement d'un pass, cliquer « Réserver ».
2. Attendu : le guichet de connexion. Après le code, retour sur l'événement, formulaire ouvert.
3. Ajouter le pass au panier, payer.

### Test 2 — Dernier tarif
1. Admin → une ressource → cocher « supprimer » sur son seul tarif → Enregistrer.
2. Attendu : « Merci d'ajouter au moins un tarif à ce produit. »
3. Même chose sur un article de caisse : l'enregistrement passe (exemption voulue).

### Vérifs
- `docker exec lespass_django poetry run python manage.py makemigrations --check --dry-run` : aucune migration manquante.
- `docker exec lespass_django poetry run python manage.py showmigrations BaseBillet` : 0243 à 0247 après 0242.
