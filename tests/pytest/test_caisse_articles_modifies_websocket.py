"""
Mode édition : les autres caisses sont prévenues par WebSocket (chantier 05).
/ Edit mode: the other POS terminals are notified through the WebSocket.

LOCALISATION : tests/pytest/test_caisse_articles_modifies_websocket.py
SPEC : TECH_DOC/SESSIONS/MODE_EDITION_CAISSE/CHANTIER-05-rechargement-par-websocket.md

Ce qui est vérifié :
- l'aide envoie le marqueur au groupe du lieu (laboutik-jauges-<schéma>), type
  « articles_modifies », après le commit ; rien si la transaction est annulée ;
  une erreur d'envoi ne remonte pas ;
- les actions du mode édition qui réussissent envoient le message (tarif créé,
  ordre des articles et des catégories, ajout au point de vente, crayon de la
  catégorie) ; celles qui échouent n'en envoient pas ; les actions de stock non
  plus (leurs badges ont leur propre message) ;
- le marqueur hors bande et celui de l'écran de vente ;
- le consumer pousse le message au navigateur.

Les tests tournent dans une transaction : django_capture_on_commit_callbacks
exécute les on_commit. broadcast_html est remplacé (pas de Redis). Voir la section
« WebSocket et Django Channels » de tests/PIEGES.md.

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_caisse_articles_modifies_websocket.py -v
"""

import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

import pytest
from channels.testing import WebsocketCommunicator
from django.db import transaction
from django.template.loader import render_to_string
from django.test import override_settings
from django_tenants.utils import tenant_context

from AuthBillet.models import TibilletUser
from BaseBillet.models import CategorieProduct, Price, Product
from fabriques_panier import client_connecte, configuration_modifiee
from fabriques_responsable_caisse import (
    creer_un_responsable_de_caisse,
    ouvrir_la_caisse_en_session,
)
from inventaire.models import Stock, UniteStock
from laboutik.models import PointDeVente

pytestmark = pytest.mark.django_db

TYPE_DU_MESSAGE = "articles_modifies"
CANAL_EN_MEMOIRE = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}


@pytest.fixture
def lieu(tenant):
    """Le lieu `lespass`, module caisse allumé EN MÉMOIRE (jamais sauvé).
    / The `lespass` venue, register module on in memory only."""
    with tenant_context(tenant):
        with configuration_modifiee(module_caisse=True):
            yield SimpleNamespace(tenant=tenant)


def creer_un_point_de_vente():
    return PointDeVente.objects.create(
        name=f"TEST_ws pv {uuid.uuid4().hex[:6]}",
        comportement=PointDeVente.DIRECT,
        service_direct=True,
        hidden=False,
    )


def creer_un_article():
    article = Product.objects.create(
        name=f"TEST_ws article {uuid.uuid4().hex[:6]}",
        methode_caisse=Product.VENTE,
        publish=True,
    )
    Price.objects.create(product=article, name="Unité", prix=Decimal("2.00"))
    return article


def client_de_caisse(lieu, points_de_vente=()):
    """Un terminal connecté, avec un responsable en mode gérant en session.
    / A logged-in terminal with a manager-mode manager in session."""
    identifiant = uuid.uuid4().hex[:8]
    terminal = TibilletUser.objects.create(
        email=f"terminal-{identifiant}@terminals.local",
        username=f"terminal-{identifiant}@terminals.local",
        espece=TibilletUser.TYPE_TERM,
        terminal_role=TibilletUser.ROLE_LABOUTIK,
        client_source=lieu.tenant,
        is_active=True,
    )
    client = client_connecte(terminal, langue="fr")
    responsable = creer_un_responsable_de_caisse(
        points_de_vente=points_de_vente, edit_mode=True
    )
    ouvrir_la_caisse_en_session(client, responsable)
    return client


def messages_articles_modifies(faux_broadcast):
    """Les appels de broadcast_html de type « articles_modifies » (les actions
    de stock en font d'autres). / Only the "articles_modifies" calls."""
    appels = []
    for appel in faux_broadcast.call_args_list:
        if appel.kwargs.get("message_type") == TYPE_DU_MESSAGE:
            appels.append(appel)
    return appels


@pytest.fixture
def faux_broadcast():
    with mock.patch("wsocket.broadcast.broadcast_html") as faux:
        yield faux


# --------------------------------------------------------------------------
# L'aide d'envoi / The sending helper
# --------------------------------------------------------------------------


def test_l_aide_envoie_le_marqueur_au_groupe_du_lieu_apres_le_commit(
    lieu, faux_broadcast, django_capture_on_commit_callbacks
):
    """Groupe du lieu, gabarit du marqueur, type « articles_modifies », et
    seulement au commit. / Venue group, marker template, after commit."""
    from wsocket.broadcast import prevenir_les_caisses_que_les_articles_ont_change

    with django_capture_on_commit_callbacks(execute=True):
        prevenir_les_caisses_que_les_articles_ont_change()
        assert faux_broadcast.call_count == 0

    faux_broadcast.assert_called_once_with(
        f"laboutik-jauges-{lieu.tenant.schema_name}",
        "laboutik/partial/hx_articles_modifies.html",
        {},
        message_type=TYPE_DU_MESSAGE,
    )


def test_rien_ne_part_si_la_transaction_est_annulee(
    lieu, faux_broadcast, django_capture_on_commit_callbacks
):
    """Transaction annulée : aucun message. / Rolled back: no message."""
    from wsocket.broadcast import prevenir_les_caisses_que_les_articles_ont_change

    with django_capture_on_commit_callbacks(execute=True):
        try:
            with transaction.atomic():
                prevenir_les_caisses_que_les_articles_ont_change()
                raise RuntimeError("annulation voulue")
        except RuntimeError:
            pass

    assert faux_broadcast.call_count == 0


def test_une_erreur_d_envoi_ne_remonte_pas(
    lieu, faux_broadcast, django_capture_on_commit_callbacks
):
    """Redis absent : journalisé, jamais levé (la modification est enregistrée).
    / Send error is logged, not raised."""
    from wsocket.broadcast import prevenir_les_caisses_que_les_articles_ont_change

    faux_broadcast.side_effect = ConnectionError("Redis absent")

    with django_capture_on_commit_callbacks(execute=True):
        prevenir_les_caisses_que_les_articles_ont_change()

    assert faux_broadcast.call_count == 1


# --------------------------------------------------------------------------
# Les actions du mode édition / Edit mode actions
# --------------------------------------------------------------------------


@pytest.mark.parametrize("montant, attendu", [("3,50", 1), ("abc", 0)])
def test_creer_un_tarif_previent_seulement_s_il_reussit(
    lieu, faux_broadcast, django_capture_on_commit_callbacks, montant, attendu
):
    """Tarif créé : un message. Montant illisible : aucun.
    / Created price: one message; refused: none."""
    article = creer_un_article()
    client = client_de_caisse(lieu)

    with django_capture_on_commit_callbacks(execute=True):
        client.post(
            f"/laboutik/article-panel/{article.uuid}/tarifs/", {"prix": montant}
        )

    assert len(messages_articles_modifies(faux_broadcast)) == attendu


def test_l_ordre_des_articles_previent_seulement_s_il_reussit(
    lieu, faux_broadcast, django_capture_on_commit_callbacks
):
    """Ordre enregistré (204) : un message. Liste refusée (400) : aucun.
    / Saved order: one message; refused: none."""
    premier, second = creer_un_article(), creer_un_article()
    client = client_de_caisse(lieu)

    with django_capture_on_commit_callbacks(execute=True):
        refus = client.post(
            "/laboutik/mode-edition/ordre-des-articles/",
            {"produits": [str(uuid.uuid4())]},
        )
    assert refus.status_code == 400
    assert len(messages_articles_modifies(faux_broadcast)) == 0

    with django_capture_on_commit_callbacks(execute=True):
        reponse = client.post(
            "/laboutik/mode-edition/ordre-des-articles/",
            {"produits": [str(second.uuid), str(premier.uuid)]},
        )
    assert reponse.status_code == 204
    assert len(messages_articles_modifies(faux_broadcast)) == 1


def test_l_ordre_des_categories_previent(
    lieu, faux_broadcast, django_capture_on_commit_callbacks
):
    """Ordre des catégories enregistré : un message.
    / Saved category order: one message."""
    premiere = CategorieProduct.objects.create(name=f"TEST_ws A {uuid.uuid4().hex[:6]}")
    seconde = CategorieProduct.objects.create(name=f"TEST_ws B {uuid.uuid4().hex[:6]}")
    client = client_de_caisse(lieu)

    with django_capture_on_commit_callbacks(execute=True):
        reponse = client.post(
            "/laboutik/mode-edition/ordre-des-categories/",
            {"categories": [str(seconde.uuid), str(premiere.uuid)]},
        )

    assert reponse.status_code == 204
    assert len(messages_articles_modifies(faux_broadcast)) == 1


def test_ajouter_au_point_de_vente_previent_seulement_s_il_reussit(
    lieu, faux_broadcast, django_capture_on_commit_callbacks
):
    """Article ajouté : un message. Déjà présent (refusé) : aucun.
    / Added: one message; already there: none."""
    point_de_vente = creer_un_point_de_vente()
    article = creer_un_article()
    client = client_de_caisse(lieu, points_de_vente=[point_de_vente])
    donnees = {"produit_uuid": str(article.uuid), "uuid_pv": str(point_de_vente.uuid)}

    with django_capture_on_commit_callbacks(execute=True):
        client.post("/laboutik/mode-edition/articles/", donnees)
    assert len(messages_articles_modifies(faux_broadcast)) == 1

    with django_capture_on_commit_callbacks(execute=True):
        client.post("/laboutik/mode-edition/articles/", donnees)
    assert len(messages_articles_modifies(faux_broadcast)) == 1


def test_le_crayon_de_la_categorie_previent(
    lieu, faux_broadcast, django_capture_on_commit_callbacks
):
    """Couleur de catégorie enregistrée : un message.
    / Saved category color: one message."""
    categorie = CategorieProduct.objects.create(
        name=f"TEST_ws C {uuid.uuid4().hex[:6]}"
    )
    client = client_de_caisse(lieu)

    with django_capture_on_commit_callbacks(execute=True):
        client.post(
            f"/laboutik/mode-edition/categories/{categorie.uuid}/",
            {"couleur_fond": "#a1d9fe"},
        )

    assert len(messages_articles_modifies(faux_broadcast)) == 1


def test_les_actions_de_stock_ne_previennent_pas(
    lieu, faux_broadcast, django_capture_on_commit_callbacks
):
    """Réception de stock, vente hors stock : leurs badges ont leur propre
    message, pas « articles_modifies ». / Stock actions send no such message."""
    article = creer_un_article()
    Stock.objects.create(
        product=article,
        quantite=5,
        unite=UniteStock.UN,
        autoriser_vente_hors_stock=True,
        actif=True,
    )
    client = client_de_caisse(lieu)

    with django_capture_on_commit_callbacks(execute=True):
        client.post(
            f"/laboutik/article-panel/{article.uuid}/stock/reception/",
            {"quantite": "3", "motif": ""},
        )
        client.post(f"/laboutik/article-panel/{article.uuid}/stock/toggle-bloquant/")

    assert len(messages_articles_modifies(faux_broadcast)) == 0


# --------------------------------------------------------------------------
# Marqueurs et consumer / Markers and consumer
# --------------------------------------------------------------------------


def test_le_marqueur_hors_bande_porte_l_attente(lieu):
    """Le message remplace le marqueur (même id) avec data-en-attente="true".
    / The message replaces the marker with the pending flag."""
    html = render_to_string("laboutik/partial/hx_articles_modifies.html", {})

    assert 'id="caisse-articles-modifies"' in html
    assert 'hx-swap-oob="outerHTML"' in html
    assert 'data-en-attente="true"' in html


def test_l_ecran_de_vente_rend_le_marqueur_sans_attente_et_l_annonce(lieu):
    """L'écran de vente rend le marqueur sans attente, hors de #products, et la
    zone d'annonce. / Sales screen: marker without flag, and the announcement."""
    point_de_vente = creer_un_point_de_vente()
    point_de_vente.products.add(creer_un_article())
    client = client_de_caisse(lieu, points_de_vente=[point_de_vente])

    page = client.get(
        f"/laboutik/caisse/point_de_vente/?uuid_pv={point_de_vente.uuid}"
    ).content.decode()

    debut = page.index('id="caisse-articles-modifies"')
    balise = page[page.rindex("<div", 0, debut) : page.index(">", debut) + 1]
    assert "data-en-attente" not in balise
    assert 'data-testid="caisse-annonce-articles-mis-a-jour"' in page
    assert page.index('id="caisse-articles-modifies"') > page.index('id="products"')


@pytest.mark.asyncio
async def test_le_consumer_pousse_le_message_au_navigateur(tenant):
    """Un group_send « articles_modifies » au groupe du lieu arrive au
    navigateur, tel quel. / The consumer forwards the message as is."""
    from channels.layers import get_channel_layer

    from wsocket.consumers import LaboutikConsumer

    with override_settings(CHANNEL_LAYERS=CANAL_EN_MEMOIRE):
        communicator = WebsocketCommunicator(
            LaboutikConsumer.as_asgi(), f"/ws/laboutik/{uuid.uuid4()}/"
        )
        communicator.scope["url_route"] = {"kwargs": {"pv_uuid": str(uuid.uuid4())}}
        communicator.scope["tenant"] = tenant
        connecte, _code = await communicator.connect()
        assert connecte is True

        await get_channel_layer().group_send(
            f"laboutik-jauges-{tenant.schema_name}",
            {"type": TYPE_DU_MESSAGE, "html": "<div id='marqueur'></div>"},
        )

        assert await communicator.receive_from(timeout=2) == "<div id='marqueur'></div>"
        await communicator.disconnect()
