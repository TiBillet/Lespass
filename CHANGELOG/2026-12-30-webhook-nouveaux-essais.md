# Webhooks : réessayer avant de désactiver / Webhooks: retry before turning off

**Date :** 2026-12-30
**Migration :** Non. Redémarrer Celery
**Documentation :** https://doc.tibillet.coop/docs/recevoir-des-evenements-en-temps-reel-avec-les-webhooks (sections « Tester » et « Ce que TiBillet envoie »)

## Resume / Summary
**Quoi / What :** quand l'envoi d'un webhook rate, TiBillet réessaie 3 fois : 1 minute après, puis 5 minutes plus tard, puis 30 minutes plus tard. Il désactive le webhook seulement si les 4 essais ratent.
/ When a webhook call fails, TiBillet tries again 3 times: after 1 minute, 5 minutes later, then 30 minutes later. It turns the webhook off only if all 4 attempts fail.

**Pourquoi / Why :** issue GitHub 551. Un seul envoi raté désactivait le webhook. Un outil qui redémarre pendant une minute ne recevait donc plus rien, sans que personne ne soit prévenu.
/ GitHub issue 551: one failed call was enough to turn a webhook off, for good.

**Les essais**
- Chaque webhook a sa propre tâche Celery, `envoyer_au_webhook` : un serveur en panne ne retarde pas les autres
- Chaque essai relit la réservation ou l'adhésion : le serveur appelé reçoit toujours la version à jour
- Si le webhook est supprimé ou décoché entre deux essais, le suivant n'est pas fait
- Un nouvel essai en attente est gardé quand Celery redémarre

**Le bouton « Test »** de l'admin appelle une fois ce webhook, et seulement lui. Il marche aussi quand le webhook n'est pas actif, et ne le désactive jamais.

À savoir : un même envoi peut arriver plusieurs fois, par exemple si le serveur appelé met plus de 2 secondes à répondre. Il doit donc répondre tout de suite, et se servir de l'`uuid` pour mettre à jour la même ligne.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/tasks.py` | `envoyer_au_webhook` devient une tâche, avec ses attentes. `donnees_pour_un_webhook` prépare le contenu, `appeler_un_webhook` fait un essai |
| `Administration/admin_tenant.py` | Le bouton « Test » passe par `appeler_un_webhook` |
| `api_v2/openapi-schema.yaml`, `api_v2/GUIDELINES.md`, `api_v2/views_webhooks.py`, `TECH_DOC/SKILLS/tibillet-api/` | Les nouveaux essais |
| `tests/pytest/test_webhooks_api.py` | 9 tests de plus : essais, attentes, bouton « Test » |
| `tests/pytest/test_webhook_adhesion.py` | Le bouton « Test » passe par `appeler_un_webhook` |
| `tests/PIEGES.md`, `TECH_DOC/SKILLS/tibillet-test/SKILL.md` | Un piège : tester une tâche Celery qui se relance |

### Documentation

La page dit que TiBillet réessaie 3 fois avant de désactiver un webhook, et qu'un même envoi peut arriver plusieurs fois. Le bouton **Test** marche aussi sur un webhook qui n'est pas **Actif**.
/ The page now says that TiBillet tries again 3 times before turning a webhook off, and that the same call can arrive several times. The "Test" button also works on an inactive webhook.

Reste à faire : publier ces changements à la mise en ligne. Le texte est prêt dans la pull request.

---

## Comment tester (a la main) / Manual test

### Test 1 : une panne courte
1. Admin, **Paramètres**, onglet **Webhooks** : créer un webhook « Réservation confirmée », actif, avec l'adresse d'un outil arrêté
2. Sur le site, réserver une place. Sur la fiche du webhook, **Dernière réponse** montre l'erreur, et le webhook reste **Actif**
3. Démarrer l'outil : le webhook arrive, une minute après le premier essai

### Test 2 : le bouton « Test »
1. Décocher **Actif**, enregistrer, puis cliquer sur **Test**
2. Attendu : le webhook est reçu, et il reste inactif

### Verif automatisee / Automated check
```bash
docker exec lespass_django poetry run pytest tests/pytest/test_webhooks_api.py tests/pytest/test_webhook_adhesion.py -v
```
