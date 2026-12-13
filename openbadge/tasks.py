"""
Les tâches de fond de l'app openbadge : l'envoi vers Brevo et Ghost, et les mails.
/ The openbadge background tasks: Brevo/Ghost push and mails.

LOCALISATION : openbadge/tasks.py

Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md (§5.4, §5.6, §5.7)

Les messages envoyés aux détenteurs d'un badge sont des messages pratiques (« tous les
bénévoles du festival »). L'accord de la personne vient de l'action qui donne le badge :
on ne demande pas de case « newsletter ».
/ Messages to badge holders are practical messages. The action itself is the consent.
"""

import logging

from django.db import connection, transaction
from django.utils import timezone
from django.utils.translation import activate
from django.utils.translation import gettext as _
from django.utils.translation import pgettext

from AuthBillet.models import TibilletUser
from BaseBillet.models import BrevoConfig, Configuration, GhostConfig
from BaseBillet.tasks import send_email_generique, send_to_ghost_email
from TiBillet.celery import app
from openbadge.models import AttributionDeBadge, Badge, DemandeDeBadge

logger = logging.getLogger(__name__)

# Le nom du dossier Brevo qui range les listes des badges.
# / The Brevo folder holding the badge lists.
NOM_DU_DOSSIER_BREVO = "TiBillet"


def nom_lisible_de_la_personne(user):
    """« Prénom Nom », ou une chaîne vide. / "First Last", or empty."""
    morceaux_du_nom = []
    if user.first_name:
        morceaux_du_nom.append(user.first_name)
    if user.last_name:
        morceaux_du_nom.append(user.last_name)
    return " ".join(morceaux_du_nom)


def id_de_la_liste_brevo_du_badge(api_des_contacts, uuid_du_badge):
    """
    Rend l'id de la liste Brevo du badge. Crée le dossier « TiBillet » et la liste
    au premier appel, puis garde leurs ids en base.
    / Returns the badge's Brevo list id. Creates folder and list on first call.

    LOCALISATION : openbadge/tasks.py

    INDISPENSABLE, le verrou (select_for_update) : le rattrapage lance des centaines de
    tâches à la fois, et Brevo accepte deux dossiers ou deux listes du même nom. Sous le
    verrou, une seule tâche crée ; les autres attendent, puis relisent l'id.
    Les save(update_fields=...) n'écrivent que le champ voulu : un save() complet
    pourrait remettre un id périmé lu avant le verrou.
    / The lock makes one task create; others wait and re-read. update_fields avoids
    writing a stale id.
    """
    import sib_api_v3_sdk

    with transaction.atomic():
        brevo_config = BrevoConfig.objects.select_for_update().get(
            pk=BrevoConfig.get_solo().pk
        )
        if brevo_config.brevo_folder_id is None:
            nouveau_dossier = api_des_contacts.create_folder(
                sib_api_v3_sdk.CreateUpdateFolder(name=NOM_DU_DOSSIER_BREVO)
            )
            brevo_config.brevo_folder_id = nouveau_dossier.id
            brevo_config.save(update_fields=["brevo_folder_id"])

        badge = Badge.objects.select_for_update().get(uuid=uuid_du_badge)
        if badge.brevo_list_id is None:
            nouvelle_liste = api_des_contacts.create_list(
                sib_api_v3_sdk.CreateList(
                    name=badge.nom, folder_id=brevo_config.brevo_folder_id
                )
            )
            badge.brevo_list_id = nouvelle_liste.id
            badge.save(update_fields=["brevo_list_id"])

        return badge.brevo_list_id


@app.task
def envoyer_le_badge_vers_brevo_et_ghost(uuid_de_l_attribution):
    """
    Pousse une personne qui vient de recevoir un badge vers Ghost (une étiquette au nom
    du badge) et vers Brevo (la liste du badge).
    / Pushes a new badge holder to Ghost (label) and Brevo (list).

    LOCALISATION : openbadge/tasks.py

    FLUX :
    1. Une AttributionDeBadge est créée (service, inline admin, rattrapage)
    2. openbadge/signals.py, post_save, en transaction.on_commit → CETTE TÂCHE
    3. Ghost : send_to_ghost_email (BaseBillet/tasks.py), appelée directement
    4. Brevo : dossier + liste (créés une fois), puis le contact

    Chaque appel peut être répété sans danger : Ghost n'ajoute que l'étiquette qui manque,
    Brevo met le contact à jour (update_enabled=True) sans le retirer de ses autres listes.
    En cas d'erreur de l'API, la tâche lève : l'erreur remonte dans Sentry. Le bouton
    « Donner aux personnes déjà concernées » relance l'envoi.
    / Each call is safe to repeat. Errors are raised (Sentry); the catch-up button retries.
    """
    attribution = AttributionDeBadge.objects.select_related("badge", "user").get(
        uuid=uuid_de_l_attribution
    )
    email_de_la_personne = attribution.user.email
    nom_de_la_personne = nom_lisible_de_la_personne(attribution.user)

    # --- Ghost : une étiquette au nom du badge ---
    # On ne touche pas aux abonnements (spec §5.4).
    # / Ghost: a label named after the badge. Subscriptions untouched.
    ghost_config = GhostConfig.get_solo()
    ghost_est_configure = bool(ghost_config.ghost_url) and bool(ghost_config.ghost_key)
    if ghost_est_configure:
        send_to_ghost_email(
            email_de_la_personne,
            nom_de_la_personne,
            etiquettes_en_plus=[attribution.badge.nom],
        )

    # --- Brevo : la liste du badge ---
    # / Brevo: the badge list.
    brevo_config = BrevoConfig.get_solo()
    if not brevo_config.api_key:
        return

    import sib_api_v3_sdk

    configuration_de_l_api = sib_api_v3_sdk.Configuration()
    configuration_de_l_api.api_key["api-key"] = brevo_config.get_api_key()
    api_des_contacts = sib_api_v3_sdk.ContactsApi(
        sib_api_v3_sdk.ApiClient(configuration_de_l_api)
    )

    id_de_la_liste = id_de_la_liste_brevo_du_badge(
        api_des_contacts, attribution.badge.uuid
    )

    # Crée le contact, ou le met à jour s'il existe, et l'ajoute à la liste.
    # / Creates or updates the contact, and adds it to the list.
    api_des_contacts.create_contact(
        sib_api_v3_sdk.CreateContact(
            email=email_de_la_personne,
            list_ids=[id_de_la_liste],
            update_enabled=True,
        )
    )

    brevo_config = BrevoConfig.get_solo()
    brevo_config.last_log = (
        f"{timezone.now()} : badge « {attribution.badge.nom} » → liste {id_de_la_liste}"
    )
    brevo_config.save(update_fields=["last_log"])
    logger.info(
        f"openbadge : badge « {attribution.badge.nom} » envoyé vers la liste Brevo {id_de_la_liste}"
    )


def emails_des_admins_du_lieu():
    """
    Les emails des admins du lieu courant. Repli : l'email de la Configuration.
    Même règle que send_membership_pending_admin (BaseBillet/tasks.py).
    / The current venue's admin emails. Fallback: the Configuration email.
    """
    emails_des_admins = list(
        TibilletUser.objects.filter(client_admin=connection.tenant).values_list(
            "email", flat=True
        )
    )
    if not emails_des_admins:
        configuration_du_lieu = Configuration.get_solo()
        if configuration_du_lieu.email:
            emails_des_admins = [configuration_du_lieu.email]
    return emails_des_admins


@app.task
def envoyer_le_mail_de_demande_aux_admins(uuid_de_la_demande):
    """
    Prévient tout de suite les admins du lieu : une personne demande un badge.
    / Tells the venue admins right away that someone asks for a badge.

    LOCALISATION : openbadge/tasks.py

    Lancée en transaction.on_commit par MyAccount.demander_openbadge (BaseBillet/views.py).
    """
    demande = DemandeDeBadge.objects.select_related("badge", "user").get(
        uuid=uuid_de_la_demande
    )
    configuration_du_lieu = Configuration.get_solo()
    activate(configuration_du_lieu.language)

    domaine_du_lieu = connection.tenant.get_primary_domain().domain
    nom_de_la_personne = nom_lisible_de_la_personne(demande.user) or demande.user.email

    contexte_du_mail = {
        "username": _("Administrateur"),
        "title": _("%(lieu)s : nouvelle demande de reconnaissance")
        % {"lieu": configuration_du_lieu.organisation},
        "sub_title": _("Groupes et reconnaissance"),
        "main_text": _("%(personne)s demande à être reconnu·e dans le groupe « %(badge)s ».")
        % {"personne": nom_de_la_personne, "badge": demande.badge.nom},
        "table_info": {
            _("Personne"): nom_de_la_personne,
            _("Email"): demande.user.email,
            pgettext("openbadge", "Groupe"): demande.badge.nom,
        },
        "button": {
            "text": _("Voir les demandes"),
            "url": f"https://{domaine_du_lieu}/admin/openbadge/demandedebadge/",
        },
        "end_text": _("Merci"),
        "signature": _("Marvin, le TiBillet robot"),
    }

    for email_de_l_admin in emails_des_admins_du_lieu():
        send_email_generique(context=contexte_du_mail, email=email_de_l_admin)


@app.task
def envoyer_le_mail_de_badge_accepte(uuid_de_la_demande):
    """
    Prévient la personne : sa demande de badge est acceptée.
    / Tells the person their badge request was accepted.

    LOCALISATION : openbadge/tasks.py

    Lancée en transaction.on_commit par l'action « Accepter » (Administration/admin/openbadge.py).
    """
    demande = DemandeDeBadge.objects.select_related("badge", "user").get(
        uuid=uuid_de_la_demande
    )
    configuration_du_lieu = Configuration.get_solo()
    activate(configuration_du_lieu.language)

    domaine_du_lieu = connection.tenant.get_primary_domain().domain

    contexte_du_mail = {
        "username": nom_lisible_de_la_personne(demande.user) or demande.user.email,
        "title": _("Tu fais maintenant partie du groupe « %(badge)s »") % {"badge": demande.badge.nom},
        "sub_title": configuration_du_lieu.organisation,
        "main_text": _(
            "Ta demande est acceptée : le groupe « %(badge)s » est maintenant dans ton compte."
        )
        % {"badge": demande.badge.nom},
        "button": {
            "text": _("Voir mes groupes"),
            "url": f"https://{domaine_du_lieu}/my_account/openbadges/",
        },
        "end_text": _("Merci"),
        "signature": _("Marvin, le TiBillet robot"),
    }

    send_email_generique(context=contexte_du_mail, email=demande.user.email)
