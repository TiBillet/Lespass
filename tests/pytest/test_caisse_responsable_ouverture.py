"""
Ouverture de la caisse V2 par un responsable de caisse : badge, liste, session.
/ LaBoutik V2 register opening by a register manager: badge, list, session.

LOCALISATION : tests/pytest/test_caisse_responsable_ouverture.py

Ce qui est vérifié :
- l'URL de redirection après l'ouverture ne porte AUCUN tag de carte ;
- l'ouverture par la liste pose le responsable dans la session, et le serveur la
  refuse quand l'option `ouverture_sans_carte` est décochée ;
- un terminal (TermUser) sans responsable dans la session est renvoyé vers l'écran
  d'ouverture, et ne paie rien ;
- les droits viennent du responsable de la session, pas d'un paramètre envoyé ;
- l'opérateur enregistré est le compte du responsable ;
- la reprise des anciennes cartes primaires (migration 0006).

Spec : TECH_DOC/SESSIONS/RESPONSABLE_CAISSE/CHANTIER-01-ouverture-sans-carte.md
"""

import html
import importlib
import uuid
from types import SimpleNamespace
from unittest import mock

import pytest
from django.apps import apps as registre_des_applications
from django_tenants.utils import tenant_context

from AuthBillet.models import TibilletUser
from fabriques_panier import client_connecte, configuration_modifiee, creer_utilisateur
from fabriques_responsable_caisse import (
    creer_un_responsable_de_caisse,
    ouvrir_la_caisse_en_session,
)
from laboutik.models import (
    CartePrimaire,
    LaboutikConfiguration,
    PointDeVente,
    ResponsableCaisse,
)
from laboutik.session_caisse import CLE_SESSION_RESPONSABLE
from QrcodeCashless.models import CarteCashless

pytestmark = pytest.mark.django_db

URL_DE_L_ECRAN_D_OUVERTURE = "/laboutik/caisse/"
URL_DU_BADGE = "/laboutik/caisse/carte_primaire/"
URL_DE_LA_LISTE = "/laboutik/caisse/liste_responsables/"
URL_DE_L_OUVERTURE_PAR_LA_LISTE = "/laboutik/caisse/ouvrir_par_responsable/"
URL_DU_POINT_DE_VENTE = "/laboutik/caisse/point_de_vente/"
URL_DES_MOYENS_DE_PAIEMENT = "/laboutik/paiement/moyens_paiement/"


@pytest.fixture
def lieu(tenant):
    """
    Le lieu `lespass`, module caisse allumé EN MÉMOIRE (jamais sauvé : le cache de
    la Configuration est partagé avec le serveur live).
    / The `lespass` venue, register module on in memory only.
    """
    with tenant_context(tenant):
        with configuration_modifiee(module_caisse=True, module_monnaie_locale=True):
            yield SimpleNamespace(tenant=tenant)


@pytest.fixture
def ancien_fedow_qui_confirme_les_cartes():
    """
    L'ancien Fedow simulé : lieu relié, toute carte est primaire, et la déclaration
    d'une carte réussit. Aucun envoi réseau réel.
    / Faked old Fedow: linked venue, every card is primary, declaration succeeds.
    """
    from fedow_connect.fedow_api import NFCcardFedow
    from fedow_connect.models import FedowConfig

    def faux_retrieve(self, tag_id, timeout=30):
        return {"first_tag_id": tag_id, "is_primary": True}

    def faux_set_primary(self, tag_id, delete=False):
        return True

    with mock.patch.object(FedowConfig, "can_fedow", return_value=True):
        with mock.patch.object(NFCcardFedow, "retrieve", new=faux_retrieve):
            with mock.patch.object(NFCcardFedow, "set_primary", new=faux_set_primary):
                yield


def creer_un_point_de_vente_visible():
    """
    Un point de vente VISIBLE : l'ouverture redirige vers le premier point de vente
    visible du responsable. Il disparaît au rollback de fin de test (django_db).
    / A VISIBLE point of sale, rolled back at the end of the test.
    """
    return PointDeVente.objects.create(
        name=f"TEST_responsable comptoir {uuid.uuid4().hex[:6]}",
        comportement=PointDeVente.DIRECT,
        service_direct=True,
        accepte_especes=True,
        hidden=False,
        poid_liste=0,
    )


def creer_un_terminal_connecte(lieu, langue="en"):
    """
    Un terminal LaBoutik appairé (TermUser) du lieu, connecté par session.
    `langue` part dans l'en-tête Accept-Language (voir client_connecte) : un test qui
    lit un message français passe langue="fr".
    / A paired LaBoutik terminal of the venue, logged in by session. A test reading
    a French message passes langue="fr".
    """
    identifiant = uuid.uuid4().hex[:8]
    terminal = TibilletUser.objects.create(
        email=f"terminal-{identifiant}@terminals.local",
        username=f"terminal-{identifiant}@terminals.local",
        espece=TibilletUser.TYPE_TERM,
        terminal_role=TibilletUser.ROLE_LABOUTIK,
        client_source=lieu.tenant,
        is_active=True,
    )
    return client_connecte(terminal, langue=langue)


# --------------------------------------------------------------------------
# Ouverture par badge
# --------------------------------------------------------------------------


def test_le_badge_ouvre_la_caisse_sans_tag_dans_l_url(
    lieu, ancien_fedow_qui_confirme_les_cartes
):
    """Le badge pose le responsable en session ; l'URL de redirection ne porte aucun tag.
    / The badge sets the manager in session; the redirect URL carries no tag."""
    point_de_vente = creer_un_point_de_vente_visible()
    responsable = creer_un_responsable_de_caisse(points_de_vente=[point_de_vente])
    tag_de_la_carte = responsable.carte_primaire().tag_id
    client_du_terminal = creer_un_terminal_connecte(lieu)

    reponse = client_du_terminal.post(URL_DU_BADGE, {"tag_id": tag_de_la_carte})

    adresse_de_redirection = reponse.headers.get("HX-Redirect", "")
    assert f"uuid_pv={point_de_vente.uuid}" in adresse_de_redirection
    assert tag_de_la_carte not in adresse_de_redirection
    assert "tag_id_cm" not in adresse_de_redirection
    assert client_du_terminal.session[CLE_SESSION_RESPONSABLE] == str(responsable.uuid)


def test_une_carte_sans_responsable_est_refusee(
    lieu, ancien_fedow_qui_confirme_les_cartes
):
    """La carte d'un compte qui n'est pas responsable n'ouvre rien.
    / A card whose account is not a manager opens nothing."""
    compte_ordinaire = creer_utilisateur(prenom="Client", nom="Ordinaire")
    identifiant = uuid.uuid4().hex[:8].upper()
    CarteCashless.objects.create(
        tag_id=identifiant,
        number=identifiant,
        uuid=uuid.uuid4(),
        user=compte_ordinaire,
    )
    client_du_terminal = creer_un_terminal_connecte(lieu)

    reponse = client_du_terminal.post(URL_DU_BADGE, {"tag_id": identifiant})

    assert "HX-Redirect" not in reponse.headers
    assert CLE_SESSION_RESPONSABLE not in client_du_terminal.session


def test_une_ancienne_carte_primaire_sans_responsable_demande_d_en_creer_un(
    lieu, ancien_fedow_qui_confirme_les_cartes
):
    """Une ancienne carte primaire sans compte n'a pas de responsable : la caisse
    reste fermée et demande d'en créer un dans l'administration.
    / An old primary card without a manager: register stays closed, asks to create one."""
    identifiant = uuid.uuid4().hex[:8].upper()
    carte_sans_compte = CarteCashless.objects.create(
        tag_id=identifiant, number=identifiant, uuid=uuid.uuid4()
    )
    CartePrimaire.objects.create(carte=carte_sans_compte)
    # Le test lit le message français : la réponse doit être en français.
    # / The test reads the French message.
    client_du_terminal = creer_un_terminal_connecte(lieu, langue="fr")

    reponse = client_du_terminal.post(URL_DU_BADGE, {"tag_id": identifiant})

    assert "HX-Redirect" not in reponse.headers
    assert CLE_SESSION_RESPONSABLE not in client_du_terminal.session
    contenu_de_l_ecran = html.unescape(reponse.content.decode())
    assert "Carte primaire mais non liée à un responsable." in contenu_de_l_ecran
    assert "Merci de créer un responsable dans l'administration." in contenu_de_l_ecran


# --------------------------------------------------------------------------
# L'écran d'ouverture n'est pas public
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "methode, url_de_l_ecran_d_ouverture",
    [
        ("get", URL_DE_L_ECRAN_D_OUVERTURE),
        ("get", URL_DE_LA_LISTE),
        ("post", URL_DU_BADGE),
        ("post", URL_DE_L_OUVERTURE_PAR_LA_LISTE),
    ],
)
@pytest.mark.parametrize("profil", ["anonyme", "utilisateur_non_admin"])
def test_l_ecran_d_ouverture_est_refuse_a_un_anonyme_et_a_un_utilisateur_non_admin(
    lieu, profil, methode, url_de_l_ecran_d_ouverture
):
    """Seuls un terminal appairé, un admin du lieu ou une clé API passent
    (HasLaBoutikTerminalAccess). Un visiteur anonyme ou un client connecté du lieu
    reçoit un 403 sur les 4 routes de l'écran d'ouverture, et aucune caisse n'est
    ouverte dans sa session.
    / Only a paired terminal, a venue admin or an API key get in: an anonymous
    visitor or a logged-in customer gets 403 on the 4 opening-screen routes."""
    responsable = creer_un_responsable_de_caisse()
    if profil == "anonyme":
        client_du_visiteur = client_connecte()
    else:
        client_du_visiteur = client_connecte(creer_utilisateur(prenom="Client", nom="Du Lieu"))

    donnees = {"tag_id": responsable.carte_primaire().tag_id, "responsable_uuid": str(responsable.uuid)}
    reponse = getattr(client_du_visiteur, methode)(url_de_l_ecran_d_ouverture, donnees)

    assert reponse.status_code == 403
    assert CLE_SESSION_RESPONSABLE not in client_du_visiteur.session


# --------------------------------------------------------------------------
# Ouverture par la liste
# --------------------------------------------------------------------------


def test_la_liste_ouvre_la_caisse_pour_le_responsable_choisi(
    lieu, ancien_fedow_qui_confirme_les_cartes
):
    """Choisir un nom dans la liste pose ce responsable en session.
    / Picking a name in the list sets this manager in session."""
    point_de_vente = creer_un_point_de_vente_visible()
    responsable = creer_un_responsable_de_caisse(points_de_vente=[point_de_vente])
    client_du_terminal = creer_un_terminal_connecte(lieu)

    reponse = client_du_terminal.post(
        URL_DE_L_OUVERTURE_PAR_LA_LISTE, {"responsable_uuid": str(responsable.uuid)}
    )

    assert f"uuid_pv={point_de_vente.uuid}" in reponse.headers.get("HX-Redirect", "")
    assert client_du_terminal.session[CLE_SESSION_RESPONSABLE] == str(responsable.uuid)


def test_la_liste_affiche_les_noms_des_responsables(lieu):
    """Le partiel de la liste montre un bouton par responsable.
    / The list partial shows one button per manager."""
    responsable = creer_un_responsable_de_caisse()
    client_du_terminal = creer_un_terminal_connecte(lieu)

    reponse = client_du_terminal.get(URL_DE_LA_LISTE)

    assert reponse.status_code == 200
    assert f"caisse-btn-responsable-{responsable.uuid}" in reponse.content.decode()


def test_un_responsable_carte_nfc_uniquement_n_ouvre_pas_par_la_liste(lieu):
    """« Ouverture par carte NFC uniquement » : absent de la liste, et un POST forcé
    n'ouvre pas la caisse.
    / "NFC card only": not listed, and a forced POST does not open the register."""
    point_de_vente = creer_un_point_de_vente_visible()
    responsable = creer_un_responsable_de_caisse(points_de_vente=[point_de_vente])
    responsable.carte_nfc_obligatoire = True
    responsable.save(update_fields=["carte_nfc_obligatoire"])
    client_du_terminal = creer_un_terminal_connecte(lieu)

    reponse_de_la_liste = client_du_terminal.get(URL_DE_LA_LISTE)
    reponse_du_post_force = client_du_terminal.post(
        URL_DE_L_OUVERTURE_PAR_LA_LISTE, {"responsable_uuid": str(responsable.uuid)}
    )

    assert f"caisse-btn-responsable-{responsable.uuid}" not in reponse_de_la_liste.content.decode()
    assert "HX-Redirect" not in reponse_du_post_force.headers
    assert CLE_SESSION_RESPONSABLE not in client_du_terminal.session


def test_un_responsable_en_mode_recharge_n_ouvre_pas_par_la_liste(lieu):
    """Mode recharge : la recharge crée de l'argent, elle exige la carte posée.
    Absent de la liste, et un POST forcé n'ouvre pas la caisse.
    / Top-up mode: not listed, and a forced POST does not open the register."""
    point_de_vente = creer_un_point_de_vente_visible()
    responsable = creer_un_responsable_de_caisse(
        points_de_vente=[point_de_vente], mode_recharge=True
    )
    client_du_terminal = creer_un_terminal_connecte(lieu)

    reponse_de_la_liste = client_du_terminal.get(URL_DE_LA_LISTE)
    reponse_du_post_force = client_du_terminal.post(
        URL_DE_L_OUVERTURE_PAR_LA_LISTE, {"responsable_uuid": str(responsable.uuid)}
    )

    assert f"caisse-btn-responsable-{responsable.uuid}" not in reponse_de_la_liste.content.decode()
    assert "HX-Redirect" not in reponse_du_post_force.headers
    assert CLE_SESSION_RESPONSABLE not in client_du_terminal.session


def test_l_ouverture_par_la_liste_est_refusee_si_l_option_est_decochee(lieu):
    """Option décochée : le serveur refuse la liste ET l'ouverture, même par un POST forcé.
    / Option off: the server refuses the list AND the opening, even a forced POST."""
    point_de_vente = creer_un_point_de_vente_visible()
    responsable = creer_un_responsable_de_caisse(points_de_vente=[point_de_vente])
    client_du_terminal = creer_un_terminal_connecte(lieu)

    # Option décochée EN MÉMOIRE : get_solo() est mis en cache (SOLO_CACHE), une
    # sauvegarde survivrait au rollback du test.
    # / Option off in memory: get_solo() is cached, a save would outlive the rollback.
    configuration_option_decochee = SimpleNamespace(ouverture_sans_carte=False)
    with mock.patch.object(
        LaboutikConfiguration, "get_solo", return_value=configuration_option_decochee
    ):
        reponse_de_la_liste = client_du_terminal.get(URL_DE_LA_LISTE)
        reponse_de_l_ouverture = client_du_terminal.post(
            URL_DE_L_OUVERTURE_PAR_LA_LISTE, {"responsable_uuid": str(responsable.uuid)}
        )

    assert reponse_de_la_liste.status_code == 403
    assert reponse_de_l_ouverture.status_code == 403
    assert CLE_SESSION_RESPONSABLE not in client_du_terminal.session


def test_l_ecran_d_ouverture_ferme_la_session_de_caisse(lieu):
    """Revenir sur l'écran d'ouverture oublie le responsable.
    / Back on the opening screen, the manager is forgotten."""
    responsable = creer_un_responsable_de_caisse()
    client_du_terminal = creer_un_terminal_connecte(lieu)
    ouvrir_la_caisse_en_session(client_du_terminal, responsable)

    client_du_terminal.get(URL_DE_L_ECRAN_D_OUVERTURE)

    assert CLE_SESSION_RESPONSABLE not in client_du_terminal.session


# --------------------------------------------------------------------------
# Un terminal sans responsable ne fait rien
# --------------------------------------------------------------------------


def test_un_terminal_sans_responsable_est_renvoye_vers_l_ouverture(lieu):
    """Point de vente demandé sans responsable : redirection vers l'écran d'ouverture.
    / POS asked without a manager: redirect to the opening screen."""
    point_de_vente = creer_un_point_de_vente_visible()
    client_du_terminal = creer_un_terminal_connecte(lieu)

    reponse = client_du_terminal.get(
        URL_DU_POINT_DE_VENTE,
        {"uuid_pv": str(point_de_vente.uuid), "type_app": "cordova"},
    )

    assert reponse.status_code == 302
    assert reponse["Location"].startswith(URL_DE_L_ECRAN_D_OUVERTURE)
    assert "type_app=cordova" in reponse["Location"]


def test_un_terminal_sans_responsable_ne_peut_pas_preparer_un_paiement(lieu):
    """Requête htmx de paiement sans responsable : HX-Redirect vers l'ouverture.
    / htmx payment request without a manager: HX-Redirect to the opening screen."""
    point_de_vente = creer_un_point_de_vente_visible()
    client_du_terminal = creer_un_terminal_connecte(lieu)

    reponse = client_du_terminal.post(
        URL_DES_MOYENS_DE_PAIEMENT,
        {"uuid_pv": str(point_de_vente.uuid)},
        HTTP_HX_REQUEST="true",
    )

    assert reponse.headers.get("HX-Redirect", "").startswith(URL_DE_L_ECRAN_D_OUVERTURE)


@pytest.mark.parametrize(
    "url_du_bouton",
    [
        "/laboutik/commande/ajouter_a_la_table/",
        "/laboutik/commande/reimprimer/",
        "/laboutik/pause/mettre_en_pause/",
        "/laboutik/pause/supprimer/",
    ],
)
def test_un_bouton_de_table_ou_de_pause_sans_responsable_renvoie_vers_l_ouverture(
    lieu, url_du_bouton
):
    """
    Sans responsable dans la session (deploiement en plein service, session perdue),
    les boutons de table et de pause renvoient vers l'ecran d'ouverture. Sans ce
    renvoi, DRF repond un 403 que htmx n'affiche pas : le bouton ne fait rien.
    / Without a manager, table and pause buttons redirect to the opening screen
    instead of a silent 403.
    """
    point_de_vente = creer_un_point_de_vente_visible()
    client_du_terminal = creer_un_terminal_connecte(lieu)

    reponse = client_du_terminal.post(
        url_du_bouton,
        {"uuid_pv": str(point_de_vente.uuid)},
        HTTP_HX_REQUEST="true",
    )

    assert reponse.headers.get("HX-Redirect", "").startswith(URL_DE_L_ECRAN_D_OUVERTURE)


def test_chaque_viewset_qui_exige_un_responsable_renvoie_vers_l_ouverture():
    """
    Un ViewSet de la caisse qui exige HasResponsableCaisseEnSession doit avoir son
    propre handle_exception : sinon ses boutons restent muets quand la session n'a
    plus de responsable. Ce test echoue des qu'un nouveau ViewSet l'oublie.
    / Every POS ViewSet requiring a manager must define handle_exception.
    """
    import inspect

    from rest_framework import viewsets

    from laboutik import views as vues_de_la_caisse
    from laboutik.permissions import HasResponsableCaisseEnSession

    viewsets_sans_renvoi = []
    for nom_de_la_classe, classe in inspect.getmembers(vues_de_la_caisse, inspect.isclass):
        est_un_viewset_de_la_caisse = (
            issubclass(classe, viewsets.ViewSet)
            and classe.__module__ == vues_de_la_caisse.__name__
        )
        if not est_un_viewset_de_la_caisse:
            continue
        exige_un_responsable = HasResponsableCaisseEnSession in classe.permission_classes
        a_son_handle_exception = "handle_exception" in vars(classe)
        if exige_un_responsable and not a_son_handle_exception:
            viewsets_sans_renvoi.append(nom_de_la_classe)

    assert viewsets_sans_renvoi == []


def test_un_admin_du_lieu_sans_responsable_est_renvoye_vers_l_ouverture(lieu):
    """Un admin du lieu n'a pas de passe-droit : sans responsable dans sa session, il
    est renvoyé vers l'écran d'ouverture, comme un terminal.
    / A venue admin without a manager in session is sent to the opening screen."""
    point_de_vente = creer_un_point_de_vente_visible()
    admin_du_lieu = creer_utilisateur(prenom="Admin", nom="Du Lieu")
    admin_du_lieu.client_admin.add(lieu.tenant)
    client_de_l_admin = client_connecte(admin_du_lieu)

    reponse_du_point_de_vente = client_de_l_admin.get(
        URL_DU_POINT_DE_VENTE, {"uuid_pv": str(point_de_vente.uuid)}
    )
    reponse_du_paiement = client_de_l_admin.post(
        URL_DES_MOYENS_DE_PAIEMENT,
        {"uuid_pv": str(point_de_vente.uuid)},
        HTTP_HX_REQUEST="true",
    )

    assert reponse_du_point_de_vente.status_code == 302
    assert reponse_du_point_de_vente["Location"].startswith(URL_DE_L_ECRAN_D_OUVERTURE)
    assert reponse_du_paiement.headers.get("HX-Redirect", "").startswith(
        URL_DE_L_ECRAN_D_OUVERTURE
    )


def test_un_responsable_n_ouvre_pas_un_point_de_vente_qui_n_est_pas_le_sien(lieu):
    """Le point de vente demandé doit être dans la liste du responsable de la session.
    / The requested POS must belong to the session manager."""
    point_de_vente_du_responsable = creer_un_point_de_vente_visible()
    autre_point_de_vente = creer_un_point_de_vente_visible()
    responsable = creer_un_responsable_de_caisse(
        points_de_vente=[point_de_vente_du_responsable]
    )
    client_du_terminal = creer_un_terminal_connecte(lieu)
    ouvrir_la_caisse_en_session(client_du_terminal, responsable)

    reponse = client_du_terminal.get(
        URL_DU_POINT_DE_VENTE, {"uuid_pv": str(autre_point_de_vente.uuid)}
    )

    assert reponse.status_code == 403


def test_un_tag_envoye_par_le_navigateur_ne_donne_aucun_droit(lieu):
    """Un ancien paramètre `tag_id_cm` d'un gérant est ignoré : les droits viennent de
    la session. Le responsable non gérant n'a pas la tuile OFFRIR.
    / A manager tag sent by the browser is ignored: rights come from the session."""
    point_de_vente = creer_un_point_de_vente_visible()
    responsable_non_gerant = creer_un_responsable_de_caisse(
        points_de_vente=[point_de_vente]
    )
    gerant = creer_un_responsable_de_caisse(
        points_de_vente=[point_de_vente], edit_mode=True
    )
    client_du_terminal = creer_un_terminal_connecte(lieu)
    ouvrir_la_caisse_en_session(client_du_terminal, responsable_non_gerant)

    reponse = client_du_terminal.get(
        URL_DU_POINT_DE_VENTE,
        {
            "uuid_pv": str(point_de_vente.uuid),
            "tag_id_cm": gerant.carte_primaire().tag_id,
        },
    )

    assert reponse.status_code == 200
    assert reponse.context["state"]["mode_gerant"] is False
    assert reponse.context["card"]["mode_gerant"] is False


# --------------------------------------------------------------------------
# Opérateur et carte qui signe
# --------------------------------------------------------------------------


def test_l_operateur_est_le_compte_du_responsable_et_non_le_terminal(lieu):
    """`_operateur_de_la_caisse` rend le compte du responsable de la session.
    / The operator is the session manager's account, not the terminal."""
    from django.test import RequestFactory

    from laboutik.views import _operateur_de_la_caisse

    responsable = creer_un_responsable_de_caisse()
    terminal = TibilletUser(
        email="terminal-memoire@terminals.local", espece=TibilletUser.TYPE_TERM
    )
    requete = RequestFactory().get("/")
    requete.user = terminal
    requete.session = {CLE_SESSION_RESPONSABLE: str(responsable.uuid)}

    assert _operateur_de_la_caisse(requete) == responsable.user


def test_la_carte_qui_signe_est_celle_du_plus_ancien_responsable_sans_carte_en_session(
    lieu,
):
    """Caisse ouverte par la liste, responsable sans carte : la carte du plus ancien
    responsable qui en a une signe (même règle que la tireuse).
    / Manager without a card: the oldest manager's card signs."""
    from django.test import RequestFactory

    from laboutik.views import _tag_de_la_carte_qui_signe

    ResponsableCaisse.objects.all().delete()
    plus_ancien_avec_carte = creer_un_responsable_de_caisse()
    responsable_sans_carte = creer_un_responsable_de_caisse(avec_carte=False)
    requete = RequestFactory().get("/")
    requete.session = {CLE_SESSION_RESPONSABLE: str(responsable_sans_carte.uuid)}

    assert (
        _tag_de_la_carte_qui_signe(requete)
        == plus_ancien_avec_carte.carte_primaire().tag_id
    )


# --------------------------------------------------------------------------
# Migration 0006 : reprise des anciennes cartes primaires
# --------------------------------------------------------------------------


def test_la_migration_reprend_les_cartes_d_un_meme_compte_en_un_seul_responsable(lieu):
    """Deux cartes primaires du même compte : un responsable, points de vente
    additionnés, cases en OU. Une carte sans compte n'est pas reprise.
    / Two primary cards of one account: one manager, POS merged, boxes OR-ed."""
    migration_0006 = importlib.import_module(
        "laboutik.migrations.0006_cartes_primaires_vers_responsables"
    )
    ResponsableCaisse.objects.all().delete()
    CartePrimaire.objects.all().delete()

    compte = creer_utilisateur(prenom="Deux", nom="Cartes")
    premier_point_de_vente = creer_un_point_de_vente_visible()
    second_point_de_vente = creer_un_point_de_vente_visible()
    cartes_creees = []
    for _numero in range(3):
        identifiant = uuid.uuid4().hex[:8].upper()
        cartes_creees.append(
            CarteCashless.objects.create(
                tag_id=identifiant, number=identifiant, uuid=uuid.uuid4()
            )
        )
    cartes_creees[0].user = compte
    cartes_creees[0].save()
    cartes_creees[1].user = compte
    cartes_creees[1].save()

    carte_primaire_gerant = CartePrimaire.objects.create(
        carte=cartes_creees[0], edit_mode=True
    )
    carte_primaire_gerant.points_de_vente.add(premier_point_de_vente)
    carte_primaire_recharge = CartePrimaire.objects.create(
        carte=cartes_creees[1], mode_recharge=True
    )
    carte_primaire_recharge.points_de_vente.add(second_point_de_vente)
    CartePrimaire.objects.create(carte=cartes_creees[2])

    migration_0006.reprendre_les_cartes_primaires_en_responsables(
        registre_des_applications, None
    )

    assert ResponsableCaisse.objects.count() == 1
    responsable = ResponsableCaisse.objects.get()
    assert responsable.user == compte
    assert responsable.edit_mode is True
    assert responsable.mode_recharge is True
    assert set(responsable.points_de_vente.all()) == {
        premier_point_de_vente,
        second_point_de_vente,
    }


# --------------------------------------------------------------------------
# Admin : création d'un responsable par email
# --------------------------------------------------------------------------


def test_l_admin_cree_le_responsable_et_son_compte_puis_l_invite(
    lieu, django_capture_on_commit_callbacks
):
    """Ajout par email : compte créé, responsable créé avec ses droits, mail
    d'invitation demandé après le COMMIT (lien vers /connexion/ du lieu).
    / Add by e-mail: account and manager created, invitation e-mail after commit."""
    from django.urls import reverse

    point_de_vente = creer_un_point_de_vente_visible()
    administrateur = creer_utilisateur(prenom="Admin", nom="Lieu")
    administrateur.client_admin.add(lieu.tenant)
    client_de_l_admin = client_connecte(administrateur)
    email_du_nouveau_responsable = f"nouveau-{uuid.uuid4().hex[:8]}@test.local"

    with mock.patch("Administration.admin.laboutik.FedowAPI"):
        with mock.patch(
            "Administration.admin.laboutik.envoyer_l_invitation_au_responsable_de_caisse"
        ) as tache_d_invitation:
            with django_capture_on_commit_callbacks(execute=True):
                reponse = client_de_l_admin.post(
                    reverse("staff_admin:laboutik_responsablecaisse_add"),
                    {
                        "email": email_du_nouveau_responsable,
                        "prenom": "Nina",
                        "nom": "Caisse",
                        "points_de_vente": [str(point_de_vente.uuid)],
                        "edit_mode": "on",
                    },
                )

    assert reponse.status_code == 302, reponse.content.decode()[:2000]
    responsable = ResponsableCaisse.objects.get(user__email=email_du_nouveau_responsable)
    assert responsable.edit_mode is True
    assert responsable.mode_recharge is False
    assert list(responsable.points_de_vente.all()) == [point_de_vente]
    assert responsable.user.first_name == "Nina"
    tache_d_invitation.delay.assert_called_once()
    email_invite, url_de_connexion = tache_d_invitation.delay.call_args.args
    assert email_invite == email_du_nouveau_responsable
    assert url_de_connexion.endswith("/connexion/")


@pytest.mark.parametrize(
    "prenom_du_compte, nom_du_compte, prenom_attendu, nom_attendu",
    [
        (None, None, "Nina", "Caisse"),
        ("", "", "Nina", "Caisse"),
        ("Camille", "", "Camille", "Caisse"),
        ("Camille", "Martin", "Camille", "Martin"),
    ],
)
def test_l_ajout_remplit_seulement_les_noms_qui_manquent_au_compte(
    lieu, prenom_du_compte, nom_du_compte, prenom_attendu, nom_attendu
):
    """Compte existant : le prénom et le nom saisis remplissent les champs vides, et ne
    remplacent jamais un nom déjà connu.
    / Existing account: typed names fill the empty fields, never replace a known name."""
    from django.urls import reverse

    administrateur = creer_utilisateur(prenom="Admin", nom="Lieu")
    administrateur.client_admin.add(lieu.tenant)
    compte_existant = creer_utilisateur(prenom="Provisoire", nom="Provisoire")
    compte_existant.first_name = prenom_du_compte
    compte_existant.last_name = nom_du_compte
    compte_existant.save(update_fields=["first_name", "last_name"])

    with mock.patch("Administration.admin.laboutik.FedowAPI"):
        reponse = client_connecte(administrateur).post(
            reverse("staff_admin:laboutik_responsablecaisse_add"),
            {"email": compte_existant.email, "prenom": "Nina", "nom": "Caisse"},
        )

    assert reponse.status_code == 302, reponse.content.decode()[:2000]
    assert ResponsableCaisse.objects.filter(user=compte_existant).exists()
    compte_existant.refresh_from_db()
    assert compte_existant.first_name == prenom_attendu
    assert compte_existant.last_name == nom_attendu


def test_le_mail_d_invitation_porte_le_lien_de_connexion_du_lieu(lieu):
    """Le gabarit du mail d'invitation se rend, avec le bouton vers la connexion du lieu.
    / The invitation e-mail template renders, with the venue login button."""
    from django.template.loader import render_to_string

    html_du_mail = render_to_string(
        "emails/invitation_responsable_caisse.html",
        {
            "organisation": "Le Lieu Test",
            "url_de_connexion": "https://lieu.test/connexion/",
        },
    )

    assert "https://lieu.test/connexion/" in html_du_mail
    assert "Le Lieu Test" in html_du_mail
