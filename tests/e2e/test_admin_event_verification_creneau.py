"""
Test E2E : la fiche événement de l'admin montre ce qui est déjà prévu pendant la saisie.
/ E2E test: the event admin page shows what is already planned while typing the dates.

LOCALISATION : tests/e2e/test_admin_event_verification_creneau.py

Prouve ce que pytest ne peut pas voir : les clics dans le calendrier et dans la liste
d'heures de Django déclenchent bien HTMX, alors qu'ils n'émettent pas « change »
(voir Administration/templates/admin/event/zone_verification_creneau.html).
Les règles elles-mêmes sont testées dans tests/pytest/test_verification_creneau_en_direct.py.
/ Proves that Django's calendar and clock clicks trigger HTMX.
"""

import uuid

import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.e2e, pytest.mark.admin]


def test_la_zone_s_affine_a_chaque_saisie(page, login_as_admin, django_shell):
    nom_de_l_evenement = f"E2E créneau {uuid.uuid4().hex[:8]}"

    # Le 15 du mois suivant : toujours dans la grille après un clic sur « mois suivant ».
    # / The 15th of next month: always in the grid after one click on "next month".
    django_shell(
        "import datetime\n"
        "from django.utils import timezone\n"
        "from BaseBillet.models import Configuration, Event\n"
        "configuration = Configuration.get_solo()\n"
        "assert configuration.verifier_creneau_en_direct, 'La case est décochée sur ce lieu'\n"
        "aujourd_hui = timezone.now().astimezone(configuration.get_tzinfo()).date()\n"
        "mois_suivant = aujourd_hui.replace(day=1) + datetime.timedelta(days=32)\n"
        "debut = datetime.datetime(mois_suivant.year, mois_suivant.month, 15, 9,"
        " tzinfo=configuration.get_tzinfo())\n"
        f"Event.objects.create(name={nom_de_l_evenement!r}, datetime=debut,"
        " end_datetime=debut + datetime.timedelta(hours=2), jauge_max=10)"
    )

    try:
        login_as_admin(page)
        page.goto("/admin/BaseBillet/event/add/")
        zone = page.get_by_test_id("event-verification-creneau")
        evenement_dans_la_zone = zone.get_by_text(nom_de_l_evenement)

        # 1. Une date choisie dans la grille du calendrier : toute la journée s'affiche.
        # / 1. A date picked in the calendar grid: the whole day shows.
        page.locator(".field-datetime a[id^='calendarlink']").first.click()
        calendrier = page.locator("#calendarbox0")
        calendrier.locator(".calendarnav-next").click()
        calendrier.get_by_role("link", name="15", exact=True).click()
        expect(evenement_dans_la_zone).to_be_visible()

        # 2. « Midi » dans la liste d'heures : l'événement de 9 h à 11 h est fini.
        # / 2. "Noon" in the time list: the 9-11 event is over.
        page.locator(".field-datetime a[id^='clocklink']").first.click()
        page.locator("#clockbox0").get_by_role("link", name="Midi").click()
        expect(evenement_dans_la_zone).to_have_count(0)

        # 3. 10:00 au clavier, puis on quitte le champ : il revient.
        # / 3. 10:00 typed, then leaving the field: it comes back.
        heure_de_debut = page.locator("#id_datetime_1")
        heure_de_debut.fill("10:00")
        heure_de_debut.press("Tab")
        expect(evenement_dans_la_zone).to_be_visible()

        # 4. La fin complète : le créneau exact est annoncé occupé.
        # / 4. Full end date: the exact slot is reported as taken.
        page.locator("#id_end_datetime_0").fill(
            page.locator("#id_datetime_0").input_value()
        )
        heure_de_fin = page.locator("#id_end_datetime_1")
        heure_de_fin.fill("10:30")
        heure_de_fin.press("Tab")
        expect(zone).to_contain_text("Ce créneau est déjà occupé")
        expect(evenement_dans_la_zone).to_be_visible()
    finally:
        django_shell(
            "from BaseBillet.models import Event\n"
            f"Event.objects.filter(name={nom_de_l_evenement!r}).delete()"
        )
