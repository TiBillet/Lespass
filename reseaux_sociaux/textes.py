"""
Les textes des annonces d'un événement : variables, mentions et longueur.
/ An event's announcement texts: variables, mentions and length.

LOCALISATION : reseaux_sociaux/textes.py

Quatre fonctions :
- remplacer_les_variables() : remplace {nom}, {date}, {heure}... par les valeurs de l'événement ;
- textes_depuis_les_modeles() : les trois textes d'un événement, depuis les modèles du lieu ;
- remplacer_les_mentions() : remplace {mentions} par les comptes à mentionner, selon le réseau ;
- erreurs_de_longueur() : les textes trop longs, mentions comprises.

Le remplacement est un simple str.replace : pas de moteur de template.
{mentions} reste tel quel dans les textes validés. Il est remplacé au moment de
l'envoi, réseau par réseau.
/ Plain str.replace, no template engine. {mentions} is replaced at sending time.

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/SPEC.md (§7.5)
"""

import html

from django.utils.formats import date_format
from django.utils.html import strip_tags
from django.utils.translation import gettext as _

from BaseBillet.models import Configuration
from reseaux_sociaux.models import Publication

# La limite de caractères d'une légende Instagram.
# / The character limit of an Instagram caption.
LIMITE_INSTAGRAM = 2200


def remplacer_les_variables(modele, event):
    """
    Remplace les variables d'un modèle de texte par les valeurs de l'événement.
    / Replaces a text template's variables with the event's values.

    LOCALISATION : reseaux_sociaux/textes.py

    Les variables :
    - {nom} : le nom de l'événement ;
    - {date} et {heure} : la date et l'heure de début, en heure locale du lieu ;
    - {lieu} : le nom de l'adresse de l'événement, ou rien ;
    - {lien} : l'adresse publique de l'événement ;
    - {description_courte} : la description courte ;
    - {description_longue} : la description longue, sans les balises HTML.

    {mentions} n'est PAS remplacé ici : il est remplacé à l'envoi, réseau par réseau.
    / {mentions} is NOT replaced here.

    :param modele: le modèle de texte (str)
    :param event: l'événement (Event)
    :return: le texte avec les variables remplacées (str)
    """
    # La date de l'événement est enregistrée en UTC : on la passe à l'heure du lieu.
    # / The event date is stored in UTC: convert it to the venue's time.
    fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
    debut_en_heure_locale = event.datetime.astimezone(fuseau_du_lieu)
    date_locale = date_format(debut_en_heure_locale, "DATE_FORMAT")
    heure_locale = date_format(debut_en_heure_locale, "H:i")

    nom_du_lieu = ""
    if event.postal_address and event.postal_address.name:
        nom_du_lieu = event.postal_address.name

    # La description longue est du HTML nettoyé : on retire les balises, puis on
    # décode les entités. Sinon un « & » partirait en « &amp; » sur les réseaux.
    # / The long description is cleaned HTML: strip tags, then decode entities.
    description_longue_en_texte = html.unescape(
        strip_tags(event.long_description or "")
    )

    texte = modele
    texte = texte.replace("{nom}", event.name or "")
    texte = texte.replace("{date}", date_locale)
    texte = texte.replace("{heure}", heure_locale)
    texte = texte.replace("{lieu}", nom_du_lieu)
    texte = texte.replace("{lien}", event.full_url or "")
    texte = texte.replace("{description_courte}", event.short_description or "")
    texte = texte.replace("{description_longue}", description_longue_en_texte)
    return texte


def textes_depuis_les_modeles(event, configuration_reseaux):
    """
    Les trois textes d'un événement, fabriqués depuis les modèles du lieu.
    / An event's three texts, built from the venue's templates.

    LOCALISATION : reseaux_sociaux/textes.py

    Les clés sont les noms des champs de PreparationCommunication : le dict sert
    tel quel de `defaults` à get_or_create().
    / Keys are PreparationCommunication field names: usable as get_or_create defaults.

    :param event: l'événement (Event)
    :param configuration_reseaux: la ConfigurationReseauxSociaux du lieu
    :return: {"texte_instagram": str, "texte_mastodon": str, "texte_relance_mastodon": str}
    """
    return {
        "texte_instagram": remplacer_les_variables(
            configuration_reseaux.modele_texte_instagram, event
        ),
        "texte_mastodon": remplacer_les_variables(
            configuration_reseaux.modele_texte_mastodon, event
        ),
        "texte_relance_mastodon": remplacer_les_variables(
            configuration_reseaux.modele_texte_relance_mastodon, event
        ),
    }


def remplacer_les_mentions(texte, reseau, fiches):
    """
    Remplace {mentions} par les comptes des fiches, sous la forme du réseau.
    / Replaces {mentions} with the cards' accounts, in the network's form.

    LOCALISATION : reseaux_sociaux/textes.py

    - Instagram : « @nom » ;
    - Mastodon : « @nom@instance ».
    Les mentions sont séparées par une espace. Une fiche sans compte sur ce réseau
    est ignorée. Sans aucune mention, {mentions} est remplacé par rien.
    / Instagram "@name", Mastodon "@name@instance", space separated.

    :param texte: le texte qui contient {mentions} (str)
    :param reseau: Publication.RESEAU_INSTAGRAM ou Publication.RESEAU_MASTODON
    :param fiches: un itérable de FicheReseauxSociaux
    :return: le texte avec les mentions (str)
    """
    mentions = []
    for fiche in fiches:
        if reseau == Publication.RESEAU_INSTAGRAM:
            compte = fiche.instagram
        else:
            compte = fiche.mastodon

        # Le compte s'enregistre sans « @ » de tête. On le retire quand même s'il a
        # été tapé, sinon la mention partirait en « @@nom ».
        # / Accounts are stored without a leading "@"; strip it if typed anyway.
        compte = compte.strip().lstrip("@")
        if not compte:
            continue
        mentions.append("@" + compte)

    return texte.replace("{mentions}", " ".join(mentions))


def erreurs_de_longueur(textes, fiches, limite_mastodon):
    """
    Les textes trop longs, comptés APRÈS le remplacement des mentions.
    / The texts that are too long, counted AFTER replacing the mentions.

    LOCALISATION : reseaux_sociaux/textes.py

    Limites : 2 200 caractères pour Instagram, `limite_mastodon` pour les deux
    textes Mastodon.

    Cette fonction prend des VALEURS, pas la PreparationCommunication : dans le
    clean() d'un ModelForm, l'instance n'a pas encore les nouveaux textes, et les
    comptes cochés (un ManyToMany) ne sont écrits qu'à save_m2m().
    / Takes VALUES, not the instance: in a ModelForm clean() the instance does not
    hold the new texts yet, and the M2M is only written by save_m2m().

    :param textes: un dict avec les clés de textes_depuis_les_modeles()
    :param fiches: un itérable de FicheReseauxSociaux (les comptes à mentionner)
    :param limite_mastodon: la limite de caractères de l'instance Mastodon (int)
    :return: la liste des messages d'erreur traduits ; vide si tout tient
    """
    # La liste est parcourue trois fois : on la lit une seule fois en base.
    # / The cards are read three times: load them once.
    fiches = list(fiches)

    # Chaque ligne : (clé du texte, réseau, limite, nom du texte pour le message).
    # / Each row: (text key, network, limit, text name for the message).
    textes_a_verifier = [
        (
            "texte_instagram",
            Publication.RESEAU_INSTAGRAM,
            LIMITE_INSTAGRAM,
            _("Le texte Instagram"),
        ),
        (
            "texte_mastodon",
            Publication.RESEAU_MASTODON,
            limite_mastodon,
            _("Le texte Mastodon"),
        ),
        (
            "texte_relance_mastodon",
            Publication.RESEAU_MASTODON,
            limite_mastodon,
            _("Le texte de relance Mastodon"),
        ),
    ]

    erreurs = []
    for cle_du_texte, reseau, limite, nom_du_texte in textes_a_verifier:
        texte_avec_les_mentions = remplacer_les_mentions(
            textes.get(cle_du_texte) or "", reseau, fiches
        )
        longueur = len(texte_avec_les_mentions)
        if longueur > limite:
            erreurs.append(
                _(
                    "%(nom_du_texte)s fait %(longueur)s caractères avec les mentions. "
                    "La limite est de %(limite)s caractères."
                )
                % {
                    "nom_du_texte": nom_du_texte,
                    "longueur": longueur,
                    "limite": limite,
                }
            )
    return erreurs
