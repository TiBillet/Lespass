# LANDING_PUBLIQUE — Hub du site racine (tibillet.coop)

> **Objet :** tout ce qui est servi sur le domaine racine `tibillet.coop` : landing, pages
> fonctionnalités, explorer, wizard d'onboarding, appairage des terminaux, guichet SSO.

**Statut :** repris le 2026-12-22, après la fusion d'OTP. Architecture validée par le
mainteneur ; relecture Fable en cours ; rien n'est codé.

---

## Documents

| Document | Contenu | Statut |
|---|---|---|
| [AUDIT-SEO.md](AUDIT-SEO.md) | Audit SEO du site public (landing, features, explorer, sitemaps). | Fait (2026-07-17) |
| [SPEC.md](SPEC.md) | Chantier 01 : la landing devient un lieu comme les autres, le guichet SSO part sur `auth.<DOMAIN>`, les pages passent dans le CMS. | Validée le 2026-12-22, relecture en cours |

---

## En une phrase

Un vrai lieu, de catégorie `LANDING`, reprend les domaines de la racine ; le schéma `public`
garde les tables partagées et ne sert plus que le guichet, sur `auth.<DOMAIN>`.

## Ajouter un chantier

Créer `CHANTIER-NN-<slug>.md` dans ce dossier et l'ajouter au tableau des documents.
