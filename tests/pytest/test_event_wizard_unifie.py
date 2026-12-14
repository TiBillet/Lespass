"""
Tests du formulaire event unifié (CHANTIER-03 / EVENT_WIZARD).
/ Tests for the unified event wizard.

LOCALISATION : tests/pytest/test_event_wizard_unifie.py
Réutilise la base de dev (schema lespass) comme test_event_wizard_public.
"""

import io
import uuid as uuidlib

import pytest

from Customers.models import Client


@pytest.fixture(scope="session")
def django_db_setup():
    # Reutilise la base de dev (pas de creation de base de test).
    # / Reuse dev DB (no test DB creation).
    pass


@pytest.fixture(autouse=True, scope="session")
def _enable_db_access(django_db_blocker):
    django_db_blocker.unblock()


def _vraie_image_jpeg():
    """Petite vraie image JPEG (PIL) pour que StdImageField génère ses variations."""
    from PIL import Image
    buffer = io.BytesIO()
    Image.new("RGB", (10, 10), (0, 100, 200)).save(buffer, format="JPEG")
    return buffer.getvalue()


@pytest.mark.django_db
def test_attacher_image_brouillon_migre_vers_images_et_conserve_le_temp():
    """
    L'image temp du brouillon doit être MIGRÉE vers images/ (et plus rester
    dans event_wizard_drafts/). Le fichier temporaire est CONSERVÉ par le
    helper : la création des events est dans transaction.atomic() (doublon
    possible) et un rollback DB n'annule pas une suppression de fichier — la
    suppression se fait par l'appelant APRÈS le commit (step2_event), cf.
    review du 2026-06-11.
    / The draft temp image must be MIGRATED to images/. The temp file is KEPT
    by the helper: event creation runs inside transaction.atomic() and a DB
    rollback does not undo a file deletion — the caller deletes temp files
    AFTER the commit (step2_event).
    """
    from django.core.files.base import ContentFile
    from django.core.files.storage import default_storage
    from django_tenants.utils import tenant_context
    from BaseBillet.views import _attacher_image_brouillon
    from BaseBillet.models import Event

    lespass = Client.objects.get(schema_name="lespass")
    with tenant_context(lespass):
        chemin_temp = f"event_wizard_drafts/test/{uuidlib.uuid4().hex}.jpg"
        default_storage.save(chemin_temp, ContentFile(_vraie_image_jpeg()))
        assert default_storage.exists(chemin_temp)

        # Event transient (on ne sauve pas en DB : on teste juste l'attachement image).
        # / Transient Event (no DB save: we only test the image attachment).
        event = Event(name="Test image wizard")
        _attacher_image_brouillon(event, {"image": chemin_temp})

        # L'image pointe vers images/ (vrai fichier), pas vers le dossier temp.
        # / Image points to images/ (real file), not the temp draft folder.
        assert event.img.name.startswith("images/"), event.img.name
        assert default_storage.exists(event.img.name)
        # Le fichier temporaire est CONSERVÉ (suppression post-commit par
        # l'appelant — un rollback du wizard doit pouvoir réessayer avec l'image).
        # / The temp file is KEPT (post-commit deletion by the caller — a
        # wizard rollback must be able to retry with the image).
        assert default_storage.exists(chemin_temp)

        # Cleanup des fichiers créés par le test.
        default_storage.delete(event.img.name)
        default_storage.delete(chemin_temp)


@pytest.mark.django_db
def test_attacher_image_brouillon_sans_image_ne_fait_rien():
    """Brouillon sans image -> event.img reste vide, pas d'erreur."""
    from django_tenants.utils import tenant_context
    from BaseBillet.views import _attacher_image_brouillon
    from BaseBillet.models import Event

    lespass = Client.objects.get(schema_name="lespass")
    with tenant_context(lespass):
        event = Event(name="Sans image")
        _attacher_image_brouillon(event, {})  # pas de cle "image"
        assert not event.img


def _draft_minimal(nom, tags=""):
    from django.utils import timezone
    return {
        "name": nom,
        "datetime": (timezone.now() + timezone.timedelta(days=10)).isoformat(),
        "long_description": "",
        "tags": tags,
        "jauge_max": None,
    }


@pytest.mark.django_db
def test_creer_event_staff_cree_event_publie():
    """est_staff=True -> event publie (is_proposal=False)."""
    from django.contrib.auth.models import AnonymousUser
    from django_tenants.utils import tenant_context
    from BaseBillet.views import _creer_event_depuis_brouillon
    from BaseBillet.models import Event, PostalAddress

    lespass = Client.objects.get(schema_name="lespass")
    with tenant_context(lespass):
        pa = PostalAddress.objects.first()
        event = _creer_event_depuis_brouillon(
            _draft_minimal("Staff publie test"), pa, AnonymousUser(), est_staff=True)
        try:
            assert event.published is True
            assert event.is_proposal is False
        finally:
            Event.objects.filter(pk=event.pk).delete()


@pytest.mark.django_db
def test_creer_event_public_est_proposition_avec_tag_auto():
    """est_staff=False -> proposition (is_proposal=True) + tag_auto_proposition applique."""
    from django.contrib.auth.models import AnonymousUser
    from django_tenants.utils import tenant_context
    from BaseBillet.views import _creer_event_depuis_brouillon
    from BaseBillet.models import Event, PostalAddress, Tag, FederationConfiguration

    lespass = Client.objects.get(schema_name="lespass")
    with tenant_context(lespass):
        pa = PostalAddress.objects.first()
        tag_auto, _created = Tag.objects.get_or_create(name="Propose-auto-test")
        federation_config = FederationConfiguration.get_solo()
        ancien_tag_id = federation_config.tag_auto_proposition_id
        federation_config.tag_auto_proposition = tag_auto
        federation_config.save()
        try:
            event = _creer_event_depuis_brouillon(
                _draft_minimal("Public proposition test"), pa, AnonymousUser(), est_staff=False)
            assert event.published is False
            assert event.is_proposal is True
            assert tag_auto in event.tag.all()
            Event.objects.filter(pk=event.pk).delete()
        finally:
            federation_config.tag_auto_proposition_id = ancien_tag_id
            federation_config.save()


@pytest.mark.django_db
def test_proposition_non_staff_applique_la_jauge():
    """
    Jauge pour tous : un proposeur non-staff qui renseigne une jauge la voit
    appliquee (jauge_max + show_gauge=True + produit FREERES), tout en restant
    une proposition moderee. Sans jauge -> defaut intact, pas de billetterie.
    / Gauge for everyone: a non-staff proposer's gauge is applied (jauge_max +
    show_gauge + FREERES product) while staying a moderated proposal.
    """
    from django.contrib.auth.models import AnonymousUser
    from django_tenants.utils import tenant_context
    from BaseBillet.views import _creer_event_depuis_brouillon
    from BaseBillet.models import Event, PostalAddress, Product

    lespass = Client.objects.get(schema_name="lespass")
    with tenant_context(lespass):
        pa = PostalAddress.objects.first()
        free_res = Product.objects.filter(
            categorie_article=Product.FREERES, publish=True, archive=False).first()

        # Avec jauge -> appliquee + billetterie de reservation gratuite.
        # / With a gauge -> applied + free-reservation product.
        draft = _draft_minimal("Non-staff jauge test")
        draft["jauge_max"] = 30
        event = _creer_event_depuis_brouillon(draft, pa, AnonymousUser(), est_staff=False)
        try:
            assert event.jauge_max == 30
            assert event.show_gauge is True
            assert event.is_proposal is True  # reste une proposition moderee
            if free_res:
                assert free_res in event.products.all()
        finally:
            Event.objects.filter(pk=event.pk).delete()

        # Sans jauge -> defaut du modele intact, aucune billetterie greffee.
        # / No gauge -> model default untouched, no product attached.
        event2 = _creer_event_depuis_brouillon(
            _draft_minimal("Non-staff sans jauge test"), pa, AnonymousUser(), est_staff=False)
        try:
            assert event2.show_gauge is False
            assert event2.products.count() == 0
        finally:
            Event.objects.filter(pk=event2.pk).delete()


@pytest.mark.django_db
def test_tags_public_uniquement_existants_pas_de_creation():
    """Public : un tag inexistant n'est PAS cree ; un tag existant est applique."""
    from django.contrib.auth.models import AnonymousUser
    from django_tenants.utils import tenant_context
    from BaseBillet.views import _creer_event_depuis_brouillon
    from BaseBillet.models import Event, PostalAddress, Tag

    lespass = Client.objects.get(schema_name="lespass")
    with tenant_context(lespass):
        pa = PostalAddress.objects.first()
        tag_existant, _created = Tag.objects.get_or_create(name="TagExistantTest")
        nom_inexistant = "TagInexistantZZZ999"
        Tag.objects.filter(name=nom_inexistant).delete()
        nb_tags_avant = Tag.objects.count()

        event = _creer_event_depuis_brouillon(
            _draft_minimal("Public tags test", tags=f"TagExistantTest, {nom_inexistant}"),
            pa, AnonymousUser(), est_staff=False)
        try:
            # Le tag inexistant n'a pas ete cree (anti-spam public).
            assert Tag.objects.count() == nb_tags_avant
            assert not Tag.objects.filter(name=nom_inexistant).exists()
            # Le tag existant est applique.
            assert tag_existant in event.tag.all()
        finally:
            Event.objects.filter(pk=event.pk).delete()


@pytest.mark.django_db
def test_garde_acces_anonyme_selon_config():
    """Anonyme + module ON : refuse si anonyme OFF (redirect login), autorise si anonyme ON."""
    from django.test.client import Client as DjangoClient
    from django.urls import reverse
    from django_tenants.utils import tenant_context
    from BaseBillet.models import FederationConfiguration

    lespass = Client.objects.get(schema_name="lespass")
    domain = lespass.domains.first()
    http = DjangoClient(HTTP_HOST=domain.domain)  # client anonyme

    with tenant_context(lespass):
        federation_config = FederationConfiguration.get_solo()
        module_avant = federation_config.module_agenda_participatif
        anonyme_avant = federation_config.proposition_anonyme_autorisee
        # Ce test passe par le formulaire de lieu : un autre lieu doit être autorisé.
        # / This test goes through the place form: another place must be allowed.
        autre_lieu_avant = federation_config.autoriser_un_autre_lieu
        federation_config.autoriser_un_autre_lieu = True
        federation_config.module_agenda_participatif = True
        federation_config.proposition_anonyme_autorisee = False
        federation_config.save()
        try:
            # Anonyme non autorise -> redirige vers la connexion.
            resp = http.get(reverse("event-wizard-place"))
            assert resp.status_code == 302

            # Anonyme autorise -> acces OK (200).
            federation_config.proposition_anonyme_autorisee = True
            federation_config.save()
            resp2 = http.get(reverse("event-wizard-place") + "?modifier=1")
            assert resp2.status_code == 200
        finally:
            federation_config.module_agenda_participatif = module_avant
            federation_config.proposition_anonyme_autorisee = anonyme_avant
            federation_config.autoriser_un_autre_lieu = autre_lieu_avant
            federation_config.save()


@pytest.mark.django_db
def test_proposition_anonyme_cree_user_non_valide_et_le_lie():
    """
    Lot B : un proposeur anonyme -> get_or_create_user(email, send_mail=False)
    cree un compte NON valide (email_valid=False, inactif), SANS OTP, et l'event
    est lie a ce compte (created_by) en restant une proposition moderee.
    / Anonymous proposer -> account created but not validated, no OTP, event
    linked via created_by and kept as a moderated proposal.
    """
    from django_tenants.utils import tenant_context
    from BaseBillet.views import _creer_event_depuis_brouillon
    from BaseBillet.models import Event, PostalAddress
    from AuthBillet.utils import get_or_create_user

    lespass = Client.objects.get(schema_name="lespass")
    email = f"anon-wizard-{uuidlib.uuid4().hex[:8]}@example.org"
    with tenant_context(lespass):
        pa = PostalAddress.objects.first()
        user = get_or_create_user(email, send_mail=False)
        try:
            # Compte cree mais NON valide : la personne validera plus tard.
            # / Account created but NOT validated: the person will validate later.
            assert user is not None
            assert user.email_valid is False
            assert user.is_active is False

            event = _creer_event_depuis_brouillon(
                _draft_minimal("Anon proposition test"), pa, user, est_staff=False)
            # L'event est lie au compte et reste une proposition moderee.
            # / Event linked to the account and kept as a moderated proposal.
            assert event.created_by == user
            assert event.is_proposal is True
            assert event.published is False
        finally:
            Event.objects.filter(created_by=user).delete()
            user.delete()


@pytest.mark.django_db
def test_wizard_map_get_sans_prefill_se_rend_sans_erreur():
    """
    Regression : GET /event/wizard/map/ pour un nouveau lieu saisi A LA MAIN
    (nom en session, AUCUNE fiche Tiers-Lieux choisie) doit renvoyer 200.

    Avant le fix, `_form_carte.html` levait `VariableDoesNotExist` : `prefill`
    etait un dict vide et `valeur|default:prefill.latitude` ne tolere pas une
    cle absente quand elle est resolue comme ARGUMENT de filtre. La vue garantit
    desormais toutes les cles du prefill (vides -> le widget bascule sur Nominatim).
    / Regression: GET map for a hand-typed new place must return 200 (no TL prefill
    in session). The view now guarantees all prefill keys.
    """
    from django.test.client import Client as DjangoClient
    from django.urls import reverse
    from django_tenants.utils import tenant_context
    from BaseBillet.models import FederationConfiguration

    lespass = Client.objects.get(schema_name="lespass")
    domain = lespass.domains.first()
    http = DjangoClient(HTTP_HOST=domain.domain)  # client anonyme

    with tenant_context(lespass):
        federation_config = FederationConfiguration.get_solo()
        module_avant = federation_config.module_agenda_participatif
        anonyme_avant = federation_config.proposition_anonyme_autorisee
        # Créer un lieu suppose qu'un autre lieu soit autorisé.
        # / Creating a place requires another place to be allowed.
        autre_lieu_avant = federation_config.autoriser_un_autre_lieu
        federation_config.autoriser_un_autre_lieu = True
        federation_config.module_agenda_participatif = True
        federation_config.proposition_anonyme_autorisee = True
        federation_config.save()
    try:
        # Nouveau lieu saisi a la main : nom en session, pas de prefill Tiers-Lieux.
        # / Hand-typed new place: name in session, no TL prefill.
        session = http.session
        session["event_wizard_new_address_name"] = "Lieu Sans Prefill Test"
        session.pop("event_wizard_tierslieux_prefill", None)
        session.pop("event_wizard_tierslieux_adresse_recherche", None)
        session.save()

        resp = http.get(reverse("event-wizard-map"))
        assert resp.status_code == 200, (
            "GET map sans prefill doit se rendre (regression VariableDoesNotExist)."
        )
    finally:
        with tenant_context(lespass):
            federation_config.module_agenda_participatif = module_avant
            federation_config.proposition_anonyme_autorisee = anonyme_avant
            federation_config.autoriser_un_autre_lieu = autre_lieu_avant
            federation_config.save()


@pytest.mark.django_db
def test_wizard_place_email_obligatoire_pour_anonyme():
    """
    Lot B : a l'etape 1 du wizard, un visiteur anonyme DOIT fournir un email.
    Sans email -> 422 ; avec email -> 302 + email garde en session.
    / Step 1: an anonymous visitor MUST provide an email. Without -> 422;
    with -> 302 and the email is kept in session.
    """
    from django.test.client import Client as DjangoClient
    from django.urls import reverse
    from django_tenants.utils import tenant_context
    from BaseBillet.models import FederationConfiguration, PostalAddress

    lespass = Client.objects.get(schema_name="lespass")
    domain = lespass.domains.first()
    http = DjangoClient(HTTP_HOST=domain.domain)  # client anonyme

    with tenant_context(lespass):
        federation_config = FederationConfiguration.get_solo()
        module_avant = federation_config.module_agenda_participatif
        anonyme_avant = federation_config.proposition_anonyme_autorisee
        # Ce test passe par le formulaire de lieu : un autre lieu doit être autorisé.
        # / This test goes through the place form: another place must be allowed.
        autre_lieu_avant = federation_config.autoriser_un_autre_lieu
        federation_config.autoriser_un_autre_lieu = True
        federation_config.module_agenda_participatif = True
        federation_config.proposition_anonyme_autorisee = True
        federation_config.save()
        pa = PostalAddress.objects.first()

    try:
        # Sans email -> erreur de validation (422).
        resp = http.post(reverse("event-wizard-place"), {
            "_form_mode": "existing", "postal_address": str(pa.pk),
        })
        assert resp.status_code == 422

        # Avec email -> on passe (302) et l'email est garde en session.
        email = f"anon-place-{uuidlib.uuid4().hex[:8]}@example.org"
        resp2 = http.post(reverse("event-wizard-place"), {
            "_form_mode": "existing", "postal_address": str(pa.pk),
            "email_proposeur": email,
        })
        assert resp2.status_code == 302
        assert http.session.get("event_wizard_email_proposeur") == email
    finally:
        with tenant_context(lespass):
            federation_config.module_agenda_participatif = module_avant
            federation_config.proposition_anonyme_autorisee = anonyme_avant
            federation_config.autoriser_un_autre_lieu = autre_lieu_avant
            federation_config.save()


@pytest.mark.django_db
def test_use_tierslieux_anonyme_garde_email_en_session():
    """
    Regression : choisir un lieu via le recensement national Tiers-Lieux ne
    perdait plus l'email du proposeur anonyme. Le bouton « Utiliser ce lieu »
    est un formulaire DISTINCT du form principal de l'etape 1 ; il poste son
    propre email (injecte par le JS). use-tierslieux doit le garder en session,
    sinon la finalisation renvoie au debut.

    - Sans email -> 302 retour etape 1, rien en session.
    - Avec email -> 302 vers la carte + email garde en session.
    / Regression: picking a place via the national Tiers-Lieux directory used to
    lose the anonymous proposer's email. The "Use this place" button is a SEPARATE
    form; use-tierslieux must keep the email in session.
    """
    from django.test.client import Client as DjangoClient
    from django.urls import reverse
    from django_tenants.utils import tenant_context
    from BaseBillet.models import FederationConfiguration

    lespass = Client.objects.get(schema_name="lespass")
    domain = lespass.domains.first()
    http = DjangoClient(HTTP_HOST=domain.domain)  # client anonyme

    with tenant_context(lespass):
        federation_config = FederationConfiguration.get_solo()
        module_avant = federation_config.module_agenda_participatif
        anonyme_avant = federation_config.proposition_anonyme_autorisee
        # Créer un lieu suppose qu'un autre lieu soit autorisé.
        # / Creating a place requires another place to be allowed.
        autre_lieu_avant = federation_config.autoriser_un_autre_lieu
        federation_config.autoriser_un_autre_lieu = True
        federation_config.module_agenda_participatif = True
        federation_config.proposition_anonyme_autorisee = True
        federation_config.save()

    try:
        # Sans email -> retour etape 1, et rien n'est mis en session.
        # / Without email -> back to step 1, nothing stored.
        resp = http.post(reverse("event-wizard-use-tierslieux"), {
            "name": "Le Tiers-Lieu Test",
        })
        assert resp.status_code == 302
        assert reverse("event-wizard-place") in resp.url
        assert http.session.get("event_wizard_email_proposeur") is None

        # Avec email + nom de lieu -> 302 vers la carte, email garde en session.
        # / With email + place name -> 302 to map, email kept in session.
        email = f"anon-tl-{uuidlib.uuid4().hex[:8]}@example.org"
        resp2 = http.post(reverse("event-wizard-use-tierslieux"), {
            "name": "Le Tiers-Lieu Test",
            "email_proposeur": email,
        })
        assert resp2.status_code == 302
        assert reverse("event-wizard-map") in resp2.url
        assert http.session.get("event_wizard_email_proposeur") == email
        # Le nom du lieu est aussi en session pour l'etape carte.
        # / The place name is also in session for the map step.
        assert http.session.get("event_wizard_new_address_name") == "Le Tiers-Lieu Test"
    finally:
        with tenant_context(lespass):
            federation_config.module_agenda_participatif = module_avant
            federation_config.proposition_anonyme_autorisee = anonyme_avant
            federation_config.autoriser_un_autre_lieu = autre_lieu_avant
            federation_config.save()


def _ouvrir_les_propositions_anonymes(autoriser_un_autre_lieu):
    """
    Allume l'agenda participatif et les propositions anonymes sur `lespass`, avec
    le choix d'un autre lieu autorisé ou non. Renvoie les valeurs d'avant, pour les remettre.
    / Turns on the participatory agenda and anonymous proposals; returns old values.
    """
    from BaseBillet.models import FederationConfiguration

    federation_config = FederationConfiguration.get_solo()
    valeurs_avant = (
        federation_config.module_agenda_participatif,
        federation_config.proposition_anonyme_autorisee,
        federation_config.autoriser_un_autre_lieu,
    )
    federation_config.module_agenda_participatif = True
    federation_config.proposition_anonyme_autorisee = True
    federation_config.autoriser_un_autre_lieu = autoriser_un_autre_lieu
    federation_config.save()
    return valeurs_avant


def _remettre_la_configuration(valeurs_avant):
    """Remet les valeurs d'avant. / Restores the previous values."""
    from BaseBillet.models import FederationConfiguration

    federation_config = FederationConfiguration.get_solo()
    (
        federation_config.module_agenda_participatif,
        federation_config.proposition_anonyme_autorisee,
        federation_config.autoriser_un_autre_lieu,
    ) = valeurs_avant
    federation_config.save()


@pytest.mark.django_db
def test_lieu_impose_saute_l_etape_et_prend_l_adresse_du_lieu():
    """
    Autre lieu non autorisé (valeur par défaut) : l'étape « Lieu » renvoie directement
    à l'étape « Évènements », avec l'adresse du lieu en session, même avec ?modifier=1.
    L'étape « Évènements » demande l'e-mail et n'a ni « Précédent » ni « Modifier ».
    / Imposed place: the place step always jumps to the events step.
    """
    from django.test.client import Client as DjangoClient
    from django.urls import reverse
    from django_tenants.utils import tenant_context
    from BaseBillet.models import Configuration

    lespass = Client.objects.get(schema_name="lespass")
    http = DjangoClient(HTTP_HOST=lespass.get_primary_domain().domain)  # anonyme

    with tenant_context(lespass):
        adresse_du_lieu = Configuration.get_solo().postal_address
        if adresse_du_lieu is None:
            pytest.fail("Le lieu 'lespass' (seed) n'a pas d'adresse postale.")
        valeurs_avant = _ouvrir_les_propositions_anonymes(autoriser_un_autre_lieu=False)
    try:
        reponse_lieu = http.get(reverse("event-wizard-place"))
        assert reponse_lieu.status_code == 302
        assert reponse_lieu.url == reverse("event-wizard-event")
        assert http.session.get("event_wizard_postal_address_pk") == adresse_du_lieu.pk

        reponse_evenements = http.get(reverse("event-wizard-event"))
        assert reponse_evenements.status_code == 200
        page = reponse_evenements.content.decode()
        assert 'data-testid="wizard-events-email"' in page
        assert 'data-testid="wizard-events-prev"' not in page
        assert 'data-testid="wizard-events-change-place"' not in page

        reponse_modifier = http.get(reverse("event-wizard-place") + "?modifier=1")
        assert reponse_modifier.status_code == 302
    finally:
        with tenant_context(lespass):
            _remettre_la_configuration(valeurs_avant)


@pytest.mark.django_db
def test_proposition_anonyme_avec_l_email_de_l_etape_evenements():
    """
    Lieu imposé : l'e-mail arrive avec le formulaire d'envoi. Sans e-mail,
    rien n'est créé. Avec un e-mail, la proposition est créée à l'adresse du lieu,
    liée au compte de cet e-mail.
    / Place not asked: the email comes with the finalize form.
    """
    from django.test.client import Client as DjangoClient
    from django.urls import reverse
    from django_tenants.utils import tenant_context
    from AuthBillet.models import TibilletUser
    from BaseBillet.models import Configuration, Event

    lespass = Client.objects.get(schema_name="lespass")
    http = DjangoClient(HTTP_HOST=lespass.get_primary_domain().domain)  # anonyme
    nom_de_l_evenement = f"Proposition sans lieu {uuidlib.uuid4().hex[:8]}"
    email = f"anon-evenements-{uuidlib.uuid4().hex[:8]}@example.org"

    with tenant_context(lespass):
        adresse_du_lieu = Configuration.get_solo().postal_address
        valeurs_avant = _ouvrir_les_propositions_anonymes(autoriser_un_autre_lieu=False)
    try:
        http.get(reverse("event-wizard-place"))
        session = http.session
        session["event_wizard_event_drafts"] = [_draft_minimal(nom_de_l_evenement)]
        session.save()

        # Sans e-mail : rien n'est créé.
        # / Without email: nothing is created.
        http.post(reverse("event-wizard-event"), {})
        with tenant_context(lespass):
            assert not Event.objects.filter(name=nom_de_l_evenement).exists()

        # Avec e-mail : la proposition est créée, à l'adresse du lieu.
        # / With an email: the proposal is created, at the venue's address.
        reponse = http.post(reverse("event-wizard-event"), {"email_proposeur": email})
        assert reponse.status_code == 302
        assert reponse.url == reverse("event-wizard-done")
        with tenant_context(lespass):
            evenement = Event.objects.get(name=nom_de_l_evenement)
            assert evenement.is_proposal is True
            assert evenement.postal_address == adresse_du_lieu
            assert evenement.created_by.email == email
    finally:
        with tenant_context(lespass):
            Event.objects.filter(name=nom_de_l_evenement).delete()
            TibilletUser.objects.filter(email=email).delete()
            _remettre_la_configuration(valeurs_avant)


@pytest.mark.django_db
def test_les_mentions_proposees_arrivent_dans_la_preparation_de_com():
    """
    Des comptes à mentionner saisis : l'évènement créé a sa préparation de com',
    avec ces comptes et des textes tirés des modèles. Sans mention, aucune
    préparation n'est créée.
    / Typed mentions: the created event has its social networks preparation.
    """
    from django.contrib.auth.models import AnonymousUser
    from django_tenants.utils import tenant_context
    from BaseBillet.views import _creer_event_depuis_brouillon
    from BaseBillet.models import Event, PostalAddress
    from reseaux_sociaux.models import PreparationCommunication

    lespass = Client.objects.get(schema_name="lespass")
    with tenant_context(lespass):
        adresse = PostalAddress.objects.first()
        brouillon_avec_mentions = _draft_minimal(f"Avec mentions {uuidlib.uuid4().hex[:8]}")
        brouillon_avec_mentions["mentions_instagram"] = "@artiste"
        brouillon_avec_mentions["mentions_mastodon"] = "@artiste@pouet.example"
        brouillon_sans_mention = _draft_minimal(f"Sans mention {uuidlib.uuid4().hex[:8]}")

        evenement_avec_mentions = _creer_event_depuis_brouillon(
            brouillon_avec_mentions, adresse, AnonymousUser(), est_staff=False)
        evenement_sans_mention = _creer_event_depuis_brouillon(
            brouillon_sans_mention, adresse, AnonymousUser(), est_staff=False)
        try:
            preparation = PreparationCommunication.objects.get(event=evenement_avec_mentions)
            assert preparation.mentions_instagram == "@artiste"
            assert preparation.mentions_mastodon == "@artiste@pouet.example"
            assert preparation.texte_mastodon != ""
            assert not PreparationCommunication.objects.filter(
                event=evenement_sans_mention
            ).exists()
        finally:
            Event.objects.filter(
                pk__in=[evenement_avec_mentions.pk, evenement_sans_mention.pk]
            ).delete()


@pytest.mark.django_db
def test_les_mentions_saisies_sont_gardees_dans_le_brouillon():
    """
    Le sous-formulaire d'ajout garde les comptes à mentionner dans le brouillon,
    sans espaces autour.
    / The add sub-form keeps the typed mentions in the draft.
    """
    from django.test.client import Client as DjangoClient
    from django.urls import reverse
    from django_tenants.utils import tenant_context

    lespass = Client.objects.get(schema_name="lespass")
    http = DjangoClient(HTTP_HOST=lespass.get_primary_domain().domain)  # anonyme

    with tenant_context(lespass):
        valeurs_avant = _ouvrir_les_propositions_anonymes(autoriser_un_autre_lieu=False)
    try:
        http.get(reverse("event-wizard-place"))
        reponse = http.post(reverse("event-wizard-events-add"), {
            "name": f"Brouillon avec mentions {uuidlib.uuid4().hex[:8]}",
            "datetime": "2030-01-15T19:00",
            "mentions_instagram": "  @artiste  ",
            "mentions_mastodon": "@artiste@pouet.example",
        })
        assert reponse.status_code == 200
        brouillons = http.session.get("event_wizard_event_drafts")
        assert brouillons[-1]["mentions_instagram"] == "@artiste"
        assert brouillons[-1]["mentions_mastodon"] == "@artiste@pouet.example"
    finally:
        with tenant_context(lespass):
            _remettre_la_configuration(valeurs_avant)


def _navigateur_du_staff(lieu):
    """Un client HTTP connecté avec un superadmin du lieu. / A logged-in staff client."""
    from django.test.client import Client as DjangoClient
    from django_tenants.utils import tenant_context
    from AuthBillet.models import TibilletUser

    with tenant_context(lieu):
        superadmin = TibilletUser.objects.filter(
            is_superuser=True, client_admin=lieu
        ).first()
    if superadmin is None:
        pytest.fail("Le lieu 'lespass' (seed) n'a pas de superadmin.")
    navigateur = DjangoClient(HTTP_HOST=lieu.get_primary_domain().domain)
    navigateur.force_login(superadmin)
    return navigateur


@pytest.mark.django_db
def test_le_staff_suit_la_meme_regle_de_lieu():
    """
    Le staff suit la même règle que le public. Autre lieu non autorisé : l'adresse du
    lieu est imposée, pas de lien « Modifier ». Autre lieu autorisé : l'adresse du lieu
    est gardée, et « Modifier » (?modifier=1) ouvre le formulaire de lieu.
    / Staff follows the same place rule as the public.
    """
    from django.urls import reverse
    from django_tenants.utils import tenant_context
    from BaseBillet.models import Configuration, FederationConfiguration

    lespass = Client.objects.get(schema_name="lespass")
    with tenant_context(lespass):
        adresse_du_lieu = Configuration.get_solo().postal_address
        federation_config = FederationConfiguration.get_solo()
        autre_lieu_avant = federation_config.autoriser_un_autre_lieu
    if adresse_du_lieu is None:
        pytest.fail("Le lieu 'lespass' (seed) n'a pas d'adresse postale.")
    navigateur = _navigateur_du_staff(lespass)
    adresse_pour_modifier = f"{reverse('event-wizard-place')}?modifier=1"

    def _regler_l_autre_lieu(valeur):
        with tenant_context(lespass):
            federation_config = FederationConfiguration.get_solo()
            federation_config.autoriser_un_autre_lieu = valeur
            federation_config.save()

    try:
        # --- Autre lieu non autorisé / Another place not allowed ---
        _regler_l_autre_lieu(False)
        reponse_lieu = navigateur.get(reverse("event-wizard-place"))
        assert reponse_lieu.url == reverse("event-wizard-event")
        assert navigateur.session.get("event_wizard_postal_address_pk") == adresse_du_lieu.pk
        page_evenements = navigateur.get(reverse("event-wizard-event")).content.decode()
        assert 'data-testid="wizard-events-change-place"' not in page_evenements
        assert navigateur.get(adresse_pour_modifier).status_code == 302

        # --- Autre lieu autorisé / Another place allowed ---
        _regler_l_autre_lieu(True)
        reponse_lieu = navigateur.get(reverse("event-wizard-place"))
        assert reponse_lieu.url == reverse("event-wizard-event")
        page_evenements = navigateur.get(reverse("event-wizard-event")).content.decode()
        assert f'href="{adresse_pour_modifier}"' in page_evenements
        assert navigateur.get(adresse_pour_modifier).status_code == 200
    finally:
        _regler_l_autre_lieu(autre_lieu_avant)


@pytest.mark.django_db
def test_seuls_les_reseaux_connectes_ont_leur_champ_de_mentions():
    """
    Module « Réseaux sociaux » allumé : seul Mastodon connecté -> seul le champ
    Mastodon ; seul Instagram connecté -> seul le champ Instagram.
    / Only the connected networks get their mentions field.
    """
    from django.urls import reverse
    from django_tenants.utils import tenant_context
    from BaseBillet.models import Configuration
    from reseaux_sociaux.models import ConfigurationReseauxSociaux

    lespass = Client.objects.get(schema_name="lespass")
    navigateur = _navigateur_du_staff(lespass)

    with tenant_context(lespass):
        configuration = Configuration.get_solo()
        module_avant = configuration.module_reseaux_sociaux
        configuration.module_reseaux_sociaux = True
        configuration.save()
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        comptes_avant = (
            configuration_reseaux.mastodon_url_instance,
            configuration_reseaux.mastodon_jeton,
            configuration_reseaux.instagram_identifiant_utilisateur,
            configuration_reseaux.instagram_jeton,
        )

    def _champs_affiches(mastodon_connecte, instagram_connecte):
        """Connecte les réseaux demandés, puis lit l'étape « Évènements »."""
        with tenant_context(lespass):
            configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
            configuration_reseaux.mastodon_url_instance = (
                "https://pouet.example" if mastodon_connecte else None
            )
            configuration_reseaux.mastodon_jeton = None
            if mastodon_connecte:
                configuration_reseaux.set_jeton_mastodon("jeton-de-test")
            configuration_reseaux.instagram_identifiant_utilisateur = (
                "17841400000000000" if instagram_connecte else None
            )
            configuration_reseaux.instagram_jeton = None
            if instagram_connecte:
                configuration_reseaux.set_jeton_instagram("jeton-de-test")
            configuration_reseaux.save()
        navigateur.get(reverse("event-wizard-place"))
        page = navigateur.get(reverse("event-wizard-event")).content.decode()
        return (
            'data-testid="wizard-event-mentions-mastodon"' in page,
            'data-testid="wizard-event-mentions-instagram"' in page,
        )

    try:
        assert _champs_affiches(mastodon_connecte=True, instagram_connecte=False) == (True, False)
        assert _champs_affiches(mastodon_connecte=False, instagram_connecte=True) == (False, True)
        assert _champs_affiches(mastodon_connecte=False, instagram_connecte=False) == (False, False)
    finally:
        with tenant_context(lespass):
            configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
            (
                configuration_reseaux.mastodon_url_instance,
                configuration_reseaux.mastodon_jeton,
                configuration_reseaux.instagram_identifiant_utilisateur,
                configuration_reseaux.instagram_jeton,
            ) = comptes_avant
            configuration_reseaux.save()
            configuration = Configuration.get_solo()
            configuration.module_reseaux_sociaux = module_avant
            configuration.save()
