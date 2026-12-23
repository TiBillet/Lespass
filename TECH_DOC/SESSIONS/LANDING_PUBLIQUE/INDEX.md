# LANDING_PUBLIQUE — Hub du site racine (tibillet.coop)

> **Objet :** tout ce qui est servi sur le domaine racine `tibillet.coop` : landing, pages
> fonctionnalités, explorer, wizard d'onboarding, appairage des terminaux, guichet SSO.

**Statut :** repris le 2026-12-22, après la fusion d'OTP. Architecture validée par le
mainteneur, relue par Fable sans point bloquant ; chantier 01 : fait et commité.
Étape 2 (contenu) : faite le 2026-12-23. Suite : [MISE-EN-PROD.md](MISE-EN-PROD.md).

---

## Documents

| Document | Contenu | Statut |
|---|---|---|
| [AUDIT-SEO.md](AUDIT-SEO.md) | Audit SEO du site public (landing, features, explorer, sitemaps). | Fait (2026-07-17) |
| [SPEC.md](SPEC.md) | Spec : la landing devient un lieu comme les autres, le guichet SSO part sur `auth.<DOMAIN>`, les pages passent dans le CMS. | Validée et relue le 2026-12-22 ; O1 tranchée : CMS en français seul, multilingue plus tard |
| [CHANTIER-01-code-sans-effet.md](CHANTIER-01-code-sans-effet.md) | Étape 1 : catégorie, wizard, explorer, sitemaps, appairage, briques, commande de bascule. | Fait le 2026-12-22 |
| [MISE-EN-PROD.md](MISE-EN-PROD.md) | La procédure de mise en prod, étape par étape, avec les contrôles et le retour arrière. | À dérouler |

---

## En une phrase

Un vrai lieu, de catégorie `LANDING`, reprend les domaines de la racine ; le schéma `public`
garde les tables partagées et ne sert plus que le guichet, sur `auth.<DOMAIN>`.

## Ajouter un chantier

Créer `CHANTIER-NN-<slug>.md` dans ce dossier et l'ajouter au tableau des documents.
