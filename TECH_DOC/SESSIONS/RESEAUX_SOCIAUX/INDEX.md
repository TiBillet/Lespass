# RESEAUX_SOCIAUX — Hub du chantier

> **Objet :** Lespass programme et publie seul les annonces des événements sur **Instagram** et
> **Mastodon**, une fois les textes validés par l'admin. Le récap quotidien dit ce qui a été
> programmé et publié.

**Statut :** chantiers 01 à 04 codés sur la branche `masto-insta` (tâches 1 à 10 du plan, relues une à une, puis relecture finale de la branche et vague de correctifs). Révision du 2026-11-29 : une app Instagram par lieu, mentions tapées dans l'événement, migrations fusionnées (SPEC §2, décisions 3 et 7). Chantier 06 (Mobilizon) : codé le 2026-11-29 (9 tâches, essai de bout en bout sur une instance locale) ; CHANGELOG/2026-11-29-mobilizon.md. Reste : tuto de création de l'app Meta pour les lieux, essai réel en préprod (SPEC §10), chantier 05.
**Date :** 2026-11-27
**Remplace :** la piste [POSTIZ](../POSTIZ/INDEX.md), étudiée puis écartée (SPEC §4).

---

## Documents

| Document | Contenu | Statut |
|---|---|---|
| [SPEC.md](SPEC.md) | Décisions, contraintes d'Instagram et de Mastodon, modèles, onglet de l'événement, programmation, publication, récap, menu. | Validée |
| [PLAN.md](PLAN.md) | 10 tâches en TDD (chantiers 01 à 04). | Exécuté |
| [CHANTIER-06-mobilizon.md](CHANTIER-06-mobilizon.md) | Copie des événements sur Mobilizon : API GraphQL vérifiée sur une instance locale, OAuth, mise à jour, annulation. | Validée |
| [PLAN-06-mobilizon.md](PLAN-06-mobilizon.md) | 9 tâches en TDD (chantier 06). | Exécuté |

---

## En une phrase

Une app Django `reseaux_sociaux` (schéma de chaque lieu) : un singleton avec les comptes
connectés, le rythme et les modèles de texte ; un onglet « Réseaux sociaux » dans le formulaire
d'événement ; une tâche Celery qui publie les annonces à leur date.

## Les chantiers

| Chantier | Contenu |
|---|---|
| 01 — Menu | Newsletter passe dans la section « Réseau ». |
| 02 — Socle + Mastodon | Tout le circuit, pour Mastodon seul. |
| 03 — Instagram | Connexion OAuth, jeton, images JPEG, post / carrousel / story. |
| 04 — Récap | Les deux rubriques du récap quotidien. |
| 05 — Mentions du co-organisateur | Après CO_ORGANISATION. |
| 06 — Mobilizon | Une copie de chaque événement sur le groupe Mobilizon du lieu, tenue à jour. |

## Chantier voisin

[CO_ORGANISATION](../CO_ORGANISATION/INDEX.md) : indépendant. Les annonces mentionnent les
comptes du co-organisateur quand il y en a un.
