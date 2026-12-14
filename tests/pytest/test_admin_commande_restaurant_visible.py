"""
Les articles d'une commande de restaurant sont visibles par l'administrateur du lieu.
/ Restaurant order articles are visible to the venue admin.

LOCALISATION : tests/pytest/test_admin_commande_restaurant_visible.py

L'inline ArticleCommandeSauvegardeInline (Administration/admin/laboutik.py) est en
lecture seule. Ses droits passent par TenantAdminPermissionWithRequest, jamais par
les permissions natives de Django, qu'aucun administrateur de lieu ne possede.
/ The inline rights go through TenantAdminPermissionWithRequest, never native perms.
"""

import pytest
from django.test import RequestFactory
from django_tenants.utils import tenant_context

from Administration.admin.laboutik import ArticleCommandeSauvegardeInline
from Administration.admin.site import staff_admin_site
from fabriques_panier import creer_utilisateur
from laboutik.models import CommandeSauvegarde


def requete_de(utilisateur):
    """Une requete d'admin portee par cet utilisateur. / An admin request by this user."""
    requete = RequestFactory().get("/admin/laboutik/commandesauvegarde/")
    requete.user = utilisateur
    return requete


def inline_des_articles_de_commande():
    """L'inline tel que l'admin des commandes l'instancie. / The inline, as the admin builds it."""
    return ArticleCommandeSauvegardeInline(CommandeSauvegarde, staff_admin_site)


@pytest.mark.django_db
def test_l_admin_du_lieu_voit_les_articles_sans_pouvoir_les_modifier(tenant):
    with tenant_context(tenant):
        administrateur_du_lieu = creer_utilisateur(prenom="Admin", nom="Restaurant")
        administrateur_du_lieu.client_admin.add(tenant)
        requete = requete_de(administrateur_du_lieu)
        inline = inline_des_articles_de_commande()

        assert administrateur_du_lieu.is_superuser is False
        assert inline.has_view_permission(requete) is True
        assert inline.has_change_permission(requete) is False
        assert inline.has_add_permission(requete) is False
        assert inline.has_delete_permission(requete) is False


@pytest.mark.django_db
def test_un_utilisateur_qui_n_est_pas_admin_du_lieu_ne_voit_pas_les_articles(tenant):
    with tenant_context(tenant):
        simple_utilisateur = creer_utilisateur(prenom="Client", nom="Restaurant")
        requete = requete_de(simple_utilisateur)
        inline = inline_des_articles_de_commande()

        assert inline.has_view_permission(requete) is False
