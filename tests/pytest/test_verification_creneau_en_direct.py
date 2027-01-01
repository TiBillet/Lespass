"""
Fiche événement de l'admin : ce qui est déjà prévu s'affiche pendant la saisie des dates.
/ Event admin page: what is already planned shows while the dates are being typed.

LOCALISATION : tests/pytest/test_verification_creneau_en_direct.py

Code testé :
- Administration/verification_creneau.py : la fenêtre à regarder, la recherche ;
- Administration/admin_tenant.py : EventAdmin.verifier_le_creneau (la réponse HTMX),
  l'avertissement à l'enregistrement, et les deux réglages de ConfigurationAdmin.

Les dates sont en 2035 : loin des événements de démo, car la recherche regarde TOUS les
événements du lieu. Chaque test est annulé par une transaction (`django_db`).
/ Dates are in 2035, far from demo events. Each test is rolled back.
"""

import datetime
import html
import re
import zoneinfo

import pytest
from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import RequestFactory
from django.urls import reverse
from django.utils import translation
from django_tenants.utils import tenant_context

from fabriques_panier import (
    client_connecte,
    configuration_modifiee,
    creer_ressource_avec_tarif,
    creer_utilisateur,
)

pytestmark = pytest.mark.django_db

JOUR_DES_TESTS = datetime.date(2035, 3, 5)
JOUR_SAISI = "05/03/2035"
LENDEMAIN_SAISI = "06/03/2035"
PARIS = zoneinfo.ZoneInfo("Europe/Paris")


# --------------------------------------------------------------------------
# Aides / Helpers
# --------------------------------------------------------------------------


@pytest.fixture
def salle(tenant):
    """Une ressource réservable du lieu de test. / A bookable resource of the test venue."""
    with tenant_context(tenant):
        yield creer_ressource_avec_tarif().ressource


def a_l_heure(heure, minute=0, jour=JOUR_DES_TESTS):
    """Un moment du jour des tests, au fuseau du lieu. / A moment of the test day."""
    from BaseBillet.models import Configuration

    fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
    return datetime.datetime.combine(
        jour, datetime.time(heure, minute), tzinfo=fuseau_du_lieu
    )


def creer_evenement(nom, debut, fin=None, **autres_champs):
    from BaseBillet.models import Event

    return Event.objects.create(
        name=nom, datetime=debut, end_datetime=fin, jauge_max=50, **autres_champs
    )


def reserver(ressource, debut, prenom="Ada", nom="Lovelace", **autres_champs):
    """Réserve la ressource une heure. / Books the resource for one hour."""
    from booking.models import Booking

    valeurs = {"status": Booking.FREERES_USERACTIV, **autres_champs}
    return Booking.objects.create(
        resource=ressource,
        user=creer_utilisateur(prenom=prenom, nom=nom),
        start_datetime=debut,
        slot_duration_minutes=60,
        slot_count=1,
        **valeurs,
    )


def reponse_de_la_verification(
    admin_user,
    date="",
    heure="",
    date_fin="",
    heure_fin="",
    ressource="",
    evenement=None,
):
    """
    Appelle la vue comme le fait HTMX. Un client neuf par appel : un client partagé
    redeviendrait anonyme après le premier test (tests/PIEGES.md, 13.10).
    / Calls the view like HTMX does, with a fresh client.
    """
    parametres = {
        "datetime_0": date,
        "datetime_1": heure,
        "end_datetime_0": date_fin,
        "end_datetime_1": heure_fin,
        "ressource_bloquee": ressource,
    }
    if evenement is not None:
        parametres["evenement"] = str(evenement.pk)
    # langue="fr" : la date « 05/03/2035 » se lit jour/mois, et les textes sont en français.
    # / French: day/month order, and French texts.
    reponse = client_connecte(admin_user, langue="fr").get(
        "/admin/BaseBillet/event/verifier-creneau/", parametres
    )
    assert reponse.status_code == 200
    return reponse.content.decode()


def avertissements_a_l_enregistrement(evenement):
    """Les avertissements de l'admin après l'enregistrement. / Warnings after saving."""
    from Administration.admin_tenant import EventAdmin, staff_admin_site
    from BaseBillet.models import Event

    requete = RequestFactory().post("/admin/BaseBillet/event/add/")
    requete.session = {}
    requete._messages = FallbackStorage(requete)
    EventAdmin(Event, staff_admin_site)._avertir_si_le_creneau_est_deja_occupe(
        requete, evenement
    )
    return [str(message) for message in requete._messages]


# --------------------------------------------------------------------------
# 1. La fenêtre à regarder / The window to look at
# --------------------------------------------------------------------------


def fenetre(date="", heure="", date_fin="", heure_fin=""):
    from Administration.verification_creneau import lire_la_fenetre

    with translation.override("fr"):
        return lire_la_fenetre(date, heure, date_fin, heure_fin, PARIS)


def le(jour, mois, heure=0):
    return datetime.datetime(2027, mois, jour, heure, tzinfo=PARIS)


@pytest.mark.parametrize(
    "saisie",
    [
        {},
        {"heure": "20:00"},
        {"date_fin": "12/03/2027", "heure_fin": "23:00"},
        {"date": "32/13/2027"},
        {"date": "12/0"},
    ],
)
def test_sans_date_de_debut_lisible_il_n_y_a_rien_a_verifier(saisie):
    assert fenetre(**saisie) is None


@pytest.mark.parametrize(
    "saisie, debut_attendu, fin_attendue, precision_attendue",
    [
        ({}, le(12, 3), le(13, 3), "jour"),
        ({"heure": "20:00"}, le(12, 3, 20), le(13, 3), "a_partir_de"),
        ({"heure": "00:00"}, le(12, 3), le(13, 3), "a_partir_de"),
        # Une heure illisible compte comme absente. / An unreadable time counts as missing.
        ({"heure": "99:99"}, le(12, 3), le(13, 3), "jour"),
        # Une heure de fin sans date de fin est ignorée. / End time without end date: ignored.
        (
            {"heure": "20:00", "heure_fin": "23:00"},
            le(12, 3, 20),
            le(13, 3),
            "a_partir_de",
        ),
        (
            {"heure": "20:00", "date_fin": "14/03/2027"},
            le(12, 3, 20),
            le(15, 3),
            "periode",
        ),
        ({"date_fin": "14/03/2027"}, le(12, 3), le(15, 3), "periode"),
        (
            {"date_fin": "14/03/2027", "heure_fin": "18:00"},
            le(12, 3),
            le(14, 3, 18),
            "periode",
        ),
        (
            {"heure": "20:00", "date_fin": "12/03/2027", "heure_fin": "23:00"},
            le(12, 3, 20),
            le(12, 3, 23),
            "creneau",
        ),
        (
            {"heure": "20:00", "date_fin": "13/03/2027", "heure_fin": "02:00"},
            le(12, 3, 20),
            le(13, 3, 2),
            "creneau",
        ),
    ],
)
def test_la_fenetre_se_resserre_a_chaque_saisie(
    saisie, debut_attendu, fin_attendue, precision_attendue
):
    fenetre_lue = fenetre(date="12/03/2027", **saisie)

    assert fenetre_lue.debut == debut_attendu
    assert fenetre_lue.fin == fin_attendue
    assert fenetre_lue.precision == precision_attendue
    assert fenetre_lue.fin_avant_le_debut is False


def test_une_fin_avant_le_debut_est_signalee():
    assert (
        fenetre("12/03/2027", "20:00", "12/03/2027", "19:00").fin_avant_le_debut is True
    )
    assert fenetre("12/03/2027", "20:00", "11/03/2027").fin_avant_le_debut is True


def test_le_jour_du_changement_d_heure_dure_23_heures():
    # Comparer en UTC : deux dates du même fuseau se soustraient sans voir le changement.
    # / Compare in UTC: same-zone subtraction ignores the DST shift.
    fenetre_lue = fenetre("28/03/2027")
    duree = fenetre_lue.fin.astimezone(
        datetime.timezone.utc
    ) - fenetre_lue.debut.astimezone(datetime.timezone.utc)
    assert duree == datetime.timedelta(hours=23)


# --------------------------------------------------------------------------
# 2. La réponse HTMX : elle s'affine à chaque saisie
# / The HTMX response narrows as fields are filled
# --------------------------------------------------------------------------


def test_la_date_seule_montre_les_evenements_du_jour(salle, admin_user):
    marche = creer_evenement("TEST marché", a_l_heure(9), a_l_heure(11))
    creer_evenement("TEST veille", a_l_heure(9) - datetime.timedelta(days=1))

    contenu = reponse_de_la_verification(admin_user, JOUR_SAISI)

    assert "Déjà prévu ce jour-là" in contenu
    assert "TEST marché" in contenu
    assert "TEST veille" not in contenu
    # Le lien mène à la fiche, dans un nouvel onglet, avec l'horaire.
    # / The link opens the page in a new tab, with the time slot.
    assert (
        f'href="/admin/BaseBillet/event/{marche.pk}/change/" target="_blank"' in contenu
    )
    assert "09:00 → 11:00" in contenu
    assert "Vous pouvez quand même enregistrer." in contenu


def test_l_heure_de_debut_retire_ce_qui_est_deja_fini(salle, admin_user):
    creer_evenement("TEST marché du matin", a_l_heure(9), a_l_heure(11))
    creer_evenement("TEST déjà commencé", a_l_heure(19), a_l_heure(21))
    creer_evenement("TEST tard le soir", a_l_heure(22), a_l_heure(23))

    contenu = reponse_de_la_verification(admin_user, JOUR_SAISI, "20:00")

    assert "Déjà prévu ce jour-là à partir de 20:00" in contenu
    assert "TEST marché du matin" not in contenu
    assert "TEST déjà commencé" in contenu
    assert "TEST tard le soir" in contenu


def test_la_date_de_fin_va_jusqu_a_la_fin_du_dernier_jour(salle, admin_user):
    lendemain = JOUR_DES_TESTS + datetime.timedelta(days=1)
    surlendemain = JOUR_DES_TESTS + datetime.timedelta(days=2)
    creer_evenement("TEST lendemain soir", a_l_heure(23, jour=lendemain))
    creer_evenement("TEST surlendemain", a_l_heure(9, jour=surlendemain))

    contenu = reponse_de_la_verification(
        admin_user, JOUR_SAISI, "20:00", LENDEMAIN_SAISI
    )

    assert "Déjà prévu sur cette période" in contenu
    assert "TEST lendemain soir" in contenu
    assert "TEST surlendemain" not in contenu


def test_le_creneau_exact_retire_ce_qui_commence_apres(salle, admin_user):
    creer_evenement("TEST pendant", a_l_heure(20, 30), a_l_heure(22))
    creer_evenement("TEST juste après", a_l_heure(21), a_l_heure(23))

    contenu = reponse_de_la_verification(
        admin_user, JOUR_SAISI, "20:00", JOUR_SAISI, "21:00"
    )

    assert "Ce créneau est déjà occupé" in contenu
    assert "TEST pendant" in contenu
    # 21 h finit l'un et commence l'autre : ils se suivent, sans conflit.
    # / Back-to-back slots do not overlap.
    assert "TEST juste après" not in contenu


@pytest.mark.parametrize(
    "saisie, texte_attendu",
    [
        ([JOUR_SAISI], "Rien d'autre de prévu ce jour-là"),
        ([JOUR_SAISI, "20:00"], "Rien d'autre de prévu ce jour-là à partir de 20:00"),
        (
            [JOUR_SAISI, "20:00", LENDEMAIN_SAISI],
            "Rien d'autre de prévu sur cette période",
        ),
        (
            [JOUR_SAISI, "20:00", JOUR_SAISI, "21:00"],
            "Rien d'autre de prévu sur ce créneau",
        ),
    ],
)
def test_une_fenetre_libre_le_dit(salle, admin_user, saisie, texte_attendu):
    # Django échappe l'apostrophe du titre. / Django escapes the title's apostrophe.
    contenu = html.unescape(reponse_de_la_verification(admin_user, *saisie))

    assert texte_attendu in contenu
    assert "Vous pouvez quand même enregistrer." not in contenu


@pytest.mark.parametrize("date", ["", "32/13/2035"])
def test_sans_date_lisible_la_zone_est_vide(salle, admin_user, date):
    assert reponse_de_la_verification(admin_user, date, "20:00").strip() == ""


def test_une_fin_avant_le_debut_affiche_le_message(salle, admin_user):
    creer_evenement("TEST marché", a_l_heure(9), a_l_heure(23))

    contenu = reponse_de_la_verification(
        admin_user, JOUR_SAISI, "20:00", JOUR_SAISI, "19:00"
    )

    assert "La date de fin est avant la date de début." in contenu
    assert "TEST marché" not in contenu


# --------------------------------------------------------------------------
# 3. Ce qui n'est pas signalé / What is not flagged
# --------------------------------------------------------------------------


def test_un_evenement_archive_n_est_pas_signale(salle, admin_user):
    creer_evenement("TEST archivé", a_l_heure(9), a_l_heure(11), archived=True)

    assert "TEST archivé" not in reponse_de_la_verification(admin_user, JOUR_SAISI)


def test_un_evenement_non_publie_est_signale(salle, admin_user):
    creer_evenement("TEST brouillon", a_l_heure(9), a_l_heure(11), published=False)

    assert "TEST brouillon" in reponse_de_la_verification(admin_user, JOUR_SAISI)


def test_la_page_d_ajout_envoie_une_requete_que_la_vue_accepte(salle, admin_user):
    # À la création, l'événement n'a pas d'identifiant. On relit celui que la page envoie
    # vraiment, puis on appelle la vue avec.
    # / On creation the event has no id: read what the page really sends, then use it.
    creer_evenement("TEST marché", a_l_heure(9), a_l_heure(11))
    client = client_connecte(admin_user, langue="fr")
    with configuration_modifiee(verifier_creneau_en_direct=True):
        page = html.unescape(
            client.get("/admin/BaseBillet/event/add/").content.decode()
        )
    identifiant_envoye = re.search(r'{"evenement": "([^"]*)"}', page).group(1)

    reponse = client.get(
        "/admin/BaseBillet/event/verifier-creneau/",
        {"datetime_0": JOUR_SAISI, "evenement": identifiant_envoye},
    )

    assert reponse.status_code == 200
    assert "TEST marché" in reponse.content.decode()


def test_l_evenement_ouvert_ne_signale_ni_lui_ni_sa_famille(salle, admin_user):
    parent = creer_evenement("TEST festival", a_l_heure(8), a_l_heure(23))
    evenement = creer_evenement(
        "TEST concert", a_l_heure(10), a_l_heure(12), parent=parent
    )
    creer_evenement("TEST enfant", a_l_heure(10), a_l_heure(11), parent=evenement)
    creer_evenement("TEST voisin", a_l_heure(10), a_l_heure(11))

    contenu = reponse_de_la_verification(admin_user, JOUR_SAISI, evenement=evenement)

    assert "TEST voisin" in contenu
    assert "TEST concert" not in contenu
    assert "TEST festival" not in contenu
    assert "TEST enfant" not in contenu


def test_une_action_benevole_d_un_autre_evenement_n_est_pas_signalee(salle, admin_user):
    from BaseBillet.models import Event

    marche = creer_evenement("TEST marché", a_l_heure(8), a_l_heure(18))
    buvette = creer_evenement(
        "TEST buvette", a_l_heure(10), a_l_heure(12), parent=marche
    )
    Event.objects.filter(pk=buvette.pk).update(categorie=Event.ACTION)

    contenu = reponse_de_la_verification(admin_user, JOUR_SAISI)

    assert "TEST marché" in contenu
    assert "TEST buvette" not in contenu


# --------------------------------------------------------------------------
# 4. Les ressources, pendant la saisie / Resources, while typing
# --------------------------------------------------------------------------


def test_une_ressource_surveillee_et_reservee_apparait_avec_la_personne(
    salle, admin_user
):
    reserver(salle, a_l_heure(10))
    with configuration_modifiee(module_booking=True) as configuration:
        configuration.ressources_a_surveiller.set([salle])
        contenu = reponse_de_la_verification(admin_user, JOUR_SAISI)

    assert salle.name in contenu
    assert "réservée par" in contenu
    assert "Ada Lovelace" in contenu


def test_une_ressource_surveillee_et_bloquee_par_un_evenement_est_citee_une_fois(
    salle, admin_user
):
    creer_evenement(
        "TEST résidence", a_l_heure(9), a_l_heure(11), ressource_bloquee=salle
    )
    with configuration_modifiee(module_booking=True) as configuration:
        configuration.ressources_a_surveiller.set([salle])
        contenu = reponse_de_la_verification(admin_user, JOUR_SAISI)

    assert "bloquée par" in contenu
    assert contenu.count("TEST résidence") == 1


def test_une_ressource_non_surveillee_n_apparait_pas(salle, admin_user):
    reserver(salle, a_l_heure(10))
    with configuration_modifiee(module_booking=True) as configuration:
        configuration.ressources_a_surveiller.clear()
        contenu = reponse_de_la_verification(admin_user, JOUR_SAISI)

    assert "Ada Lovelace" not in contenu


def test_la_ressource_choisie_dans_la_fiche_apparait_sans_etre_surveillee(
    salle, admin_user
):
    reserver(salle, a_l_heure(10))
    with configuration_modifiee(module_booking=True) as configuration:
        configuration.ressources_a_surveiller.clear()
        contenu = reponse_de_la_verification(
            admin_user, JOUR_SAISI, ressource=str(salle.pk)
        )

    assert "Ada Lovelace" in contenu


def test_module_reservation_eteint_les_ressources_surveillees_sont_ignorees(
    salle, admin_user
):
    reserver(salle, a_l_heure(10))
    with configuration_modifiee(module_booking=False) as configuration:
        configuration.ressources_a_surveiller.set([salle])
        contenu = reponse_de_la_verification(admin_user, JOUR_SAISI)

    assert "Ada Lovelace" not in contenu


def test_une_reservation_annulee_n_apparait_pas(salle, admin_user):
    from booking.models import Booking

    reserver(salle, a_l_heure(10), status=Booking.USER_CANCELED)
    with configuration_modifiee(module_booking=True) as configuration:
        configuration.ressources_a_surveiller.set([salle])
        contenu = reponse_de_la_verification(admin_user, JOUR_SAISI)

    assert "Ada Lovelace" not in contenu


def test_les_noms_sont_echappes(salle, admin_user):
    creer_evenement("TEST <b>marché</b>", a_l_heure(9), a_l_heure(11))
    reserver(salle, a_l_heure(10), prenom="<i>Ada</i>")
    contenu = reponse_de_la_verification(
        admin_user, JOUR_SAISI, ressource=str(salle.pk)
    )

    assert "&lt;b&gt;marché" in contenu
    assert "&lt;i&gt;Ada" in contenu
    assert "<b>" not in contenu
    assert "<i>" not in contenu


# --------------------------------------------------------------------------
# 5. Les ressources, à l'enregistrement / Resources, when saving
# --------------------------------------------------------------------------


def test_une_ressource_surveillee_est_signalee_a_l_enregistrement(salle):
    reserver(salle, a_l_heure(10))
    evenement = creer_evenement("TEST concert", a_l_heure(10), a_l_heure(12))
    with configuration_modifiee(module_booking=True) as configuration:
        configuration.ressources_a_surveiller.set([salle])
        avertissements = avertissements_a_l_enregistrement(evenement)

    assert len(avertissements) == 1
    assert "déjà réservée" in avertissements[0]
    assert "Ada Lovelace" in avertissements[0]


def test_une_ressource_non_surveillee_n_est_pas_signalee_a_l_enregistrement(salle):
    reserver(salle, a_l_heure(10))
    evenement = creer_evenement("TEST concert", a_l_heure(10), a_l_heure(12))
    with configuration_modifiee(module_booking=True) as configuration:
        configuration.ressources_a_surveiller.clear()
        assert avertissements_a_l_enregistrement(evenement) == []


def test_une_ressource_bloquee_et_surveillee_n_est_signalee_qu_une_fois(salle):
    reserver(salle, a_l_heure(10))
    evenement = creer_evenement(
        "TEST concert", a_l_heure(10), a_l_heure(12), ressource_bloquee=salle
    )
    with configuration_modifiee(module_booking=True) as configuration:
        configuration.ressources_a_surveiller.set([salle])
        assert len(avertissements_a_l_enregistrement(evenement)) == 1


def test_l_avertissement_a_l_enregistrement_reste_quand_la_case_est_decochee(salle):
    creer_evenement("TEST marché", a_l_heure(9), a_l_heure(11))
    evenement = creer_evenement("TEST concert", a_l_heure(10), a_l_heure(12))
    with configuration_modifiee(verifier_creneau_en_direct=False):
        assert len(avertissements_a_l_enregistrement(evenement)) == 1


# --------------------------------------------------------------------------
# 6. Les réglages et l'accès / Settings and access
# --------------------------------------------------------------------------


@pytest.mark.parametrize("case_cochee", [True, False])
def test_la_zone_suit_la_case_de_la_configuration(salle, admin_user, case_cochee):
    evenement = creer_evenement("TEST concert", a_l_heure(10), a_l_heure(12))
    with configuration_modifiee(verifier_creneau_en_direct=case_cochee):
        client = client_connecte(admin_user, langue="fr")
        page_d_ajout = client.get("/admin/BaseBillet/event/add/")
        page_de_la_fiche = client.get(f"/admin/BaseBillet/event/{evenement.pk}/change/")

    for page in (page_d_ajout, page_de_la_fiche):
        assert page.status_code == 200
        assert (
            'data-testid="event-verification-creneau"' in page.content.decode()
        ) is case_cochee


@pytest.mark.parametrize("module_allume", [True, False])
def test_les_ressources_a_surveiller_suivent_le_module_reservation(
    salle, admin_user, module_allume
):
    with configuration_modifiee(module_booking=module_allume):
        page = client_connecte(admin_user, langue="fr").get(
            reverse("staff_admin:BaseBillet_configuration_changelist"), follow=True
        )

    contenu = page.content.decode()
    assert page.status_code == 200
    assert 'name="verifier_creneau_en_direct"' in contenu
    assert ('name="ressources_a_surveiller"' in contenu) is module_allume


def test_les_ressources_a_surveiller_se_cherchent_par_leur_nom(salle, admin_user):
    client = client_connecte(admin_user, langue="fr")
    with configuration_modifiee(module_booking=True):
        page = client.get(
            reverse("staff_admin:BaseBillet_configuration_changelist"), follow=True
        )
        recherche = client.get(
            reverse("staff_admin:autocomplete"),
            {
                "app_label": "BaseBillet",
                "model_name": "configuration",
                "field_name": "ressources_a_surveiller",
                "term": salle.name,
            },
        )

    contenu = page.content.decode()
    # Un champ de recherche, sans le menu « ⋮ » d'Unfold (ajouter, modifier...).
    # / A search field, without Unfold's "⋮" menu.
    assert 'data-field-name="ressources_a_surveiller"' in contenu
    assert "add_id_ressources_a_surveiller" not in contenu
    assert "view_id_ressources_a_surveiller" not in contenu
    noms_proposes = [resultat["text"] for resultat in recherche.json()["results"]]
    assert any(salle.name in nom_propose for nom_propose in noms_proposes)


def test_un_utilisateur_non_admin_n_a_pas_acces(salle):
    creer_evenement("TEST marché", a_l_heure(9), a_l_heure(11))

    reponse = client_connecte(creer_utilisateur(), langue="fr").get(
        "/admin/BaseBillet/event/verifier-creneau/", {"datetime_0": JOUR_SAISI}
    )

    assert reponse.status_code == 302
    assert "TEST marché" not in reponse.content.decode()
