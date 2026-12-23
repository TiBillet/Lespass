"""
Les fiches de fonctionnalités du site de TiBillet : une fiche = une page du CMS.
/ TiBillet website feature sheets: one sheet = one CMS page.

LOCALISATION : pages/fixtures/site_tibillet/fiches.py

Lu par : pages/management/commands/charger_site_tibillet.py

L'ordre de la liste est l'ordre d'affichage sur la page /features/.
Les textes sont en français seul : le CMS n'a qu'une langue.
/ List order is display order. French only: the CMS has a single language.

Contenu d'une fiche / One sheet holds:
    slug             adresse de la page. Les dix premiers slugs sont ceux des anciennes
                     fiches : ne pas les changer, /features/<slug>/ y renvoie.
    titre            titre de la page et de la carte
    accroche         phrase sous le titre, dans la bannière
    introduction     premier paragraphe
    meta_title       balise <title>, 70 caractères au plus, sans « TiBillet » : le site
                     ajoute le nom du lieu à la fin
    meta_description texte des moteurs de recherche ET de la carte sur /features/
    documentation    page de doc.tibillet.coop
    sections         liste de (titre, texte, capture). La capture est un fichier du
                     dossier captures/, ou None quand il n'y a pas d'image.
"""

FICHES = [
    {
        "slug": "adhesions",
        "titre": "Adhésions et abonnements",
        "accroche": "Gérez vos membres et vos abonnements, sans tableur.",
        "introduction": (
            "TiBillet gère les adhésions de votre association et les abonnements "
            "récurrents. Chaque membre a une fiche, un statut à jour, et accède "
            "automatiquement à ses avantages : tarifs réduits, accès réservés, "
            "monnaie cadeau. Les renouvellements sont suivis, les relances possibles, "
            "et tout reste relié à votre billetterie et à votre caisse."
        ),
        "meta_title": "Adhésions et abonnements en ligne",
        "meta_description": (
            "Gérez les adhésions de votre association et les abonnements récurrents : "
            "statut à jour, avantages membres, renouvellements et relances."
        ),
        "documentation": "https://doc.tibillet.coop/docs/creer-des-adhesions-et-leurs-tarifs",
        "sections": [
            (
                "Une adhésion reliée à tout le reste",
                (
                    "L'adhésion n'est pas une case isolée : elle débloque des tarifs "
                    "préférentiels en billetterie, des accès au bar, des avantages "
                    "cashless. Le statut d'un membre est vérifié partout, "
                    "automatiquement."
                ),
                "adhesions-1.jpg",
            ),
            (
                "Abonnements récurrents et prélèvement",
                (
                    "Proposez des cotisations annuelles ou des abonnements mensuels, "
                    "payés en une fois ou prélevés régulièrement (SEPA). TiBillet suit "
                    "les échéances de chaque adhésion."
                ),
                "adhesions-2.jpg",
            ),
            (
                "Renouvellements et relances",
                (
                    "Voyez d'un coup d'œil qui est à jour et qui ne l'est plus. Un "
                    "rappel part tout seul par mail avant l'échéance d'une adhésion à "
                    "renouveler."
                ),
                None,
            ),
        ],
    },
    {
        "slug": "billetterie",
        "titre": "Billetterie",
        "accroche": "Vendez vos billets sans frais cachés ni commission surprise.",
        "introduction": (
            "La billetterie de TiBillet gère vos événements gratuits et payants, avec "
            "des tarifs préférentiels pour vos adhérent·es. Pas de commission "
            "prélevée sur chaque billet, pas de frais de dossier dissimulés : le prix "
            "affiché est le prix payé. Tout est relié à votre agenda et à votre base "
            "de membres, sur un logiciel libre que personne ne peut fermer."
        ),
        "meta_title": "Billetterie en ligne sans frais cachés",
        "meta_description": (
            "Billetterie en ligne libre et coopérative : événements gratuits et "
            "payants, tarifs adhérents, sans frais cachés ni commission."
        ),
        "documentation": "https://doc.tibillet.coop/docs/billetterie-agenda",
        "sections": [
            (
                "Des billets sans frais cachés",
                (
                    "Vous fixez vos prix, vous encaissez la totalité. TiBillet ne "
                    "prélève aucune commission par billet. Les seuls frais éventuels "
                    "sont ceux, transparents, de votre prestataire de paiement. Pour "
                    "une association, chaque euro compte : il reste chez vous."
                ),
                "billetterie-1.jpg",
            ),
            (
                "Tarifs préférentiels pour les adhérent·es",
                (
                    "Proposez un prix réduit aux personnes à jour de cotisation. "
                    "TiBillet vérifie l'adhésion au moment de la réservation : pas "
                    "besoin de gérer des codes promo à la main. Vos membres "
                    "bénéficient automatiquement de leur avantage."
                ),
                None,
            ),
            (
                "Paiement et billets reliés à votre agenda",
                (
                    "Chaque vente alimente directement votre programmation et vos "
                    "statistiques. Les billets sont envoyés par email, scannables à "
                    "l'entrée. Et comme vos événements sont structurés pour les "
                    "moteurs de recherche, ils sont trouvés par le public."
                ),
                "billetterie-3.jpg",
            ),
        ],
    },
    {
        "slug": "agenda-federe",
        "titre": "Agenda fédéré",
        "accroche": "Un agenda partagé entre lieux, sans plateforme centrale.",
        "introduction": (
            "L'agenda fédéré relie votre programmation à celle d'autres lieux. Vous "
            "choisissez avec qui partager vos événements et lesquels remontent. "
            "Chaque lieu garde son autonomie — son agenda, sa charte, ses choix — "
            "tout en bénéficiant de la visibilité du réseau. Pas de plateforme "
            "centrale qui décide à votre place."
        ),
        "meta_title": "Agenda culturel fédéré et partagé",
        "meta_description": (
            "Un agenda culturel fédéré entre lieux : choisissez vos partenaires, "
            "partagez vos événements, gardez votre autonomie. Sans plateforme "
            "centrale."
        ),
        "documentation": "https://doc.tibillet.coop/docs/federations-et-agendas-partages",
        "sections": [
            (
                "Vous choisissez avec qui fédérer",
                (
                    "La fédération est un choix, pas une obligation. Vous décidez quels "
                    "lieux vous affichez chez vous, et vous pouvez garder un événement "
                    "hors des agendas partagés. Une relation de confiance, réversible à "
                    "tout moment."
                ),
                "agenda-federe-1.jpg",
            ),
            (
                "Une saisie, plusieurs agendas",
                (
                    "Créez un événement une fois ; il apparaît sur votre agenda et, "
                    "si vous le souhaitez, sur ceux de vos partenaires. Pas de double "
                    "saisie, pas de copier-coller entre plateformes."
                ),
                "agenda-federe-2.jpg",
            ),
            (
                "L'autonomie d'abord",
                (
                    "Chaque lieu reste maître de son espace : son identité, ses "
                    "tarifs, ses conditions. La fédération ajoute de la visibilité "
                    "sans imposer de règles communes ni de gouvernance centrale."
                ),
                None,
            ),
        ],
    },
    {
        "slug": "caisse",
        "titre": "Caisse enregistreuse",
        "accroche": "Encaissez au bar et sur les stands, simplement.",
        "introduction": (
            "La caisse TiBillet gère vos ventes sur place : bar, restauration, "
            "boutique. Elle pilote les imprimantes de préparation en cuisine, suit "
            "les stocks, et accepte espèces, carte bancaire et cashless. Pensée pour "
            "le rythme d'un événement, elle reste rapide même quand la file "
            "s'allonge."
        ),
        "meta_title": "Caisse enregistreuse pour lieux culturels",
        "meta_description": (
            "Caisse enregistreuse pour bar et restauration : boutons rapides, "
            "impression en cuisine, gestion des stocks, clôture comptable."
        ),
        "documentation": "https://doc.tibillet.coop/docs/caisse-cashless-laboutik",
        "sections": [
            (
                "Pensée pour le rush",
                (
                    "Boutons clairs, grands, organisés par catégorie : on encaisse "
                    "vite, sans se tromper. Plusieurs points de vente peuvent tourner "
                    "en parallèle sur le même événement."
                ),
                "caisse-1.jpg",
            ),
            (
                "Cuisine et préparation",
                (
                    "Chaque commande part à l'imprimante du bon poste : bar, cuisine, "
                    "planche. Le personnel prépare sans recopier, le service suit le "
                    "rythme."
                ),
                None,
            ),
            (
                "Stocks et clôture comptable",
                (
                    "Les stocks se décrémentent à chaque vente. En fin de service, la "
                    "clôture donne le détail des recettes par moyen de paiement, "
                    "prête pour la comptabilité."
                ),
                None,
            ),
        ],
    },
    {
        "slug": "cashless-nfc",
        "titre": "Cashless et carte NFC",
        "accroche": "Une seule carte sans contact pour plusieurs lieux du réseau.",
        "introduction": (
            "Le cashless de TiBillet fonctionne comme en festival : une carte sans "
            "contact rechargée à l'avance, des paiements rapides au bar et sur les "
            "stands. La même carte sert dans plusieurs lieux fédérés, vérifie "
            "l'adhésion, et peut porter plusieurs monnaies — euros, cadeaux, temps — "
            "sur une seule puce."
        ),
        "meta_title": "Cashless et carte NFC multi-lieux",
        "meta_description": (
            "Cashless NFC multi-lieux : une carte sans contact pour payer au bar, "
            "vérifier l'adhésion et porter plusieurs monnaies."
        ),
        "documentation": "https://doc.tibillet.coop/docs/les-bases-du-cashless-tibillet",
        "sections": [
            (
                "Une carte, plusieurs lieux",
                (
                    "Grâce à la fédération, une même carte NFC est reconnue dans tous "
                    "les lieux connectés du réseau. Le public n'a plus besoin d'une "
                    "carte par festival ou par bar associatif : il recharge une fois, "
                    "il paie partout où le réseau est présent."
                ),
                None,
            ),
            (
                "L'adhésion vérifiée sur la carte",
                (
                    "L'adhésion est reliée à la carte. Au bar comme à l'accueil, on "
                    "pose la carte sur le lecteur et la caisse affiche si la personne "
                    "est à jour."
                ),
                None,
            ),
            (
                "Multi-monnaies : euros, cadeaux, temps",
                (
                    "Une seule carte peut contenir plusieurs monnaies : des euros "
                    "pour le bar, une monnaie cadeau pour valoriser les bénévoles, "
                    "une monnaie temps pour l'entraide. Le cashless devient un outil "
                    "d'économie locale, pas seulement un moyen de paiement."
                ),
                "carte-plusieurs-monnaies.jpg",
            ),
        ],
    },
    {
        "slug": "monnaie-locale-temps",
        "titre": "Monnaie locale et temps",
        "accroche": "Plusieurs monnaies sur une carte : euros, cadeaux, temps.",
        "introduction": (
            "Au-delà de l'euro, TiBillet gère des monnaies dédiées : une monnaie "
            "cadeau pour remercier, une monnaie temps pour valoriser le bénévolat, "
            "une monnaie locale pour faire circuler la valeur dans le réseau. Tout "
            "tient sur la même carte, sans mélanger les comptes. Le cashless devient "
            "un outil d'économie locale et solidaire."
        ),
        "meta_title": "Monnaie locale et monnaie temps",
        "meta_description": (
            "Monnaie locale, monnaie temps et monnaie cadeau sur une seule carte : "
            "valorisez les bénévoles et faites circuler la valeur dans le réseau."
        ),
        "documentation": "https://doc.tibillet.coop/docs/federation-des-lieux-et-des-monnaies",
        "sections": [
            (
                "Valoriser les bénévoles",
                (
                    "Créditez du temps ou des cadeaux aux personnes qui font vivre le "
                    "lieu. Elles dépensent au bar ou ailleurs dans le réseau : une "
                    "reconnaissance concrète, pas une promesse."
                ),
                None,
            ),
            (
                "Des comptes séparés, une seule carte",
                (
                    "Euros, cadeaux, temps : chaque monnaie a son solde, ses règles, "
                    "sa traçabilité. On ne paie pas une consommation avec du temps "
                    "bénévole par erreur."
                ),
                "carte-plusieurs-monnaies.jpg",
            ),
            (
                "Une monnaie qui circule dans le réseau",
                (
                    "Grâce à la fédération, une monnaie locale peut être acceptée "
                    "dans plusieurs lieux partenaires. La valeur reste dans le réseau "
                    "plutôt que de fuir vers les grandes plateformes."
                ),
                None,
            ),
        ],
    },
    {
        "slug": "donnees-ouvertes",
        "titre": "Données ouvertes",
        "accroche": "Vos données publiques, libres de circuler, par API.",
        "introduction": (
            "Les événements de votre lieu sont décrits dans un vocabulaire "
            "standard (schema.org / JSON-LD), directement dans vos pages "
            "publiques. Une API documentée, ouverte avec une clé que vous "
            "donnez, permet d'aller plus loin. Vos événements peuvent alimenter "
            "d'autres agendas, des applications tierces, des moteurs de "
            "recherche. Vous restez propriétaire, et rien n'est enfermé."
        ),
        "meta_title": "Données ouvertes par API (schema.org)",
        "meta_description": (
            "Données ouvertes par API au format schema.org / JSON-LD, sous licence "
            "libre : vos événements et votre programmation, libres de circuler."
        ),
        "documentation": "https://doc.tibillet.coop/docs/integration",
        "sections": [
            (
                "Un vocabulaire standard",
                (
                    "TiBillet expose ses données en schema.org / JSON-LD, le langage "
                    "que comprennent Google, les agendas culturels et la plupart des "
                    "outils. Pas de format propriétaire à réinventer."
                ),
                None,
            ),
            (
                "Interopérable par conception",
                (
                    "Une API documentée permet à vos outils — site web, application, "
                    "partenaire — de lire votre programmation en temps réel. "
                    "L'interopérabilité avec un ERP devient possible."
                ),
                None,
            ),
            (
                "Faites pour circuler",
                (
                    "Un autre agenda peut reprendre vos événements, un développeur peut "
                    "bâtir dessus. Le format est public et documenté. La donnée "
                    "culturelle redevient un commun."
                ),
                None,
            ),
        ],
    },
    {
        "slug": "logiciel-libre",
        "titre": "Logiciel libre AGPLv3",
        "accroche": "Un code libre que personne ne peut fermer.",
        "introduction": (
            "TiBillet est publié sous licence AGPLv3. Le code source est ouvert, "
            "auditable, modifiable. Personne — pas même nous — ne peut le "
            "verrouiller, le privatiser ou vous enfermer. C'est la première brique "
            "d'un commun numérique ; la coopérative Code Commun, à gouvernance "
            "partagée, assure le reste : la communauté, la maintenance, la direction."
        ),
        "meta_title": "Logiciel libre AGPLv3, commun numérique",
        "meta_description": (
            "TiBillet est un logiciel libre sous licence AGPLv3 : code ouvert, "
            "auditable, impossible à verrouiller. Un commun numérique coopératif."
        ),
        "documentation": "https://doc.tibillet.coop/docs/philosophie",
        "sections": [
            (
                "AGPLv3 : la liberté garantie",
                (
                    "L'AGPLv3 impose que toute version modifiée et servie en ligne "
                    "reste libre. Impossible de prendre le code, de le fermer, et de "
                    "le revendre enfermé. La liberté est contagieuse, par conception."
                ),
                None,
            ),
            (
                "Un commun, pas seulement du code",
                (
                    "Un dépôt Git libre ne suffit pas. Inspiré des travaux d'Elinor "
                    "Ostrom, TiBillet est porté par une communauté vivante et une "
                    "gouvernance organisée — la coopérative Code Commun, à trois "
                    "collèges égaux."
                ),
                None,
            ),
            (
                "Pas de dépendance, pas de rançon",
                (
                    "Votre outil ne peut pas être racheté puis verrouillé contre "
                    "vous. Si la coopérative disparaissait, le code resterait libre "
                    "et reprenable. Votre indépendance est structurelle."
                ),
                None,
            ),
        ],
    },
    {
        "slug": "agenda-participatif",
        "titre": "Agenda participatif",
        "accroche": "Recevez des propositions d'événements, vous décidez.",
        "introduction": (
            "L'agenda participatif ouvre votre programmation aux propositions de "
            "votre réseau, via un formulaire public. Pour chaque proposition reçue, "
            "vous gardez la main : publier l'événement sur votre agenda, ou inviter "
            "l'organisateur·ice à créer son propre espace et à rejoindre votre "
            "fédération. La porte est ouverte, mais c'est vous qui décidez qui entre."
        ),
        "meta_title": "Agenda participatif et propositions",
        "meta_description": (
            "Agenda participatif : recevez les propositions d'événements via un "
            "formulaire public et gardez le contrôle éditorial sur ce qui est publié."
        ),
        "documentation": (
            "https://doc.tibillet.coop/docs/proposer-a-vos-utilisateur-rices-de-suggerer-des-evenements"
        ),
        "sections": [
            (
                "Un formulaire ouvert à tous",
                (
                    "N'importe qui peut proposer un événement via un formulaire "
                    "public. Vous recevez la proposition complète sans créer de "
                    "compte à la place du proposant."
                ),
                "agenda-participatif-1.jpg",
            ),
            (
                "Vous gardez le contrôle éditorial",
                (
                    "Rien n'est publié sans votre accord. Pour chaque proposition, vous "
                    "choisissez : publier ou refuser. Votre agenda reste le vôtre."
                ),
                None,
            ),
            (
                "Inviter plutôt que centraliser",
                (
                    "Plutôt que de tout héberger, vous pouvez inviter un·e "
                    "organisateur·ice à créer son espace et à rejoindre votre "
                    "fédération. Le réseau grandit par la rencontre, pas par la "
                    "centralisation."
                ),
                None,
            ),
        ],
    },
    {
        "slug": "seo",
        "titre": "Référencement et SEO",
        "accroche": "Vos événements trouvés par Google et les agendas.",
        "introduction": (
            "Chaque page de lieu et chaque événement TiBillet est structuré en "
            "JSON-LD (schema.org) pour être correctement compris par Google, Bing et "
            "les agendas culturels. Sitemap généré automatiquement, métadonnées "
            "propres, données ouvertes : votre programmation est trouvée par le "
            "public qui la cherche, sans budget publicitaire."
        ),
        "meta_title": "Référencement et SEO des événements",
        "meta_description": (
            "Référencement intégré : événements en JSON-LD schema.org, sitemap "
            "auto-généré, métadonnées propres. Votre programmation trouvée par "
            "Google."
        ),
        "documentation": "https://doc.tibillet.coop/",
        "sections": [
            (
                "Structuré pour les moteurs",
                (
                    "Vos événements sortent en JSON-LD schema.org : date, lieu, prix, "
                    "billetterie. Google les comprend et peut les afficher en "
                    "résultats enrichis, pas seulement en lien bleu."
                ),
                None,
            ),
            (
                "Trouvable, par conception",
                (
                    "Sitemap auto-généré, balises title et description propres, URLs "
                    "lisibles, fil d'Ariane : les fondamentaux du référencement sont "
                    "là dès le départ, sans plugin ni réglage."
                ),
                None,
            ),
            (
                "Une visibilité qui ne s'achète pas",
                (
                    "Pas de budget publicitaire à entretenir : votre visibilité vient "
                    "de la qualité technique des pages et du réseau de liens entre "
                    "lieux fédérés. Le référencement comme un commun, partagé."
                ),
                None,
            ),
        ],
    },
    {
        "slug": "reservation-de-ressources",
        "titre": "Réservation de ressources",
        "accroche": "Salles, machines, bureaux : chacun·e réserve son créneau en ligne.",
        "introduction": (
            "Votre lieu partage une salle de répétition, un bureau, une machine "
            "d'atelier ou du matériel ? Votre public choisit un créneau sur "
            "votre site, paie si c'est payant, et reçoit un mail de "
            "confirmation. Ce module est une contribution au commun, née dans "
            "un atelier partagé de création et de réparation."
        ),
        "meta_title": "Réservation de salles et de matériel",
        "meta_description": (
            "Ouvrez vos salles, machines et bureaux à la réservation en ligne : "
            "créneaux, tarifs à l'heure, prix libre, validation par l'équipe et mail "
            "de confirmation."
        ),
        "documentation": "https://doc.tibillet.coop/docs/reservation-de-ressources",
        "sections": [
            (
                "Vos horaires, vos fermetures",
                (
                    "Vous décrivez une semaine type, découpée en créneaux, puis vos "
                    "jours de fermeture. Le calendrier public ne montre que ce qui "
                    "est vraiment libre."
                ),
                "reservation-de-ressources-1.jpg",
            ),
            (
                "Des tarifs qui vous ressemblent",
                (
                    "Gratuit, à l'heure, à prix libre ou réservé aux adhérent·es : "
                    "une ressource peut porter plusieurs tarifs. Le paiement se fait "
                    "en ligne, au moment de réserver."
                ),
                None,
            ),
            (
                "L'équipe garde la main",
                (
                    "Une ressource peut demander une validation : la personne envoie "
                    "sa demande, l'équipe accepte ou refuse, et le paiement vient "
                    "après l'accord. L'équipe peut aussi poser une réservation "
                    "elle-même."
                ),
                None,
            ),
        ],
    },
    {
        "slug": "financement-participatif",
        "titre": "Financement participatif et budgets contributifs",
        "accroche": "Financez vos projets et rétribuez le travail, en toute transparence.",
        "introduction": (
            "Présentez un projet, son budget et ses besoins. Votre communauté apporte "
            "de l'argent, du temps, des compétences ou du matériel, et tout le monde "
            "voit où vont les contributions. La coopérative Code Commun s'en sert "
            "elle-même pour financer TiBillet."
        ),
        "meta_title": "Financement participatif et budget contributif",
        "meta_description": (
            "Financez vos projets avec votre communauté : lignes budgétaires, "
            "contributions en argent ou en temps, rétribution du travail, le tout "
            "visible de tous."
        ),
        "documentation": "https://doc.tibillet.coop/docs/budgets-contributifs",
        "sections": [
            (
                "Un budget lisible par tous",
                (
                    "Chaque projet est découpé en lignes budgétaires : ce qu'il faut "
                    "faire, et ce que ça coûte. Chacun·e peut proposer une ligne, et "
                    "le collectif la valide."
                ),
                "financement-participatif-1.jpg",
            ),
            (
                "Donner de l'argent, ou du temps",
                (
                    "Une personne finance, une autre participe au travail et indique "
                    "le montant qu'elle demande. L'argent, le temps, les compétences "
                    "et le matériel comptent tous."
                ),
                "financement-participatif-2.jpg",
            ),
            (
                "Sonder avant de se lancer",
                (
                    "Le bouton « Ça m'intéresse ! » montre quelles idées portent. "
                    "Vous pouvez ouvrir un projet pour prendre la température, puis "
                    "ouvrir le financement plus tard."
                ),
                None,
            ),
        ],
    },
    {
        "slug": "benevolat",
        "titre": "Planning de bénévoles",
        "accroche": "Qui fait quoi, et quand ? Les bénévoles s'inscrivent en un clic.",
        "introduction": (
            "Créez le planning d'un festival, d'un bar associatif ou d'un chantier. "
            "Vous listez les tâches et le nombre de personnes attendues. Les "
            "bénévoles choisissent leurs créneaux depuis votre site, et vous voyez "
            "d'un coup d'œil où il manque du monde."
        ),
        "meta_title": "Planning de bénévoles pour associations",
        "meta_description": (
            "Créez le planning de vos bénévoles : tâches, créneaux, inscription en un "
            "clic, rappel la veille et bilan des heures données."
        ),
        "documentation": "https://doc.tibillet.coop/docs/benevolat",
        "sections": [
            (
                "Un planning ponctuel, ou chaque semaine",
                (
                    "Pour un festival, vous posez les créneaux d'un évènement. Pour "
                    "un bar associatif, vous décrivez une semaine type et les "
                    "créneaux se créent tout seuls."
                ),
                "benevolat-1.jpg",
            ),
            (
                "Une inscription en un clic",
                (
                    "Chaque créneau montre les places qui restent. La personne "
                    "s'inscrit, retrouve ses créneaux sur son compte et reçoit un "
                    "rappel la veille. Elle peut se retirer, dans le délai que vous "
                    "fixez."
                ),
                "benevolat-2.jpg",
            ),
            (
                "Le bilan des heures données",
                (
                    "Les heures sont additionnées par mois et par tâche, sans "
                    "afficher de noms. De quoi valoriser le bénévolat dans votre "
                    "rapport d'activité, avec un export vers votre tableur."
                ),
                "benevolat-3.jpg",
            ),
        ],
    },
    {
        "slug": "lettre-information",
        "titre": "Newsletter",
        "accroche": "Votre lettre d'information, préparée depuis votre agenda.",
        "introduction": (
            "Votre programmation est déjà dans TiBillet : inutile de la recopier. En "
            "un clic, TiBillet prépare un brouillon de newsletter dans Ghost, un "
            "logiciel libre d'envoi de lettres d'information. Vous relisez, vous "
            "ajoutez votre mot, et vous envoyez quand vous voulez."
        ),
        "meta_title": "Newsletter reliée à votre agenda culturel",
        "meta_description": (
            "Préparez votre newsletter en un clic à partir de votre agenda : TiBillet "
            "crée le brouillon dans Ghost, vous relisez et vous envoyez."
        ),
        "documentation": "https://doc.tibillet.coop/docs/gerer-ses-newsletters-avec-ghost",
        "sections": [
            (
                "Un brouillon en un clic",
                (
                    "TiBillet rassemble les évènements des 7 ou des 30 prochains "
                    "jours, les vôtres et ceux de votre réseau, avec l'image, la date "
                    "et le lien de chacun."
                ),
                "lettre-information-1.jpg",
            ),
            (
                "L'appel aux bénévoles inclus",
                (
                    "S'il manque du monde sur un planning, la newsletter commence par "
                    "un appel à coups de main, avec un bouton pour s'inscrire."
                ),
                None,
            ),
            (
                "Rien ne part sans vous",
                (
                    "TiBillet ne publie rien et n'envoie rien. Le brouillon vous "
                    "attend dans Ghost : c'est vous qui relisez, qui coupez et qui "
                    "envoyez."
                ),
                None,
            ),
        ],
    },
    {
        "slug": "reseaux-sociaux",
        "titre": "Réseaux sociaux",
        "accroche": "Annoncez vos évènements sur Instagram, Mastodon et Mobilizon.",
        "introduction": (
            "Vous écrivez l'évènement une fois, dans TiBillet. Il est ensuite annoncé "
            "sur les réseaux que vous avez reliés, au moment que vous choisissez. "
            "Instagram pour toucher large, Mastodon et Mobilizon pour les réseaux "
            "libres et fédérés."
        ),
        "meta_title": "Publier ses évènements sur les réseaux sociaux",
        "meta_description": (
            "Annoncez vos évènements sur Instagram, Mastodon et Mobilizon depuis "
            "votre agenda : textes préparés une fois, publication à l'heure choisie."
        ),
        "documentation": "https://doc.tibillet.coop/docs/reseaux-sociaux",
        "sections": [
            (
                "Instagram : posts et stories",
                (
                    "L'affiche et le texte de l'évènement partent en publication ou "
                    "en story, sans ressaisie."
                ),
                None,
            ),
            (
                "Mastodon et Mobilizon",
                (
                    "Sur Mastodon, une annonce puis une relance. Sur Mobilizon, "
                    "l'agenda libre et fédéré, l'évènement entier est recopié."
                ),
                None,
            ),
            (
                "Vous décidez quoi, et quand",
                (
                    "Rien ne part tout seul : un évènement est annoncé seulement "
                    "quand vous le marquez à programmer. Chaque envoi garde son état, "
                    "et une erreur se voit."
                ),
                "reseaux-sociaux-3.jpg",
            ),
        ],
    },
    {
        "slug": "inventaire",
        "titre": "Inventaire et stocks",
        "accroche": "Sachez ce qu'il reste, sans compter les cartons.",
        "introduction": (
            "Le stock vit avec la caisse : chaque vente le fait baisser, chaque "
            "réception le fait remonter. Vous comptez en pièces, en poids ou en "
            "volume, et vous êtes prévenu·e avant la rupture."
        ),
        "meta_title": "Gestion de stock pour bar et boutique",
        "meta_description": (
            "Suivez vos stocks à la pièce, au poids ou au volume : baisse à chaque "
            "vente, alerte avant la rupture, historique de tous les mouvements."
        ),
        "documentation": "https://doc.tibillet.coop/",
        "sections": [
            (
                "À la pièce, au poids ou au volume",
                (
                    "Une bouteille, 250 grammes de cacahuètes, un demi de bière : "
                    "chaque article a son unité, et la caisse retire la bonne "
                    "quantité."
                ),
                None,
            ),
            (
                "Une alerte avant la rupture",
                (
                    "Vous fixez un seuil par article. Vous choisissez aussi si la "
                    "vente s'arrête quand le stock est à zéro, ou si elle continue."
                ),
                "inventaire-2.jpg",
            ),
            (
                "Tous les mouvements gardés",
                (
                    "Vente, réception, perte ou casse, ajustement : chaque changement "
                    "est daté, avec la quantité qui restait avant."
                ),
                None,
            ),
        ],
    },
    {
        "slug": "borne-de-recharge",
        "titre": "Borne de recharge",
        "accroche": "Recharger sa carte sans faire la queue au bar.",
        "introduction": (
            "Un écran, un lecteur sans contact et un terminal bancaire : la borne "
            "laisse votre public recharger sa carte TiBillet tout seul. L'équipe "
            "garde ses mains pour servir."
        ),
        "meta_title": "Borne de recharge cashless en libre-service",
        "meta_description": (
            "Une borne en libre-service pour recharger sa carte cashless : on pose sa "
            "carte, on choisit un montant, on paie par carte bancaire."
        ),
        "documentation": (
            "https://doc.tibillet.coop/docs/le-mode-kiosk-un-tpe-stripe-pour-les-recharges-federee"
        ),
        "sections": [
            (
                "Trois gestes",
                (
                    "On pose sa carte, on choisit un montant, on paie par carte "
                    "bancaire sur le terminal. L'écran affiche le nouveau solde."
                ),
                "borne-de-recharge-1.jpg",
            ),
            (
                "Rien n'est débité en cas d'échec",
                (
                    "La carte est créditée seulement quand la banque a confirmé. Une "
                    "annulation ou un refus s'affiche clairement, et on peut "
                    "réessayer."
                ),
                "borne-de-recharge-2.jpg",
            ),
            (
                "Sur une tablette",
                (
                    "La borne fonctionne sur une tablette Android, avec un terminal "
                    "Stripe WisePOS E. L'équipe TiBillet vous aide à la mettre en "
                    "place."
                ),
                None,
            ),
        ],
    },
    {
        "slug": "tireuse-connectee",
        "titre": "Tireuse connectée",
        "accroche": "Chacun·e se sert, et paie ce qu'il ou elle a versé.",
        "introduction": (
            "Une carte posée sur le lecteur ouvre la vanne. Un débitmètre mesure ce "
            "qui coule, et la carte paie le volume servi. Le matériel est simple, et "
            "le logiciel est libre comme le reste."
        ),
        "meta_title": "Tireuse à bière connectée et cashless",
        "meta_description": (
            "Une tireuse en libre-service reliée au cashless : la carte ouvre la "
            "vanne, le débitmètre mesure, et on paie le volume servi."
        ),
        "documentation": "https://doc.tibillet.coop/",
        "sections": [
            (
                "Payer au volume servi",
                (
                    "Un fond pour goûter ou un grand verre : la personne s'arrête "
                    "quand elle veut. L'écran montre le volume et le solde pendant le "
                    "service."
                ),
                "tireuse-connectee-1.jpg",
            ),
            (
                "Le fût suivi en direct",
                (
                    "Le stock du fût baisse à chaque service. Vous savez quand "
                    "préparer le suivant."
                ),
                None,
            ),
            (
                "Rinçage et réglage prévus",
                (
                    "Trois positions : en service, rinçage, maintenance. Au rinçage, "
                    "rien n'est compté. Le réglage de la mesure se fait avec un seul "
                    "verre servi."
                ),
                None,
            ),
        ],
    },
    {
        "slug": "groupes-et-reconnaissance",
        "titre": "Groupes et reconnaissance",
        "accroche": "Dire qui fait quoi, et reconnaître ce que chacun·e apporte.",
        "introduction": (
            "Adhérent·es, équipe du bar, réparateur·rices, apprenant·es : les groupes "
            "rassemblent les personnes de votre lieu. On y entre automatiquement, ou "
            "en faisant une demande. C'est aussi une façon de reconnaître un "
            "savoir-faire ou un engagement."
        ),
        "meta_title": "Groupes et reconnaissance des savoir-faire",
        "meta_description": (
            "Rassemblez les personnes de votre lieu en groupes, reconnaissez les "
            "savoir-faire et l'engagement, et écrivez au bon groupe."
        ),
        "documentation": "https://doc.tibillet.coop/docs/badges-et-valorisation",
        "sections": [
            (
                "Entrer tout seul, ou sur demande",
                (
                    "Prendre une adhésion peut faire entrer dans un groupe. Pour "
                    "d'autres groupes, la personne fait une demande et l'équipe "
                    "répond."
                ),
                "groupes-1.jpg",
            ),
            (
                "Reconnaître un savoir-faire",
                (
                    "Savoir se servir d'une machine, tenir le bar, réparer un vélo : "
                    "la reconnaissance apparaît sur le compte de la personne."
                ),
                None,
            ),
            (
                "Écrire au bon groupe",
                (
                    "Les groupes peuvent alimenter vos listes d'envoi : vous écrivez "
                    "à l'équipe du bar sans déranger tout le monde."
                ),
                None,
            ),
        ],
    },
    {
        "slug": "restaurant",
        "titre": "Restaurant et service à table",
        "accroche": "Prendre la commande à table, l'envoyer en cuisine, partager l'addition.",
        "introduction": (
            "La caisse a un mode restaurant. Elle s'ouvre sur vos tables : libres, "
            "occupées, servies. On choisit une table, on commande, on envoie en "
            "préparation, et on encaisse quand la table a fini."
        ),
        "meta_title": "Caisse pour restaurant associatif",
        "meta_description": (
            "Le mode restaurant de la caisse : tables, commandes envoyées en cuisine, "
            "addition partagée entre les personnes."
        ),
        "documentation": "https://doc.tibillet.coop/docs/prendre-des-commandes",
        "sections": [
            (
                "Les tables d'un coup d'œil",
                (
                    "Chaque table montre son état. Une tablée imprévue ? On crée une "
                    "table temporaire directement depuis la caisse."
                ),
                "restaurant-1.jpg",
            ),
            (
                "La cuisine est prévenue",
                (
                    "Un appui, et la commande s'imprime au bon poste : le bar pour "
                    "les boissons, la cuisine pour les plats. On peut ajouter des "
                    "articles à une table déjà servie."
                ),
                "restaurant-2.jpg",
            ),
            (
                "Une addition qui se partage",
                (
                    "Chacun·e paie ses articles, un montant, ou le reste. La caisse "
                    "affiche ce qui reste à payer jusqu'à la dernière personne."
                ),
                "restaurant-3.jpg",
            ),
        ],
    },
]
