# laboutik/urls.py
# Routage DRF pour l'interface de caisse LaBoutik.
# DRF routing for the LaBoutik cash register interface.
#
# Inclus depuis TiBillet/urls_tenants.py : path('laboutik/', include('laboutik.urls'))
# Included from TiBillet/urls_tenants.py: path('laboutik/', include('laboutik.urls'))
#
# URLs générées / Generated URLs :
#   /laboutik/caisse/                     → CaisseViewSet.list (page d'attente carte primaire)
#   /laboutik/caisse/carte_primaire/      → CaisseViewSet.carte_primaire (validation carte NFC)
#   /laboutik/caisse/point_de_vente/      → CaisseViewSet.point_de_vente (interface POS)
#   /laboutik/caisse/managed_card/        → CaisseViewSet.managed_card (interface cashless)
#   /laboutik/paiement/moyens_paiement/   → PaiementViewSet.moyens_paiement (boutons paiement)
#   /laboutik/paiement/confirmer/         → PaiementViewSet.confirmer (confirmation)
#   /laboutik/paiement/payer/             → PaiementViewSet.payer (exécution paiement)
#   /laboutik/paiement/lire_nfc/          → PaiementViewSet.lire_nfc (attente lecture NFC)
#   /laboutik/paiement/verifier_carte/    → PaiementViewSet.verifier_carte (check carte)
#   /laboutik/paiement/retour_carte/      → PaiementViewSet.retour_carte (feedback carte)
#   /laboutik/article-panel/<uuid>/panel/ → ArticlePanelViewSet.panel (menu contextuel)
#   /laboutik/article-panel/<uuid>/stock/ → ArticlePanelViewSet.stock_detail (vue stock)
#   /laboutik/article-panel/<uuid>/stock/<action>/ → ArticlePanelViewSet.stock_action (POST)
#   /laboutik/article-panel/<uuid>/stock/suivi/arreter/   → GET confirmation, POST stock_suivi_arreter
#   /laboutik/article-panel/<uuid>/stock/suivi/activer/   → GET confirmation du ON (quantité comptée)
#   /laboutik/article-panel/<uuid>/stock/suivi/reprendre/ → stock_suivi_reprendre (POST)
#   /laboutik/article-panel/<uuid>/stock/suivi/commencer/ → stock_suivi_commencer (POST)
#   Écrans du mode gérant / Manager mode screens :
#   /laboutik/article-panel/<uuid>/categorie/          → GET categorie_detail, POST categorie_choisir
#   /laboutik/article-panel/<uuid>/categorie/nouvelle/ → GET formulaire, POST categorie_nouvelle
#   /laboutik/article-panel/<uuid>/points-de-vente/nouveau/ → GET formulaire, POST point_de_vente_nouveau
#   /laboutik/article-panel/<uuid>/points-de-vente/    → points_de_vente_detail (GET)
#   /laboutik/article-panel/<uuid>/points-de-vente/<pdv_uuid>/ → point_de_vente_basculer (POST)
#   /laboutik/article-panel/<uuid>/tarifs/             → tarifs_detail (GET), tarif_creer (POST)
#   /laboutik/article-panel/<uuid>/tarifs/<price_uuid>/ → tarif_modifier (POST)
#   /laboutik/article-panel/<uuid>/apparence/          → apparence_detail (GET)
#   /laboutik/article-panel/<uuid>/apparence/couleur/  → apparence_couleur (POST)
#   /laboutik/article-panel/<uuid>/apparence/icone/    → apparence_icone (POST)
#   /laboutik/mode-edition/ordre-des-articles/   → ModeEditionViewSet.ordre_des_articles (POST)
#   /laboutik/mode-edition/ordre-des-categories/ → ModeEditionViewSet.ordre_des_categories (POST)
#   /laboutik/mode-edition/articles/ → ModeEditionViewSet : GET ajout_article_formulaire, POST ajout_article
#   /laboutik/mode-edition/articles/nouveau/ → ModeEditionViewSet : GET nouvel_article_formulaire, POST nouvel_article
#   /laboutik/mode-edition/categories/<uuid>/ → ModeEditionViewSet : GET categorie_formulaire, POST categorie_modifier

from django.urls import path
from rest_framework import routers

from laboutik.views import (
    ArticlePanelViewSet,
    CaisseViewSet,
    CommandeViewSet,
    LaBoutikAuthBridgeView,
    ModeEditionViewSet,
    PaiementViewSet,
    PartageViewSet,
    VentesEnPauseViewSet,
)
from laboutik.views_reprise_de_solde import RepriseDeSoldeViewSet

router = routers.DefaultRouter()
router.register(r"caisse", CaisseViewSet, basename="laboutik-caisse")
router.register(r"paiement", PaiementViewSet, basename="laboutik-paiement")
router.register(r"commande", CommandeViewSet, basename="laboutik-commande")
router.register(r"partage", PartageViewSet, basename="laboutik-partage")
router.register(r"pause", VentesEnPauseViewSet, basename="laboutik-pause")
# Borne de reprise de solde des anciennes cartes (Pi) : JSON, clé d'API LaBoutik.
# / Old cards balance takeover kiosk (Pi): JSON, LaBoutik API key.
router.register(
    r"reprise-solde", RepriseDeSoldeViewSet, basename="laboutik-reprise-solde"
)

# Panel contextuel article — hors router DRF (URLs manuelles)
# / Article context panel — outside DRF router (manual URLs)
_panel = ArticlePanelViewSet.as_view({"get": "panel"})
_stock_detail = ArticlePanelViewSet.as_view({"get": "stock_detail"})
_stock_action = ArticlePanelViewSet.as_view({"post": "stock_action"})
_toggle_bloquant = ArticlePanelViewSet.as_view({"post": "toggle_bloquant"})
_stock_suivi_arreter = ArticlePanelViewSet.as_view(
    {"get": "stock_suivi_arreter_confirmation", "post": "stock_suivi_arreter"}
)
_stock_suivi_activer = ArticlePanelViewSet.as_view({"get": "stock_suivi_activer_formulaire"})
_stock_suivi_reprendre = ArticlePanelViewSet.as_view({"post": "stock_suivi_reprendre"})
_stock_suivi_commencer = ArticlePanelViewSet.as_view({"post": "stock_suivi_commencer"})
_categorie = ArticlePanelViewSet.as_view(
    {"get": "categorie_detail", "post": "categorie_choisir"}
)
_categorie_nouvelle = ArticlePanelViewSet.as_view(
    {"get": "categorie_nouvelle_formulaire", "post": "categorie_nouvelle"}
)
_points_de_vente_detail = ArticlePanelViewSet.as_view({"get": "points_de_vente_detail"})
_point_de_vente_nouveau = ArticlePanelViewSet.as_view(
    {"get": "point_de_vente_nouveau_formulaire", "post": "point_de_vente_nouveau"}
)
_point_de_vente_basculer = ArticlePanelViewSet.as_view(
    {"post": "point_de_vente_basculer"}
)
_tarifs_detail = ArticlePanelViewSet.as_view(
    {"get": "tarifs_detail", "post": "tarif_creer"}
)
_tarif_modifier = ArticlePanelViewSet.as_view({"post": "tarif_modifier"})
_apparence_detail = ArticlePanelViewSet.as_view({"get": "apparence_detail"})
_apparence_couleur = ArticlePanelViewSet.as_view({"post": "apparence_couleur"})
_apparence_icone = ArticlePanelViewSet.as_view({"post": "apparence_icone"})

# Mode édition de la caisse : ordre des tuiles et des catégories (POST seulement)
# / POS edit mode: tile and category order (POST only)
_ordre_des_articles = ModeEditionViewSet.as_view({"post": "ordre_des_articles"})
_ordre_des_categories = ModeEditionViewSet.as_view({"post": "ordre_des_categories"})

# Ajouter un article au point de vente (vue « Tous » du mode édition)
# / Add an article to the point of sale (edit mode "All" view)
_ajout_article_au_point_de_vente = ModeEditionViewSet.as_view(
    {"get": "ajout_article_formulaire", "post": "ajout_article"}
)

# Créer un article et l'ajouter au point de vente (mode édition)
# / Create an article and add it to the point of sale (edit mode)
_nouvel_article = ModeEditionViewSet.as_view(
    {"get": "nouvel_article_formulaire", "post": "nouvel_article"}
)

# Couleur, icône et TVA d'une catégorie (crayon du menu, mode édition)
# / Category color, icon and VAT (menu pencil, edit mode)
_categorie_du_mode_edition = ModeEditionViewSet.as_view(
    {"get": "categorie_formulaire", "post": "categorie_modifier"}
)

urlpatterns = [
    path(
        "auth/bridge/",
        LaBoutikAuthBridgeView.as_view(),
        name="laboutik-auth-bridge",
    ),
    path(
        "article-panel/<uuid:product_uuid>/panel/",
        _panel,
        name="article-panel",
    ),
    path(
        "article-panel/<uuid:product_uuid>/stock/",
        _stock_detail,
        name="article-panel-stock",
    ),
    path(
        "article-panel/<uuid:product_uuid>/stock/suivi/arreter/",
        _stock_suivi_arreter,
        name="article-panel-stock-suivi-arreter",
    ),
    path(
        "article-panel/<uuid:product_uuid>/stock/suivi/activer/",
        _stock_suivi_activer,
        name="article-panel-stock-suivi-activer",
    ),
    path(
        "article-panel/<uuid:product_uuid>/stock/suivi/reprendre/",
        _stock_suivi_reprendre,
        name="article-panel-stock-suivi-reprendre",
    ),
    path(
        "article-panel/<uuid:product_uuid>/stock/suivi/commencer/",
        _stock_suivi_commencer,
        name="article-panel-stock-suivi-commencer",
    ),
    path(
        "article-panel/<uuid:product_uuid>/stock/toggle-bloquant/",
        _toggle_bloquant,
        name="article-panel-stock-toggle-bloquant",
    ),
    path(
        "article-panel/<uuid:product_uuid>/stock/<str:action>/",
        _stock_action,
        name="article-panel-stock-action",
    ),
    path(
        "article-panel/<uuid:product_uuid>/categorie/",
        _categorie,
        name="article-panel-categorie",
    ),
    path(
        "article-panel/<uuid:product_uuid>/categorie/nouvelle/",
        _categorie_nouvelle,
        name="article-panel-categorie-nouvelle",
    ),
    path(
        "article-panel/<uuid:product_uuid>/points-de-vente/nouveau/",
        _point_de_vente_nouveau,
        name="article-panel-point-de-vente-nouveau",
    ),
    path(
        "article-panel/<uuid:product_uuid>/points-de-vente/",
        _points_de_vente_detail,
        name="article-panel-points-de-vente",
    ),
    path(
        "article-panel/<uuid:product_uuid>/points-de-vente/<uuid:pdv_uuid>/",
        _point_de_vente_basculer,
        name="article-panel-point-de-vente-basculer",
    ),
    path(
        "article-panel/<uuid:product_uuid>/tarifs/",
        _tarifs_detail,
        name="article-panel-tarifs",
    ),
    path(
        "article-panel/<uuid:product_uuid>/tarifs/<uuid:price_uuid>/",
        _tarif_modifier,
        name="article-panel-tarif-modifier",
    ),
    path(
        "article-panel/<uuid:product_uuid>/apparence/",
        _apparence_detail,
        name="article-panel-apparence",
    ),
    path(
        "article-panel/<uuid:product_uuid>/apparence/couleur/",
        _apparence_couleur,
        name="article-panel-apparence-couleur",
    ),
    path(
        "article-panel/<uuid:product_uuid>/apparence/icone/",
        _apparence_icone,
        name="article-panel-apparence-icone",
    ),
    path(
        "mode-edition/ordre-des-articles/",
        _ordre_des_articles,
        name="laboutik-mode-edition-ordre-des-articles",
    ),
    path(
        "mode-edition/ordre-des-categories/",
        _ordre_des_categories,
        name="laboutik-mode-edition-ordre-des-categories",
    ),
    path(
        "mode-edition/articles/",
        _ajout_article_au_point_de_vente,
        name="laboutik-mode-edition-articles",
    ),
    path(
        "mode-edition/articles/nouveau/",
        _nouvel_article,
        name="laboutik-mode-edition-nouvel-article",
    ),
    path(
        "mode-edition/categories/<uuid:categorie_uuid>/",
        _categorie_du_mode_edition,
        name="laboutik-mode-edition-categorie",
    ),
] + router.urls
