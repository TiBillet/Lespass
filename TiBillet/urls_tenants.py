from django.conf import settings
from django.conf.urls.static import static
from django.urls import path, include, re_path
from django.views.generic import RedirectView

from Administration.admin_tenant import staff_admin_site
# on modifie la creation du token pour rajouter access_token dans la réponse pour Postman
from ApiBillet.views import Webhook_stripe
from TiBillet.views_sitemap import sitemap_du_lieu, sitemap_du_lieu_ou_index_du_reseau
from reseaux_sociaux.views import RetourInstagramViewSet, RetourMobilizonViewSet

urlpatterns = [
    # path('jet/', include('jet.urls', 'jet')),  # Django JET URLS
    # re_path(r'^jet/dashboard/', include('jet.dashboard.urls', 'jet-dashboard')),  # Django JET dashboard URLS
    path('admin/', staff_admin_site.urls, name="staff_admin_site"),

    # Sitemaps : le detail est dans TiBillet/views_sitemap.py.
    # - /sitemap.xml : les pages du lieu, ou l'index du reseau sur la landing ;
    # - /sitemap-root.xml : les pages de la landing, citees par cet index.
    # / Sitemaps, see TiBillet/views_sitemap.py: venue pages, or the network index
    # on the landing; /sitemap-root.xml holds the landing's own pages.
    path('sitemap.xml', sitemap_du_lieu_ou_index_du_reseau, name='django.contrib.sitemaps.views.sitemap'),
    path('sitemap-root.xml', sitemap_du_lieu, name='sitemap_root'),

    # ------------------------------------------------------------------
    # POURQUOI TOUS CES MOTIFS COMMENCENT PAR « ^ »
    # / WHY EVERY PATTERN BELOW STARTS WITH "^"
    #
    # Django applique le motif d'un `re_path` avec `re.search()`, et non
    # `re.match()` : sans « ^ », le motif matche N'IMPORTE OU dans le chemin.
    # `r'crowd/'` capturait donc « /notre-crowd/ », et `r'api/'` capturait
    # « /documentation-api/ ». Une Page portant un tel slug devenait
    # introuvable — 403, ou pire, le contenu d'une autre app servi a sa place —
    # sans qu'aucune erreur ne previenne la personne qui l'avait creee.
    # `path()` n'a pas ce probleme : il est ancre par construction.
    # / Django matches a `re_path` with `re.search()`, not `re.match()`: without
    # "^" the pattern matches ANYWHERE in the path. `r'crowd/'` therefore
    # captured "/notre-crowd/". A Page using such a slug became unreachable,
    # silently. `path()` is unaffected: it is anchored by construction.
    #
    # Ancrage verrouille par un test :
    # tests/pytest/test_site_codecommun.py
    # ::test_les_routes_core_sont_ancrees_et_ne_capturent_pas_un_slug_de_page
    # / Anchoring is locked down by a test (see above).
    # ------------------------------------------------------------------
    re_path(r'^api/user/', include('AuthBillet.urls')),
    path('i18n/', include('django.conf.urls.i18n')),

    path('api/webhook_stripe/', Webhook_stripe.as_view()),


    # New semantic API v2
    re_path(r'^api/v2/', include('api_v2.urls')),

    # Appairage des appareils par code PIN. Seule la landing y repond : sur un lieu
    # ordinaire, la vue rend 404 (discovery/views.py).
    # AVANT `^api/`, qui attraperait cette adresse.
    # / Device pairing by PIN. Only the landing answers; venues get a 404 from the
    # view. BEFORE `^api/`, which would catch this address.
    path('api/discovery/', include('discovery.urls')),

    re_path(r'^api/', include('ApiBillet.urls')),

    # Le panneau Newsletter de l'admin. Routes NON publiques : le ViewSet est protege par
    # TenantAdminPermission. Appelees en HTMX depuis
    # Administration/templates/admin/ghost/panneau_newsletter.html
    # / The admin's Newsletter panel. NOT public: the ViewSet is guarded by
    # TenantAdminPermission. Called with HTMX from the admin panel.
    re_path(r'^newsletter/', include('newsletter.urls')),

    # Flux RSS des evenements : /rss/latest/feed/. La deconnexion, elle, vit
    # dans BaseBillet/urls.py ('deconnexion/' et son alias 'logout/').
    # / Events RSS feed. Logging out lives in BaseBillet/urls.py.
    re_path(r'^rss/', include('tibrss.urls')),

    # fwh : fedow Webhook
    re_path(r'^fwh/', include('fedow_connect.urls')),
    re_path(r'^fedow/', include('fedow_public.urls')),
    re_path(r'^crowd/', include('crowds.urls')),
    re_path(r'^contrib/', include('crowds.urls')),

    # Booking app
    path('booking/', include('booking.urls')),
  
    # Wizard d'onboarding nouveau tenant (SHARED : accessible aussi sur ROOT).
    # / Onboarding wizard for new tenants (SHARED: also reachable on ROOT).
    path('', include('onboard.urls')),

    # Stripe Connect — onboarding pour tenant EXISTANT (depuis l'admin Unfold).
    # Routes :
    #   - /stripe/onboard/from_config/
    #   - /stripe/onboard/return_from_config/<id_acc_connect>/
    # Migration 2026-05-16 : ces routes vivaient sous /tenant/onboard_stripe_*
    # avec le flow legacy de creation de tenant (supprime). Cf.
    # TECH_DOC/SESSIONS/MOYENS_PAIEMENT/.
    # / Stripe Connect onboarding for an EXISTING tenant (from Unfold admin).
    # Migrated 2026-05-16 from `/tenant/onboard_stripe_*` (legacy tenant
    # creation flow, removed).
    path('stripe/', include('PaiementStripe.urls')),

    # Caisse POS laboutik V2 + endpoints inventaire (stock) — portage S6
    path('laboutik/', include('laboutik.urls')),
    path('api/inventaire/', include('inventaire.urls')),

    # Parcours de recharge en libre-service (borne kiosque + TPE Stripe) — CHANTIER-02
    # / Self-service refill flow (kiosk terminal + Stripe card reader)
    path('kiosk/', include('kiosk.urls')),

    # Tireuses connectées (controlvanne) — API Pi + kiosk + calibration
    # / Connected beer taps (controlvanne) — Pi API + kiosk + calibration
    path('controlvanne/', include('controlvanne.urls')),

    # Retour de la connexion Instagram (OAuth), sur le domaine principal du lieu.
    # Le lieu déclare cette adresse dans la console Meta de son app. La vue est
    # protégée par le `state` signé (reseaux_sociaux/views.py).
    # / Instagram OAuth callback on the venue's primary domain, declared in its Meta app.
    path(
        "reseaux-sociaux/instagram/retour/",
        RetourInstagramViewSet.as_view({"get": "list"}),
    ),

    # Retour de la connexion Mobilizon (OAuth), sur le domaine principal du lieu.
    # Cette adresse est enregistrée avec l'app de Lespass sur l'instance du lieu
    # (reseaux_sociaux/copie_mobilizon.py, adresse_de_retour_mobilizon). La vue est
    # protégée par le `state` signé (reseaux_sociaux/views.py).
    # / Mobilizon OAuth callback on the venue's primary domain, registered with the app.
    path(
        "reseaux-sociaux/mobilizon/retour/",
        RetourMobilizonViewSet.as_view({"get": "list"}),
    ),

    # Anciennes adresses de l'explorer et de la recherche du reseau. La page
    # /federation/ les remplace. `query_string=True` garde `?q=` et `?v=`, que
    # seo/static/seo/explorer.js lit au chargement.
    # Avant `pages.urls`, dont la route /<slug>/ attrape tout.
    # / Former explorer and search addresses, query string kept for explorer.js.
    path(
        "explorer/",
        RedirectView.as_view(url="/federation/", permanent=True, query_string=True),
    ),
    path(
        "recherche/",
        RedirectView.as_view(url="/federation/", permanent=True, query_string=True),
    ),

    # Anciennes adresses des fiches de fonctionnalites : /features/caisse/ mene a la
    # page du CMS de meme slug, /caisse/. L'index /features/ est une page du CMS.
    # / Former feature pages: /features/caisse/ leads to the CMS page /caisse/.
    # The /features/ index is a CMS page.
    path(
        "features/<slug:slug>/",
        RedirectView.as_view(
            pattern_name="pages:page_publique", permanent=True, query_string=True
        ),
    ),

    path('', include('BaseBillet.urls')),

    # App pages : route attrape-tout /<slug>/. Incluse APRES BaseBillet pour que
    # les routes specifiques (/event/, /my_account/, etc.) restent prioritaires.
    # / pages app: /<slug>/ catch-all route. Included AFTER BaseBillet so the
    # specific routes (/event/, /my_account/, etc.) keep priority.
    path('', include('pages.urls')),

    # path('admin/', admin.site.urls, name="public_admin_url"),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

if settings.DEBUG and not settings.TEST:
    urlpatterns += [path("__reload__/", include("django_browser_reload.urls")),]

# Register custom error handlers
# handler404 : page 404 skin-aware + HTMX-aware (actif quand DEBUG=0).
# / handler404: skin-aware + HTMX-aware 404 page (active when DEBUG=0).
handler404 = 'BaseBillet.views.handler404'
handler500 = 'BaseBillet.views.handler500'
