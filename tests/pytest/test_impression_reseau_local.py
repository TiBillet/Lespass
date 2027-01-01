"""
tests/pytest/test_impression_reseau_local.py
Imprimantes du réseau local : la tablette qui a fait la vente porte le ticket.
/ Local network printers: the tablet that made the sale carries the ticket.

LOCALISATION : tests/pytest/test_impression_reseau_local.py

Lancement / Run:
    poetry run pytest tests/pytest/test_impression_reseau_local.py -v
"""

import base64
import json
import sys
import uuid
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

import pytest  # noqa: E402
from asgiref.sync import async_to_sync, sync_to_async  # noqa: E402
from channels.testing import WebsocketCommunicator  # noqa: E402
from django.contrib.auth.models import AnonymousUser  # noqa: E402
from django_tenants.utils import tenant_context  # noqa: E402

from AuthBillet.models import TermUser, TibilletUser  # noqa: E402
from Customers.models import Client as TenantClient  # noqa: E402
from laboutik.models import EnvoiEnPreparation, Printer, Terminal  # noqa: E402
from laboutik.printing import imprimer, imprimer_ticket_de_test  # noqa: E402
from laboutik.printing.tasks import imprimer_async  # noqa: E402
from laboutik.services_table import enregistrer_l_envoi_en_preparation  # noqa: E402
from laboutik.views import _construire_state  # noqa: E402
from wsocket.consumers import ImpressionReseauConsumer, LaboutikConsumer  # noqa: E402

pytestmark = pytest.mark.impression

TICKET = {
    "header": {"title": "Ticket", "subtitle": "", "date": ""},
    "articles": [{"name": "Bière pression", "qty": 2, "price": 500, "total": 1000}],
    "total": {"amount": 1000, "label": "CB"},
    "qrcode": "https://exemple.org/x",
    "footer": ["Merci à bientôt"],
}


@pytest.fixture
def lieu(db):
    """Le lieu de dev ; tout est annulé à la fin du test. / Dev venue, rolled back."""
    tenant = TenantClient.objects.get(schema_name="lespass")
    with tenant_context(tenant):
        yield tenant


def _creer_imprimante(type_d_imprimante, adresse_ip="192.168.1.50"):
    return Printer.objects.create(
        name="Imprimante du comptoir",
        printer_type=type_d_imprimante,
        ip_address=adresse_ip,
    )


def _creer_terminal(printer=None):
    """Un terminal appairé et son compte. / A paired terminal and its account."""
    email = f"{uuid.uuid4()}@terminals.local"
    compte = TermUser.objects.create(
        email=email, username=email, terminal_role=TibilletUser.ROLE_LABOUTIK
    )
    return Terminal.objects.create(
        name=f"Caisse {email[:8]}", term_user=compte, printer=printer
    )


def _connexion(consumer, adresse, user, lieu, cle_de_session=None, **kwargs):
    connexion = WebsocketCommunicator(consumer.as_asgi(), adresse)
    connexion.scope.update(
        {
            "user": user,
            "tenant": lieu,
            "session": SimpleNamespace(session_key=cle_de_session),
            "url_route": {"kwargs": kwargs},
        }
    )
    return connexion


def _octets_recus(travail):
    return base64.b64decode(travail["octets_en_base64"])


def test_la_tablette_de_la_vente_recoit_le_ticket_et_pas_une_autre(lieu):
    """Deux caisses partagent une Epson : le ticket passe par celle de la vente.
    / Two registers share an Epson: the ticket goes through the selling one."""
    epson = _creer_imprimante(Printer.ESCPOS_RESEAU)
    caisse_de_la_vente = _creer_terminal(epson)
    autre_caisse = _creer_terminal(epson)
    ticket = {**TICKET, "terminal_uuid": str(caisse_de_la_vente.pk)}

    async def scenario():
        vente = _connexion(
            ImpressionReseauConsumer, "/", caisse_de_la_vente.term_user, lieu
        )
        autre = _connexion(ImpressionReseauConsumer, "/", autre_caisse.term_user, lieu)
        assert (await vente.connect())[0]
        assert (await autre.connect())[0]
        resultat = await sync_to_async(imprimer)(epson, ticket)
        travail = json.loads(await vente.receive_from(timeout=5))
        rien_pour_l_autre = await autre.receive_nothing(timeout=0.5)
        await vente.disconnect()
        await autre.disconnect()
        return resultat, travail, rien_pour_l_autre

    resultat, travail, rien_pour_l_autre = async_to_sync(scenario)()

    assert resultat["ok"], resultat
    assert rien_pour_l_autre
    assert (travail["adresse_ip"], travail["port"]) == ("192.168.1.50", 9100)
    assert travail["attend_une_reponse_http"] is False
    octets = _octets_recus(travail)
    # « è » dans une table de caractères d'imprimante, jamais en UTF-8.
    # / "è" in a printer code page, never in UTF-8.
    assert "Bière".encode("cp437") in octets
    assert "Bière".encode() not in octets
    # La commande de coupe du papier. / The paper cut command.
    assert b"\x1dV" in octets


def test_la_sunmi_du_reseau_recoit_une_requete_http_complete(lieu):
    """Protocole Sunmi : en-tête exact, corps en hexadécimal. / Sunmi protocol."""
    sunmi = _creer_imprimante(Printer.SUNMI_LAN)
    caisse = _creer_terminal(sunmi)

    async def scenario():
        connexion = _connexion(ImpressionReseauConsumer, "/", caisse.term_user, lieu)
        await connexion.connect()
        await sync_to_async(imprimer)(
            sunmi, {**TICKET, "terminal_uuid": str(caisse.pk)}
        )
        travail = json.loads(await connexion.receive_from(timeout=5))
        await connexion.disconnect()
        return travail

    travail = async_to_sync(scenario)()

    assert travail["port"] == 80
    assert travail["attend_une_reponse_http"] is True
    entete, corps = _octets_recus(travail).split(b"\r\n\r\n", 1)
    assert entete.startswith(b"POST /cgi-bin/print.cgi HTTP/1.1\r\n")
    assert f"Content-Length: {len(corps)}".encode() in entete
    assert "Bière".encode() in bytes.fromhex(corps.decode())


def test_un_humain_ou_un_anonyme_ne_recoit_aucun_ticket(lieu):
    """Le canal est réservé aux terminaux du lieu. / Terminals of the venue only."""
    humain = TibilletUser.objects.create(
        email=f"{uuid.uuid4()}@example.org", username=str(uuid.uuid4())
    )
    for compte in (humain, AnonymousUser()):
        connexion = _connexion(ImpressionReseauConsumer, "/", compte, lieu)
        acceptee, _code = async_to_sync(connexion.connect)()
        assert acceptee is False


def test_sans_tablette_l_impression_echoue_au_lieu_de_se_perdre(lieu):
    """Une vente faite dans un navigateur n'a pas de tablette. / No tablet, no print."""
    resultat = imprimer(_creer_imprimante(Printer.ESCPOS_RESEAU), dict(TICKET))
    assert resultat["ok"] is False


def test_le_ticket_de_test_passe_par_une_caisse_du_lieu(lieu):
    """Une imprimante de cuisine n'est liée à aucune caisse : le test part quand même.
    Une caisse qui utilise l'imprimante est choisie en priorité.
    / A kitchen printer has no register: the test still goes out."""
    Terminal.objects.update(archived=True)
    epson = _creer_imprimante(Printer.ESCPOS_RESEAU)
    assert imprimer_ticket_de_test(epson)["ok"] is False

    autre_caisse = _creer_terminal()
    resultat = imprimer_ticket_de_test(epson)
    assert (resultat["ok"], resultat["confie_a"]) == (True, autre_caisse.name)

    caisse_de_l_epson = _creer_terminal(epson)
    Terminal.objects.filter(pk=autre_caisse.pk).update(name="AAA en premier")
    assert imprimer_ticket_de_test(epson)["confie_a"] == caisse_de_l_epson.name


@pytest.mark.parametrize("nom_de_la_table", ["", "Table 4"])
def test_un_echec_de_la_tablette_alerte_sa_caisse_seulement(lieu, nom_de_la_table):
    """Ticket client ou commande : la caisse qui l'a demande, jamais sa voisine.
    / Receipt or order: the asking register, never its neighbour."""
    caisse = _creer_terminal()
    voisine = _creer_terminal()
    pv = str(uuid.uuid4())

    async def scenario():
        ecran = _connexion(
            LaboutikConsumer, "/", caisse.term_user, lieu, "session-a", pv_uuid=pv
        )
        ecran_voisin = _connexion(
            LaboutikConsumer, "/", voisine.term_user, lieu, "session-b", pv_uuid=pv
        )
        canal = _connexion(
            ImpressionReseauConsumer, "/", caisse.term_user, lieu, "session-a"
        )
        for connexion in (ecran, ecran_voisin, canal):
            await connexion.connect()
        await canal.send_to(
            text_data=json.dumps(
                {
                    "type": "echec_d_impression",
                    "nom_de_l_imprimante": "Comptoir",
                    "nom_de_la_table": nom_de_la_table,
                    "erreur": "CONNEXION : timeout",
                }
            )
        )
        alerte = await ecran.receive_from(timeout=5)
        voisin_tranquille = await ecran_voisin.receive_nothing(timeout=0.5)
        for connexion in (ecran, ecran_voisin, canal):
            await connexion.disconnect()
        return alerte, voisin_tranquille

    alerte, voisin_tranquille = async_to_sync(scenario)()

    assert "Comptoir" in alerte
    assert nom_de_la_table in alerte
    assert voisin_tranquille is True


def test_un_ticket_client_rate_alerte_sa_caisse(lieu):
    """Après le dernier essai, l'alerte vise l'ecran demandeur.
    / After the last attempt, the alert targets the requesting screen."""
    imprimante = _creer_imprimante(Printer.SUNMI_CLOUD)
    ticket = {**TICKET, "ecran": "ecran-de-la-caisse"}

    with (
        mock.patch("laboutik.printing.imprimer", return_value={"ok": False}),
        mock.patch("laboutik.printing.alertes.broadcast_html") as diffusion,
        mock.patch.object(
            imprimer_async,
            "retry",
            side_effect=imprimer_async.MaxRetriesExceededError(),
        ),
    ):
        imprimer_async.run(str(imprimante.pk), ticket, lieu.schema_name)

    groupe = diffusion.call_args.kwargs["group_name"]
    assert groupe == f"laboutik-ecran-{lieu.schema_name}-ecran-de-la-caisse"


def test_les_numeros_de_commande_se_suivent_et_repartent_a_un(lieu):
    """Deux envois : n et n+1. Un nouveau jour de service : 1.
    / Two sends: n and n+1. New service day: 1."""
    premier = enregistrer_l_envoi_en_preparation(uuid.uuid4(), None)
    second = enregistrer_l_envoi_en_preparation(uuid.uuid4(), None)
    assert second.numero_du_jour == premier.numero_du_jour + 1

    EnvoiEnPreparation.objects.filter(jour_de_service=premier.jour_de_service).delete()
    nouveau_jour = enregistrer_l_envoi_en_preparation(uuid.uuid4(), None)
    assert nouveau_jour.numero_du_jour == 1


def test_seul_un_terminal_ouvre_le_canal_du_reseau_local(lieu):
    """Un terminal sans imprimante l'ouvre aussi : il peut envoyer des commandes.
    / A terminal without a printer opens it too: it may send orders."""
    Printer.objects.all().update(active=False)
    caisse = _creer_terminal()
    assert (
        _construire_state(user=caisse.term_user)["imprime_sur_le_reseau_local"] is False
    )
    _creer_imprimante(Printer.ESCPOS_RESEAU)
    compte = TermUser.objects.get(pk=caisse.term_user.pk)
    assert _construire_state(user=compte)["imprime_sur_le_reseau_local"] is True
    assert (
        _construire_state(user=AnonymousUser())["imprime_sur_le_reseau_local"] is False
    )
