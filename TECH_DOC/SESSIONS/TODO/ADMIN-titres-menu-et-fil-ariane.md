# Admin : le même titre dans le menu et dans le fil d'Ariane

**Statut :** solution validée et **codée le 2026-12-22**
(`CHANGELOG/2026-12-22-titres-menu-et-fil-ariane.md`). « Codes comptables » garde son titre :
l'entrée « Plan comptable » du menu ouvre une autre page, la balance.
Le champ « Catégorie de caisse » est devenu « Catégorie de produit » (`BaseBillet/0265`).
**Doc :** neuf pages corrigées et 50 captures refaites, publiées le 2026-12-22.
**Reste :** mettre en production, et traduire « Carrousels » et « Initiatives » en anglais.

## Le besoin
Dans l'admin, une page porte souvent deux noms : un dans le menu, un autre dans le fil d'Ariane.
Exemple : le menu dit « Cartes NFC », le fil d'Ariane dit « Carte cashlesss ».

## La cause
- Le titre du menu est écrit à la main dans `_construire_sections_modules()`
  (`Administration/admin/dashboard.py`).
- Le fil d'Ariane lit le `verbose_name_plural` du modèle (`header_title`, dans Unfold).

## Déjà fait
`Administration/admin/dashboard.py`, module Caisse : `_("POS categories")` est devenu
`_("Product categories")`. Le menu affiche « Catégories de produits », comme le fil d'Ariane.
Le texte était déjà traduit en français et en anglais. Il n'y a pas encore de fichier CHANGELOG.

## Les 29 écarts restants

| Module | Menu | Fil d'Ariane | Modèle |
|---|---|---|---|
| Configuration générale | Comptes utilisateur·ice | Utilisateur·ices | `HumanUser` |
| Configuration générale | Rapports et alertes | Envoi des rapports | `ConfigurationDesRapports` |
| Adhésion | Adhésion / Pass | Adhésion / Abonnement / Pass | `Membership` |
| Agenda | Carrousel | Carrousels | `Carrousel` |
| Agenda | Adresses | Adresses postales | `PostalAddress` |
| Agenda | Réservations | Reservations (sans accent) | `Reservation` |
| Agenda | Application de Scan | Scan apps | `ScanApp` |
| Fédération | Options | Options de fédération | `FederationConfiguration` |
| Fédération | Espaces | Espaces fédérés | `FederatedPlace` |
| Caisse | Paramètres de caisse | Configuration LaBoutik | `LaboutikConfiguration` |
| Caisse | Historique du fond de caisse | Historiques du fond de caisse | `HistoriqueFondDeCaisse` |
| Monnaies | Monnaies et tokens | Actifs | `Asset` |
| Monnaies | Réseaux de monnaie | Fédérations | `Federation` |
| Monnaies | Cartes NFC | Carte cashlesss (trois « s ») | `CarteCashless` |
| Tireuses | Historique des tirages | Historique des tireuses | `HistoriqueTireuse` |
| Kiosque | Paiements | Payments intents | `PaymentsIntent` |
| Ressources | Produit ressources | Produits de ressources | `ResourceProduct` |
| Ressources | Période d'ouverture | Ouvertures hebdomadaires | `WeeklyOpening` |
| Ressources | Réservations de ressources | Réservations | `Booking` |
| Ventes | Rapport des ventes | Clôtures de caisse | `ClotureCaisse` |
| Ventes | Plan comptable | Codes comptables | `CompteComptable` |
| Financement participatif | Configuration | Crowd config | `CrowdConfig` |
| Financement participatif | Initiative | Initiatives | `Initiative` |
| Newsletter | Serveur Ghost | Ghost config | `GhostConfig` |
| Newsletter | Brevo | Paramètre Brevo | `BrevoConfig` |
| Réseaux sociaux | Configuration | Configuration des réseaux sociaux | `ConfigurationReseauxSociaux` |
| Configuration racine | En attente de configuration | Paramètres | `WaitingConfiguration` |
| Configuration racine | Tenants | Clients | `Client` |
| Configuration racine | Domaines iframe autorisés | Root configuration | `RootConfiguration` |

## La solution proposée
1. **Le fil d'Ariane reprend le titre du menu.** Le changement se fait dans
   `fil_ariane_par_module` (`Administration/templatetags/tb_admin.py`), qui remplace déjà le nom
   de l'application par celui du module. On y remplace aussi le titre de l'entrée « liste » par
   celui de la page du menu qui a le même lien.
2. **Trois titres de menu passent au pluriel** : « Carrousels », « Initiatives », « Produits de
   ressources ».
3. **Un test** parcourt le menu et échoue si une page a un autre titre dans le fil d'Ariane.

Aucune migration pour les titres. Un futur renommage dans le menu suivra tout seul.

**Écarté :** corriger les `verbose_name` des modèles. Il faudrait des migrations dans une dizaine
d'applications, et les deux textes pourraient diverger à nouveau.

## À savoir
- `_module_du_chemin` ignore les sections sans domaine : Configuration générale, Ventes et
  comptabilité, Configuration racine. `fil_ariane_par_module` sort donc plus tôt pour ces pages.
  Il faut y remplacer le titre aussi, sinon sept écarts restent.
- Les boutons et les messages de Django (« Ajouter carte cashless ») gardent le nom du modèle.
- « Bilan des heures » (Bénévolat) n'est pas un écart : cette page a son propre titre.

## Pas vérifié
- Les écarts viennent d'un script qui compare le menu et les modèles, avec tous les modules
  allumés. Ils n'ont pas été contrôlés un par un dans le navigateur.
- Les menus propres aux lieux encore sur l'ancien moteur (`moteur_legacy`) n'ont pas été comparés.

## Pour finir le chantier
CHANGELOG, capture d'écran et page de doc, en une seule fois avec le renommage déjà fait.
