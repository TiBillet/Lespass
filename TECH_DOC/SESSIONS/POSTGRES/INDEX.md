# POSTGRES — la base de données de Lespass

Hub des chantiers sur le serveur PostgreSQL lui-même : version, configuration, sauvegarde,
restauration. Les migrations Django n'en font pas partie (elles vivent avec leur app).

| # | Chantier | Statut | Spec |
|---|---|---|---|
| 01 | Montée de version 13 → 17, répétée en local avant la prod | Répétition A verte (2026-12-03) ; répétition B à faire | [SPEC.md](SPEC.md) |
| 02 | Django 4.2 → 5.2 (exige Postgres 14 ou plus : vient après le 01) | Idée | — |

Ajouter un chantier : une ligne ici, et un fichier `CHANTIER-NN-<slug>.md`.
