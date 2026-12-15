from django.urls import path, include
from rest_framework.routers import DefaultRouter

from .views import (
    EventViewSet,
    PostalAddressViewSet,
    ProductViewSet,
    SaleViewSet,
    ReservationViewSet,
    MembershipViewSet,
    WalletRefillViewSet,
    CrowdInitiativeViewSet,
    PageViewSet,
    BlocViewSet,
    ClosureViewSet,
    AccountViewSet,
)
from .views_payment_requests import PaymentRequestViewSet
from .views_benevolat import (
    VolunteerNeedViewSet,
    VolunteerPlanningViewSet,
    VolunteerSignupViewSet,
    VolunteerTaskViewSet,
)

router = DefaultRouter()
# basename must be 'event' to align with ExternalApiKey.api_permissions()
router.register(r"events", EventViewSet, basename="event")
# Postal address endpoints (use basename 'postaladdress' to map to ExternalApiKey.api_permissions)
router.register(r"postal-addresses", PostalAddressViewSet, basename="postaladdress")
# Product endpoints (use basename 'product' to map to ExternalApiKey.api_permissions)
router.register(r"products", ProductViewSet, basename="product")
# Route API des ventes (LigneArticle)
router.register(r'sales', SaleViewSet, basename='sale')
# Reservation endpoints (use basename 'reservation' to map to ExternalApiKey.api_permissions)
router.register(r"reservations", ReservationViewSet, basename="reservation")
# Membership endpoints (use basename 'membership' to map to ExternalApiKey.api_permissions)
router.register(r"memberships", MembershipViewSet, basename="membership")
# Wallet gift-refill endpoint (basename 'walletrefill' -> ExternalApiKey.gift_asset)
router.register(r"wallet-refills", WalletRefillViewSet, basename="walletrefill")
router.register(r"initiatives", CrowdInitiativeViewSet, basename="crowd")
# basename = cle de api_permissions() (page / bloc)
router.register(r"pages", PageViewSet, basename="page")
router.register(r"blocs", BlocViewSet, basename="bloc")
# Comptabilite (logiciels comptables) : basenames "closure" et "account", tous deux
# ouverts par ExternalApiKey.comptabilite.
# / Accounting (accounting software): both opened by ExternalApiKey.comptabilite.
router.register(r"closures", ClosureViewSet, basename="closure")
router.register(r"accounts", AccountViewSet, basename="account")
# Bénévolat : quatre basenames, tous ouverts par ExternalApiKey.volunteering.
# / Volunteering: four basenames, all opened by ExternalApiKey.volunteering.
router.register(r"volunteer-tasks", VolunteerTaskViewSet, basename="volunteertask")
router.register(r"volunteer-plannings", VolunteerPlanningViewSet, basename="volunteerplanning")
router.register(r"volunteer-needs", VolunteerNeedViewSet, basename="volunteerneed")
router.register(r"volunteer-signups", VolunteerSignupViewSet, basename="volunteersignup")
# Demandes de paiement : basename "paymentrequest" -> ExternalApiKey.payment_request.
# Deux adresses : payment-requests/ (cle dans l'en-tete) et
# payment-requests/<cle>/key/ (cle dans l'adresse, action `key`).
# / Payment requests: header key, or key in the address (`key` action).
router.register(r"payment-requests", PaymentRequestViewSet, basename="paymentrequest")
urlpatterns = [
    path("", include(router.urls)),
]
