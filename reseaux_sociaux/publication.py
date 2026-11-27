"""
Publication d'une annonce sur un réseau social.
/ Publishing one announcement on a social network.

LOCALISATION : reseaux_sociaux/publication.py

Deux fonctions :
- texte_final() : le texte d'une Publication, mentions remplacées ;
- publier_une_annonce() : publie une Publication « prévue » et enregistre le résultat.

APPELÉ PAR :
- reseaux_sociaux/tasks.py (publier_les_annonces_dues_du_lieu), toutes les 10 minutes.

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/SPEC.md (§7.7 et §7.8)
"""

import requests
from django.db import transaction
from django.utils import timezone

from BaseBillet.models import Event
from reseaux_sociaux.images import (
    TAILLE_POST,
    TAILLE_STORY,
    fabriquer_un_jpeg_recadre,
)
from reseaux_sociaux.instagram import ErreurInstagram, publier_sur_instagram
from reseaux_sociaux.mastodon import (
    NOMBRE_MAXIMUM_D_IMAGES,
    ErreurMastodon,
    publier_sur_mastodon,
)
from reseaux_sociaux.models import ConfigurationReseauxSociaux, Publication
from reseaux_sociaux.textes import remplacer_les_mentions

# Un carrousel Instagram a 10 images au plus (SPEC §5).
# / An Instagram carousel has at most 10 images.
NOMBRE_MAXIMUM_D_IMAGES_INSTAGRAM = 10


def texte_final(publication):
    """
    Le texte à envoyer pour une Publication, avec les mentions remplacées.
    / The text to send for a Publication, with the mentions replaced.

    LOCALISATION : reseaux_sociaux/publication.py

    Le texte vient de la PreparationCommunication de l'événement :
    - une story Instagram n'a pas de texte : "" ;
    - Mastodon, jour J (la relance) : texte_relance_mastodon ;
    - Mastodon, avant : texte_mastodon ;
    - Instagram, post : texte_instagram.

    :param publication: la Publication (Publication)
    :return: le texte final (str)
    """
    if publication.format == Publication.FORMAT_STORY:
        return ""

    preparation = publication.event.preparation_communication

    if publication.reseau == Publication.RESEAU_MASTODON:
        if publication.moment == Publication.MOMENT_JOUR_J:
            texte = preparation.texte_relance_mastodon
        else:
            texte = preparation.texte_mastodon
    else:
        texte = preparation.texte_instagram

    return remplacer_les_mentions(
        texte, publication.reseau, preparation.comptes_a_mentionner.all()
    )


def publier_une_annonce(publication_uuid):
    """
    Publie une Publication « prévue », puis enregistre le succès ou l'échec.
    / Publishes one planned Publication, then records the success or the failure.

    LOCALISATION : reseaux_sociaux/publication.py

    PAS DE DOUBLE PUBLICATION :
    Tout se passe dans une transaction. La ligne de la Publication est verrouillée
    (select_for_update), et une ligne déjà verrouillée par un autre worker est sautée
    (skip_locked). On ne prend que l'état « prévue ». L'appel au réseau se fait
    PENDANT que le verrou est tenu : c'est le verrou qui empêche un second worker de
    prendre la même ligne. Une Publication déjà prise ou déjà traitée ne part donc pas.
    / Row lock held during the HTTP call: a second worker cannot take the same row.

    FLUX :
    1. Verrouiller la Publication « prévue ». Rien trouvé : on s'arrête.
    2. Garde-fou : l'événement est dépublié ou archivé (action de ligne « archiver »
       de la liste admin, API v2 : ils ne passent pas par la fiche) -> ses Publication
       prévues sont supprimées, le statut revient à « Com' en attente », rien ne part.
    3. Publier. Mastodon : l'image d'origine de event.get_img() si elle existe, puis
       les images du carrousel dans l'ordre (`order`), 4 au plus. Toujours le fichier
       d'origine, jamais une variation : l'image de repli (lieu, configuration) n'a pas
       forcément les mêmes variations que celle de l'événement.
       Instagram : l'image de remplacement du format (image_post ou image_story),
       sinon event.get_img() ; pour un post, puis le carrousel dans l'ordre, 10 au
       plus. Une story n'a qu'une image. Chaque image devient un JPEG recadré
       (reseaux_sociaux/images.py), nommé « <uuid de la Publication>-<rang> ».
       Sans aucune image, c'est un échec : Instagram ne publie pas de texte seul.
       Une story n'a pas de permalink : son lien est la page des stories du compte.
    4. Succès -> « publiée », avec le lien et l'identifiant du post.
       Erreur du réseau -> « échec », avec le message, et l'événement revient à
       « Com' en attente ». Pas de nouvel essai automatique.
    5. L'événement est « Programmée » et n'a plus de Publication prévue -> « Faite ».

    Le statut de l'événement est écrit avec update(), jamais avec event.save() :
    save() relancerait tout Event.save() et le signal SEO. L'objet en mémoire est
    mis à jour aussi.
    / The status is written with update(), never event.save().

    :param publication_uuid: l'uuid de la Publication (UUID ou str)
    :return: None
    """
    with transaction.atomic():
        publication = (
            Publication.objects.select_for_update(skip_locked=True)
            .filter(uuid=publication_uuid, etat=Publication.ETAT_PREVUE)
            .first()
        )
        if publication is None:
            # Déjà prise par un autre worker, ou déjà traitée.
            # / Already taken by another worker, or already processed.
            return

        event = publication.event
        publications_prevues_de_l_evenement = Publication.objects.filter(
            event=event, etat=Publication.ETAT_PREVUE
        )

        # Garde-fou : un événement dépublié ou archivé n'est jamais annoncé.
        # / Safeguard: an unpublished or archived event is never announced.
        l_evenement_est_visible = event.published and not event.archived
        if not l_evenement_est_visible:
            publications_prevues_de_l_evenement.delete()
            Event.objects.filter(pk=event.pk).update(
                statut_communication=Event.COMMUNICATION_EN_ATTENTE
            )
            event.statut_communication = Event.COMMUNICATION_EN_ATTENTE
            return

        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        texte = texte_final(publication)

        try:
            if publication.reseau == Publication.RESEAU_MASTODON:
                # Le compte a pu être déconnecté après la programmation : c'est un
                # échec lisible, pas un appel avec une adresse ou un jeton vide.
                # / The account may have been disconnected since scheduling.
                if not configuration_reseaux.mastodon_est_connecte():
                    raise ErreurMastodon(
                        "Mastodon n'est pas connecté : reconnectez le compte "
                        "puis réenregistrez l'événement."
                    )

                # L'image principale d'abord, puis le carrousel, 4 images au plus.
                # / Main image first, then the carousel, at most 4 images.
                chemins_des_images = []
                image_principale = event.get_img()
                if image_principale:
                    chemins_des_images.append(image_principale.path)
                for diapositive in event.carrousel.order_by("order"):
                    if len(chemins_des_images) >= NOMBRE_MAXIMUM_D_IMAGES:
                        break
                    chemins_des_images.append(diapositive.img.path)

                resultat = publier_sur_mastodon(
                    url_instance=configuration_reseaux.mastodon_url_instance,
                    jeton=configuration_reseaux.get_jeton_mastodon(),
                    texte=texte,
                    chemins_des_images=chemins_des_images,
                )
            else:
                # Le compte a pu être déconnecté après la programmation.
                # / The account may have been disconnected since scheduling.
                if not configuration_reseaux.instagram_est_connecte():
                    raise ErreurInstagram(
                        "Instagram n'est pas connecté : reconnectez le compte "
                        "puis réenregistrez l'événement."
                    )

                la_publication_est_une_story = (
                    publication.format == Publication.FORMAT_STORY
                )
                preparation = event.preparation_communication
                if la_publication_est_une_story:
                    image_de_remplacement = preparation.image_story
                    taille_des_images = TAILLE_STORY
                else:
                    image_de_remplacement = preparation.image_post
                    taille_des_images = TAILLE_POST

                # L'image de remplacement du format, sinon l'image de l'événement.
                # / The format's replacement image, else the event's image.
                chemins_des_images = []
                if image_de_remplacement:
                    chemins_des_images.append(image_de_remplacement.path)
                else:
                    image_principale = event.get_img()
                    if image_principale:
                        chemins_des_images.append(image_principale.path)

                # Un post ajoute le carrousel, 10 images au plus en tout.
                # / A post adds the carousel, at most 10 images in all.
                if not la_publication_est_une_story:
                    for diapositive in event.carrousel.order_by("order"):
                        if len(chemins_des_images) >= NOMBRE_MAXIMUM_D_IMAGES_INSTAGRAM:
                            break
                        chemins_des_images.append(diapositive.img.path)

                if not chemins_des_images:
                    raise ErreurInstagram(
                        "Aucune image : Instagram ne publie pas sans image. "
                        "Ajoutez une image à l'événement ou une image de "
                        "remplacement, puis réenregistrez l'événement."
                    )

                urls_des_images = []
                rang_de_l_image = 0
                for chemin_de_l_image in chemins_des_images:
                    rang_de_l_image += 1
                    url_du_jpeg = fabriquer_un_jpeg_recadre(
                        chemin_de_l_image,
                        taille_des_images,
                        f"{publication.uuid}-{rang_de_l_image}",
                    )
                    urls_des_images.append(url_du_jpeg)

                resultat = publier_sur_instagram(
                    identifiant_utilisateur=configuration_reseaux.instagram_identifiant_utilisateur,
                    jeton=configuration_reseaux.get_jeton_instagram(),
                    format=publication.format,
                    texte=texte,
                    urls_des_images=urls_des_images,
                )

                # Instagram ne donne pas de permalink à une story : le lien est la
                # page des stories du compte.
                # / No permalink for a story: link to the account's stories page.
                if la_publication_est_une_story and not resultat["url"]:
                    resultat["url"] = (
                        "https://www.instagram.com/stories/"
                        f"{configuration_reseaux.instagram_nom_du_compte}/"
                    )
        except (ErreurMastodon, ErreurInstagram, requests.RequestException) as erreur:
            # Le message vient de l'exception : il cite le code HTTP et la réponse,
            # jamais le jeton (voir reseaux_sociaux/mastodon.py et instagram.py).
            # / The message comes from the exception: never the token.
            publication.etat = Publication.ETAT_ECHEC
            publication.message_d_erreur = str(erreur)
            publication.traitee_le = timezone.now()
            publication.save(update_fields=["etat", "message_d_erreur", "traitee_le"])

            Event.objects.filter(pk=event.pk).update(
                statut_communication=Event.COMMUNICATION_EN_ATTENTE
            )
            event.statut_communication = Event.COMMUNICATION_EN_ATTENTE
            return

        publication.etat = Publication.ETAT_PUBLIEE
        publication.url = resultat["url"]
        publication.identifiant_sur_le_reseau = resultat["identifiant"]
        publication.traitee_le = timezone.now()
        publication.save(
            update_fields=["etat", "url", "identifiant_sur_le_reseau", "traitee_le"]
        )

        # Plus aucune annonce prévue : la com' de l'événement est faite.
        # / No planned announcement left: the event's communication is done.
        l_evenement_est_programme = (
            event.statut_communication == Event.COMMUNICATION_PROGRAMMEE
        )
        il_reste_des_annonces_prevues = publications_prevues_de_l_evenement.exists()
        if l_evenement_est_programme and not il_reste_des_annonces_prevues:
            Event.objects.filter(pk=event.pk).update(
                statut_communication=Event.COMMUNICATION_FAITE
            )
            event.statut_communication = Event.COMMUNICATION_FAITE
