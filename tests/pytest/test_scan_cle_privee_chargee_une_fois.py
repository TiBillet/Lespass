"""
Tests de la vitesse de la liste et de la recherche de l'application Scan.
/ Speed tests of the Scan app list and search.

LOCALISATION : tests/pytest/test_scan_cle_privee_chargee_une_fois.py

LA RÈGLE TESTÉE
La liste (POST /scan/list_tickets/) et la recherche (POST /scan/search_ticket/) renvoient
le QR code signé de chaque billet. Pour signer, il faut la clé privée de l'événement.
Charger cette clé coûte environ 50 ms, car elle est chiffrée. Les deux vues la chargent
donc UNE SEULE FOIS par requête, et non une fois par billet. Sinon, 50 billets coûtent
plusieurs secondes, et l'application Scan devient inutilisable à l'entrée.
/ Both views load the event's private key once per request, not once per ticket.
"""

from unittest import mock

import pytest
from django_tenants.utils import tenant_context

from BaseBillet.models import Event, Reservation, Ticket
from BaseBillet.views_scan import list_tickets as vue_liste_des_billets
from BaseBillet.views_scan import search_ticket as vue_recherche_de_billets
from fabriques_panier import creer_utilisateur
from fedow_connect.utils import verify_signature
from test_scan_instruction_au_scan import (
    appeler_la_vue,
    creer_un_billet_valide_avec_instruction,
)

pytestmark = pytest.mark.django_db


def creer_trois_billets_du_meme_evenement():
    """
    Crée trois billets du même événement, au même nom de famille.
    L'événement n'a pas encore de clé RSA : c'est le cas où chaque billet lu en
    créerait une différente si la clé n'était pas chargée avant de lire les billets.
    À appeler dans un `tenant_context`. Rend (premier billet, clé API en clair).
    / Creates three tickets of the same event, with the same last name.
    """
    premier_billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
    premier_billet.last_name = "Lenteur"
    premier_billet.save(update_fields=["last_name"])

    for numero in range(2):
        reservation = Reservation.objects.create(
            user_commande=creer_utilisateur(), event=premier_billet.reservation.event
        )
        Ticket.objects.create(
            reservation=reservation,
            pricesold=premier_billet.pricesold,
            status=Ticket.NOT_SCANNED,
            last_name="Lenteur",
        )
    return premier_billet, cle_en_clair


def test_la_liste_charge_la_cle_privee_une_seule_fois(tenant):
    """La liste de 3 billets charge la clé une fois. / The list loads the key once."""
    with tenant_context(tenant):
        premier_billet, cle_en_clair = creer_trois_billets_du_meme_evenement()

        with mock.patch.object(
            Event, "get_private_key", autospec=True, side_effect=Event.get_private_key
        ) as chargement_de_la_cle:
            reponse = appeler_la_vue(
                vue_liste_des_billets,
                "/scan/list_tickets/",
                {"event_uuid": str(premier_billet.reservation.event.uuid)},
                cle_en_clair,
            )

    assert "results" in reponse.data, reponse.data
    assert len(reponse.data["results"]) == 3
    assert chargement_de_la_cle.call_count == 1


def test_la_recherche_charge_la_cle_privee_une_seule_fois(tenant):
    """La recherche de 3 billets charge la clé une fois. / The search loads the key once."""
    with tenant_context(tenant):
        premier_billet, cle_en_clair = creer_trois_billets_du_meme_evenement()

        with mock.patch.object(
            Event, "get_private_key", autospec=True, side_effect=Event.get_private_key
        ) as chargement_de_la_cle:
            reponse = appeler_la_vue(
                vue_recherche_de_billets,
                "/scan/search_ticket/",
                {
                    "event_uuid": str(premier_billet.reservation.event.uuid),
                    "search": "Lenteur",
                },
                cle_en_clair,
            )

    assert "results" in reponse.data, reponse.data
    assert len(reponse.data["results"]) == 3
    assert chargement_de_la_cle.call_count == 1


def test_le_qrcode_signe_avec_la_cle_donnee_est_valide(tenant):
    """
    Le QR code signé avec une clé déjà chargée porte le même contenu que le QR code par
    défaut, et sa signature est valide pour la clé publique de l'événement.
    On ne compare pas les signatures : le padding PSS est aléatoire, deux signatures du
    même message sont toujours différentes.
    / A QR code signed with a preloaded key has the same data and a valid signature.
    """
    with tenant_context(tenant):
        billet, _cle_en_clair = creer_un_billet_valide_avec_instruction("")
        evenement = billet.reservation.event
        cle_privee_de_l_evenement = evenement.get_private_key()

        qrcode_par_defaut = billet.qrcode()
        qrcode_avec_la_cle_donnee = billet.qrcode(
            cle_privee_de_l_evenement=cle_privee_de_l_evenement
        )
        donnees, signature = qrcode_avec_la_cle_donnee.split(":")
        signature_valide = verify_signature(
            evenement.get_public_key(), donnees.encode("utf8"), signature
        )

    assert donnees == qrcode_par_defaut.split(":")[0]
    assert signature_valide
