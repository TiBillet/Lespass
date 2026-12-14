# Mastodon : contrôle des droits de publication et bouton « Tester la connexion » / Mastodon: posting rights check and "Tester la connexion" button

**Date :** 2026-12-04
**Migration :** Non

## Résumé / Summary
**Quoi / What :** la vérification du jeton Mastodon contrôle désormais les droits de publication. En plus de `verify_credentials` (portée `read:accounts`), elle envoie un POST **vide** à `/api/v1/statuses` et à `/api/v2/media`. Mastodon contrôle la portée avant le contenu : 401 ou 403 = droit absent, 422 ou 400 = droit présent, et rien n'est créé. Tout autre code (429, 5xx) est une erreur de l'instance, pas un droit manquant. Un jeton sans `write:statuses` ou sans `write:media` est refusé à l'enregistrement, avec la portée manquante dans le message. Nouveau bouton « Tester la connexion » dans l'onglet Mastodon : il relance la vérification sur le jeton enregistré, sans rien publier, et relit le nom du compte et la limite de caractères. Un test raté n'efface pas le jeton. / The token check now also verifies the posting rights with two empty POSTs (401/403 = missing, 422/400 = present, nothing created). A token without `write:statuses` or `write:media` is refused. New "Tester la connexion" button re-runs the check on the saved token; a failed test keeps the token.
**Pourquoi / Why :** un jeton créé avec la seule portée `read:accounts` affichait « Compte Mastodon connecté », puis chaque publication échouait. / A read-only token showed as connected, then every post failed.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `reseaux_sociaux/mastodon.py` | `_droits_de_publication_manquants` (deux POST vides) ; `verifier_le_jeton` l'appelle après `verify_credentials` |
| `Administration/admin/reseaux_sociaux.py` | Champ `bouton_de_test_mastodon`, route POST `tester-mastodon/`, vue `tester_mastodon` ; message de succès qui cite les droits vérifiés |
| `Administration/templates/admin/reseaux_sociaux/formulaires_hors_de_la_page.html` | Renommé depuis `formulaire_creer_groupe_mobilizon.html` ; ajoute le formulaire `formulaire-tester-mastodon` |
| `tests/pytest/test_reseaux_sociaux_mastodon.py` | Deux POST vides dans les tests du client ; portée `write:media` absente ; instance en 503 ; bouton rattaché au formulaire externe ; GET refusé ; test réussi ; test raté qui garde le jeton |

---

## Comment tester (à la main) / Manual test

### Test 1 — jeton sans droit de publication
1. Dans l'instance Mastodon : Préférences → Développement → Nouvelle application. Cocher **seulement** `read:accounts`. Copier le jeton.
2. Admin → Réseaux sociaux → Configuration, onglet « Mastodon ». Coller le jeton et enregistrer.
3. Attendu : « Le jeton Mastodon n'est pas enregistré : le jeton du compte @… ne peut pas publier un statut (portée write:statuses) (HTTP 403 : …) ; ni envoyer une image (portée write:media) (HTTP 403 : …). » Le jeton précédent reste en place.
4. Dans Mastodon, vérifier qu'aucun statut ni média n'a été créé.

### Test 2 — jeton complet
1. Créer une application avec `read:accounts`, `write:statuses` et `write:media`. Coller le jeton et enregistrer.
2. Attendu : « Compte Mastodon connecté : @…. Le jeton peut lire le compte, publier un statut et envoyer une image. »
3. Dans Mastodon, vérifier qu'aucun statut n'a été publié.

### Test 3 — bouton « Tester la connexion »
1. Sans jeton enregistré : le bouton est grisé, avec la phrase « Collez d'abord un jeton Mastodon, puis enregistrez. »
2. Avec un jeton enregistré, cliquer « Tester la connexion ».
3. Attendu : retour sur la page, message « Connexion Mastodon vérifiée pour @… : le jeton peut lire le compte, publier un statut et envoyer une image. »
4. Dans Mastodon, révoquer l'application (Préférences → Applications autorisées), puis recliquer. Attendu : « Le test de la connexion Mastodon a échoué : … (HTTP 401) ». Le jeton n'est pas effacé.
5. Taper Entrée dans le champ « Adresse de l'instance » : la page s'enregistre, le test ne part pas.

### Test 4 — « Créer le groupe » Mobilizon toujours en place
1. Mobilizon connecté sans groupe : le bouton « Créer le groupe » apparaît toujours et crée le groupe (le gabarit des formulaires externes a été renommé).

### Tests automatiques
`docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_mastodon.py tests/pytest/test_reseaux_sociaux_mobilizon_connexion.py -q"`
