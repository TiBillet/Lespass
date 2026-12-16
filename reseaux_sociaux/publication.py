"""
Publication d'une annonce sur un réseau social.
/ Publishing one announcement on a social network.

LOCALISATION : reseaux_sociaux/publication.py

Fonctions :
- texte_final() : le texte d'une Publication, mentions remplacées ;
- empreinte_du_contenu() : l'empreinte d'un fichier image, pour écarter les doublons ;
- publier_une_annonce() : publie une Publication « prévue » et enregistre le résultat.
  Une Publication Mobilizon (la copie de l'événement) passe par
  publier_la_copie_mobilizon() (reseaux_sociaux/copie_mobilizon.py).

APPELÉ PAR :
- reseaux_sociaux/tasks.py (publier_les_annonces_dues_du_lieu), toutes les 10 minutes.

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/SPEC.md (§7.7 et §7.8),
CHANTIER-06-mobilizon.md (§5.3) pour Mobilizon.
"""

import hashlib

from django.db import connection, transaction
from django.utils import timezone
from django.utils import translation
from django.utils.formats import date_format
from django.utils.translation import gettext as _

from AuthBillet.models import TibilletUser
from BaseBillet.models import Configuration, Event
from BaseBillet.tasks import send_email_generique
from reseaux_sociaux.copie_mobilizon import (
    l_evenement_est_copiable,
    publier_la_copie_mobilizon,
)
from reseaux_sociaux.images import (
    TAILLE_POST,
    TAILLE_STORY,
    fabriquer_un_jpeg,
)
from reseaux_sociaux.instagram import ErreurInstagram, publier_sur_instagram
from reseaux_sociaux.mastodon import (
    NOMBRE_MAXIMUM_D_IMAGES,
    ErreurMastodon,
    publier_sur_mastodon,
)
from reseaux_sociaux.models import ConfigurationReseauxSociaux, Publication
from reseaux_sociaux.textes import nettoyer_les_lignes_vides, remplacer_les_mentions

# Un carrousel Instagram a 10 images au plus (SPEC §5).
# / An Instagram carousel has at most 10 images.
NOMBRE_MAXIMUM_D_IMAGES_INSTAGRAM = 10


def empreinte_du_contenu(chemin_de_l_image):
    """
    L'empreinte SHA-256 du contenu d'un fichier image.
    / The SHA-256 digest of an image file's content.

    LOCALISATION : reseaux_sociaux/publication.py

    Sert à ne pas envoyer deux fois la même image dans un post. Une même photo peut
    être l'image principale de l'événement ET une image de sa galerie : Django les
    enregistre sous deux noms différents, mais le contenu est identique (l'original
    est gardé tel qu'envoyé). On compare donc le contenu, jamais le nom.
    Limite : une photo recadrée ou réenregistrée a un autre contenu ; elle n'est pas
    vue comme un doublon.
    / Two uploads of the same photo get two names but the same bytes: compare the
    content, never the name. A re-saved or cropped copy is not detected.

    Une image absente du disque n'est pas lue ici : son envoi échouera plus loin
    avec un message clair (« Image introuvable »). Elle a donc sa propre empreinte,
    faite de son chemin.
    / A missing file is not read here: sending it fails later with a clear message.

    :param chemin_de_l_image: le chemin du fichier sur le disque
    :return: l'empreinte (str)
    """
    try:
        with open(chemin_de_l_image, "rb") as fichier_image:
            return hashlib.sha256(fichier_image.read()).hexdigest()
    except FileNotFoundError:
        return f"fichier-absent:{chemin_de_l_image}"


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

    Après le remplacement des mentions, les lignes vides en trop sont retirées
    (reseaux_sociaux/textes.py, nettoyer_les_lignes_vides) : des mentions vides, ou
    un texte modifié à la main, laissent des lignes vides.
    / Extra blank lines are removed after replacing the mentions.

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
        mentions_du_reseau = preparation.mentions_mastodon
    else:
        texte = preparation.texte_instagram
        mentions_du_reseau = preparation.mentions_instagram

    texte_avec_les_mentions = remplacer_les_mentions(texte, mentions_du_reseau)
    return nettoyer_les_lignes_vides(texte_avec_les_mentions)


def prevenir_les_admins_si_le_post_d_annonce_echoue(publication):
    """
    Envoie un e-mail aux admins du lieu quand le post « avant l'événement » (J-7 par
    défaut) a échoué, sur Instagram ou Mastodon, ou quand la copie de l'événement sur
    Mobilizon n'a pas pu être créée. Les stories et la relance du jour J n'envoient
    pas d'e-mail : leur échec se lit dans l'onglet de l'événement, la liste des
    publications et le récap du matin.
    / Emails the venue admins when the "before the event" post failed, or when the
    event's copy on Mobilizon could not be created.

    LOCALISATION : reseaux_sociaux/publication.py

    Appelée par publier_une_annonce(), APRÈS l'écriture de l'échec en base : un e-mail
    qui ne part pas (SMTP) ne doit pas effacer l'échec. On est déjà dans le worker
    Celery, dans le schéma du lieu : l'e-mail part directement.
    Destinataires : les admins du lieu, sinon l'adresse du lieu (Configuration.email),
    comme booking/tasks.py (send_booking_request_admin).
    / Called after the failure is written. Recipients: venue admins, else Configuration.email.

    :param publication: la Publication en échec, déjà écrite en base (Publication)
    :return: None
    """
    # Appelée seulement sur un échec : il reste à savoir si c'est le post d'annonce,
    # ou la copie Mobilizon.
    # / Only called on a failure: check it is the announcement post, or the copy.
    c_est_le_post_d_annonce = (
        publication.moment == Publication.MOMENT_AVANT
        and publication.format == Publication.FORMAT_POST
    )
    c_est_la_copie_mobilizon = publication.reseau == Publication.RESEAU_MOBILIZON
    if not c_est_le_post_d_annonce and not c_est_la_copie_mobilizon:
        return

    configuration_du_lieu = Configuration.get_solo()
    adresses_des_admins = list(
        TibilletUser.objects.filter(client_admin=connection.tenant).values_list(
            "email", flat=True
        )
    )
    if not adresses_des_admins and configuration_du_lieu.email:
        adresses_des_admins = [configuration_du_lieu.email]
    if not adresses_des_admins:
        return

    event = publication.event
    domaine_du_lieu = connection.tenant.get_primary_domain().domain
    date_de_l_evenement = date_format(
        timezone.localtime(event.datetime, configuration_du_lieu.get_tzinfo()),
        "SHORT_DATETIME_FORMAT",
    )

    # Le worker n'a pas de langue active : on prend celle du lieu.
    # / The worker has no active language: use the venue's.
    with translation.override(configuration_du_lieu.language):
        # La copie Mobilizon n'est pas un post : elle a ses propres phrases.
        # / The Mobilizon copy is not a post: it has its own wording.
        if c_est_la_copie_mobilizon:
            titre_de_l_email = _(
                "la copie d'un événement sur Mobilizon n'est pas partie"
            )
            texte_de_l_email = _(
                "La copie de l'événement sur Mobilizon a échoué. Elle ne sera pas "
                "renvoyée automatiquement : corrigez le problème, puis réenregistrez "
                "l'événement."
            )
        else:
            titre_de_l_email = _("l'annonce d'un événement n'est pas partie")
            texte_de_l_email = _(
                "Le post d'annonce sur %(reseau)s a échoué. Il ne sera pas renvoyé "
                "automatiquement : corrigez le problème, puis réenregistrez l'événement."
            ) % {"reseau": publication.get_reseau_display()}

        contexte_de_l_email = {
            "username": _("Administrateur"),
            "title": f"{configuration_du_lieu.organisation} : " + titre_de_l_email,
            "sub_title": _("Réseaux sociaux"),
            "main_text": texte_de_l_email,
            "table_info": {
                _("Événement"): event.name,
                _("Date de l'événement"): date_de_l_evenement,
                _("Réseau"): publication.get_reseau_display(),
                _("Erreur"): publication.message_d_erreur,
            },
            "button": {
                "text": _("Ouvrir l'événement"),
                "url": (
                    f"https://{domaine_du_lieu}/admin/BaseBillet/event/{event.pk}/change/"
                    "#preparation_communication"
                ),
            },
            "end_text": _("Merci"),
            "signature": _("Marvin, le TiBillet robot"),
        }
    send_email_generique(context=contexte_de_l_email, email=adresses_des_admins)


def passer_l_evenement_a_faite_s_il_ne_reste_rien_de_prevu(event):
    """
    L'événement « Programmée » qui n'a plus aucune Publication prévue passe à « Publiée ».
    / A scheduled event with no planned Publication left becomes "published".

    LOCALISATION : reseaux_sociaux/publication.py

    Une Publication « En cours » ne compte pas comme prévue : elle est déjà partie
    vers le réseau, ou elle est bloquée et visible dans l'onglet de l'événement.
    Seules les annonces (Instagram, Mastodon) comptent : la copie Mobilizon suit la
    visibilité de l'événement, pas sa communication (CHANTIER-06-mobilizon.md,
    décision 6). Une copie Mobilizon prévue n'empêche donc pas la com' d'être faite.
    Le statut est relu EN BASE par le filtre de l'update() : l'admin a pu le changer
    pendant l'appel au réseau, et l'objet en mémoire serait alors périmé.
    / An "in progress" Publication is not planned. Only announcements (Instagram,
    Mastodon) count, never the Mobilizon copy. The status is re-read from the
    database by the update() filter: the in-memory object may be stale.

    :param event: l'événement (Event)
    :return: None
    """
    il_reste_des_annonces_prevues = Publication.objects.filter(
        event=event,
        etat=Publication.ETAT_PREVUE,
        reseau__in=[Publication.RESEAU_INSTAGRAM, Publication.RESEAU_MASTODON],
    ).exists()
    if il_reste_des_annonces_prevues:
        return

    nombre_d_evenements_passes_a_faite = Event.objects.filter(
        pk=event.pk, statut_communication=Event.COMMUNICATION_PROGRAMMEE
    ).update(statut_communication=Event.COMMUNICATION_FAITE)
    if nombre_d_evenements_passes_a_faite:
        event.statut_communication = Event.COMMUNICATION_FAITE


def publier_une_annonce(publication_uuid):
    """
    Publie une Publication « prévue », puis enregistre le succès ou l'échec.
    / Publishes one planned Publication, then records the success or the failure.

    LOCALISATION : reseaux_sociaux/publication.py

    PAS DE DOUBLE PUBLICATION, EN TROIS TEMPS :
    1. Une transaction courte prend l'annonce. La ligne est verrouillée
       (select_for_update) ; une ligne déjà verrouillée par un autre worker est
       sautée (skip_locked). On ne prend que l'état « prévue », et l'annonce passe
       à « En cours » avant la fin de la transaction. Un autre worker ne la voit
       donc plus jamais « prévue ».
    2. L'appel au réseau se fait HORS de toute transaction. Il peut durer plusieurs
       minutes (un carrousel Instagram attend chacune de ses images). Une transaction
       ouverte pendant ce temps garderait le verrou de la ligne : l'admin qui
       enregistre l'événement resterait bloqué. Et si le worker était arrêté (limite
       de temps de Celery) après la publication réelle, l'annulation de la
       transaction remettrait l'annonce à « prévue » : elle partirait une seconde fois.
    3. Une transaction courte écrit le résultat : « publiée » ou « échec ».
    Une annonce qui reste « En cours » (worker arrêté, erreur imprévue pendant
    l'étape 2) n'est jamais reprise automatiquement : elle a peut-être été publiée.
    Elle reste visible dans l'onglet de l'événement. SPEC §7.7 : pas de nouvel
    essai automatique.
    / Three steps: a short transaction takes the row and sets it "in progress"; the
    network call runs OUTSIDE any transaction; a short transaction writes the result.
    An "in progress" row is never retried automatically.

    LA COPIE MOBILIZON passe par les mêmes trois temps, avec deux différences :
    elle ne touche JAMAIS le statut de com' de l'événement, et elle n'a besoin ni
    de PreparationCommunication ni de texte (CHANTIER-06-mobilizon.md, §5.3).
    / The Mobilizon copy follows the same three steps, never touches the
    communication status, and needs no preparation nor text.

    FLUX :
    1. Prendre la Publication « prévue ». Rien trouvé : on s'arrête.
       - Garde-fou : l'événement est dépublié ou archivé (action de ligne
         « archiver » de la liste admin, API v2 : ils ne passent pas par la fiche)
         -> ses annonces prévues (Instagram, Mastodon) sont supprimées, le statut
         revient à « Com' à faire », rien ne part.
       - Copie Mobilizon : l'événement n'est plus copiable (dépublié, archivé,
         privé, commencé, sous-événement ou externe : l_evenement_est_copiable)
         -> « échec », sans appel au réseau ni e-mail, sans toucher au statut.
       - L'événement a commencé -> « échec » (« Trop tard »), sans appel au réseau.
         Le statut ne revient PAS à « Com' à faire » : relancer ne servirait à
         rien. L'événement « Programmée » sans autre annonce prévue passe à « Publiée »
         (pas pour une copie Mobilizon, qui ne touche pas le statut).
       - Sinon, la Publication passe à « En cours ».
    2. Publier. Mobilizon : publier_la_copie_mobilizon() crée la copie, écrit le
       résultat, et l'échec envoie l'e-mail aux admins. On s'arrête là.
       Mastodon : l'image du post (image_post) si elle est remplie, sinon
       l'image d'origine de event.get_img(), puis les images du carrousel dans
       l'ordre (`order`), 4 au plus. Toujours le fichier d'origine, jamais une
       variation : l'image de repli (lieu, configuration) n'a pas forcément les
       mêmes variations que celle de l'événement.
       Instagram : l'image de remplacement du format (image_post ou image_story),
       sinon event.get_img() ; pour un post, puis le carrousel dans l'ordre, 10 au
       plus. Une story n'a qu'une image. Chaque image devient un JPEG aux dimensions du format, recadré ou sur un fond
       flouté selon le choix de l'événement (mode_image_post, mode_image_story)
       (reseaux_sociaux/images.py), nommé « <uuid de la Publication>-<rang> ».
       Sans aucune image, c'est un échec : Instagram ne publie pas de texte seul.
       Une story n'a pas de permalink : son lien est la page des stories du compte.
    3. Succès -> « publiée », avec le lien et l'identifiant du post ; l'événement
       « Programmée » sans autre annonce prévue passe à « Publiée ».
       Erreur du réseau -> « échec », avec le message, et l'événement passe à
       « En erreur ». Pas de nouvel essai automatique : une personne repasse
       l'événement à « À programmer ». Les autres annonces prévues partent à leur
       heure. L'échec apparaît dans le récap du matin (Administration/recap_quotidien.py,
       rubrique « Communication publiée »).
       Un post « avant l'événement » en échec (erreur du réseau ou « Trop tard »)
       envoie un e-mail aux admins du lieu (prevenir_les_admins_si_le_post_d_annonce_echoue).

    Le statut de l'événement est écrit avec update(), jamais avec event.save() :
    save() relancerait tout Event.save() et le signal SEO. L'objet en mémoire est
    mis à jour aussi.
    / The status is written with update(), never event.save().

    :param publication_uuid: l'uuid de la Publication (UUID ou str)
    :return: None
    """
    # --- 1. Prendre l'annonce, dans une transaction courte ---
    # / 1. Take the announcement, in a short transaction.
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

        c_est_la_copie_mobilizon = publication.reseau == Publication.RESEAU_MOBILIZON

        # Garde-fou de la copie Mobilizon : l'événement doit être encore copiable
        # (publié, pas archivé, pas commencé, fédérable, ni sous-événement ni externe).
        # Il a pu devenir privé dans les minutes avant la tâche : sans ce test, il
        # serait copié en public sur le fédiverse.
        # La copie ne touche jamais le statut de com', ni les annonces : elle
        # passe seulement en échec, visible dans l'onglet de l'événement.
        # / Mobilizon copy safeguard: the event must still be copiable; on failure
        # the copy only fails, the status and the announcements are untouched.
        if c_est_la_copie_mobilizon and not l_evenement_est_copiable(
            event, timezone.now()
        ):
            publication.etat = Publication.ETAT_ECHEC
            publication.message_d_erreur = (
                "L'événement n'est plus copiable "
                "(dépublié, archivé, privé ou commencé)."
            )
            publication.traitee_le = timezone.now()
            publication.save(update_fields=["etat", "message_d_erreur", "traitee_le"])
            return

        # Garde-fou : un événement dépublié ou archivé n'est jamais annoncé.
        # / Safeguard: an unpublished or archived event is never announced.
        l_evenement_est_visible = event.published and not event.archived
        if not l_evenement_est_visible:
            # Seules les annonces prévues sont supprimées : la copie Mobilizon suit
            # sa propre règle, juste au-dessus.
            # / Only planned announcements are deleted; the copy has its own rule.
            Publication.objects.filter(
                event=event,
                etat=Publication.ETAT_PREVUE,
                reseau__in=[Publication.RESEAU_INSTAGRAM, Publication.RESEAU_MASTODON],
            ).delete()
            Event.objects.filter(pk=event.pk).update(
                statut_communication=Event.COMMUNICATION_A_FAIRE
            )
            event.statut_communication = Event.COMMUNICATION_A_FAIRE
            return

        # Jamais d'annonce après le début de l'événement. La programmation n'en crée
        # pas, mais une annonce peut devenir due trop tard (date de l'événement
        # avancée par l'API, tâche arrêtée plusieurs heures).
        # / Never an announcement after the event has started.
        l_evenement_a_commence = event.datetime <= timezone.now()
        if l_evenement_a_commence:
            publication.etat = Publication.ETAT_ECHEC
            publication.message_d_erreur = "Trop tard : l'événement a commencé."
            publication.traitee_le = timezone.now()
            publication.save(update_fields=["etat", "message_d_erreur", "traitee_le"])
            # La copie Mobilizon ne touche jamais le statut de com'.
            # / The Mobilizon copy never touches the communication status.
            if not c_est_la_copie_mobilizon:
                passer_l_evenement_a_faite_s_il_ne_reste_rien_de_prevu(event)
        else:
            publication.etat = Publication.ETAT_EN_COURS
            publication.save(update_fields=["etat"])

    # Trop tard : l'échec est écrit (transaction terminée), on prévient puis on s'arrête.
    # / Too late: the failure is committed; warn the admins, then stop.
    if l_evenement_a_commence:
        prevenir_les_admins_si_le_post_d_annonce_echoue(publication)
        return

    # --- 2. Appeler le réseau, HORS transaction (voir la docstring) ---
    # / 2. Call the network, OUTSIDE any transaction (see the docstring).

    # La copie Mobilizon passe AVANT la lecture de preparation_communication et de
    # texte_final() : elle n'en a pas besoin, et un événement sans
    # PreparationCommunication lèverait une erreur ici.
    # / The Mobilizon copy goes BEFORE reading the preparation and the text: it
    # needs neither, and an event without a preparation would raise here.
    if c_est_la_copie_mobilizon:
        publier_la_copie_mobilizon(publication)
        if publication.etat == Publication.ETAT_ECHEC:
            prevenir_les_admins_si_le_post_d_annonce_echoue(publication)
        return

    configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
    preparation = event.preparation_communication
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

            # L'image du post, sinon l'image de l'événement, puis le carrousel,
            # 4 images au plus.
            # / The post image, else the event's image, then the carousel, 4 at most.
            # Une image déjà dans la liste (même contenu) n'est pas ajoutée une
            # seconde fois, et ne prend donc pas une place des 4.
            # / An image already in the list (same content) is skipped and takes no slot.
            chemins_des_images = []
            empreintes_deja_ajoutees = set()
            if preparation.image_post:
                chemins_des_images.append(preparation.image_post.path)
                empreintes_deja_ajoutees.add(
                    empreinte_du_contenu(preparation.image_post.path)
                )
            else:
                image_principale = event.get_img()
                if image_principale:
                    chemins_des_images.append(image_principale.path)
                    empreintes_deja_ajoutees.add(
                        empreinte_du_contenu(image_principale.path)
                    )
            for diapositive in event.carrousel.order_by("order"):
                if len(chemins_des_images) >= NOMBRE_MAXIMUM_D_IMAGES:
                    break
                empreinte_de_la_diapositive = empreinte_du_contenu(diapositive.img.path)
                if empreinte_de_la_diapositive in empreintes_deja_ajoutees:
                    continue
                chemins_des_images.append(diapositive.img.path)
                empreintes_deja_ajoutees.add(empreinte_de_la_diapositive)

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
            # Chaque format a son image de remplacement, sa taille et sa mise en forme
            # (choisie sous son aperçu, dans l'onglet de l'événement).
            # / Each format has its replacement image, size and layout.
            if la_publication_est_une_story:
                image_de_remplacement = preparation.image_story
                taille_des_images = TAILLE_STORY
                mode_des_images = preparation.mode_image_story
            else:
                image_de_remplacement = preparation.image_post
                taille_des_images = TAILLE_POST
                mode_des_images = preparation.mode_image_post

            # L'image de remplacement du format, sinon l'image de l'événement.
            # / The format's replacement image, else the event's image.
            chemins_des_images = []
            empreintes_deja_ajoutees = set()
            if image_de_remplacement:
                chemins_des_images.append(image_de_remplacement.path)
                empreintes_deja_ajoutees.add(
                    empreinte_du_contenu(image_de_remplacement.path)
                )
            else:
                image_principale = event.get_img()
                if image_principale:
                    chemins_des_images.append(image_principale.path)
                    empreintes_deja_ajoutees.add(
                        empreinte_du_contenu(image_principale.path)
                    )

            # Un post ajoute le carrousel, 10 images au plus en tout. Une image déjà
            # dans la liste (même contenu) n'est pas ajoutée une seconde fois.
            # / A post adds the carousel, at most 10 images; same-content images skipped.
            if not la_publication_est_une_story:
                for diapositive in event.carrousel.order_by("order"):
                    if len(chemins_des_images) >= NOMBRE_MAXIMUM_D_IMAGES_INSTAGRAM:
                        break
                    empreinte_de_la_diapositive = empreinte_du_contenu(
                        diapositive.img.path
                    )
                    if empreinte_de_la_diapositive in empreintes_deja_ajoutees:
                        continue
                    chemins_des_images.append(diapositive.img.path)
                    empreintes_deja_ajoutees.add(empreinte_de_la_diapositive)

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
                url_du_jpeg = fabriquer_un_jpeg(
                    chemin_de_l_image,
                    taille_des_images,
                    f"{publication.uuid}-{rang_de_l_image}",
                    mode=mode_des_images,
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
    except (ErreurMastodon, ErreurInstagram) as erreur:
        # Les deux clients convertissent toutes les erreurs de `requests` en
        # ErreurMastodon ou ErreurInstagram. Le message cite le code HTTP et la
        # réponse, jamais le jeton (voir reseaux_sociaux/mastodon.py et instagram.py).
        # / Both clients convert every requests error. The message never holds the token.
        with transaction.atomic():
            publication.etat = Publication.ETAT_ECHEC
            publication.message_d_erreur = str(erreur)
            publication.traitee_le = timezone.now()
            publication.save(update_fields=["etat", "message_d_erreur", "traitee_le"])

            Event.objects.filter(pk=event.pk).update(
                statut_communication=Event.COMMUNICATION_EN_ERREUR
            )
        event.statut_communication = Event.COMMUNICATION_EN_ERREUR
        prevenir_les_admins_si_le_post_d_annonce_echoue(publication)
        return

    # --- 3. Écrire le succès, dans une transaction courte ---
    # / 3. Write the success, in a short transaction.
    with transaction.atomic():
        publication.etat = Publication.ETAT_PUBLIEE
        publication.url = resultat["url"]
        publication.identifiant_sur_le_reseau = resultat["identifiant"]
        publication.traitee_le = timezone.now()
        publication.save(
            update_fields=["etat", "url", "identifiant_sur_le_reseau", "traitee_le"]
        )

        # Plus aucune annonce prévue : la com' de l'événement est faite.
        # / No planned announcement left: the event's communication is done.
        passer_l_evenement_a_faite_s_il_ne_reste_rien_de_prevu(event)
