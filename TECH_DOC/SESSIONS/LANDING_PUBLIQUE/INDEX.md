# LANDING_PUBLIQUE — Hub du site racine (tibillet.coop)

> **Objet :** tout ce qui est servi sur le domaine racine `tibillet.coop` : landing, pages
> fonctionnalités, explorer, wizard d'onboarding, appairage des terminaux, guichet SSO.

**Statut :** chantier 01 étudié et relu le 2026-11-29. **À reprendre après la fusion du
chantier OTP** (guichet SSO sur le domaine racine).

---

## Documents

| Document | Contenu | Statut |
|---|---|---|
| [AUDIT-SEO.md](AUDIT-SEO.md) | Audit SEO du site public (landing, features, explorer, sitemaps). | Fait (2026-07-17) |
| [SPEC.md](SPEC.md) | Chantier 01 : ne plus servir de pages depuis le schéma `public`, tout passer sur un tenant de catégorie `LANDING`. Inventaire, proposition, liste des fichiers, déploiement, décisions D1 à D10. | Étude relue, décisions à trancher |

---

## En une phrase

Le schéma `public` garde les tables partagées mais ne sert plus de pages : un tenant
`LANDING` reprend les domaines de la racine, donc aucune URL externe ne change.

## Ajouter un chantier

Créer `CHANTIER-NN-<slug>.md` dans ce dossier et l'ajouter au tableau des documents.
