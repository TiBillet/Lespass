"""
E2E : un appareil qui ne sait pas imprimer sur le reseau local previent la caisse.
/ E2E: a device that cannot print on the local network alerts its POS screen.

LOCALISATION : tests/e2e/test_impression_alerte_sans_plugin.py

FLUX TESTE :
serveur (laboutik/printing/reseau_local.py) -> ws/impression-reseau/ ->
laboutik/static/js/impressionReseauLocal.js (pas de plugin Android ici) -> le serveur
recoit l'echec -> alerte « Ticket non imprime » sur cet ecran.

LANCEMENT :
    docker exec lespass_django poetry run pytest tests/e2e/test_impression_alerte_sans_plugin.py -v
"""

import json
import uuid

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import ouvrir_la_caisse_comme_caissier_de_demo

pytestmark = [pytest.mark.caisse]


@pytest.fixture
def raspberry_pi_et_imprimante_reseau(django_shell, ensure_pos_data):
    """Un terminal appaire et une imprimante du reseau local, supprimes a la fin.
    / A paired terminal and a local network printer, removed afterwards."""
    suffixe = uuid.uuid4().hex[:8]
    sortie = django_shell(
        "import json\n"
        "from AuthBillet.models import TermUser, TibilletUser\n"
        "from laboutik.models import Printer, Terminal\n"
        f"email = 'pi-{suffixe}@terminals.local'\n"
        "compte = TermUser.objects.create(email=email, username=email,\n"
        "    terminal_role=TibilletUser.ROLE_LABOUTIK, is_active=True)\n"
        f"imprimante = Printer.objects.create(name='Epson E2E {suffixe}',\n"
        "    printer_type=Printer.ESCPOS_RESEAU, ip_address='192.0.2.10')\n"
        f"terminal = Terminal.objects.create(name='Pi E2E {suffixe}', term_user=compte,\n"
        "    terminal_role=TibilletUser.ROLE_LABOUTIK, printer=imprimante)\n"
        "print('PI_JSON=' + json.dumps({'email': email, 'terminal': str(terminal.pk),\n"
        "    'imprimante': str(imprimante.pk), 'nom': imprimante.name}))"
    )
    ligne = [texte for texte in sortie.splitlines() if texte.startswith("PI_JSON=")][0]
    donnees = json.loads(ligne[len("PI_JSON=") :])
    yield donnees
    django_shell(
        "from AuthBillet.models import TermUser\n"
        "from laboutik.models import Printer, Terminal\n"
        f"Terminal.objects.filter(pk='{donnees['terminal']}').delete()\n"
        f"Printer.objects.filter(pk='{donnees['imprimante']}').delete()\n"
        f"TermUser.objects.filter(email='{donnees['email']}').delete()\n"
    )


def test_un_raspberry_pi_signale_le_ticket_qu_il_ne_peut_pas_imprimer(
    page, login_as, django_shell, raspberry_pi_et_imprimante_reseau
):
    """Sans plugin Android, le ticket n'est pas perdu en silence : l'alerte s'affiche.
    / Without the Android plugin, the ticket is not silently lost: the alert shows."""
    donnees = raspberry_pi_et_imprimante_reseau
    page.set_viewport_size({"width": 1280, "height": 800})
    login_as(page, donnees["email"])

    with page.expect_websocket(
        lambda socket: "/ws/impression-reseau/" in socket.url, timeout=20_000
    ):
        ouvrir_la_caisse_comme_caissier_de_demo(page)
    # Le serveur rejoint le group apres la poignee de main.
    # / The server joins the group after the handshake.
    page.wait_for_timeout(1_500)

    # Un thread : Playwright occupe deja la boucle asyncio du thread de pytest.
    # / A thread: Playwright already owns pytest's asyncio loop.
    django_shell(
        "import threading\n"
        "from django.db import connection\n"
        "from laboutik.models import Printer\n"
        "from laboutik.printing import imprimer\n"
        "lieu = connection.tenant\n"
        "resultats = []\n"
        "def envoyer_le_ticket():\n"
        "    from django_tenants.utils import tenant_context\n"
        "    with tenant_context(lieu):\n"
        f"        imprimante = Printer.objects.get(pk='{donnees['imprimante']}')\n"
        "        resultats.append(imprimer(imprimante, {'header': {'title': 'TEST'},\n"
        f"            'articles': [], 'total': {{}}, 'terminal_uuid': '{donnees['terminal']}'}}))\n"
        "    connection.close()\n"
        "fil = threading.Thread(target=envoyer_le_ticket)\n"
        "fil.start()\n"
        "fil.join()\n"
        "assert resultats == [{'ok': True}], resultats\n"
    )

    message = page.locator('[data-testid="resto-alerte-impression-message"]')
    expect(message).to_be_visible(timeout=10_000)
    expect(message).to_contain_text(donnees["nom"])
