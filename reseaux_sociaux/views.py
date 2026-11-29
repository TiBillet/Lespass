"""
Les vues de retour des connexions Instagram et Mobilizon, servies dans le schéma du lieu.
/ The Instagram and Mobilizon connection callback views, served in the venue's schema.

LOCALISATION : reseaux_sociaux/views.py

Instagram ne renvoie que vers des adresses déclarées à l'avance dans la console Meta.
Chaque lieu a sa propre app, et y déclare l'adresse de retour de son domaine
principal (route dans TiBillet/urls_tenants.py, adresse dans
reseaux_sociaux/instagram.py, adresse_de_retour).
/ Instagram only redirects to URLs declared in advance. Each venue declares, in its
own app, the callback URL on its primary domain.

FLUX :
1. Admin du lieu : bouton « Connecter Instagram »
   (Administration/admin/reseaux_sociaux.py, connecter_instagram) -> page d'Instagram.
2. Instagram -> CETTE VUE, avec `code` et `state`.
3. CETTE VUE -> admin du lieu, avec ?instagram=connecte ou ?instagram=echec.

Mobilizon suit le même chemin (RetourMobilizonViewSet, plus bas) : bouton « Connecter
Mobilizon » (connecter_mobilizon) -> page d'autorisation de l'instance -> CETTE VUE ->
admin du lieu, avec ?mobilizon=connecte, ?mobilizon=aucun_groupe ou ?mobilizon=echec.
/ Mobilizon follows the same path, through RetourMobilizonViewSet below.
"""

import logging

from django.core import signing
from django.db import connection
from django.http import HttpResponseBadRequest, HttpResponseRedirect
from django.utils import timezone
from django.utils.translation import gettext as _
from rest_framework import permissions, viewsets

from reseaux_sociaux.copie_mobilizon import copier_les_evenements_a_venir
from reseaux_sociaux.instagram import (
    ErreurInstagram,
    echanger_le_code,
    lire_le_lieu_depuis_l_etat,
)
# Les fonctions Mobilizon portent les mêmes noms que celles d'Instagram : elles sont
# importées sous un nom qui dit leur réseau.
# / Mobilizon functions share Instagram's names: imported under network-specific names.
from reseaux_sociaux.mobilizon import ErreurMobilizon
from reseaux_sociaux.mobilizon import echanger_le_code as echanger_le_code_mobilizon
from reseaux_sociaux.mobilizon import (
    lire_le_lieu_depuis_l_etat as lire_le_lieu_depuis_l_etat_mobilizon,
)
from reseaux_sociaux.mobilizon import lire_les_groupes as lire_les_groupes_mobilizon
from reseaux_sociaux.models import ConfigurationReseauxSociaux

logger = logging.getLogger(__name__)

# Le chemin de la page de configuration des réseaux sociaux, dans l'admin d'un lieu.
# / The path of the social networks configuration page, in a venue's admin.
CHEMIN_DE_LA_CONFIGURATION_DANS_L_ADMIN = (
    "/admin/reseaux_sociaux/configurationreseauxsociaux/"
)


class RetourInstagramViewSet(viewsets.ViewSet):
    """
    Reçoit la personne qui revient d'Instagram, enregistre le jeton dans le lieu,
    puis la renvoie vers l'admin du lieu.
    / Receives the person coming back from Instagram, stores the token in the
    venue, then sends them back to the venue's admin.

    LOCALISATION : reseaux_sociaux/views.py

    INDISPENSABLE : `authentication_classes = []` et `AllowAny`. Les réglages DRF du
    projet (TiBillet/settings.py, REST_FRAMEWORK) exigent une session ET une clé
    d'API. Le domaine principal du lieu n'est pas forcément celui où la personne est
    connectée. C'est la signature du `state` qui protège cette vue : sans state
    valide, rien n'est écrit.
    / The project's DRF defaults require a session AND an API key, which the person
    does not have on the public domain. The signed state protects this view.
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def list(self, request):
        """
        GET /reseaux-sociaux/instagram/retour/?code=...&state=...

        FLUX :
        1. Le `state` est vérifié (signature, 15 minutes au plus). Invalide ou
           expiré : page d'erreur 400, rien n'est écrit.
        2. L'uuid signé doit être celui du lieu courant : un `state` d'un autre lieu
           donne aussi la page d'erreur 400.
        3. Le code est échangé contre un jeton long (reseaux_sociaux/instagram.py),
           avec l'ID et la clé secrète de l'app Instagram du lieu.
           Erreur d'Instagram, ou pas de code (la personne a refusé) :
           retour à la configuration avec ?instagram=echec.
        4. Jeton chiffré, identifiant et nom du compte, date d'obtention ;
           l'échec de renouvellement précédent est effacé.
        5. Retour à la configuration avec ?instagram=connecte.

        La redirection est un chemin fixe, sur le domaine courant : jamais une
        adresse lue dans la requête.
        / The redirect is a fixed path on the current domain, never read from the request.
        """
        lieu_courant = connection.tenant

        state_recu = request.GET.get("state", "")
        try:
            uuid_du_lieu_signe = lire_le_lieu_depuis_l_etat(state_recu)
        except signing.BadSignature:
            # SignatureExpired est une sous-classe de BadSignature.
            # / SignatureExpired is a subclass of BadSignature.
            uuid_du_lieu_signe = None

        le_state_est_celui_de_ce_lieu = uuid_du_lieu_signe == str(lieu_courant.uuid)
        if not le_state_est_celui_de_ce_lieu:
            return HttpResponseBadRequest(
                _(
                    "Ce lien de connexion Instagram est invalide ou a expiré. "
                    "Recommencez depuis l'administration de votre lieu."
                )
            )

        # Sans code, Instagram renvoie `error` : la personne a refusé l'autorisation.
        # / Without a code, Instagram sends `error`: the person declined.
        code_d_autorisation = request.GET.get("code")
        if not code_d_autorisation:
            logger.warning(
                f"RetourInstagram : lieu {lieu_courant.schema_name}, pas de code "
                f"(error={request.GET.get('error', '')})"
            )
            return HttpResponseRedirect(
                f"{CHEMIN_DE_LA_CONFIGURATION_DANS_L_ADMIN}?instagram=echec"
            )

        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        try:
            compte_instagram = echanger_le_code(
                code_d_autorisation,
                configuration_reseaux.instagram_id_de_l_app,
                configuration_reseaux.get_cle_secrete_de_l_app_instagram(),
            )
        except ErreurInstagram as erreur_instagram:
            # Le message d'ErreurInstagram ne contient ni jeton, ni secret, ni code.
            # / ErreurInstagram's message holds no token, secret or code.
            logger.warning(
                f"RetourInstagram : lieu {lieu_courant.schema_name}, échec : {erreur_instagram}"
            )
            return HttpResponseRedirect(
                f"{CHEMIN_DE_LA_CONFIGURATION_DANS_L_ADMIN}?instagram=echec"
            )

        configuration_reseaux.set_jeton_instagram(compte_instagram["jeton"])
        configuration_reseaux.instagram_identifiant_utilisateur = compte_instagram[
            "identifiant_utilisateur"
        ]
        configuration_reseaux.instagram_nom_du_compte = compte_instagram["nom_du_compte"]
        configuration_reseaux.instagram_jeton_obtenu_le = timezone.now()
        configuration_reseaux.instagram_renouvellement_echoue_le = None
        # RÈGLE : on écrit seulement les champs Instagram modifiés, jamais la ligne
        # entière. L'objet vient de get_solo(), qui peut lire un cache ancien. Un save()
        # complet réécrirait alors l'ancien jeton de renouvellement Mobilizon, déjà
        # invalidé par un renouvellement fait entre-temps (copie_mobilizon.py).
        # / RULE: write only the changed Instagram fields; a full save() from a stale
        # object would put back an already-invalidated Mobilizon refresh token.
        configuration_reseaux.save(
            update_fields=[
                "instagram_jeton",
                "instagram_identifiant_utilisateur",
                "instagram_nom_du_compte",
                "instagram_jeton_obtenu_le",
                "instagram_renouvellement_echoue_le",
            ]
        )

        return HttpResponseRedirect(
            f"{CHEMIN_DE_LA_CONFIGURATION_DANS_L_ADMIN}?instagram=connecte"
        )


class RetourMobilizonViewSet(viewsets.ViewSet):
    """
    Reçoit la personne qui revient de son instance Mobilizon, enregistre les jetons et
    les groupes dans le lieu, puis la renvoie vers l'admin du lieu.
    / Receives the person coming back from their Mobilizon instance, stores the tokens
    and groups in the venue, then sends them back to the venue's admin.

    LOCALISATION : reseaux_sociaux/views.py

    INDISPENSABLE : `authentication_classes = []` et `AllowAny`, pour la même raison
    que RetourInstagramViewSet. C'est la signature du `state` qui protège cette vue :
    sans state valide pour CE lieu, rien n'est écrit. Le sel de signature est propre à
    Mobilizon : un `state` d'Instagram est refusé ici.
    / Same reason as RetourInstagramViewSet: the signed state protects this view; its
    salt is Mobilizon's own.

    CONTRAINTE : ATOMIC_REQUESTS est éteint (TiBillet/settings.py). Les appels à
    Mobilizon se font donc hors de toute transaction, et ne gardent aucun verrou.
    Cette vue n'appelle pas jeton_mobilizon_valide() : les jetons viennent de l'échange
    du code.
    / ATOMIC_REQUESTS is off: Mobilizon calls run outside any transaction. Tokens come
    from the code exchange, not from jeton_mobilizon_valide().
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def list(self, request):
        """
        GET /reseaux-sociaux/mobilizon/retour/?code=...&state=...

        LOCALISATION : reseaux_sociaux/views.py

        FLUX :
        1. Le `state` est vérifié (signature Mobilizon, 15 minutes au plus) et doit
           porter l'uuid du lieu courant. Sinon : page d'erreur 400, rien n'est écrit.
        2. Pas de code (la personne a refusé), ou pas d'app enregistrée :
           retour à la configuration avec ?mobilizon=echec.
        3. Le code est échangé contre les jetons, avec l'adresse de retour enregistrée
           avec l'app (elle doit être identique). Puis les groupes où la personne peut
           publier sont lus. Une erreur de Mobilizon : ?mobilizon=echec, rien d'écrit.
        4. Les jetons (chiffrés), leur expiration et les groupes sont enregistrés.
           Le groupe choisi :
           - un seul groupe : il est choisi d'office ;
           - plusieurs : le choix précédent est gardé s'il est encore dans la liste,
             sinon le lieu choisit dans le menu de l'onglet « Mobilizon » ;
           - aucun : pas de groupe, retour avec ?mobilizon=aucun_groupe.
        5. Si un groupe est choisi, les événements à venir reçoivent leur Publication
           Mobilizon (copier_les_evenements_a_venir, sans appel réseau).
        6. Retour à la configuration avec ?mobilizon=connecte.

        La redirection est un chemin fixe, sur le domaine courant : jamais une
        adresse lue dans la requête.
        / The redirect is a fixed path on the current domain, never read from the request.
        """
        lieu_courant = connection.tenant

        state_recu = request.GET.get("state", "")
        try:
            uuid_du_lieu_signe = lire_le_lieu_depuis_l_etat_mobilizon(state_recu)
        except signing.BadSignature:
            # SignatureExpired est une sous-classe de BadSignature.
            # / SignatureExpired is a subclass of BadSignature.
            uuid_du_lieu_signe = None

        le_state_est_celui_de_ce_lieu = uuid_du_lieu_signe == str(lieu_courant.uuid)
        if not le_state_est_celui_de_ce_lieu:
            return HttpResponseBadRequest(
                _(
                    "Ce lien de connexion Mobilizon est invalide ou a expiré. "
                    "Recommencez depuis l'administration de votre lieu."
                )
            )

        adresse_de_retour_en_echec = (
            f"{CHEMIN_DE_LA_CONFIGURATION_DANS_L_ADMIN}?mobilizon=echec"
        )

        # Sans code, Mobilizon renvoie `error` : la personne a refusé l'autorisation.
        # / Without a code, Mobilizon sends `error`: the person declined.
        code = request.GET.get("code")
        if not code:
            logger.warning(
                f"RetourMobilizon : lieu {lieu_courant.schema_name}, pas de code "
                f"(error={request.GET.get('error', '')})"
            )
            return HttpResponseRedirect(adresse_de_retour_en_echec)

        # On lit la ligne EN BASE, pas le cache de django-solo : la clé secrète et
        # l'adresse de retour viennent d'être écrites par connecter_mobilizon.
        # / Read the row from the DATABASE, not the solo cache.
        configuration_reseaux = ConfigurationReseauxSociaux.objects.get(
            pk=ConfigurationReseauxSociaux.singleton_instance_id
        )
        l_app_est_enregistree = bool(
            configuration_reseaux.mobilizon_url_instance
            and configuration_reseaux.mobilizon_client_id
            and configuration_reseaux.mobilizon_adresse_de_retour
        )
        if not l_app_est_enregistree:
            logger.warning(
                f"RetourMobilizon : lieu {lieu_courant.schema_name}, aucune app "
                f"Mobilizon enregistrée"
            )
            return HttpResponseRedirect(adresse_de_retour_en_echec)

        # Les noms `client_secret`, `code`, `jeton` et `reponse_de_l_echange_du_code`
        # sont masqués par Sentry (TiBillet/settings.py) : ils portent un secret.
        # / These local names are masked by Sentry: they hold a secret.
        client_secret = configuration_reseaux.get_client_secret_mobilizon()
        try:
            reponse_de_l_echange_du_code = echanger_le_code_mobilizon(
                configuration_reseaux.mobilizon_url_instance,
                configuration_reseaux.mobilizon_client_id,
                client_secret,
                code,
                configuration_reseaux.mobilizon_adresse_de_retour,
            )
            jeton = reponse_de_l_echange_du_code["jeton"]
            groupes_ou_l_on_peut_publier = lire_les_groupes_mobilizon(
                configuration_reseaux.mobilizon_url_instance, jeton
            )
        except ErreurMobilizon as erreur_mobilizon:
            # Le message d'ErreurMobilizon ne contient ni jeton, ni secret, ni code.
            # / ErreurMobilizon's message holds no token, secret or code.
            logger.warning(
                f"RetourMobilizon : lieu {lieu_courant.schema_name}, échec : {erreur_mobilizon}"
            )
            return HttpResponseRedirect(adresse_de_retour_en_echec)

        identifiants_des_groupes = []
        for groupe in groupes_ou_l_on_peut_publier:
            identifiants_des_groupes.append(groupe["id_du_groupe"])

        if len(identifiants_des_groupes) == 1:
            groupe_choisi = identifiants_des_groupes[0]
        elif configuration_reseaux.mobilizon_groupe_choisi in identifiants_des_groupes:
            groupe_choisi = configuration_reseaux.mobilizon_groupe_choisi
        else:
            groupe_choisi = None

        configuration_reseaux.set_jeton_mobilizon(jeton)
        configuration_reseaux.set_jeton_de_renouvellement_mobilizon(
            reponse_de_l_echange_du_code["jeton_de_renouvellement"]
        )
        configuration_reseaux.mobilizon_jeton_expire_le = reponse_de_l_echange_du_code["expire_le"]
        configuration_reseaux.mobilizon_renouvellement_echoue_le = None
        configuration_reseaux.mobilizon_groupes = groupes_ou_l_on_peut_publier
        configuration_reseaux.mobilizon_groupe_choisi = groupe_choisi
        # RÈGLE : on écrit seulement les champs Mobilizon modifiés, jamais la ligne
        # entière (même règle que pour Instagram, plus haut).
        # save() de django-solo met aussi à jour son cache, avec cet objet lu en base.
        # / RULE: write only the changed Mobilizon fields; solo's save() also
        # refreshes its cache with this object read from the database.
        configuration_reseaux.save(
            update_fields=[
                "mobilizon_jeton",
                "mobilizon_jeton_de_renouvellement",
                "mobilizon_jeton_expire_le",
                "mobilizon_renouvellement_echoue_le",
                "mobilizon_groupes",
                "mobilizon_groupe_choisi",
            ]
        )

        if not groupes_ou_l_on_peut_publier:
            return HttpResponseRedirect(
                f"{CHEMIN_DE_LA_CONFIGURATION_DANS_L_ADMIN}?mobilizon=aucun_groupe"
            )

        if groupe_choisi:
            copier_les_evenements_a_venir()

        return HttpResponseRedirect(
            f"{CHEMIN_DE_LA_CONFIGURATION_DANS_L_ADMIN}?mobilizon=connecte"
        )
