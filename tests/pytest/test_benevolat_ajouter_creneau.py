"""
Tests de « Ajouter un créneau » depuis la page publique du planning (équipe du lieu).
/ Tests of "Add a slot" from the planning public page (venue team).

LOCALISATION : tests/pytest/test_benevolat_ajouter_creneau.py

Code testé / Tested code : booking/views_benevolat.py (ajouter_un_creneau,
champ_de_la_tache, NouveauCreneauSerializer), gabarits
booking/templates/booking/benevolat/partials/ajouter_un_creneau.html,
champ_de_la_tache.html et bouton_ajouter_un_creneau.html.

Chaque test est marqué `django_db` : transaction annulée à la fin.
Lancer / Run : make test ARGS="tests/pytest/test_benevolat_ajouter_creneau.py"
"""

import datetime
import json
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
    """Les tâches activent la langue du lieu sans la remettre (tests/PIEGES.md, 10.5)."""
    from django.utils import translation

    yield
    translation.deactivate()


def navigateur(utilisateur=None):
    client = Client(HTTP_HOST="lespass.tibillet.localhost", HTTP_ACCEPT_LANGUAGE="fr")
    if utilisateur is not None:
        client.force_login(utilisateur)
    return client


@pytest.fixture
def lieu(tenant):
    """Un planning publié avec un besoin dans 5 jours, une tâche, un·e admin du lieu."""
    from BaseBillet.models import Configuration
    from booking.models import BesoinBenevole, PlanningBenevole, TacheBenevole

    with tenant_context(tenant):
        with taches_celery_enregistrees():
            identifiant = identifiant_unique()
            fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
            aujourd_hui = timezone.now().astimezone(fuseau_du_lieu).date()
            jour_du_besoin = aujourd_hui + datetime.timedelta(days=5)
            planning = PlanningBenevole.objects.create(
                name=f"TEST_benevolat planning {identifiant}",
                slug=f"test-benevolat-{identifiant}",
                published=True,
            )
            tache = TacheBenevole.objects.create(
                name=f"TEST_benevolat bar {identifiant}", description="Au comptoir."
            )
            BesoinBenevole.objects.create(
                planning=planning,
                tache=tache,
                date=jour_du_besoin,
                heure_debut=datetime.time(18),
                heure_fin=datetime.time(21),
                nombre_souhaite=2,
            )
            admin_du_lieu = creer_utilisateur(prenom="Alex", nom="Admin")
            admin_du_lieu.client_admin.add(tenant)
            yield SimpleNamespace(
                planning=planning,
                tache=tache,
                admin=admin_du_lieu,
                jour_du_besoin=jour_du_besoin,
                aujourd_hui=aujourd_hui,
                identifiant=identifiant,
            )


def adresse_ajouter(planning):
    return f"/booking/benevolat/{planning.slug}/ajouter-un-creneau/"


def adresse_champ_tache(planning):
    return f"/booking/benevolat/{planning.slug}/ajouter-un-creneau/champ-tache/"


def formulaire(jour, **champs):
    """Le POST de la fenêtre : 18h–21h, 2 postes, puis les champs donnés."""
    donnees = {
        "date": jour.isoformat(),
        "heure_debut": "18:00",
        "heure_fin": "21:00",
        "nombre_souhaite": "2",
    }
    donnees.update(champs)
    return donnees


def texte_du_toast(reponse):
    return json.loads(reponse["HX-Trigger"])["appToast"]["text"]


# ---------------------------------------------------------------------------
# Droits / Rights
# ---------------------------------------------------------------------------


def test_anonyme_et_non_admin_recoivent_403_et_rien_n_est_cree(lieu):
    from booking.models import BesoinBenevole, TacheBenevole

    nom_de_tache = f"TEST_benevolat interdite {lieu.identifiant}"
    for client in [navigateur(), navigateur(creer_utilisateur())]:
        assert (
            client.get(
                f"{adresse_ajouter(lieu.planning)}?date={lieu.jour_du_besoin}"
            ).status_code
            == 403
        )
        assert client.get(adresse_champ_tache(lieu.planning)).status_code == 403
        reponse = client.post(
            adresse_ajouter(lieu.planning),
            formulaire(
                lieu.jour_du_besoin, nouvelle_tache="1", nouvelle_tache_nom=nom_de_tache
            ),
        )
        assert reponse.status_code == 403

    assert BesoinBenevole.objects.filter(planning=lieu.planning).count() == 1
    assert not TacheBenevole.objects.filter(name=nom_de_tache).exists()


def test_seul_l_admin_voit_le_bouton_plus_des_jours(lieu):
    bouton_desktop = (
        f'data-testid="benevolat-ajouter-creneau-{lieu.jour_du_besoin.isoformat()}"'
    )
    bouton_mobile = f'data-testid="benevolat-ajouter-creneau-mobile-{lieu.jour_du_besoin.isoformat()}"'
    adresse = f"/booking/benevolat/{lieu.planning.slug}/"

    html_admin = navigateur(lieu.admin).get(adresse).content.decode()
    assert bouton_desktop in html_admin
    assert bouton_mobile in html_admin
    for client in [navigateur(creer_utilisateur()), navigateur()]:
        html = client.get(adresse).content.decode()
        assert bouton_desktop not in html
        assert bouton_mobile not in html


# ---------------------------------------------------------------------------
# La fenêtre / The dialog
# ---------------------------------------------------------------------------


def test_le_get_ouvre_la_fenetre_avec_le_lien_vers_l_admin(lieu):
    reponse = navigateur(lieu.admin).get(
        f"{adresse_ajouter(lieu.planning)}?date={lieu.jour_du_besoin}"
    )
    html = reponse.content.decode()

    assert reponse.status_code == 200
    assert reponse["HX-Retarget"] == "#benevolat-modale-contenu"
    assert "ouvrirModaleBenevolat" in reponse["HX-Trigger-After-Settle"]
    assert f'name="date" value="{lieu.jour_du_besoin.isoformat()}"' in html
    assert "Formulaire rapide pour ajouter un besoin ponctuel" in html
    assert f"/admin/booking/planningbenevole/{lieu.planning.pk}/change/" in html
    # La liste des tâches existantes par défaut. / Existing tasks list by default.
    assert f'<option value="{lieu.tache.pk}"' in html
    assert 'name="nouvelle_tache_nom"' not in html


def test_le_get_sans_date_lisible_repond_400(lieu):
    reponse = navigateur(lieu.admin).get(
        f"{adresse_ajouter(lieu.planning)}?date=n-importe-quoi"
    )

    assert reponse.status_code == 400


def test_le_bloc_tache_bascule_entre_liste_et_nouvelle_tache(lieu):
    client = navigateur(lieu.admin)

    html_nouvelle = client.get(
        f"{adresse_champ_tache(lieu.planning)}?nouvelle=1"
    ).content.decode()
    assert 'name="nouvelle_tache" value="1"' in html_nouvelle
    assert 'name="nouvelle_tache_nom"' in html_nouvelle
    assert 'name="nouvelle_tache_consignes"' in html_nouvelle
    assert 'name="tache"' not in html_nouvelle

    html_liste = client.get(adresse_champ_tache(lieu.planning)).content.decode()
    assert f'<option value="{lieu.tache.pk}"' in html_liste
    assert 'name="nouvelle_tache_nom"' not in html_liste


# ---------------------------------------------------------------------------
# Créer / Create
# ---------------------------------------------------------------------------


def test_ajouter_un_creneau_avec_une_tache_existante(lieu):
    from booking.models import BesoinBenevole

    jour = lieu.aujourd_hui + datetime.timedelta(days=6)
    reponse = navigateur(lieu.admin).post(
        adresse_ajouter(lieu.planning),
        formulaire(jour, tache=str(lieu.tache.pk)),
    )

    assert reponse.status_code == 200
    assert "fermerModaleBenevolat" in reponse["HX-Trigger-After-Settle"]
    assert texte_du_toast(reponse) == "Créneau ajouté."
    besoin = BesoinBenevole.objects.get(planning=lieu.planning, date=jour)
    assert besoin.tache == lieu.tache
    assert besoin.heure_debut == datetime.time(18)
    assert besoin.heure_fin == datetime.time(21)
    assert besoin.nombre_souhaite == 2
    assert besoin.ligne_de_semaine_type is None


def test_ajouter_un_creneau_avec_une_nouvelle_tache_la_cree_avec_ses_consignes(lieu):
    from booking.models import BesoinBenevole, TacheBenevole

    nom_de_tache = f"TEST_benevolat vaisselle {lieu.identifiant}"
    reponse = navigateur(lieu.admin).post(
        adresse_ajouter(lieu.planning),
        formulaire(
            lieu.jour_du_besoin,
            nouvelle_tache="1",
            nouvelle_tache_nom=f"  {nom_de_tache}  ",
            nouvelle_tache_consignes="Tabliers au fond.",
        ),
    )

    assert reponse.status_code == 200
    tache_creee = TacheBenevole.objects.get(name=nom_de_tache)
    assert tache_creee.description == "Tabliers au fond."
    assert (
        BesoinBenevole.objects.filter(planning=lieu.planning, tache=tache_creee).count()
        == 1
    )
    assert "Nouvelle tâche créée" in texte_du_toast(reponse)


def test_une_nouvelle_tache_au_nom_deja_pris_reutilise_l_existante_sans_toucher_ses_consignes(
    lieu,
):
    from booking.models import BesoinBenevole, TacheBenevole

    nom_en_majuscules = lieu.tache.name.upper()
    reponse = navigateur(lieu.admin).post(
        adresse_ajouter(lieu.planning),
        formulaire(
            lieu.jour_du_besoin,
            nouvelle_tache="1",
            nouvelle_tache_nom=nom_en_majuscules,
            nouvelle_tache_consignes="Autre chose.",
        ),
    )

    assert reponse.status_code == 200
    assert TacheBenevole.objects.filter(name__iexact=lieu.tache.name).count() == 1
    lieu.tache.refresh_from_db()
    assert lieu.tache.description == "Au comptoir."
    assert (
        BesoinBenevole.objects.filter(planning=lieu.planning, tache=lieu.tache).count()
        == 2
    )
    assert "existait déjà" in texte_du_toast(reponse)


def test_deux_heures_vides_donnent_un_creneau_journee(lieu):
    from booking.models import BesoinBenevole

    jour = lieu.aujourd_hui + datetime.timedelta(days=7)
    reponse = navigateur(lieu.admin).post(
        adresse_ajouter(lieu.planning),
        formulaire(jour, tache=str(lieu.tache.pk), heure_debut="", heure_fin=""),
    )

    assert reponse.status_code == 200
    besoin = BesoinBenevole.objects.get(planning=lieu.planning, date=jour)
    assert besoin.heure_debut is None
    assert besoin.heure_fin is None


# ---------------------------------------------------------------------------
# Erreurs de saisie / Input errors
# ---------------------------------------------------------------------------


def test_un_jour_passe_est_refuse(lieu):
    from booking.models import BesoinBenevole

    hier = lieu.aujourd_hui - datetime.timedelta(days=1)
    reponse = navigateur(lieu.admin).post(
        adresse_ajouter(lieu.planning), formulaire(hier, tache=str(lieu.tache.pk))
    )

    assert reponse.status_code == 422
    assert reponse["HX-Retarget"] == "#benevolat-modale-contenu"
    assert "Ce jour est passé." in reponse.content.decode()
    assert not BesoinBenevole.objects.filter(planning=lieu.planning, date=hier).exists()


def test_une_seule_heure_remplie_est_refusee(lieu):
    from booking.models import BesoinBenevole

    reponse = navigateur(lieu.admin).post(
        adresse_ajouter(lieu.planning),
        formulaire(lieu.jour_du_besoin, tache=str(lieu.tache.pk), heure_fin=""),
    )

    assert reponse.status_code == 422
    assert "Remplissez les deux heures" in reponse.content.decode()
    assert BesoinBenevole.objects.filter(planning=lieu.planning).count() == 1


def test_sans_tache_choisie_la_fenetre_revient_en_422(lieu):
    reponse = navigateur(lieu.admin).post(
        adresse_ajouter(lieu.planning), formulaire(lieu.jour_du_besoin)
    )

    assert reponse.status_code == 422
    assert "Choisis une tâche." in reponse.content.decode()


def test_nouvelle_tache_sans_nom_reaffiche_le_bloc_nouvelle_tache(lieu):
    from booking.models import BesoinBenevole

    reponse = navigateur(lieu.admin).post(
        adresse_ajouter(lieu.planning),
        formulaire(
            lieu.jour_du_besoin,
            nouvelle_tache="1",
            nouvelle_tache_nom="   ",
            nouvelle_tache_consignes="Gardées.",
        ),
    )
    html = reponse.content.decode()

    assert reponse.status_code == 422
    assert "Écris le nom de la tâche." in html
    assert 'name="nouvelle_tache_nom"' in html
    assert "Gardées." in html
    assert BesoinBenevole.objects.filter(planning=lieu.planning).count() == 1
