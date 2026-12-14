# OPENBADGE — dossier de suivi de l'app `openbadge` (badges et valorisation)

> **Libellés à l'écran (2026-12-13) :** le module s'affiche « Groupes et reconnaissance ». Un
> `Badge` s'affiche « groupe ». Une `DemandeDeBadge` s'affiche « demande de reconnaissance ». Le
> code, les URL et les `data-testid` gardent le mot « badge ». Voir
> `CHANGELOG/2026-12-13-groupes-et-reconnaissance.md`. Ce dossier garde l'ancien vocabulaire.

Point d'entrée pour tout agent qui travaille sur les badges des personnes : des
reconnaissances données par un lieu (« Cuisinier », « Stagiaire », « Adhérent »).
Ces badges servent aussi à écrire à un groupe de personnes via Brevo et Ghost.

Objectif à long terme : se rapprocher du standard Open Badges (OB 3.0), en
s'appuyant sur le travail déjà fait dans `~/Gits/OpenBadge` :
- `FossBadge/` (O2Badge) : modèles Badge, Attribution, Endossement, Critères, Parcours ;
- `pyopenbadges/` : sérialisation JSON-LD OB 3.0 et signature Ed25519.

Le premier chantier reste volontairement simple : il n'y a aucun format OB pour l'instant.

## Chantiers

| # | Chantier | Statut | Spec |
|---|---|---|---|
| 01 | Badges simples : création, attribution automatique, demande, Brevo/Ghost, planning | Codé le 2026-12-06, retours du 2026-12-07 (onglet « Badges », fixtures de démo) : non commité | [SPEC.md](SPEC.md), [PLAN-01.md](PLAN-01.md) |

## Hors badges, demandé pendant le cadrage

Dans l'admin, l'entrée « Envoi des rapports » (les réglages du récap du matin) est montée
dans la section « Configuration générale », sous « Comptes utilisateur » (fait le
2026-12-07, `Administration/admin/dashboard.py`). Elle n'est plus dans « Ventes et
comptabilité ». Test : `tests/pytest/test_menu_rapports.py`.

## Ajouter un chantier

1. Créer `CHANTIER-NN-<slug>.md` dans ce dossier (slug court en kebab-case).
2. Ajouter une ligne au tableau ci-dessus.
3. Le CHANGELOG du chantier va dans `CHANGELOG/AAAA-MM-JJ-<slug>.md`, comme d'habitude.
