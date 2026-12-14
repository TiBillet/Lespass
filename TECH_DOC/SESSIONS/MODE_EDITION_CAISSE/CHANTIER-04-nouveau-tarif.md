# Chantier 04 — Créer un tarif depuis le panneau article

**Hub :** [INDEX.md](INDEX.md). **Prérequis :** chantier 01.
**Migration :** Non.

/ Chantier 04 — Create a price from the article panel.

## Décision du mainteneur (2026-12-13)

| # | Décision |
|---|---|
| D18 | Créer un tarif depuis la caisse, **simplement** : un montant en euros et « prix libre » oui/non. L'écran dit que le reste se fait dans l'administration. |

## Ce que voit le gérant

Panneau article, écran « Tarifs » : sous la liste des tarifs, un cadre pointillé
« Nouveau tarif » : montant (€), case « Prix libre » (le montant saisi devient le minimum),
bouton « Ajouter ». Un texte d'aide : nom du tarif, points ou temps, vente au poids,
contenance, réservé aux adhérents, archivage → administration.

## Serveur

- POST `/laboutik/article-panel/<uuid>/tarifs/` → `ArticlePanelViewSet.tarif_creer` (garde
  mode gérant).
- `PanneauArticleNouveauTarifSerializer` hérite de `PanneauArticleTarifSerializer` (même champ
  `prix` : virgule acceptée, 2 décimales, 0 à 9999,99) et ajoute `free_price`.
- Le tarif créé : `name` fabriqué (« 3,50 € » ou « Prix libre »), en euros (`asset` vide,
  `non_fiduciaire=False`), publié, sans poids ni contenance, `order` = plus grand + 1. C'est
  exactement ce que `_tarifs_vendables_a_la_caisse()` vend : il apparaît sur la tuile.
- Erreur : 200 avec l'écran, le cadre « Nouveau tarif » en rouge, aucun tarif créé.

Le nom est fabriqué parce que `Price.name` est obligatoire et que le mainteneur voulait deux
champs seulement. Un nom choisi se donne dans l'administration.

## Article vendu au poids ou au volume (2026-12-13)

- Un nouveau tarif est au poids ou au volume (`poids_mesure=True`) si l'article est un fût
  (`Product.FUT`, toujours au volume, comme `FutProductAdmin.save_related`) ou s'il a déjà un
  tarif au poids ou au volume (`_l_article_se_vend_au_poids_ou_au_volume`). Le serveur le
  décide, pas le formulaire.
- Unité : celle du stock (CL → « /L », sinon « /kg »), même règle que la tuile.
- Écran : « Nouveau tarif €/L » (ou €/kg), « le client paie la quantité servie », pas de case
  « Prix libre ». Nom fabriqué : « 15,00 €/L ».
- Prix libre forcé par un POST : refusé, comme l'admin (`PriceInlineChangeForm.clean` : poids
  et prix libre s'excluent). Pas de contenance : l'admin l'interdit aussi avec le poids.
- Le tarif créé passe par le même calcul de vente que ceux de l'admin
  (`_montant_poids_mesure_en_centimes`) : 25 cl à 15 €/L = 3,75 € (test).

## Adhésions : jamais depuis la caisse

(2026-12-13, chantier 06) Couvert maintenant par la garde centrale du panneau
(`ArticlePanelViewSet.initial`) : l'écran Tarifs n'existe que pour un article de vente. La
protection propre à `tarif_creer` est retirée.

Le tarif publié d'une adhésion est aussi vendu sur la page des adhésions du site, et il lui
faut une durée (`subscription_type`) que la caisse ne demande pas. Pour une adhésion, l'écran
n'a pas de formulaire « Nouveau tarif » et renvoie à l'administration ; un POST forgé est
refusé (`_un_tarif_peut_etre_cree_depuis_la_caisse`).

## Montant entre 0 et 1 €

Réglé par le chantier 06 (D27) : l'admin n'impose ce minimum de Stripe qu'à un produit
vendu en ligne. La caisse n'a pas de limite.

## Tests

pytest `tests/pytest/test_panneau_article_mode_gerant.py` : tarif fixe (nom, ordre, vendable
en caisse, rechargement), prix libre, montant illisible refusé, aide « administration »,
403 hors mode gérant ; au litre (écran €/L sans prix libre, tarif au volume vendable, calcul
25 cl = 3,75 €), prix libre au volume refusé, fût sans tarif ; adhésion refusée.
Mutations vues échouer : `free_price`, `poids_mesure`, le fût, le refus du prix libre au
volume, la case cachée, l'ordre, la garde mode gérant, la validation du montant, l'adhésion.
