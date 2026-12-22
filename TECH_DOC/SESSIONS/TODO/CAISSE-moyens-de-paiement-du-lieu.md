# Caisse — Moyens de paiement créés par les lieux

> **Status :** idée posée, **spec à écrire** (session dédiée). Rien n'est codé.
> **Date :** 2026-12-22 (besoin du mainteneur et repérage en lecture seule).
> **Pré-requis :** le type de point de vente « Restaurant » (`laboutik/0012_type_restaurant`)
> commité : ce chantier modifie les mêmes fichiers (`laboutik/models.py`, `laboutik/views.py`,
> `Administration/admin/laboutik.py`).

## Le besoin (mainteneur, 2026-12-22)

Un lieu ajoute ses propres moyens de paiement en caisse :

- **Fiduciaire** (équivalent à des euros) : ticket resto, monnaie locale non gérée par TiBillet.
- **Non fiduciaire** : monnaie libre June, temps.
- Chaque moyen est **lié ou non** à une monnaie Fedow V2 (`fedow_core.Asset`).

## Aujourd'hui (lu dans le code le 2026-12-22)

| Où | Ce que c'est |
|---|---|
| `PaymentMethod` (`BaseBillet/models.py:92`) | Une liste de codes figée : `CA` espèces, `CC` carte bancaire, `CH` chèque, `TR` virement, Stripe, `LE`, `LG`, `NM`… |
| `MappingMoyenDePaiement` (`laboutik/models.py:2311`) | Une table par lieu : un code et son compte comptable (`CA` → 530000) |
| `PointDeVente` | Trois booléens : `accepte_especes`, `accepte_carte_bancaire`, `accepte_cheque` |

- **Aucun objet « moyen de paiement »** ne peut être relié à un point de vente.
- `Reglement.moyen` (`BaseBillet/models_vente.py:305`) est un code de 2 lettres, limité à la
  liste `PaymentMethod`. Un ticket resto n'y a pas de place.
- `Reglement.asset` garde déjà l'UUID d'une monnaie, **sans clé étrangère** : `fedow_core` est
  dans le schéma public, `Reglement` dans le schéma du lieu.
- Un règlement d'une vente réglée, ou couvert par une clôture, ne se modifie plus
  (`Reglement.save()`).
- `NM` (points ou temps) est déjà sorti de l'argent dans les rapports (`MOYENS_HORS_ARGENT`) et
  n'a pas d'écriture comptable. C'est un modèle pour June et le temps.
- `compte_pour_reglement` (`laboutik/plan_comptable.py`) cherche le compte de la monnaie, puis
  celui du moyen.
- La caisse emploie ses propres mots (`"espece"`, `"carte_bancaire"`, `"CH"`), traduits vers les
  codes dans `laboutik/views.py` (vers la ligne 7347).
- Des règles dépendent du moyen. Exemple : une consigne se rend en espèces ou sur la carte
  cashless, jamais en carte bancaire ni en chèque (`_determiner_moyens_paiement`).
- Étendue : 29 fichiers utilisent `PaymentMethod` (hors tests et migrations), surtout
  `laboutik/views.py`, `comptabilite/rapport.py`, `BaseBillet/services_vente.py` et
  `laboutik/reports.py`.

## Piste (à vérifier, non validée)

1. Un modèle `MoyenDePaiement` par lieu : nom, icône, compte comptable, et une famille qui porte
   les règles (espèces, carte bancaire, chèque, autre), fiduciaire ou non, monnaie Fedow
   facultative (UUID).
2. Un Many2Many `PointDeVente.moyens_de_paiement`, à la place des trois booléens.
3. Une clé étrangère facultative sur `Reglement` : le moyen exact, pour le ticket Z, la clôture
   et l'export comptable. Les ventes passées ne changent pas.
4. `PaymentMethod` reste la famille technique, avec sans doute un code de plus pour le
   fiduciaire externe.

Le Many2Many est la partie facile. Le gros du travail est le point 3 : il touche à la
comptabilité.

**Écarté :** relier le point de vente à `MappingMoyenDePaiement`. C'est un réglage comptable, qui
contient aussi des moyens absents du comptoir (Stripe, virement).

**Déploiement :** les trois booléens se suppriment dans une version **suivante**, pas dans celle
qui ajoute le Many2Many : l'ancien code les lit jusqu'au redémarrage du serveur.

## Questions à trancher avec le mainteneur

1. **Ticket resto :** rend-on la monnaie ? Peut-on compléter avec un autre moyen ?
2. **June et temps :** quel prix afficher ? Un taux fixe par rapport à l'euro, un prix propre à
   l'article, ou un montant saisi par le caissier ?
3. **Moyen lié à une monnaie Fedow :** le client badge-t-il sa carte (débit réel), ou est-ce un
   simple rattachement pour les rapports ?
4. **Portée :** la caisse seule, ou aussi les adhésions et réservations saisies dans l'admin ?

## Prompt de démarrage

À coller dans une nouvelle session :

```
/djc Chantier : moyens de paiement créés par les lieux.
Lis d'abord TECH_DOC/SESSIONS/TODO/CAISSE-moyens-de-paiement-du-lieu.md : besoin, repérage,
piste et questions. Les numéros de ligne datent du 2026-12-22 : vérifie-les.

Exploration en LECTURE SEULE, puis une spec dans TECH_DOC/SESSIONS/. Aucun code avant ma
validation.

Points d'entrée :
- BaseBillet/models.py PaymentMethod ; BaseBillet/models_vente.py Reglement
  (moyen sur 2 lettres, asset en UUID sans FK, règlements immuables, empreinte de la vente)
- BaseBillet/services_vente.py (MOYENS_HORS_ENCAISSEMENT)
- laboutik/views.py : _determiner_moyens_paiement, table des codes, code NM
- laboutik/plan_comptable.py compte_pour_reglement ; laboutik/models.py
  MappingMoyenDePaiement et MappingMonnaie
- comptabilite/rapport.py et laboutik/reports.py (MOYENS_HORS_ARGENT)
- laboutik/services_addition_partagee.py MOYENS_D_UNE_PART
- fedow_core/models.py Asset (TLF, TNF, FED, TIM, FID)
- TECH_DOC/SESSIONS/COMPTABILITE/ : CHANTIER-04-E-vente-en-points, 05-A, 05-E, 05-F

À vérifier : effet sur l'empreinte des ventes, la clôture Z, le FEC et les exports,
les avoirs, la correction de moyen, l'addition partagée, le ticket imprimé, l'api_v2.

Pose-moi les 4 questions de la fiche avant d'écrire la spec.
```
