# Réseaux sociaux : description longue coupée pour tenir, et prix libre / Social networks: long description cut to fit, and open price

**Date :** 2026-12-06
**Migration :** Oui : `reseaux_sociaux 0004_modeles_avec_description_longue_et_prix_libre` (nouveaux défauts des modèles de texte, SQL vide) et `reseaux_sociaux 0005_modeles_par_defaut_mis_a_jour_chez_les_lieux` (migration de données, 2026-12-09). Commande : `docker exec lespass_django poetry run python manage.py migrate_schemas`

## Résumé / Summary
**Quoi / What :**
- **Description longue dans les posts** : les modèles par défaut (post Instagram, post Mastodon) contiennent la description courte, puis la description longue, puis `{prix_libre}`, les mentions et la fin (« Infos et billets : lien dans la bio. » sur Instagram, le lien sur Mastodon). / Default post templates now hold the short then the long description.
- **Coupe pour tenir** : `{description_longue}` est coupée au dernier mot entier, avec « … », pour que le texte complet tienne dans la limite du réseau (2 200 pour Instagram, la limite de l'instance pour Mastodon), mentions connues comprises. Le reste du modèle est toujours gardé. « Régénérer les textes depuis le modèle » recoupe avec les mentions saisies. / The long description is cut at a whole word so the whole text fits, mentions included; the rest of the template is always kept.
- **Paragraphes gardés** : la description longue (HTML) garde ses paragraphes ; avant, les blocs étaient collés (« …fin.Début… »). / Paragraphs are kept.
- **`{prix_libre}`** : « Prix libre et conscient. » si un tarif publié et non archivé de l'événement est à prix libre, rien sinon. Aussi dans la relance Mastodon par défaut. / New variable, open-price sentence.
- **Variables vides** : une description longue ou un `{prix_libre}` vides disparaissent avec leur ligne. Une description longue vide ne bloque plus la programmation (la description courte vide, si un modèle l'utilise, bloque toujours). / Empty variables vanish with their line; an empty long description no longer blocks.
- **Story** : inchangée, image seule (l'API Instagram n'accepte aucun texte sur une story). / Stories unchanged.

**Pourquoi / Why :** des posts plus complets, sans jamais perdre l'invitation finale ni dépasser la limite du réseau. / Richer posts that never lose the final call to action nor exceed the limit.

**Lieux existants :** la migration `0005` remplace un modèle enregistré par le nouveau défaut, seulement s'il est exactement l'ancien défaut (retours à la ligne `\r\n` acceptés). Un modèle modifié par le lieu n'est pas touché : le lieu ajoute `{description_longue}` et `{prix_libre}` à la main. / Venues still on the old default templates get the new ones; customised templates are left alone.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `reseaux_sociaux/textes.py` | `description_longue_en_texte`, `l_evenement_a_un_prix_libre`, `nettoyer_les_lignes_vides`, `couper_au_dernier_mot_entier`, `texte_depuis_un_modele` ; `{prix_libre}` ; `textes_depuis_les_modeles` reçoit les mentions ; message de longueur qui propose « Régénérer » |
| `reseaux_sociaux/models.py` | Nouveaux défauts des trois modèles de texte |
| `reseaux_sociaux/migrations/0004_modeles_avec_description_longue_et_prix_libre.py` | Nouveaux défauts (SQL vide) |
| `reseaux_sociaux/migrations/0005_modeles_par_defaut_mis_a_jour_chez_les_lieux.py` | Les lieux restés sur les anciens défauts reçoivent les nouveaux |
| `reseaux_sociaux/publication.py` | `texte_final` réutilise `nettoyer_les_lignes_vides` |
| `reseaux_sociaux/programmation.py` | Une description longue vide ne bloque plus |
| `Administration/admin/reseaux_sociaux.py` | « Régénérer » passe les mentions saisies |
| `Administration/admin_tenant.py` | La duplication passe les mentions de l'original |
| `BaseBillet/views.py` | L'assistant de création passe les mentions saisies |
| `tests/pytest/test_reseaux_sociaux_textes.py` | Paragraphes, prix libre, ligne vide retirée, coupe Instagram et Mastodon, coupe au mot entier |
| `tests/pytest/test_reseaux_sociaux_programmation.py` | Description longue vide non bloquante |

---

## Comment tester (à la main) / Manual test

**Avant :** appliquer la migration ; redémarrer Celery (`rsc`).

### Test 0 — lieu resté sur l'ancien défaut
1. Après la migration `0005`, ouvrir l'onglet « Modèles de texte » d'un lieu qui n'avait jamais modifié ses modèles.
2. Attendu : `{description_longue}` et `{prix_libre}` présents ; un modèle personnalisé est inchangé.

### Test 1 — nouveau modèle
1. Configuration des réseaux sociaux, onglet « Modèles de texte » : remplacer le modèle Instagram par
   `{nom}\n{date} à {heure} — {lieu}\n\n{description_courte}\n\n{description_longue}\n\n{prix_libre}\n\n{mentions}\n\nInfos et billets : lien dans la bio.`
   et le modèle Mastodon par la même chose avec `{mentions}\n{lien}` à la fin.
2. Un événement avec une longue description (plusieurs paragraphes) et un tarif à prix libre. Onglet « Réseaux sociaux » : cocher « Régénérer les textes depuis le modèle », enregistrer.
3. Attendu : texte Instagram avec les paragraphes séparés, « Prix libre et conscient. », et « Infos et billets : lien dans la bio. » à la fin. Texte Mastodon de 500 caractères au plus, description finie par « … » sur un mot entier, lien à la fin.

### Test 2 — mentions ajoutées après coup
1. Ajouter plusieurs comptes dans « Comptes Mastodon à mentionner », sans cocher « Régénérer », enregistrer.
2. Attendu si ça dépasse : refus « Le texte Mastodon fait … Raccourcissez-le, ou cochez « Régénérer… » ».
3. Cocher « Régénérer », enregistrer : la description est recoupée, le texte tient.

### Test 3 — sans description longue ni prix libre
1. Événement sans description longue, sans prix libre : régénérer.
2. Attendu : pas de lignes vides en trop ; la programmation (« Com' à faire ») passe.

### Tests automatiques
`docker exec lespass_django bash -c "ulimit -v 8000000; timeout 900 poetry run pytest tests/pytest/ -q -k reseaux_sociaux"`
