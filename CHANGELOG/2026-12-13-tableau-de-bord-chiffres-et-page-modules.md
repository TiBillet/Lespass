# Tableau de bord : chiffre d'affaires, clôtures J, événements, monnaies et FED ; page « Modules » / Dashboard: revenue, J closures, events, currencies and FED; "Modules" page

**Date :** 2026-12-13
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- Les cartes des modules quittent le tableau de bord. Elles ont leur page, « Modules »
  (`/admin/modules/`), dans le menu « Configuration générale », juste sous « Paramètres ».
  / Module cards leave the dashboard for their own "Modules" page, under "Settings".
- Le tableau de bord affiche, en lecture seule : le chiffre d'affaires TTC de la journée de
  service en cours, de la veille et de l'avant-veille, ventilé par app (LaBoutik,
  Paiements QR code / NFC, Réservations, Ressources, Budget contributif, Adhésions,
  Autre), et les trois prochains événements (places réservées sur la jauge, montant
  encaissé). L'encart « Ce qu'il reste à faire » reste sur le tableau de bord.
  / The dashboard shows, read-only, revenue by app for the last three service days and
  the next three events.
  Sous chaque app, le détail par moyen de paiement, replié derrière un chevron. Une case
  d'un moyen à zéro ce jour-là reste vide.
- Sous le total, la ligne « Clôture J (chiffre figé) » : pour la veille et
  l'avant-veille, le chiffre d'affaires lu dans la ou les clôtures J de la journée
  (`total_general`, figé à la clôture ; plusieurs J dans une soirée s'additionnent).
  Il est toujours comparé au calcul du tableau de bord sur la période des J :
  « identique » ou « écart : X € ». Une J qui couvre plusieurs journées (un soir sans
  vente n'a pas de J) : le tableau de bord recalcule alors sa somme sur les bornes de
  la J (mis en cache). Sous le montant, « Clôture : ven 11 Déc – sam 12 Déc » (les
  journées de service que la J couvre vraiment) est un lien, ouvert dans un nouvel
  onglet : vers la fiche de la clôture si elle est seule, vers la liste des clôtures
  filtrée (`?uuid__in=`) sinon. Le montant n'est pas un lien.
  / "J closure (fixed figure)" row: the J's fixed revenue, always compared with the
  dashboard's computation on the J's period; links to the closure(s).
- La veille et l'avant-veille sont mises en cache (memcached, 3 jours) : seule la
  journée en cours est recalculée à chaque affichage.
  / Yesterday and the day before are cached; only the current day is recomputed.
- Section « Soldes de vos monnaies » (module monnaie locale allumé, lieu sur le moteur
  V2) : chaque monnaie créée par le lieu, avec le portefeuille du lieu (ses deux
  portefeuilles), les comptes des personnes, les cartes anonymes, le total et les
  porteurs (une requête groupée).
  / "Your currencies' balances" section (local currency module, V2 venues).
- Boîte « Monnaie fédérée (FED) », à part (module fédération allumé,
  lieu relié à Fedow, V1 compris) :
  - « Prochain versement » : le FED du portefeuille du lieu, lu chez l'ancien Fedow
    (`GET wallet/<uuid>/`, gardé une minute en cache ; un échec aussi est gardé une
    minute, et la boîte dit « solde indisponible ») ;
  - « Versement précédent » : la dernière vente « virement reçu » du lieu (clé
    `virement-recu-…`, écrite par le webhook Stripe `transfer.created`), avec « Dernier
    versement effectué le <date>, disponible sur votre compte Stripe. » ;
  - le FED du public, lieu par lieu, n'est pas affiché : l'ancien Fedow n'a pas de
    route qui le regroupe par origine de carte (en attente de la migration complète).
  / Separate "Federated currency (FED)" box: next payout (venue wallet, old Fedow) and
  last payout (last "transfer received" sale).
- Limite connue : un lieu dont un serveur LaBoutik V1 a fait la poignée de main avec
  Fedow (clé RSA de caisse) reçoit probablement un 403 sur `wallet/<uuid>/` (Fedow
  exige alors une signature du lieu, que Lespass ne peut pas produire) : son prochain versement
  reste « indisponible ». À ouvrir côté Fedow ; non reproduit en dev.
- « Prochains événements » n'est affiché que si le module billetterie est allumé.
  / "Next events" only with the ticketing module on.
- Banc de charge : scénario S9 « gestionnaires dans l'admin » (coupé par défaut,
  `--admins N`) et banc rapide du tableau de bord à volume de festival. Nouveau chantier
  `TECH_DOC/SESSIONS/POSTGRES/CHANTIER-03-psycopg-binaire.md` (pilote psycopg compilé).
  / Load bench: S9 admin scenario, quick dashboard bench; new psycopg binary chantier.

**Pourquoi / Why :** voir l'activité du lieu dès l'arrivée dans l'admin. Les réglages des
modules sont de la configuration : ils vont dans « Configuration générale ».
/ See the venue's activity on arrival; module settings are configuration.

**Définitions / Definitions :**
- Chiffre d'affaires = celui du rapport comptable (`RapportDesVentes`) : ventes réglées en
  euros, avoirs déduits, recharges exclues. La somme des apps vaut le total du rapport.
- Journée de service = du seuil des clôtures J automatiques (heure de fermeture + 2 h) au
  seuil suivant. La journée en cours finit maintenant.
- L'app vient du PRODUIT, pas de l'endroit de la vente (un billet vendu à la caisse compte
  dans Réservations). Ordre des règles : contribution crowds → Budget contributif ;
  réservation de ressource ou produit Ressource → Ressources ; réservation d'événement ou
  billet → Réservations ; adhésion → Adhésions ; paiement depuis le compte d'une personne
  (origine QR code ou NFC, produit « paiement QR code ») → Paiements QR code / NFC ;
  produit de caisse, vente caisse ou tireuse → LaBoutik ; le reste → Autre.
- Moyens de paiement : lus dans les règlements NETS de chaque vente (la vente et ses
  corrections, sans l'offert), par moyen et par monnaie. Une vente d'un seul moyen va à
  ce moyen. Une vente d'une seule app payée avec plusieurs moyens, sans recharge, se
  répartit exactement comme ses règlements. Il ne reste dans « Plusieurs moyens » que
  les ventes qui mélangent plusieurs apps ET plusieurs moyens, ou une recharge et
  plusieurs moyens. Un moyen cashless porte le nom de sa monnaie. Une vente dont le moyen
  a été corrigé à la caisse compte dans son nouveau moyen, le jour de la vente : le
  ticket Z de ce jour-là garde l'ancien moyen (le total, lui, est le même).
- Rapidité : 20 requêtes groupées (`values` + `Sum`), aucun objet chargé par vente ;
  Python n'additionne que les lignes rendues. Les montants des événements sont lus en
  une requête, sans parcourir toutes les ventes du lieu. Les contributions crowds sont
  repérées par `pk__in` et non `Exists` : avec `Exists`, Postgres estime un coût énorme
  et lance sa compilation JIT (une demi-seconde par journée sur un gros volume).
- Volume festival mesuré (60 ventes / minute pendant 8 h, sur les trois journées, soit
  86 400 ventes, dans une transaction annulée), avant le cache des journées closes :
  3,4 à 3,9 s pour afficher le tableau de bord, dont 1,1 s de SQL ; 2,1 à 2,6 s avec
  psycopg en version binaire (le reste est le décodage des lignes, fait en Python pur
  aujourd'hui). Avec le cache, seule la journée en cours est recalculée : environ un
  tiers de ce temps en fin de troisième soirée (non mesuré).
- Aucun fichier de `comptabilite/` n'est modifié : le tableau de bord lit ses fonctions.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/tableau_de_bord.py` | Nouveau : calcul des chiffres (journées, C.A. par app et par moyen, cache des journées closes, clôtures J, prochains événements, soldes des monnaies et FED du lieu) |
| `Administration/admin/dashboard.py` | Entrée de menu « Modules » ; `groupes_de_domaines_des_modules()`, `page_des_modules()` ; `dashboard_callback` sans les cartes, avec les chiffres |
| `Administration/admin/site.py` | Route `modules/` (`staff_admin:page_des_modules`) |
| `Administration/templates/admin/modules_page.html` | Nouveau : page « Modules » |
| `Administration/templates/admin/partials/dashboard_chiffres.html` | Nouveau : tableau du C.A. (chevrons, ligne des clôtures J), prochains événements, soldes des monnaies |
| `Administration/templates/admin/index.html` | Encart des tâches + chiffres, plus de cartes |
| `Administration/templates/admin/dashboard.html` | Ne porte plus l'encart des tâches (inclus par la page « Modules ») |
| `tests/pytest/test_admin_tableau_de_bord_chiffres.py` | Nouveau : 41 tests |
| `fedow_connect/fedow_api.py` | `WalletFedow.get_total_fed_token_du_lieu()` : solde FED du portefeuille du lieu, sans rien écrire en base |
| `tests/pytest/test_admin_tableau_de_bord.py`, `test_bascule_vers_v2.py`, `test_verrou_moteur_legacy.py` | Les cartes se lisent sur la page « Modules » ; `test_admin_tableau_de_bord.py` remplace aussi le client Fedow (aucun appel réseau) |
| `benchmark/scripts/banc_tableau_de_bord.py` | Nouveau : banc rapide du tableau de bord à volume de festival (transaction annulée) |
| `benchmark/locust/locustfile.py`, `benchmark/scripts/mesurer.py` | Scénario S9 « gestionnaires dans l'admin », coupé par défaut (`--admins N`) |
| `TECH_DOC/SESSIONS/CHARGE/SPEC.md` | §7.3 : S9 |
| `TECH_DOC/SESSIONS/POSTGRES/CHANTIER-03-psycopg-binaire.md`, `INDEX.md` | Nouveau chantier : pilote psycopg binaire |

---

## Comment tester (a la main) / Manual test

### Test 1 — page « Modules »
1. Ouvrir l'admin d'un lieu.
2. Menu « Configuration générale » : « Modules » est juste sous « Paramètres ».
3. Cliquer : toutes les cartes de module, par domaine, avec leur compteur.
4. Basculer un interrupteur : la modale s'ouvre, la confirmation recharge la page avec le
   nouvel état.

### Test 2 — tableau de bord
1. Cliquer « Tableau de bord » : plus aucune carte de module.
2. Le tableau « Chiffre d'affaires par journée de service » a trois colonnes (Service en
   cours, Veille, Avant-veille) avec leur date et leurs heures, en heure du lieu.
3. Faire une vente à la caisse, recharger : la colonne « Service en cours » de LaBoutik
   augmente du montant.
4. Une app sans vente sur les trois journées n'a pas de ligne ; la ligne Total est toujours là.
5. Chaque app a un chevron à gauche de son nom. Le détail est replié au chargement.
   Un clic l'ouvre : une ligne par moyen de paiement (espèces, CB, chèque, puis les
   monnaies cashless par leur nom, puis « Plusieurs moyens »). Le montant de l'app est la
   somme de ses moyens. Une case à zéro reste vide. Un second clic referme le détail.
6. Payer un lieu par QR code depuis « Mon compte » : la vente compte dans « Paiements
   QR code / NFC », pas dans « Autre ».
7. Ligne « Clôture J (chiffre figé) » : « pas encore » sous le service en cours. Faire
   une clôture J à l'heure automatique, revenir le lendemain : sous « Veille », le
   montant de la J et « ✓ identique au calcul ». Faire une J à la main à 23 h puis
   laisser la J automatique : les deux s'additionnent (« 2 clôtures »). Cliquer
   « Clôture : … » : un nouvel onglet s'ouvre ; une seule J ouvre sa fiche, plusieurs
   ouvrent la liste filtrée sur elles.
   Un soir sans vente : la J suivante couvre deux journées (« Clôture : ven 11 Déc –
   sam 12 Déc »), et elle est quand même comparée.
8. Afficher deux fois le tableau de bord : le second affichage ne recalcule que la
   journée en cours (voir le nombre de requêtes dans la barre de débogage).
9. « Prochains événements » : au plus 3, du plus proche au plus lointain, avec
   « N / jauge places » et le montant encaissé.
10. « Soldes de vos monnaies » : une ligne par monnaie du lieu détenue par quelqu'un.
    Recharger une carte anonyme de 10 € en caisse : « Cartes anonymes » et le total
    augmentent de 10 €. Payer avec : la carte baisse, le portefeuille du lieu monte
    d'autant, le total ne bouge pas.
11. Dessous, la boîte « Monnaie fédérée (FED) » : « Prochain versement » = le FED du
    portefeuille du lieu chez Fedow ; « Versement précédent » = le dernier virement
    reçu (« Aucun versement reçu pour l'instant » sinon). Couper Fedow
    (`docker stop fedow_django`), attendre une minute, recharger : « solde
    indisponible », le reste de la page s'affiche ; pendant cette minute, recharger
    n'appelle plus Fedow.
12. Éteindre le module fédération : la boîte FED disparaît. Éteindre le module monnaie
    locale : la section des monnaies du lieu disparaît. Lieu legacy (V1) : seule la
    boîte FED, si la fédération est allumée.
13. Éteindre le module billetterie : « Prochains événements » disparaît.

### Test 3 — cohérence avec la comptabilité
- La ligne « Clôture J » le montre directement : « ✓ identique au calcul » sous la
  veille et l'avant-veille. Un « ⚠ écart » veut dire que le tableau de bord et la
  clôture ne voient pas les mêmes ventes : à regarder.
- Automatique : `test_chaque_cloture_j_du_lieu_egale_le_calcul_du_tableau_de_bord`
  compare chaque J du lieu `lespass` au calcul du tableau de bord sur ses bornes.

### Verifs DB / Playwright
- `pytest tests/pytest/test_admin_tableau_de_bord_chiffres.py tests/pytest/test_admin_tableau_de_bord.py tests/pytest/test_bascule_vers_v2.py tests/pytest/test_verrou_moteur_legacy.py`
- Banc rapide (base de dev, transaction annulée) : voir l'en-tête de
  `benchmark/scripts/banc_tableau_de_bord.py`.
- Pas de test Playwright : le clic sur le chevron (Alpine.js) est vérifié à la main
  seulement. pytest vérifie l'état replié au chargement.
