# Le même titre dans le menu et dans le fil d'Ariane / Same title in the menu and the breadcrumb

**Date :** 2026-12-22
**Migration :** Oui — `BaseBillet/0265_libelle_categorie_de_produit` (`migrate_schemas`), libellé seul, aucun changement en base / label only
**Documentation :** https://doc.tibillet.coop/docs/creer-des-categories-darticles

## Résumé / Summary

**Quoi / What :** Dans l'admin, le fil d'Ariane d'une liste reprend le titre du menu. Exemple : « Cartes NFC » aux deux endroits, au lieu de « Carte cashlesss » dans le fil d'Ariane. Quatre titres du menu changent : « Catégories de produits » (avant « Catégories caisse »), « Carrousels », « Produits de ressources » et « Initiatives ». / In the admin, a list's breadcrumb now uses the menu title. Four menu titles change: "Product categories", "Carrousels", "Resource products" and "Initiatives".

Sur la fiche d'un article, le champ « Catégorie de caisse » devient « Catégorie de produit ». / On a product page, the "POS category" field becomes "Product category".

**Pourquoi / Why :** Une même page portait souvent deux noms. / One page often had two names.

### Fichiers modifiés / Modified files

| Fichier / File | Changement / Change |
|---|---|
| `Administration/templatetags/tb_admin.py` | `_avec_les_titres_du_menu` : le titre du menu remplace celui du modèle, pour les pages avec ou sans module |
| `Administration/admin/dashboard.py` | Quatre titres de menu |
| `BaseBillet/models.py`, migration `0265` | Libellé de `Product.categorie_pos` |
| `laboutik/plan_comptable.py` | Deux messages d'erreur : « catégorie de produit » |
| `TECH_DOC/SKILLS/unfold/SKILL.md` | Règle « Une page, un seul nom : celui du menu » |
| `tests/pytest/test_admin_fil_ariane_et_rail.py` | Compare le menu et le fil d'Ariane, tous les modules allumés |

### Captures / Screenshots

![Le fil d'Ariane de la liste des cartes affiche « Cartes NFC », comme le menu](images/2026-12-22-titres-menu-et-fil-ariane/01-cartes-nfc.jpg)

### Documentation

Neuf pages citent les nouveaux titres du menu : « Catégories de produits », « Carrousels », « Produits de ressources », « Initiatives » et « Options ».
/ Nine pages use the new menu titles.

Les captures qui montraient les anciens titres sont refaites : 50 images, sur 32 pages. Tout est publié depuis le 2026-12-22, avant la mise en production.
/ 50 screenshots redone on 32 pages. All published on 2026-12-22, before the production release.

Pages au texte corrigé / Pages with updated text: `creer-des-categories-darticles`, `creer-des-articles`, `un-plan-comptable`, `remontee-des-ventes-et-articles`, `reservation-de-ressources`, `creer-une-ressource-a-reserver`, `creer-et-gerer-vos-evenements`, `budgets-contributifs`, `proposer-a-vos-utilisateur-rices-de-suggerer-des-evenements`.

### À savoir / Notes

- « Codes comptables » garde son titre : l'entrée « Plan comptable » du menu ouvre une autre page, la balance. / "Codes comptables" keeps its title: the menu entry opens another page, the trial balance.
- Les boutons et messages de Django (« Ajouter carte cashless ») gardent le nom du modèle. / Django buttons and messages keep the model name.
- « Carrousels » et « Initiatives » sont de nouveaux textes à traduire en anglais. / Two new strings need an English translation.

---

## Comment tester (à la main) / Manual test

1. Monnaies, « Cartes NFC » : le fil d'Ariane finit par « Cartes NFC ».
2. Configuration générale, « Comptes utilisateur·ice » : même titre dans le fil d'Ariane.
3. Ouvrir la fiche d'une adresse : le fil d'Ariane affiche « Agenda et Billetterie > Adresses > (nom de l'adresse) ».
