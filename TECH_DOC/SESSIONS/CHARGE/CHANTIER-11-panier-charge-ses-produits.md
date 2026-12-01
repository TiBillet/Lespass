# Chantier 11 — La caisse ne charge que les produits du panier

**Date :** 2026-12-01
**Statut :** codé, testé et mesuré (§5.1) : −7 % de CPU par requête, gain modeste sur les temps de réponse. Non commité.

## 1. Le problème

Le profil du banc après le chantier 10 (CONSTATS-2026-12-01 §9) met
`_extraire_articles_du_panier` (`laboutik/views.py`) en tête des postes de la caisse : **10,6 %**
du processeur des workers, dont le préchargement des tarifs.

La fonction chargeait **tous** les produits du point de vente, avec tous leurs tarifs, pour
n'en garder que les 1 à 3 du panier. Elle tourne deux fois par vente : `moyens_paiement`, puis
`payer`.

## 2. Le changement

`laboutik/views.py`, dans `_extraire_articles_du_panier` :

1. Une boucle relève les identifiants du panier qui sont des UUID (`uuid_module.UUID`). Les
   autres sont écartés **à cette étape seulement** :
   - un billet a un identifiant composé `{event_uuid}__{price_uuid}`, chargé plus bas par sa
     propre requête ;
   - un identifiant faux ferait planter `uuid__in` (`ValidationError`, donc une 500). Il finit
     refusé plus bas (« non trouvé dans le PV »), comme avant.
2. La requête des produits du point de vente ajoute `uuid__in=uuids_des_produits_du_panier`.
   Le filtre sur le point de vente et les tarifs vendables (`_tarifs_vendables_a_la_caisse`)
   ne changent pas.
3. Le dictionnaire s'appelle `produits_du_panier_presents_dans_le_pv` (avant :
   `produits_du_pv`, devenu trompeur).

## 3. Relecture

Relu par un agent Fable 5 avant l'écriture, sur le contexte et pas seulement le diff. Verdict :
OK, sans bug trouvé. Points vérifiés :

- le dictionnaire n'a qu'un usage (`.get(uuid_str)`), il est local à la fonction ;
- aucun produit hors panier n'y est lu : consigne, billet, pass, recharge hors point de vente
  ont leurs propres requêtes ;
- un UUID non canonique (majuscules, sans tirets) reste introuvable, comme avant (clé
  `str(p.uuid)`) ;
- un panier de billets seuls ne fait plus de requête de produits (`uuid__in=[]`) ;
- les 4 appelants ne lisent que la liste renvoyée.

## 4. Tests

`tests/pytest/test_caisse_panier_charge_seulement_ses_produits.py` (3 tests, `django_db`) :

| Test | Vérifié en échec sur |
|---|---|
| Un autre produit du même point de vente n'apparaît dans aucune requête SQL | l'ancien code (le préchargement des tarifs le lisait) |
| Un identifiant qui n'est pas un UUID est ignoré, sans erreur, le vrai produit est gardé | la mutation sans la boucle de contrôle (`ValidationError`) |
| Un produit d'un autre point de vente reste refusé | (non-régression) |

Tests existants qui appellent la fonction : 229 passés (11 fichiers : billetterie en caisse,
une ligne par article, offerts, recharge temps, tarifs en ligne exclus, poids et mesure,
retour de consigne, stock négatif, vente en points...). `manage.py check` : OK.

## 5. Mesure avant / après

Mêmes réglages que le chantier 10 §5.2 : gabarit « production », caisse seule, 3 ventes par
minute et par terminal, scénarios v2 (aléa), turbo actif, sans profileur. La mesure « avant »
a tourné avec l'ancien code (mêmes PID de workers du début à la fin) ; le changement a été
écrit après le démarrage de ses workers, et les tests lancés seulement entre les deux mesures.

- Avant : `benchmark/resultats/2026-12-01-1621-2e54dd8b.json`
- Après : `benchmark/resultats/2026-12-01-1636-2e54dd8b.json`

Le générateur connaît 15 articles par point de vente « Bar ». Un vrai point de vente peut en
avoir plus : le gain grandit avec le nombre de produits.

### 5.1 Résultats

| Régime établi (90 s à 540 s) | Avant | Après |
|---|---|---|
| CPU moyen de la pile Lespass | 137 % | **127 %** |
| CPU par requête | 51,7 ms | **48,3 ms (−7 %)** |
| Ventes servies par seconde (visé 5,4) | 5,29 | 5,30 |
| Processus tués | 0 | 0 |

| p50 / p95 / p99 | Avant | Après |
|---|---|---|
| Vente complète | 570 ms / 1,7 s / 6,3 s | 530 ms / 1,6 s / 5,4 s |
| `payer` NFC | 450 ms / 1,0 s / 2,6 s | 420 ms / 970 ms / 2,2 s |
| `payer` espèces | 150 ms / 610 ms / 2,1 s | 140 ms / 1,0 s / 2,0 s |
| `moyens_paiement` | 84 ms / 590 ms / 2,0 s | 73 ms / 510 ms / 1,8 s |
| `lire_nfc` | 42 ms / 430 ms / 2,0 s | 41 ms / 350 ms / 1,7 s |

Contrôles : `verify_integrity` passe sur les 3 festivals dans les deux mesures ;
`verify_transactions` montre l'écart connu des recharges en espèces (identique).

**Lecture :**
- Gain réel mais modeste : −7 % de CPU par requête, bien moins que les 10,6 % du profil.
  Le profil comptait toute la fonction ; le changement n'en retire que la partie « tous les
  produits du point de vente ». Avec 15 articles par point de vente dans le banc, cette partie
  pèse peu ; un point de vente réel avec plus de produits gagnerait plus.
- p99 en baisse partout (−10 à −15 %). Le p95 des espèces monte (610 ms → 1,0 s) : environ
  340 ventes en espèces par mesure, donc un p95 bruité ; les autres p95 baissent.
- La mesure « avant » a une vente en erreur : un `409 Conflict` sur `payer` NFC, avec l'ancien
  code de cette fonction. Le 409 vient probablement de la clé d'idempotence
  (`_executer_avec_cle_idempotence`). Non lié à ce chantier, à regarder à part si ça revient.
