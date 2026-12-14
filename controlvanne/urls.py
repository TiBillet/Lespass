"""
URLs du module tireuse connectee (controlvanne).
/ URLs for the connected tap module (controlvanne).

LOCALISATION : controlvanne/urls.py

Routes API (Raspberry Pi) :
- /controlvanne/api/tireuse/ping/       → TireuseViewSet.ping
- /controlvanne/api/tireuse/authorize/  → TireuseViewSet.authorize
- /controlvanne/api/tireuse/event/      → TireuseViewSet.event

Route auth kiosk :
- /controlvanne/auth-kiosk/             → AuthKioskView

Routes kiosk (ecrans Pi) :
- /controlvanne/kiosk/                  → KioskViewSet.list
- /controlvanne/kiosk/<uuid>/           → KioskViewSet.retrieve

Routes du panneau de contrôle (admin du lieu, controles_tireuse_views.py) :
- /controlvanne/kiosk/<uuid>/panneau/               → ControlesTireuseViewSet.panneau
- /controlvanne/kiosk/<uuid>/etat/                  → ControlesTireuseViewSet.changer_etat
- /controlvanne/kiosk/<uuid>/etalonnage/demander/   → ControlesTireuseViewSet.demander_etalonnage
- /controlvanne/kiosk/<uuid>/etalonnage/annuler/    → ControlesTireuseViewSet.annuler_etalonnage
- /controlvanne/kiosk/<uuid>/etalonnage/saisir/     → ControlesTireuseViewSet.saisir_etalonnage
"""

from django.urls import path, include
from rest_framework import routers

from controlvanne.viewsets import TireuseViewSet, AuthKioskView, KioskViewSet
from controlvanne.controles_tireuse_views import ControlesTireuseViewSet

router = routers.DefaultRouter()
router.register(r"api/tireuse", TireuseViewSet, basename="controlvanne-tireuse")

urlpatterns = [
    # Auth kiosk
    path("auth-kiosk/", AuthKioskView.as_view(), name="controlvanne-auth-kiosk"),

    # Kiosk
    path("kiosk/", KioskViewSet.as_view({"get": "list"}), name="controlvanne-kiosk-list"),
    path("kiosk/<uuid:pk>/", KioskViewSet.as_view({"get": "retrieve"}), name="controlvanne-kiosk-detail"),

    # Panneau de contrôle d'une tireuse : état et étalonnage (admin du lieu)
    # / Tap control panel: state and calibration (venue admin)
    path(
        "kiosk/<uuid:pk>/panneau/",
        ControlesTireuseViewSet.as_view({"get": "panneau"}),
        name="controlvanne-panneau",
    ),
    path(
        "kiosk/<uuid:pk>/etat/",
        ControlesTireuseViewSet.as_view({"post": "changer_etat"}),
        name="controlvanne-changer-etat",
    ),
    path(
        "kiosk/<uuid:pk>/etalonnage/demander/",
        ControlesTireuseViewSet.as_view({"post": "demander_etalonnage"}),
        name="controlvanne-demander-etalonnage",
    ),
    path(
        "kiosk/<uuid:pk>/etalonnage/annuler/",
        ControlesTireuseViewSet.as_view({"post": "annuler_etalonnage"}),
        name="controlvanne-annuler-etalonnage",
    ),
    path(
        "kiosk/<uuid:pk>/etalonnage/saisir/",
        ControlesTireuseViewSet.as_view({"post": "saisir_etalonnage"}),
        name="controlvanne-saisir-etalonnage",
    ),

    # ViewSet DRF : ping, authorize, event
    path("", include(router.urls)),
]
