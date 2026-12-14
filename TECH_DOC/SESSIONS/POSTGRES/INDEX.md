# POSTGRES — la base de données de Lespass

Hub des chantiers sur le serveur PostgreSQL et sur le pilote qui lui parle depuis Django
(psycopg) : version, configuration, sauvegarde, restauration. Les migrations Django n'en
font pas partie (elles vivent avec leur app).

| # | Chantier | Statut | Spec |
|---|---|---|---|
| 01 | Montée de version 13 → 17, répétée en local avant la prod | Répétition A verte (2026-12-03) ; répétition B à faire | [SPEC.md](SPEC.md) |
| 02 | Django 4.2 → 5.2 (exige Postgres 14 ou plus : vient après le 01) | Idée | — |
| 03 | Pilote psycopg en version binaire (compilée) au lieu du Python pur | Étude + 1re mesure (2026-12-13) : tableau de bord festival 3,7 s → 2,3 s ; banc de charge à faire | [CHANTIER-03-psycopg-binaire.md](CHANTIER-03-psycopg-binaire.md) |

Ajouter un chantier : une ligne ici, et un fichier `CHANTIER-NN-<slug>.md`.
