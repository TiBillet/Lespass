"""
Le bouton « Je veux être bénévole sur cet évènement » sur la page d'un événement.
/ The "I want to volunteer at this event" button on the event page.

LOCALISATION : tests/pytest/test_benevolat_invitation_evenement.py

Code testé / Tested code :
- booking/benevolat.py (plannings_qui_cherchent_du_monde_pour_l_evenement)
- BaseBillet/views.py (EventMVT.retrieve, contexte plannings_benevoles_de_l_evenement)
- BaseBillet/models.py (Event.afficher_invitation_benevolat)
- pages/templates/pages/classic/partials/evenement_invitation_benevolat.html

Règle : un planning actif qui a un besoin à venir LE MÊME JOUR que l'événement donne un
bouton. Le lien ouvre le planning sur la semaine de l'événement.
/ Rule: an active planning with an upcoming need ON THE SAME DAY gives a button.

Chaque test est marqué `django_db` : transaction annulée à la fin. La Configuration du
lieu est mise en cache par django-solo : la fixture `lieu` vide ce cache à la fin.
/ Each test is rolled back. The solo cache is cleared at the end.

Lancer / Run : make test ARGS="tests/pytest/test_benevolat_invitation_evenement.py"
"""

import datetime
from types import SimpleNamespace

import pytest
from django.test import Client
from django.utils import timezone
from django_tenants.utils import tenant_context

from fabriques_panier import identifiant_unique, taches_celery_enregistrees

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _langue_par_defaut_apres_chaque_test():
    """Les tâches et signaux activent la langue du lieu sans la remettre (tests/PIEGES.md, 10.5).
    / Tasks and signals activate the venue language without resetting it."""
    from django.utils import translation

    yield
    translation.deactivate()


@pytest.fixture
def lieu(tenant):
    """
    Le lieu `lespass`, module bénévolat allumé, avec :
    - un événement publié dans 10 jours, de 20 h à 23 h ;
    - un planning actif et une tâche, sans besoin (chaque test pose les siens).
    Les autres plannings du lieu de dev sont désactivés le temps du test : leurs besoins
    peuvent tomber le même jour que l'événement.
    / The `lespass` venue, volunteering module on, an event in 10 days, an active planning.
    The dev venue's other plannings are deactivated during the test.
    """
    from BaseBillet.models import Configuration, Event
    from booking.models import PlanningBenevole, TacheBenevole

    with tenant_context(tenant):
        with taches_celery_enregistrees():
            identifiant = identifiant_unique()

            configuration = Configuration.get_solo()
            configuration.module_benevolat = True
            configuration.save()

            fuseau_du_lieu = configuration.get_tzinfo()
            jour_de_l_evenement = timezone.now().astimezone(
                fuseau_du_lieu
            ).date() + datetime.timedelta(days=10)
            debut_de_l_evenement = datetime.datetime.combine(
                jour_de_l_evenement, datetime.time(20, 0), tzinfo=fuseau_du_lieu
            )
            # img="" et sticker_img="" : laissés à NULL, la suppression de l'événement
            # plante (tests/PIEGES.md, delete_orphans de django-stdimage).
            # / Left NULL, deleting the event crashes.
            evenement = Event.objects.create(
                name=f"TEST_benevolat invitation {identifiant}",
                datetime=debut_de_l_evenement,
                end_datetime=debut_de_l_evenement + datetime.timedelta(hours=3),
                published=True,
                img="",
                sticker_img="",
            )

            PlanningBenevole.objects.update(published=False)
            planning = PlanningBenevole.objects.create(
                name=f"TEST_benevolat invitation {identifiant}",
                slug=f"test-benevolat-invitation-{identifiant}",
                published=True,
            )
            tache = TacheBenevole.objects.create(
                name=f"TEST_benevolat bar {identifiant}"
            )

            yield SimpleNamespace(
                evenement=evenement,
                jour_de_l_evenement=jour_de_l_evenement,
                planning=planning,
                tache=tache,
                identifiant=identifiant,
            )
        Configuration.clear_cache()


def poser_un_besoin(planning, tache, une_date):
    """Un besoin 18 h – 23 h ce jour-là. / An 18:00–23:00 need on that day."""
    from booking.models import BesoinBenevole

    return BesoinBenevole.objects.create(
        planning=planning,
        tache=tache,
        date=une_date,
        heure_debut=datetime.time(18, 0),
        heure_fin=datetime.time(23, 0),
    )


def page_de_l_evenement(evenement):
    """La page publique de l'événement, visiteur non connecté. / Anonymous event page."""
    navigateur = Client(
        HTTP_HOST="lespass.tibillet.localhost", HTTP_ACCEPT_LANGUAGE="fr"
    )
    reponse = navigateur.get(f"/event/{evenement.slug}/")
    assert reponse.status_code == 200
    return reponse.content.decode()


# ---------------------------------------------------------------------------
# La fonction de rapprochement / The matching function
# ---------------------------------------------------------------------------


def test_un_besoin_le_jour_de_l_evenement_donne_le_planning(lieu):
    from booking.benevolat import plannings_qui_cherchent_du_monde_pour_l_evenement

    poser_un_besoin(lieu.planning, lieu.tache, lieu.jour_de_l_evenement)

    plannings_trouves = plannings_qui_cherchent_du_monde_pour_l_evenement(
        lieu.evenement
    )

    assert len(plannings_trouves) == 1
    assert plannings_trouves[0]["planning"] == lieu.planning
    assert plannings_trouves[0]["semaine"] == lieu.jour_de_l_evenement


def test_un_besoin_un_autre_jour_ne_donne_rien(lieu):
    from booking.benevolat import plannings_qui_cherchent_du_monde_pour_l_evenement

    lendemain = lieu.jour_de_l_evenement + datetime.timedelta(days=1)
    poser_un_besoin(lieu.planning, lieu.tache, lendemain)

    assert plannings_qui_cherchent_du_monde_pour_l_evenement(lieu.evenement) == []


def test_un_planning_inactif_ne_donne_rien(lieu):
    from booking.benevolat import plannings_qui_cherchent_du_monde_pour_l_evenement

    poser_un_besoin(lieu.planning, lieu.tache, lieu.jour_de_l_evenement)
    lieu.planning.published = False
    lieu.planning.save()

    assert plannings_qui_cherchent_du_monde_pour_l_evenement(lieu.evenement) == []


def test_deux_besoins_du_meme_planning_donnent_un_seul_bouton(lieu):
    from booking.benevolat import plannings_qui_cherchent_du_monde_pour_l_evenement
    from booking.models import TacheBenevole

    poser_un_besoin(lieu.planning, lieu.tache, lieu.jour_de_l_evenement)
    autre_tache = TacheBenevole.objects.create(
        name=f"TEST_benevolat cuisine {lieu.identifiant}"
    )
    poser_un_besoin(lieu.planning, autre_tache, lieu.jour_de_l_evenement)

    assert len(plannings_qui_cherchent_du_monde_pour_l_evenement(lieu.evenement)) == 1


def test_un_besoin_deja_termine_ne_donne_rien(lieu):
    """
    Un événement qui a commencé hier et dure deux jours : le besoin d'hier est terminé.
    / A two-day event started yesterday: yesterday's need is over.
    """
    from BaseBillet.models import Configuration
    from booking.benevolat import plannings_qui_cherchent_du_monde_pour_l_evenement

    fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
    hier = timezone.now().astimezone(fuseau_du_lieu).date() - datetime.timedelta(days=1)
    lieu.evenement.datetime = datetime.datetime.combine(
        hier, datetime.time(10, 0), tzinfo=fuseau_du_lieu
    )
    lieu.evenement.end_datetime = lieu.evenement.datetime + datetime.timedelta(days=2)
    lieu.evenement.save()
    poser_un_besoin(lieu.planning, lieu.tache, hier)

    assert plannings_qui_cherchent_du_monde_pour_l_evenement(lieu.evenement) == []


# ---------------------------------------------------------------------------
# La page de l'événement / The event page
# ---------------------------------------------------------------------------


def test_la_page_de_l_evenement_montre_le_bouton_vers_la_semaine(lieu):
    poser_un_besoin(lieu.planning, lieu.tache, lieu.jour_de_l_evenement)

    contenu = page_de_l_evenement(lieu.evenement)

    assert 'data-testid="evenement-invitation-benevolat"' in contenu
    adresse_attendue = (
        f"/booking/benevolat/{lieu.planning.slug}/"
        f"?semaine={lieu.jour_de_l_evenement.isoformat()}"
    )
    assert adresse_attendue in contenu


def test_case_decochee_sur_l_evenement_pas_de_bouton(lieu):
    poser_un_besoin(lieu.planning, lieu.tache, lieu.jour_de_l_evenement)
    lieu.evenement.afficher_invitation_benevolat = False
    lieu.evenement.save()

    contenu = page_de_l_evenement(lieu.evenement)

    assert 'data-testid="evenement-invitation-benevolat"' not in contenu


def test_module_benevolat_eteint_pas_de_bouton(lieu):
    from BaseBillet.models import Configuration

    poser_un_besoin(lieu.planning, lieu.tache, lieu.jour_de_l_evenement)
    configuration = Configuration.get_solo()
    configuration.module_benevolat = False
    configuration.save()

    contenu = page_de_l_evenement(lieu.evenement)

    assert 'data-testid="evenement-invitation-benevolat"' not in contenu


def test_la_case_est_cochee_par_defaut():
    from BaseBillet.models import Event

    assert Event._meta.get_field("afficher_invitation_benevolat").default is True
