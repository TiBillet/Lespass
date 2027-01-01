"""
Historique de l'admin pour les modifications faites depuis la caisse.
/ Admin history for changes made from the POS.

LOCALISATION : laboutik/historique_admin.py

L'admin Django garde un historique par fiche : bouton « Historique » en haut à
droite de la fiche (URL : /admin/<app>/<modèle>/<uuid>/history/), table
django_admin_log (modèle LogEntry). Le mode édition de la caisse y écrit aussi :
chaque modification d'un article, d'une catégorie ou d'un point de vente faite
depuis la caisse apparaît dans l'historique de sa fiche, avec le compte du
responsable de caisse comme auteur et « Depuis la caisse : … » comme message.
/ The POS edit mode writes into the Django admin history of each object.

Appelée par : ArticlePanelViewSet et ModeEditionViewSet (laboutik/views.py),
après chaque enregistrement réussi.
"""

from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.utils.translation import gettext as _

from BaseBillet.models import FutProduct, POSProduct, Product
from laboutik.session_caisse import responsable_de_la_session

# Réexportés pour les appelants : ajout ou modification.
# / Re-exported for callers: addition or change.
AJOUT = ADDITION
MODIFICATION = CHANGE


def _modele_de_la_fiche_admin(objet):
    """
    Le modèle dont l'admin affiche la fiche de cet objet. INDISPENSABLE : l'admin
    range l'historique par type de fiche (le proxy, pas la table). Un article de
    caisse s'ouvre dans « Articles de caisse » (POSProduct), un fût dans « Articles
    pour tireuses connectées » (FutProduct) : écrire au nom de Product le rendrait
    invisible.
    / The model whose admin page shows this object (history is per proxy).
    """
    if isinstance(objet, Product):
        if objet.categorie_article == Product.FUT:
            return FutProduct
        return POSProduct
    return type(objet)


def noter_dans_l_historique_de_l_admin(request, objet, message, action=MODIFICATION):
    """
    Écrit une ligne dans l'historique de l'admin de cet objet.
    / Writes one line into this object's admin history.

    :param request: la requête de la caisse (le responsable est lu en session)
    :param objet: le Product, la CategorieProduct ou le PointDeVente modifié
    :param message: ce qui a changé, en clair (déjà traduit)
    :param action: AJOUT ou MODIFICATION
    """
    responsable = responsable_de_la_session(request)
    auteur = request.user
    if responsable is not None and responsable.user_id is not None:
        auteur = responsable.user

    type_de_la_fiche = ContentType.objects.get_for_model(
        _modele_de_la_fiche_admin(objet), for_concrete_model=False
    )
    LogEntry.objects.log_action(
        user_id=auteur.pk,
        content_type_id=type_de_la_fiche.pk,
        object_id=str(objet.pk),
        object_repr=str(objet)[:200],
        action_flag=action,
        change_message=_("Depuis la caisse : %(message)s") % {"message": message},
    )
