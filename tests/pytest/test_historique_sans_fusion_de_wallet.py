"""
Les historiques de transactions d'une personne ne listent pas les fusions de wallet.
/ A person's transaction histories do not list wallet merges.

LOCALISATION : tests/pytest/test_historique_sans_fusion_de_wallet.py

Une fusion (action FUS) a lieu quand une carte anonyme chargee est liee a un compte :
le solde de la carte rejoint le wallet de la personne. Ce n'est ni un achat, ni une
recharge. Pour la personne, son argent n'a pas bouge : la ligne n'a rien a faire dans
son historique.

Deux vues lisent cet historique chez le Fedow distant :
- `MyAccount.transactions_table` : Mon compte > historique ;
- `MyAccount.admin_my_cards` : la fiche de la personne, vue par l'admin du lieu.

Fedow n'est pas appele : on remplace la lecture des transactions par une page qui
contient une vente (SAL) et une fusion (FUS). On remplace aussi `render`, puis on lit
le contexte que la vue lui passe. Le gabarit n'est donc pas rendu.
/ Fedow is not called: the transaction read returns a page with a sale and a merge.
`render` is replaced and we read the context the view passes to it.

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_historique_sans_fusion_de_wallet.py -v
"""

import uuid
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.test import RequestFactory
from django_tenants.utils import tenant_context

from AuthBillet.models import Wallet
from BaseBillet.views import MyAccount
from fedow_connect.fedow_api import NFCcardFedow, TransactionFedow, WalletFedow
from fedow_connect.validators import TransactionSimpleValidator

User = get_user_model()

pytestmark = pytest.mark.django_db


def fabriquer_une_transaction_fedow(action, montant_en_centimes):
    """
    Une transaction telle que Fedow la renvoie, reduite aux champs lus par les vues.
    / A transaction as Fedow returns it, reduced to the fields the views read.
    """
    return {
        "uuid": str(uuid.uuid4()),
        "action": action,
        "amount": montant_en_centimes,
        "datetime": "2026-12-16T10:00:00Z",
        "serialized_asset": {"name": "TiBillets", "category": "FED"},
        "serialized_sender": {"uuid": str(uuid.uuid4()), "get_name": "Expediteur"},
        "serialized_receiver": {"uuid": str(uuid.uuid4()), "get_name": "Destinataire"},
    }


def fausse_page_de_transactions_fedow(liste_de_transactions):
    """
    Une page Fedow unique (pas de page suivante), comme `paginated_list_by_wallet_signature`.
    / A single Fedow page (no next page), like `paginated_list_by_wallet_signature`.
    """
    page_de_transactions = mock.Mock()
    page_de_transactions.validated_data = {
        "results": liste_de_transactions,
        "next": None,
        "previous": None,
    }
    return page_de_transactions


def actions_des_transactions(liste_de_transactions):
    actions_trouvees = []
    for transaction in liste_de_transactions:
        actions_trouvees.append(transaction["action"])
    return actions_trouvees


@pytest.fixture
def personne_du_lieu(tenant):
    """
    Une personne du lieu, avec son wallet. Elle doit etre cliente du lieu pour que
    `HumanUser` la retrouve dans `admin_my_cards`.
    / A venue member with a wallet, client of the venue so HumanUser finds her.
    """
    with tenant_context(tenant):
        personne = User.objects.create_user(
            email=f"historique-fusion-{uuid.uuid4().hex[:8]}@test.local",
            password="motdepasse-de-test",
        )
        personne.is_active = True
        personne.wallet = Wallet.objects.create(
            origin=tenant, name=f"Wallet {personne.email}"
        )
        personne.save(update_fields=["is_active", "wallet"])
        personne.client_achat.add(tenant)
        return personne


def lire_le_contexte_de_mon_historique(tenant, personne, liste_de_transactions):
    """
    Appelle `MyAccount.transactions_table` et renvoie la liste `transactions` du contexte.
    / Calls transactions_table and returns the context's `transactions` list.
    """
    requete = RequestFactory().get("/my_account/transactions_table/")
    requete.user = personne
    with tenant_context(tenant):
        with mock.patch.object(
            TransactionFedow,
            "paginated_list_by_wallet_signature",
            return_value=fausse_page_de_transactions_fedow(liste_de_transactions),
        ):
            with mock.patch(
                "BaseBillet.views.get_context", return_value={"skin_preview": None}
            ):
                with mock.patch("BaseBillet.views.render") as faux_render:
                    MyAccount().transactions_table(requete)
    return faux_render.call_args.kwargs["context"]["transactions"]


def lire_le_contexte_de_la_fiche_admin(tenant, personne, liste_de_transactions):
    """
    Appelle `MyAccount.admin_my_cards` et renvoie la liste `transactions` du contexte.
    La permission admin est portee par DRF au dispatch : en appelant la methode
    directement, on ne teste que le contenu de la fiche.
    / Calls admin_my_cards and returns the context's `transactions` list.
    """
    requete = RequestFactory().get(f"/my_account/{personne.pk}/admin_my_cards/")
    requete.user = personne
    with tenant_context(tenant):
        with mock.patch.object(
            TransactionFedow,
            "paginated_list_by_wallet_signature",
            return_value=fausse_page_de_transactions_fedow(liste_de_transactions),
        ):
            with mock.patch.object(
                NFCcardFedow, "retrieve_card_by_signature", return_value=[]
            ):
                with mock.patch.object(
                    WalletFedow,
                    "cached_retrieve_by_signature",
                    return_value=mock.Mock(validated_data={"tokens": []}),
                ):
                    with mock.patch("BaseBillet.views.render") as faux_render:
                        MyAccount().admin_my_cards(requete, pk=str(personne.pk))
    return faux_render.call_args.kwargs["context"]["transactions"]


def test_fiche_admin_de_l_utilisateur_ne_liste_pas_les_fusions(
    tenant, personne_du_lieu
):
    """
    La fiche admin d'une personne montre sa vente, pas la fusion de son wallet.
    / The admin profile shows the sale, not the wallet merge.
    """
    vente = fabriquer_une_transaction_fedow(TransactionSimpleValidator.SALE, 350)
    fusion = fabriquer_une_transaction_fedow(TransactionSimpleValidator.FUSION, 2000)

    transactions_affichees = lire_le_contexte_de_la_fiche_admin(
        tenant, personne_du_lieu, [vente, fusion]
    )

    assert actions_des_transactions(transactions_affichees) == [
        TransactionSimpleValidator.SALE
    ]


def test_historique_de_mon_compte_ne_liste_pas_les_fusions(tenant, personne_du_lieu):
    """
    Mon compte > historique montre la vente, pas la fusion du wallet.
    / My account history shows the sale, not the wallet merge.
    """
    vente = fabriquer_une_transaction_fedow(TransactionSimpleValidator.SALE, 350)
    fusion = fabriquer_une_transaction_fedow(TransactionSimpleValidator.FUSION, 2000)

    transactions_affichees = lire_le_contexte_de_mon_historique(
        tenant, personne_du_lieu, [vente, fusion]
    )

    assert actions_des_transactions(transactions_affichees) == [
        TransactionSimpleValidator.SALE
    ]


def test_historique_de_mon_compte_garde_les_autres_transactions(
    tenant, personne_du_lieu
):
    """
    Sans fusion dans la page, l'historique ressort entier, dans le meme ordre.
    Ce test protege contre un filtre qui retirerait trop de lignes.
    / Without a merge, the history comes out whole, in the same order.
    """
    recharge = fabriquer_une_transaction_fedow(TransactionSimpleValidator.REFILL, 1000)
    vente = fabriquer_une_transaction_fedow(TransactionSimpleValidator.SALE, 350)
    remboursement = fabriquer_une_transaction_fedow(
        TransactionSimpleValidator.REFUND, 650
    )

    transactions_affichees = lire_le_contexte_de_mon_historique(
        tenant, personne_du_lieu, [recharge, vente, remboursement]
    )

    assert actions_des_transactions(transactions_affichees) == [
        TransactionSimpleValidator.REFILL,
        TransactionSimpleValidator.SALE,
        TransactionSimpleValidator.REFUND,
    ]
