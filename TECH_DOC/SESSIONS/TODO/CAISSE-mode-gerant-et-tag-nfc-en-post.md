# Caisse — Mode gérant à deux niveaux, et tag NFC jamais dans une URL

> **Status :** idée posée, **spec à écrire** (session dédiée). Rien n'est codé.
> **2026-12-09 :** la partie B (tag NFC jamais dans une URL) est faite autrement : le tag
> ne circule plus du tout, le responsable de caisse est rangé dans la session. Voir
> `TECH_DOC/SESSIONS/RESPONSABLE_CAISSE/CHANTIER-01-ouverture-sans-carte.md`. Les droits
> (dont `edit_mode`) sont maintenant sur `ResponsableCaisse`, pas sur la carte. La partie A
> reste à faire.
> **Date :** 2026-09-28 (constats et décisions du mainteneur en fin de chantier 04-E).
> **Pré-requis :** aucun. Les deux parties se touchent (la carte primaire identifiée
> par la caisse) : les spécifier ensemble, livrer la partie B d'abord ou en même temps.

## A. Mode gérant à deux niveaux (tuile OFFRIR)

### Aujourd'hui (vérifié dans le code)
- `CartePrimaire.edit_mode` (`laboutik/models.py`, « Edit mode ») fait apparaître OFFRIR :
  `laboutik/views.py` `_panier_peut_etre_offert()` (lu en base) ; aussi transmis à
  l'interface (`card_dict["mode_gerant"]`, ~l.287, ~l.2428, ~l.4365) pour les pouvoirs
  d'édition (produits, prix depuis la caisse).
- Le bouton « Paramètres » du bandeau (`laboutik/templates/cotton/header.html` ~l.90,
  `data-dest="parametres"`) n'est branché à rien ; le sous-menu « Paramètres » du menu
  burger (~l.179) est un brouillon (« params 1 », « params 2 »).

### Décisions du mainteneur (2026-09-28)
1. Le mode gérant est un mode **à part**, distinct du mode édition (`edit_mode` ne joue
   plus aucun rôle pour OFFRIR).
2. **Deux booléens** sur `CartePrimaire`, faux par défaut :
   - « mode gérant autorisé » : réglé dans l'**admin**, visible dans la **vue liste** ;
   - « mode gérant activé » : allumé / éteint **à la caisse** (menu Paramètres) ; l'option
     n'apparaît à la caisse que si le mode est autorisé dans l'admin.
3. La tuile OFFRIR (et la garde serveur du moyen « gift ») exige **les deux** booléens.
   Ces booléens ne conditionnent **que** OFFRIR.
4. Menu « Paramètres » de la caisse (bouton `data-dest="parametres"` et entrée du menu
   burger) : l'interrupteur « Mode gérant » + les **infos de la carte primaire**
   (numéro imprimé, points de vente accessibles). **Jamais le tag NFC à l'écran** :
   uniquement le numéro imprimé (`CarteCashless.number`).

### À préciser dans la spec
- Noms des champs, migration, données de démo (`create_test_pos_data` : carte de démo
  autorisée, mode non activé ?).
- Le mode activé reste-t-il allumé après la fermeture de la caisse / une clôture ?
- Tests des fiches 04-D et 04-E à adapter (`_carte_primaire(mode_gerant=...)` pose
  aujourd'hui `edit_mode`).

## B. Le tag NFC ne circule jamais dans une URL (POST ou session uniquement)

### Constat (2026-09-28)
Le tag NFC sert d'identifiant : celui de la **carte primaire** donne l'accès aux points
de vente, le mode édition (et bientôt OFFRIR) ; celui d'une **carte client** permet de
payer avec son solde (avec, en plus, une session de terminal connectée).

- **Carte primaire** : `tag_id_cm` est dans les chaînes de requête de la navigation de
  la caisse : 8 liens dans les gabarits (`cotton/header.html`, `views/tables.html`,
  `partial/hx_choose_pv.html`, `partial/_hdr_retour_zone.html`…), 4 fichiers JS, 5 vues
  qui le lisent en `GET`. Cinq liens sont des `href` ou des `hx-push-url` : le tag
  s'affiche dans la **barre d'adresse** et reste dans l'**historique du navigateur**.
- **Carte client** : « Check carte → Recharger »
  (`partial/hx_card_recharge.html`, 5 `hx-get … ?tag_id=`, lu en `GET`
  `laboutik/views.py` ~l.10434).
- **Logs** : le format nginx de prod (`nginx_prod/lespass_bascule.conf`, `log_format
  tibillet`) enregistre `$request_uri` (chaîne de requête comprise) et le `Referer` : les
  tags finissent dans les **logs d'accès**.

### Inventaire mis à jour (2026-11-30)
Relevé au moment où les autres fuites du tag (écrans, admin, logs) ont été corrigées
(`CHANGELOG/2026-11-30-identifiant-nfc-secret-admin.md`). Seules les URL restent.

| Où | Ce qui passe dans l'URL |
|---|---|
| `laboutik/templates/cotton/header.html` (l.21, 87, 137, 167, 184) | `?tag_id_cm=` : `href`, `onclick` `window.location`, `hx-get` |
| `laboutik/templates/laboutik/views/tables.html` (2), `partial/hx_choose_pv.html` (1), `partial/_hdr_retour_zone.html` (1) | `?tag_id_cm=` |
| `laboutik/static/js/articles.js:285` | `URLSearchParams({uuid_pv, tag_id_cm})` |
| `laboutik/views.py:3626` | `?tag_id_cm=` construit côté serveur (redirection) |
| `laboutik/templates/laboutik/partial/hx_card_recharge.html` (7 `hx-get`) | `?tag_id=` de la **carte client** |
| `laboutik/templates/laboutik/partial/hx_complement_paiement.html:146` | `?tag_id_carte1=` de la **carte client** (bouton « 2ᵉ carte ») |

Vues qui le lisent en `GET` : `laboutik/views.py` l.3649, 4718, 4752, 6196, 12183
(`tag_id_carte1`), 14052 (`tag_id` client), 14116. Tests E2E qui ouvrent la caisse
avec `?tag_id_cm=` : 3 fichiers dans `tests/e2e/`.

### Piste
- Après le scan de la carte primaire, la garder **côté serveur dans la session Django**
  (uuid de la `CartePrimaire`) ; les vues la lisent en session, `tag_id_cm` disparaît des
  URL, des formulaires et du JS.
- Le tag d'une carte client ne passe que dans le **corps d'un POST**.
- Données déjà en base : les wallets créés par la caisse s'appelaient
  « Wallet carte <tag NFC> » (`laboutik/views.py`, `obtenir_wallet_carte_depuis_fedow`, corrigé
  le 2026-11-30 pour les nouveaux). Les anciens gardent le tag dans leur nom (7 en dev) :
  migration de données à prévoir (renommer avec `CarteCashless.number`).
- Nettoyer les logs existants ; vérifier les autres journaux (Sentry, logs applicatifs
  `logger.info` qui écrivent un tag).
- Toucher : navigation, toutes les vues de paiement (`tag_id_cm`, `tag_id`), JS de lecture
  NFC (`nfc.js`, `SendTagIdAndSubmit`), fixtures E2E (`pos_page` ouvre la caisse avec
  `?tag_id_cm=`).
