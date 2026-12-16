# Un texte de mail d'adhésion par produit / Membership mail text per product

**Date :** 2026-12-16
**Migration :** Oui — `BaseBillet/migrations/0260_texte_mail_adhesion_par_produit.py` (`AddField` nullable sur `Product`, `AlterField` du texte d'aide sur `Configuration`). `manage.py migrate`.
**Documentation :** https://doc.tibillet.coop/docs/creer-un-produit-adhesion

## Resume / Summary
**Quoi / What :** chaque produit d'adhésion peut avoir son propre texte dans le mail de confirmation (champ **Texte du mail d'adhésion** de la fiche produit). S'il est rempli, il remplace le texte du lieu (**Paramètres › Personnalisation › Texte supplémentaire dans le mail d'adhésion**). Vide, c'est le texte du lieu qui part. Le texte d'aide du champ renvoie, par un lien, vers la configuration générale.
Les champs **Texte personnalisé pour le bouton d'adhésion du produit** et **Lien vers les mentions légales** ne s'affichent plus sur la fiche d'un produit billet : seules les pages d'adhésion les lisent.
/ Each membership product can have its own text in the confirmation mail. When set, it replaces the venue text; when empty, the venue text is sent. The membership button text and terms link fields are no longer shown on ticket products: only membership pages read them.
**Pourquoi / Why :** issue #381. Un lieu qui propose plusieurs adhésions (association, AMAP, coopérative) veut des consignes différentes pour chacune. Contribution de Nassim Fizazi (PR #542), reprise et mise aux règles du projet.
/ Issue #381: venues with several memberships want different instructions for each. Contribution from PR #542, reworked to the project rules.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py` | Nouveau champ `Product.additional_text_in_membership_mail` ; texte d'aide de `Configuration.additional_text_in_membership_mail` en français, qui annonce le remplacement |
| `BaseBillet/migrations/0260_texte_mail_adhesion_par_produit.py` | Migration du champ et du texte d'aide |
| `BaseBillet/tasks.py` | `context_for_membership_email()` : texte du produit, sinon texte du lieu (`main_text_2`) |
| `Administration/admin/products.py` | `ProductAdmin.fieldsets` (base, et donc billets) sans `validate_button_text` ni `legal_link` ; `MembershipProductAdmin.fieldsets` garde ces deux champs et ajoute le texte du mail |
| `tests/pytest/test_mail_adhesion_texte_par_produit.py` | Nouveau : le texte du produit remplace celui du lieu ; sans texte produit, celui du lieu part |

### Captures / Screenshots
![Fiche d'un produit d'adhésion : le champ Texte du mail d'adhésion et son texte d'aide](images/2026-12-16-texte-mail-adhesion-par-produit/01-fiche-produit-adhesion.jpg)
![Paramètres, onglet Personnalisation : le texte du lieu annonce qu'un texte de produit le remplace](images/2026-12-16-texte-mail-adhesion-par-produit/02-configuration-texte-du-lieu.jpg)

### Documentation

Nouveau champ **Texte du mail d'adhésion** décrit dans la fiche du produit, et la page Paramètres précise qu'un texte de produit remplace celui du lieu. La page des billets ne cite plus les deux champs réservés aux adhésions.
/ New "Membership mail text" field documented on the product page; the Settings page says a product text replaces the venue text. The ticket page no longer lists the two membership-only fields.

Pages mises à jour le 2026-12-16 (EmDash), avant la mise en production :
- `creer-un-produit-adhesion` : puce **Texte du mail d'adhésion** (avec un lien vers les Paramètres) et capture du champ (`01-fiche-produit-adhesion.jpg`).
- `parametrer-lespass-informations-generales` : la puce **Texte supplémentaire dans le mail d'adhésion** dit qu'un texte de produit la remplace, avec un lien vers la page des adhésions.
- `creer-un-billet-de-a-a-z` : puces **Texte personnalisé pour le bouton d'adhésion du produit** et **Lien vers les mentions légales** retirées. La seconde était fausse : la case à cocher n'existe que sur le formulaire d'adhésion. La capture du formulaire de billet reste juste : elle s'arrête à **Description longue**, au-dessus des deux champs retirés.

---

## Comment tester (a la main) / Manual test
### Test 1 — le texte du produit remplace celui du lieu
1. **Paramètres › Personnalisation** : écrire « Texte du lieu » dans **Texte supplémentaire dans le mail d'adhésion**, enregistrer.
2. **Adhésion, abonnement et pass › Produit d'adhésions** : ouvrir un produit, écrire « Texte du produit » dans **Texte du mail d'adhésion**, enregistrer.
3. Prendre cette adhésion (en ligne ou à la caisse).
4. Le mail de confirmation contient « Texte du produit », et pas « Texte du lieu ».

### Test 2 — sans texte produit, le texte du lieu part
1. Vider **Texte du mail d'adhésion** sur le produit, enregistrer.
2. Prendre l'adhésion : le mail contient « Texte du lieu ».

### Test 3 — les champs d'adhésion n'existent que pour les adhésions
1. Ouvrir un produit billet, un pass, un article de caisse : **Texte du mail d'adhésion**, **Texte personnalisé pour le bouton d'adhésion du produit** et **Lien vers les mentions légales** n'apparaissent pas.
2. Ouvrir un produit d'adhésion : les trois champs sont là.
3. Dans le texte d'aide du champ **Texte du mail d'adhésion**, le lien **configuration générale** (souligné) ouvre les Paramètres dans un nouvel onglet.

### Test automatique
```bash
docker exec lespass_django poetry run pytest tests/pytest/test_mail_adhesion_texte_par_produit.py -q
```
