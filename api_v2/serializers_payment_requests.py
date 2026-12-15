"""
api_v2/serializers_payment_requests.py

Les serializers des demandes de paiement : le format générique et l'adaptateur OFN.
/ Payment request serializers: the generic format and the OFN adapter.

Lus par la vue api_v2/views_payment_requests.py. Une requête ne passe que par UN
des deux formats : la vue choisit d'après la forme du contenu.
/ Read by api_v2/views_payment_requests.py. A request goes through ONE format only.

Tout ce qui pourrait faire échouer la suite (montant, devise, e-mail) est refusé ici,
avant de créer la demande.
/ Anything that could break the next steps is refused here.

Tests : tests/pytest/test_api_v2_payment_requests.py.
"""

from decimal import Decimal

from rest_framework import serializers

# Les bornes du montant. Elles suivent le champ `DemandeDePaiement.montant` et la
# limite de `PriceSold.prix` (9 999,99).
# / Amount bounds. They match `DemandeDePaiement.montant` and `PriceSold.prix`.
MONTANT_MINIMUM = Decimal("0.01")
MONTANT_MAXIMUM = Decimal("9999.99")


def _champ_montant():
    """
    Un montant positif, au plus 9 999,99, avec deux décimales au plus.
    / A positive amount, at most 9,999.99, with at most two decimals.
    """
    return serializers.DecimalField(
        max_digits=6,
        decimal_places=2,
        min_value=MONTANT_MINIMUM,
        max_value=MONTANT_MAXIMUM,
    )


def _verifier_la_devise(devise_recue, devise_du_lieu):
    """
    Le lieu encaisse dans sa propre devise : on ne convertit pas.
    / The venue is paid in its own currency: no conversion.
    """
    if devise_recue != devise_du_lieu:
        raise serializers.ValidationError(
            f"Devise {devise_recue} différente de celle du lieu ({devise_du_lieu})."
        )


# ----------------------------------------------------------------------
# Format générique : un schema.org/Invoice. `@context` et `@type` sont acceptés
# mais pas lus : un Serializer ignore les clés qu'il ne déclare pas.
# / Generic format: a schema.org/Invoice. `@context` and `@type` are accepted but
# not read: a Serializer ignores the keys it does not declare.
# ----------------------------------------------------------------------


class MontantDuSerializer(serializers.Serializer):
    """schema.org/PriceSpecification : `totalPaymentDue`."""

    price = _champ_montant()
    priceCurrency = serializers.CharField(max_length=3)


class ClientSerializer(serializers.Serializer):
    """schema.org/Person : `customer`."""

    email = serializers.EmailField()


class DemandeDePaiementSerializer(serializers.Serializer):
    """
    Une demande de paiement au format générique.
    Attend `devise_du_lieu` dans le contexte.
    / A payment request in the generic format. Expects `devise_du_lieu` in context.

    Exemple / Example:
        {
          "identifier": "FACT-2026-0042",
          "description": "Votre commande chez TEST Enterprise",
          "totalPaymentDue": {"price": "20.00", "priceCurrency": "EUR"},
          "customer": {"email": "test@example.com"},
          "sendEmail": true
        }
    """

    identifier = serializers.CharField(max_length=50)
    description = serializers.CharField(max_length=255)
    totalPaymentDue = MontantDuSerializer()
    customer = ClientSerializer()

    # L'outil choisit qui transmet le lien au client. Avec `false` (par défaut),
    # Lespass n'envoie pas d'e-mail : l'outil reçoit le lien dans la réponse et
    # redirige lui-même son client. Avec `true`, Lespass envoie le lien par e-mail.
    # Ce champ n'existe pas dans schema.org : c'est une option de Lespass.
    # / The tool chooses who gives the link to the customer. Not a schema.org property.
    sendEmail = serializers.BooleanField(required=False, default=False)

    def validate(self, donnees):
        _verifier_la_devise(
            devise_recue=donnees["totalPaymentDue"]["priceCurrency"],
            devise_du_lieu=self.context["devise_du_lieu"],
        )
        return donnees


# ----------------------------------------------------------------------
# Adaptateur OFN (webhook `order.balance_due`) : l'enveloppe.
# C'est ce qu'on lit AVANT de savoir si la commande nous concerne.
# / OFN adapter: the envelope, read BEFORE knowing whether the order concerns us.
# ----------------------------------------------------------------------

# Le seul événement OFN traité. / The only OFN event handled.
EVENEMENT_SOLDE_A_PAYER = "order.balance_due"

# Le nom du moyen de paiement dans OFN. Comparaison exacte, casse comprise.
# Provisoire : le vrai nom reste à confirmer avec CoopCircuit.
# / The payment method name in OFN. Exact, case-sensitive match. Temporary.
NOM_DU_MOYEN_DE_PAIEMENT_TIBILLET = "TiBillet"


class MoyenDePaiementOFNSerializer(serializers.Serializer):
    name = serializers.CharField()


class DonneesDeLEnveloppeOFNSerializer(serializers.Serializer):
    payment_method = MoyenDePaiementOFNSerializer()


class EnveloppeWebhookOFNSerializer(serializers.Serializer):
    """
    On ne lit ici que le strict nécessaire pour décider si le webhook nous
    concerne. Une commande d'un autre moyen de paiement doit recevoir 200 même si
    le reste de son contenu est invalide : sinon OFN la renverrait pour rien.
    / Only what is needed to decide whether the webhook concerns us. An order with
    another payment method gets 200 even if the rest is invalid.
    """

    id = serializers.CharField()
    event = serializers.CharField()
    at = serializers.CharField()
    data = DonneesDeLEnveloppeOFNSerializer()


# ----------------------------------------------------------------------
# Adaptateur OFN : la commande, lue seulement quand elle est payée avec TiBillet.
# / OFN adapter: the order, read only when it is paid with TiBillet.
# ----------------------------------------------------------------------


class CommandeOFNSerializer(serializers.Serializer):
    number = serializers.CharField(max_length=50)
    email = serializers.EmailField()
    outstanding_balance = _champ_montant()
    currency = serializers.CharField(max_length=3)


# Le libellé d'une demande OFN : ce début, puis le nom de l'entreprise.
# / An OFN request's label: this start, then the enterprise name.
DEBUT_DU_LIBELLE_OFN = "Votre commande chez "


class EntrepriseOFNSerializer(serializers.Serializer):
    # Le libellé complet doit tenir dans `DemandeDePaiement.libelle` (255).
    # / The full label must fit in `DemandeDePaiement.libelle` (255).
    name = serializers.CharField(max_length=255 - len(DEBUT_DU_LIBELLE_OFN))


class CommandeTiBilletOFNSerializer(serializers.Serializer):
    """
    Le champ `data` d'une commande payée avec TiBillet.
    Attend `devise_du_lieu` dans le contexte.
    / The `data` field of a TiBillet order. Expects `devise_du_lieu` in context.
    """

    order = CommandeOFNSerializer()
    enterprise = EntrepriseOFNSerializer()

    def validate(self, donnees):
        _verifier_la_devise(
            devise_recue=donnees["order"]["currency"],
            devise_du_lieu=self.context["devise_du_lieu"],
        )
        return donnees
