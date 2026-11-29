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
- copier_les_evenements_a_venir() : crée la Publication Mobilizon des événements à venir.
/ It holds: the expiry margin, the valid access token renewed under a lock, the
connection callback URL, the copy rule, and the copy of upcoming events.

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/CHANTIER-06-mobilizon.md (§5.2)

RÈGLE : Sentry masque seulement les variables locales dont le NOM est dans sa liste
(TiBillet/settings.py, noms_des_variables_masquees_dans_sentry). Le masquage n'est pas
récursif. Un jeton ou une réponse qui contient un jeton est donc toujours rangé dans une
variable de cette liste : `jeton`, `jeton_de_renouvellement`, `client_secret`,
`reponse_du_renouvellement`.
/ RULE: Sentry masks locals by exact name only: tokens use those names.
"""

from datetime import timedelta

from django.db import connection, transaction
from django.utils import timezone

from BaseBillet.models import Event
from reseaux_sociaux.mobilizon import ErreurMobilizon, renouveler_le_jeton
from reseaux_sociaux.models import ConfigurationReseauxSociaux, Publication

# Un jeton qui expire dans moins de 5 minutes est renouvelé avant l'appel : il ne doit
# pas expirer pendant une copie.
# / A token expiring within 5 minutes is renewed first, so it does not expire mid-copy.
MARGE_AVANT_EXPIRATION = timedelta(minutes=5)


def jeton_mobilizon_valide():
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
        if le_jeton_est_encore_valide:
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
