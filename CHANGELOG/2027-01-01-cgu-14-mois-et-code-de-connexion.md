# Pages légales : 14 mois, code de connexion et nom de la coopérative / Legal pages: 14 months, login code and cooperative name

**Date :** 2027-01-01
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/cgu-cgv

## Resume / Summary
**Quoi / What :** les CGU du site annoncent le même délai partout : le prélèvement sur un portefeuille inutilisé commence après 14 mois sans opération. Elles parlent aussi d'un code de connexion, et non plus d'un lien. Les pages légales nomment la Coopérative Code Commun. Les soldes récupérés sont partagés avec le lieu d'origine, selon ce que décide l'assemblée générale. / The site terms now give one delay everywhere: the fee on an unused wallet starts after 14 months without activity. They also mention a login code instead of a link. The legal pages name the Coopérative Code Commun. Recovered balances are shared with the original venue, as decided by the general assembly.
**Pourquoi / Why :** le texte disait « plus d'un an » puis « douze mois », et la doc « 14 mois ». La connexion se fait avec un code à 6 chiffres reçu par e-mail. / The text said "more than a year" then "twelve months", while the docs said "14 months". Login uses a 6-digit code sent by email.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `seo/templates/seo/legal/cgu.html` | « 14 mois » aux deux endroits, « code de connexion », nom de la coopérative, partage des soldes récupérés |
| `seo/templates/seo/legal/mentions_legales.html` | Nom de la coopérative (phrase d'introduction et raison sociale) |
| `seo/templates/seo/legal/confidentialite.html` | Nom de la coopérative |
| `pages/fixtures/site_tibillet/legal/` | Les trois mêmes textes, pour le site TiBillet dans le CMS |
| `seo/views_legal.py` | Date de mise à jour des trois pages : 1er janvier 2027. Nom de la coopérative dans la description des mentions légales (texte traduisible modifié) |

### Documentation

Les conditions générales indiquent 14 mois partout et parlent d'un code de connexion. Les pages sur les remboursements, la recharge et les tarifs précisent que seul l'argent rechargé en ligne est concerné, et qu'il est partagé avec le lieu d'origine. La page des statuts donne le lien vers le document.
/ The terms now say 14 months everywhere and mention a login code. Pages about refunds, top-ups and pricing state that only money topped up online is concerned, and that it is shared with the original venue. The bylaws page links to the document.

---

## Comment tester (a la main) / Manual test
### Test 1 : les CGU du site
1. Ouvrir `/cgu/` sur le domaine racine.
2. En haut : « Dernière mise à jour : 1er janvier 2027 ».
3. Section 4 : « nous vous envoyons un code de connexion par e-mail ».
4. Section 9 : « 14 mois » apparaît deux fois, « douze mois » et « plus d'un an » n'apparaissent plus.

### Test 2 : le nom de la coopérative
1. Ouvrir `/cgu/`, `/mentions-legales/` et `/confidentialite/`.
2. Le nom affiché est « Coopérative Code Commun ». « SCIC TiBillet COOP » n'apparaît plus.
3. Section 9 des CGU : « partagées avec le lieu d'origine ».

### Traductions
Un texte traduisible a changé dans `seo/views_legal.py` : lancer le workflow i18n.

### Point a verifier par la cooperative
Les CGU prévoient de prévenir par e-mail les titulaires d'un compte en cas de changement important.
