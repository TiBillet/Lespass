# OPENBADGE — Pictos des groupes, et demande de reconnaissance sur les pages publiques

> **Status :** idées, spec à écrire. Aucun code écrit.
> **Pré-requis :** aucun.
> **Origine :** notes de relecture de Benoît sur la page de doc « Groupes et reconnaissance »
> (https://doc.tibillet.coop/docs/badges-et-valorisation), retirées de la page le 2027-01-01.
> **Hub de l'app :** [`../OPENBADGE/INDEX.md`](../OPENBADGE/INDEX.md)

À l'écran, un `Badge` s'appelle « groupe » et une `DemandeDeBadge` « demande de
reconnaissance ». Le code garde le mot « badge ».

## Idée 1 — Un picto à la place de la pastille de couleur

Benoît : « Est-ce que le FALC nous invite pas à mettre un picto représentant l'accès ou le
savoir faire plutôt qu'une couleur - tout en conservant la légende pour la précision ? une
clé pour ceux qui ouvrent, couteau fourchette pour les cuisto·tte·s, tournevis-outils pour
les machines, etc. »

**Aujourd'hui :** un groupe a une couleur (`Badge.couleur`, `openbadge/models.py`) et pas de
picto. La pastille est affichée à trois endroits :
- le planning public, après chaque prénom (`booking/templates/booking/benevolat/partials/besoin.html`),
  avec la légende sous le tableau (`partials/zone.html`) ;
- « Mon compte → Mes groupes » (`openbadge/templates/openbadge/partials/mes_badges.html`) ;
- la liste des groupes dans l'admin (`Administration/admin/openbadge.py`, colonne `pastille`).

**À décider :**
- le picto remplace la couleur, ou s'y ajoute (un picto coloré) ;
- le choix du picto : une liste courte proposée par TiBillet, ou un choix libre ;
- ce qu'on affiche pour un groupe sans picto (les groupes déjà créés).

## Idée 2 — Demander une reconnaissance depuis les pages publiques

Benoît : « Trouver le moyen d'intégrer ces boutons aux interfaces publiques concernées. Les
réza de ressources pour les reconnaissances techniques, les agendas bénévoles pour les
demandes de reconnaissances "ouvrir le lieu", "cuisiner" etc. Les bénévoles pour la plupart
ne vont pas sur leur espace perso - et ignore jusqu'à son existence ! »

**Aujourd'hui :** le bouton « Demander la reconnaissance » n'existe que dans « Mon compte →
Mes groupes » (`MyAccount.openbadges` et `MyAccount.demander_openbadge`, `BaseBillet/views.py`).
Le bouton est un partial à part (`openbadge/partials/bouton_de_demande.html`) : il peut être
inclus ailleurs.

**Pages visées :** le planning public des bénévoles, et la page d'une ressource à réserver.

**À décider :**
- quels groupes proposer sur quelle page. Le lien `badges_a_donner` d'un planning, d'une tâche
  ou d'une ressource dit quels groupes cette fiche DONNE, pas lesquels on peut y DEMANDER ;
- ce que voit une personne non connectée (une demande a besoin d'un compte).
