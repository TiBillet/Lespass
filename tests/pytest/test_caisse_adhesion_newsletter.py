# ruff: noqa: F811
# F811 : `lieu` est une fixture importee de test_caisse_effets_adhesion, puis
# demandee en parametre par les tests (motif pytest normal, faux positif ruff).
# / `lieu` is an imported fixture requested as a test parameter (ruff false positive).
"""
Tests de la case « Je veux recevoir des nouvelles de <lieu> » du formulaire
d'identification de la caisse, et de la position haute de ce formulaire.
/ Tests of the "I want to receive news from <venue>" box of the register's
identification form, and of the form's top position.

LOCALISATION : tests/pytest/test_caisse_adhesion_newsletter.py

RÈGLES MÉTIER TESTÉES
- La case n'apparaît que si le lieu a branché Ghost ou Brevo (même règle qu'en ligne,
  BaseBillet/views.py, `newsletter_active`).
- Opt-in explicite : l'adhésion vendue n'est inscrite à la newsletter que si la case est
  cochée. Les tâches `send_to_ghost` et `send_to_brevo` sont alors demandées.
- Au renouvellement, un « non » n'efface pas un « oui » donné avant.
- Le formulaire est calé en haut de l'écran (classe `card-modal-haut`) : le clavier
  tactile du Sunmi V3 Mix, qui occupe la moitié basse, ne le recouvre pas.
/ Box shown only if Ghost or Brevo is connected. Explicit opt-in. A "no" never erases a
past "yes" on renewal. The form is pinned to the top of the screen.

CODE PARCOURU / CODE EXERCISED
- laboutik/views.py — _contexte_newsletter_du_lieu, _le_client_accepte_la_newsletter,
  _creer_ou_renouveler_adhesion, PaiementViewSet.formulaire_identification_client,
  PaiementViewSet.identifier_client (re-rendu en erreur), _payer_par_nfc ;
- laboutik/templates/laboutik/partial/hx_formulaire_identification_client.html ;
- BaseBillet/triggers.py — demander_les_taches_d_une_adhesion_payee.

SIMULATIONS
Réglages Ghost / Brevo simulés par `patch` de `get_solo` : on n'écrit jamais ces
singletons, dont le cache memcached est partagé avec le serveur live (tests/PIEGES.md
9.86). Le reste comme tests/pytest/test_caisse_effets_adhesion.py.
/ Ghost / Brevo settings are faked: their singletons are never written.

Lancer / Run :
docker exec lespass_django poetry run pytest tests/pytest/test_caisse_adhesion_newsletter.py -q
"""

from fabriques_responsable_caisse import (
    ouvrir_la_caisse_pour_ce_compte,
)
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.utils import translation
from django.utils.html import escape

from BaseBillet.models import BrevoConfig, Configuration, GhostConfig, Membership
from fedow_connect.models import FedowConfig
from fabriques_panier import (
    creer_adhesion,
    creer_une_adhesion_active,
    creer_utilisateur,
    noms_des_taches,
)
from test_caisse_ecrit_la_vente import cle_de_panier
from test_caisse_effets_adhesion import (
    champs_de_l_adherente,
    completer_le_paiement_de_l_adhesion,
    creer_la_carte_de_l_adherente_avec_10_euros,
    creer_la_carte_de_l_adherente_en_deux_monnaies,
    lieu,  # noqa: F401 — fixture partagée / shared fixture
    vendre_l_adhesion_a_la_caisse,
)
from test_caracterisation_caisse import (
    creer_un_point_de_vente,
    creer_une_carte_nfc_chargee,
    payer_a_la_caisse,
)
from test_caracterisation_en_ligne import creer_un_administrateur_du_lieu

pytestmark = pytest.mark.django_db

TACHE_GHOST = "send_to_ghost"
TACHE_BREVO = "send_to_brevo"

URL_DU_FORMULAIRE = "/laboutik/paiement/formulaire_identification_client/"
URL_D_IDENTIFICATION = "/laboutik/paiement/identifier_client/"


@pytest.fixture(autouse=True)
def _langue_francaise():
    """Les libellés sont comparés en français. / Labels are compared in French."""
    translation.activate("fr")
    yield
    translation.deactivate()


@contextmanager
def reglages_newsletter(cle_ghost="", cle_brevo=""):
    """
    Simule les réglages Ghost et Brevo du lieu, sans les écrire en base.
    / Fakes the venue's Ghost and Brevo settings, without writing them.
    """
    with (
        patch.object(
            GhostConfig, "get_solo", return_value=SimpleNamespace(ghost_key=cle_ghost)
        ),
        patch.object(
            BrevoConfig, "get_solo", return_value=SimpleNamespace(api_key=cle_brevo)
        ),
    ):
        yield


def afficher_le_formulaire(lieu, avec_la_langue=False, panier_a_adhesions="True"):
    """Le caissier ouvre le formulaire d'identification vierge.
    / The cashier opens the blank identification form.

    `panier_a_adhesions` : le drapeau du panier, en texte, comme l'envoie
    hx_display_type_payment.html ("True" ou "False"). Par défaut, le panier contient
    une adhésion.
    / Cart flag as text, like the payment template sends it. Default: a membership.

    `avec_la_langue=True` rend aussi la langue de la réponse : le middleware active
    la langue du lieu, pas forcément le français.
    / Also returns the response language: the venue's, not necessarily French."""
    client_du_caissier = creer_un_administrateur_du_lieu(lieu)
    # Ouvre la caisse avec ce compte comme responsable (session du client).
    # / Opens the register with this account as manager (client session).
    ouvrir_la_caisse_pour_ce_compte(client_du_caissier)
    reponse = client_du_caissier.get(
        URL_DU_FORMULAIRE, {"panier_a_adhesions": panier_a_adhesions}
    )
    assert reponse.status_code == 200
    if avec_la_langue:
        return reponse.content.decode(), reponse.get("Content-Language", "fr")
    return reponse.content.decode()


def vendre_avec_le_choix_newsletter(lieu, adherente, adhesion, choix_newsletter):
    """
    Vend l'adhésion en espèces. `choix_newsletter` : "true", "false", ou None (champ
    absent du POST, comme quand la case n'est pas affichée).
    / Sells the membership in cash. None = field absent from the POST.
    """
    point_de_vente = creer_un_point_de_vente([adhesion.produit])
    client_du_caissier = creer_un_administrateur_du_lieu(lieu)
    # Ouvre la caisse avec ce compte comme responsable (session du client).
    # / Opens the register with this account as manager (client session).
    ouvrir_la_caisse_pour_ce_compte(client_du_caissier)
    champs = champs_de_l_adherente(adherente)
    if choix_newsletter is not None:
        champs["newsletter_adhesion"] = choix_newsletter
    lieu.taches_demandees.clear()
    reponse = vendre_l_adhesion_a_la_caisse(
        client_du_caissier,
        point_de_vente,
        adhesion,
        moyen_de_paiement="espece",
        autres_champs=champs,
    )
    assert reponse.status_code == 200
    return Membership.objects.get(user=adherente, price=adhesion.tarif)


# --------------------------------------------------------------------------
# Le formulaire / The form
# --------------------------------------------------------------------------


def test_formulaire_cale_en_haut_de_l_ecran(lieu):
    """La popup porte la classe qui la cale en haut (clavier tactile en bas).
    / The popup carries the class pinning it to the top."""
    with reglages_newsletter():
        html = afficher_le_formulaire(lieu)
    assert 'class="card-modal card-modal-haut"' in html


def test_case_newsletter_absente_sans_ghost_ni_brevo(lieu):
    """Aucun service branché : pas de case. / No service connected: no box."""
    with reglages_newsletter():
        html = afficher_le_formulaire(lieu)
    assert 'data-testid="client-input-newsletter"' not in html


def test_case_newsletter_absente_sans_adhesion_dans_le_panier(lieu):
    """
    Brevo branché, mais le panier ne contient que des billets : pas de case. Seule
    l'adhésion porte le choix newsletter. Le drapeau arrive en texte : "False" ne
    doit pas être lu comme vrai.
    / Brevo connected but ticket-only cart: no box. "False" as text must stay false.
    """
    with reglages_newsletter(cle_brevo="cle-brevo-chiffree"):
        html = afficher_le_formulaire(lieu, panier_a_adhesions="False")
    assert 'data-testid="client-input-newsletter"' not in html


def identifier_le_client_sans_e_mail(lieu, tag_id=None):
    """
    Le caissier envoie le panier (une adhésion) a identifier_client, sans e-mail.
    Avec `tag_id` : une carte anonyme vient d'etre scannee. Sans : formulaire vierge
    de repli. Dans les deux cas, la caisse renvoie le formulaire d'identification.
    / The cashier posts a membership cart with no email: anonymous card (tag_id) or
      blank fallback. Both render the identification form.
    """
    adhesion = creer_adhesion(prix="20.00")
    point_de_vente = creer_un_point_de_vente([adhesion.produit])
    client_du_caissier = creer_un_administrateur_du_lieu(lieu)
    # Ouvre la caisse avec ce compte comme responsable (session du client).
    # / Opens the register with this account as manager (client session).
    ouvrir_la_caisse_pour_ce_compte(client_du_caissier)
    champs = {
        "uuid_pv": str(point_de_vente.uuid),
        f"repid-{cle_de_panier(adhesion)}": "1",
        "panier_a_adhesions": "True",
        "moyens_paiement": "espece,carte_bancaire",
    }
    if tag_id is not None:
        champs["tag_id"] = tag_id
    with reglages_newsletter(cle_brevo="cle-brevo-chiffree"):
        reponse = client_du_caissier.post(URL_D_IDENTIFICATION, champs)
    assert reponse.status_code == 200
    return reponse.content.decode()


def test_carte_anonyme_affiche_la_case_newsletter(lieu):
    """
    Carte anonyme scannee pour une adhesion : le formulaire pre-rempli avec la carte
    propose la case.
    / Anonymous card scanned for a membership: the pre-filled form shows the box.
    """
    carte_anonyme = creer_une_carte_nfc_chargee(lieu, solde_en_centimes=0)
    html = identifier_le_client_sans_e_mail(lieu, tag_id=carte_anonyme.tag_id)
    assert 'data-testid="client-form"' in html
    assert 'data-testid="client-input-newsletter"' in html


def test_formulaire_vierge_de_repli_affiche_la_case_newsletter(lieu):
    """
    Ni e-mail ni carte : la caisse renvoie le formulaire vierge, avec la case.
    / Neither email nor card: the blank form comes back, with the box.
    """
    html = identifier_le_client_sans_e_mail(lieu)
    assert 'data-testid="client-form"' in html
    assert 'data-testid="client-input-newsletter"' in html


def balise_de_la_case_newsletter(html):
    """Le texte de la balise <input> de la case newsletter.
    / The text of the newsletter box's <input> tag."""
    return html.split('id="client-newsletter"')[1].split("/>")[0]


def test_case_newsletter_presente_avec_brevo(lieu):
    """Brevo branché : la case apparaît, décochée, au nom du lieu. Le libellé est
    celui de l'adhésion en ligne (même phrase, même traduction).
    / Brevo connected: the box shows, unticked, with the venue's name. Same label as
    the online membership form."""
    with reglages_newsletter(cle_brevo="cle-brevo-chiffree"):
        html, langue_de_la_reponse = afficher_le_formulaire(lieu, avec_la_langue=True)
    assert 'data-testid="client-input-newsletter"' in html
    assert "checked" not in balise_de_la_case_newsletter(html)
    # Le libellé attendu : la phrase de l'adhésion en ligne, dans la langue de la
    # réponse, avec le nom du lieu échappé (apostrophe, &...).
    # / Expected label: the online form's sentence, in the response language, with
    # the HTML-escaped venue name.
    nom_du_lieu = escape(Configuration.get_solo().organisation)
    with translation.override(langue_de_la_reponse):
        libelle_attendu = translation.gettext(
            "Je veux recevoir les nouvelles de %(structure)s"
        ) % {"structure": nom_du_lieu}
    assert libelle_attendu in html


def test_case_newsletter_presente_avec_ghost(lieu):
    """Ghost branché : la case apparaît. / Ghost connected: the box shows."""
    with reglages_newsletter(cle_ghost="cle-ghost-chiffree"):
        html = afficher_le_formulaire(lieu)
    assert 'data-testid="client-input-newsletter"' in html


def test_formulaire_en_erreur_garde_la_case_cochee(lieu):
    """
    Le caissier coche la case mais tape un e-mail invalide : le formulaire revient avec
    l'erreur, et la case est toujours cochée.
    / Ticked box but invalid e-mail: the form comes back with the error, box still ticked.
    """
    client_du_caissier = creer_un_administrateur_du_lieu(lieu)
    # Ouvre la caisse avec ce compte comme responsable (session du client).
    # / Opens the register with this account as manager (client session).
    ouvrir_la_caisse_pour_ce_compte(client_du_caissier)
    with reglages_newsletter(cle_brevo="cle-brevo-chiffree"):
        reponse = client_du_caissier.post(
            URL_D_IDENTIFICATION,
            {
                "email_adhesion": "pas-un-email",
                "prenom_adhesion": "Ada",
                "nom_adhesion": "Lovelace",
                "newsletter_adhesion": "true",
                "panier_a_adhesions": "True",
            },
        )
    assert reponse.status_code == 200
    html = reponse.content.decode()
    assert 'data-testid="client-form-error"' in html
    assert "checked" in balise_de_la_case_newsletter(html)


def test_formulaire_en_erreur_sans_adhesion_n_affiche_pas_la_case(lieu):
    """
    Même erreur de saisie, mais panier de billets seuls : le formulaire revient sans
    la case.
    / Same input error, ticket-only cart: the form comes back without the box.
    """
    client_du_caissier = creer_un_administrateur_du_lieu(lieu)
    # Ouvre la caisse avec ce compte comme responsable (session du client).
    # / Opens the register with this account as manager (client session).
    ouvrir_la_caisse_pour_ce_compte(client_du_caissier)
    with reglages_newsletter(cle_brevo="cle-brevo-chiffree"):
        reponse = client_du_caissier.post(
            URL_D_IDENTIFICATION,
            {
                "email_adhesion": "pas-un-email",
                "prenom_adhesion": "Ada",
                "nom_adhesion": "Lovelace",
                "panier_a_adhesions": "False",
                "panier_a_billets": "True",
            },
        )
    assert reponse.status_code == 200
    html = reponse.content.decode()
    assert 'data-testid="client-form-error"' in html
    assert 'data-testid="client-input-newsletter"' not in html


# --------------------------------------------------------------------------
# La vente / The sale
# --------------------------------------------------------------------------


def test_case_cochee_inscrit_l_adhesion_a_la_newsletter(
    lieu, django_capture_on_commit_callbacks
):
    """Case cochée : l'adhésion est inscrite, Ghost et Brevo sont demandés.
    / Ticked: membership subscribed, Ghost and Brevo tasks requested."""
    adherente = creer_utilisateur(prenom="", nom="")
    adhesion = creer_adhesion(prix="20.00")

    with django_capture_on_commit_callbacks(execute=True):
        adhesion_vendue = vendre_avec_le_choix_newsletter(
            lieu, adherente, adhesion, "true"
        )

    assert adhesion_vendue.newsletter is True
    taches = noms_des_taches(lieu.taches_demandees)
    assert TACHE_GHOST in taches
    assert TACHE_BREVO in taches


@pytest.mark.parametrize("choix_newsletter", ["false", None])
def test_case_non_cochee_ou_absente_n_inscrit_pas(
    lieu, django_capture_on_commit_callbacks, choix_newsletter
):
    """Case décochée ou absente : pas d'inscription, ni Ghost ni Brevo.
    / Unticked or absent: no subscription, no Ghost nor Brevo task."""
    adherente = creer_utilisateur(prenom="", nom="")
    adhesion = creer_adhesion(prix="20.00")

    with django_capture_on_commit_callbacks(execute=True):
        adhesion_vendue = vendre_avec_le_choix_newsletter(
            lieu, adherente, adhesion, choix_newsletter
        )

    assert adhesion_vendue.newsletter is False
    taches = noms_des_taches(lieu.taches_demandees)
    assert TACHE_GHOST not in taches
    assert TACHE_BREVO not in taches


def test_renouvellement_sans_case_garde_le_oui_d_avant(
    lieu, django_capture_on_commit_callbacks
):
    """
    L'adhérente avait accepté la newsletter. Elle renouvelle sans cocher : son « oui »
    reste. / She had said yes before; renewing without ticking keeps the yes.
    """
    adherente = creer_utilisateur(prenom="", nom="")
    adhesion = creer_adhesion(prix="20.00")
    adhesion_existante = creer_une_adhesion_active(adherente, adhesion)
    adhesion_existante.newsletter = True
    adhesion_existante.save(update_fields=["newsletter"])

    with django_capture_on_commit_callbacks(execute=True):
        adhesion_renouvelee = vendre_avec_le_choix_newsletter(
            lieu, adherente, adhesion, "false"
        )

    assert adhesion_renouvelee.pk == adhesion_existante.pk
    assert adhesion_renouvelee.newsletter is True


def test_case_cochee_inscrit_aussi_en_paiement_nfc(
    lieu, django_capture_on_commit_callbacks
):
    """
    Même chose payée avec la carte NFC de l'adhérente (autre chemin de création de
    l'adhésion : _payer_par_nfc) : la case cochée l'inscrit.
    / Same, paid with the member's NFC card (other creation path): ticked = subscribed.
    """
    adherente = creer_utilisateur(prenom="Ada", nom="Lovelace")
    adhesion = creer_adhesion(prix="20.00")
    point_de_vente = creer_un_point_de_vente([adhesion.produit])
    client_du_caissier = creer_un_administrateur_du_lieu(lieu)
    # Ouvre la caisse avec ce compte comme responsable (session du client).
    # / Opens the register with this account as manager (client session).
    ouvrir_la_caisse_pour_ce_compte(client_du_caissier)
    carte_de_l_adherente = creer_la_carte_de_l_adherente_en_deux_monnaies(
        lieu, adherente
    )
    lieu.taches_demandees.clear()

    with django_capture_on_commit_callbacks(execute=True):
        reponse = vendre_l_adhesion_a_la_caisse(
            client_du_caissier,
            point_de_vente,
            adhesion,
            moyen_de_paiement="nfc",
            autres_champs={
                "tag_id": carte_de_l_adherente.tag_id,
                "newsletter_adhesion": "true",
            },
        )

    assert reponse.status_code == 200
    adhesion_vendue = Membership.objects.get(user=adherente, price=adhesion.tarif)
    assert adhesion_vendue.newsletter is True
    taches = noms_des_taches(lieu.taches_demandees)
    assert TACHE_GHOST in taches
    assert TACHE_BREVO in taches


@pytest.mark.parametrize("moyen_du_complement", ["espece", "nfc"])
def test_case_cochee_inscrit_aussi_en_paiement_complementaire(
    lieu, django_capture_on_commit_callbacks, moyen_du_complement
):
    """
    Adhesion a 20 EUR, la carte de l'adherente ne porte que 10 EUR. Le caissier complete
    en especes, ou avec une seconde carte (_executer_paiement_complementaire, ses deux
    branches). La case cochee arrive avec le panier : l'adhesion est inscrite.
    / 20 EUR membership, the card holds 10 EUR; the rest is paid in cash or with a
      second card. The ticked box comes with the cart: the membership is subscribed.
    """
    adherente = creer_utilisateur(prenom="Ada", nom="Lovelace")
    adhesion = creer_adhesion(prix="20.00")
    point_de_vente = creer_un_point_de_vente([adhesion.produit])
    client_du_caissier = creer_un_administrateur_du_lieu(lieu)
    # Ouvre la caisse avec ce compte comme responsable (session du client).
    # / Opens the register with this account as manager (client session).
    ouvrir_la_caisse_pour_ce_compte(client_du_caissier)
    carte_de_l_adherente = creer_la_carte_de_l_adherente_avec_10_euros(lieu, adherente)

    champs_du_complement = {
        "moyen_complement": moyen_du_complement,
        "tag_id_carte1": carte_de_l_adherente.tag_id,
        "newsletter_adhesion": "true",
    }
    if moyen_du_complement == "nfc":
        seconde_carte = creer_une_carte_nfc_chargee(lieu, solde_en_centimes=5000)
        champs_du_complement["tag_id"] = seconde_carte.tag_id
    lieu.taches_demandees.clear()

    # Le lieu est dit « hors reseau Fedow » : aucun appel reseau
    # (voir test_caisse_effets_adhesion.py, tests du complement).
    # / The venue is said to be off the Fedow network: no network call.
    with patch.object(FedowConfig, "can_fedow", return_value=False):
        with django_capture_on_commit_callbacks(execute=True):
            reponse_de_la_carte = payer_a_la_caisse(
                client_du_caissier,
                point_de_vente,
                adhesion,
                quantite=1,
                moyen_de_paiement="nfc",
                autres_champs={
                    "tag_id": carte_de_l_adherente.tag_id,
                    "newsletter_adhesion": "true",
                },
            )
            reponse_du_complement = completer_le_paiement_de_l_adhesion(
                client_du_caissier,
                point_de_vente,
                adhesion,
                champs_du_complement=champs_du_complement,
            )

    assert 'data-testid="complement-paiement"' in reponse_de_la_carte.content.decode()
    assert reponse_du_complement.status_code == 200
    adhesion_vendue = Membership.objects.get(user=adherente, price=adhesion.tarif)
    assert adhesion_vendue.newsletter is True
    taches = noms_des_taches(lieu.taches_demandees)
    assert TACHE_GHOST in taches
    assert TACHE_BREVO in taches
