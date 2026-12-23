"""
Programmation des annonces d'un événement sur les réseaux sociaux.
/ Scheduling an event's announcements on social networks.

LOCALISATION : reseaux_sociaux/programmation.py

Trois fonctions :
- calculer_les_annonces() : la liste des annonces d'un événement et leurs dates ;
- verifier_avant_de_programmer() : ce qui manque pour programmer (messages d'erreur) ;
- synchroniser_les_publications() : met les Publication et le statut de communication
  de l'événement en accord avec ce que l'admin vient d'enregistrer.

Ce module ne publie rien. La publication est faite plus tard par une tâche Celery,
qui lit les Publication « prévues » dont la date est passée.
/ This module publishes nothing. A Celery task later sends the due planned Publications.

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/SPEC.md (§7.6 et §7.8)
"""

from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from BaseBillet.models import Configuration, Event
from reseaux_sociaux.models import (
    ConfigurationReseauxSociaux,
    PreparationCommunication,
    Publication,
)
from reseaux_sociaux.textes import erreurs_de_longueur


def calculer_les_annonces(event, configuration_reseaux, maintenant):
    """
    Calcule les annonces d'un événement : réseau, format, moment et date prévue.
    / Computes an event's announcements: network, format, moment and planned date.

    LOCALISATION : reseaux_sociaux/programmation.py

    La table des annonces (« J » = le jour de l'événement, en heure locale du lieu) :
    - Instagram, post, avant : J moins `jours_avant_le_post`, à `heure_du_post` ;
    - Instagram, story, veille : J moins 1, à `heure_story_veille` ;
    - Instagram, story, jour J : J, à `heure_story_jour_j` ;
    - Mastodon, post, avant : J moins `jours_avant_le_post`, à `heure_du_post` ;
    - Mastodon, post, jour J (la relance) : J, à `heure_relance_mastodon`.

    Seuls les réseaux connectés ont des annonces.

    Les dates passées :
    - l'événement a déjà commencé : aucune annonce ;
    - une annonce « avant » dont la date est passée part tout de suite (date = maintenant) ;
    - une annonce « veille » ou « jour J » dont la date est passée n'est pas gardée ;
    - une annonce prévue à l'heure du début de l'événement, ou après, n'est pas gardée.

    :param event: l'événement (Event)
    :param configuration_reseaux: la ConfigurationReseauxSociaux du lieu
    :param maintenant: le moment présent (datetime aware), passé en paramètre pour les tests
    :return: une liste de dict {"reseau", "format", "moment", "date_prevue"}
    """
    # Un événement déjà commencé n'a plus rien à annoncer.
    # / An event that has started has nothing left to announce.
    l_evenement_a_deja_commence = event.datetime <= maintenant
    if l_evenement_a_deja_commence:
        return []

    # « J » est la date LOCALE de l'événement : un concert à 0 h 30 heure de Paris
    # est encore la veille en UTC.
    # / "J" is the event's LOCAL date.
    fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
    jour_de_l_evenement = event.datetime.astimezone(fuseau_du_lieu).date()

    # La table des annonces des réseaux connectés.
    # Chaque ligne : (réseau, format, moment, nombre de jours avant J, heure locale).
    # / The announcement table of the connected networks.
    table_des_annonces = []
    if configuration_reseaux.instagram_est_connecte():
        table_des_annonces.append(
            (
                Publication.RESEAU_INSTAGRAM,
                Publication.FORMAT_POST,
                Publication.MOMENT_AVANT,
                configuration_reseaux.jours_avant_le_post,
                configuration_reseaux.heure_du_post,
            )
        )
        table_des_annonces.append(
            (
                Publication.RESEAU_INSTAGRAM,
                Publication.FORMAT_STORY,
                Publication.MOMENT_VEILLE,
                1,
                configuration_reseaux.heure_story_veille,
            )
        )
        table_des_annonces.append(
            (
                Publication.RESEAU_INSTAGRAM,
                Publication.FORMAT_STORY,
                Publication.MOMENT_JOUR_J,
                0,
                configuration_reseaux.heure_story_jour_j,
            )
        )
    if configuration_reseaux.mastodon_est_connecte():
        table_des_annonces.append(
            (
                Publication.RESEAU_MASTODON,
                Publication.FORMAT_POST,
                Publication.MOMENT_AVANT,
                configuration_reseaux.jours_avant_le_post,
                configuration_reseaux.heure_du_post,
            )
        )
        table_des_annonces.append(
            (
                Publication.RESEAU_MASTODON,
                Publication.FORMAT_POST,
                Publication.MOMENT_JOUR_J,
                0,
                configuration_reseaux.heure_relance_mastodon,
            )
        )

    annonces = []
    for (
        reseau,
        format_de_l_annonce,
        moment,
        jours_avant,
        heure_locale,
    ) in table_des_annonces:
        jour_de_l_annonce = jour_de_l_evenement - timedelta(days=jours_avant)

        # On construit l'heure locale avec le fuseau zoneinfo du lieu. zoneinfo
        # calcule le décalage de CE jour-là (heure d'été ou d'hiver). Ne jamais
        # utiliser pytz avec `replace(tzinfo=)` : il figerait un décalage faux.
        # / Build the local time with the venue's zoneinfo: the offset of THAT day.
        date_prevue = datetime.combine(
            jour_de_l_annonce, heure_locale, tzinfo=fuseau_du_lieu
        )

        la_date_est_passee = date_prevue < maintenant
        if la_date_est_passee:
            if moment == Publication.MOMENT_AVANT:
                # Le post « avant » en retard part tout de suite.
                # / A late "before" post goes now.
                date_prevue = maintenant
            else:
                # Une story ou une relance en retard n'a plus de sens : on l'oublie.
                # / A late story or reminder is dropped.
                continue

        # Aucune annonce ne part après le début de l'événement : pour un événement
        # du matin, la story du jour J et la relance de 10 h arriveraient trop tard.
        # / No announcement goes out after the event has started.
        if date_prevue >= event.datetime:
            continue

        annonces.append(
            {
                "reseau": reseau,
                "format": format_de_l_annonce,
                "moment": moment,
                "date_prevue": date_prevue,
            }
        )

    return annonces


def verifier_avant_de_programmer(event, configuration_reseaux):
    """
    Liste ce qui empêche de programmer les annonces d'un événement.
    / Lists what prevents scheduling an event's announcements.

    LOCALISATION : reseaux_sociaux/programmation.py

    Les vérifications :
    - la préparation (les textes) existe ;
    - l'événement est publié et n'est pas archivé ;
    - au moins un réseau est connecté ;
    - les textes des réseaux connectés ne sont pas vides ;
    - ces textes tiennent dans la limite de leur réseau, mentions comprises. La fiche
      accepte un texte trop long tant que rien n'est à programmer, et la liste des
      événements programme sans passer par la fiche : ce contrôle est indispensable ;
    - si un modèle de texte d'un réseau connecté utilise {description_courte}, la
      description courte de l'événement n'est pas vide. Une description longue vide
      ne bloque pas : sa ligne disparaît du texte ;
    - avec Instagram, le post et la story ont chacun une image : l'image de
      remplacement du format, sinon get_img().

    La préparation n'est JAMAIS créée ici. Elle est créée quand l'admin ouvre la
    fiche de l'événement. La créer ici programmerait des textes que personne n'a relus.
    / The preparation is NEVER created here: texts must be reviewed by a human.

    :param event: l'événement (Event)
    :param configuration_reseaux: la ConfigurationReseauxSociaux du lieu
    :return: une liste de messages traduits ; vide si tout est prêt
    """
    erreurs = []

    # La préparation est lue sans être créée.
    # / The preparation is read, never created.
    try:
        preparation = event.preparation_communication
    except PreparationCommunication.DoesNotExist:
        preparation = None

    if preparation is None:
        erreurs.append(
            _(
                "Les textes Instagram et Mastodon n'ont jamais été préparés : ouvrez "
                "la fiche de l'événement, relisez l'onglet « Réseaux sociaux », puis "
                "enregistrez."
            )
        )

    l_evenement_est_visible = event.published and not event.archived
    if not l_evenement_est_visible:
        erreurs.append(
            _(
                "L'événement doit être publié et non archivé pour programmer "
                "ses annonces."
            )
        )

    instagram_est_connecte = configuration_reseaux.instagram_est_connecte()
    mastodon_est_connecte = configuration_reseaux.mastodon_est_connecte()
    if not instagram_est_connecte and not mastodon_est_connecte:
        erreurs.append(_("Aucun réseau social n'est connecté."))

    # Un texte fait seulement d'espaces compte comme vide.
    # / A text made only of spaces counts as empty.
    if preparation is not None:
        if instagram_est_connecte and not preparation.texte_instagram.strip():
            erreurs.append(_("Le texte Instagram est vide."))
        if mastodon_est_connecte and not preparation.texte_mastodon.strip():
            erreurs.append(_("Le texte Mastodon est vide."))
        if mastodon_est_connecte and not preparation.texte_relance_mastodon.strip():
            erreurs.append(_("Le texte de relance Mastodon est vide."))

        # Un texte trop long serait refusé par le réseau au moment de l'envoi.
        # / A text that is too long would be refused by the network when sent.
        textes_de_la_preparation = {
            "texte_instagram": preparation.texte_instagram,
            "texte_mastodon": preparation.texte_mastodon,
            "texte_relance_mastodon": preparation.texte_relance_mastodon,
        }
        erreurs_par_champ = erreurs_de_longueur(
            textes_de_la_preparation,
            preparation.mentions_instagram,
            preparation.mentions_mastodon,
            configuration_reseaux,
        )
        for message_d_erreur in erreurs_par_champ.values():
            erreurs.append(message_d_erreur)

    # Les textes sont fabriqués depuis les modèles du lieu à l'ouverture de la fiche.
    # Une description courte vide laisse alors un trou dans le texte. On ne regarde
    # que les modèles des réseaux connectés : les autres ne partiront pas.
    # La description longue n'est pas vérifiée : vide, sa ligne disparaît du texte
    # (textes.py, nettoyer_les_lignes_vides).
    # / An empty short description leaves a gap: only the connected networks'
    # templates are checked. An empty long description simply disappears.
    modeles_de_texte_utilises = []
    if instagram_est_connecte:
        modeles_de_texte_utilises.append(configuration_reseaux.modele_texte_instagram)
    if mastodon_est_connecte:
        modeles_de_texte_utilises.append(configuration_reseaux.modele_texte_mastodon)
        modeles_de_texte_utilises.append(
            configuration_reseaux.modele_texte_relance_mastodon
        )

    un_modele_utilise_la_description_courte = False
    for modele_de_texte in modeles_de_texte_utilises:
        if "{description_courte}" in (modele_de_texte or ""):
            un_modele_utilise_la_description_courte = True

    la_description_courte_est_vide = not (event.short_description or "").strip()

    if un_modele_utilise_la_description_courte and la_description_courte_est_vide:
        erreurs.append(
            _(
                "La description courte de l'événement est vide, alors que vos modèles "
                "de texte l'utilisent. Remplissez-la, cochez « Régénérer les textes "
                "depuis le modèle » dans l'onglet « Réseaux sociaux », puis enregistrez."
            )
        )

    # Instagram ne publie rien sans image. Le post prend l'image du post (image_post),
    # sinon get_img() ; la story prend l'image de la story (image_story), sinon get_img().
    # / Instagram needs an image: the post takes image_post, else get_img(); the
    # story takes image_story, else get_img().
    if instagram_est_connecte:
        image_de_l_evenement = event.get_img()
        image_du_post = None
        image_de_la_story = None
        if preparation is not None:
            image_du_post = preparation.image_post
            image_de_la_story = preparation.image_story
        le_post_a_une_image = bool(image_du_post or image_de_l_evenement)
        la_story_a_une_image = bool(image_de_la_story or image_de_l_evenement)

        if not le_post_a_une_image and not la_story_a_une_image:
            erreurs.append(
                _(
                    "Instagram demande une image : ajoutez une image à l'événement ou au lieu."
                )
            )
        elif not le_post_a_une_image:
            erreurs.append(
                _(
                    "Instagram demande une image pour le post : ajoutez une image à "
                    "l'événement, au lieu, ou une image du post."
                )
            )
        elif not la_story_a_une_image:
            erreurs.append(
                _(
                    "Instagram demande une image pour la story : ajoutez une image à "
                    "l'événement, au lieu, ou une image de la story."
                )
            )

    return erreurs


def synchroniser_les_publications(event, la_date_a_change):
    """
    Met les Publication et le statut de communication en accord avec l'événement.
    / Brings the Publications and the communication status in line with the event.

    LOCALISATION : reseaux_sociaux/programmation.py

    Appelée après chaque enregistrement de l'événement dans l'admin.

    LA MACHINE D'ÉTATS (statut de communication) :
    - « Pas besoin » (N), « Com' à faire » (A) ou « Publiée » (F) : les Publication
      prévues sont supprimées. « Com' à faire » ne programme jamais : on attend les
      images et les textes ;
    - « À programmer » (R) : on vérifie, puis on programme. Le statut passe à
      « Programmée », ou à « Publiée » s'il ne reste aucune annonce à créer ;
    - « Programmée » (P), événement dépublié ou archivé : les Publication prévues sont
      supprimées, le statut revient à « Com' à faire ». Une personne le repassera à
      « À programmer » quand l'événement sera de nouveau visible ;
    - « Programmée » (P) et la date a changé : on reprogramme, comme pour « À programmer » ;
    - « En erreur » (E) : rien n'est programmé. Les annonces prévues restantes partent
      à leur heure. Si la date a changé, elles sont supprimées : elles ont été
      calculées pour l'ancienne date. Pour relancer, une personne repasse
      l'événement à « À programmer ».

    PROGRAMMER :
    1. verifier_avant_de_programmer() : s'il y a des erreurs, on les renvoie. Depuis
       « À programmer », on ne touche à rien. Depuis « Programmée » (date changée), les
       Publication prévues sont supprimées et le statut passe à « En erreur » ;
    2. on supprime les Publication prévues ;
    3. on crée une Publication par annonce de calculer_les_annonces(), sauf si le couple
       (réseau, moment) a déjà une Publication publiée ou « En cours » : une annonce
       ne part jamais deux fois ;
    4. le statut passe à « Programmée » si au moins une Publication est créée, sinon
       à « Publiée ».

    Une Publication publiée, en cours ou en échec n'est jamais supprimée : elle reste
    pour l'historique.

    Le statut est écrit avec update(), jamais avec event.save() : save() relancerait
    tout Event.save() et le signal SEO. L'objet en mémoire est mis à jour aussi.
    / The status is written with update(), never event.save().

    :param event: l'événement qui vient d'être enregistré (Event)
    :param la_date_a_change: True si la date de l'événement a été modifiée
    :return: la liste des messages d'erreur à afficher ; vide si tout va bien
    """
    # Seules les annonces (Instagram, Mastodon) sont concernées. La copie Mobilizon
    # suit la visibilité de l'événement, pas son statut de com' : elle n'est jamais
    # supprimée ici (décision 6 du chantier 06).
    # / Only announcements; the Mobilizon copy is never deleted here.
    publications_prevues_de_l_evenement = Publication.objects.filter(
        event=event,
        etat=Publication.ETAT_PREVUE,
        reseau__in=[Publication.RESEAU_INSTAGRAM, Publication.RESEAU_MASTODON],
    )
    statut = event.statut_communication

    # « Pas besoin », « Com' à faire » ou « Publiée » : plus rien ne doit partir.
    # / "No need", "To do" or "Published": nothing must be sent anymore.
    statuts_sans_aucune_annonce = (
        Event.COMMUNICATION_PAS_BESOIN,
        Event.COMMUNICATION_A_FAIRE,
        Event.COMMUNICATION_FAITE,
    )
    if statut in statuts_sans_aucune_annonce:
        publications_prevues_de_l_evenement.delete()
        return []

    # « En erreur » : on ne programme rien. Les annonces prévues restantes partent à
    # leur heure, sauf si la date a changé : elles visaient l'ancienne date.
    # / In error: nothing is scheduled. Remaining planned announcements still go,
    # unless the date changed.
    if statut == Event.COMMUNICATION_EN_ERREUR:
        if la_date_a_change:
            publications_prevues_de_l_evenement.delete()
        return []

    # « Programmée » mais dépublié ou archivé : on retire les annonces prévues,
    # et le statut revient à « Com' à faire ».
    # / Scheduled but unpublished or archived: planned announcements removed, back to "to do".
    l_evenement_est_visible = event.published and not event.archived
    if statut == Event.COMMUNICATION_PROGRAMMEE and not l_evenement_est_visible:
        with transaction.atomic():
            publications_prevues_de_l_evenement.delete()
            Event.objects.filter(pk=event.pk).update(
                statut_communication=Event.COMMUNICATION_A_FAIRE
            )
        event.statut_communication = Event.COMMUNICATION_A_FAIRE
        return []

    il_faut_programmer = statut == Event.COMMUNICATION_A_PROGRAMMER or (
        statut == Event.COMMUNICATION_PROGRAMMEE and la_date_a_change
    )
    if not il_faut_programmer:
        return []

    configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
    erreurs = verifier_avant_de_programmer(event, configuration_reseaux)
    if erreurs:
        # « Programmée » dont la date a changé, mais la reprogrammation est refusée :
        # les annonces prévues ont été calculées pour l'ancienne date. On les
        # supprime, sinon elles partiraient quand même. Le statut passe à
        # « En erreur ». Pour « À programmer », on ne touche à rien : la personne
        # voit les erreurs à l'écran et corrige.
        # / Scheduled, date changed, but refused: old-date announcements removed,
        # status set to "in error".
        if statut == Event.COMMUNICATION_PROGRAMMEE:
            with transaction.atomic():
                publications_prevues_de_l_evenement.delete()
                Event.objects.filter(pk=event.pk).update(
                    statut_communication=Event.COMMUNICATION_EN_ERREUR
                )
            event.statut_communication = Event.COMMUNICATION_EN_ERREUR
        return erreurs

    annonces = calculer_les_annonces(event, configuration_reseaux, timezone.now())

    with transaction.atomic():
        publications_prevues_de_l_evenement.delete()

        # Les couples (réseau, moment) déjà publiés ou « En cours » ne sont jamais
        # recréés. Une annonce « En cours » est partie vers le réseau, ou y est
        # peut-être partie (worker arrêté pendant l'appel) : la recréer risquerait
        # une double publication.
        # On les lit ICI, après le delete() : si la tâche de publication vient de
        # prendre une annonce pendant que le delete() attendait le verrou de sa
        # ligne, cette annonce est déjà « En cours », et n'est pas recréée.
        # / Published or "in progress" pairs are never recreated. They are read AFTER
        # the delete(), inside the transaction.
        couples_deja_publies = set()
        publications_deja_publiees = Publication.objects.filter(
            event=event,
            etat__in=[Publication.ETAT_PUBLIEE, Publication.ETAT_EN_COURS],
        )
        for publication_publiee in publications_deja_publiees:
            couples_deja_publies.add(
                (publication_publiee.reseau, publication_publiee.moment)
            )

        nombre_de_publications_creees = 0
        for annonce in annonces:
            couple_de_l_annonce = (annonce["reseau"], annonce["moment"])
            if couple_de_l_annonce in couples_deja_publies:
                continue
            Publication.objects.create(
                event=event,
                reseau=annonce["reseau"],
                format=annonce["format"],
                moment=annonce["moment"],
                date_prevue=annonce["date_prevue"],
                etat=Publication.ETAT_PREVUE,
            )
            nombre_de_publications_creees += 1

        # Au moins une annonce créée : « Programmée ». Aucune : « Publiée ». Une
        # « Programmée » sans annonce prévue ne changerait plus jamais de statut.
        # / At least one created: scheduled. None: done.
        if nombre_de_publications_creees > 0:
            nouveau_statut = Event.COMMUNICATION_PROGRAMMEE
        else:
            nouveau_statut = Event.COMMUNICATION_FAITE
        Event.objects.filter(pk=event.pk).update(statut_communication=nouveau_statut)
    event.statut_communication = nouveau_statut

    return []
