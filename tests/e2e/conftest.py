"""
Fixtures Playwright pour les tests end-to-end.
/ Playwright fixtures for end-to-end tests.

Prérequis : le serveur Django doit tourner (via Traefik).
/ Prerequisite: Django server must be running (via Traefik).
"""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import traceback

import pytest
import requests as http_requests
from playwright.sync_api import sync_playwright

from tests.outils_moteur_de_monnaie import verifier_les_moteurs_de_depart


# --- Configuration URL de base / Base URL configuration ---

SUB = os.environ.get("SUB", "lespass")
DOMAIN = os.environ.get("DOMAIN", "tibillet.localhost")
BASE_URL = f"https://{SUB}.{DOMAIN}"

# Chromium résout *.localhost → 127.0.0.1 (RFC 6761), ignorant /etc/hosts.
# On force la résolution vers la gateway Docker (Traefik).
# / Chromium resolves *.localhost → 127.0.0.1 (RFC 6761), ignoring /etc/hosts.
# We force resolution to the Docker gateway (Traefik).
DOCKER_GATEWAY = os.environ.get("DOCKER_GATEWAY", "172.17.0.1")
# La regle `MAP *.domaine` ne couvre que les SOUS-domaines : il faut aussi
# mapper le domaine nu (apex), utilise par les pages ROOT comme /explorer/.
# / The `MAP *.domain` rule only covers SUBdomains: the bare (apex) domain
# must be mapped too — ROOT pages like /explorer/ live there.
CHROMIUM_HOST_RULES = f"MAP *.{DOMAIN} {DOCKER_GATEWAY}, MAP {DOMAIN} {DOCKER_GATEWAY}"

# Détection : on est dans le container si 'docker' n'est pas disponible.
# / Detection: we're inside the container if 'docker' is not available.
INSIDE_CONTAINER = shutil.which("docker") is None

# URL pour les appels HTTP requests (contourne la résolution DNS localhost).
# Depuis le container, on passe par le Docker gateway (Traefik) avec Host header.
# Depuis le host, on utilise l'URL standard.
# / URL for HTTP requests (bypasses localhost DNS resolution).
# From container, go through Docker gateway (Traefik) with Host header.
# From host, use standard URL.
API_BASE_URL = f"https://{DOCKER_GATEWAY}" if INSIDE_CONTAINER else BASE_URL
API_HOST_HEADER = f"{SUB}.{DOMAIN}" if INSIDE_CONTAINER else None


# --- Mode supervision humaine (make e2e-visible) ---
#
# `make e2e-visible` lance, sur l'HOTE, un serveur de navigateur Playwright
# (`playwright run-server`) et donne son adresse par E2E_NAVIGATEUR_DISTANT. Les tests
# tournent toujours dans le conteneur, mais pilotent une fenetre Chromium VISIBLE sur
# l'ecran de l'hote, ralentie de E2E_LENTEUR millisecondes par action. E2E_JOURNAL=1
# ecrit un journal lisible : debut et fin de chaque test, pages, envois, erreurs.
# Sans ces variables (make e2e), rien ne change : Chromium headless dans le conteneur.
# / `make e2e-visible` starts a Playwright browser server on the HOST. Tests still run in
# the container but drive a VISIBLE, slowed-down Chromium window, with a readable log.
NAVIGATEUR_DISTANT = os.environ.get("E2E_NAVIGATEUR_DISTANT", "")
LENTEUR_EN_MS = int(os.environ.get("E2E_LENTEUR") or 0)
JOURNAL_ACTIF = os.environ.get("E2E_JOURNAL") == "1"


# --- Fixtures Playwright / Playwright fixtures ---


@pytest.fixture(scope="session")
def playwright_instance():
    """Démarre Playwright une seule fois par session de tests.
    / Start Playwright once per test session.
    """
    with sync_playwright() as pw:
        yield pw


@pytest.fixture(scope="session")
def browser(playwright_instance):
    """Lance Chromium une seule fois par session : headless dans le conteneur, ou
    visible sur l'hote en mode supervision (make e2e-visible).
    / Launch Chromium once per session: headless in the container, or visible on the
    host in supervision mode.
    """
    if NAVIGATEUR_DISTANT:
        # Le navigateur tourne sur l'hote, qui resout lui-meme *.tibillet.localhost :
        # pas de --host-resolver-rules. Les options de lancement passent par l'en-tete
        # que lit `playwright run-server`.
        # / The browser runs on the host, which resolves *.tibillet.localhost itself.
        browser = playwright_instance.chromium.connect(
            NAVIGATEUR_DISTANT,
            slow_mo=LENTEUR_EN_MS,
            headers={"x-playwright-launch-options": json.dumps({"headless": False})},
        )
    else:
        browser = playwright_instance.chromium.launch(
            headless=True,
            args=[f"--host-resolver-rules={CHROMIUM_HOST_RULES}"],
        )
    yield browser
    browser.close()


@pytest.fixture(scope="function")
def page(browser, request):
    """Crée un nouvel onglet (context + page) pour chaque test.
    ignore_https_errors=True car les certificats Traefik sont auto-signés en dev.
    / Create a new tab (context + page) for each test.
    ignore_https_errors=True because Traefik certs are self-signed in dev.

    SUR ECHEC : capture l'ecran et le HTML de la page dans `tests/e2e/artefacts/`.
    Sans ca, un echec E2E ne laisse AUCUNE trace : un `TimeoutError` sur un locator dit
    seulement « je n'ai pas trouve », jamais ce que la page affichait. Un echec qui ne se
    reproduit pas devient alors indiagnosticable, et on en est reduit aux hypotheses.
    / ON FAILURE: dump a screenshot and the page HTML. Without this an E2E failure leaves NO
      trace — a locator TimeoutError only says "not found", never what the page showed.
    """
    context = browser.new_context(
        base_url=BASE_URL,
        ignore_https_errors=True,
    )
    page = context.new_page()
    if JOURNAL_ACTIF:
        _brancher_le_journal(page)

    yield page

    # `rep_call` est pose par le hook `pytest_runtest_makereport` plus bas.
    # On le lit defensivement : si le test a echoue AVANT sa phase d'appel (erreur de
    # fixture), l'attribut n'existe pas.
    # / rep_call is set by the pytest_runtest_makereport hook below. Read it defensively.
    rapport_du_test = getattr(request.node, "rep_call", None)
    if rapport_du_test is not None and rapport_du_test.failed:
        _capturer_la_page_en_echec(page, request.node.nodeid)

    page.close()
    context.close()


# Dossier des artefacts d'echec. Volontairement dans l'arborescence des tests pour qu'on le
# trouve sans le chercher. / Failure artifacts directory, kept next to the tests.
DOSSIER_ARTEFACTS = os.path.join(os.path.dirname(__file__), "artefacts")


# --- Journal de supervision (make e2e-visible) / Supervision log ---

FICHIER_DU_JOURNAL = os.path.join(DOSSIER_ARTEFACTS, "supervision.log")


def _vider_le_journal():
    """Repart d'un journal vide a chaque session. / Start each session with an empty log."""
    os.makedirs(DOSSIER_ARTEFACTS, exist_ok=True)
    with open(FICHIER_DU_JOURNAL, "w", encoding="utf-8"):
        pass


def _journaliser(ligne, saut_de_ligne_a_l_ecran=False):
    """Ecrit une ligne a l'ecran et dans tests/e2e/artefacts/supervision.log.
    `saut_de_ligne_a_l_ecran` : pytest -v vient d'ecrire « PASSED » sans aller a la ligne.
    / Writes a line to the screen and to the supervision log."""
    if saut_de_ligne_a_l_ecran:
        print(flush=True)
    print(ligne, flush=True)
    with open(FICHIER_DU_JOURNAL, "a", encoding="utf-8") as journal:
        journal.write(ligne + "\n")


def _chemin_lisible(adresse):
    """L'adresse sans le domaine, pour un journal lisible. / URL without the domain."""
    from urllib.parse import urlsplit

    morceaux = urlsplit(adresse)
    chemin = morceaux.path + (f"?{morceaux.query}" if morceaux.query else "")
    return chemin[:120]


def _brancher_le_journal(page):
    """
    Journalise ce qui aide un humain a suivre : les pages visitees, les envois (POST,
    requetes HTMX), les reponses en erreur et les erreurs JavaScript. Les chargements de
    fichiers statiques et les GET reussis sont tus : le journal resterait illisible.
    / Logs what helps a human follow along: pages, submissions (POST, HTMX), error
    responses and JavaScript errors. Static files and successful GETs are left out.
    """

    def page_visitee(cadre):
        if cadre == page.main_frame:
            _journaliser(f"  → page     {_chemin_lisible(cadre.url)}")

    def requete_envoyee(requete):
        est_htmx = requete.headers.get("hx-request") == "true"
        if requete.method != "GET" or est_htmx:
            etiquette = " (htmx)" if est_htmx else ""
            _journaliser(f"  → {requete.method:<8} {_chemin_lisible(requete.url)}{etiquette}")

    def reponse_recue(reponse):
        if reponse.status >= 400:
            _journaliser(f"  ✗ {reponse.status}      {_chemin_lisible(reponse.url)}")

    def message_de_console(message):
        if message.type == "error":
            _journaliser(f"  ⚠ console  {message.text[:200]}")

    def erreur_javascript(erreur):
        _journaliser(f"  ⚠ erreur JS  {str(erreur)[:200]}")

    page.on("framenavigated", page_visitee)
    page.on("request", requete_envoyee)
    page.on("response", reponse_recue)
    page.on("console", message_de_console)
    page.on("pageerror", erreur_javascript)


def pytest_sessionstart(session):
    """Repart d'un journal vide, AVANT l'annonce du premier test.
    / Starts from an empty log, BEFORE the first test is announced."""
    if JOURNAL_ACTIF:
        _vider_le_journal()


def pytest_runtest_logstart(nodeid, location):
    """Annonce chaque test dans le journal. / Announces each test in the log."""
    if JOURNAL_ACTIF:
        _journaliser("")
        _journaliser(f"▶ {nodeid}")


def pytest_runtest_logreport(report):
    """Donne l'issue de chaque test dans le journal. / Gives each test's outcome."""
    if not JOURNAL_ACTIF:
        return
    # Le resultat qui compte est celui de l'appel ; un echec en preparation OU en
    # nettoyage (fixture qui verifie apres coup) est aussi dit : pytest le compte en ERROR.
    # / The call outcome matters; a setup or teardown failure is reported too.
    if report.when == "call" or (report.when in ("setup", "teardown") and report.failed):
        if report.passed:
            _journaliser(f"✔ PASSED ({report.duration:.0f} s)", saut_de_ligne_a_l_ecran=True)
        elif report.skipped:
            _journaliser("… SKIPPED", saut_de_ligne_a_l_ecran=True)
        else:
            _journaliser(
                f"✗ FAILED pendant « {report.when} » ({report.duration:.0f} s)",
                saut_de_ligne_a_l_ecran=True,
            )


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    """Chaque test E2E appartient a au moins une famille (marqueur declare dans pytest.ini
    avec la description « famille E2E — … »). Sinon la collecte s'arrete en erreur :
    un test sans famille ne sortirait jamais avec `make e2e-visible <famille>`.
    tryfirst : on voit tous les tests, avant que `-m` n'en retire.
    / Every E2E test belongs to at least one family; otherwise collection stops.
      tryfirst: we see every test before `-m` deselects some.
    """
    familles = set()
    for ligne in config.getini("markers"):
        nom, _separateur, description = ligne.partition(":")
        if description.strip().startswith("famille E2E"):
            familles.add(nom.strip())

    tests_sans_famille = []
    for item in items:
        if "tests/e2e/" not in str(item.path):
            continue
        noms_des_marqueurs = {marqueur.name for marqueur in item.iter_markers()}
        if not noms_des_marqueurs & familles:
            tests_sans_famille.append(item.nodeid)

    if tests_sans_famille:
        raise pytest.UsageError(
            "Tests E2E sans famille (poser pytestmark = [pytest.mark.<famille>], "
            f"familles dans pytest.ini : {', '.join(sorted(familles))}) :\n  "
            + "\n  ".join(tests_sans_famille)
        )


def _nom_de_fichier_sur(nodeid):
    """Transforme un nodeid pytest en nom de fichier utilisable.
    / Turns a pytest nodeid into a usable file name."""
    caracteres_surs = []
    for caractere in nodeid:
        if caractere.isalnum() or caractere in "-_":
            caracteres_surs.append(caractere)
        else:
            caracteres_surs.append("_")
    # Les nodeid sont longs (chemin + classe + methode) : on garde la fin, la plus parlante.
    # / Node ids are long; keep the tail, which is the telling part.
    return "".join(caracteres_surs)[-120:]


def _capturer_la_page_en_echec(page, nodeid):
    """Ecrit une capture d'ecran et le HTML de la page dans `tests/e2e/artefacts/`.
    / Writes a screenshot and the page HTML into tests/e2e/artefacts/.

    Ne leve jamais : un probleme de capture ne doit pas masquer l'echec du test, qui est
    l'information importante.
    / Never raises: a capture problem must not mask the test failure itself.
    """
    try:
        os.makedirs(DOSSIER_ARTEFACTS, exist_ok=True)
        base = os.path.join(DOSSIER_ARTEFACTS, _nom_de_fichier_sur(nodeid))
        page.screenshot(path=f"{base}.png", full_page=True)
        with open(f"{base}.html", "w", encoding="utf-8") as fichier_html:
            fichier_html.write(page.content())
        print(f"\n[E2E] Echec capture : {base}.png et {base}.html")
    except Exception as erreur_de_capture:
        print(f"\n[E2E] Capture impossible ({erreur_de_capture})")


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    """Expose le rapport de chaque phase sur l'item, pour que les fixtures sachent si le
    test a echoue au moment de leur teardown.
    / Exposes each phase report on the item so fixtures know, at teardown, whether the test
      failed. This is the documented pytest recipe for failure artifacts.
    """
    outcome = yield
    rapport = outcome.get_result()
    setattr(item, f"rep_{rapport.when}", rapport)


# --- Fixtures d'authentification / Authentication fixtures ---


@pytest.fixture(scope="session")
def admin_email():
    """Email admin depuis la variable d'environnement ADMIN_EMAIL.
    / Admin email from ADMIN_EMAIL environment variable.
    """
    email = os.environ.get("ADMIN_EMAIL")
    if not email:
        pytest.fail("ADMIN_EMAIL environment variable is not set")
    return email


@pytest.fixture(scope="session")
def e2e_test_token():
    """Token partage avec l'endpoint /api/user/__test_only__/force_login/.
    Lu depuis la variable d'environnement E2E_TEST_TOKEN (voir .env).
    / Shared token with the /api/user/__test_only__/force_login/ endpoint.
    Read from the E2E_TEST_TOKEN environment variable (see .env).
    """
    token = os.environ.get("E2E_TEST_TOKEN")
    if not token:
        pytest.fail(
            "E2E_TEST_TOKEN n'est pas defini dans l'environnement. "
            "Voir la section 'test Playwright' du fichier .env."
        )
    return token


@pytest.fixture(scope="session")
def login_as(e2e_test_token):
    """Factory fixture : retourne une callable (page, email) -> void.

    Injecte un cookie de session authentifie via l'endpoint de test dedie
    (`/api/user/__test_only__/force_login/`). Contourne entierement le flow UI
    (pas de click sur navbar, pas de formulaire, pas de lien TEST MODE).

    Gain : ~100ms au lieu de ~5s, et 6 points de rupture en moins.

    / Factory fixture: returns a callable (page, email) -> void.

    Injects an authenticated session cookie via the dedicated test endpoint.
    Completely bypasses the UI flow (no navbar click, no form, no TEST MODE link).

    Gain: ~100ms instead of ~5s, and 6 fewer failure points.

    DEPENDANCES / DEPENDENCIES :
    - AuthBillet/views_test_only.py (endpoint force_login_for_e2e)
    - .env (E2E_TEST_TOKEN)
    - settings.DEBUG=True (l'endpoint n'est monte que dans ce cas)
    """

    def _login_as(page, email):
        # Etape 1 : appel HTTP vers l'endpoint de force_login.
        # Depuis le container : on passe par le Docker gateway + header Host
        # (Chromium et localhost ne s'entendent pas — cf. conftest haut de fichier).
        # Depuis l'hote : URL standard.
        # / Step 1: HTTP call to the force_login endpoint.
        # From container: via Docker gateway + Host header (Chromium vs localhost).
        # From host: standard URL.
        headers = {"X-Test-Token": e2e_test_token}
        if API_HOST_HEADER:
            headers["Host"] = API_HOST_HEADER

        force_login_url = f"{API_BASE_URL}/api/user/__test_only__/force_login/"
        response = http_requests.post(
            force_login_url,
            headers=headers,
            data={"email": email},
            verify=False,
            timeout=10,
        )
        if not response.ok:
            pytest.fail(
                f"force_login HTTP {response.status_code} pour {email} : "
                f"{response.text[:300]}"
            )

        try:
            payload = response.json()
        except ValueError:
            pytest.fail(f"force_login a renvoye un body non-JSON : {response.text[:300]}")

        session_key = payload.get("sessionid")
        cookie_name = payload.get("session_cookie_name") or "sessionid"
        if not session_key:
            pytest.fail(f"force_login sans session_key : {payload}")

        # Etape 2 : injecte le cookie dans le contexte Playwright.
        # Le domaine doit matcher le subdomain complet du tenant — les cookies
        # de session Django sont per-subdomain.
        # / Step 2: inject cookie in Playwright context.
        # Domain must match the full tenant subdomain — Django session cookies
        # are per-subdomain.
        page.context.add_cookies([{
            "name": cookie_name,
            "value": session_key,
            "domain": f"{SUB}.{DOMAIN}",
            "path": "/",
            "httpOnly": True,
            "secure": False,  # defaults Django : SESSION_COOKIE_SECURE=False
            "sameSite": "Lax",
        }])

    return _login_as


@pytest.fixture(scope="session")
def login_as_admin(login_as, admin_email):
    """Factory fixture : retourne une callable (page) → void.
    Connecte en tant qu'admin.
    / Factory fixture: returns a callable (page) → void.
    Logs in as admin.
    """

    def _login_as_admin(page):
        login_as(page, admin_email)

    return _login_as_admin


@pytest.fixture(scope="session")
def login_as_admin_on_subdomain(e2e_test_token, admin_email):
    """Factory fixture pour les tests cross-tenant : callable (page, subdomain) → void.

    Connecte l'admin sur un tenant precis (identifie par son subdomain, ex:
    "festival") en appelant l'endpoint force_login avec le bon header Host,
    puis en injectant le cookie sur le domaine correspondant.

    Contrairement a `login_as_admin` qui cible toujours le tenant `SUB` (lespass),
    cette fixture permet un login sur n'importe quel tenant existant —
    indispensable pour les tests cross-tenant (ex: federation d'assets).

    / Factory fixture for cross-tenant tests: callable (page, subdomain) → void.
    Unlike `login_as_admin` (always targets `SUB` tenant), this logs the admin
    on any existing tenant — essential for cross-tenant tests (asset federation).

    Usage :
        login_as_admin_on_subdomain(page, "festival")
        page.goto(f"https://festival.{DOMAIN}/admin/fedow_core/asset/")
    """

    def _login_on_subdomain(page, subdomain):
        host_header = f"{subdomain}.{DOMAIN}"

        # Construction URL selon le contexte (container vs hote).
        # Depuis le container, on passe par le Docker gateway + Host header.
        # Depuis l'hote, on utilise l'URL complete du tenant.
        # / URL construction depends on context (container vs host).
        # From container: Docker gateway + Host header. From host: full tenant URL.
        if INSIDE_CONTAINER:
            force_login_url = (
                f"https://{DOCKER_GATEWAY}/api/user/__test_only__/force_login/"
            )
            headers = {
                "X-Test-Token": e2e_test_token,
                "Host": host_header,
            }
        else:
            force_login_url = (
                f"https://{host_header}/api/user/__test_only__/force_login/"
            )
            headers = {"X-Test-Token": e2e_test_token}

        response = http_requests.post(
            force_login_url,
            headers=headers,
            data={"email": admin_email},
            verify=False,
            timeout=10,
        )
        if not response.ok:
            pytest.fail(
                f"force_login (subdomain={subdomain}) HTTP {response.status_code} "
                f"pour {admin_email} : {response.text[:300]}"
            )

        try:
            payload = response.json()
        except ValueError:
            pytest.fail(
                f"force_login (subdomain={subdomain}) body non-JSON : "
                f"{response.text[:300]}"
            )

        session_key = payload.get("sessionid")
        cookie_name = payload.get("session_cookie_name") or "sessionid"
        if not session_key:
            pytest.fail(f"force_login (subdomain={subdomain}) sans session_key : {payload}")

        # Cookie pose sur le subdomain cible (cookies session per-subdomain).
        # / Cookie set on target subdomain (session cookies are per-subdomain).
        page.context.add_cookies([{
            "name": cookie_name,
            "value": session_key,
            "domain": host_header,
            "path": "/",
            "httpOnly": True,
            "secure": False,
            "sameSite": "Lax",
        }])

    return _login_on_subdomain


# --- Fixtures E2E : donnees seedees / E2E fixtures: seeded data ---


@pytest.fixture(scope="session")
def e2e_slugs(django_db_blocker):
    """Renvoie un dict avec les slugs et UUID des fixtures E2E seedees par
    `demo_data_v2` (methode `_seed_e2e_fixtures`).

    Pourquoi cette fixture : Event.save() regenere le slug a chaque appel
    sous la forme `{name}-{datetime}-{pk.hex[:8]}`. Les 8 derniers caracteres
    dependent de l'UUID genere par la DB — donc pas previsibles. On les lit
    depuis la base au demarrage de la session de tests.

    / Returns a dict with slugs and UUIDs of E2E fixtures seeded by
    `demo_data_v2` (`_seed_e2e_fixtures` method).

    Why this fixture: Event.save() regenerates the slug as
    `{name}-{datetime}-{pk.hex[:8]}`. Last 8 chars depend on DB-generated UUID
    — not predictable. We read them from DB at test session start.

    Clefs renvoyees / Returned keys:
    - event_gratuit_slug, event_gratuit_uuid
    - event_payant_slug, event_payant_uuid, event_payant_price_uuid
    - event_gated_slug, event_gated_uuid, event_gated_price_uuid
    - adhesion_uuid, adhesion_price_uuid

    Si une fixture E2E manque (seed pas encore lance), pytest.fail immediat
    avec un message qui explique comment reseed.
    / If a fixture is missing (seed not run yet), immediate pytest.fail with
    a message explaining how to reseed.

    Acces DB : pytest-django bloque les queries par defaut en E2E. On passe
    par `django_db_blocker.unblock()` pour une lecture read-only, sans
    activer le rollback transactionnel (qui casserait les E2E contre un
    serveur reel).
    / DB access: pytest-django blocks queries by default in E2E. We use
    `django_db_blocker.unblock()` for a read-only query, without enabling
    transactional rollback (which would break E2E against a real server).
    """
    from django_tenants.utils import tenant_context
    from Customers.models import Client as TenantClient
    from BaseBillet.models import Event, Product, Price

    def _fail_missing(kind, name):
        pytest.fail(
            f"{kind} E2E '{name}' introuvable dans le tenant lespass. "
            f"Relancer le seed : docker exec lespass_django poetry run "
            f"python manage.py demo_data_v2"
        )

    # Helper : recupere un Event par nom exact ou fail explicite.
    # / Helper: fetch an Event by exact name or fail explicitly.
    def _get_event(name):
        try:
            return Event.objects.get(name=name)
        except Event.DoesNotExist:
            _fail_missing("Event", name)

    # Helper : recupere (Product, Price) par nom exact ou fail explicite.
    # / Helper: fetch (Product, Price) by exact names or fail explicitly.
    def _get_product_and_price(product_name, price_name):
        try:
            product = Product.objects.get(name=product_name)
        except Product.DoesNotExist:
            _fail_missing("Product", product_name)
        try:
            price = product.prices.get(name=price_name)
        except Price.DoesNotExist:
            _fail_missing("Price", f"{product_name} / {price_name}")
        return product, price

    with django_db_blocker.unblock():
        tenant = TenantClient.objects.get(schema_name="lespass")

        with tenant_context(tenant):
            event_gratuit = _get_event("E2E Test — Event gratuit")
            event_payant = _get_event("E2E Test — Event payant")
            event_gated = _get_event("E2E Test — Event gated")

            # Le Price FREERES est auto-cree par le signal post_save
            # (BaseBillet/models.py ligne ~1665). Son nom par defaut est
            # "Tarif gratuit" (_("Free rate") en FR).
            # / The FREERES Price is auto-created by post_save signal.
            # Default name is "Tarif gratuit" ("Free rate" in FR).
            _, price_gratuit = _get_product_and_price(
                "E2E Test — Billet gratuit", "Tarif gratuit"
            )
            _, price_payant = _get_product_and_price(
                "E2E Test — Billet payant", "Plein tarif"
            )
            _, price_gated = _get_product_and_price(
                "E2E Test — Billet gated", "Tarif adherent"
            )
            adhesion, price_adhesion = _get_product_and_price(
                "E2E Test — Adhesion", "Gratuite"
            )

            # Fixtures des E2E du panier (demo_data_v2._seed_e2e_fixtures_du_panier).
            # Si le seed n'a pas été relancé depuis leur ajout, elles manquent : on rend None
            # au lieu d'échouer ici, pour ne pas bloquer les autres E2E. Les tests du panier
            # échouent alors en le disant (tests/e2e/test_panier_flow.py, fixture_du_panier).
            # La récompense exige en plus une monnaie locale du lieu.
            # / Cart E2E fixtures: None if missing, so other E2E tests are not blocked; the
            # cart tests fail explicitly.
            from booking.models import Resource

            def _tarif_ou_none(product_name, price_name):
                return Price.objects.filter(
                    product__name=product_name, name=price_name
                ).select_related("product").first()

            price_adhesion_payante = _tarif_ou_none("E2E Test — Adhesion payante", "Annuelle")
            price_adhesion_recurrente = _tarif_ou_none("E2E Test — Adhesion recurrente", "Mensuelle")
            price_adhesion_recompense = _tarif_ou_none("E2E Test — Adhesion recompense", "Annuelle")
            salle = Resource.objects.filter(name="E2E Test — Salle").first()
            price_salle = None
            if salle is not None and salle.product_id:
                price_salle = salle.product.prices.filter(name="Horaire").first()

            return {
                "adhesion_payante_uuid": (
                    str(price_adhesion_payante.product.uuid) if price_adhesion_payante else None
                ),
                "adhesion_payante_price_uuid": (
                    str(price_adhesion_payante.uuid) if price_adhesion_payante else None
                ),
                "adhesion_recurrente_uuid": (
                    str(price_adhesion_recurrente.product.uuid) if price_adhesion_recurrente else None
                ),
                "adhesion_recurrente_price_uuid": (
                    str(price_adhesion_recurrente.uuid) if price_adhesion_recurrente else None
                ),
                "adhesion_recompense_uuid": (
                    str(price_adhesion_recompense.product.uuid) if price_adhesion_recompense else None
                ),
                "adhesion_recompense_price_uuid": (
                    str(price_adhesion_recompense.uuid) if price_adhesion_recompense else None
                ),
                "salle_resource_pk": str(salle.pk) if price_salle else None,
                "salle_price_uuid": str(price_salle.uuid) if price_salle else None,
                "event_gratuit_slug": event_gratuit.slug,
                "event_gratuit_uuid": str(event_gratuit.uuid),
                "event_gratuit_price_uuid": str(price_gratuit.uuid),
                "event_payant_slug": event_payant.slug,
                "event_payant_uuid": str(event_payant.uuid),
                "event_payant_price_uuid": str(price_payant.uuid),
                "event_gated_slug": event_gated.slug,
                "event_gated_uuid": str(event_gated.uuid),
                "event_gated_price_uuid": str(price_gated.uuid),
                "adhesion_uuid": str(adhesion.uuid),
                "adhesion_price_uuid": str(price_adhesion.uuid),
            }


# --- Fixtures API et shell / API and shell fixtures ---


def _run_command(cmd_docker, cmd_local, timeout=30):
    """Exécute cmd_docker (hôte) ou cmd_local (container) selon le contexte.
    / Run cmd_docker (host) or cmd_local (container) depending on context.
    """
    cmd = cmd_local if INSIDE_CONTAINER else cmd_docker
    env = {**os.environ, "TEST": "1", "PYTHONPATH": "/DjangoFiles"} if INSIDE_CONTAINER else None
    cwd = "/DjangoFiles" if INSIDE_CONTAINER else None
    return subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout,
        env=env, cwd=cwd,
    )


@pytest.fixture(scope="session")
def api_key():
    """Récupère la clé API : celle que scripts/lancer_tests.sh passe dans API_KEY,
    sinon via manage.py test_api_key (lancement de pytest à la main).
    / Fetches the API key: the one scripts/lancer_tests.sh passes in API_KEY,
    otherwise through manage.py test_api_key (pytest launched by hand).
    """
    cle_du_script = os.environ.get("API_KEY", "").strip()
    if cle_du_script:
        return cle_du_script
    result = _run_command(
        cmd_docker=[
            "docker", "exec", "-e", "TEST=1",
            "lespass_django", "poetry", "run", "python",
            "manage.py", "test_api_key",
        ],
        cmd_local=["python", "manage.py", "test_api_key"],
    )
    if result.returncode != 0:
        pytest.fail(f"test_api_key failed: {result.stderr}")
    key = result.stdout.strip()
    if not key:
        pytest.fail("test_api_key returned an empty key")
    return key


@pytest.fixture(scope="session")
def django_shell(django_db_blocker):
    """Factory : exécute du Python DANS le processus pytest, dans le contexte d'un lieu.
    Renvoie ce que le code a imprimé (print), et lève RuntimeError si le code lève.
    / Factory: runs Python IN the pytest process, inside a tenant's context.
    Returns what the code printed, raises RuntimeError if the code raises.

    Usage : result = django_shell("from laboutik.models import PointDeVente; print(PointDeVente.objects.count())")
    Usage : result = django_shell("...", schema="festival")

    Avant, chaque appel lançait `manage.py tenant_command shell` : environ 4,7 s de
    démarrage de Django par appel. Ici, le code tourne tout de suite. Les écritures
    sont validées aussitôt (autocommit), donc le serveur les voit.
    / Previously each call spawned `manage.py tenant_command shell` (~4.7 s of Django
    boot). Writes are committed at once (autocommit), so the server sees them.
    """
    from django.test.utils import override_settings
    from django_tenants.utils import tenant_context
    from Customers.models import Client as TenantClient

    # pytest-django force DEBUG=False dans ce processus. Le serveur, lui, tourne avec
    # le DEBUG du .env. Sans ce réglage, FedowAPI passe en verify=True (erreur SSL sur
    # le certificat de dev) et reset_carte refuse sans rien dire.
    # / pytest-django forces DEBUG=False here; mirror the server's DEBUG from .env,
    # otherwise FedowAPI verifies the dev certificate (SSLError) and reset_carte refuses.
    debug_du_serveur = os.environ.get("DEBUG") == "1"

    def _run(python_code, schema="lespass"):
        sortie = io.StringIO()
        try:
            with django_db_blocker.unblock(), override_settings(DEBUG=debug_du_serveur):
                # Le vrai lieu, pas schema_context : celui-ci pose un faux lieu
                # (FakeTenant) sans uuid ni name, que certains codes lisent.
                # / The real tenant: schema_context sets a FakeTenant without uuid/name.
                tenant = TenantClient.objects.get(schema_name=schema)
                with tenant_context(tenant), contextlib.redirect_stdout(sortie):
                    exec(python_code, {"__name__": "__main__"})
        except Exception as erreur:
            raise RuntimeError(
                f"django_shell failed: {erreur!r}\n{traceback.format_exc()}\n"
                f"stdout: {sortie.getvalue()[-2000:]}"
            ) from erreur
        return sortie.getvalue().strip()

    return _run


@pytest.fixture(scope="session")
def moteurs_de_depart_verifies(django_db_blocker):
    """Echoue, avec la consigne, si les lieux de dev n'ont pas les moteurs de monnaie
    attendus : `lespass` et `le-coeur-en-or` en `v2`, `festival` en `legacy`, aucun
    `test_*` en `legacy`. A demander par un test qui en depend (spec 14) : elle n'est
    PAS appliquee a toute la suite.
    / Fails, with what to do, if the dev venues lack the expected currency engines.
    Ask for it in a test that relies on them; not applied to the whole suite.

    La verification vit dans `tests/outils_moteur_de_monnaie.py`, partagee avec la suite
    pytest. Lecture seule de `Customers_client` : `django_db_blocker.unblock()`, sans
    rollback (les E2E tournent contre le vrai serveur).
    / Shared check (tests/outils_moteur_de_monnaie.py); read-only DB access, no rollback.
    """
    with django_db_blocker.unblock():
        verifier_les_moteurs_de_depart()


# --- Fixture comptable / Accounting fixture ---


@pytest.fixture(scope="session")
def instant_serveur(django_shell):
    """Factory : l'heure COURANTE telle que la base la voit, en ISO 8601.

    / Factory: the CURRENT time as the database sees it, ISO 8601.

    Sert a poser la borne de depart d'une fenetre comptable juste avant l'action
    qu'on veut mesurer. L'heure doit venir du serveur, pas du processus de test :
    les deux peuvent etre sur des fuseaux differents, et un decalage de quelques
    heures ferait lire une fenetre vide sans qu'aucune assertion ne le signale.
    / Take the time from the server, not the test process: a timezone gap would
    silently read an empty window.
    """

    def _maintenant():
        sortie = django_shell(
            "from django.utils import timezone\n"
            "print('INSTANT=' + timezone.localtime().isoformat())"
        )
        for ligne in sortie.splitlines():
            if ligne.startswith("INSTANT="):
                return ligne[len("INSTANT=") :]
        pytest.fail(f"Heure serveur illisible. Sortie : {sortie[-300:]}")

    return _maintenant


@pytest.fixture(scope="session")
def rapports_comptables(django_shell):
    """Factory : ce que le rapport unique des ventes voit depuis un instant donne.

    / Factory: what the single sales report sees since a given instant.

    LA SOURCE / THE SOURCE
    ----------------------
    Le rapport unique `comptabilite.rapport.RapportDesVentes` (tickets X et Z,
    cloture du lieu). Il lit les ventes reglees de la periode, toutes origines, et
    leurs reglements : jamais le moyen d'une ligne (vide sur une ligne de caisse,
    Q-H2).
    / The single report reads settled sales and their payments, never a line's
    method (empty on a register line).

    LES DEUX PERIMETRES / THE TWO SCOPES
    ------------------------------------
    - **caisse** — le tiroir : les ventes faites SUR UN POINT DE VENTE
      (`Vente.point_de_vente` renseigne), le perimetre de
      `section_caisse_especes`. Ses montants n'ont aucune source asynchrone : ils
      s'assertent au centime.
    - **en_ligne** — tout le reste : les ventes reglees sans point de vente (en
      ligne, admin, QR code). Une vente n'est jamais dans les deux.

    / caisse = sales made at a point of sale (the drawer); en_ligne = settled
    sales without a point of sale. A sale is never in both.

    LES CLES RENDUES / RETURNED KEYS
    --------------------------------
    - `caisse.especes` : especes recues + especes rendues du tiroir, hors
      corrections (`section_caisse_especes`) ;
    - `caisse.solde_caisse` : le mouvement du tiroir sur la periode, sans le fond
      de caisse (solde theorique − fond) ;
    - `caisse.total_recharges` : le net des recharges encaissees dans une vente
      d'un point de vente (`totaux_caisse_et_en_ligne`) ;
    - `caisse.total_adhesions` : le net des articles d'adhesion du chiffre
      d'affaires d'une vente d'un point de vente (`totaux_caisse_et_en_ligne`) ;
    - `en_ligne.total` : l'argent et le cashless des ventes sans point de vente
      (reglements des natures vente, avoir, correction ; ni offert ni points ;
      `totaux_caisse_et_en_ligne`).
    Seules des methodes publiques du rapport sont lues.
    / Only public report methods are read.

    USAGE — poser la borne AVANT l'action, lire APRES :

        depuis = instant_serveur()
        # ... l'action qui encaisse ...
        comptes = rapports_comptables(depuis)
        assert comptes["caisse"]["especes"] == 500      # EXACT, pas un ecart

    POURQUOI UNE BORNE FIXE, ET PAS DEUX MESURES / WHY A FIXED LOWER BOUND
    -----------------------------------------------------------------------
    Sur une fenetre glissante, de vieilles ventes sortent par la gauche pendant
    que la nouvelle entre par la droite : sur une base de developpement remplie,
    les deux mouvements se compensent et l'ecart mesure vaut zero. Avec une borne
    basse fixe, la fenetre ne contient QUE ce que le test vient de produire, et
    les montants sont exacts.
    / A fixed lower bound: the window holds only what the test produced, and the
    amounts are exact.

    LE MODE CALENDAIRE / CALENDAR MODE
    ----------------------------------
    La fenetre [depuis, maintenant[ est lue en mode calendaire (par les dates des
    reglements). En mode service, l'argent d'une addition ouverte n'a pas de borne
    basse : une part payee avant le test sur la base de dev entrerait dans
    `caisse.especes`. La borne est posee AVANT l'action : les reglements du test
    sont tous dates apres elle, aucun n'est retire comme « recu avant la periode ».
    / Calendar mode: in service mode an open bill's money has no lower bound. The
    bound is set before the action, so no payment of the test is dated before it.

    :param depuis: borne basse, chaine ISO 8601 rendue par `instant_serveur()`.
    :param nom_du_point_de_vente: garde pour les appelants. Le rapport unique est
        celui du lieu entier (la cloture est globale au lieu, PIEGES 9.64) : ce
        nom ne change pas le perimetre.
    :return: dict {"caisse": {...}, "en_ligne": {"total": ...}}
    """

    def _lire(depuis, nom_du_point_de_vente=None):
        # Seules des methodes PUBLIQUES du rapport sont lues : le tiroir
        # (`section_caisse_especes`) et les totaux par perimetre
        # (`totaux_caisse_et_en_ligne`).
        # / Only PUBLIC report methods are read.
        sortie = django_shell(
            "import json\n"
            "from django.utils.dateparse import parse_datetime\n"
            "from django.utils import timezone\n"
            "from comptabilite.rapport import MODE_CALENDAIRE, RapportDesVentes\n"
            "fin = timezone.localtime()\n"
            f"debut = parse_datetime('{depuis}')\n"
            "rapport = RapportDesVentes(debut, fin, mode=MODE_CALENDAIRE)\n"
            "tiroir = rapport.section_caisse_especes()\n"
            "totaux = rapport.totaux_caisse_et_en_ligne()\n"
            "print('RAPPORTS_JSON=' + json.dumps({\n"
            "    'caisse': {\n"
            "        'especes': int(tiroir['especes_recues_en_centimes']\n"
            "                       + tiroir['especes_rendues_en_centimes']),\n"
            "        'solde_caisse': int(tiroir['solde_theorique_en_centimes']\n"
            "                            - tiroir['fond_de_caisse_en_centimes']),\n"
            "        'total_recharges': int(\n"
            "            totaux['caisse']['recharges_encaissees_en_centimes']),\n"
            "        'total_adhesions': int(totaux['caisse']['adhesions_en_centimes']),\n"
            "    },\n"
            "    'en_ligne': {\n"
            "        'total': int(totaux['en_ligne']['reglements_en_centimes']),\n"
            "    },\n"
            "}))"
        )
        for ligne in sortie.splitlines():
            if ligne.startswith("RAPPORTS_JSON="):
                return json.loads(ligne[len("RAPPORTS_JSON=") :])
        pytest.fail(
            "Lecture du rapport des ventes impossible — le shell Django n'a "
            f"rien imprime derriere RAPPORTS_JSON=. Sortie : {sortie[-500:]}"
        )

    return _lire


@pytest.fixture(scope="session")
def rapports_qui_voient_la_ligne(django_shell):
    """Factory : le rapport unique voit-il cette ligne, et dans quel perimetre ?

    / Factory: does the single report see this line, and in which scope?

    POURQUOI CE HELPER PLUTOT QU'UN TOTAL / WHY THIS RATHER THAN A TOTAL
    ---------------------------------------------------------------------
    Les ventes sans point de vente arrivent aussi par des webhooks Stripe, donc de
    facon asynchrone : le webhook d'un test precedent peut tomber pendant le test
    suivant et gonfler un total (observe : 200 au lieu de 100). La question
    deterministe est : **cette vente-la est-elle vue par le rapport, et dans quel
    perimetre ?** Une ligne vue nulle part n'existe pour aucun comptable.
    / Online totals can be inflated by asynchronous webhooks; ask instead whether
    THIS line is seen by the report, and in which scope.

    Les perimetres sont ceux de `rapports_comptables` : `caisse` = une vente
    reglee de la periode faite sur un point de vente ; `en_ligne` = une vente
    reglee de la periode sans point de vente. Une ligne est vue par le rapport
    seulement par sa vente reglee (`RapportDesVentes.perimetre_de_l_article`).
    / Same scopes as rapports_comptables; a line is seen through its settled sale.

    :param uuid_de_la_ligne: uuid de la `LigneArticle` a situer.
    :param depuis: borne basse ISO 8601, rendue par `instant_serveur()`.
    :return: dict {"caisse": bool, "en_ligne": bool}
    """

    def _situer(uuid_de_la_ligne, depuis):
        # La methode PUBLIQUE `perimetre_de_l_article` dit ou le rapport voit la
        # ligne : « caisse », « en_ligne », ou nulle part (None).
        # / The PUBLIC method perimetre_de_l_article says where the report sees it.
        sortie = django_shell(
            "import json\n"
            "from django.utils.dateparse import parse_datetime\n"
            "from django.utils import timezone\n"
            "from comptabilite.rapport import MODE_CALENDAIRE, RapportDesVentes\n"
            "fin = timezone.localtime()\n"
            f"debut = parse_datetime('{depuis}')\n"
            "rapport = RapportDesVentes(debut, fin, mode=MODE_CALENDAIRE)\n"
            f"perimetre = rapport.perimetre_de_l_article('{uuid_de_la_ligne}')\n"
            "print('SITUATION_JSON=' + json.dumps({\n"
            "    'caisse': perimetre == 'caisse',\n"
            "    'en_ligne': perimetre == 'en_ligne',\n"
            "}))"
        )
        for ligne in sortie.splitlines():
            if ligne.startswith("SITUATION_JSON="):
                return json.loads(ligne[len("SITUATION_JSON=") :])
        pytest.fail(
            "Impossible de situer la ligne dans le rapport — le shell Django "
            f"n'a rien imprime derriere SITUATION_JSON=. Sortie : {sortie[-500:]}"
        )

    return _situer


@pytest.fixture(scope="session")
def create_event(api_key):
    """Factory : crée un événement via l'API v2.
    / Factory: creates an event via the API v2.

    Retourne dict {ok, slug, uuid, data}.
    """

    def _slugify(value):
        slug = value.lower()
        slug = re.sub(r"[^a-z0-9]+", "-", slug)
        return slug.strip("-")

    def _slug_from_url(url):
        if not url:
            return None
        parts = [p for p in url.split("/") if p]
        try:
            idx = parts.index("event")
            return parts[idx + 1]
        except (ValueError, IndexError):
            return None

    def _create(name, start_date, max_per_user=None,
                options_radio=None, options_checkbox=None):
        additional_property = []
        if options_radio:
            additional_property.append({
                "@type": "PropertyValue",
                "name": "optionsRadio",
                "value": options_radio,
            })
        if options_checkbox:
            additional_property.append({
                "@type": "PropertyValue",
                "name": "optionsCheckbox",
                "value": options_checkbox,
            })

        payload = {
            "@context": "https://schema.org",
            "@type": "Event",
            "name": name,
            "startDate": start_date,
        }
        if max_per_user is not None:
            payload["offers"] = {"eligibleQuantity": {"maxValue": max_per_user}}
        if additional_property:
            payload["additionalProperty"] = additional_property

        headers = {
            "Authorization": f"Api-Key {api_key}",
            "Content-Type": "application/json",
        }
        if API_HOST_HEADER:
            headers["Host"] = API_HOST_HEADER

        resp = http_requests.post(
            f"{API_BASE_URL}/api/v2/events/",
            headers=headers,
            json=payload,
            verify=False,
        )
        data = None
        try:
            data = resp.json()
        except Exception:
            pass

        slug = (
            _slug_from_url(data.get("url") if data else None)
            or _slugify(name)
        )
        return {
            "ok": resp.ok,
            "status": resp.status_code,
            "slug": slug,
            "uuid": data.get("identifier") if data else None,
            "data": data,
        }

    return _create


@pytest.fixture(scope="session")
def create_product(api_key):
    """Factory : crée un produit via l'API v2.
    / Factory: creates a product via the API v2.

    Retourne dict {ok, uuid, offers, data}.
    """

    def _create(name, category="Ticket booking", description="",
                event_uuid=None, offers=None, form_fields=None):
        additional_property = []
        if form_fields:
            additional_property.append({
                "@type": "PropertyValue",
                "name": "formFields",
                "value": form_fields,
            })

        offers_payload = []
        for offer in (offers or []):
            offer_additional = []
            if offer.get("recurringPayment") is not None:
                offer_additional.append({
                    "@type": "PropertyValue",
                    "name": "recurringPayment",
                    "value": offer["recurringPayment"],
                })
            if offer.get("subscriptionType"):
                offer_additional.append({
                    "@type": "PropertyValue",
                    "name": "subscriptionType",
                    "value": offer["subscriptionType"],
                })
            if offer.get("manualValidation") is not None:
                offer_additional.append({
                    "@type": "PropertyValue",
                    "name": "manualValidation",
                    "value": offer["manualValidation"],
                })

            offers_payload.append({
                "@type": "Offer",
                "name": offer["name"],
                "price": offer["price"],
                "priceCurrency": "EUR",
                "freePrice": offer.get("freePrice"),
                "stock": offer.get("stock"),
                "maxPerUser": offer.get("maxPerUser"),
                "additionalProperty": offer_additional or None,
            })

        payload = {
            "@context": "https://schema.org",
            "@type": "Product",
            "name": name,
            "description": description,
            "category": category,
        }
        if event_uuid:
            payload["isRelatedTo"] = {
                "@type": "Event",
                "identifier": event_uuid,
            }
        if offers_payload:
            payload["offers"] = offers_payload
        if additional_property:
            payload["additionalProperty"] = additional_property

        headers = {
            "Authorization": f"Api-Key {api_key}",
            "Content-Type": "application/json",
        }
        if API_HOST_HEADER:
            headers["Host"] = API_HOST_HEADER

        resp = http_requests.post(
            f"{API_BASE_URL}/api/v2/products/",
            headers=headers,
            json=payload,
            verify=False,
        )
        data = None
        try:
            data = resp.json()
        except Exception:
            pass

        return {
            "ok": resp.ok,
            "status": resp.status_code,
            "uuid": data.get("identifier") if data else None,
            "offers": data.get("offers") if data else None,
            "data": data,
        }

    return _create


@pytest.fixture(scope="session")
def setup_test_data():
    """Factory : exécute le script setup_test_data.py dans le container.
    / Factory: runs setup_test_data.py script inside the container.

    Usage : result = setup_test_data("create_promotional_code", product="...", code_name="...")
    """

    def _run(action, **kwargs):
        args = ["--action", action]
        for key, value in kwargs.items():
            cli_key = key.replace("_", "-")
            args.extend([f"--{cli_key}", str(value)])

        result = _run_command(
            cmd_docker=[
                "docker", "exec", "-w", "/DjangoFiles",
                "-e", "PYTHONPATH=/DjangoFiles",
                "lespass_django", "poetry", "run", "python",
                "tests/scripts/setup_test_data.py",
            ] + args,
            cmd_local=[
                "python", "tests/scripts/setup_test_data.py",
            ] + args,
        )
        if result.returncode != 0:
            return {"status": "error", "message": result.stderr}
        try:
            return json.loads(result.stdout)
        except Exception:
            return {"status": "error", "message": result.stdout}

    return _run


@pytest.fixture(scope="session")
def ensure_pos_data():
    """S'assure que les données POS de test existent (catégories, produits, PV).
    Exécuté une seule fois par session de test.
    / Ensures test POS data exists (categories, products, POS).
    Run once per test session.
    """
    result = _run_command(
        cmd_docker=[
            "docker", "exec", "-e", "TEST=1",
            "lespass_django", "poetry", "run", "python",
            "manage.py", "create_test_pos_data",
        ],
        cmd_local=["python", "manage.py", "create_test_pos_data"],
        timeout=60,
    )
    if result.returncode != 0:
        pytest.fail(
            f"create_test_pos_data a échoué (rc={result.returncode}): "
            f"{result.stderr or result.stdout}"
        )


def ouvrir_la_caisse_comme_caissier_de_demo(page):
    """
    Ouvre la caisse par la vraie interface, en badgeant la carte du « Caissier Démo »
    (responsable de démo créé par create_test_pos_data : mode gérant, mode recharge,
    tous les points de vente de la démo, carte primaire DEMO_TAGID_CM). En mode recharge, il n'est pas
    dans la liste : il ouvre seulement par sa carte. Le badge passe par le lecteur
    simulé du mode démo (saisie du tag, validée par Entrée).
    Le responsable est rangé dans la session du navigateur : les requêtes suivantes
    encaissent en son nom, sans tag dans l'URL.
    Ce chemin appelle le vrai ancien Fedow (vérification de la carte primaire).
    La page doit déjà être connectée (admin du lieu ou terminal).
    / Opens the register through the real UI by tapping the demo manager's card on
    the simulated reader. Calls the real old Fedow. The page must be logged in.

    LOCALISATION : tests/e2e/conftest.py
    """
    from django.conf import settings

    page.goto("/laboutik/caisse/")
    page.locator(".nfc-toggle-simu .touch").click()
    saisie_du_tag = page.locator("#nfc-simu-manual-input")
    saisie_du_tag.fill(settings.DEMO_TAGID_CM)
    saisie_du_tag.press("Enter")
    page.wait_for_url("**/laboutik/caisse/point_de_vente/**", timeout=10_000)


@pytest.fixture(scope="function")
def pos_page(browser, login_as_admin, django_shell, ensure_pos_data):
    """Factory : ouvre la caisse POS pour un point de vente donné.
    / Factory: opens the POS for a given point of sale.

    Usage : pos = pos_page(page, "Bar")
    Usage : pos = pos_page(page, "Adhesions")
    Retourne la page Playwright prête sur la caisse.

    La caisse s'ouvre par la vraie interface, en badgeant la carte du responsable de
    démo « Caissier Démo » (ouvrir_la_caisse_comme_caissier_de_demo). Le responsable
    est rangé dans la session : l'URL ne porte aucun tag.
    / The register opens through the real UI by tapping the demo manager's card.
    """

    def _open_pos(page, pv_name_filter="Bar", comportement=None):
        # Récupérer l'UUID du PDV / Get POS UUID
        if comportement:
            query = f"PointDeVente.objects.filter(comportement='{comportement}').first()"
            label = f"comportement={comportement}"
        else:
            query = f"PointDeVente.objects.filter(name='{pv_name_filter}').first()"
            label = f'name={pv_name_filter}'
        result = django_shell(
            f"from laboutik.models import PointDeVente; "
            f"pv = {query}; "
            f"print(f'uuid={{pv.uuid}}') if pv else print('NOT_FOUND')"
        )
        uuid_match = re.search(r"uuid=(.+)", result)
        if not uuid_match:
            pytest.fail(
                f'PDV ({label}) introuvable. '
                f"Lancer create_test_pos_data d'abord. Résultat: {result}"
            )
        pv_uuid = uuid_match.group(1).strip()

        # Login admin / Admin login
        login_as_admin(page)

        ouvrir_la_caisse_comme_caissier_de_demo(page)

        # Naviguer vers le point de vente demandé / Navigate to the requested POS
        page.goto(f"/laboutik/caisse/point_de_vente/?uuid_pv={pv_uuid}")
        page.wait_for_load_state("networkidle")
        page.locator("#products").wait_for(state="visible", timeout=10_000)
        return page

    return _open_pos


# --- Fixture Stripe E2E / Stripe E2E fixture ---


# Bouton « Pay » de Stripe Checkout, dans l'iframe du formulaire de paiement.
# / Stripe Checkout "Pay" button, inside the payment form iframe.
SELECTEUR_DU_BOUTON_PAYER_STRIPE = '[data-testid="payment-form-submit-button"]'


def cadre_du_formulaire_de_paiement_stripe(page, delai_ms=30_000):
    """Trouve l'iframe qui porte le formulaire de paiement de Stripe Checkout.
    / Finds the iframe that holds the Stripe Checkout payment form.

    LOCALISATION : tests/e2e/conftest.py

    Sur checkout.stripe.com, la page principale n'affiche que le resume de la commande.
    Tout le formulaire de paiement est dans un iframe de js.stripe.com : e-mail (Link),
    moyens de paiement, champs de carte et bouton « Pay ». Un locator de la page
    principale ne voit donc AUCUN de ces champs.
    / The main page only shows the order summary; the whole payment form lives in a
    js.stripe.com iframe that main-page locators cannot see.

    On reconnait l'iframe a son bouton « Pay » (data-testid stable, independant de la
    langue), pas au nom de son fichier : le nom (« elements-inner-habanero-… ») change
    avec les versions de Stripe.js.
    / The iframe is recognised by its "Pay" button, not by its file name (which changes).

    Le formulaire est un rendu React : l'iframe existe avant son contenu. On interroge
    donc les iframes toutes les demi-secondes jusqu'au delai.
    / React render: the iframe exists before its content, so poll until the delay.

    :param page: la page Playwright, arrivee sur checkout.stripe.com
    :param delai_ms: temps maximum d'attente, en millisecondes
    :return: le Frame Playwright du formulaire de paiement
    """
    nombre_de_tours = delai_ms // 500
    for _tour in range(nombre_de_tours):
        for cadre in page.frames:
            if cadre == page.main_frame:
                continue
            try:
                le_bouton_payer_est_dans_ce_cadre = (
                    cadre.locator(SELECTEUR_DU_BOUTON_PAYER_STRIPE).count() > 0
                )
            except Exception:
                # Un iframe peut disparaitre pendant qu'on l'interroge (Stripe en
                # cree et en retire pendant le chargement).
                # / An iframe may vanish while queried.
                continue
            if le_bouton_payer_est_dans_ce_cadre:
                return cadre
        page.wait_for_timeout(500)

    pytest.fail(
        "Formulaire de paiement Stripe introuvable : aucun iframe ne contient "
        f"« {SELECTEUR_DU_BOUTON_PAYER_STRIPE} » ({page.url}). "
        "Stripe a peut-etre change son Checkout : voir tests/PIEGES.md 12.19."
    )


@pytest.fixture(scope="session")
def fill_stripe_card():
    """Factory : remplit le formulaire Stripe checkout (vrai checkout.stripe.com).
    / Factory: fills the Stripe checkout form (real checkout.stripe.com).

    Carte test : 4242 4242 4242 4242, 12/42, 424, Douglas Adams.

    Tous les champs sont dans l'iframe du formulaire de paiement
    (voir cadre_du_formulaire_de_paiement_stripe, et tests/PIEGES.md 12.19).
    / All fields live in the payment form iframe.
    """

    def _fill(page, email):
        cadre = cadre_du_formulaire_de_paiement_stripe(page)

        # L'e-mail est deja rempli quand Lespass envoie `customer_email` a Stripe.
        # On ne le saisit que s'il est vide.
        # / The e-mail is prefilled when Lespass sends customer_email; fill it only if empty.
        champ_email = cadre.locator("#linkAuthentication-emailInput")
        if champ_email.count() > 0 and champ_email.input_value() == "":
            champ_email.fill(email)

        # Quand plusieurs moyens de paiement sont actifs (Carte + Prelevement SEPA),
        # Stripe affiche un accordeon : les champs de carte n'apparaissent qu'apres
        # avoir ouvert l'element « Carte ». Avec la carte seule, les champs sont
        # deja affiches et il n'y a rien a ouvrir.
        # / With several methods (Card + SEPA) open the "Card" accordion item first.
        champ_numero_de_carte = cadre.locator("#payment-numberInput")
        if not champ_numero_de_carte.is_visible():
            element_carte_de_l_accordeon = cadre.locator(
                '[data-testid="payment-accordion-wrapper"] [role="button"]'
            ).filter(has_text=re.compile(r"^\s*(card|carte)", re.I)).first
            element_carte_de_l_accordeon.click()
        champ_numero_de_carte.wait_for(state="visible", timeout=10_000)

        champ_numero_de_carte.fill("4242424242424242")
        cadre.locator("#payment-expiryInput").fill("12/42")
        cadre.locator("#payment-cvcInput").fill("424")
        # Le nom du porteur est OBLIGATOIRE sur les checkouts fabriques par Fedow : sans
        # lui, Stripe refuse la soumission sans quitter la page. React le monte parfois
        # apres les champs de carte : on l'attend donc un peu avant de le remplir.
        # / Cardholder name is REQUIRED on Fedow-built checkouts and may mount late.
        champ_nom_sur_la_carte = cadre.locator("#payment-nameInput")
        try:
            champ_nom_sur_la_carte.wait_for(state="visible", timeout=5_000)
        except Exception:
            # Certains checkouts n'affichent pas ce champ : rien a remplir.
            # / Some checkouts do not show this field: nothing to fill.
            return
        if champ_nom_sur_la_carte.input_value() == "":
            champ_nom_sur_la_carte.fill("Douglas Adams")

    return _fill


@pytest.fixture(scope="session")
def soumettre_paiement_stripe():
    """Factory : soumet le formulaire Stripe Checkout, et insiste jusqu'à ce que ça parte.

    / Factory: submits the Stripe Checkout form, insisting until it actually fires.

    POURQUOI CETTE FIXTURE / WHY THIS FIXTURE
    -------------------------------------------
    Sur ce checkout, un `click()` Playwright donne bien le **focus** au bouton
    « Pay » — le contour bleu est visible sur une capture — mais ne déclenche
    **aucune requête réseau**. Le paiement ne part pas, rien ne s'affiche à
    l'écran, aucune erreur de console : le test attend jusqu'à expiration et
    échoue sur un timeout de navigation, ce qui envoie le diagnostic vers le
    mauvais endroit (l'URL de retour, le webhook, le prestataire).

    / A plain click() focuses the "Pay" button but fires NO network request. The
    payment never starts, nothing is displayed, no console error: the test waits
    until timeout and fails on a navigation error, which points the diagnosis at
    the wrong place.

    La parade : réessayer en alternant `click()` et `dispatch_event('click')`
    jusqu'à ce que la page quitte `checkout.stripe.com`.

    Un `dispatch_event` **seul** ne suffit pas : le premier `click()` et
    l'attente qui le suit sont nécessaires, le temps que le formulaire React
    finisse de se valider.

    Mesuré sur `test_recharge_federee_par_carte_bancaire` : le fichier passe de
    ~2 min (quatre attentes vaines de 45 s) à ~47 s. Voir `PIEGES.md` 12.14.

    Le bouton « Pay » est dans l'iframe du formulaire de paiement, pas dans la page
    principale (voir cadre_du_formulaire_de_paiement_stripe et tests/PIEGES.md 12.19).
    / The "Pay" button lives in the payment form iframe, not in the main page.

    GARDE : la fonction refuse d'agir des que la page a quitte `checkout.stripe.com`.
    Un clic a ce moment-la viserait la page d'arrivee et ferait echouer un paiement
    pourtant reussi.
    / GUARD: no action once the page has left the checkout.

    :param page: la page Playwright, arrivée sur checkout.stripe.com
    :param selecteur: le bouton à actionner, dans l'iframe. Par défaut le bouton « Pay ».
    :param tentatives: nombre de couples (click, dispatch) avant d'abandonner.
    :return: True si la page a quitté Stripe, False sinon — l'appelant décide
        quoi en faire (la plupart enchaînent sur un `wait_for_url` qui portera
        le message d'erreur métier).
    """

    def _est_encore_sur_stripe(page):
        """La page est-elle toujours sur le checkout ? / Still on the checkout page?"""
        return "checkout.stripe.com" in page.url

    def _attendre_la_sortie_du_checkout(page, delai_ms):
        """Attend que la page quitte Stripe. Rend True si elle l'a quittee.
        / Waits for the page to leave Stripe. Returns True if it did.

        On attend un EVENEMENT (le changement d'URL), pas une duree fixe. Le retour de
        paiement est une chaine de redirections — Stripe, puis le retour construit par
        Fedow, puis `return_refill_wallet`, puis `/my_account/`. Une pause fixe trop courte
        conclut « toujours sur Stripe » alors que la navigation est en vol.
        / Wait for an EVENT (the URL change), not a fixed delay: the payment return is a
          redirect chain, and a too-short fixed pause concludes "still on Stripe" while the
          navigation is in flight.
        """
        try:
            page.wait_for_url(
                lambda url: "checkout.stripe.com" not in url, timeout=delai_ms
            )
            return True
        except Exception:
            return False

    def _soumettre(
        page,
        selecteur=SELECTEUR_DU_BOUTON_PAYER_STRIPE,
        tentatives=6,
    ):
        # GARDE D'ENTREE : si la page a deja quitte le checkout, il n'y a rien a soumettre.
        # / ENTRY GUARD: if the page already left the checkout there is nothing to submit.
        if not _est_encore_sur_stripe(page):
            return True

        cadre = cadre_du_formulaire_de_paiement_stripe(page)
        bouton = cadre.locator(selecteur).first
        bouton.wait_for(state="visible", timeout=30_000)

        for _tentative in range(tentatives):
            # Meme garde AVANT chaque action : le clic precedent a pu partir et la
            # navigation se terminer entre-temps. Cliquer maintenant viserait la page
            # d'arrivee.
            # / Same guard BEFORE each action: the previous click may have fired and the
            #   navigation completed since. Clicking now would target the destination page.
            if not _est_encore_sur_stripe(page):
                return True

            # Un clic peut echouer sans que le paiement echoue : pendant le traitement,
            # Stripe desactive le bouton, et l'iframe disparait quand la page part vers
            # l'URL de retour. On ignore donc l'erreur du clic, et c'est la sortie du
            # checkout qui decide. Si rien ne part, le pytest.fail ci-dessous le dit.
            # / A click may fail while the payment succeeds (button disabled while
            # processing, iframe gone on redirect): the checkout exit decides.
            try:
                bouton.click(timeout=5_000)
            except Exception:
                pass
            if _attendre_la_sortie_du_checkout(page, 8_000):
                return True

            if not _est_encore_sur_stripe(page):
                return True

            try:
                bouton.dispatch_event("click", timeout=5_000)
            except Exception:
                pass
            if _attendre_la_sortie_du_checkout(page, 8_000):
                return True
        # Le paiement n'est jamais parti : on echoue ICI, avec la vraie cause, plutot
        # que de laisser le test attendre un retour qui ne viendra pas.
        # / The payment never left: fail HERE with the real cause.
        pytest.fail(
            f"Le paiement Stripe ne part pas : {tentatives} tentatives de clic sur "
            f"« {selecteur} » sans quitter checkout.stripe.com ({page.url})."
        )

    return _soumettre


# ---------------------------------------------------------------------------
# Tests qui exigent `stripe listen` (Stripe reel)
# ---------------------------------------------------------------------------
#
# Certains parcours ne s'achevent que lorsque Stripe rappelle le webhook de
# confirmation : la recharge en monnaie federee, la validation d'une adhesion
# payee en ligne. Sans `stripe listen`, ce rappel n'arrive jamais.
#
# Ils tournent a chaque `make e2e` : aucun n'est ignore. scripts/lancer_tests.sh
# regarde si `stripe listen` tourne sur l'hote et le dit par STRIPE_LISTEN. S'il
# manque, ces tests ECHOUENT tout de suite, avec la vraie raison, au lieu
# d'attendre leur delai pour un echec incomprehensible.
#
# / Some journeys only complete when Stripe calls the confirmation webhook back.
# They run on every `make e2e`: none is skipped. Without `stripe listen` they FAIL
# at once with the real reason (STRIPE_LISTEN is set by scripts/lancer_tests.sh).


def pytest_runtest_setup(item):
    """Fait echouer un test `stripe_listen` quand `stripe listen` ne tourne pas.
    / Fails a `stripe_listen` test when `stripe listen` is not running."""
    if not item.get_closest_marker("stripe_listen"):
        return
    if os.environ.get("STRIPE_LISTEN") != "1":
        pytest.fail(
            "`stripe listen` ne tourne pas : le lancer dans byobu, puis relancer make e2e. "
            "Ce parcours attend le webhook de confirmation de Stripe."
        )
