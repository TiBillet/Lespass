"""
Les textes des annonces d'un événement : variables, mentions et longueur.
/ An event's announcement texts: variables, mentions and length.

LOCALISATION : reseaux_sociaux/textes.py

Fonctions :
- description_longue_en_texte() : la description longue sans HTML, paragraphes gardés ;
- remplacer_les_variables() : remplace {nom}, {date}, {heure}... par les valeurs de l'événement ;
- nettoyer_les_lignes_vides() : retire les lignes vides en trop ;
- texte_depuis_un_modele() : un texte, la description longue coupée pour tenir ;
- textes_depuis_les_modeles() : les trois textes d'un événement, depuis les modèles du lieu ;
- remplacer_les_mentions() : remplace {mentions} par les comptes à mentionner du réseau ;
- longueur_pour_le_reseau() : la longueur d'un texte, comptée comme le réseau la compte ;
- erreurs_de_longueur() : les textes trop longs des réseaux connectés, mentions comprises.

Le remplacement est un simple str.replace : pas de moteur de template.
{mentions} reste tel quel dans les textes validés. Il est remplacé au moment de
l'envoi, réseau par réseau.
/ Plain str.replace, no template engine. {mentions} is replaced at sending time.

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/SPEC.md (§7.5)
"""

import html
import re

from django.utils.formats import date_format
from django.utils.html import strip_tags
from django.utils.translation import gettext as _

from BaseBillet.models import Configuration, Price
from reseaux_sociaux.models import Publication

# La limite de caractères d'une légende Instagram.
# / The character limit of an Instagram caption.
LIMITE_INSTAGRAM = 2200

# Mastodon compte toute adresse web pour 23 caractères, quelle que soit sa longueur.
# / Mastodon counts every web address as 23 characters, whatever its length.
LONGUEUR_D_UNE_ADRESSE_POUR_MASTODON = 23


def longueur_pour_le_reseau(texte, reseau):
    """
    La longueur d'un texte, comptée comme le réseau la compte.
    / A text's length, counted the way the network counts it.

    LOCALISATION : reseaux_sociaux/textes.py

    - Instagram compte chaque caractère.
    - Mastodon compte chaque adresse web (« http://… » ou « https://… ») pour 23
      caractères, même si elle est beaucoup plus longue. Le lien d'un événement au
      titre long dépasse 200 caractères : le compter en entier ferait refuser un
      texte que Mastodon accepte.
    / Instagram counts every character. Mastodon counts each web address as 23.

    Les mentions « @nom@instance » sont comptées en entier. Mastodon ne compte que
    « @nom » : pour les mentions, notre compte est un peu plus strict.
    / Mentions are counted in full: slightly stricter than Mastodon.

    Pour les adresses, notre compte peut être plus large d'un caractère : l'adresse
    s'arrête au premier blanc, donc une ponctuation collée à la fin (« . », « ) »)
    compte dans les 23, alors que Mastodon la compte à part. Un texte pile à la
    limite peut alors être refusé par Mastodon à l'envoi.
    / For addresses we may be 1 character looser: trailing punctuation falls
    inside the 23, Mastodon counts it apart.

    :param texte: le texte, mentions déjà remplacées (str)
    :param reseau: Publication.RESEAU_INSTAGRAM ou Publication.RESEAU_MASTODON
    :return: la longueur (int)
    """
    if reseau != Publication.RESEAU_MASTODON:
        return len(texte)

    adresse_de_remplacement = "x" * LONGUEUR_D_UNE_ADRESSE_POUR_MASTODON
    texte_avec_des_adresses_courtes = re.sub(
        r"https?://\S+", adresse_de_remplacement, texte
    )
    return len(texte_avec_des_adresses_courtes)


def description_longue_en_texte(event):
    """
    La description longue de l'événement, en texte simple, paragraphes gardés.
    / The event's long description as plain text, paragraphs kept.

    LOCALISATION : reseaux_sociaux/textes.py

    La description longue est du HTML (« <div>…</div><div>…</div> »). Retirer les
    balises seules collerait les paragraphes (« …fin.Début… »). On met donc un retour
    à la ligne à la fin de chaque bloc (</p>, </div>, </li>, </h1> à </h6>) et à
    chaque <br>, AVANT de retirer les balises. Puis on décode les entités : sinon un
    « & » partirait en « &amp; » sur les réseaux. Enfin, une seule ligne vide au plus
    entre deux paragraphes.
    / Line break at each block end and <br> BEFORE stripping tags, then decode the
    entities, then at most one blank line between paragraphs.

    :param event: l'événement (Event)
    :return: la description longue en texte (str), vide s'il n'y en a pas
    """
    description_en_html = event.long_description or ""
    description_avec_les_retours = re.sub(
        r"(?i)<br\s*/?>|</(p|div|li|h[1-6])>", "\n", description_en_html
    )
    description_en_texte = html.unescape(strip_tags(description_avec_les_retours))
    return nettoyer_les_lignes_vides(description_en_texte)


def l_evenement_a_un_prix_libre(event):
    """
    Vrai si un tarif proposé de l'événement est à prix libre.
    / True if an offered rate of the event is an open price.

    LOCALISATION : reseaux_sociaux/textes.py

    Un tarif compte s'il n'est pas archivé et qu'il est publié : un tarif caché
    n'est pas proposé au public.
    / A rate counts if it is neither archived nor hidden.

    :param event: l'événement (Event)
    :return: bool
    """
    return Price.objects.filter(
        product__in=event.products.all(),
        free_price=True,
        archived=False,
        publish=True,
    ).exists()


def nettoyer_les_lignes_vides(texte):
    """
    Retire les lignes vides en trop d'un texte.
    / Removes a text's extra blank lines.

    LOCALISATION : reseaux_sociaux/textes.py

    Une variable vide (description, prix libre, mentions) laisse des lignes vides.
    Trois retours à la ligne ou plus deviennent deux (une seule ligne vide), et le
    texte perd ses espaces et retours du début et de la fin. Le navigateur envoie les
    retours à la ligne d'un texte saisi dans l'admin sous la forme « \\r\\n » : ils
    deviennent d'abord « \\n », sinon ces lignes vides ne seraient pas reconnues.
    / Three or more line breaks become two; browser "\\r\\n" become "\\n" first.

    :param texte: le texte (str)
    :return: le texte nettoyé (str)
    """
    texte_avec_des_retours_unix = texte.replace("\r\n", "\n")
    texte_sans_lignes_vides_en_trop = re.sub(r"\n{3,}", "\n\n", texte_avec_des_retours_unix)
    return texte_sans_lignes_vides_en_trop.strip()


def remplacer_les_variables(modele, event, description_longue_imposee=None):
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
    - {description_longue} : la description longue, en texte (description_longue_en_texte) ;
    - {prix_libre} : « Prix libre et conscient. » si un tarif proposé est à prix
      libre, sinon rien.

    {mentions} n'est PAS remplacé ici : il est remplacé à l'envoi, réseau par réseau.
    / {mentions} is NOT replaced here.

    :param modele: le modèle de texte (str)
    :param event: l'événement (Event)
    :param description_longue_imposee: une description longue déjà coupée, qui
        remplace celle de l'événement (voir texte_depuis_un_modele) ; None = la vraie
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

    if description_longue_imposee is None:
        description_longue = description_longue_en_texte(event)
    else:
        description_longue = description_longue_imposee

    # La requête des tarifs n'est faite que si le modèle utilise la variable.
    # / The rates query only runs when the template uses the variable.
    phrase_du_prix_libre = ""
    if "{prix_libre}" in modele and l_evenement_a_un_prix_libre(event):
        phrase_du_prix_libre = _("Prix libre et conscient.")

    texte = modele
    texte = texte.replace("{nom}", event.name or "")
    texte = texte.replace("{date}", date_locale)
    texte = texte.replace("{heure}", heure_locale)
    texte = texte.replace("{lieu}", nom_du_lieu)
    texte = texte.replace("{lien}", event.full_url or "")
    texte = texte.replace("{description_courte}", event.short_description or "")
    texte = texte.replace("{description_longue}", description_longue)
    texte = texte.replace("{prix_libre}", phrase_du_prix_libre)
    return texte


def couper_au_dernier_mot_entier(texte, longueur_maximale):
    """
    Coupe un texte au dernier mot entier, et ajoute « … ». Le résultat, « … »
    compris, fait au plus `longueur_maximale` + 1 caractères.
    / Cuts a text at the last whole word and adds "…".

    LOCALISATION : reseaux_sociaux/textes.py

    :param texte: le texte à couper (str)
    :param longueur_maximale: le nombre de caractères gardés, « … » non compris (int)
    :return: le texte coupé suivi de « … », ou "" s'il ne reste aucun mot entier
    """
    if longueur_maximale <= 0:
        return ""

    debut_du_texte = texte[:longueur_maximale]

    # Si la coupe tombe au milieu d'un mot, on recule jusqu'à l'espace précédente.
    # / If the cut falls inside a word, step back to the previous space.
    la_coupe_tombe_dans_un_mot = (
        len(texte) > longueur_maximale and not texte[longueur_maximale].isspace()
    )
    if la_coupe_tombe_dans_un_mot:
        position_du_dernier_blanc = max(
            debut_du_texte.rfind(" "), debut_du_texte.rfind("\n")
        )
        if position_du_dernier_blanc <= 0:
            return ""
        debut_du_texte = debut_du_texte[:position_du_dernier_blanc]

    # Pas de « , … » ni de « ; … » : on retire la ponctuation et les blancs de fin.
    # / No ", …": trailing punctuation and spaces are removed.
    debut_du_texte = debut_du_texte.rstrip(" \n,;:.-–—")
    if not debut_du_texte:
        return ""
    return debut_du_texte + "…"


def texte_depuis_un_modele(modele, event, limite, mentions, reseau):
    """
    Le texte d'un modèle, la description longue coupée pour que tout tienne.
    / A template's text, the long description cut so that everything fits.

    LOCALISATION : reseaux_sociaux/textes.py

    La description longue est la seule partie qu'on raccourcit. Tout le reste du
    modèle est gardé, en particulier la fin (« Infos et billets : lien dans la
    bio. », le lien, le prix libre).
    La longueur est comptée comme erreurs_de_longueur() la compte : texte nettoyé,
    mentions remplacées, adresses web comptées comme le réseau les compte. Les mentions sont celles connues à ce moment ; des
    mentions ajoutées plus tard peuvent faire dépasser (le formulaire le refuse, et
    « Régénérer » recoupe la description).
    / Only the long description is shortened; everything else is kept. Length is
    counted like erreurs_de_longueur(), with the mentions known now.

    FLUX :
    1. Le texte avec la description complète. S'il tient : fini.
    2. Sinon, on retire de la description le nombre de caractères en trop, plus un
       pour « … », et on la coupe au dernier mot entier.
    3. On recompte le texte avec la description coupée. S'il dépasse encore, on
       recoupe la description du nombre de caractères encore en trop. Cela arrive
       sur Mastodon quand la partie coupée contenait une adresse web : elle ne
       comptait que pour 23, mais la coupe recule jusqu'avant l'adresse.
    4. Description vide et texte encore trop long : erreurs_de_longueur() le dira.

    :param modele: le modèle de texte (str)
    :param event: l'événement (Event)
    :param limite: la limite de caractères du réseau (int)
    :param mentions: les comptes à mentionner du réseau, tels que tapés (str)
    :param reseau: Publication.RESEAU_INSTAGRAM ou Publication.RESEAU_MASTODON
    :return: le texte nettoyé, {mentions} gardé (str)
    """
    modele = modele or ""
    texte_complet = nettoyer_les_lignes_vides(remplacer_les_variables(modele, event))
    longueur_du_texte_complet = longueur_pour_le_reseau(
        remplacer_les_mentions(texte_complet, mentions), reseau
    )

    le_texte_tient = longueur_du_texte_complet <= limite
    if le_texte_tient or "{description_longue}" not in modele:
        return texte_complet

    description_complete = description_longue_en_texte(event)
    nombre_de_caracteres_en_trop = longueur_du_texte_complet - limite
    # « - 1 » : la place de « … ». / "- 1": room for "…".
    longueur_gardee = len(description_complete) - nombre_de_caracteres_en_trop - 1

    # La boucle s'arrête toujours : à chaque tour, la longueur gardée baisse d'au
    # moins un caractère, jusqu'à une description vide.
    # / The loop always ends: the kept length drops each turn, down to empty.
    while True:
        description_coupee = couper_au_dernier_mot_entier(
            description_complete, longueur_gardee
        )
        texte_avec_la_description_coupee = nettoyer_les_lignes_vides(
            remplacer_les_variables(
                modele, event, description_longue_imposee=description_coupee
            )
        )
        nombre_de_caracteres_encore_en_trop = (
            longueur_pour_le_reseau(
                remplacer_les_mentions(texte_avec_la_description_coupee, mentions),
                reseau,
            )
            - limite
        )
        if nombre_de_caracteres_encore_en_trop <= 0 or not description_coupee:
            return texte_avec_la_description_coupee
        longueur_gardee = (
            min(longueur_gardee, len(description_coupee))
            - nombre_de_caracteres_encore_en_trop
        )


def textes_depuis_les_modeles(
    event, configuration_reseaux, mentions_instagram="", mentions_mastodon=""
):
    """
    Les trois textes d'un événement, fabriqués depuis les modèles du lieu. Chaque
    texte tient dans la limite de son réseau : la description longue est coupée
    s'il le faut (texte_depuis_un_modele).
    / An event's three texts, built from the venue's templates; each fits its
    network's limit, the long description being cut if needed.

    LOCALISATION : reseaux_sociaux/textes.py

    Les clés sont les noms des champs de PreparationCommunication : le dict sert
    tel quel de `defaults` à get_or_create().
    / Keys are PreparationCommunication field names: usable as get_or_create defaults.

    :param event: l'événement (Event)
    :param configuration_reseaux: la ConfigurationReseauxSociaux du lieu
    :param mentions_instagram: les comptes Instagram à mentionner, s'ils sont connus
    :param mentions_mastodon: les comptes Mastodon à mentionner, s'ils sont connus
    :return: {"texte_instagram": str, "texte_mastodon": str, "texte_relance_mastodon": str}
    """
    limite_mastodon = configuration_reseaux.mastodon_limite_de_caracteres
    return {
        "texte_instagram": texte_depuis_un_modele(
            configuration_reseaux.modele_texte_instagram,
            event,
            LIMITE_INSTAGRAM,
            mentions_instagram,
            Publication.RESEAU_INSTAGRAM,
        ),
        "texte_mastodon": texte_depuis_un_modele(
            configuration_reseaux.modele_texte_mastodon,
            event,
            limite_mastodon,
            mentions_mastodon,
            Publication.RESEAU_MASTODON,
        ),
        "texte_relance_mastodon": texte_depuis_un_modele(
            configuration_reseaux.modele_texte_relance_mastodon,
            event,
            limite_mastodon,
            mentions_mastodon,
            Publication.RESEAU_MASTODON,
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


def erreurs_de_longueur(
    textes, mentions_instagram, mentions_mastodon, configuration_reseaux
):
    """
    Les textes trop longs, comptés APRÈS le remplacement des mentions.
    / The texts that are too long, counted AFTER replacing the mentions.

    LOCALISATION : reseaux_sociaux/textes.py

    Appelée par le formulaire de l'onglet « Réseaux sociaux » (Administration/admin/
    reseaux_sociaux.py) et par verifier_avant_de_programmer() (programmation.py).
    / Called by the event tab's form and by verifier_avant_de_programmer().

    Seuls les réseaux connectés sont vérifiés : les textes des autres ne partent pas.
    / Only connected networks are checked: the other texts are never sent.

    Limites : 2 200 caractères pour Instagram, `mastodon_limite_de_caracteres` de la
    configuration pour les deux textes Mastodon. La longueur est comptée comme le réseau la compte
    (longueur_pour_le_reseau : une adresse web compte pour 23 sur Mastodon).

    Chaque erreur est rangée sous le nom de son champ. Le formulaire de l'onglet
    l'attache à ce champ : le gabarit d'onglet d'Unfold n'affiche pas les erreurs
    générales d'un formulaire, seulement celles de ses champs.
    / Each error is keyed by its field name: Unfold's tab template does not show a
    form's general errors, only its fields' errors.

    Cette fonction prend des VALEURS, pas la PreparationCommunication : dans le
    clean() d'un ModelForm, l'instance n'a pas encore les valeurs saisies.
    / Takes VALUES, not the instance: in a ModelForm clean() the instance does not
    hold the typed values yet.

    :param textes: un dict avec les clés de textes_depuis_les_modeles()
    :param mentions_instagram: les comptes Instagram à mentionner (str)
    :param mentions_mastodon: les comptes Mastodon à mentionner (str)
    :param configuration_reseaux: la ConfigurationReseauxSociaux du lieu
    :return: un dict {nom du champ: message d'erreur traduit} ; vide si tout tient
    """
    # Chaque ligne : (clé du texte, réseau, mentions du réseau, limite, nom du
    # texte pour le message).
    # / Each row: (text key, network, network mentions, limit, text name).
    textes_a_verifier = []
    if configuration_reseaux.instagram_est_connecte():
        textes_a_verifier.append(
            (
                "texte_instagram",
                Publication.RESEAU_INSTAGRAM,
                mentions_instagram,
                LIMITE_INSTAGRAM,
                _("Le texte Instagram"),
            )
        )
    if configuration_reseaux.mastodon_est_connecte():
        limite_mastodon = configuration_reseaux.mastodon_limite_de_caracteres
        textes_a_verifier.append(
            (
                "texte_mastodon",
                Publication.RESEAU_MASTODON,
                mentions_mastodon,
                limite_mastodon,
                _("Le texte Mastodon"),
            )
        )
        textes_a_verifier.append(
            (
                "texte_relance_mastodon",
                Publication.RESEAU_MASTODON,
                mentions_mastodon,
                limite_mastodon,
                _("Le texte de relance Mastodon"),
            )
        )

    erreurs_par_champ = {}
    for (
        cle_du_texte,
        reseau,
        mentions_du_reseau,
        limite,
        nom_du_texte,
    ) in textes_a_verifier:
        texte_avec_les_mentions = remplacer_les_mentions(
            textes.get(cle_du_texte) or "", mentions_du_reseau
        )
        longueur = longueur_pour_le_reseau(texte_avec_les_mentions, reseau)
        if longueur > limite:
            erreurs_par_champ[cle_du_texte] = (
                _(
                    "%(nom_du_texte)s fait %(longueur)s caractères avec les mentions. "
                    "La limite est de %(limite)s caractères. Raccourcissez-le, ou "
                    "cochez « Régénérer les textes depuis le modèle » : la description "
                    "longue sera recoupée pour tenir."
                )
                % {
                    "nom_du_texte": nom_du_texte,
                    "longueur": longueur,
                    "limite": limite,
                }
            )
    return erreurs_par_champ
