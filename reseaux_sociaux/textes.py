"""
Les textes des annonces d'un événement : variables, mentions et longueur.
/ An event's announcement texts: variables, mentions and length.

LOCALISATION : reseaux_sociaux/textes.py

Quatre fonctions :
- remplacer_les_variables() : remplace {nom}, {date}, {heure}... par les valeurs de l'événement ;
- textes_depuis_les_modeles() : les trois textes d'un événement, depuis les modèles du lieu ;
- remplacer_les_mentions() : remplace {mentions} par les comptes à mentionner du réseau ;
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


def remplacer_les_mentions(texte, mentions):
    """
    Remplace {mentions} par les comptes tapés dans l'onglet de l'événement.
    / Replaces {mentions} with the accounts typed in the event tab.

    LOCALISATION : reseaux_sociaux/textes.py

    `mentions` est le champ du réseau (mentions_instagram ou mentions_mastodon) :
    des comptes séparés par des espaces ou des virgules. Chaque compte ressort avec
    un seul « @ » de tête, qu'il ait été tapé avec ou sans : « artiste » et
    « @artiste » donnent « @artiste », jamais « @@artiste ». Les comptes sont
    séparés par une espace. Sans aucun compte, {mentions} est remplacé par rien.
    / Accounts separated by spaces or commas; each gets exactly one leading "@".

    :param texte: le texte qui contient {mentions} (str)
    :param mentions: les comptes à mentionner, tels que tapés (str)
    :return: le texte avec les mentions (str)
    """
    comptes_tapes = (mentions or "").replace(",", " ").split()

    mentions_propres = []
    for compte in comptes_tapes:
        compte_sans_arobase = compte.lstrip("@")
        if not compte_sans_arobase:
            continue
        mentions_propres.append("@" + compte_sans_arobase)

    return texte.replace("{mentions}", " ".join(mentions_propres))


def erreurs_de_longueur(textes, mentions_instagram, mentions_mastodon, limite_mastodon):
    """
    Les textes trop longs, comptés APRÈS le remplacement des mentions.
    / The texts that are too long, counted AFTER replacing the mentions.

    LOCALISATION : reseaux_sociaux/textes.py

    Limites : 2 200 caractères pour Instagram, `limite_mastodon` pour les deux
    textes Mastodon.

    Cette fonction prend des VALEURS, pas la PreparationCommunication : dans le
    clean() d'un ModelForm, l'instance n'a pas encore les valeurs saisies.
    / Takes VALUES, not the instance: in a ModelForm clean() the instance does not
    hold the typed values yet.

    :param textes: un dict avec les clés de textes_depuis_les_modeles()
    :param mentions_instagram: les comptes Instagram à mentionner (str)
    :param mentions_mastodon: les comptes Mastodon à mentionner (str)
    :param limite_mastodon: la limite de caractères de l'instance Mastodon (int)
    :return: la liste des messages d'erreur traduits ; vide si tout tient
    """
    # Chaque ligne : (clé du texte, mentions du réseau, limite, nom du texte pour le message).
    # / Each row: (text key, network mentions, limit, text name for the message).
    textes_a_verifier = [
        (
            "texte_instagram",
            mentions_instagram,
            LIMITE_INSTAGRAM,
            _("Le texte Instagram"),
        ),
        (
            "texte_mastodon",
            mentions_mastodon,
            limite_mastodon,
            _("Le texte Mastodon"),
        ),
        (
            "texte_relance_mastodon",
            mentions_mastodon,
            limite_mastodon,
            _("Le texte de relance Mastodon"),
        ),
    ]

    erreurs = []
    for cle_du_texte, mentions_du_reseau, limite, nom_du_texte in textes_a_verifier:
        texte_avec_les_mentions = remplacer_les_mentions(
            textes.get(cle_du_texte) or "", mentions_du_reseau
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
