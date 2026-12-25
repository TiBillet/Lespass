# API v1 : écriture des évènements et des produits supprimée / v1 API: event and product writes removed

**Date :** 2026-12-25
**Migration :** Non
**Documentation :** Aucune page : l'API v1 n'est pas documentée pour les lieux

## Resume / Summary
**Quoi / What :** l'API v1 ne permet plus de créer ni de modifier un évènement (`POST`, `PUT`, `PATCH /api/events/`), ni de créer un produit (`POST /api/products/`). Avec une clé valide, ces appels répondent 405. Les lectures (`GET`) ne changent pas.
/ The v1 API no longer creates or updates events, nor creates products: 405 with a valid key. Reads are unchanged.

**Pourquoi / Why :** ces routes téléchargeaient une image depuis une URL donnée par le client. Une personne qui a la clé API d'un lieu pouvait ainsi faire contacter une adresse interne par le serveur (SSRF). Le téléchargement est supprimé, comme pour les pages de l'API v2 le 2026-11-07. Signalé par Peter Wilfahrt (p-w), PR GitHub 550.
/ These routes fetched an image from a client-supplied URL (SSRF). The download code is removed. Reported by Peter Wilfahrt (p-w), GitHub PR 550.

**⚠️ Changement d'API / API change :** un script qui écrivait en v1 doit passer à l'API v2.
- Évènement : `POST /api/v2/events/` et `PATCH /api/v2/events/<uuid>/`, image en fichier (champ `img`, multipart).
- Produit : `POST /api/v2/products/`. Cette route n'accepte pas d'image : l'ajouter ensuite dans l'admin.

/ Scripts writing through v1 must move to v2. Product images must be added in the admin.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `ApiBillet/views.py` | `EventsViewSet` et `ProductViewSet` en lecture seule |
| `ApiBillet/serializers.py` | Retrait de `get_img_from_url`, `ProductCreateSerializer`, `EventCreateSerializer`, `ArtistEventCreateSerializer`, `EventWriteSerializer` et des imports devenus inutiles |
| `BaseBillet/models.py` | Docstring de `Event.clean()` : la règle n'est plus dans l'API v1 |
| `tests/pytest/test_api_v1_ecriture_events_products_supprimee.py` | Nouveau : écritures refusées, lectures ouvertes, aucun téléchargement |
| `tests/pytest/test_event_fin_avant_debut.py`, `tests/pytest/test_texte_riche_normalisation.py` | Retrait des tests des sérialiseurs supprimés |
| `TECH_DOC/SESSIONS/PAGES/` | Chantier 09 : statut et journal |

---

## Comment tester (a la main) / Manual test
Prérequis : une clé API avec les droits évènements et produits (`K="Api-Key <cle>"`), `H=lespass.tibillet.localhost`.

### Test 1 — l'écriture est refusée
1. `curl -sk -X POST "https://$H/api/events/" -H "Authorization: $K" -H "Content-Type: application/json" -d '{}'`
2. Attendu : `405`. Même résultat sur `/api/products/`.
3. Sans l'en-tête `Authorization` : `403`.

### Test 2 — la lecture marche sans clé
1. `curl -sk -o /dev/null -w "%{http_code}\n" "https://$H/api/events/"` : `200`.
2. Même commande sur `/api/products/` et `/api/products/<uuid>/` : `200`.

### Test 3 — ancien LaBoutik
1. Créer un produit d'adhésion dans l'admin d'un lieu relié à l'ancien LaBoutik.
2. Attendu : l'article d'adhésion apparaît dans LaBoutik.
