"""
La copie des événements du lieu sur son instance Mobilizon.
/ Copying the venue's events to its Mobilizon instance.

LOCALISATION : reseaux_sociaux/copie_mobilizon.py

Ce module est la couche MÉTIER de Mobilizon. Il connaît le lieu, par sa configuration
ConfigurationReseauxSociaux. Il appelle le client reseaux_sociaux/mobilizon.py, qui, lui,
ne connaît ni les lieux ni les événements.
/ Business layer: knows the venue's configuration; calls the mobilizon.py client.

Il contient :
- MARGE_AVANT_EXPIRATION : le délai avant l'expiration où le jeton est déjà renouvelé ;
- jeton_mobilizon_valide() : le jeton d'accès valide, renouvelé sous verrou si besoin ;
- adresse_de_retour_mobilizon() : l'adresse de retour de la connexion, sur le domaine
  principal du lieu ;
- l_evenement_est_copiable() : la règle qui dit si un événement va sur Mobilizon ;
- copier_les_evenements_a_venir() : crée la Publication Mobilizon des événements à venir ;
- identifiant_de_groupe_depuis_le_nom() et creer_le_groupe_du_lieu() : crée le groupe
  Mobilizon du lieu qui n'en a pas (spec §5.2 bis) ;
- contenu_de_la_copie() : les champs de l'événement envoyés à Mobilizon ;
- publier_la_copie_mobilizon() : crée la copie (ou reprend une copie déjà présente) ;
- synchroniser_la_copie() : tient la copie à jour après un enregistrement de l'événement.
/ It holds: the expiry margin, the valid access token renewed under a lock, the
connection callback URL, the copy rule, the copy of upcoming events, the creation of
the venue's group, the content
sent to Mobilizon, the creation of the copy, and keeping it up to date.

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/CHANTIER-06-mobilizon.md (§5.2,
§5.2 bis, §5.3)

RÈGLE : Sentry masque seulement les variables locales dont le NOM est dans sa liste
(TiBillet/settings.py, noms_des_variables_masquees_dans_sentry). Le masquage n'est pas
récursif. Un jeton ou une réponse qui contient un jeton est donc toujours rangé dans une
variable de cette liste : `jeton`, `jeton_de_renouvellement`, `client_secret`,
`reponse_du_renouvellement`.
/ RULE: Sentry masks locals by exact name only: tokens use those names.
"""

import os
from datetime import timedelta
from urllib.parse import urlparse

from django.db import connection, transaction
from django.utils import timezone
from django.utils.html import escape
from django.utils.text import slugify

from BaseBillet.models import Configuration, Event
from reseaux_sociaux.mobilizon import (
    CLE_DE_LA_METADONNEE,
    ErreurMobilizon,
    annuler_l_evenement,
    chercher_la_copie,
    creer_l_evenement,
    creer_un_groupe,
    envoyer_une_image,
    lire_les_groupes,
    modifier_l_evenement,
    renouveler_le_jeton,
)
from reseaux_sociaux.models import ConfigurationReseauxSociaux, Publication

# Un jeton qui expire dans moins de 5 minutes est renouvelé avant l'appel : il ne doit
# pas expirer pendant une copie.
# / A token expiring within 5 minutes is renewed first, so it does not expire mid-copy.
MARGE_AVANT_EXPIRATION = timedelta(minutes=5)


def jeton_mobilizon_valide(forcer: bool = False):
    """
    Le jeton d'accès Mobilizon du lieu, renouvelé s'il expire bientôt.
    / The venue's Mobilizon access token, renewed if it expires soon.

    LOCALISATION : reseaux_sociaux/copie_mobilizon.py

    C'est le SEUL endroit qui renouvelle le jeton Mobilizon.
    Le jeton de renouvellement change à chaque usage, et l'ancien devient invalide.
    Deux tâches qui renouvellent en même temps se marcheraient dessus : la seconde
    enverrait un jeton déjà usé, et Mobilizon le refuserait.
    / The ONLY place that renews the token: the refresh token changes at every use.

    FLUX :
    1. Ouvre une transaction.
    2. Relit la ligne de configuration EN BASE, avec un verrou (select_for_update).
       Une autre tâche qui appelle cette fonction attend ici la fin de la transaction.
    3. Revérifie l'expiration APRÈS le verrou : si une autre tâche vient de renouveler,
       le jeton lu est déjà neuf et on le renvoie sans appeler Mobilizon.
       Avec `forcer`, on renouvelle même un jeton encore valide.
    4. Sinon, renouvelle le jeton et enregistre les nouvelles valeurs.
    5. Un refus : note la date de l'échec, puis lève ErreurMobilizon.
    / Transaction, locked re-read, re-check after the lock, renew, store; on refusal,
    store the failure date then raise.

    CONTRAINTE : à appeler hors de toute transaction englobante (depuis une tâche
    Celery, par exemple). Sinon, le bloc `atomic` d'ici n'est qu'un savepoint : le
    verrou dure jusqu'à la fin de la transaction englobante, et une annulation de
    celle-ci effacerait le nouveau jeton de renouvellement. Or Mobilizon a déjà
    invalidé l'ancien : le lieu devrait se reconnecter.
    / CONSTRAINT: call outside any enclosing transaction; otherwise an outer rollback
    would lose the new refresh token, the old one being already spent on Mobilizon.

    :param forcer: True pour renouveler même un jeton encore valide (le renouvellement
        quotidien de reseaux_sociaux/tasks.py)
    :return: le jeton d'accès, en clair
    :raises ErreurMobilizon: Mobilizon a refusé le renouvellement, ou est injoignable
    """
    erreur_de_mobilizon_a_relever = None

    with transaction.atomic():
        # On ne passe JAMAIS par get_solo() ici : il lit le cache de django-solo, qui
        # peut garder un jeton de renouvellement déjà usé par une autre tâche. Seule la
        # ligne en base, verrouillée, fait foi.
        # / NEVER get_solo() here: its cache may hold a used refresh token.
        configuration_reseaux = (
            ConfigurationReseauxSociaux.objects.select_for_update().get(
                pk=ConfigurationReseauxSociaux.singleton_instance_id
            )
        )

        maintenant = timezone.now()
        date_d_expiration = configuration_reseaux.mobilizon_jeton_expire_le
        le_jeton_est_encore_valide = (
            date_d_expiration is not None
            and date_d_expiration > maintenant + MARGE_AVANT_EXPIRATION
        )
        if le_jeton_est_encore_valide and not forcer:
            return configuration_reseaux.get_jeton_mobilizon()

        client_secret = configuration_reseaux.get_client_secret_mobilizon()
        jeton_de_renouvellement = (
            configuration_reseaux.get_jeton_de_renouvellement_mobilizon()
        )
        try:
            reponse_du_renouvellement = renouveler_le_jeton(
                configuration_reseaux.mobilizon_url_instance,
                configuration_reseaux.mobilizon_client_id,
                client_secret,
                jeton_de_renouvellement,
            )
        except ErreurMobilizon as erreur_de_mobilizon:
            # On note l'échec, sans toucher aux jetons : le lieu n'est pas déconnecté.
            # L'erreur est relevée APRÈS la transaction : levée ici, elle annulerait
            # l'enregistrement de la date.
            # / Store the failure, tokens untouched; raise after the transaction,
            # otherwise the rollback would erase the date.
            configuration_reseaux.mobilizon_renouvellement_echoue_le = maintenant
            # save() de django-solo met aussi à jour son cache.
            # / django-solo's save() also refreshes its cache.
            configuration_reseaux.save(
                update_fields=["mobilizon_renouvellement_echoue_le"]
            )
            erreur_de_mobilizon_a_relever = erreur_de_mobilizon
        else:
            jeton = reponse_du_renouvellement["jeton"]
            configuration_reseaux.set_jeton_mobilizon(jeton)
            configuration_reseaux.set_jeton_de_renouvellement_mobilizon(
                reponse_du_renouvellement["jeton_de_renouvellement"]
            )
            configuration_reseaux.mobilizon_jeton_expire_le = reponse_du_renouvellement[
                "expire_le"
            ]
            # Le renouvellement a réussi : l'échec précédent n'a plus lieu d'être affiché.
            # / Renewal succeeded: the previous failure is cleared.
            configuration_reseaux.mobilizon_renouvellement_echoue_le = None
            # save() de django-solo met aussi à jour son cache.
            # / django-solo's save() also refreshes its cache.
            configuration_reseaux.save(
                update_fields=[
                    "mobilizon_jeton",
                    "mobilizon_jeton_de_renouvellement",
                    "mobilizon_jeton_expire_le",
                    "mobilizon_renouvellement_echoue_le",
                ]
            )
            return jeton

    raise erreur_de_mobilizon_a_relever


def adresse_de_retour_mobilizon():
    """
    L'adresse où Mobilizon renvoie la personne après l'autorisation.
    / The URL Mobilizon sends the person back to after authorization.

    LOCALISATION : reseaux_sociaux/copie_mobilizon.py

    L'adresse est sur le domaine PRINCIPAL du lieu courant (Domain.is_primary). La route
    est dans TiBillet/urls_tenants.py, la vue dans reseaux_sociaux/views.py
    (RetourMobilizonViewSet).
    Elle est figée dans l'app enregistrée sur l'instance : elle est gardée dans
    `mobilizon_adresse_de_retour`. Si le domaine principal change, l'adresse change, et
    connecter_mobilizon (Administration/admin/reseaux_sociaux.py) réenregistre l'app.
    / On the current venue's PRIMARY domain; fixed in the registered app, so a new
    primary domain makes connecter_mobilizon register a new app.

    :return: "https://<domaine principal du lieu>/reseaux-sociaux/mobilizon/retour/"
    """
    domaine_principal_du_lieu = connection.tenant.get_primary_domain()
    return f"https://{domaine_principal_du_lieu.domain}/reseaux-sociaux/mobilizon/retour/"


def l_evenement_est_copiable(event, maintenant):
    """
    Vrai si l'événement doit avoir sa copie sur Mobilizon.
    / True if the event must be copied to Mobilizon.

    LOCALISATION : reseaux_sociaux/copie_mobilizon.py

    Un événement est copiable s'il est :
    - publié, et pas archivé ;
    - pas encore commencé ;
    - fédérable (`private=False`) ;
    - pas un sous-événement (`parent` vide, par exemple un créneau de bénévolat) ;
    - pas externe (`is_external=False` : un événement externe a déjà sa page ailleurs).
    / Published and not archived, not started yet, federable, not a child event, not
    external.

    :param event: l'Event à tester
    :param maintenant: l'instant de référence (datetime avec fuseau)
    :return: bool
    """
    l_evenement_est_visible = event.published and not event.archived
    l_evenement_n_a_pas_commence = event.datetime > maintenant
    l_evenement_est_federable = not event.private
    l_evenement_n_est_pas_un_sous_evenement = event.parent_id is None
    l_evenement_n_est_pas_externe = not event.is_external
    return bool(
        l_evenement_est_visible
        and l_evenement_n_a_pas_commence
        and l_evenement_est_federable
        and l_evenement_n_est_pas_un_sous_evenement
        and l_evenement_n_est_pas_externe
    )


def copier_les_evenements_a_venir():
    """
    Crée une Publication Mobilizon, due tout de suite, pour chaque événement copiable
    du lieu qui n'en a pas encore.
    / Creates a Mobilizon Publication, due now, for each copiable event of the venue
    that has none yet.

    LOCALISATION : reseaux_sociaux/copie_mobilizon.py

    Appelée quand le lieu vient de choisir son groupe : au retour de la connexion
    (reseaux_sociaux/views.py, RetourMobilizonViewSet) ou quand l'admin choisit le
    groupe dans le menu (Administration/admin/reseaux_sociaux.py, save_model).
    Le lieu retrouve ainsi tout son agenda à venir sur Mobilizon.
    / Called once the venue has chosen its group: on connection, or from the admin.

    Aucun appel réseau ici : on crée seulement les lignes. La tâche Celery des annonces
    les envoie à son passage suivant.
    Un événement qui a déjà une Publication Mobilizon (quel que soit son état) est
    laissé tel quel : pas de doublon.
    / No network call: rows only, sent by the next run of the announcements task.
    An event that already has a Mobilizon Publication is left alone.

    :return: le nombre de Publication créées (int)
    """
    maintenant = timezone.now()

    # Le filtre sur la date évite de relire tous les événements passés du lieu.
    # La règle complète est dans l_evenement_est_copiable().
    # / The date filter avoids reading every past event; the full rule is below.
    evenements_a_venir_sans_copie = Event.objects.filter(
        datetime__gt=maintenant,
    ).exclude(
        publications_reseaux_sociaux__reseau=Publication.RESEAU_MOBILIZON,
    )

    nombre_de_publications_creees = 0
    for evenement in evenements_a_venir_sans_copie:
        if not l_evenement_est_copiable(evenement, maintenant):
            continue
        Publication.objects.create(
            event=evenement,
            reseau=Publication.RESEAU_MOBILIZON,
            format=Publication.FORMAT_EVENEMENT,
            moment=Publication.MOMENT_AVANT,
            date_prevue=maintenant,
            etat=Publication.ETAT_PREVUE,
        )
        nombre_de_publications_creees += 1
    return nombre_de_publications_creees


def identifiant_de_groupe_depuis_le_nom(nom):
    """
    L'identifiant Mobilizon (preferredUsername) d'un groupe, tiré du nom du lieu.
    / The Mobilizon username (preferredUsername) of a group, from the venue name.

    LOCALISATION : reseaux_sociaux/copie_mobilizon.py

    slugify() de Django met en minuscules, retire les accents et garde lettres,
    chiffres, « _ » et « - ». Les « - » deviennent des « _ ». 60 caractères au plus.
    Exemple : « La Raffinerie — Savanna » donne « la_raffinerie_savanna ».
    / Django's slugify() lowercases and strips accents; "-" becomes "_"; 60 chars max.

    :param nom: le nom du lieu (Configuration.organisation)
    :return: l'identifiant (str)
    """
    return slugify(nom).replace("-", "_")[:60]


def adresse_pour_mobilizon(adresse_postale):
    """
    Traduit une adresse postale Lespass en adresse Mobilizon (AddressInput).
    / Turns a Lespass postal address into a Mobilizon address (AddressInput).

    LOCALISATION : reseaux_sociaux/copie_mobilizon.py

    APPELÉE PAR contenu_de_la_copie (adresse de l'événement) et par
    creer_le_groupe_du_lieu (adresse du lieu).

    INDISPENSABLE : sans rue, Mobilizon affiche « ville, région, pays » et écrit
    « undefined » quand la région manque. On met donc le nom de l'adresse comme rue
    quand la rue est vide : Mobilizon voit alors une description égale à la rue, et
    n'affiche que les champs remplis (« nom, code postal, ville, pays »).
    La région n'est envoyée que si elle est connue.
    / Without a street, Mobilizon shows "city, region, country" and prints
    "undefined" for a missing region. An empty street takes the address name, so
    Mobilizon only shows the filled fields. The region is sent only when known.

    :param adresse_postale: une PostalAddress
    :return: un dict pour AddressInput
    """
    rue_pour_mobilizon = adresse_postale.street_address or adresse_postale.name or ""
    adresse_mobilizon = {
        "street": rue_pour_mobilizon,
        "locality": adresse_postale.address_locality,
        "postalCode": adresse_postale.postal_code,
        "country": adresse_postale.address_country,
    }
    if adresse_postale.name:
        adresse_mobilizon["description"] = adresse_postale.name
    if adresse_postale.address_region:
        adresse_mobilizon["region"] = adresse_postale.address_region

    l_adresse_a_ses_coordonnees = (
        adresse_postale.latitude is not None and adresse_postale.longitude is not None
    )
    if l_adresse_a_ses_coordonnees:
        # Mobilizon attend la longitude AVANT la latitude.
        # / Mobilizon expects the longitude BEFORE the latitude.
        adresse_mobilizon["geom"] = (
            f"{adresse_postale.longitude};{adresse_postale.latitude}"
        )
    return adresse_mobilizon


def creer_le_groupe_du_lieu():
    """
    Crée le groupe Mobilizon du lieu, le choisit, puis copie les événements à venir.
    / Creates the venue's Mobilizon group, picks it, then copies upcoming events.

    LOCALISATION : reseaux_sociaux/copie_mobilizon.py

    APPELÉE PAR le bouton « Créer le groupe » de l'onglet « Mobilizon »
    (Administration/admin/reseaux_sociaux.py, creer_groupe_mobilizon), quand le lieu est
    connecté mais ne peut publier dans aucun groupe. Elle tourne HORS de toute
    transaction : jeton_mobilizon_valide() l'exige.
    / Called by the admin's "Créer le groupe" button, outside any transaction.

    FLUX :
    1. Le jeton d'accès valide (renouvelé sous verrou si besoin).
    2. Le groupe reprend le lieu : nom = Configuration.organisation, résumé = description
       courte, adresse = adresse postale du lieu.
    3. Crée le groupe. L'identifiant tiré du nom est déjà pris : un second essai avec le
       suffixe « _tibillet ». Un second refus remonte.
    4. Relit les groupes où l'on peut publier, et choisit le nouveau groupe.
    5. Copie les événements à venir (copier_les_evenements_a_venir).
    / Valid token, group from the venue data, create (retry once with "_tibillet"),
    re-read the groups, pick the new one, copy the upcoming events.

    :return: l'id Mobilizon du groupe créé (str)
    :raises ErreurMobilizon: Mobilizon a refusé la création, ou est injoignable
    """
    jeton = jeton_mobilizon_valide()

    # On lit la ligne EN BASE, après le renouvellement possible du jeton : un objet lu
    # avant garderait l'ancien jeton de renouvellement.
    # / Read the row from the DATABASE, after the possible token renewal.
    configuration_reseaux = ConfigurationReseauxSociaux.objects.get(
        pk=ConfigurationReseauxSociaux.singleton_instance_id
    )
    url_instance = configuration_reseaux.mobilizon_url_instance

    configuration_du_lieu = Configuration.get_solo()
    nom_du_lieu = configuration_du_lieu.organisation

    adresse_pour_mobilizon_du_lieu = None
    adresse_postale_du_lieu = configuration_du_lieu.postal_address
    if adresse_postale_du_lieu:
        adresse_pour_mobilizon_du_lieu = adresse_pour_mobilizon(adresse_postale_du_lieu)

    identifiant_du_groupe = identifiant_de_groupe_depuis_le_nom(nom_du_lieu)
    try:
        groupe_cree = creer_un_groupe(
            url_instance,
            jeton,
            identifiant_du_groupe,
            nom_du_lieu,
            configuration_du_lieu.short_description,
            adresse_pour_mobilizon_du_lieu,
        )
    except ErreurMobilizon:
        # Le plus souvent, l'identifiant est déjà pris sur l'instance (un autre groupe
        # du même nom). Un second essai, avec un suffixe. Un second refus remonte.
        # / Usually the username is taken: one retry with a suffix.
        groupe_cree = creer_un_groupe(
            url_instance,
            jeton,
            f"{identifiant_du_groupe}_tibillet",
            nom_du_lieu,
            configuration_du_lieu.short_description,
            adresse_pour_mobilizon_du_lieu,
        )

    configuration_reseaux.mobilizon_groupes = lire_les_groupes(url_instance, jeton)
    configuration_reseaux.mobilizon_groupe_choisi = groupe_cree["id_du_groupe"]
    # RÈGLE : seulement les champs des groupes, jamais la ligne entière.
    # / RULE: the group fields only, never the whole row.
    configuration_reseaux.save(
        update_fields=["mobilizon_groupes", "mobilizon_groupe_choisi"]
    )
    # save() de django-solo met la ligne ENTIÈRE de cet objet dans son cache. On vide
    # le cache : le prochain get_solo() relit la base.
    # / solo's save() caches this WHOLE object: clear the cache instead.
    ConfigurationReseauxSociaux.clear_cache()

    copier_les_evenements_a_venir()
    return groupe_cree["id_du_groupe"]


def contenu_de_la_copie(event, id_du_profil, id_du_groupe, uuid_du_media):
    """
    Les champs de l'événement envoyés à Mobilizon, avec les clés GraphQL.
    / The event fields sent to Mobilizon, with the GraphQL keys.

    LOCALISATION : reseaux_sociaux/copie_mobilizon.py

    Le tableau du §5.3 de la spécification :
    - title : le nom ;
    - description (HTML, obligatoire) : la description longue, déjà nettoyée ; sinon
      la description courte, échappée, dans un <p> ; sinon le nom, dans un <p> ;
    - beginsOn / endsOn : le début / la fin, en ISO 8601 avec le fuseau. Pas de fin :
      endsOn n'est pas envoyé ;
    - physicalAddress : l'adresse, avec geom = "longitude;latitude" si l'adresse a ses
      coordonnées. Pas d'adresse : physicalAddress n'est pas envoyé ;
    - picture : le média déjà envoyé par envoyer_une_image(). Pas de média : pas envoyé ;
    - tags : les noms des tags (toujours envoyés, même vides : sans `tags`,
      updateEvent efface les tags de la copie) ;
    - la participation renvoie vers la billetterie Lespass (EXTERNAL + full_url) ;
    - metadata : l'uuid de l'événement, pour retrouver la copie (chercher_la_copie).
      Renvoyée à chaque updateEvent, elle remplace l'ancienne, sans doublon.
    Les clés sont celles de TYPES_GRAPHQL_DES_CHAMPS_DE_L_EVENEMENT
    (reseaux_sociaux/mobilizon.py).
    / Table of spec §5.3. Optional fields are left out when empty; tags are always
    sent (a missing `tags` clears them on update).

    :param event: l'Event copié
    :param id_du_profil: l'id Mobilizon du profil membre (l'organisateur)
    :param id_du_groupe: l'id Mobilizon du groupe choisi
    :param uuid_du_media: l'uuid renvoyé par envoyer_une_image(), ou None
    :return: dict, clés GraphQL de createEvent / updateEvent
    """
    # La description est obligatoire pour Mobilizon : on prend la première qui existe.
    # La description courte est du texte brut : elle est échappée avant d'aller
    # dans du HTML.
    # / The description is required: first available one; the short one is escaped.
    if event.long_description:
        description_html = event.long_description
    elif event.short_description:
        description_html = f"<p>{escape(event.short_description)}</p>"
    else:
        description_html = f"<p>{escape(event.name)}</p>"

    noms_des_tags = []
    for tag in event.tag.all():
        # Mobilizon refuse TOUTE la mutation si un tag fait moins de 2 ou plus de 40
        # caractères : un tag hors de ces bornes n'est pas envoyé.
        # / Mobilizon rejects the whole mutation for a tag under 2 or over 40 chars.
        le_tag_a_une_longueur_acceptee = 2 <= len(tag.name) <= 40
        if le_tag_a_une_longueur_acceptee:
            noms_des_tags.append(tag.name)

    contenu = {
        "organizerActorId": id_du_profil,
        "attributedToId": id_du_groupe,
        "title": event.name,
        "description": description_html,
        "beginsOn": event.datetime.isoformat(),
        "tags": noms_des_tags,
        "visibility": "PUBLIC",
        "status": "CONFIRMED",
        "draft": False,
        "joinOptions": "EXTERNAL",
        "externalParticipationUrl": event.full_url,
        "metadata": [
            {
                "key": CLE_DE_LA_METADONNEE,
                "value": str(event.uuid),
                "type": "STRING",
            }
        ],
    }

    if event.end_datetime:
        contenu["endsOn"] = event.end_datetime.isoformat()

    adresse = event.postal_address
    if adresse:
        contenu["physicalAddress"] = adresse_pour_mobilizon(adresse)

    if uuid_du_media:
        contenu["picture"] = {"media_uuid": uuid_du_media}

    return contenu


def publier_la_copie_mobilizon(publication):
    """
    Crée la copie de l'événement sur Mobilizon, puis enregistre le succès ou l'échec.
    / Creates the event's copy on Mobilizon, then records the success or the failure.

    LOCALISATION : reseaux_sociaux/copie_mobilizon.py

    APPELÉE PAR publier_une_annonce() (reseaux_sociaux/publication.py), une fois la
    Publication passée à « En cours », HORS de toute transaction : jeton_mobilizon_valide()
    doit être appelée hors transaction (voir sa docstring).
    / Called by publier_une_annonce() once the row is "in progress", outside any
    transaction.

    FLUX :
    1. Mobilizon doit être connecté, avec un groupe choisi. Sinon : échec lisible.
    2. Le jeton d'accès valide (renouvelé sous verrou si besoin).
    3. Cherche une copie déjà présente dans le groupe (métadonnée tibillet:event_uuid).
       Par exemple : la réponse d'une création précédente s'est perdue.
    4. Envoie l'image de l'événement (event.get_img()), s'il en a une.
    5. Copie trouvée : modifie la copie, avec TOUT le contenu (updateEvent efface les
       tags absents). Sinon : crée la copie.
    6. Succès : « publiée », avec l'id Mobilizon, le lien et le nom du fichier image.
       Erreur de Mobilizon : « échec », avec le message.
    / Connected check, valid token, look for an existing copy, upload the image, update
    the found copy with the full content or create one, then record the result.

    Le statut de com' de l'événement n'est JAMAIS touché (décision 6 de la spec) : la
    copie suit la visibilité de l'événement, pas sa communication.
    L'e-mail aux admins, en cas d'échec, est envoyé par l'appelant
    (prevenir_les_admins_si_le_post_d_annonce_echoue, reseaux_sociaux/publication.py).
    / The communication status is NEVER touched. The admin email on failure is sent
    by the caller.

    :param publication: la Publication Mobilizon, à l'état « En cours » (Publication)
    :return: None
    """
    event = publication.event
    configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
    url_instance = configuration_reseaux.mobilizon_url_instance
    groupe_choisi = configuration_reseaux.groupe_mobilizon_choisi()

    try:
        # Mobilizon a pu être déconnecté depuis la création de la Publication : c'est
        # un échec lisible, pas un appel avec une adresse ou un groupe vide.
        # / Mobilizon may have been disconnected since the row was created.
        if not configuration_reseaux.mobilizon_est_connecte() or groupe_choisi is None:
            raise ErreurMobilizon(
                "Mobilizon n'est pas connecté : reconnectez Mobilizon et choisissez "
                "le groupe, puis réenregistrez l'événement."
            )

        jeton = jeton_mobilizon_valide()

        copie_deja_presente = chercher_la_copie(
            url_instance,
            jeton,
            groupe_choisi["nom_d_utilisateur"],
            event.uuid,
        )

        # L'image d'origine, envoyée telle quelle. On garde son nom : une mise à jour
        # ne la renverra que si elle change.
        # / The original image, sent as is; its name is kept for later updates.
        uuid_du_media = None
        nom_de_l_image_envoyee = ""
        image_de_l_evenement = event.get_img()
        if image_de_l_evenement:
            uuid_du_media = envoyer_une_image(
                url_instance,
                jeton,
                image_de_l_evenement.path,
                os.path.basename(image_de_l_evenement.name),
            )
            nom_de_l_image_envoyee = image_de_l_evenement.name

        contenu = contenu_de_la_copie(
            event,
            groupe_choisi["id_du_profil"],
            groupe_choisi["id_du_groupe"],
            uuid_du_media,
        )

        if copie_deja_presente:
            copie_sur_mobilizon = modifier_l_evenement(
                url_instance, jeton, copie_deja_presente["identifiant"], contenu
            )
        else:
            copie_sur_mobilizon = creer_l_evenement(url_instance, jeton, contenu)
    except ErreurMobilizon as erreur:
        # Le client convertit toutes les erreurs de `requests` en ErreurMobilizon. Le
        # message ne cite jamais un jeton (voir reseaux_sociaux/mobilizon.py).
        # / The client converts every requests error; the message never holds a token.
        with transaction.atomic():
            publication.etat = Publication.ETAT_ECHEC
            publication.message_d_erreur = str(erreur)
            publication.traitee_le = timezone.now()
            publication.save(update_fields=["etat", "message_d_erreur", "traitee_le"])
        return

    with transaction.atomic():
        publication.etat = Publication.ETAT_PUBLIEE
        publication.url = copie_sur_mobilizon["url"]
        publication.identifiant_sur_le_reseau = copie_sur_mobilizon["identifiant"]
        publication.image_envoyee = nom_de_l_image_envoyee
        # Une Publication repassée à « prévue » après un échec garde son ancien
        # message : un succès l'efface.
        # / A row planned again after a failure keeps its old message: success clears it.
        publication.message_d_erreur = ""
        publication.traitee_le = timezone.now()
        publication.save(
            update_fields=[
                "etat",
                "url",
                "identifiant_sur_le_reseau",
                "image_envoyee",
                "message_d_erreur",
                "traitee_le",
            ]
        )


def synchroniser_la_copie(event):
    """
    Met la copie Mobilizon en accord avec l'événement qui vient d'être enregistré.
    / Brings the Mobilizon copy in line with the event that was just saved.

    LOCALISATION : reseaux_sociaux/copie_mobilizon.py

    APPELÉE PAR la tâche synchroniser_la_copie_mobilizon (reseaux_sociaux/tasks.py),
    lancée par le signal post_save de l'Event (reseaux_sociaux/signals.py). Elle tourne
    HORS de toute transaction : jeton_mobilizon_valide() l'exige.
    / Called by the synchroniser_la_copie_mobilizon task, outside any transaction.

    FLUX :
    1. L'événement a commencé : rien. Un événement passé ne doit jamais être annoncé
       « Annulé » à ses abonnés (décision 8 de la spec).
    2. Sous verrou de l'événement :
       - pas de Publication Mobilizon : en crée une, due tout de suite, si l'événement
         est copiable. La tâche des annonces la publiera (création de la copie) ;
       - une Publication en échec : la repasse en « prévue », due tout de suite, si
         l'événement est copiable ;
       - une Publication « prévue » ou « En cours » : rien, la tâche des annonces s'en
         occupe.
    3. Une Publication publiée :
       - faite sur une autre instance que l'instance actuelle : rien. Son id n'a pas
         de sens sur la nouvelle instance ;
       - événement copiable : modifie la copie avec TOUT le contenu. L'image n'est
         renvoyée que si son nom a changé ;
       - événement plus copiable (dépublié, archivé, privé…) : annule la copie, une
         seule fois.
    / Started: nothing. Under the event lock: create or re-plan the row. Published:
    other instance -> nothing; copiable -> full update; otherwise -> cancel once.

    La copie n'est JAMAIS créée ici : creer_l_evenement reste à la tâche des annonces
    (publier_la_copie_mobilizon). On écrit seulement la Publication, avec
    save(update_fields=…), jamais event.save() : il relancerait le signal.
    / The copy is NEVER created here; only the Publication is written, never the event.

    Un échec de Mobilizon : le message va dans message_d_erreur, l'état ne change pas,
    et l'erreur remonte. La tâche Celery la réessaie.
    / On a Mobilizon failure: message stored, state unchanged, the error is raised.

    :param event: l'Event qui vient d'être enregistré
    :return: None
    :raises ErreurMobilizon: Mobilizon a refusé la mise à jour, ou est injoignable
    """
    maintenant = timezone.now()
    l_evenement_a_commence = event.datetime <= maintenant
    if l_evenement_a_commence:
        return

    l_evenement_doit_etre_copie = l_evenement_est_copiable(event, maintenant)

    # Le verrou sur l'événement : deux enregistrements rapides d'un événement neuf
    # lancent deux tâches. La seconde attend ici, puis voit la Publication créée par
    # la première : pas de doublon.
    # / Lock on the event: the second task waits, then sees the first one's row.
    with transaction.atomic():
        Event.objects.select_for_update().get(pk=event.pk)
        publication = Publication.objects.filter(
            event=event, reseau=Publication.RESEAU_MOBILIZON
        ).first()

        if publication is None:
            if l_evenement_doit_etre_copie:
                Publication.objects.create(
                    event=event,
                    reseau=Publication.RESEAU_MOBILIZON,
                    format=Publication.FORMAT_EVENEMENT,
                    moment=Publication.MOMENT_AVANT,
                    date_prevue=maintenant,
                    etat=Publication.ETAT_PREVUE,
                )
            return

        if publication.etat == Publication.ETAT_ECHEC:
            if l_evenement_doit_etre_copie:
                publication.etat = Publication.ETAT_PREVUE
                publication.date_prevue = maintenant
                publication.save(update_fields=["etat", "date_prevue"])
            return

    if publication.etat != Publication.ETAT_PUBLIEE:
        return

    configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
    url_instance = configuration_reseaux.mobilizon_url_instance

    # Le lieu a changé d'instance : la copie est restée sur l'ancienne. On n'y touche
    # plus, et on n'envoie pas son id à la nouvelle instance.
    # / The venue changed instance: the old copy is left alone.
    hote_de_la_copie = urlparse(publication.url).hostname
    hote_de_l_instance_actuelle = urlparse(url_instance).hostname
    if hote_de_la_copie != hote_de_l_instance_actuelle:
        return

    # Une copie déjà annulée n'est pas annulée une seconde fois.
    # / An already cancelled copy is not cancelled again.
    if not l_evenement_doit_etre_copie and publication.annulee_sur_le_reseau:
        return

    try:
        jeton = jeton_mobilizon_valide()

        if l_evenement_doit_etre_copie:
            groupe_choisi = configuration_reseaux.groupe_mobilizon_choisi()

            # L'image n'est renvoyée que si elle a changé. Sans `picture`, Mobilizon
            # garde l'image de la copie.
            # / The image is re-sent only if it changed; without `picture`, it is kept.
            uuid_du_media = None
            image_de_l_evenement = event.get_img()
            l_image_a_change = (
                image_de_l_evenement
                and image_de_l_evenement.name != publication.image_envoyee
            )
            if l_image_a_change:
                uuid_du_media = envoyer_une_image(
                    url_instance,
                    jeton,
                    image_de_l_evenement.path,
                    os.path.basename(image_de_l_evenement.name),
                )
                publication.image_envoyee = image_de_l_evenement.name

            # Tout le contenu, toujours : sans `tags`, updateEvent efface les tags.
            # Le statut CONFIRMED rétablit une copie annulée qui redevient visible.
            # / Always the full content; CONFIRMED restores a cancelled copy.
            contenu_envoye_a_mobilizon = contenu_de_la_copie(
                event,
                groupe_choisi["id_du_profil"],
                groupe_choisi["id_du_groupe"],
                uuid_du_media,
            )
            modifier_l_evenement(
                url_instance,
                jeton,
                publication.identifiant_sur_le_reseau,
                contenu_envoye_a_mobilizon,
            )
            publication.annulee_sur_le_reseau = False
        else:
            annuler_l_evenement(
                url_instance, jeton, publication.identifiant_sur_le_reseau
            )
            publication.annulee_sur_le_reseau = True
    except ErreurMobilizon as erreur:
        # Le message ne cite jamais un jeton (voir reseaux_sociaux/mobilizon.py).
        # La Publication reste « publiée » : la copie existe toujours sur Mobilizon.
        # / The message never holds a token; the row stays published.
        publication.message_d_erreur = str(erreur)
        publication.save(update_fields=["message_d_erreur"])
        raise

    publication.mise_a_jour_le = timezone.now()
    publication.message_d_erreur = ""
    publication.save(
        update_fields=[
            "image_envoyee",
            "annulee_sur_le_reseau",
            "mise_a_jour_le",
            "message_d_erreur",
        ]
    )
