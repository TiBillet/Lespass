"""
La vue de retour de la connexion Instagram, servie dans le schéma du lieu.
/ The Instagram connection callback view, served in the venue's schema.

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
"""

import logging

from django.core import signing
from django.db import connection
from django.http import HttpResponseBadRequest, HttpResponseRedirect
from django.utils import timezone
from django.utils.translation import gettext as _
from rest_framework import permissions, viewsets

from reseaux_sociaux.instagram import (
    ErreurInstagram,
    echanger_le_code,
    lire_le_lieu_depuis_l_etat,
)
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
