"""
Les signaux de l'Event qui font suivre sa copie Mobilizon.
/ The Event signals that keep its Mobilizon copy in step.

LOCALISATION : reseaux_sociaux/signals.py

Branché par ReseauxSociauxConfig.ready() (reseaux_sociaux/apps.py), import à effet de
bord.
/ Wired by ReseauxSociauxConfig.ready(), side-effect import.

Les signaux couvrent tous les chemins d'enregistrement : admin, action « archiver »,
API v2, formulaire de proposition.
Ils ne font AUCUN appel réseau : ils lancent une tâche Celery après le commit
(reseaux_sociaux/tasks.py). Sinon, une tâche pourrait lire l'événement avant la fin de
la transaction, ou partir pour une transaction annulée.
/ No network call: a Celery task is launched after commit.

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/CHANTIER-06-mobilizon.md (§5.3)
"""

from urllib.parse import urlparse

from django.db import transaction
from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver
from django.utils import timezone

from BaseBillet.models import Configuration, Event
from reseaux_sociaux.models import ConfigurationReseauxSociaux, Publication
from reseaux_sociaux.tasks import (
    annuler_l_evenement_mobilizon,
    synchroniser_la_copie_mobilizon,
)


@receiver(post_save, sender=Event)
def suivre_l_evenement_sur_mobilizon(sender, instance, **kwargs):
    """
    Après l'enregistrement d'un événement, lance la synchronisation de sa copie.
    / After an event is saved, launches the sync of its copy.

    LOCALISATION : reseaux_sociaux/signals.py

    Rien si le module « Réseaux sociaux » est éteint, ou si Mobilizon n'est pas
    connecté. Le reste (créer la Publication, modifier, annuler) est décidé par la
    tâche (reseaux_sociaux/copie_mobilizon.py, synchroniser_la_copie).
    / Nothing if the module is off or Mobilizon is not connected.
    """
    if not Configuration.get_solo().module_reseaux_sociaux:
        return
    if not ConfigurationReseauxSociaux.get_solo().mobilizon_est_connecte():
        return

    uuid_de_l_evenement = str(instance.uuid)
    transaction.on_commit(
        lambda: synchroniser_la_copie_mobilizon.delay(uuid_de_l_evenement)
    )


@receiver(pre_delete, sender=Event)
def annuler_la_copie_de_l_evenement_supprime(sender, instance, **kwargs):
    """
    Avant la suppression d'un événement, prépare l'annulation de sa copie Mobilizon.
    / Before an event is deleted, prepares the cancellation of its Mobilizon copy.

    LOCALISATION : reseaux_sociaux/signals.py

    La Publication disparaît avec l'événement (on_delete=CASCADE) : l'id Mobilizon
    est lu ICI, avant la suppression. L'annulation part après le commit.
    Rien si le module est éteint, Mobilizon non connecté, l'événement déjà commencé,
    pas de copie publiée, ou une copie faite sur une autre instance.
    / The row goes with the event: the Mobilizon id is read HERE, before deletion.
    """
    if not Configuration.get_solo().module_reseaux_sociaux:
        return
    configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
    if not configuration_reseaux.mobilizon_est_connecte():
        return

    # Rien n'est envoyé à Mobilizon une fois l'événement commencé.
    # / Nothing is sent to Mobilizon once the event has started.
    l_evenement_a_commence = instance.datetime <= timezone.now()
    if l_evenement_a_commence:
        return

    copie_publiee = Publication.objects.filter(
        event=instance,
        reseau=Publication.RESEAU_MOBILIZON,
        etat=Publication.ETAT_PUBLIEE,
    ).first()
    if copie_publiee is None:
        return

    # Une copie faite sur l'ancienne instance du lieu : son id n'a pas de sens sur
    # l'instance actuelle.
    # / A copy made on the former instance: its id means nothing on the current one.
    url_instance = configuration_reseaux.mobilizon_url_instance
    hote_de_la_copie = urlparse(copie_publiee.url).hostname
    hote_de_l_instance_actuelle = urlparse(url_instance).hostname
    if hote_de_la_copie != hote_de_l_instance_actuelle:
        return

    identifiant_de_la_copie = copie_publiee.identifiant_sur_le_reseau
    transaction.on_commit(
        lambda: annuler_l_evenement_mobilizon.delay(
            url_instance, identifiant_de_la_copie
        )
    )
