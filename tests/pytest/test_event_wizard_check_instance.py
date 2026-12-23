"""
Tests de la détection d'instance : le proposeur gère-t-il déjà un lieu ?
/ Tests for instance detection: does the proposer already manage a venue?

LOCALISATION : tests/pytest/test_event_wizard_check_instance.py
Code testé : BaseBillet/views.py, `EventWizard.check_instance`.
"""

import uuid as uuidlib

import pytest


def _http_client_lespass():
    """Client HTTP anonyme routé sur le tenant lespass. / Anonymous client on lespass."""
    from django.test.client import Client as DjangoClient
    from Customers.models import Client

    lespass = Client.objects.get(schema_name="lespass")
    domain = lespass.domains.first()
    return DjangoClient(HTTP_HOST=domain.domain), lespass


@pytest.mark.django_db
def test_check_instance_avec_instance_affiche_le_nom():
    """Un email administrant une instance -> encart avec le nom de l'instance."""
    from django.urls import reverse
    from django_tenants.utils import tenant_context
    from AuthBillet.models import TibilletUser

    http, lespass = _http_client_lespass()
    email = f"admin-tl-{uuidlib.uuid4().hex[:8]}@example.org"
    with tenant_context(lespass):
        user = TibilletUser.objects.create(email=email)
        user.client_admin.add(lespass)
    try:
        resp = http.post(reverse("event-wizard-check-instance"),
                        {"email_proposeur": email})
        assert resp.status_code == 200
        assert b"wizard-instance-found" in resp.content
        assert lespass.name.encode() in resp.content
    finally:
        with tenant_context(lespass):
            TibilletUser.objects.filter(email=email).delete()


@pytest.mark.django_db
def test_check_instance_refuse_le_get():
    """La détection d'instance ne répond qu'en POST : l'email ne passe jamais dans
    une URL. / POST only: the email never goes into a URL."""
    from django.urls import reverse

    http, _lespass = _http_client_lespass()
    resp = http.get(reverse("event-wizard-check-instance"),
                    {"email_proposeur": "quelqu-un@nulle-part.test"})
    assert resp.status_code == 405


@pytest.mark.django_db
def test_check_instance_email_inconnu_renvoie_vide():
    """Un email inconnu -> réponse vide (pas d'encart)."""
    from django.urls import reverse

    http, _ = _http_client_lespass()
    resp = http.post(reverse("event-wizard-check-instance"),
                    {"email_proposeur": f"inconnu-{uuidlib.uuid4().hex[:8]}@nulle-part.test"})
    assert resp.status_code == 200
    assert resp.content.strip() == b""
