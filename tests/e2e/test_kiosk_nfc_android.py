"""
E2E : la borne lit une carte avec le plugin NFC de l'application Android.
/ E2E: the kiosk reads a card with the Android app's NFC plugin.

LOCALISATION : tests/e2e/test_kiosk_nfc_android.py

L'application Android n'existe pas ici. Un faux cordova.js donne le meme objet
`nfcPlugin` que le vrai (laboutik_client_android_v2, cordova-plugin-nfc-reader) :
un appel a startListening() rend UNE carte, stopListening() fait echouer l'appel
en attente, et « deviceready » est rejoue s'il est deja passe.
/ A fake cordova.js mimics the real plugin: one card per startListening() call.

LANCEMENT :
    docker exec lespass_django poetry run pytest tests/e2e/test_kiosk_nfc_android.py -v
"""

import json
import uuid
from urllib.parse import parse_qs

import pytest

pytestmark = [pytest.mark.caisse]

FAUX_CORDOVA = """
(() => {
  let lectureEnAttente = null
  let lAppareilEstPret = false
  const aPrevenir = []
  const ecouterNormalement = document.addEventListener.bind(document)
  document.addEventListener = (nom, fonction, options) => {
    if (nom !== 'deviceready') { return ecouterNormalement(nom, fonction, options) }
    if (lAppareilEstPret) { fonction() } else { aPrevenir.push(fonction) }
  }
  setTimeout(() => {
    window.nfcPlugin = {
      startListening: () => new Promise((reussite, echec) => {
        lectureEnAttente = { reussite, echec }
      }),
      stopListening: () => {
        if (lectureEnAttente) { lectureEnAttente.echec('Listening stopped by user') }
        lectureEnAttente = null
        return Promise.resolve('stop listening nfc !')
      },
    }
    lAppareilEstPret = true
    aPrevenir.forEach((fonction) => fonction())
  }, 300)
  window.laBorneEcoute = () => lectureEnAttente !== null
  window.poserUneCarte = (tagId) => {
    const lecture = lectureEnAttente
    lectureEnAttente = null
    lecture.reussite({ tagId })
  }
})()
"""


@pytest.fixture
def borne_avec_son_tpe(django_shell):
    """Une borne appairee avec un TPE fictif, supprimes a la fin. Sans TPE, l'accueil
    de la borne affiche une erreur et n'attend pas de carte.
    / A paired kiosk with a fake card reader, removed afterwards."""
    suffixe = uuid.uuid4().hex[:8]
    sortie = django_shell(
        "import json\n"
        "from AuthBillet.models import TermUser, TibilletUser\n"
        "from laboutik.models import TPEBancaire, Terminal\n"
        f"email = 'borne-{suffixe}@terminals.local'\n"
        "compte = TermUser.objects.create(email=email, username=email,\n"
        "    terminal_role=TibilletUser.ROLE_KIOSQUE, is_active=True)\n"
        f"borne = Terminal.objects.create(name='Borne E2E {suffixe}', term_user=compte,\n"
        "    terminal_role=TibilletUser.ROLE_KIOSQUE)\n"
        f"tpe = TPEBancaire.objects.create(name='TPE E2E {suffixe}', terminal=borne,\n"
        f"    stripe_id='tmr_e2e_{suffixe}', registration_code='simulated-wpe')\n"
        "print('BORNE_JSON=' + json.dumps({'email': email, 'borne': str(borne.pk),\n"
        "    'tpe': str(tpe.pk)}))"
    )
    ligne = [texte for texte in sortie.splitlines() if texte.startswith("BORNE_JSON=")][
        0
    ]
    donnees = json.loads(ligne[len("BORNE_JSON=") :])
    yield donnees
    django_shell(
        "from AuthBillet.models import TermUser\n"
        "from laboutik.models import TPEBancaire, Terminal\n"
        f"TPEBancaire.objects.filter(pk='{donnees['tpe']}').delete()\n"
        f"Terminal.objects.filter(pk='{donnees['borne']}').delete()\n"
        f"TermUser.objects.filter(email='{donnees['email']}').delete()\n"
    )


def test_la_borne_android_lit_une_carte_apres_une_carte_refusee(
    page, login_as, borne_avec_son_tpe
):
    """Une carte au numero trop long est ignoree. La carte suivante est envoyee, une fois.
    / A card with a too long number is ignored. The next one is sent, once."""
    tags_envoyes = []

    def noter_le_tag_envoye(route):
        # Le serveur n'est pas appele : seul le tag envoye par la borne compte ici.
        # / The server is not called: only the tag sent by the kiosk matters.
        if route.request.method != "POST":
            route.continue_()
            return
        tags_envoyes.append(parse_qs(route.request.post_data)["tag_id"][0])
        route.fulfill(status=204)

    page.route(
        "http://localhost/cordova.js",
        lambda route: route.fulfill(
            content_type="application/javascript", body=FAUX_CORDOVA
        ),
    )
    page.route("**/kiosk/**", noter_le_tag_envoye)
    login_as(page, borne_avec_son_tpe["email"])
    page.goto("/kiosk/?type_app=cordova")

    page.wait_for_function("() => window.laBorneEcoute()", timeout=10_000)
    page.evaluate("() => window.poserUneCarte('04A1B2C3D4E5F6')")
    page.wait_for_function("() => window.laBorneEcoute()", timeout=5_000)
    assert tags_envoyes == []

    page.evaluate("() => window.poserUneCarte('a49e8e2a')")
    page.wait_for_timeout(1_000)
    assert tags_envoyes == ["A49E8E2A"]
    assert page.evaluate("() => window.laBorneEcoute()") is False
