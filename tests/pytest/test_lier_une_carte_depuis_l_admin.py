"""
Lier une carte à une personne depuis l'admin : fiche de la personne, adhésion, QR code.
/ Link a card to a person from the admin: person page, membership, QR code.

LOCALISATION : tests/pytest/test_lier_une_carte_depuis_l_admin.py
Spec : TECH_DOC/SESSIONS/QRCODECASHLESS/CHANTIER-05-lier-une-carte-depuis-l-admin.md

Code testé :
- fedow_connect/fedow_api.py — NFCcardFedow.card_number_retrieve
- QrcodeCashless/services.py — verifier_la_carte_a_lier, lier_la_carte_par_numero,
  terminer_la_liaison_de_la_carte
- BaseBillet/views.py — MyAccount.admin_verifier_une_carte, admin_lier_une_carte,
  admin_numero_de_la_carte
- Administration/admin_tenant.py — MembershipAddForm, lier_la_carte_de_l_adhesion

Les liaisons passent par le VRAI Fedow de dev (comme test_membership_card_wallet_fedow.py).
Seuls les cas impossibles à provoquer sont simulés : panne, carte d'un lieu V1.
L'envoi des mails est toujours intercepté.
/ Links go through the REAL dev Fedow. Only failures and V1 venues are faked. No email sent.
"""

import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from django.contrib.messages import get_messages
from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import Client as ClientDeTestDjango
from django.test import RequestFactory
from django_tenants.utils import tenant_context

from fedow_connect.fedow_api import FedowAPI, NFCcardFedow, WalletFedow
from QrcodeCashless.models import CarteCashless
from QrcodeCashless.services import (
    CarteNonLiable,
    FedowInjoignable,
    lier_la_carte_par_numero,
    verifier_la_carte_a_lier,
)
from test_membership_card_wallet_fedow import (
    _fabriquer_carte_ephemere_chez_fedow,
    _membre_avec_wallet_fedow,
    _poster_le_formulaire_d_adhesion,
    _tarif_adhesion_de_test,
)

pytestmark = [pytest.mark.django_db, pytest.mark.integration]


@pytest.fixture(autouse=True)
def _certificat_de_dev(settings):
    """Le certificat de dev est auto-signé : DEBUG=True coupe sa vérification.
    / The dev certificate is self-signed: DEBUG=True skips the check."""
    settings.DEBUG = True


@pytest.fixture(autouse=True)
def _langue_par_defaut_apres_chaque_test():
    """Les vues activent une langue sans la remettre (tests/PIEGES.md, 10.5).
    / Views activate a language without resetting it."""
    from django.utils import translation

    yield
    translation.deactivate()


@pytest.fixture(autouse=True)
def envoi_de_mail():
    """Intercepte la demande d'envoi de mail. / Intercepts the email task."""
    with patch("BaseBillet.tasks.send_email_generique.delay") as demande_d_envoi:
        yield demande_d_envoi


@pytest.fixture
def personne(tenant):
    """Une personne de ce lieu, avec son portefeuille Fedow, sans carte.
    / A person of this venue, with a Fedow wallet, without a card."""
    email = f"lier-carte-{uuid.uuid4().hex[:8]}@tibillet.test"
    personne_neuve = _membre_avec_wallet_fedow(tenant, email)
    personne_neuve.client_achat.add(tenant)
    # Un compte inactif ne reste pas connecté avec force_login.
    # / An inactive account does not stay logged in with force_login.
    personne_neuve.is_active = True
    personne_neuve.save(update_fields=["is_active"])
    return personne_neuve


@pytest.fixture
def numero_de_carte(tenant):
    """Une carte vierge, connue de Fedow seulement. / A blank card, on Fedow only."""
    return _fabriquer_carte_ephemere_chez_fedow(tenant)


def lier(tenant, personne, numero, admin):
    """Vérifie puis lie, comme la vue. / Checks then links, like the view."""
    with tenant_context(tenant):
        fedow_api = FedowAPI()
        verifier_la_carte_a_lier(fedow_api, personne, numero)
        return lier_la_carte_par_numero(fedow_api, personne, numero, admin=admin)


def faux_fedow(lieu_d_origine=None, uuid_de_la_place=None, **reponses):
    """Un faux client Fedow : personne sans carte, carte vierge. / A fake Fedow client."""
    api = MagicMock()
    api.wallet.retrieve_by_signature.return_value = SimpleNamespace(
        validated_data={"has_user_card": False}
    )
    api.NFCcard.card_number_retrieve.return_value = {
        "wallet_uuid": uuid.uuid4(),
        "is_wallet_ephemere": True,
        "origin": {
            "generation": 1,
            "place": {
                "uuid": uuid_de_la_place or uuid.uuid4(),
                "name": "Autre lieu",
                "lespass_domain": lieu_d_origine,
            },
        },
    }
    return api


# --- Le client Fedow / The Fedow client ---


@pytest.mark.parametrize(
    "code, type_de_contenu, inconnue",
    [
        (404, "application/json", True),
        (404, "text/html", False),
        (500, "application/json", False),
        (502, "text/html", False),
    ],
)
def test_seul_le_404_de_fedow_veut_dire_carte_inconnue(code, type_de_contenu, inconnue):
    reponse = SimpleNamespace(
        status_code=code, headers={"Content-Type": type_de_contenu}
    )
    client_des_cartes = NFCcardFedow(MagicMock())
    with patch("fedow_connect.fedow_api._get", return_value=reponse):
        if inconnue:
            assert client_des_cartes.card_number_retrieve("ABCD1234") is None
        else:
            with pytest.raises(Exception, match=str(code)):
                client_des_cartes.card_number_retrieve("ABCD1234")


# --- La vérification / The check ---


@pytest.mark.parametrize("numero", ["", "ABC", "ZZZZZZZZ", "ABCD12345"])
def test_un_numero_mal_forme_est_refuse_sans_appeler_fedow(tenant, personne, numero):
    api = faux_fedow()
    with tenant_context(tenant), pytest.raises(CarteNonLiable):
        verifier_la_carte_a_lier(api, personne, numero)
    assert api.mock_calls == []


def test_un_numero_inconnu_de_fedow_est_refuse_et_rien_n_est_cree(tenant, personne):
    numero_inconnu = uuid.uuid4().hex[:8].upper()
    with tenant_context(tenant):
        with pytest.raises(CarteNonLiable, match="inconnu"):
            verifier_la_carte_a_lier(FedowAPI(), personne, numero_inconnu)
        assert FedowAPI().NFCcard.card_number_retrieve(numero_inconnu) is None
        assert not CarteCashless.objects.filter(number=numero_inconnu).exists()


def test_la_carte_d_une_autre_personne_est_refusee(
    tenant, personne, numero_de_carte, admin_user
):
    premiere_personne = _membre_avec_wallet_fedow(
        tenant, f"lier-carte-{uuid.uuid4().hex[:8]}@tibillet.test"
    )
    lier(tenant, premiere_personne, numero_de_carte, admin_user)
    with tenant_context(tenant), pytest.raises(CarteNonLiable, match="déjà liée"):
        verifier_la_carte_a_lier(FedowAPI(), personne, numero_de_carte)


def test_une_personne_qui_a_une_carte_ne_peut_pas_en_lier_une_deuxieme(
    tenant, personne, numero_de_carte, admin_user
):
    lier(tenant, personne, numero_de_carte, admin_user)
    deuxieme_carte = _fabriquer_carte_ephemere_chez_fedow(tenant)
    with tenant_context(tenant), pytest.raises(CarteNonLiable, match="déjà une carte"):
        verifier_la_carte_a_lier(FedowAPI(), personne, deuxieme_carte)


def test_fedow_en_panne_ne_dit_pas_carte_inconnue(tenant, personne):
    api = faux_fedow()
    api.NFCcard.card_number_retrieve.side_effect = Exception("502")
    with tenant_context(tenant), pytest.raises(FedowInjoignable):
        verifier_la_carte_a_lier(api, personne, "ABCD1234")


def test_dans_un_lieu_v2_la_carte_d_un_lieu_v1_ou_inconnu_est_refusee(tenant, personne):
    from Customers.models import Client

    autre_lieu = (
        Client.objects.exclude(schema_name__in=["public", tenant.schema_name])
        .filter(domains__isnull=False)
        .first()
    )
    domaine = autre_lieu.domains.first().domain
    numero = uuid.uuid4().hex[:8].upper()

    with tenant_context(tenant):
        Client.objects.filter(pk=autre_lieu.pk).update(moteur_monnaie=Client.MOTEUR_V2)
        carte_acceptee = verifier_la_carte_a_lier(faux_fedow(domaine), personne, numero)
        assert carte_acceptee == {"numero": numero, "lieu_d_origine": "Autre lieu"}

        Client.objects.filter(pk=autre_lieu.pk).update(
            moteur_monnaie=Client.MOTEUR_LEGACY
        )
        with pytest.raises(CarteNonLiable, match="nouveau moteur"):
            verifier_la_carte_a_lier(faux_fedow(domaine), personne, numero)
        with pytest.raises(CarteNonLiable, match="nouveau moteur"):
            verifier_la_carte_a_lier(
                faux_fedow("inconnu.example.org"), personne, numero
            )

        # Déjà copiée ici : la caisse la connaît, elle est acceptée.
        # / Already copied here: the register knows it, accepted.
        CarteCashless.objects.create(tag_id=numero, number=numero, uuid=uuid.uuid4())
        verifier_la_carte_a_lier(faux_fedow(domaine), personne, numero)


def test_un_lieu_v1_accepte_les_cartes_de_tous_les_lieux(tenant, personne):
    with (
        tenant_context(tenant),
        patch("QrcodeCashless.services.lieu_en_moteur_legacy", return_value=True),
    ):
        verifier_la_carte_a_lier(
            faux_fedow("inconnu.example.org"), personne, "ABCD1234"
        )


# --- La liaison / The link ---


def test_lier_une_carte_absente_d_ici_la_rapatrie_et_previent_la_personne(
    tenant, personne, numero_de_carte, admin_user, envoi_de_mail
):
    assert not CarteCashless.objects.filter(number=numero_de_carte).exists()

    avertissements = lier(tenant, personne, numero_de_carte.lower(), admin_user)
    assert avertissements == []

    with tenant_context(tenant):
        # Fedow et Lespass disent la même chose. / Both registries agree.
        carte_chez_fedow = FedowAPI().NFCcard.card_number_retrieve(numero_de_carte)
        assert str(carte_chez_fedow["wallet_uuid"]) == str(personne.wallet.uuid)
        assert CarteCashless.objects.get(number=numero_de_carte).user_id == personne.pk

        # Le portefeuille en cache n'est pas celui d'avant la liaison.
        # / The cached wallet is not the one from before the link.
        portefeuille = FedowAPI().wallet.cached_retrieve_by_signature(personne)
        assert portefeuille.validated_data["has_user_card"] is True

        from BaseBillet.models import Configuration

        nom_du_lieu = Configuration.get_solo().organisation

    envoi_de_mail.assert_called_once()
    mail_demande = envoi_de_mail.call_args.kwargs
    assert mail_demande["email"] == personne.email
    for texte_attendu in (numero_de_carte, personne.email, nom_du_lieu):
        assert texte_attendu in mail_demande["context"]["main_text"]


def test_une_reponse_perdue_ne_fait_pas_echouer_la_liaison(
    tenant, personne, numero_de_carte, admin_user
):
    """Fedow lie la carte, mais sa réponse se perd. / Fedow links, the answer is lost."""
    vraie_liaison = NFCcardFedow.linkwallet_card_number

    def liaison_dont_la_reponse_se_perd(self, user=None, card_number=None):
        vraie_liaison(self, user=user, card_number=card_number)
        raise Exception("délai dépassé")

    with patch.object(
        NFCcardFedow, "linkwallet_card_number", liaison_dont_la_reponse_se_perd
    ):
        assert lier(tenant, personne, numero_de_carte, admin_user) == []
    assert CarteCashless.objects.get(number=numero_de_carte).user_id == personne.pk


def test_un_refus_de_fedow_ne_lie_rien_et_n_envoie_pas_de_mail(
    tenant, personne, numero_de_carte, admin_user, envoi_de_mail
):
    with patch.object(
        NFCcardFedow, "linkwallet_card_number", side_effect=Exception("400")
    ):
        with pytest.raises(CarteNonLiable):
            lier(tenant, personne, numero_de_carte, admin_user)
    assert not CarteCashless.objects.filter(number=numero_de_carte).exists()
    envoi_de_mail.assert_not_called()


def test_un_mail_en_echec_devient_un_avertissement(
    tenant, personne, numero_de_carte, admin_user, envoi_de_mail
):
    envoi_de_mail.side_effect = Exception("redis arrêté")
    avertissements = lier(tenant, personne, numero_de_carte, admin_user)
    assert len(avertissements) == 1
    assert "mail" in str(avertissements[0])


def test_les_adhesions_prises_avec_la_carte_anonyme_passent_sur_le_compte(
    tenant, personne, numero_de_carte, admin_user
):
    from BaseBillet.models import Membership

    tarif = _tarif_adhesion_de_test(tenant, uuid.uuid4().hex[:8])
    with tenant_context(tenant):
        adhesion = Membership.objects.create(price=tarif, card_number=numero_de_carte)
    lier(tenant, personne, numero_de_carte, admin_user)
    with tenant_context(tenant):
        adhesion.refresh_from_db()
        assert adhesion.user_id == personne.pk


# --- La carte primaire d'un responsable de caisse / Register manager's primary card ---


@pytest.mark.parametrize("est_responsable", [True, False])
def test_la_carte_primaire_est_declaree_seulement_pour_un_responsable(
    tenant, personne, numero_de_carte, admin_user, est_responsable
):
    from laboutik.models import ResponsableCaisse

    with tenant_context(tenant):
        if est_responsable:
            ResponsableCaisse.objects.create(user=personne)
    assert lier(tenant, personne, numero_de_carte, admin_user) == []

    carte = CarteCashless.objects.get(number=numero_de_carte)
    with tenant_context(tenant):
        # `retrieve` est signé par le lieu courant : is_primary parle bien de lui.
        # / `retrieve` is signed by the current venue.
        fiche = FedowAPI().NFCcard.retrieve(carte.tag_id)
    assert fiche["is_primary"] is est_responsable


def test_une_carte_primaire_refusee_devient_un_avertissement(
    tenant, personne, numero_de_carte, admin_user
):
    from laboutik.models import ResponsableCaisse

    with tenant_context(tenant):
        ResponsableCaisse.objects.create(user=personne)
    with patch.object(NFCcardFedow, "set_primary", side_effect=Exception("500")):
        avertissements = lier(tenant, personne, numero_de_carte, admin_user)
    assert len(avertissements) == 1
    assert "carte primaire" in str(avertissements[0])
    assert CarteCashless.objects.get(number=numero_de_carte).user_id == personne.pk


def test_la_liaison_par_qrcode_declare_aussi_la_carte_du_responsable(
    tenant, personne, numero_de_carte
):
    from laboutik.models import ResponsableCaisse

    with tenant_context(tenant):
        ResponsableCaisse.objects.create(user=personne)
        # L'uuid du QR code n'est donné que par la fiche complète, lue par le tag.
        # / The QR uuid only comes with the full record, read by tag.
        import secrets

        carte = {
            "first_tag_id": secrets.token_hex(4).upper(),
            "complete_tag_id_uuid": str(uuid.uuid4()),
            "qrcode_uuid": str(uuid.uuid4()),
            "number_printed": secrets.token_hex(4).upper(),
            "generation": 1,
            "is_primary": False,
        }
        FedowAPI().NFCcard.create_cards([carte])

    client_de_la_personne = ClientDeTestDjango(HTTP_HOST="lespass.tibillet.localhost")
    client_de_la_personne.force_login(personne)
    reponse = client_de_la_personne.post(f"/qr/{carte['qrcode_uuid']}/lier/")
    assert reponse.status_code == 302

    with tenant_context(tenant):
        fiche = FedowAPI().NFCcard.retrieve(carte["first_tag_id"])
    assert fiche["is_wallet_ephemere"] is False
    assert fiche["is_primary"] is True


# --- Les vues de la fiche / The page's views ---


def test_la_fiche_verifie_puis_lie_la_carte(
    tenant, personne, numero_de_carte, admin_client
):
    adresse = f"/my_account/{personne.pk}"

    # Sans carte : le formulaire. / No card: the form.
    html = admin_client.get(f"{adresse}/admin_my_cards/").content.decode()
    assert 'data-testid="lier-carte-formulaire"' in html
    assert 'id="lier-carte-numero-qr-start"' in html
    assert "<form" not in html

    # Vérifier ne lie rien. / Checking links nothing.
    html = admin_client.post(
        f"{adresse}/admin_verifier_une_carte/", {"numero_de_carte": numero_de_carte}
    ).content.decode()
    assert 'data-testid="lier-carte-confirmer"' in html
    assert numero_de_carte in html and personne.email in html
    assert not CarteCashless.objects.filter(number=numero_de_carte).exists()

    # Lier : la fiche à jour montre la carte, sans le formulaire.
    # / Linking: the updated page shows the card, without the form.
    html = admin_client.post(
        f"{adresse}/admin_lier_une_carte/", {"numero_de_carte": numero_de_carte}
    ).content.decode()
    assert 'data-testid="lier-carte-reussite"' in html
    assert "admin_lost_my_card" in html
    assert 'data-testid="lier-carte-formulaire"' not in html


def test_un_numero_vide_affiche_un_refus(personne, admin_client):
    reponse = admin_client.post(
        f"/my_account/{personne.pk}/admin_verifier_une_carte/", {"numero_de_carte": ""}
    )
    assert reponse.status_code == 200
    assert 'data-testid="lier-carte-refus"' in reponse.content.decode()


def test_sans_reponse_de_fedow_pas_de_formulaire(personne, admin_client):
    with patch.object(
        NFCcardFedow, "retrieve_card_by_signature", side_effect=Exception("502")
    ):
        html = admin_client.get(
            f"/my_account/{personne.pk}/admin_my_cards/"
        ).content.decode()
    assert 'data-testid="lier-carte-fedow-injoignable"' in html
    assert 'data-testid="lier-carte-formulaire"' not in html


@pytest.mark.parametrize("action", ["admin_verifier_une_carte", "admin_lier_une_carte"])
def test_les_actions_refusent_les_non_admins_et_les_get(
    tenant, personne, numero_de_carte, admin_client, action
):
    adresse = f"/my_account/{personne.pk}/{action}/"
    client_de_la_personne = ClientDeTestDjango(HTTP_HOST="lespass.tibillet.localhost")
    client_de_la_personne.force_login(personne)
    reponse = client_de_la_personne.post(adresse, {"numero_de_carte": numero_de_carte})
    assert reponse.status_code == 403
    assert admin_client.get(adresse).status_code == 405

    # Une personne qui n'est pas de ce lieu. / A person of another venue.
    personne.client_achat.remove(tenant)
    reponse = admin_client.post(adresse, {"numero_de_carte": numero_de_carte})
    assert reponse.status_code == 404
    assert not CarteCashless.objects.filter(number=numero_de_carte).exists()


# --- Le bouton « Flasher » / The scan button ---


def test_le_numero_flashe_vient_de_la_carte_et_pas_de_son_uuid(personne, admin_client):
    numero = uuid.uuid4().hex[:8].upper()
    carte = CarteCashless.objects.create(
        tag_id=numero, number=numero, uuid=uuid.uuid4()
    )
    adresse = "/my_account/admin_numero_de_la_carte/"
    reponse = admin_client.get(adresse, {"qrcode_uuid": str(carte.uuid)})
    assert reponse.content.decode() == numero

    reponse = admin_client.get(adresse, {"qrcode_uuid": str(uuid.uuid4())})
    assert reponse.status_code == 404
    assert admin_client.get(adresse, {"qrcode_uuid": "x"}).status_code == 400

    client_de_la_personne = ClientDeTestDjango(HTTP_HOST="lespass.tibillet.localhost")
    client_de_la_personne.force_login(personne)
    reponse = client_de_la_personne.get(adresse, {"qrcode_uuid": str(carte.uuid)})
    assert reponse.status_code == 403


# --- L'adhésion admin / The admin membership ---


def test_adhesion_fedow_en_panne_donne_une_erreur_de_formulaire(tenant, admin_client):
    from BaseBillet.models import Membership

    tarif = _tarif_adhesion_de_test(tenant, uuid.uuid4().hex[:8])
    with patch.object(
        WalletFedow, "get_or_create_wallet", side_effect=Exception("502")
    ):
        reponse = _poster_le_formulaire_d_adhesion(
            admin_client, f"panne-{uuid.uuid4().hex[:8]}@tibillet.test", tarif, ""
        )
    assert reponse.status_code == 200
    assert "Fedow ne répond pas" in reponse.content.decode()
    with tenant_context(tenant):
        assert not Membership.objects.filter(price=tarif).exists()


@pytest.mark.parametrize("erreur", [CarteNonLiable("refus"), RuntimeError("imprévu")])
def test_adhesion_un_echec_de_liaison_s_affiche_sans_planter(
    tenant, personne, admin_user, erreur
):
    from Administration.admin_tenant import lier_la_carte_de_l_adhesion

    request = RequestFactory().post("/admin/BaseBillet/membership/add/")
    request.user = admin_user
    request.session = {}
    request._messages = FallbackStorage(request)
    with (
        tenant_context(tenant),
        patch("QrcodeCashless.services.lier_la_carte_par_numero", side_effect=erreur),
    ):
        lier_la_carte_de_l_adhesion(request, MagicMock(), personne, "ABCD1234")
    textes_affiches = [str(message) for message in get_messages(request)]
    assert len(textes_affiches) == 1
    assert "L'adhésion est enregistrée" in textes_affiches[0]


def test_adhesion_la_carte_est_liee_et_la_personne_prevenue(
    tenant,
    admin_client,
    numero_de_carte,
    envoi_de_mail,
    django_capture_on_commit_callbacks,
):
    email = f"adhesion-carte-{uuid.uuid4().hex[:8]}@tibillet.test"
    tarif = _tarif_adhesion_de_test(tenant, uuid.uuid4().hex[:8])
    with django_capture_on_commit_callbacks(execute=True):
        reponse = _poster_le_formulaire_d_adhesion(
            admin_client, email, tarif, numero_de_carte
        )
    assert reponse.status_code == 302
    assert CarteCashless.objects.get(number=numero_de_carte).user.email == email
    assert envoi_de_mail.call_args.kwargs["email"] == email
