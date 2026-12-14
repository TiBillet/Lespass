"""
Tests du passé sur le planning des bénévoles : le voir, le modifier, selon
ConfigurationBenevolat.
/ Tests of the past on the volunteer planning: seeing and editing it, per
ConfigurationBenevolat.

LOCALISATION : tests/pytest/test_benevolat_passe.py

Code testé / Tested code :
- booking/models.py (ConfigurationBenevolat)
- booking/benevolat.py (droits_sur_le_passe, choisir_la_semaine, construire_le_planning,
  case_du_besoin)
- booking/views_benevolat.py (inscrire, retirer, inscrire_une_personne, ajouter_un_creneau)
- Administration/admin/benevolat.py (ConfigurationBenevolatAdmin)

Chaque test est marqué `django_db` : transaction annulée à la fin. La configuration est
aussi mise en cache par django-solo (SOLO_CACHE) : la fixture `reglages` vide ce cache
à la fin, sinon un réglage de test survivrait au rollback.
/ Each test is rolled back. The solo cache is cleared at the end too.

Lancer / Run : make test ARGS="tests/pytest/test_benevolat_passe.py"
"""

import datetime
from types import SimpleNamespace

import pytest
from django.test import Client
from django.utils import timezone
from django_tenants.utils import tenant_context

from fabriques_panier import (
    creer_utilisateur,
    identifiant_unique,
    taches_celery_enregistrees,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _langue_par_defaut_apres_chaque_test():
    """Les tâches et signaux activent la langue du lieu sans la remettre (tests/PIEGES.md, 10.5).
    / Tasks and signals activate the venue language without resetting it."""
    from django.utils import translation

    yield
    translation.deactivate()


def navigateur(utilisateur=None):
    """Client de test sur le lieu `lespass`, en français. / Test client on `lespass`, in French."""
    client = Client(HTTP_HOST="lespass.tibillet.localhost", HTTP_ACCEPT_LANGUAGE="fr")
    if utilisateur is not None:
        client.force_login(utilisateur)
    return client


@pytest.fixture
def lieu(tenant):
    """
    Le lieu `lespass` avec un planning publié, une tâche, et deux besoins :
    un terminé il y a deux semaines, un dans une semaine.
    `lieu.taches_celery` : les tâches Celery demandées pendant le test (aucune n'est envoyée).
    / The `lespass` venue, a published planning, one finished need, one upcoming need.
    """
    from BaseBillet.models import Configuration
    from booking.models import BesoinBenevole, PlanningBenevole, TacheBenevole

    with tenant_context(tenant):
        with taches_celery_enregistrees() as taches_celery:
            identifiant = identifiant_unique()
            fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
            aujourd_hui = timezone.now().astimezone(fuseau_du_lieu).date()
            lundi_de_cette_semaine = aujourd_hui - datetime.timedelta(
                days=aujourd_hui.weekday()
            )

            planning = PlanningBenevole.objects.create(
                name=f"TEST_benevolat passe {identifiant}",
                slug=f"test-benevolat-passe-{identifiant}",
                published=True,
            )
            tache = TacheBenevole.objects.create(
                name=f"TEST_benevolat bar {identifiant}"
            )

            def semaine(nombre_de_semaines):
                return lundi_de_cette_semaine + datetime.timedelta(
                    weeks=nombre_de_semaines
                )

            def besoin(une_date):
                return BesoinBenevole.objects.create(
                    planning=planning,
                    tache=tache,
                    date=une_date,
                    heure_debut=datetime.time(18, 0),
                    heure_fin=datetime.time(21, 0),
                )

            besoin_passe = besoin(semaine(-2) + datetime.timedelta(days=2))
            besoin_a_venir = besoin(semaine(1) + datetime.timedelta(days=2))

            yield SimpleNamespace(
                planning=planning,
                tache=tache,
                semaine=semaine,
                besoin_passe=besoin_passe,
                besoin_a_venir=besoin_a_venir,
                taches_celery=taches_celery,
            )


@pytest.fixture
def reglages(tenant):
    """
    Règle ConfigurationBenevolat pour le test : reglages(passe_visible=True, ...).
    À la fin, remet les réglages par défaut (tout à False) et vide le cache de
    django-solo. INDISPENSABLE : les tests tournent sur la base de dev, sans
    rollback. Un réglage laissé à True fait échouer les tests « besoin passé
    refusé » des autres fichiers, à chaque lancement suivant.
    / Sets ConfigurationBenevolat for the test; restores the defaults at the end
    (dev database, no rollback).
    """
    from booking.models import ConfigurationBenevolat

    def regler(
        passe_visible=False,
        passe_visible_par_tout_le_monde=False,
        passe_modifiable_par_tout_le_monde=False,
    ):
        configuration = ConfigurationBenevolat.get_solo()
        configuration.passe_visible = passe_visible
        configuration.passe_visible_par_tout_le_monde = passe_visible_par_tout_le_monde
        configuration.passe_modifiable_par_tout_le_monde = (
            passe_modifiable_par_tout_le_monde
        )
        configuration.save()

    with tenant_context(tenant):
        regler()
        yield regler
        regler()
        ConfigurationBenevolat.clear_cache()


def adresse_de_la_semaine(planning, lundi):
    return f"/booking/benevolat/{planning.slug}/?semaine={lundi.isoformat()}"


# ---------------------------------------------------------------------------
# droits_sur_le_passe : le tableau des droits / The rights table
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "visible, par_tout_le_monde, modifiable, user_est_admin, attendu",
    [
        # Passé fermé : personne, même l'équipe. / Past off: nobody, even the team.
        (False, True, True, True, {"voir": False, "modifier": False}),
        (False, True, True, False, {"voir": False, "modifier": False}),
        # Passé ouvert : l'équipe voit et modifie. / Past on: the team sees and edits.
        (True, False, False, True, {"voir": True, "modifier": True}),
        # Réservé à l'équipe : les autres ne voient rien. / Team only: others see nothing.
        (True, False, True, False, {"voir": False, "modifier": False}),
        # Visible par tous, pas modifiable. / Visible to all, not editable.
        (True, True, False, False, {"voir": True, "modifier": False}),
        # Visible et modifiable par tous. / Visible and editable by all.
        (True, True, True, False, {"voir": True, "modifier": True}),
    ],
)
def test_droits_sur_le_passe(
    reglages, visible, par_tout_le_monde, modifiable, user_est_admin, attendu
):
    from booking.benevolat import droits_sur_le_passe

    reglages(
        passe_visible=visible,
        passe_visible_par_tout_le_monde=par_tout_le_monde,
        passe_modifiable_par_tout_le_monde=modifiable,
    )

    assert droits_sur_le_passe(user_est_admin) == attendu


def test_une_semaine_passee_est_acceptee_seulement_avec_le_droit():
    from booking.benevolat import choisir_la_semaine

    lundi = datetime.date(2031, 10, 20)
    deux_semaines_avant = lundi - datetime.timedelta(weeks=2)

    assert choisir_la_semaine(deux_semaines_avant, [], lundi) == lundi
    assert (
        choisir_la_semaine(deux_semaines_avant, [], lundi, passe_visible=True)
        == deux_semaines_avant
    )


# ---------------------------------------------------------------------------
# Par défaut : rien ne change / By default: nothing changes
# ---------------------------------------------------------------------------


def test_par_defaut_l_equipe_ne_voit_pas_le_passe(lieu, reglages, admin_user):
    html = (
        navigateur(admin_user)
        .get(adresse_de_la_semaine(lieu.planning, lieu.semaine(-2)))
        .content.decode()
    )

    assert f'data-testid="benevolat-besoin-{lieu.besoin_passe.pk}"' not in html
    assert f'data-testid="benevolat-besoin-{lieu.besoin_a_venir.pk}"' in html


def test_par_defaut_l_equipe_ne_peut_pas_inscrire_quelqu_un_dans_le_passe(
    lieu, reglages, admin_user
):
    from booking.models import InscriptionBenevole

    personne = creer_utilisateur()
    reponse = navigateur(admin_user).post(
        f"/booking/benevolat/besoin/{lieu.besoin_passe.pk}/inscrire-une-personne/",
        {"user": str(personne.pk)},
    )

    assert reponse.status_code == 422
    assert not InscriptionBenevole.objects.filter(besoin=lieu.besoin_passe).exists()


# ---------------------------------------------------------------------------
# Passé réservé à l'équipe / Past for the team only
# ---------------------------------------------------------------------------


def test_l_equipe_voit_la_semaine_passee_avec_le_badge_termine(
    lieu, reglages, admin_user
):
    reglages(passe_visible=True)

    html = (
        navigateur(admin_user)
        .get(adresse_de_la_semaine(lieu.planning, lieu.semaine(-2)))
        .content.decode()
    )

    assert f'data-testid="benevolat-besoin-{lieu.besoin_passe.pk}"' in html
    assert f'data-testid="benevolat-termine-{lieu.besoin_passe.pk}"' in html
    # L'équipe peut modifier le passé : le lien « Inscrire quelqu'un » est là.
    # / The team may edit the past: the "sign someone up" link is there.
    assert f'data-testid="benevolat-inscrire-quelquun-{lieu.besoin_passe.pk}"' in html
    # On peut revenir vers aujourd'hui. / One can go back towards today.
    assert 'data-testid="benevolat-semaine-suivante"' in html


def test_la_semaine_precedente_s_arrete_au_premier_besoin(lieu, reglages, admin_user):
    reglages(passe_visible=True)
    client = navigateur(admin_user)

    html_de_la_semaine_en_cours = client.get(
        adresse_de_la_semaine(lieu.planning, lieu.semaine(0))
    ).content.decode()
    html_de_la_semaine_du_premier_besoin = client.get(
        adresse_de_la_semaine(lieu.planning, lieu.semaine(-2))
    ).content.decode()

    assert 'data-testid="benevolat-semaine-precedente"' in html_de_la_semaine_en_cours
    assert (
        'data-testid="benevolat-semaine-precedente"'
        not in html_de_la_semaine_du_premier_besoin
    )


def test_passe_reserve_a_l_equipe_invisible_pour_un_benevole(lieu, reglages):
    reglages(
        passe_visible=True,
        passe_visible_par_tout_le_monde=False,
        passe_modifiable_par_tout_le_monde=True,
    )

    html = (
        navigateur(creer_utilisateur())
        .get(adresse_de_la_semaine(lieu.planning, lieu.semaine(-2)))
        .content.decode()
    )

    assert f'data-testid="benevolat-besoin-{lieu.besoin_passe.pk}"' not in html


def test_l_equipe_inscrit_quelqu_un_dans_le_passe_sans_mail(tenant, lieu, reglages, admin_user):
    from booking.models import InscriptionBenevole

    reglages(passe_visible=True)
    # Rattachée au lieu (client_achat) : la recherche « Inscrire quelqu'un » ne voit
    # que les personnes du lieu (HumanUser.objects).
    # / Attached to the venue: the team search only sees the venue's people.
    personne = creer_utilisateur()
    personne.client_achat.add(tenant)

    reponse = navigateur(admin_user).post(
        f"/booking/benevolat/besoin/{lieu.besoin_passe.pk}/inscrire-une-personne/",
        {"user": str(personne.pk)},
    )

    assert reponse.status_code == 200
    assert InscriptionBenevole.objects.filter(
        besoin=lieu.besoin_passe, user=personne
    ).exists()
    noms_des_taches = [nom for nom, _arguments in lieu.taches_celery]
    assert "envoyer_confirmation_benevole" not in noms_des_taches


def test_l_equipe_ajoute_un_creneau_dans_le_passe_seulement_si_le_passe_est_ouvert(
    lieu, reglages, admin_user
):
    from booking.models import BesoinBenevole

    jour_passe = lieu.semaine(-1) + datetime.timedelta(days=3)
    donnees = {
        "date": jour_passe.isoformat(),
        "tache": str(lieu.tache.pk),
        "heure_debut": "10:00",
        "heure_fin": "12:00",
        "nombre_souhaite": "2",
    }
    adresse = f"/booking/benevolat/{lieu.planning.slug}/ajouter-un-creneau/"
    client = navigateur(admin_user)

    reponse_passe_ferme = client.post(adresse, donnees)
    assert reponse_passe_ferme.status_code == 422
    assert not BesoinBenevole.objects.filter(
        planning=lieu.planning, date=jour_passe
    ).exists()

    reglages(passe_visible=True)
    reponse_passe_ouvert = client.post(adresse, donnees)
    assert reponse_passe_ouvert.status_code == 200
    assert BesoinBenevole.objects.filter(
        planning=lieu.planning, date=jour_passe
    ).exists()


# ---------------------------------------------------------------------------
# Passé visible par tout le monde / Past visible to everyone
# ---------------------------------------------------------------------------


def test_passe_visible_mais_pas_modifiable_lecture_seule(lieu, reglages):
    from booking.models import InscriptionBenevole

    reglages(
        passe_visible=True,
        passe_visible_par_tout_le_monde=True,
        passe_modifiable_par_tout_le_monde=False,
    )
    benevole = creer_utilisateur()
    client = navigateur(benevole)

    html = client.get(
        adresse_de_la_semaine(lieu.planning, lieu.semaine(-2))
    ).content.decode()
    assert f'data-testid="benevolat-besoin-{lieu.besoin_passe.pk}"' in html
    assert f'data-testid="benevolat-termine-{lieu.besoin_passe.pk}"' in html
    assert f'data-testid="benevolat-je-viens-{lieu.besoin_passe.pk}"' not in html

    reponse = client.post(f"/booking/benevolat/besoin/{lieu.besoin_passe.pk}/inscrire/")
    assert reponse.status_code == 422
    assert not InscriptionBenevole.objects.filter(
        besoin=lieu.besoin_passe, user=benevole
    ).exists()


def test_passe_visible_par_tous_un_anonyme_le_voit_sans_bouton(lieu, reglages):
    reglages(passe_visible=True, passe_visible_par_tout_le_monde=True)

    html = (
        navigateur()
        .get(adresse_de_la_semaine(lieu.planning, lieu.semaine(-2)))
        .content.decode()
    )

    assert f'data-testid="benevolat-termine-{lieu.besoin_passe.pk}"' in html
    assert f'data-testid="benevolat-connexion-{lieu.besoin_passe.pk}"' not in html


def test_passe_modifiable_par_tous_un_benevole_s_inscrit_puis_se_retire_sans_mail(
    lieu, reglages
):
    from booking.models import InscriptionBenevole

    reglages(
        passe_visible=True,
        passe_visible_par_tout_le_monde=True,
        passe_modifiable_par_tout_le_monde=True,
    )
    benevole = creer_utilisateur()
    client = navigateur(benevole)

    html = client.get(
        adresse_de_la_semaine(lieu.planning, lieu.semaine(-2))
    ).content.decode()
    assert f'data-testid="benevolat-je-viens-{lieu.besoin_passe.pk}"' in html

    reponse_inscription = client.post(
        f"/booking/benevolat/besoin/{lieu.besoin_passe.pk}/inscrire/"
    )
    assert reponse_inscription.status_code == 200
    assert InscriptionBenevole.objects.filter(
        besoin=lieu.besoin_passe, user=benevole
    ).exists()

    reponse_retrait = client.post(
        f"/booking/benevolat/besoin/{lieu.besoin_passe.pk}/retirer/"
    )
    assert reponse_retrait.status_code == 200
    assert not InscriptionBenevole.objects.filter(
        besoin=lieu.besoin_passe, user=benevole
    ).exists()

    # Ni confirmation, ni désistement envoyé à l'équipe : on corrige le passé.
    # / Neither confirmation nor withdrawal email: the past is being corrected.
    noms_des_taches = [nom for nom, _arguments in lieu.taches_celery]
    assert "envoyer_confirmation_benevole" not in noms_des_taches
    assert "prevenir_l_equipe_d_un_desistement" not in noms_des_taches


# ---------------------------------------------------------------------------
# Admin / Admin
# ---------------------------------------------------------------------------


def test_la_page_de_configuration_s_ouvre(admin_client):
    reponse = admin_client.get("/admin/booking/configurationbenevolat/")

    assert reponse.status_code == 200
    html = reponse.content.decode()
    assert 'name="passe_visible"' in html
    assert 'name="passe_visible_par_tout_le_monde"' in html
    assert 'name="passe_modifiable_par_tout_le_monde"' in html


def test_la_page_du_module_montre_la_configuration_dans_sa_carte_orange(
    tenant, admin_client
):
    from BaseBillet.models import Configuration

    # Le module est allumé pour le test (transaction annulée), puis le cache de
    # django-solo est vidé : la valeur de test ne doit pas lui survivre.
    # / The module is switched on for the test, then the solo cache is cleared.
    with tenant_context(tenant):
        configuration = Configuration.get_solo()
        configuration.module_benevolat = True
        configuration.save()
    try:
        html = admin_client.get("/admin/module/benevolat/").content.decode()
    finally:
        with tenant_context(tenant):
            Configuration.clear_cache()

    assert 'data-testid="module-page-list-configurer"' in html
    assert "/admin/booking/configurationbenevolat/" in html
    # Une seule liste, comme « Caisse & Restaurant » : pas de barre d'onglets.
    # / A single list, like the POS module: no tab bar.
    assert 'data-testid="module-tab-categories"' not in html
