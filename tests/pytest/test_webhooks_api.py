"""
Tests de l'API v2 des webhooks : lister, créer, supprimer. Et de leur envoi.
/ Webhooks API v2 tests: list, create, delete. And their sending.

LOCALISATION : tests/pytest/test_webhooks_api.py

Code testé / Tested code : api_v2/views_webhooks.py, api_v2/serializers_webhooks.py,
BaseBillet/models.py (ExternalApiKey.webhook, Webhook), BaseBillet/tasks.py
(envoyer_au_webhook), Administration/utils.py (valider_l_adresse_d_un_webhook)

Un outil d'automatisation (n8n, par exemple) crée son webhook quand on active son
déclencheur et le supprime quand on l'arrête. Aucun test n'appelle une vraie adresse.
/ An automation tool creates and deletes its own webhooks. No test calls a real URL.

Lancer / Run : make test ARGS="tests/pytest/test_webhooks_api.py"
"""

import hmac
import io
import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import requests
from celery.exceptions import Retry
from django.urls import reverse
from django.utils import timezone
from django_tenants.utils import schema_context, tenant_context

from api_v2.serializers_webhooks import MOT_DE_L_EVENEMENT
from BaseBillet.models import Membership, Reservation, Webhook
from BaseBillet.tasks import (
    SECONDES_AVANT_CHAQUE_NOUVEL_ESSAI_D_UN_WEBHOOK,
    envoyer_au_webhook,
    webhook_membership,
    webhook_reservation,
)
from fabriques_cle_api import client_avec_une_cle_api
from fabriques_panier import creer_evenement_avec_tarif, creer_utilisateur

pytestmark = pytest.mark.django_db

ROUTE = "/api/v2/webhooks/"
ADRESSE = "https://n8n.example.org/webhook/abc"


@pytest.fixture
def lieu(tenant):
    """
    Le lieu `lespass` sans aucun webhook, et un client de l'API avec tous les droits utiles.
    / The venue without webhooks, and an API client with every useful right.
    """
    with tenant_context(tenant):
        Webhook.objects.all().delete()
        yield SimpleNamespace(
            tenant=tenant,
            api=client_avec_une_cle_api(
                tenant, webhook=True, membership=True, reservation=True
            ),
        )


def demander_un_webhook(api, mot, adresse=ADRESSE):
    """Demande un webhook à l'API. / Asks the API for a webhook."""
    return api.post(ROUTE, {"object": mot, "target": adresse}, format="json")


def creer_un_webhook(evenement=Webhook.MEMBERSHIP_V, adresse=ADRESSE, active=True):
    """Un webhook déjà là, comme créé dans l'admin. / An existing webhook."""
    return Webhook.objects.create(event=evenement, url=adresse, active=active)


# ---------------------------------------------------------------------------
# Lister, créer, supprimer / List, create, delete
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "mot, evenement_du_modele",
    [("membership", Webhook.MEMBERSHIP_V), ("reservation", Webhook.RESERVATION_V)],
)
def test_creer_un_webhook(lieu, mot, evenement_du_modele):
    reponse = demander_un_webhook(lieu.api, mot)

    assert reponse.status_code == 201, reponse.content
    webhook = Webhook.objects.get()
    assert webhook.event == evenement_du_modele
    assert webhook.url == ADRESSE
    assert webhook.active is True
    assert reponse.json() == {
        "@context": "https://schema.org",
        "@type": "SubscribeAction",
        "identifier": str(webhook.pk),
        "object": mot,
        "target": ADRESSE,
        "additionalProperty": [
            {"@type": "PropertyValue", "name": "active", "value": True},
            {
                "@type": "PropertyValue",
                "name": "secret",
                "value": webhook.secret_de_signature(),
            },
        ],
    }


def test_lister_donne_tous_les_webhooks_du_lieu(lieu):
    webhook_actif = creer_un_webhook(Webhook.MEMBERSHIP_V)
    webhook_inactif = creer_un_webhook(Webhook.RESERVATION_V, active=False)

    premier, second = lieu.api.get(ROUTE).json()["results"]

    assert premier["identifier"] == str(webhook_actif.pk)
    assert premier["object"] == "membership"
    assert premier["additionalProperty"][0]["value"] is True
    assert second["identifier"] == str(webhook_inactif.pk)
    assert second["object"] == "reservation"
    assert second["additionalProperty"][0]["value"] is False


def test_la_liste_ne_donne_pas_les_secrets(lieu):
    # Sinon une clé sans accès aux adhésions pourrait imiter un envoi.
    # / Otherwise a key without membership access could forge a call.
    webhook = creer_un_webhook()

    reponse = lieu.api.get(ROUTE)

    assert webhook.secret_de_signature() not in reponse.content.decode()


def test_supprimer_un_webhook(lieu):
    webhook = creer_un_webhook()
    assert lieu.api.delete(f"{ROUTE}{webhook.pk}/").status_code == 204
    assert not Webhook.objects.exists()


@pytest.mark.parametrize("identifiant", ["0", "abc"])
def test_un_identifiant_inconnu_ou_mal_forme_donne_404(lieu, identifiant):
    assert lieu.api.delete(f"{ROUTE}{identifiant}/").status_code == 404


def test_chaque_evenement_du_modele_a_un_mot_dans_l_api():
    # Un évènement sans mot donnerait une erreur 500 à la liste des webhooks du lieu.
    # / An event without a word would break the venue's webhook list (500).
    for evenement, _libelle in Webhook.EVENT_CHOICES:
        assert evenement in MOT_DE_L_EVENEMENT


# ---------------------------------------------------------------------------
# Redemander le même webhook / Asking for the same webhook again
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("deja_actif", [True, False])
def test_redemander_le_meme_webhook_le_garde_unique_et_actif(lieu, deja_actif):
    # Inactif : TiBillet l'a désactivé après des envois ratés.
    # / Inactive: TiBillet turned it off after failed calls.
    webhook = creer_un_webhook(active=deja_actif)

    reponse = demander_un_webhook(lieu.api, "membership")

    assert reponse.status_code == 200, reponse.content
    assert reponse.json()["identifier"] == str(webhook.pk)
    assert reponse.json()["additionalProperty"][0]["value"] is True
    assert Webhook.objects.get().active is True


def test_redemander_le_meme_webhook_redonne_son_secret(lieu):
    # Un outil qui a perdu le secret peut le redemander. / A tool can ask for it again.
    webhook = creer_un_webhook()

    reponse = demander_un_webhook(lieu.api, "membership")

    secret = {
        "@type": "PropertyValue",
        "name": "secret",
        "value": webhook.secret_de_signature(),
    }
    assert secret in reponse.json()["additionalProperty"]


def test_un_doublon_inactif_reste_inactif(lieu):
    # Deux fiches identiques créées dans l'admin : en réactiver une seconde enverrait
    # chaque adhésion deux fois. / Two identical admin records: only one stays active.
    doublon_inactif = creer_un_webhook(active=False)
    webhook_actif = creer_un_webhook(active=True)

    reponse = demander_un_webhook(lieu.api, "membership")

    assert reponse.json()["identifier"] == str(webhook_actif.pk)
    doublon_inactif.refresh_from_db()
    assert doublon_inactif.active is False


def test_la_meme_adresse_peut_suivre_les_deux_evenements(lieu):
    creer_un_webhook(Webhook.MEMBERSHIP_V)
    assert demander_un_webhook(lieu.api, "reservation").status_code == 201
    assert Webhook.objects.filter(url=ADRESSE, active=True).count() == 2


# ---------------------------------------------------------------------------
# Les droits de la clé / Key rights
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "methode, route",
    [("get", ROUTE), ("post", ROUTE), ("delete", f"{ROUTE}1/")],
)
def test_sans_le_droit_webhook_tout_est_refuse(lieu, methode, route):
    api_sans_le_droit = client_avec_une_cle_api(
        lieu.tenant, membership=True, reservation=True
    )

    appel_http = getattr(api_sans_le_droit, methode)

    assert appel_http(route).status_code == 403


@pytest.mark.parametrize(
    "mot, droits_sans_ces_donnees",
    [
        ("membership", {"webhook": True, "reservation": True}),
        ("reservation", {"webhook": True, "membership": True}),
    ],
)
def test_creer_demande_aussi_le_droit_sur_les_donnees_envoyees(
    lieu, mot, droits_sans_ces_donnees
):
    # Sinon une clé sans accès aux adhésions recevrait les données des membres.
    # / Otherwise a key without membership access would receive members' data.
    api_limitee = client_avec_une_cle_api(lieu.tenant, **droits_sans_ces_donnees)

    reponse = demander_un_webhook(api_limitee, mot)

    assert reponse.status_code == 403
    assert mot in reponse.json()["detail"]
    assert not Webhook.objects.exists()


def test_le_droit_webhook_se_coche_dans_l_admin(admin_client):
    reponse = admin_client.get(reverse("staff_admin:BaseBillet_externalapikey_add"))
    assert reponse.status_code == 200
    assert 'name="webhook"' in reponse.content.decode()


# ---------------------------------------------------------------------------
# Entrées refusées / Refused inputs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "corps",
    [
        {},
        {"object": "MV", "target": ADRESSE},
        {"object": "membership", "target": "pas une adresse"},
        {"object": "membership", "target": ADRESSE + "a" * 200},
    ],
)
def test_une_entree_invalide_donne_400_et_ne_cree_rien(lieu, corps):
    reponse = lieu.api.post(ROUTE, corps, format="json")
    assert reponse.status_code == 400, reponse.content
    assert not Webhook.objects.exists()


# Refusées par l'API et par l'admin : sans https, des données personnelles partiraient en
# clair. Et il faut un nom de domaine, pas une adresse IP.
# / Refused by the API and the admin: without https, personal data would travel in clear.
# And a domain name is needed, not an IP address.
ADRESSES_REFUSEES = [
    "http://n8n.example.org/abc",
    "https://203.0.113.10/abc",
    "https://[2001:db8::10]/abc",
]


@pytest.mark.parametrize("adresse", ADRESSES_REFUSEES)
def test_l_api_refuse_une_adresse_sans_https_ou_avec_une_ip(lieu, adresse):
    reponse = demander_un_webhook(lieu.api, "membership", adresse)
    assert reponse.status_code == 400, reponse.content
    assert "https://" in reponse.json()["target"][0]
    assert not Webhook.objects.exists()


@pytest.mark.parametrize("adresse", ADRESSES_REFUSEES)
def test_l_admin_refuse_les_memes_adresses(lieu, admin_client, adresse):
    fiche = {"url": adresse, "event": Webhook.MEMBERSHIP_V}
    reponse = admin_client.post(reverse("staff_admin:BaseBillet_webhook_add"), fiche)
    assert "https://" in reponse.context["adminform"].form.errors["url"][0]
    assert not Webhook.objects.exists()


@pytest.mark.parametrize(
    "adresse",
    [ADRESSE, "https://n8n.example.org", "https://N8N.example.org:5678/abc?a=1"],
)
def test_l_admin_accepte_https_et_un_nom_de_domaine(lieu, admin_client, adresse):
    fiche = {"url": adresse, "event": Webhook.MEMBERSHIP_V}
    admin_client.post(reverse("staff_admin:BaseBillet_webhook_add"), fiche)
    assert Webhook.objects.get().url == adresse


def test_une_adresse_en_http_est_acceptee_en_developpement(lieu, settings):
    # Pour essayer avec un outil lancé sur sa machine. / To try with a local tool.
    settings.DEBUG = True
    reponse = demander_un_webhook(lieu.api, "membership", "http://localhost:5678/abc")
    assert reponse.status_code == 201, reponse.content


# ---------------------------------------------------------------------------
# L'envoi : BaseBillet/tasks.py / Sending
# ---------------------------------------------------------------------------


def reponse_http(requete, statut=200, contenu=b"", redirection=None):
    """La réponse du serveur appelé. / The called server's response."""
    reponse = requests.Response()
    reponse.status_code = statut
    reponse.raw = io.BytesIO(contenu)
    # Sans `request` et `url`, `requests` ne suit pas la redirection.
    # / Without `request` and `url`, `requests` does not follow the redirect.
    reponse.request = requete
    reponse.url = requete.url
    if redirection:
        reponse.headers["Location"] = redirection
    return reponse


@pytest.fixture
def reseau():
    """
    Remplace la dernière étape de `requests` : aucune requête ne sort, mais `requests` suit
    les redirections comme en vrai. Par défaut, le serveur appelé répond 200.
    Celery fait chaque envoi sur place, et les nouveaux essais sans attendre.
    / Replaces the last step of `requests`, which still follows redirects by itself.
    Celery makes each call on the spot, and the new attempts without waiting.
    """

    def envoyer_sur_place(*arguments):
        envoyer_au_webhook.apply(arguments).get()

    with (
        patch("requests.adapters.HTTPAdapter.send") as envoi_http,
        patch.object(envoyer_au_webhook, "delay", envoyer_sur_place),
    ):
        envoi_http.side_effect = lambda requete, **options: reponse_http(requete)
        yield envoi_http


def adresses_appelees(reseau):
    """Les adresses appelées, dans l'ordre. / The called URLs, in order."""
    return [appel.args[0].url for appel in reseau.call_args_list]


def creer_une_adhesion():
    return Membership.objects.create(
        deadline=timezone.localtime() + timedelta(days=30),
        last_name="TestWebhookApi",
        contribution_value=1,
    )


def test_un_webhook_cree_par_l_api_recoit_les_adhesions_en_json(lieu, reseau):
    demander_un_webhook(lieu.api, "membership")

    webhook_membership(creer_une_adhesion().pk)

    assert adresses_appelees(reseau) == [ADRESSE]
    requete = reseau.call_args.args[0]
    assert requete.method == "POST"
    assert requete.headers["Content-Type"] == "application/json"
    corps_envoye = json.loads(requete.body)
    assert corps_envoye["object"] == "membership"
    assert corps_envoye["last_name"] == "TestWebhookApi"


def test_un_webhook_cree_par_l_api_recoit_toute_la_reservation_en_json(lieu, reseau):
    demander_un_webhook(lieu.api, "reservation")
    reservation = Reservation.objects.create(
        user_commande=creer_utilisateur(), event=creer_evenement_avec_tarif().evenement
    )

    webhook_reservation(reservation.pk)

    assert adresses_appelees(reseau) == [ADRESSE]
    requete = reseau.call_args.args[0]
    assert requete.method == "POST"
    assert requete.headers["Content-Type"] == "application/json"
    # Quatre champs propres au webhook, puis la même réservation que dans l'API.
    # / Four webhook fields, then the same booking as in the API.
    reservation_dans_l_api = lieu.api.get(f"/api/v2/reservations/{reservation.pk}/")
    assert json.loads(requete.body) == {
        "object": "reservation",
        "uuid": str(reservation.pk),
        "state": reservation.status,
        "datetime": str(reservation.datetime),
        **reservation_dans_l_api.json(),
    }


def test_l_envoi_verifie_le_certificat_et_limite_l_attente(lieu, reseau, settings):
    settings.DEBUG = False
    creer_un_webhook()

    webhook_membership(creer_une_adhesion().pk)

    assert reseau.call_args.kwargs["verify"]
    assert reseau.call_args.kwargs["timeout"] == 2


def test_un_envoi_rate_est_reessaye_sans_desactiver_le_webhook(lieu, reseau):
    # Le serveur redémarre : il répond mal une fois, puis normalement.
    # / The server restarts: one bad answer, then a good one.
    webhook = creer_un_webhook()
    statuts = iter([503, 200])
    reseau.side_effect = lambda requete, **options: reponse_http(
        requete, statut=next(statuts)
    )

    webhook_membership(creer_une_adhesion().pk)

    assert adresses_appelees(reseau) == [ADRESSE, ADRESSE]
    webhook.refresh_from_db()
    assert webhook.active is True


def test_un_nouvel_essai_envoie_l_adhesion_a_jour(lieu, reseau):
    creer_un_webhook()
    adhesion = creer_une_adhesion()

    def corriger_le_nom_puis_echouer(requete, **options):
        Membership.objects.filter(pk=adhesion.pk).update(last_name="Lovelace")
        return reponse_http(requete, statut=503)

    reseau.side_effect = corriger_le_nom_puis_echouer

    webhook_membership(adhesion.pk)

    premier_envoi = json.loads(reseau.call_args_list[0].args[0].body)
    deuxieme_envoi = json.loads(reseau.call_args_list[1].args[0].body)
    assert premier_envoi["last_name"] == "TestWebhookApi"
    assert deuxieme_envoi["last_name"] == "Lovelace"


def test_un_webhook_decoche_entre_deux_essais_n_est_plus_appele(lieu, reseau):
    creer_un_webhook()

    def decocher_actif_puis_echouer(requete, **options):
        Webhook.objects.update(active=False)
        return reponse_http(requete, statut=503)

    reseau.side_effect = decocher_actif_puis_echouer

    webhook_membership(creer_une_adhesion().pk)

    assert adresses_appelees(reseau) == [ADRESSE]


@pytest.mark.parametrize(
    "nouveaux_essais_deja_faits, secondes_d_attente", [(0, 60), (1, 300), (2, 1800)]
)
def test_l_attente_avant_chaque_nouvel_essai(
    lieu, reseau, nouveaux_essais_deja_faits, secondes_d_attente
):
    envoi = (creer_un_webhook().pk, creer_une_adhesion().pk)
    reseau.side_effect = lambda requete, **options: reponse_http(requete, statut=503)

    with patch.object(envoyer_au_webhook, "retry", side_effect=Retry) as nouvel_essai:
        envoyer_au_webhook.apply(envoi, retries=nouveaux_essais_deja_faits)

    nouvel_essai.assert_called_once_with(countdown=secondes_d_attente)


def test_les_attentes_restent_sous_la_limite_de_redis(settings):
    # Au-delà, Redis redonne la tâche, et l'envoi part plusieurs fois.
    # / Beyond it, Redis delivers the task again, and the call is made several times.
    limite_de_redis = settings.CELERY_BROKER_TRANSPORT_OPTIONS["visibility_timeout"]
    assert max(SECONDES_AVANT_CHAQUE_NOUVEL_ESSAI_D_UN_WEBHOOK) < limite_de_redis


def test_quatre_essais_rates_desactivent_le_webhook_et_gardent_la_reponse(lieu, reseau):
    webhook = creer_un_webhook()
    reseau.side_effect = lambda requete, **options: reponse_http(
        requete, statut=500, contenu=b"panne"
    )

    webhook_membership(creer_une_adhesion().pk)

    assert adresses_appelees(reseau) == [ADRESSE] * 4
    webhook.refresh_from_db()
    assert webhook.active is False
    assert "500" in webhook.last_response
    assert "panne" in webhook.last_response


def test_un_serveur_injoignable_n_arrete_pas_les_autres_webhooks(lieu, reseau):
    webhook_injoignable = creer_un_webhook(
        adresse="https://injoignable.example.org/abc"
    )
    webhook_qui_marche = creer_un_webhook()

    def repondre(requete, **options):
        if requete.url == webhook_injoignable.url:
            raise requests.ConnectionError("serveur injoignable")
        return reponse_http(requete)

    reseau.side_effect = repondre

    webhook_membership(creer_une_adhesion().pk)

    webhook_injoignable.refresh_from_db()
    assert webhook_injoignable.active is False
    assert "serveur injoignable" in webhook_injoignable.last_response
    webhook_qui_marche.refresh_from_db()
    assert webhook_qui_marche.active is True
    assert "200" in webhook_qui_marche.last_response


@pytest.fixture
def webhook_supprime_pendant_l_envoi(lieu, reseau):
    """
    En mode test, n8n supprime son webhook dès qu'il a reçu l'évènement, avant que TiBillet
    ait noté la réponse. / In test mode, n8n deletes its webhook before TiBillet is done.
    """
    webhook = creer_un_webhook()

    def supprimer_puis_repondre(requete, **options):
        lieu.api.delete(f"{ROUTE}{webhook.pk}/")
        return reponse_http(requete)

    reseau.side_effect = supprimer_puis_repondre
    return webhook


def test_un_webhook_supprime_pendant_l_envoi_ne_revient_pas(
    reseau, webhook_supprime_pendant_l_envoi
):
    webhook_membership(creer_une_adhesion().pk)

    assert adresses_appelees(reseau) == [ADRESSE]
    assert not Webhook.objects.exists()


def cliquer_sur_le_bouton_test(admin_client, webhook):
    """Le bouton « Test » de la fiche du webhook. / The webhook page's "Test" button."""
    adresse_du_bouton = reverse(
        "staff_admin:BaseBillet_webhook_test_webhook", args=[webhook.pk]
    )
    return admin_client.get(adresse_du_bouton, HTTP_REFERER="/admin/")


@pytest.mark.parametrize("actif", [True, False])
def test_le_bouton_test_appelle_une_fois_ce_webhook_sans_le_desactiver(
    lieu, reseau, admin_client, actif
):
    creer_un_webhook(adresse="https://un-autre.example.org/abc")
    webhook_a_tester = creer_un_webhook(active=actif)
    creer_une_adhesion()
    reseau.side_effect = lambda requete, **options: reponse_http(requete, statut=500)

    cliquer_sur_le_bouton_test(admin_client, webhook_a_tester)

    assert adresses_appelees(reseau) == [ADRESSE]
    webhook_a_tester.refresh_from_db()
    assert webhook_a_tester.active is actif


def test_le_bouton_test_de_l_admin_marche_si_le_webhook_est_supprime_pendant_l_envoi(
    reseau, webhook_supprime_pendant_l_envoi, admin_client
):
    creer_une_adhesion()

    reponse = cliquer_sur_le_bouton_test(admin_client, webhook_supprime_pendant_l_envoi)

    assert adresses_appelees(reseau) == [ADRESSE]
    assert reponse.status_code == 302
    assert reponse.url == reverse("staff_admin:BaseBillet_webhook_changelist")


@pytest.mark.parametrize("adresse", [ADRESSE, ADRESSE.replace("https", "HTTPS")])
def test_une_adresse_https_ne_mene_jamais_a_une_adresse_http(lieu, reseau, adresse):
    # Sinon, après une redirection, des données personnelles pourraient passer en clair.
    # / Otherwise, after a redirect, personal data could travel in clear.
    webhook = creer_un_webhook(adresse=adresse)
    reseau.side_effect = lambda requete, **options: reponse_http(
        requete, statut=307, redirection="http://n8n.example.org/webhook/abc"
    )

    webhook_membership(creer_une_adhesion().pk)

    assert set(adresses_appelees(reseau)) == {ADRESSE}
    webhook.refresh_from_db()
    assert webhook.active is False


@pytest.mark.parametrize(
    "ancienne_adresse",
    # En http : créée dans l'admin, avant que https soit demandé. Beaucoup de serveurs
    # redirigent http vers https.
    # / http: created in the admin before https was required. Many servers redirect to https.
    ["http://ancienne.example.org/abc", "https://ancienne.example.org/abc"],
)
def test_une_redirection_vers_https_est_suivie(lieu, reseau, ancienne_adresse):
    webhook = creer_un_webhook(adresse=ancienne_adresse)

    def rediriger_l_ancienne_adresse(requete, **options):
        if requete.url == ancienne_adresse:
            return reponse_http(requete, statut=308, redirection=ADRESSE)
        return reponse_http(requete)

    reseau.side_effect = rediriger_l_ancienne_adresse

    webhook_membership(creer_une_adhesion().pk)

    assert adresses_appelees(reseau) == [ancienne_adresse, ADRESSE]
    assert json.loads(reseau.call_args.args[0].body)["last_name"] == "TestWebhookApi"
    webhook.refresh_from_db()
    assert webhook.active is True


# ---------------------------------------------------------------------------
# La signature : Webhook.secret_de_signature, BaseBillet/models.py / The signature
# ---------------------------------------------------------------------------


def test_le_secret_donne_par_l_api_verifie_la_signature_d_un_envoi(lieu, reseau):
    webhook_cree = demander_un_webhook(lieu.api, "membership").json()
    secret = webhook_cree["additionalProperty"][1]["value"]

    webhook_membership(creer_une_adhesion().pk)

    # Le calcul que fait le serveur appelé, sur le corps qu'il reçoit.
    # / What the called server computes, on the body it receives.
    requete = reseau.call_args.args[0]
    signature = hmac.new(secret.encode(), requete.body, "sha256").hexdigest()
    assert requete.headers["X-TiBillet-Signature"] == f"sha256={signature}"


def test_chaque_webhook_de_chaque_lieu_a_son_secret(lieu):
    webhook = creer_un_webhook()
    autre_webhook = creer_un_webhook()
    secret = webhook.secret_de_signature()

    assert autre_webhook.secret_de_signature() != secret
    # Dans un autre lieu, un webhook peut avoir le même numéro.
    # / In another venue, a webhook can have the same number.
    with schema_context("un_autre_lieu"):
        assert webhook.secret_de_signature() != secret


def test_la_fiche_du_webhook_dans_l_admin_montre_son_secret(lieu, admin_client):
    webhook = creer_un_webhook()
    fiche = reverse("staff_admin:BaseBillet_webhook_change", args=[webhook.pk])

    page = admin_client.get(fiche).content.decode()

    assert webhook.secret_de_signature() in page


def test_la_page_d_ajout_dans_l_admin_ne_montre_pas_de_secret(lieu, admin_client):
    # Un secret affiché avant l'enregistrement serait faux : il dépend du numéro.
    # / A secret shown before saving would be wrong: it depends on the number.
    reponse = admin_client.get(reverse("staff_admin:BaseBillet_webhook_add"))

    assert reponse.status_code == 200
    assert Webhook().secret_de_signature() not in reponse.content.decode()
