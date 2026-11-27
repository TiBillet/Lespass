"""
La vue de retour de la connexion Instagram, servie par le schéma public.
/ The Instagram connection callback view, served by the public schema.

LOCALISATION : reseaux_sociaux/views.py

Instagram ne renvoie que vers des adresses déclarées à l'avance dans la console Meta.
Pour ne pas déclarer une adresse par lieu, tous les lieux partagent UNE adresse de
retour sur le domaine public (route dans TiBillet/urls_public.py). Le lieu est
retrouvé grâce au `state` signé.
/ Instagram only redirects to URLs declared in advance. All venues share ONE callback
URL on the public domain; the venue is found through the signed state.

FLUX :
1. Admin du lieu : bouton « Connecter Instagram »
   (Administration/admin/reseaux_sociaux.py, connecter_instagram) -> page d'Instagram.
2. Instagram -> CETTE VUE, avec `code` et `state`.
3. CETTE VUE -> admin du lieu, avec ?instagram=connecte ou ?instagram=echec.
"""

import logging

from django.http import HttpResponseBadRequest, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.core import signing
from django.utils import timezone
from django.utils.translation import gettext as _
from django_tenants.utils import tenant_context
from rest_framework import permissions, viewsets

from Customers.models import Client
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
    Reçoit la personne qui revient d'Instagram, enregistre le jeton dans son lieu,
    puis la renvoie vers l'admin de ce lieu.
    / Receives the person coming back from Instagram, stores the token in their
    venue, then sends them back to that venue's admin.

    LOCALISATION : reseaux_sociaux/views.py

    INDISPENSABLE : `authentication_classes = []` et `AllowAny`. Les réglages DRF du
    projet (TiBillet/settings.py, REST_FRAMEWORK) exigent une session ET une clé
    d'API. La personne n'a ni l'une ni l'autre sur le domaine public. C'est la
    signature du `state` qui protège cette vue : sans state valide, rien n'est écrit.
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
        2. Le lieu est retrouvé par l'uuid signé. Seul cet uuid est lu dans le state.
        3. Le code est échangé contre un jeton long (reseaux_sociaux/instagram.py).
           Erreur d'Instagram, ou pas de code (la personne a refusé) :
           retour à l'admin du lieu avec ?instagram=echec.
        4. Dans le schéma du lieu : jeton chiffré, identifiant et nom du compte,
           date d'obtention ; l'échec de renouvellement précédent est effacé.
        5. Retour à l'admin du lieu avec ?instagram=connecte.

        La redirection vise TOUJOURS le domaine principal du lieu retrouvé, jamais
        une adresse lue dans la requête.
        / The redirect ALWAYS targets the found venue's primary domain, never a URL
        read from the request.
        """
        state_recu = request.GET.get("state", "")
        try:
            uuid_du_lieu = lire_le_lieu_depuis_l_etat(state_recu)
        except signing.BadSignature:
            # SignatureExpired est une sous-classe de BadSignature.
            # / SignatureExpired is a subclass of BadSignature.
            return HttpResponseBadRequest(
                _(
                    "Ce lien de connexion Instagram est invalide ou a expiré. "
                    "Recommencez depuis l'administration de votre lieu."
                )
            )

        lieu = get_object_or_404(Client, uuid=uuid_du_lieu)
        adresse_de_la_configuration_du_lieu = (
            f"https://{lieu.get_primary_domain().domain}"
            f"{CHEMIN_DE_LA_CONFIGURATION_DANS_L_ADMIN}"
        )

        # Sans code, Instagram renvoie `error` : la personne a refusé l'autorisation.
        # / Without a code, Instagram sends `error`: the person declined.
        code_d_autorisation = request.GET.get("code")
        if not code_d_autorisation:
            logger.warning(
                f"RetourInstagram : lieu {lieu.schema_name}, pas de code "
                f"(error={request.GET.get('error', '')})"
            )
            return HttpResponseRedirect(
                f"{adresse_de_la_configuration_du_lieu}?instagram=echec"
            )

        try:
            compte_instagram = echanger_le_code(code_d_autorisation)
        except ErreurInstagram as erreur_instagram:
            # Le message d'ErreurInstagram ne contient ni jeton, ni secret, ni code.
            # / ErreurInstagram's message holds no token, secret or code.
            logger.warning(
                f"RetourInstagram : lieu {lieu.schema_name}, échec : {erreur_instagram}"
            )
            return HttpResponseRedirect(
                f"{adresse_de_la_configuration_du_lieu}?instagram=echec"
            )

        with tenant_context(lieu):
            configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
            configuration_reseaux.set_jeton_instagram(compte_instagram["jeton"])
            configuration_reseaux.instagram_identifiant_utilisateur = compte_instagram[
                "identifiant_utilisateur"
            ]
            configuration_reseaux.instagram_nom_du_compte = compte_instagram[
                "nom_du_compte"
            ]
            configuration_reseaux.instagram_jeton_obtenu_le = timezone.now()
            configuration_reseaux.instagram_renouvellement_echoue_le = None
            configuration_reseaux.save()

        return HttpResponseRedirect(
            f"{adresse_de_la_configuration_du_lieu}?instagram=connecte"
        )
