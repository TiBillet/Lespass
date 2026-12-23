"""
Les textes de la page d'accueil de TiBillet.
/ TiBillet home page texts.

LOCALISATION : pages/fixtures/site_tibillet/accueil.py

Lu par : pages/management/commands/charger_site_tibillet.py
"""

ADRESSE_DU_BUDGET_CONTRIBUTIF = "https://codecommun.tibillet.coop/contrib/"
ADRESSE_DE_LA_DOCUMENTATION = "https://doc.tibillet.coop/"

# Le site ajoute « | TiBillet », le nom du lieu, à la fin du titre. La description est celle
# de la page d'accueil servie par `seo.views.landing`.
# / The site appends "| TiBillet" to the title. Same description as `seo.views.landing`.
META_TITLE = "Billetterie coopérative et lieux culturels"
META_DESCRIPTION = (
    "TiBillet : billetterie en ligne libre et coopérative pour les lieux culturels et "
    "associatifs. Découvrez les lieux et les événements à venir."
)

BANNIERE_TITRE = (
    "Adhésion, billetterie, caisse enregistreuse et outils libres et fédérés."
)

PRESENTATION_TITRE = "Un commun numérique coopératif"

# Texte en Markdown. / Markdown text.
PRESENTATION_TEXTE = """\
TiBillet est né sur le terrain, dans les festivals et les cafés associatifs de La Réunion. Pas dans un bureau d'études, mais dans les besoins concrets des lieux qui accueillent du public : vendre des billets sans frais cachés, gérer les adhésions, encaisser au bar, et fédérer les agendas entre structures voisines.

Aujourd'hui c'est une boîte à outils complète — billetterie, cashless NFC multi-lieux, caisse enregistreuse, monnaie locale, monnaie temps, budget contributif — pensée pour et par les associations culturelles. Zéro dark pattern, zéro commission cachée, code source libre.

TiBillet est porté par la **Coopérative Code Commun** (SCIC à trois collèges égaux : animateur·ices, contributeur·ices, utilisateur·ices). Le code est libre — mais ce qui fait un commun numérique, c'est la communauté qui l'entoure et la gouvernance partagée qui le pilote.

Inspirés des travaux d'Elinor Ostrom : un dépôt Git avec une licence libre ne suffit pas. Il faut une **ressource partagée**, une **communauté vivante**, une **gouvernance organisée**. Le principe fédératif est simple — chaque lieu garde son autonomie (son agenda, sa caisse, ses adhésions) et choisit avec qui se connecter. Une seule carte pour plusieurs lieux. Un réseau qui grandit par la rencontre, pas par le marketing.
"""

FONCTIONNALITES_TITRE = "Fonctionnalités"
FONCTIONNALITES_TEXTE = "Une solution complète pour les lieux culturels et associatifs."

PARTICIPER_TITRE = "Venez participer à l'élaboration de TiBillet !"
PARTICIPER_TEXTE = (
    "<p>TiBillet est un commun numérique en construction, et sa feuille de route est "
    "ouverte. Tout se discute et se construit en commun. Chacun·e peut proposer une "
    "idée, suivre un chantier ou simplement déclarer son intérêt.</p>"
)

LIEUX_TITRE = "Nos lieux vivants"
EVENEMENTS_TITRE = "Prochains événements"

QUESTIONS_TITRE = "Questions fréquentes"

# Liste de (question, réponse). / List of (question, answer).
QUESTIONS = [
    (
        "TiBillet prélève-t-il une commission sur les billets ?",
        (
            "Non. TiBillet ne prélève aucune commission par billet ni frais de "
            "dossier caché : le prix affiché est le prix payé, et la totalité revient "
            "à votre structure. Les seuls frais éventuels sont ceux, transparents, de "
            "votre prestataire de paiement."
        ),
    ),
    (
        "TiBillet est-il vraiment libre et gratuit ?",
        (
            "Oui. TiBillet est un logiciel libre publié sous licence AGPLv3 : le code "
            "est ouvert, auditable, et personne — pas même la coopérative — ne peut "
            "le fermer ou le verrouiller contre vous. Vous pouvez l'héberger "
            "vous-même ou passer par un hébergement mutualisé."
        ),
    ),
    (
        "Puis-je récupérer et réutiliser mes données ?",
        (
            "Oui. Vos événements sont décrits au format standard schema.org / JSON-LD "
            "dans vos pages publiques, et une API documentée y donne accès avec une "
            "clé que vous donnez. Vos données circulent : rien n'est enfermé dans un "
            "format propriétaire."
        ),
    ),
    (
        "Qu'est-ce que la fédération de lieux ?",
        (
            "La fédération relie des lieux qui choisissent de coopérer. Chaque lieu "
            "garde son autonomie — son agenda, sa caisse, ses adhésions — tout en "
            "partageant ce qu'il veut : une même carte sans contact sert dans "
            "plusieurs lieux, les agendas se croisent, une monnaie locale peut "
            "circuler. Vous décidez avec qui vous fédérer."
        ),
    ),
    (
        "Qui développe et gouverne TiBillet ?",
        (
            "TiBillet est porté par la Coopérative Code Commun, une SCIC à trois "
            "collèges égaux : animateur·ices, contributeur·ices et utilisateur·ices. "
            "Le code libre est la première brique ; la gouvernance partagée et la "
            "communauté vivante en font un véritable commun numérique."
        ),
    ),
]

CONTRIBUTEURS_TITRE = "Ils contribuent"

# Liste de (nom, fichier du dossier logos/, adresse du site ou "").
# Des images PNG ou JPEG seulement : le CMS ne redimensionne pas les SVG.
# / (name, file in logos/, website or ""). PNG or JPEG only: the CMS cannot resize SVG.
CONTRIBUTEURS = [
    ("3 Peaks", "3peaks-ori.png", ""),
    ("La Raffinerie", "raffinerie1.jpg", "https://www.laraffinerie.re/"),
    ("Demeter", "Demeter.png", ""),
    (
        "La Réunion des Tiers-Lieux",
        "Logo-RTL.png",
        "https://www.communecter.org/costum/co/index/slug/LaReunionDesTiersLieux/",
    ),
    ("ANTL", "antl.png", ""),
    ("La Rosée", "larosee.jpg", ""),
    ("France Tiers-Lieux", "ftl.png", ""),
    ("La Compagnie des Tiers-Lieux", "compagnie-des-tiers-lieux.png", ""),
    ("Circa", "circa.png", ""),
    ("CoopCircuits", "coopcircuit-noir.png", "https://coopcircuits.fr/"),
    ("JetBrains", "jet_brain_beam.png", "https://jb.gg/OpenSourceSupport"),
    ("France 2030", "france_2030.png", "https://www.economie.gouv.fr/france-2030"),
]
