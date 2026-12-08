"""
Outils des tests E2E de l'application Scan, sur le banc de test navigateur.
/ Helpers for the Scan app E2E tests, on the browser test bench.

LOCALISATION : tests/e2e/outils_banc_scan_app.py

Ce fichier n'est pas un fichier de tests (pas de préfixe test_) : pytest ne le collecte
pas. Les fichiers tests/e2e/test_scan_app_*.py importent ses fixtures.
/ Not a test file: test_scan_app_*.py files import its fixtures.

LE BANC (scan-app/banc/README.md) :
- serveur_banc.py sert les pages de l'app (scan-app/scan-app/www/), relaie ses requêtes
  vers le Lespass de dev, simule les pannes et note les requêtes dans un journal ;
- simulation_cordova.js remplace Cordova : faux `cordova.plugin.http` (qui passe par le
  relais), faux `QRScanner` (le test « présente » un QR), mode avion, caméra refusée.
IndexedDB, localStorage, WebCrypto et les pages tournent pour de vrai dans Chromium.
Seuls la caméra et les plugins natifs sont simulés.

LES DONNÉES DE TEST :
Les tests E2E tournent contre le vrai serveur : pas de retour en arrière de la base
(pas de LiveServer avec django-tenants). La fixture `billetterie_du_banc` crée donc ses
données dans le lieu « lespass » de la base de dev, avec un identifiant unique dans
chaque nom, et les supprime à la fin du test, même si la création a échoué à moitié.
/ E2E tests hit the real server, no DB rollback: data is created with a unique id in
every name, then deleted after the test, even after a half-failed creation.

FIXTURES :
- serveur_du_banc (session) : lance serveur_banc.py sur un port libre, rend son adresse.
- banc (test) : la page Playwright de l'app, avec les gestes du portier.
- billetterie_du_banc (test) : événements, billets, appareil Scan à appairer.
"""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid as uuid_module
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import expect

from tests.e2e.conftest import (
    DOCKER_GATEWAY,
    INSIDE_CONTAINER,
    _capturer_la_page_en_echec,
)


RACINE_DU_DEPOT = Path(__file__).resolve().parents[2]
FICHIER_DU_SERVEUR_DU_BANC = RACINE_DU_DEPOT / "scan-app" / "banc" / "serveur_banc.py"
FICHIER_DU_JOURNAL_DU_BANC = (
    Path(__file__).resolve().parent / "artefacts" / "banc_scan_app.log"
)

# Le lieu de dev où les données de test sont créées.
# / The dev venue where test data is created.
SCHEMA_DU_LIEU = "lespass"

# Préfixes des noms des données de test : le nettoyage les retrouve avec eux.
# / Test data name prefixes: cleanup finds the data with them.
PREFIXE_DES_EVENEMENTS = "E2E Scan banc"
PREFIXE_DES_APPAREILS = "E2E banc"
PREFIXE_DES_EMAILS = "test+bancscan"

# Prénom piégé : s'il est inséré avec innerHTML, l'image cassée exécute onerror.
# / Trapped first name: inserted with innerHTML, the broken image runs onerror.
PRENOM_PIEGE_XSS = "<img src=x onerror=window.__xss=1>"

INSTRUCTION_DU_TARIF_ENFANT = "Vérifier une pièce d'identité (-12 ans)"

# Statuts de Ticket (BaseBillet/models.py) : 'K' non scanné, 'S' scanné, 'R' annulé.
# / Ticket statuses.
STATUT_NON_SCANNE = "K"
STATUT_SCANNE = "S"
STATUT_ANNULE = "R"

# Durée de validité du QR d'appairage côté serveur (BaseBillet/views_scan.py,
# DUREE_DE_VALIDITE_DU_QR_D_APPAIRAGE_EN_SECONDES).
# / Server-side validity of the pairing QR.
DUREE_DE_VALIDITE_DU_QR_D_APPAIRAGE_EN_SECONDES = 300


# ---------------------------------------------------------------------------
# Serveur du banc
# / Bench server
# ---------------------------------------------------------------------------


def trouver_un_port_libre():
    """Demande au système un port TCP libre. / Asks the OS for a free TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as prise:
        prise.bind(("127.0.0.1", 0))
        return prise.getsockname()[1]


def lire_une_adresse_du_banc(adresse):
    """GET simple vers le banc. Rend (statut, texte). / Plain GET to the bench."""
    try:
        with urllib.request.urlopen(adresse, timeout=5) as reponse:
            return reponse.status, reponse.read().decode("utf-8")
    except urllib.error.HTTPError as erreur_http:
        return erreur_http.code, erreur_http.read().decode("utf-8")


@pytest.fixture(scope="session")
def serveur_du_banc():
    """
    Lance scan-app/banc/serveur_banc.py dans un processus à part, sur un port libre.
    Rend l'adresse du banc, par exemple http://localhost:41234.
    Le journal du serveur va dans tests/e2e/artefacts/banc_scan_app.log.
    / Starts the bench server in its own process, on a free port. Returns its address.

    Dans le conteneur, *.tibillet.localhost ne mène pas à Traefik : le relais passe par
    la passerelle Docker (même règle que API_BASE_URL dans conftest.py).
    / In the container, the relay goes through the Docker gateway.
    """
    port_du_banc = trouver_un_port_libre()
    commande = [
        sys.executable,
        str(FICHIER_DU_SERVEUR_DU_BANC),
        "--port",
        str(port_du_banc),
    ]
    if INSIDE_CONTAINER:
        commande = commande + ["--passerelle", DOCKER_GATEWAY]

    # BANC_SCAN_APP_WWW : jouer les tests contre un autre dossier de pages, par exemple
    # l'ancienne version extraite de git. Sert à voir un test échouer (mutation).
    # / Run the tests against another pages folder (e.g. the old version, as a mutant).
    autre_dossier_de_pages = os.environ.get("BANC_SCAN_APP_WWW", "")
    if autre_dossier_de_pages:
        commande = commande + ["--www", autre_dossier_de_pages]

    FICHIER_DU_JOURNAL_DU_BANC.parent.mkdir(parents=True, exist_ok=True)
    journal = open(FICHIER_DU_JOURNAL_DU_BANC, "w", encoding="utf-8")
    processus = subprocess.Popen(commande, stdout=journal, stderr=subprocess.STDOUT)

    adresse_du_banc = f"http://localhost:{port_du_banc}"
    banc_pret = False
    for _tentative in range(50):
        try:
            statut, _texte = lire_une_adresse_du_banc(f"{adresse_du_banc}/cordova.js")
            if statut == 200:
                banc_pret = True
                break
        except OSError:
            pass
        time.sleep(0.2)

    if not banc_pret:
        processus.terminate()
        journal.close()
        pytest.fail(
            f"Le serveur du banc ne répond pas sur {adresse_du_banc}. "
            f"Journal : {FICHIER_DU_JOURNAL_DU_BANC}"
        )

    yield adresse_du_banc

    processus.terminate()
    processus.wait(timeout=10)
    journal.close()


# ---------------------------------------------------------------------------
# Base de dev : lecture et changements
# / Dev DB: reading and changes
# ---------------------------------------------------------------------------


class AccesALaBaseDuLieu:
    """
    Ouvre l'accès à la base de dev, dans le lieu « lespass ».
    S'utilise avec `with` : le code à l'intérieur lit et écrit dans le schéma du lieu.
    / Opens dev DB access inside the « lespass » venue. Use with `with`.

    Les écritures sont validées tout de suite (autocommit) : le serveur les voit.
    / Writes are committed at once: the server sees them.
    """

    def __init__(self, django_db_blocker):
        self.django_db_blocker = django_db_blocker
        self.contexte_du_lieu = None

    def __enter__(self):
        from django_tenants.utils import tenant_context
        from Customers.models import Client

        self.django_db_blocker.unblock()
        # Le vrai lieu, pas schema_context : celui-ci pose un faux lieu sans uuid.
        # / The real tenant: schema_context sets a FakeTenant without uuid.
        lieu = Client.objects.get(schema_name=SCHEMA_DU_LIEU)
        self.contexte_du_lieu = tenant_context(lieu)
        self.contexte_du_lieu.__enter__()
        return self

    def __exit__(self, type_d_erreur, erreur, trace):
        self.contexte_du_lieu.__exit__(type_d_erreur, erreur, trace)
        self.django_db_blocker.restore()
        return False


def lire_le_billet(django_db_blocker, uuid_du_billet):
    """
    Relit un billet en base. Rend (statut, uuid de l'appareil qui l'a scanné ou None).
    / Reads a ticket back. Returns (status, uuid of the scanning device or None).
    """
    from BaseBillet.models import Ticket

    with AccesALaBaseDuLieu(django_db_blocker):
        billet = Ticket.objects.get(uuid=uuid_du_billet)
        uuid_de_l_appareil = None
        if billet.scanned_by_id is not None:
            uuid_de_l_appareil = str(billet.scanned_by_id)
        return billet.status, uuid_de_l_appareil


def attendre_le_statut_du_billet(
    django_db_blocker, uuid_du_billet, statut_attendu, secondes=20
):
    """
    Relit le billet toutes les demi-secondes, jusqu'au statut attendu ou la fin du délai.
    Rend le dernier statut lu.
    / Polls the ticket until the expected status or the timeout; returns the last status.
    """
    statut_lu = None
    limite = time.monotonic() + secondes
    while time.monotonic() < limite:
        statut_lu, _appareil = lire_le_billet(django_db_blocker, uuid_du_billet)
        if statut_lu == statut_attendu:
            return statut_lu
        time.sleep(0.5)
    return statut_lu


def changer_le_billet_en_base(
    django_db_blocker, uuid_du_billet, statut, uuid_de_l_appareil_qui_scanne=None
):
    """
    Change le statut d'un billet en base, comme si quelqu'un d'autre l'avait fait
    (annulation dans l'admin, scan par un appareil). `.update()` : aucun signal ne part.
    / Changes a ticket status in the DB, as if someone else did it. No signal fires.
    """
    from django.utils import timezone

    from BaseBillet.models import Ticket

    with AccesALaBaseDuLieu(django_db_blocker):
        champs_changes = {"status": statut}
        if uuid_de_l_appareil_qui_scanne is not None:
            champs_changes["scanned_by_id"] = uuid_de_l_appareil_qui_scanne
            champs_changes["scanned_at"] = timezone.now()
        Ticket.objects.filter(uuid=uuid_du_billet).update(**champs_changes)


def l_appareil_est_appaire(django_db_blocker, uuid_de_l_appareil):
    """True si le ScanApp a été appairé (claimed). / True if the ScanApp is claimed."""
    from BaseBillet.models import ScanApp

    with AccesALaBaseDuLieu(django_db_blocker):
        return ScanApp.objects.get(uuid=uuid_de_l_appareil).claimed


def revoquer_la_cle_de_l_appareil(django_db_blocker, uuid_de_l_appareil):
    """
    Révoque la clé API d'un appareil appairé, comme dans l'admin. Sans retour possible :
    rest_framework_api_key refuse de rétablir une clé révoquée.
    / Revokes a paired device's API key; cannot be undone.
    """
    from BaseBillet.models import ScanApp

    with AccesALaBaseDuLieu(django_db_blocker):
        cle_de_l_appareil = ScanApp.objects.get(uuid=uuid_de_l_appareil).key
        cle_de_l_appareil.revoked = True
        cle_de_l_appareil.save(update_fields=["revoked"])


def fabriquer_l_url_d_appairage(appareil_scan, age_du_jeton_en_secondes=0):
    """
    Construit l'URL d'appairage du QR de l'admin.
    À appeler dans le lieu (AccesALaBaseDuLieu).
    / Builds the admin's pairing QR URL.

    CONTRAINTE : copie de Administration/admin_tenant.py, ScanAppAdmin.pairing_code. L'admin
    construit l'URL au milieu de la méthode qui dessine le QR (elle rend du SVG) : on ne
    peut pas l'appeler. Si l'admin change la forme de l'URL ou du jeton, changer ici aussi,
    sinon les tests appairent avec une URL que l'admin ne produit plus.
    / Copy of the admin's code (not callable: it returns SVG). Keep both in sync.

    `age_du_jeton_en_secondes` : jeton signé dans le passé, pour tester un QR expiré.
    / Token signed in the past, to test an expired QR.
    """
    from django.core.signing import TimestampSigner, b62_encode
    from django.db import connection
    from django.utils.http import urlsafe_base64_encode

    # Le sel par défaut d'un Signer est le nom de sa classe. Une sous-classe doit donc
    # redonner celui de TimestampSigner, sinon la signature serait fausse (et non expirée).
    # / A subclass must keep TimestampSigner's default salt.
    class SignataireDansLePasse(TimestampSigner):
        def timestamp(self):
            return b62_encode(int(time.time()) - age_du_jeton_en_secondes)

    signataire = SignataireDansLePasse(salt="django.core.signing.TimestampSigner")
    adresse_du_lieu = f"https://{connection.tenant.get_primary_domain().domain}"
    jeton = urlsafe_base64_encode(
        signataire.sign(f"{appareil_scan.uuid}").encode("utf8")
    )
    return f"{adresse_du_lieu}/scan/{jeton}/pair"


def creer_un_billet(reservation, tarif_vendu, statut, prenom, nom):
    """Crée un billet dans une réservation. / Creates a ticket in a reservation."""
    from BaseBillet.models import Ticket

    return Ticket.objects.create(
        reservation=reservation,
        pricesold=tarif_vendu,
        status=statut,
        first_name=prenom,
        last_name=nom,
    )


def supprimer_les_donnees_du_test(identifiant):
    """
    Supprime tout ce qui porte cet identifiant, même si la création s'est arrêtée au
    milieu. À appeler dans le lieu (AccesALaBaseDuLieu).
    / Deletes everything carrying this id, even after a half-done creation.

    ORDRE IMPOSÉ par les clés en PROTECT :
    - un billet scanné protège l'appareil qui l'a scanné (Ticket.scanned_by) ;
    - un tarif protège son produit (Price.product), un tarif vendu son tarif.
    / Order imposed by PROTECT foreign keys.
    """
    from AuthBillet.models import TibilletUser
    from BaseBillet.models import (
        Event,
        Price,
        PriceSold,
        Product,
        ProductSold,
        Reservation,
        ScanApp,
        Ticket,
    )

    evenements_du_test = Event.objects.filter(
        name__startswith=f"{PREFIXE_DES_EVENEMENTS}"
    ).filter(name__contains=identifiant)
    Ticket.objects.filter(reservation__event__in=evenements_du_test).delete()
    Reservation.objects.filter(event__in=evenements_du_test).delete()
    PriceSold.objects.filter(productsold__event__in=evenements_du_test).delete()
    ProductSold.objects.filter(event__in=evenements_du_test).delete()
    evenements_du_test.delete()

    produits_du_test = Product.objects.filter(name__contains=identifiant).filter(
        name__startswith=PREFIXE_DES_EVENEMENTS
    )
    Price.objects.filter(product__in=produits_du_test).delete()
    produits_du_test.delete()

    for appareil in ScanApp.objects.filter(
        name=f"{PREFIXE_DES_APPAREILS} {identifiant}"
    ):
        cle_de_l_appareil = appareil.key
        appareil.delete()
        if cle_de_l_appareil is not None:
            cle_de_l_appareil.delete()

    # TibilletUser est dans le schéma public, mais sa suppression parcourt les
    # tables du lieu : on le supprime dans le lieu.
    # / Shared model, deleted inside the venue context (cascade needs tenant tables).
    TibilletUser.objects.filter(
        email=f"{PREFIXE_DES_EMAILS}{identifiant}@mock.test"
    ).delete()


def creer_la_billetterie(identifiant):
    """
    Crée les données d'un test. À appeler dans le lieu (AccesALaBaseDuLieu).
    Rend le SimpleNamespace décrit dans la fixture billetterie_du_banc.
    / Creates one test's data; returns the namespace described in the fixture.
    """
    from django.utils import timezone

    from AuthBillet.models import TibilletUser
    from BaseBillet.models import (
        Event,
        Price,
        PriceSold,
        Product,
        ProductSold,
        Reservation,
        ScanApp,
        Ticket,
    )

    # Nom de famille unique : il sert à chercher les billets de CE test dans la liste.
    # / Unique last name: used to search THIS test's tickets in the list.
    nom_de_famille = f"Banc{identifiant}"
    debut = timezone.now() + timedelta(hours=1)

    evenement = Event.objects.create(
        name=f"{PREFIXE_DES_EVENEMENTS} {identifiant}",
        datetime=debut,
        end_datetime=debut + timedelta(hours=4),
        jauge_max=100,
        published=True,
    )
    autre_evenement = Event.objects.create(
        name=f"{PREFIXE_DES_EVENEMENTS} autre {identifiant} {PRENOM_PIEGE_XSS}",
        datetime=debut,
        end_datetime=debut + timedelta(hours=4),
        jauge_max=100,
        published=True,
    )

    produit = Product.objects.create(
        name=f"{PREFIXE_DES_EVENEMENTS} billet {identifiant}",
        categorie_article=Product.BILLET,
    )
    evenement.products.add(produit)
    autre_evenement.products.add(produit)

    tarif_plein = Price.objects.create(
        product=produit, name="Plein tarif banc", prix=Decimal("10.00"), publish=True
    )
    tarif_enfant = Price.objects.create(
        product=produit,
        name="Tarif enfant banc",
        prix=Decimal("5.00"),
        publish=True,
        instruction_au_scan=INSTRUCTION_DU_TARIF_ENFANT,
    )

    produit_vendu = ProductSold.objects.create(product=produit, event=evenement)
    tarif_plein_vendu = PriceSold.objects.create(
        productsold=produit_vendu, price=tarif_plein, prix=tarif_plein.prix
    )
    tarif_enfant_vendu = PriceSold.objects.create(
        productsold=produit_vendu, price=tarif_enfant, prix=tarif_enfant.prix
    )
    produit_vendu_autre = ProductSold.objects.create(
        product=produit, event=autre_evenement
    )
    tarif_plein_vendu_autre = PriceSold.objects.create(
        productsold=produit_vendu_autre, price=tarif_plein, prix=tarif_plein.prix
    )

    email_de_l_acheteur = f"{PREFIXE_DES_EMAILS}{identifiant}@mock.test"
    acheteur = TibilletUser.objects.create(
        email=email_de_l_acheteur,
        username=email_de_l_acheteur,
        first_name="Acheteur",
        last_name=nom_de_famille,
        is_active=True,
    )

    reservation = Reservation.objects.create(user_commande=acheteur, event=evenement)
    reservation_autre = Reservation.objects.create(
        user_commande=acheteur, event=autre_evenement
    )

    billet_valide_1 = creer_un_billet(
        reservation, tarif_plein_vendu, Ticket.NOT_SCANNED, "Alice", nom_de_famille
    )
    billet_valide_2 = creer_un_billet(
        reservation, tarif_plein_vendu, Ticket.NOT_SCANNED, "Bruno", nom_de_famille
    )
    billet_annule = creer_un_billet(
        reservation, tarif_plein_vendu, Ticket.CANCELED, "Chloe", nom_de_famille
    )
    billet_avec_instruction = creer_un_billet(
        reservation, tarif_enfant_vendu, Ticket.NOT_SCANNED, "Dora", nom_de_famille
    )
    billet_piege_xss = creer_un_billet(
        reservation,
        tarif_plein_vendu,
        Ticket.NOT_SCANNED,
        PRENOM_PIEGE_XSS,
        nom_de_famille,
    )
    # Billet seul dans sa réservation : l'écran vert se ferme seul (aucun « Valider les
    # N autres billets » à proposer, #539).
    # / Ticket alone in its reservation: the green screen closes by itself.
    reservation_du_billet_seul = Reservation.objects.create(
        user_commande=acheteur, event=evenement
    )
    billet_seul = creer_un_billet(
        reservation_du_billet_seul,
        tarif_plein_vendu,
        Ticket.NOT_SCANNED,
        "Fanny",
        nom_de_famille,
    )
    billet_autre_evenement = creer_un_billet(
        reservation_autre,
        tarif_plein_vendu_autre,
        Ticket.NOT_SCANNED,
        "Emile",
        nom_de_famille,
    )

    appareil_scan = ScanApp.objects.create(
        name=f"{PREFIXE_DES_APPAREILS} {identifiant}"
    )

    return SimpleNamespace(
        identifiant=identifiant,
        url_d_appairage=fabriquer_l_url_d_appairage(appareil_scan),
        url_d_appairage_expiree=fabriquer_l_url_d_appairage(
            appareil_scan,
            age_du_jeton_en_secondes=DUREE_DE_VALIDITE_DU_QR_D_APPAIRAGE_EN_SECONDES
            + 60,
        ),
        uuid_de_l_appareil=str(appareil_scan.uuid),
        nom_de_l_evenement=evenement.name,
        uuid_de_l_evenement=str(evenement.uuid),
        nom_de_l_autre_evenement=autre_evenement.name,
        nom_de_famille=nom_de_famille,
        instruction_du_tarif_enfant=INSTRUCTION_DU_TARIF_ENFANT,
        # Billets valides de l'événement : valide_1, valide_2, avec_instruction, piege_xss
        # (même réservation que le billet annulé), et le billet seul.
        # / Valid tickets of the event.
        nombre_de_billets_valides=5,
        uuid_seul=str(billet_seul.uuid),
        qr_seul=billet_seul.qrcode(),
        uuid_valide_1=str(billet_valide_1.uuid),
        qr_valide_1=billet_valide_1.qrcode(),
        uuid_valide_2=str(billet_valide_2.uuid),
        qr_valide_2=billet_valide_2.qrcode(),
        uuid_annule=str(billet_annule.uuid),
        qr_annule=billet_annule.qrcode(),
        uuid_avec_instruction=str(billet_avec_instruction.uuid),
        qr_avec_instruction=billet_avec_instruction.qrcode(),
        uuid_piege_xss=str(billet_piege_xss.uuid),
        qr_piege_xss=billet_piege_xss.qrcode(),
        uuid_autre_evenement=str(billet_autre_evenement.uuid),
        qr_autre_evenement=billet_autre_evenement.qrcode(),
    )


# ---------------------------------------------------------------------------
# La page de l'app et les gestes du portier
# / The app page and the door staff's gestures
# ---------------------------------------------------------------------------

# Écran de retour du scan : id gardés par l'app (scanner.html).
# / Scan feedback screen: ids kept by the app.
SELECTEUR_ECRAN_DE_RETOUR = "#scan-feedback"
SELECTEUR_TITRE_DU_RETOUR = "#scan-titre"
SELECTEUR_DETAILS_DU_RETOUR = "#scan-details"

# Bouton « Liste des billets » de l'écran de scan : id actuel, ou data-testid de la
# maquette (scan-app/design/maquettes/03-scan-attente.html).
# / « Ticket list » button: current id or the mockup's data-testid.
SELECTEUR_BOUTON_LISTE_DES_BILLETS = (
    '#btn-liste-billets, [data-testid="scan-liste-billets"]'
)


class BancDeLAppScan:
    """
    La page Playwright de l'app Scan, et les gestes du portier.
    / The Scan app's Playwright page, and the door staff's gestures.

    Les sélecteurs sont les id que l'app garde (#startPairing, #events-list, #startScan,
    #scan-feedback, #scan-titre, #scan-details, #search, #reservation-list), et pour les
    écrans des lots B et C les data-testid de TECH_DOC/SESSIONS/SCAN_APP/DESIGN-V1.2.md §10.
    """

    def __init__(self, page, adresse_du_banc):
        self.page = page
        self.adresse_du_banc = adresse_du_banc
        # Textes des fenêtres alert() / confirm() affichées par l'app, dans l'ordre.
        # / Texts of the app's alert()/confirm() dialogs, in order.
        self.messages_des_fenetres = []

    # --- Réglages du serveur du banc / Bench server settings ---

    def regler_le_banc(self, chemin_et_parametres):
        statut, texte = lire_une_adresse_du_banc(
            f"{self.adresse_du_banc}{chemin_et_parametres}"
        )
        assert statut == 200, (
            f"Réglage du banc refusé ({chemin_et_parametres}) : {texte}"
        )
        return json.loads(texte)

    def reinitialiser_le_banc(self):
        """Réseau rétabli, aucune réponse forcée, journal vide. / Resets the bench."""
        self.regler_le_banc("/__banc__/reinitialiser")

    def couper_le_serveur(self, code_de_panne="-3"):
        """
        Le téléphone a du réseau, mais le serveur ne répond plus (Wi-Fi sans Internet).
        navigator.onLine reste vrai. Les requêtes échouent avec ce code du plugin.
        / The phone has network, but the server is unreachable. navigator.onLine stays true.
        """
        self.regler_le_banc(f"/__banc__/reseau?etat=coupe&code={code_de_panne}")

    def retablir_le_serveur(self):
        self.regler_le_banc("/__banc__/reseau?etat=ok&delai_ms=0")

    def ralentir_le_serveur(self, delai_en_ms):
        """Chaque requête attend ce délai avant de partir. / Each request waits first."""
        self.regler_le_banc(f"/__banc__/reseau?delai_ms={delai_en_ms}")

    def forcer_une_reponse(
        self, chemin, statut, corps="", type_de_contenu="application/json"
    ):
        """
        Les requêtes dont le chemin commence par `chemin` reçoivent cette réponse, sans
        atteindre le serveur.
        / Requests whose path starts with `chemin` get this response.
        """
        parametres = urllib.parse.urlencode(
            {
                "chemin": chemin,
                "statut": statut,
                "corps": corps,
                "type": type_de_contenu,
            }
        )
        self.regler_le_banc(f"/__banc__/forcer?{parametres}")

    def journal_des_requetes(self):
        """Les requêtes relayées au serveur. / The requests relayed to the server."""
        return self.regler_le_banc("/__banc__/journal")

    def effacer_le_journal_des_requetes(self):
        self.regler_le_banc("/__banc__/journal?effacer=1")

    def requetes_vers(self, chemin, methode="POST"):
        """Requêtes relayées dont l'adresse contient ce chemin. / Relayed requests to a path."""
        requetes_trouvees = []
        for requete in self.journal_des_requetes():
            if requete["methode"] == methode and chemin in requete["url"]:
                requetes_trouvees.append(requete)
        return requetes_trouvees

    # --- Réglages de l'onglet (simulation) / Tab settings (simulation) ---

    def passer_en_mode_avion(self):
        """
        Le téléphone n'a plus de réseau : navigator.onLine devient faux, l'événement
        « offline » part, chaque requête échoue (-3). Les pages se chargent quand même,
        comme les fichiers locaux du téléphone. Le réglage reste quand l'app change de page.
        / Airplane mode: onLine false, « offline » event, requests fail; pages still load.
        """
        self.page.evaluate("() => window.simulerModeAvion(true)")

    def quitter_le_mode_avion(self):
        """Le réseau revient : l'événement « online » part. / Network back: « online » event."""
        self.page.evaluate("() => window.simulerModeAvion(false)")

    def refuser_la_camera(self):
        """Permission caméra refusée, pour cet onglet. / Camera permission denied."""
        self.page.evaluate("() => window.simulerCameraRefusee(true)")

    # --- Navigation / Navigation ---

    def ouvrir(self, nom_de_la_page):
        self.page.goto(f"{self.adresse_du_banc}/{nom_de_la_page}")

    def appairer(self, url_d_appairage):
        """
        Appaire l'app avec le QR d'appairage de l'admin, comme le portier :
        page d'appairage, bouton « Scanner le QR d'appairage », QR présenté à la caméra.
        L'app ouvre ensuite la liste des événements.
        / Pairs the app with the admin's pairing QR, like the door staff.
        """
        self.presenter_le_qr_d_appairage(url_d_appairage)
        self.page.wait_for_url("**/events.html", timeout=15_000)

    def presenter_le_qr_d_appairage(self, url_d_appairage):
        """Page d'appairage, bouton, QR présenté. / Pairing page, button, QR presented."""
        self.ouvrir("pairing.html")
        self.page.locator("#startPairing").click()
        self.presenter_un_qr(url_d_appairage)

    def choisir_l_evenement(self, nom_de_l_evenement):
        """Touche l'événement dans la liste, puis attend l'écran de scan. / Picks the event."""
        ligne_de_l_evenement = self.page.locator(
            "#events-list li", has_text=nom_de_l_evenement
        )
        ligne_de_l_evenement.click(timeout=15_000)
        self.page.wait_for_url("**/scanner.html", timeout=15_000)

    def demarrer_le_scan(self):
        """
        Touche « Lancer le scan » s'il est affiché, puis attend que l'app attende un QR.
        / Taps « Lancer le scan » when shown, then waits for a pending scan.
        """
        bouton_lancer_le_scan = self.page.locator("#startScan")
        if bouton_lancer_le_scan.is_visible():
            bouton_lancer_le_scan.click()
        self.attendre_que_l_app_attende_un_qr()

    def ouvrir_le_scanner_de_l_evenement(self, donnees):
        """Appairage, choix de l'événement de test, scan lancé. / Pair, pick, start scanning."""
        self.appairer(donnees.url_d_appairage)
        self.choisir_l_evenement(donnees.nom_de_l_evenement)
        self.demarrer_le_scan()

    def ouvrir_la_liste_des_billets(self):
        """Le bouton « Liste des billets » de l'écran de scan. / The ticket list button."""
        self.page.locator(SELECTEUR_BOUTON_LISTE_DES_BILLETS).first.click()
        self.page.wait_for_url("**/list.html", timeout=15_000)

    def valider_le_billet_de_la_ligne(self, ligne_du_billet):
        """
        Touche « Valider » sur une ligne de la liste des billets. Si l'app demande une
        confirmation dans la ligne (maquette 09-billets.html, U4), la confirme.
        / Taps « Valider » on a list row, then confirms in the row if the app asks.
        """
        ligne_du_billet.get_by_role("button", name="Valider").first.click(
            timeout=15_000
        )
        bouton_de_confirmation = ligne_du_billet.locator('[data-testid$="-confirmer"]')
        try:
            bouton_de_confirmation.click(timeout=1_500)
        except PlaywrightTimeoutError:
            # Pas de confirmation dans la ligne : la validation est déjà partie.
            # / No in-row confirmation: validation already sent.
            pass

    # --- Écran de retour du scan / Scan feedback screen ---

    def ecran_de_retour(self):
        return self.page.locator(SELECTEUR_ECRAN_DE_RETOUR)

    def titre_du_retour(self):
        return self.page.locator(SELECTEUR_TITRE_DU_RETOUR)

    def details_du_retour(self):
        return self.page.locator(SELECTEUR_DETAILS_DU_RETOUR)

    def attendre_l_ecran_de_retour(self):
        expect(self.ecran_de_retour()).to_be_visible(timeout=15_000)

    def toucher_l_ecran_de_retour(self):
        self.ecran_de_retour().click()

    # --- Scanner simulé / Simulated scanner ---

    def attendre_que_l_app_attende_un_qr(self, delai_ms=10_000):
        """
        Attend qu'un QRScanner.scan() soit en cours (la caméra « regarde »).
        / Waits until a QRScanner.scan() is pending.
        """
        self.page.wait_for_function(
            "() => window.bancScanEnAttente && window.bancScanEnAttente()",
            timeout=delai_ms,
        )

    def l_app_attend_un_qr(self):
        return self.page.evaluate("() => window.bancScanEnAttente()")

    def presenter_un_qr(self, contenu_du_qr):
        """
        Présente un QR à la caméra simulée. Échoue si l'app n'attend pas de QR.
        / Presents a QR to the simulated camera. Fails if no scan is pending.
        """
        self.attendre_que_l_app_attende_un_qr()
        qr_lu_par_l_app = self.page.evaluate(
            "(contenu) => window.simulerScanQr(contenu)", contenu_du_qr
        )
        assert qr_lu_par_l_app, "Le QR a été ignoré : l'app n'attendait pas de QR."

    def presenter_en_continu(self, contenu_du_qr, secondes):
        """
        Le QR reste devant la caméra pendant `secondes`, lu de nouveau à chaque scan
        relancé (comme le décodeur ZXing). Rend le nombre de lectures.
        / The QR stays in front of the camera; returns how many times it was read.
        """
        return self.page.evaluate(
            "([contenu, secondes]) => window.simulerQrEnContinu(contenu, secondes)",
            [contenu_du_qr, secondes],
        )

    def journal_du_scanner(self):
        """
        Les appels faits au QRScanner (prepare, scan, destroy…), sur toutes les pages
        de l'onglet. / QRScanner calls log, across the tab's pages.
        """
        return self.page.evaluate("() => window.bancJournalQrScanner()")

    def lire_les_billets_hors_ligne(self):
        """
        Les billets gardés hors ligne par l'app, lus par sa propre fonction
        (scan-app/scan-app/www/js/db.js, lireLesBilletsHorsLigne).
        / The app's offline tickets, read with its own db.js function.
        """
        return self.page.evaluate("() => lireLesBilletsHorsLigne()")

    def valeur_xss_de_la_page(self):
        """
        Valeur de window.__xss : 1 si un prénom ou un nom piégé a été inséré comme du HTML.
        / window.__xss: 1 if a trapped name was inserted as HTML.
        """
        return self.page.evaluate("() => window.__xss")


@pytest.fixture
def banc(page, serveur_du_banc):
    """
    La page de l'app Scan sur le banc, banc remis à zéro avant et après le test.
    / The Scan app page on the bench, bench reset before and after the test.

    Les fenêtres alert() / confirm() de l'app sont acceptées, et leur texte gardé dans
    banc.messages_des_fenetres (sans écouteur, Playwright les refuse : un confirm()
    rendrait faux).
    / Dialogs are accepted and their text kept.
    """
    banc_de_l_app = BancDeLAppScan(page, serveur_du_banc)
    banc_de_l_app.reinitialiser_le_banc()

    def accepter_la_fenetre(fenetre):
        banc_de_l_app.messages_des_fenetres.append(fenetre.message)
        fenetre.accept()

    page.on("dialog", accepter_la_fenetre)

    # Mode supervision (make e2e-visible) : Chromium tourne sur l'HOTE et ne voit pas le
    # localhost du conteneur, où tourne le banc. Les requêtes vers le banc sont alors
    # faites par ce processus Python (dans le conteneur), puis rendues au navigateur.
    # / Supervision mode: the browser runs on the host; bench requests are fetched here.
    if os.environ.get("E2E_NAVIGATEUR_DISTANT"):
        page.context.route(f"{serveur_du_banc}/**", relayer_depuis_le_conteneur)

    yield banc_de_l_app

    banc_de_l_app.reinitialiser_le_banc()


@pytest.fixture
def billetterie_du_banc(django_db_blocker, banc, request):
    """
    Crée, dans le lieu « lespass » de la base de dev, tout ce qu'il faut pour scanner :
    / Creates everything needed to scan, in the dev « lespass » venue:

    - un événement publié qui commence dans une heure, avec deux tarifs (le second porte
      une instruction au scan) ;
    - une réservation avec : deux billets valides, un billet annulé, un billet au tarif
      avec instruction, un billet au prénom piégé (XSS) ;
    - un autre événement (son nom est piégé aussi) avec un billet valide ;
    - un appareil Scan pas encore appairé, son URL d'appairage, et une URL expirée.

    Chaque test a ses propres données : un billet scanné par un test ne gêne pas les
    autres. Tout est supprimé à la fin du test, même si la création a échoué.
    / Each test gets its own data, always deleted afterwards.

    Avant le nettoyage, la page part sur about:blank : l'app ne doit plus envoyer de
    requête (synchro, compteur) pendant qu'on supprime ses billets. Si le test a échoué,
    la page de l'app est d'abord capturée dans tests/e2e/artefacts/ (suffixe __app),
    car la capture de la fixture `page` ne verra plus que la page blanche.
    / Before cleanup the page goes to about:blank; on failure the app page is captured first.
    """
    identifiant = uuid_module.uuid4().hex[:8]
    try:
        with AccesALaBaseDuLieu(django_db_blocker):
            donnees = creer_la_billetterie(identifiant)
        yield donnees
    finally:
        rapport_du_test = getattr(request.node, "rep_call", None)
        if rapport_du_test is not None and rapport_du_test.failed:
            _capturer_la_page_en_echec(banc.page, f"{request.node.nodeid}__app")
        banc.page.goto("about:blank")
        with AccesALaBaseDuLieu(django_db_blocker):
            supprimer_les_donnees_du_test(identifiant)


def relayer_depuis_le_conteneur(route):
    """
    Fait la requête du navigateur depuis le conteneur, et rend la réponse au navigateur.
    Seulement en mode supervision (navigateur sur l'hôte).
    / Performs the browser's request from the container. Supervision mode only.

    ATTENTION : pendant un délai simulé (ralentir_le_serveur), ce relais bloque le test.
    / A simulated delay blocks the test thread here.
    """
    requete = route.request
    requete_python = urllib.request.Request(
        requete.url,
        data=requete.post_data_buffer,
        headers=requete.headers,
        method=requete.method,
    )
    try:
        with urllib.request.urlopen(requete_python, timeout=30) as reponse:
            statut = reponse.status
            entetes = dict(reponse.headers)
            corps = reponse.read()
    except urllib.error.HTTPError as erreur_http:
        statut = erreur_http.code
        entetes = dict(erreur_http.headers)
        corps = erreur_http.read()
    try:
        route.fulfill(status=statut, headers=entetes, body=corps)
    except Exception:
        # La page a abandonné la requête (délai de l'app dépassé) : rien à rendre.
        # / The page aborted the request (app timeout): nothing to return.
        pass
