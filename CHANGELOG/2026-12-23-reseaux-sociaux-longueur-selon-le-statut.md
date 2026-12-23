# Réseaux sociaux : la longueur des textes n'est vérifiée que si des annonces peuvent partir / Social networks: text length is only checked when announcements may be sent

**Date :** 2026-12-23
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/reseaux-sociaux

## Résumé / Summary
**Quoi / What :** un texte Instagram ou Mastodon trop long n'empêche plus d'enregistrer un événement en « Pas besoin de com' », « Com' à faire » ou « Publiée ». Il est refusé avec « À programmer », « Programmée » et « En erreur ». Seuls les réseaux connectés sont vérifiés. / A too long text no longer blocks saving when nothing will be sent. Only connected networks are checked.

**Pourquoi / Why :** la fiche d'un événement était refusée à cause d'un texte qui ne devait pas partir, même quand le lieu n'avait pas connecté ce réseau. / Event pages were refused because of texts that would never be sent.

Passer un événement à « À programmer » depuis la liste vérifie aussi la longueur : le message « Annonces non programmées pour… » dit quel texte raccourcir. / Scheduling from the events list also checks the length.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/reseaux_sociaux.py` | `STATUTS_OU_LES_TEXTES_SONT_VERIFIES` ; `PreparationCommunicationForm.clean()` lit le statut choisi à l'écran |
| `reseaux_sociaux/textes.py` | `erreurs_de_longueur()` reçoit la configuration et ignore les réseaux non connectés |
| `reseaux_sociaux/programmation.py` | `verifier_avant_de_programmer()` vérifie la longueur des textes |
| `tests/pytest/test_reseaux_sociaux_textes.py`, `test_reseaux_sociaux_programmation.py` | Statuts vérifiés ou non, réseau non connecté, programmation refusée |
| `TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/SPEC.md` | Règle de refus mise à jour |

---

## Comment tester (à la main) / Manual test
Module « Réseaux sociaux » allumé, Mastodon connecté, limite de 500 caractères.

### Test 1 — rien ne part, la fiche s'enregistre
1. Ouvrir un événement, onglet « Réseaux sociaux », écrire plus de 500 caractères dans « Texte Mastodon ».
2. Statut de la com' : « Com' à faire ». Enregistrer.
3. Attendu : la fiche s'enregistre.

### Test 2 — programmation refusée depuis la fiche
1. Même événement, statut « À programmer ». Enregistrer.
2. Attendu : la fiche est refusée, le message est sous « Texte Mastodon ».

### Test 3 — programmation refusée depuis la liste
1. Dans la liste des événements, passer cet événement à « À programmer ». Enregistrer.
2. Attendu : « Annonces non programmées pour… », avec la longueur du texte. Aucune publication créée.

### Tests automatiques
`docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_*.py -q"`
