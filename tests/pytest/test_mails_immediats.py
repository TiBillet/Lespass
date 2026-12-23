"""
Les mails immédiats de l'équipe : proposition d'évènement, adhésion, réservation,
contribution. Une case par mail dans « Envoi des rapports », une seule liste de destinataires.
/ The team's immediate mails, one tick each, one shared recipient list.

LOCALISATION : tests/pytest/test_mails_immediats.py

Code testé / Tested code : BaseBillet/tasks.py (notifier_*), et les endroits qui les
demandent : BaseBillet/views.py (EventWizard), triggers.py (trigger_A), signals.py
(reservation_paid), crowds/views.py, ApiBillet/views.py.
Spec : TECH_DOC/SESSIONS/RECAP_QUOTIDIEN/CHANTIER-03-mails-immediats.md

Lancer / Run : make test ARGS="tests/pytest/test_mails_immediats.py"
"""

from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.contrib.auth.models import AnonymousUser
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from BaseBillet.models import (
    Event,
    FederationConfiguration,
    Membership,
    Paiement_stripe,
    PostalAddress,
    Reservation,
    SaleOrigin,
)
from comptabilite.models import ConfigurationDesRapports
from crowds.models import Contribution, Initiative
from fabriques_panier import (
    creer_adhesion,
    creer_evenement_avec_tarif,
    creer_une_adhesion_active,
    creer_utilisateur,
    client_connecte,
    identifiant_unique,
)
from test_caracterisation_en_ligne import (  # noqa: F401 — `lieu` et la langue sont des fixtures
    _langue_par_defaut_apres_chaque_test,
    adherer_sans_panier,
    arguments_des_taches,
    envoyer_un_evenement_stripe,
    lieu,
    objet_session_de_paiement,
    reserver_des_billets_sans_panier,
    revenir_de_stripe_adhesion,
    revenir_de_stripe_billetterie,
)

pytestmark = pytest.mark.django_db


@contextmanager
def reglages_modifies(adresses=(), **cases):
    """
    Les réglages des envois le temps d'un test, jamais enregistrés : le singleton est en
    cache, partagé avec le serveur de dev, et le rollback ne vide pas ce cache.
    / Mail settings for one test, never saved: the cached singleton is shared with the dev
    server.
    """
    reglages = ConfigurationDesRapports(pk=1, **cases)
    with (
        patch.object(ConfigurationDesRapports, "get_solo", return_value=reglages),
        patch.object(
            ConfigurationDesRapports,
            "adresses_des_destinataires",
            return_value=list(adresses),
        ),
    ):
        yield


def test_seule_la_proposition_d_evenement_est_cochee_par_defaut():
    reglages = ConfigurationDesRapports()
    assert reglages.notifier_les_propositions_d_evenement is True
    assert reglages.notifier_les_adhesions is False
    assert reglages.notifier_les_reservations is False
    assert reglages.notifier_les_contributions is False


# ---------------------------------------------------------------------------
# Quand la tâche est demandée / When the task is requested
# ---------------------------------------------------------------------------


def _proposer_deux_evenements(client, email=None):
    """
    Envoie l'assistant avec deux évènements en brouillon, et rend leurs uuid.
    / Submits the wizard with two draft events, returns their uuids.
    """
    federation = FederationConfiguration.get_solo()
    federation.module_agenda_participatif = True
    federation.proposition_anonyme_autorisee = True
    federation.autoriser_un_autre_lieu = False

    marque = identifiant_unique()
    brouillons = []
    for numero in [1, 2]:
        brouillons.append(
            {
                "name": f"TEST_proposition {marque} {numero}",
                "datetime": (timezone.now() + timedelta(days=numero)).isoformat(),
            }
        )
    with patch.object(FederationConfiguration, "get_solo", return_value=federation):
        client.get(reverse("event-wizard-place"))
        session = client.session
        session["event_wizard_event_drafts"] = brouillons
        session.save()
        donnees = {"email_proposeur": email} if email else {}
        client.post(reverse("event-wizard-event"), donnees)

    uuids = set()
    for evenement in Event.objects.filter(name__contains=marque):
        uuids.add(str(evenement.pk))
    assert len(uuids) == 2
    return uuids


@pytest.mark.parametrize("anonyme", [True, False])
def test_une_proposition_demande_un_seul_mail(
    lieu, django_capture_on_commit_callbacks, anonyme
):
    client = client_connecte(None if anonyme else creer_utilisateur())
    email = f"propose-{identifiant_unique()}@example.org" if anonyme else None

    with reglages_modifies():
        with django_capture_on_commit_callbacks(execute=True):
            uuids = _proposer_deux_evenements(client, email)

    demandes = arguments_des_taches(
        lieu.taches_demandees, "notifier_des_propositions_d_evenement"
    )
    assert len(demandes) == 1
    assert set(demandes[0][0]) == uuids


def test_case_decochee_ou_evenement_de_l_equipe_pas_de_mail(
    lieu, django_capture_on_commit_callbacks
):
    administrateur = creer_utilisateur()
    administrateur.client_admin.add(lieu.tenant)

    with django_capture_on_commit_callbacks(execute=True):
        with reglages_modifies(notifier_les_propositions_d_evenement=False):
            _proposer_deux_evenements(client_connecte(creer_utilisateur()))
        with reglages_modifies():
            _proposer_deux_evenements(client_connecte(administrateur))

    assert (
        arguments_des_taches(
            lieu.taches_demandees, "notifier_des_propositions_d_evenement"
        )
        == []
    )


@pytest.mark.parametrize("case_cochee", [True, False])
def test_adhesion_payee_en_ligne(lieu, django_capture_on_commit_callbacks, case_cochee):
    acheteur = creer_utilisateur()
    client = client_connecte(acheteur)
    produit = creer_adhesion(prix="15.00")

    with reglages_modifies(notifier_les_adhesions=case_cochee):
        with django_capture_on_commit_callbacks(execute=True):
            adherer_sans_panier(client, acheteur, produit.tarif)
        adhesion = Membership.objects.get(user=acheteur, price=produit.tarif)

        # Pas encore payée : aucun mail.
        # / Not paid yet: no mail.
        assert (
            arguments_des_taches(lieu.taches_demandees, "notifier_une_adhesion") == []
        )

        # Le retour de Stripe, rejoué (touche F5) : un seul mail.
        # / The Stripe return, replayed (F5): one mail only.
        for _passage in range(2):
            with django_capture_on_commit_callbacks(execute=True):
                revenir_de_stripe_adhesion(client, adhesion.stripe_paiement.get())

    attendu = [(str(adhesion.uuid),)] if case_cochee else []
    assert (
        arguments_des_taches(lieu.taches_demandees, "notifier_une_adhesion") == attendu
    )


@pytest.mark.parametrize(
    "origine, source_du_paiement, mail_attendu",
    [
        (SaleOrigin.API, None, True),
        (SaleOrigin.LESPASS, Paiement_stripe.FRONT_BILLETTERIE, True),
        (SaleOrigin.LESPASS, Paiement_stripe.INVOICE, False),  # renouvellement
        (SaleOrigin.ADMIN, None, False),
        (SaleOrigin.LABOUTIK, None, False),
    ],
)
def test_adhesion_selon_l_origine(
    lieu, django_capture_on_commit_callbacks, origine, source_du_paiement, mail_attendu
):
    from BaseBillet.triggers import demander_le_mail_immediat_d_une_nouvelle_adhesion

    adhesion = creer_une_adhesion_active(creer_utilisateur(), creer_adhesion())
    paiement = None
    if source_du_paiement:
        paiement = SimpleNamespace(source=source_du_paiement)
    ligne = SimpleNamespace(sale_origin=origine, paiement_stripe=paiement)

    with reglages_modifies(notifier_les_adhesions=True):
        with django_capture_on_commit_callbacks(execute=True):
            demander_le_mail_immediat_d_une_nouvelle_adhesion(adhesion, ligne)

    demandes = arguments_des_taches(lieu.taches_demandees, "notifier_une_adhesion")
    assert (len(demandes) == 1) is mail_attendu


@pytest.mark.parametrize("case_cochee", [True, False])
def test_reservation_payee_en_ligne(
    lieu, django_capture_on_commit_callbacks, case_cochee
):
    acheteur = creer_utilisateur()
    client = client_connecte(acheteur)
    concert = creer_evenement_avec_tarif(prix="10.00")

    with reglages_modifies(notifier_les_reservations=case_cochee):
        with django_capture_on_commit_callbacks(execute=True):
            reserver_des_billets_sans_panier(
                client, acheteur, concert.evenement, {concert.tarif: 2}
            )
        reservation = Reservation.objects.get(
            user_commande=acheteur, event=concert.evenement
        )
        assert (
            arguments_des_taches(lieu.taches_demandees, "notifier_une_reservation")
            == []
        )

        with django_capture_on_commit_callbacks(execute=True):
            revenir_de_stripe_billetterie(client, reservation.paiements.get())

            # « Payée » enregistrée une 2e fois : la machine à états repasse, sans 2e mail.
            # / Saved as "paid" again: the state machine runs again, without a 2nd mail.
            reservation.refresh_from_db()
            assert reservation.status == Reservation.PAID
            reservation.save()

    # La machine à états est bien passée deux fois (un webhook par passage).
    # / The state machine did run twice (one webhook per run).
    assert len(arguments_des_taches(lieu.taches_demandees, "webhook_reservation")) == 2
    attendu = [(str(reservation.pk),)] if case_cochee else []
    assert (
        arguments_des_taches(lieu.taches_demandees, "notifier_une_reservation")
        == attendu
    )


def _creer_une_contribution_en_attente():
    projet = Initiative.objects.create(name=f"TEST_projet {identifiant_unique()}")
    contributeur = creer_utilisateur()
    paiement = Paiement_stripe.objects.create(
        user=contributeur,
        status=Paiement_stripe.PENDING,
        source=Paiement_stripe.FRONT_CROWDS,
        checkout_session_id_stripe=f"cs_test_{identifiant_unique()}",
    )
    return Contribution.objects.create(
        initiative=projet,
        contributor=contributeur,
        contributor_name="Ada Lovelace",
        amount=2550,
        paiement_stripe=paiement,
    )


def _stripe_confirme_le_paiement(paiement):
    Paiement_stripe.objects.filter(pk=paiement.pk).update(status=Paiement_stripe.PAID)


@pytest.mark.parametrize("case_cochee", [True, False])
@pytest.mark.parametrize("webhook_en_premier", [True, False])
def test_contribution_payee_un_seul_mail(
    lieu, django_capture_on_commit_callbacks, case_cochee, webhook_en_premier
):
    """
    Le webhook et le retour du navigateur arrivent tous les deux : un seul mail.
    / The webhook and the browser return both arrive: one mail only.
    """
    contribution = _creer_une_contribution_en_attente()
    paiement = contribution.paiement_stripe

    def revenir_sur_le_site():
        client_connecte().get(
            reverse(
                "contribution-stripe-return",
                args=[contribution.initiative_id, contribution.pk, paiement.uuid],
            )
        )

    def recevoir_le_webhook():
        session = objet_session_de_paiement(lieu, paiement.checkout_session_id_stripe)
        session["metadata"]["contribution_uuid"] = str(contribution.pk)
        envoyer_un_evenement_stripe("checkout.session.completed", session)

    etapes = [revenir_sur_le_site, recevoir_le_webhook]
    if webhook_en_premier:
        etapes.reverse()

    with (
        reglages_modifies(notifier_les_contributions=case_cochee),
        patch.object(
            Paiement_stripe,
            "update_checkout_status",
            autospec=True,
            side_effect=_stripe_confirme_le_paiement,
        ),
    ):
        for numero, etape in enumerate(etapes):
            with django_capture_on_commit_callbacks(execute=True):
                etape()
            # La première étape suffit à demander le mail.
            # / The first step alone requests the mail.
            contribution.refresh_from_db()
            assert contribution.payment_status == Contribution.PaymentStatus.PAID, (
                numero
            )

    attendu = [(str(contribution.pk),)] if case_cochee else []
    assert (
        arguments_des_taches(lieu.taches_demandees, "notifier_une_contribution")
        == attendu
    )


# ---------------------------------------------------------------------------
# Le mail / The mail
# ---------------------------------------------------------------------------


def _les_quatre_mails_a_envoyer():
    """
    Une demande par mail : (tâche, argument, textes attendus dans le mail, lien du bouton).
    / One request per mail: (task, argument, expected texts, button link).
    """
    from BaseBillet.tasks import (
        notifier_des_propositions_d_evenement,
        notifier_une_adhesion,
        notifier_une_contribution,
        notifier_une_reservation,
    )
    from BaseBillet.views import _creer_event_depuis_brouillon

    personne = creer_utilisateur(prenom="Ada", nom="Lovelace")
    evenement = _creer_event_depuis_brouillon(
        {
            "name": f"TEST_proposition {identifiant_unique()}",
            "datetime": (timezone.now() + timedelta(days=3)).isoformat(),
        },
        PostalAddress.objects.first(),
        AnonymousUser(),
        est_staff=False,
    )
    evenement.created_by = personne
    evenement.save()
    produit = creer_adhesion(prix="15.00")
    adhesion = creer_une_adhesion_active(personne, produit)
    concert = creer_evenement_avec_tarif(prix="10.00")
    reservation = Reservation.objects.create(
        user_commande=personne, event=concert.evenement
    )
    contribution = _creer_une_contribution_en_attente()

    return [
        (
            notifier_des_propositions_d_evenement,
            [str(evenement.pk)],
            [evenement.name, personne.email],
            f"/admin/BaseBillet/event/{evenement.pk}/change/",
        ),
        (
            notifier_une_adhesion,
            str(adhesion.uuid),
            [produit.produit.name, personne.email],
            f"/admin/BaseBillet/membership/{adhesion.pk}/change/",
        ),
        (
            notifier_une_reservation,
            str(reservation.pk),
            [concert.evenement.name, personne.email],
            f"/admin/BaseBillet/reservation/{reservation.pk}/change/",
        ),
        (
            notifier_une_contribution,
            str(contribution.pk),
            [contribution.initiative.name, "Ada Lovelace", "25,50"],
            f"/admin/crowds/initiative/{contribution.initiative_id}/change/",
        ),
    ]


def test_chaque_mail_part_aux_destinataires_de_la_liste(lieu):
    destinataires = ["un@example.org", "deux@example.org"]
    with reglages_modifies(destinataires):
        for tache, argument, textes_attendus, lien in _les_quatre_mails_a_envoyer():
            mail.outbox.clear()
            assert tache(argument) is True, tache.name

            (message,) = mail.outbox
            html = message.alternatives[0][0]
            assert message.to == destinataires
            for texte in textes_attendus:
                assert texte in html, (tache.name, texte)
            assert lien in html, tache.name
            assert "/admin/comptabilite/configurationdesrapports/" in html


def test_liste_vide_aucun_mail(lieu):
    with reglages_modifies([]):
        for tache, argument, _textes, _lien in _les_quatre_mails_a_envoyer():
            assert tache(argument) is False, tache.name
    assert mail.outbox == []


def test_les_liens_des_mails_existent_dans_l_admin(lieu):
    """Les adresses écrites en dur mènent à une vraie page d'admin.
    / Hard-coded addresses resolve to real admin pages."""
    from django.urls import resolve

    for _tache, _argument, _textes, lien in _les_quatre_mails_a_envoyer():
        assert resolve(lien).url_name.endswith("_change")
