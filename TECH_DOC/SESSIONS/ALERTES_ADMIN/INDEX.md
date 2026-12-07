# ALERTES_ADMIN — Hub du chantier

> **Objet :** un journal commun des problèmes qu'un admin de lieu doit connaître et
> qu'il est seul à pouvoir régler (une clé API refusée, un service externe qui
> rejette les envois…). Chaque module signale ses problèmes avec une seule fonction.
> Le récap du matin les envoie aux admins, puis les marque comme envoyés.
> / A shared log of problems a venue admin must know about and is the only one able
> to fix. Each module reports with one function; the morning recap sends them.

**Statut :** codé le 2026-12-07, **non commité**. Migration `alertes 0001` appliquée en dev. 22 tests (`tests/pytest/test_alertes.py`), chacun vu en échec sur une mutation ; 290 tests verts sur les fichiers voisins (récap, menus, tableau de bord, onglets). Suites complètes du 2026-12-07 (avec le chantier OpenBadge non commité) : pytest 5748 passed, 1 xfailed ; E2E 212 passed, 1 xfailed (stripe listen actif). Vérifié dans Chrome. Fiche : [`CHANGELOG/2026-12-07-alertes-admin.md`](../../../CHANGELOG/2026-12-07-alertes-admin.md).

## Documents

| Document | Contenu | Statut |
|---|---|---|
| [SPEC.md](SPEC.md) | Chantier 01 : l'app `alertes`, le modèle `Alerte`, la fonction `signaler_aux_admins`, la rubrique du récap, l'admin, Brevo (double chiffrement de la clé + signalement du 401) | Écrite, relue (Fable), corrigée |

## Origine

Issues Sentry BILLETTERIE-COOP-WH et BILLETTERIE-COOP-WJ (2026-12-03 au 2026-12-06) :
10 échecs de `send_to_brevo`, tous sur le lieu `la-cabine`. Brevo répond `401`,
« Key not found ». Cause probable : la clé chiffrée deux fois par un nouvel
enregistrement des réglages Brevo (SPEC §1.1). Personne au lieu ne le savait. Le
message n'arrivait que dans Sentry, qui est lu par l'équipe technique et pas par le
lieu.

## Ajouter un chantier

Un nouveau module à brancher, ou une évolution du journal : un fichier
`CHANTIER-NN-<slug>.md` dans ce dossier, et une ligne dans le tableau ci-dessus.

## État d'avancement

- [x] Diagnostic Sentry (les 10 échecs viennent de `la-cabine`)
- [x] Décisions du mainteneur : modèle générique, app dédiée (option A), Brevo en premier
- [x] Spec
- [x] Relecture Fable de la spec (16 points intégrés, dont la cause probable : double chiffrement de la clé Brevo)
- [x] Code + tests + `CHANGELOG/` (2026-12-07)
- [ ] Réparer la clé de La Cabine en prod — **au mainteneur** (CHANGELOG, dernière section)
- [ ] Workflow i18n — **au mainteneur**
