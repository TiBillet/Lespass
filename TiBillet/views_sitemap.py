"""
Les sitemaps servis par un lieu, et par la landing.
/ Sitemaps served by a venue, and by the landing.

LOCALISATION : TiBillet/views_sitemap.py

Routes déclarées dans TiBillet/urls_tenants.py :
- `/sitemap.xml` : `sitemap_du_lieu_ou_index_du_reseau` ;
- `/sitemap-root.xml` : `sitemap_du_lieu`.
"""

from django.contrib.sitemaps.views import sitemap
from django.db import connection

from BaseBillet.sitemap import EventSitemap, StaticViewSitemap
from booking.sitemap import PlanningSitemap, RessourceSitemap
from Customers.models import Client
from pages.sitemap import PageSitemap
from seo.views import sitemap_index_view

# Chaque section s'ouvre aussi seule : /sitemap.xml?section=events
# Pas de section pour les adhésions : /memberships/<uuid>/ rend un fragment HTMX sans
# <html>, qui n'est pas une page à indexer. La page /memberships/ est dans 'static'.
# / Each section also opens alone. No membership section: /memberships/<uuid>/ is an
# HTMX fragment, not an indexable page. /memberships/ itself is in 'static'.
SECTIONS_DU_SITEMAP = {
    "events": EventSitemap,
    "static": StaticViewSitemap,
    "pages": PageSitemap,
    "ressources": RessourceSitemap,
    "plannings": PlanningSitemap,
}


def sitemap_du_lieu(request):
    """
    Les pages du lieu courant : évènements, pages CMS, ressources, plannings.
    / The current venue's own pages.

    LOCALISATION : TiBillet/views_sitemap.py
    """
    return sitemap(
        request,
        sitemaps=SECTIONS_DU_SITEMAP,
        template_name="sitemaps/sitemap.xml",
    )


def sitemap_du_lieu_ou_index_du_reseau(request):
    """
    Sur un lieu : son sitemap. Sur la landing : l'index des sitemaps du réseau.
    / On a venue: its sitemap. On the landing: the network sitemap index.

    LOCALISATION : TiBillet/views_sitemap.py

    FLUX sur la landing :
    1. `/sitemap.xml` rend l'index, lu dans le cache SEO (`SITEMAP_INDEX`).
    2. L'index cite `/sitemap-root.xml`, puis le sitemap de chaque lieu.
    3. `/sitemap-root.xml` liste les pages de la landing (`sitemap_du_lieu`).
    """
    est_la_landing = connection.tenant.categorie == Client.LANDING
    if est_la_landing:
        return sitemap_index_view(request)
    return sitemap_du_lieu(request)
