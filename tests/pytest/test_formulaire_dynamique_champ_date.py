"""
Formulaire dynamique : les questions de type « Date » (DT) et « Date et heure » (DH).
/ Dynamic form: "Date" (DT) and "Date and time" (DH) questions.

LOCALISATION : tests/pytest/test_formulaire_dynamique_champ_date.py

Code testé / Tested code :
- BaseBillet/validators.py : build_custom_form_from_request()
- BaseBillet/templates/commun/formulaires/champs_produit.html (rendu du champ)

Le navigateur envoie une chaîne ISO : « 2026-12-12 » ou « 2026-12-12T14:30 ».
Le serveur vérifie que c'est une vraie date, puis la range telle quelle sous le libellé.
/ The browser sends an ISO string. The server checks it, then stores it under the label.

Chaque test est marqué `django_db` : pytest-django l'exécute dans une transaction annulée.
/ Every test runs in a rolled-back transaction.

Lancer / Run : make test ARGS="tests/pytest/test_formulaire_dynamique_champ_date.py"
"""

from types import SimpleNamespace

import pytest
from django.http import QueryDict
from django.template.loader import render_to_string
from django_tenants.utils import tenant_context
from rest_framework import serializers

from fabriques_panier import catalogue_stripe_simule, creer_adhesion

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _langue_par_defaut_apres_chaque_test():
    """Les signaux activent la langue du lieu sans la remettre (tests/PIEGES.md, 10.5).
    / Signals activate the venue language without resetting it."""
    from django.utils import translation

    yield
    translation.deactivate()


@pytest.fixture
def adhesion_avec_questions_date(tenant):
    """
    Une adhésion avec deux questions obligatoires : une date et une date avec heure.
    / A membership with two required questions: a date and a date-time.
    """
    from BaseBillet.models import ProductFormField

    with tenant_context(tenant):
        with catalogue_stripe_simule():
            adhesion = creer_adhesion()
            question_date = ProductFormField.objects.create(
                product=adhesion.produit,
                label="Date de naissance",
                field_type=ProductFormField.FieldType.DATE,
                required=True,
                order=1,
            )
            question_date_et_heure = ProductFormField.objects.create(
                product=adhesion.produit,
                label="Heure d'arrivée",
                field_type=ProductFormField.FieldType.DATETIME,
                required=True,
                order=2,
            )
            yield SimpleNamespace(
                produit=adhesion.produit,
                question_date=question_date,
                question_date_et_heure=question_date_et_heure,
            )


def donnees_envoyees(reponses):
    """
    Fabrique un QueryDict comme celui d'un POST de formulaire.
    / Builds a QueryDict like a form POST.
    """
    donnees = QueryDict(mutable=True)
    for nom_du_champ, valeur in reponses.items():
        donnees[nom_du_champ] = valeur
    return donnees


def test_une_date_et_une_date_heure_valides_sont_rangees_sous_le_libelle(
    adhesion_avec_questions_date,
):
    from BaseBillet.validators import build_custom_form_from_request

    questions = adhesion_avec_questions_date
    donnees = donnees_envoyees(
        {
            f"form__{questions.question_date.name}": "1990-05-17",
            f"form__{questions.question_date_et_heure.name}": "2026-12-12T14:30",
        }
    )

    reponses = build_custom_form_from_request(donnees, [questions.produit])

    assert reponses == {
        "Date de naissance": "1990-05-17",
        "Heure d'arrivée": "2026-12-12T14:30",
    }


def test_une_date_impossible_est_refusee(adhesion_avec_questions_date):
    from BaseBillet.validators import build_custom_form_from_request

    questions = adhesion_avec_questions_date
    nom_du_champ_date = f"form__{questions.question_date.name}"
    donnees = donnees_envoyees(
        {
            nom_du_champ_date: "2026-02-31",
            f"form__{questions.question_date_et_heure.name}": "2026-12-12T14:30",
        }
    )

    with pytest.raises(serializers.ValidationError) as erreur:
        build_custom_form_from_request(donnees, [questions.produit])

    assert nom_du_champ_date in erreur.value.detail


def test_une_date_heure_illisible_est_refusee(adhesion_avec_questions_date):
    from BaseBillet.validators import build_custom_form_from_request

    questions = adhesion_avec_questions_date
    nom_du_champ_date_et_heure = f"form__{questions.question_date_et_heure.name}"
    donnees = donnees_envoyees(
        {
            f"form__{questions.question_date.name}": "1990-05-17",
            nom_du_champ_date_et_heure: "demain midi",
        }
    )

    with pytest.raises(serializers.ValidationError) as erreur:
        build_custom_form_from_request(donnees, [questions.produit])

    assert nom_du_champ_date_et_heure in erreur.value.detail


def test_une_date_obligatoire_vide_est_refusee(adhesion_avec_questions_date):
    from BaseBillet.validators import build_custom_form_from_request

    questions = adhesion_avec_questions_date
    nom_du_champ_date = f"form__{questions.question_date.name}"
    donnees = donnees_envoyees(
        {
            nom_du_champ_date: "",
            f"form__{questions.question_date_et_heure.name}": "2026-12-12T14:30",
        }
    )

    with pytest.raises(serializers.ValidationError) as erreur:
        build_custom_form_from_request(donnees, [questions.produit])

    assert nom_du_champ_date in erreur.value.detail


def balise_input_du_champ(html, nom_du_champ):
    """
    Renvoie la balise <input> du champ, retrouvée par son data-testid.
    / Returns the field's <input> tag, found by its data-testid.
    """
    marqueur = f'data-testid="test-form-field-{nom_du_champ}"'
    position_du_marqueur = html.index(marqueur)
    debut_de_la_balise = html.rindex("<input", 0, position_du_marqueur)
    return html[debut_de_la_balise : position_du_marqueur + len(marqueur)]


def rendre_les_questions(tenant, produit, prefill):
    """
    Rend le partial des questions d'un produit, comme le panneau booking.
    / Renders the product questions partial, like the booking panel.
    """
    with tenant_context(tenant):
        return render_to_string(
            "commun/formulaires/champs_produit.html",
            {"product": produit, "prefill": prefill, "testid_prefix": "test"},
        )


def test_la_question_date_rend_un_champ_date_qui_ouvre_le_calendrier(
    tenant, adhesion_avec_questions_date
):
    questions = adhesion_avec_questions_date
    html = rendre_les_questions(tenant, questions.produit, prefill={})

    balise = balise_input_du_champ(html, questions.question_date.name)

    assert 'type="date"' in balise
    assert 'onclick="this.showPicker()"' in balise


def test_la_question_date_et_heure_rend_un_champ_datetime_local(
    tenant, adhesion_avec_questions_date
):
    questions = adhesion_avec_questions_date
    html = rendre_les_questions(tenant, questions.produit, prefill={})

    balise = balise_input_du_champ(html, questions.question_date_et_heure.name)

    assert 'type="datetime-local"' in balise
    assert 'onclick="this.showPicker()"' in balise


def test_la_date_deja_saisie_est_remise_dans_le_champ(
    tenant, adhesion_avec_questions_date
):
    """
    Après une erreur, la réponse ISO revient dans le champ (paramètre prefill).
    / After an error, the ISO answer comes back in the field.
    """
    questions = adhesion_avec_questions_date
    prefill = {
        questions.question_date.name: "1990-05-17",
        questions.question_date_et_heure.name: "2026-12-12T14:30",
    }
    html = rendre_les_questions(tenant, questions.produit, prefill=prefill)

    balise_date = balise_input_du_champ(html, questions.question_date.name)
    balise_date_et_heure = balise_input_du_champ(
        html, questions.question_date_et_heure.name
    )

    assert 'value="1990-05-17"' in balise_date
    assert 'value="2026-12-12T14:30"' in balise_date_et_heure
