# Réseaux sociaux : une adresse web compte pour 23 sur Mastodon, et l'erreur de longueur s'affiche / Social networks: a web address counts as 23 on Mastodon, and the length error shows

**Date :** 2026-12-09
**Migration :** Non

## Résumé / Summary
**Quoi / What :**
- **Longueur Mastodon** : comme Mastodon, toute adresse web (`http://…`, `https://…`) compte pour 23 caractères, quelle que soit sa longueur. Ce compte sert au refus du formulaire et à la coupe de la description longue (« Régénérer »). Instagram compte toujours chaque caractère. / Like Mastodon, every web address counts as 23 characters, both for the form check and the long description cut.
- **Erreur visible** : l'erreur « Le texte Mastodon fait … caractères » s'affiche sous le champ du texte. Avant, elle était une erreur générale du formulaire, que le gabarit d'onglet d'Unfold n'affiche pas : on ne voyait que « Corrigez l'erreur ci-dessous ». / The length error now shows under its field.

**Pourquoi / Why :** en production (La Filature), un événement au titre long avait un lien de 229 caractères. Le texte Mastodon comptait 538 caractères chez nous, 332 pour Mastodon : refusé à tort, et sans message visible. Impossible d'enregistrer la fiche. / A long event link made a valid Mastodon text refused, with no visible message.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `reseaux_sociaux/textes.py` | `longueur_pour_le_reseau()` ; `texte_depuis_un_modele()` reçoit le réseau ; `erreurs_de_longueur()` renvoie un dict {champ: message} |
| `Administration/admin/reseaux_sociaux.py` | `PreparationCommunicationForm.clean()` attache chaque erreur à son champ (`add_error`) ; import `ValidationError` retiré |
| `tests/pytest/test_reseaux_sociaux_textes.py` | Adresse comptée 23 ; longue adresse acceptée ; erreur sous son champ ; appels mis à jour |

---

## Comment tester (à la main) / Manual test

### Test 1 — longue adresse acceptée
1. Un événement au nom très long (plus de 150 caractères), module Réseaux sociaux allumé, limite Mastodon 500.
2. Onglet « Réseaux sociaux » : texte Mastodon d'environ 300 caractères, suivi du lien de l'événement (plus de 200 caractères). Enregistrer.
3. Attendu : la fiche s'enregistre.

### Test 2 — erreur visible
1. Même onglet : texte Mastodon de plus de 500 caractères sans adresse web. Enregistrer.
2. Attendu : sous « Texte Mastodon », le message « Le texte Mastodon fait … caractères avec les mentions. La limite est de 500 caractères… ».

### Tests automatiques
`docker exec lespass_django bash -c "ulimit -v 8000000; timeout 900 poetry run pytest tests/pytest/ -q -k reseaux_sociaux"`
