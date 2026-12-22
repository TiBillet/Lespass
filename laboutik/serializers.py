# laboutik/serializers.py
# Serializers DRF pour la validation des entrées de la caisse LaBoutik.
# DRF serializers for LaBoutik POS input validation.
#
# Règle stack-ccc : toujours serializers.Serializer, jamais request.POST brut.
# Stack-ccc rule: always serializers.Serializer, never raw request.POST.

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from BaseBillet.models import PaymentMethod
from laboutik.models import PointDeVente
from laboutik.reprise_de_solde import normaliser_l_ancien_uid


class CartePrimaireSerializer(serializers.Serializer):
    """
    Valide le tag NFC envoyé par le lecteur de carte primaire.
    Validates the NFC tag sent by the primary card reader.

    LOCALISATION : laboutik/serializers.py

    Utilisé par CaisseViewSet.carte_primaire() (POST).
    Le tag_id est nettoyé (strip + majuscules) avant validation.
    Used by CaisseViewSet.carte_primaire() (POST).
    The tag_id is cleaned (strip + uppercase) before validation.
    """

    tag_id = serializers.CharField(
        max_length=50,
        error_messages={
            "required": _("Le tag NFC est requis"),
            "blank": _("Le tag NFC ne peut pas être vide"),
        },
    )

    def validate_tag_id(self, value):
        """
        Nettoie le tag_id : supprime les espaces et convertit en majuscules.
        Cleans tag_id: strips whitespace and converts to uppercase.
        """
        tag_id_nettoye = value.strip().upper()
        if not tag_id_nettoye:
            raise serializers.ValidationError(_("Le tag NFC ne peut pas être vide"))
        return tag_id_nettoye


class OuvertureParResponsableSerializer(serializers.Serializer):
    """
    Valide le choix d'un responsable dans la liste de l'écran d'ouverture.
    / Validates the manager picked in the opening screen list.

    LOCALISATION : laboutik/serializers.py

    Utilisé par CaisseViewSet.ouvrir_par_responsable() (POST).
    """

    responsable_uuid = serializers.UUIDField(
        error_messages={
            "required": _("Choisissez un responsable de caisse"),
            "invalid": _("Responsable de caisse introuvable"),
        },
    )
    # "cordova" / "pi" / "desktop" : sert au chargement des plugins Cordova
    # / Used to load the Cordova plugins
    type_app = serializers.CharField(
        max_length=20, required=False, allow_blank=True, default="unknown"
    )


class ArticlePanierSerializer(serializers.Serializer):
    """
    Valide un article individuel dans le panier (UUID produit + quantité).
    Validates a single article in the cart (product UUID + quantity).

    LOCALISATION : laboutik/serializers.py

    Utilisé par PanierSerializer comme élément de la liste d'articles.
    Used by PanierSerializer as an element of the articles list.
    """

    uuid = serializers.UUIDField(
        error_messages={
            "required": _("L'UUID du produit est requis"),
            "invalid": _("UUID de produit invalide"),
        },
    )
    quantite = serializers.IntegerField(
        min_value=1,
        error_messages={
            "required": _("La quantité est requise"),
            "min_value": _("La quantité doit être au moins 1"),
        },
    )


class PanierSerializer(serializers.Serializer):
    """
    Valide le panier complet envoyé par le formulaire d'addition.
    Validates the full cart sent by the addition form.

    LOCALISATION : laboutik/serializers.py

    Utilisé par PaiementViewSet.moyens_paiement() et .payer() (POST).
    Le formulaire d'addition envoie les articles avec des clés "repid-<uuid>".
    Cette méthode extrait et valide chaque article.
    Used by PaiementViewSet.moyens_paiement() and .payer() (POST).
    The addition form sends articles with "repid-<uuid>" keys.
    This method extracts and validates each article.
    """

    uuid_pv = serializers.UUIDField(
        error_messages={
            "required": _("L'UUID du point de vente est requis"),
            "invalid": _("UUID du point de vente invalide"),
        },
    )

    @staticmethod
    def extraire_articles_du_post(donnees_post):
        """
        Extrait les articles depuis les clés POST "repid-<uuid>" → quantité.
        Extracts articles from POST keys "repid-<uuid>" → quantity.

        LOCALISATION : laboutik/serializers.py

        Supporte deux formats de clé :
        - Ancien : "repid-<product_uuid>" → articles mono-tarif
        - Nouveau : "repid-<product_uuid>--<price_uuid>" → articles multi-tarif
        Supports two key formats:
        - Old: "repid-<product_uuid>" → single-rate articles
        - New: "repid-<product_uuid>--<price_uuid>" → multi-rate articles

        Pour le prix libre, un champ "custom-<product_uuid>--<price_uuid>" contient
        le montant en centimes. Sinon custom_amount_centimes est None.
        For free price, a "custom-<product_uuid>--<price_uuid>" field contains
        the amount in cents. Otherwise custom_amount_centimes is None.

        Retourne une liste de dicts :
        {'uuid': str, 'price_uuid': str|None, 'quantite': int, 'custom_amount_centimes': int|None, 'weight_amount': int|None}
        """
        # Pré-charger les montants custom (prix libre)
        # / Pre-load custom amounts (free price)
        montants_custom = {}
        for nom_champ, valeur in donnees_post.items():
            if not nom_champ.startswith("custom-"):
                continue
            cle_custom = nom_champ[7:]  # après "custom-"
            try:
                montants_custom[cle_custom] = int(valeur)
            except (ValueError, TypeError):
                continue

        # Pré-charger les quantités poids/volume (vente au poids/mesure)
        # / Pre-load weight/volume quantities (weight-based sales)
        quantites_poids = {}
        for nom_champ, valeur in donnees_post.items():
            if not nom_champ.startswith("weight-"):
                continue
            cle_weight = nom_champ[7:]  # après "weight-"
            try:
                quantites_poids[cle_weight] = int(valeur)
            except (ValueError, TypeError):
                continue

        articles = []
        for nom_champ, valeur in donnees_post.items():
            if not nom_champ.startswith("repid-"):
                continue
            reste = nom_champ[6:]  # après "repid-"

            # Separer product_uuid et price_uuid (separateur '--').
            # Formats possibles :
            #   "product_uuid"                     → mono-tarif (ancien format)
            #   "product_uuid--price_uuid"         → multi-tarif (tarif fixe)
            #   "product_uuid--price_uuid--N"      → montant variable (prix libre, poids/mesure)
            # Le 3e segment (--N) est un differenciateur unique cote JS,
            # ignore ici — seuls product_uuid et price_uuid comptent.
            # / Separate product_uuid and price_uuid ('--' separator).
            # The 3rd segment (--N) is a JS-side unique differentiator, ignored here.
            parts = reste.split("--")
            uuid_product = parts[0]
            uuid_price = parts[1] if len(parts) >= 2 else None
            # parts[2] (suffixe variable) est ignore / parts[2] (variable suffix) is ignored

            try:
                quantite = int(valeur)
            except (ValueError, TypeError):
                continue
            if quantite > 0:
                # Chercher le montant custom associé (même clé que reste)
                # / Look for associated custom amount (same key as reste)
                custom_amount = montants_custom.get(reste, None)
                weight_amount = quantites_poids.get(reste, None)

                articles.append(
                    {
                        "uuid": uuid_product,
                        "price_uuid": uuid_price,
                        "quantite": quantite,
                        "custom_amount_centimes": custom_amount,
                        "weight_amount": weight_amount,
                    }
                )
        return articles


# --------------------------------------------------------------------------- #
#  Serializer Phase 5 — Cloture de caisse                                     #
#  Phase 5 serializer — Cash register closure                                 #
# --------------------------------------------------------------------------- #


class ClotureSerializer(serializers.Serializer):
    """
    Valide les donnees de cloture de caisse.
    Validates cash register closure data.

    LOCALISATION : laboutik/serializers.py

    Utilise par CaisseViewSet.cloturer() (POST).
    Le datetime_ouverture est calcule automatiquement (1ere vente apres derniere cloture).
    Used by CaisseViewSet.cloturer() (POST).
    datetime_ouverture is computed automatically (1st sale after last closure).
    """

    uuid_pv = serializers.UUIDField(
        error_messages={
            "required": _("L'UUID du point de vente est requis"),
            "invalid": _("UUID du point de vente invalide"),
        },
    )
    # Le choix du caissier devant l'alerte des ventes non terminees.
    # « 1 » est l'ancienne valeur d'une page ouverte avant le deploiement : elle vaut
    # « abandonner ». Absent : l'alerte s'affiche s'il reste quelque chose.
    # / The cashier's choice on the "unfinished sales" alert. "1" is the legacy value
    # and means "abandonner". Absent: the alert is shown if anything is left.
    forcer = serializers.ChoiceField(
        choices=["garder", "abandonner", "1"],
        required=False,
        error_messages={
            "invalid_choice": _("Choix de clôture invalide"),
        },
    )


# --------------------------------------------------------------------------- #
#  Serializer Phase 5 — Export rapport cloture                                 #
#  Phase 5 serializer — Closure report export                                  #
# --------------------------------------------------------------------------- #


class ClientIdentificationSerializer(serializers.Serializer):
    """
    Valide le formulaire d'identification client POS (adhesion, recharge, ou mixte).
    Validates the POS client identification form (membership, top-up, or mixed).

    LOCALISATION : laboutik/serializers.py

    Utilise par PaiementViewSet.identifier_client() quand le formulaire est soumis
    (pas pour le scan NFC — dans ce cas, l'identification vient de la carte).
    Used by PaiementViewSet.identifier_client() when the form is submitted
    (not for NFC scan — in that case, identification comes from the card).

    Les noms de champs (email_adhesion, prenom_adhesion, nom_adhesion) sont conserves
    pour compatibilite avec payer() qui les lit depuis le POST.
    Field names are kept for backwards compatibility with payer() which reads them from POST.
    """

    email_adhesion = serializers.EmailField(
        error_messages={
            "required": _("L'email est obligatoire"),
            "invalid": _("Email invalide"),
        },
    )
    prenom_adhesion = serializers.CharField(
        required=True,
        max_length=200,
        error_messages={
            "required": _("Le prénom est obligatoire"),
            "blank": _("Le prénom ne peut pas être vide"),
        },
    )
    nom_adhesion = serializers.CharField(
        required=True,
        max_length=200,
        error_messages={
            "required": _("Le nom est obligatoire"),
            "blank": _("Le nom ne peut pas être vide"),
        },
    )
    tag_id = serializers.CharField(
        required=False,
        allow_blank=True,
    )


class CorrectionPaiementSerializer(serializers.Serializer):
    """
    Valide les donnees d'une correction de moyen de paiement.
    Validates payment method correction data.

    LOCALISATION : laboutik/serializers.py

    Utilise par PaiementViewSet.corriger_moyen_paiement() (POST).
    Used by PaiementViewSet.corriger_moyen_paiement() (POST).

    Seuls les moyens ESP (CA), CB (CC) et CHQ (CH) sont autorises.
    Only CASH (CA), CC (CC) and CHECK (CH) are allowed.
    """

    ligne_uuid = serializers.UUIDField(
        required=True,
        error_messages={
            "required": _("L'identifiant de la ligne est obligatoire"),
            "invalid": _("Identifiant de ligne invalide"),
        },
    )
    nouveau_moyen = serializers.ChoiceField(
        choices=[
            ("CA", _("Especes")),
            ("CC", _("Carte bancaire")),
            ("CH", _("Cheque")),
        ],
        required=True,
        error_messages={
            "required": _("Le nouveau moyen de paiement est obligatoire"),
            "invalid_choice": _("Moyen de paiement invalide"),
        },
    )
    raison = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
    )
    # LE moyen corrige (champ cache du formulaire, transmis par le bouton du detail :
    # un bouton par moyen). La route relit sous verrou le net de ce moyen dans les
    # reglements de la vente : apres une premiere correction il vaut 0, et un
    # deuxieme envoi du meme formulaire (double clic, deux caisses) est refuse au
    # lieu de deplacer l'argent une deuxieme fois. Obligatoire : le seul formulaire
    # qui poste vers cette route (hx_corriger_moyen_paiement.html) l'envoie
    # toujours, rempli.
    # / THE corrected method (hidden field, sent by the detail button). The route
    #   re-reads its net under lock: a second submission is refused. Required.
    # Le code doit être un moyen de paiement connu (`PaymentMethod`) : un code
    # inventé est refusé ici, avant toute règle métier. Les règles de la route
    # (`raison_du_refus_de_correction`) disent ensuite si ce moyen se corrige.
    # / The code must be a known PaymentMethod: an invented code is refused here,
    #   before any business rule.
    ancien_moyen = serializers.ChoiceField(
        choices=PaymentMethod.choices,
        required=True,
        allow_blank=False,
        error_messages={
            "required": _("Le moyen affiché par le formulaire manque : rouvrez la vente."),
            "blank": _("Le moyen affiché par le formulaire manque : rouvrez la vente."),
            "invalid_choice": _("Moyen de paiement à corriger inconnu : rouvrez la vente."),
        },
    )

    def validate_raison(self, value):
        """Nettoie la raison (strip). / Cleans the reason (strip)."""
        return value.strip() if value else ""


class FondDeCaisseSerializer(serializers.Serializer):
    """
    Valide le montant du fond de caisse (en euros, avec virgule FR acceptee).
    Validates cash float amount (in euros, FR comma accepted).

    LOCALISATION : laboutik/serializers.py

    Utilise par CaisseViewSet.fond_de_caisse() (POST).
    Used by CaisseViewSet.fond_de_caisse() (POST).
    """

    montant_euros = serializers.CharField(
        required=True,
        error_messages={
            "required": _("Le montant est obligatoire"),
        },
    )

    def validate_montant_euros(self, value):
        """
        Convertit le montant euros (string) en centimes (int).
        Accepte la virgule comme separateur decimal (locale FR).
        / Converts euros amount (string) to cents (int).
        Accepts comma as decimal separator (FR locale).
        """
        from decimal import Decimal, InvalidOperation

        try:
            montant_nettoye = value.replace(",", ".")
            montant_decimal = Decimal(montant_nettoye)
            montant_centimes = int(round(montant_decimal * 100))
        except (InvalidOperation, ValueError):
            raise serializers.ValidationError(_("Montant invalide"))

        if montant_centimes < 0:
            raise serializers.ValidationError(_("Le montant ne peut pas etre negatif"))

        return montant_centimes


class SortieDeCaisseSerializer(serializers.Serializer):
    """
    Valide une sortie de caisse avec ventilation par coupure.
    Le total est recalcule cote serveur (ne jamais faire confiance au client).
    / Validates a cash withdrawal with denomination breakdown.
    Total is recalculated server-side (never trust the client).

    LOCALISATION : laboutik/serializers.py

    Utilise par CaisseViewSet.creer_sortie_de_caisse() (POST).
    Used by CaisseViewSet.creer_sortie_de_caisse() (POST).
    """

    uuid_pv = serializers.UUIDField(
        required=True,
        error_messages={
            "required": _("Le point de vente est obligatoire"),
            "invalid": _("Identifiant de point de vente invalide"),
        },
    )
    note = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
    )


class RechargeMontantLibreSerializer(serializers.Serializer):
    """
    Valide le montant libre saisi dans la popup « check carte » (zone Recharger).
    Validates the free amount typed in the card check popup (top-up zone).

    LOCALISATION : laboutik/serializers.py

    Utilise par PaiementViewSet.recharge_carte() (GET).
    Le caissier tape un montant en euros (ex : "12,50" ou "12.5").
    On accepte la virgule, puis on renvoie le montant en centimes.
    Le minimum est le prix de base du tarif libre (passe dans le contexte).
    / Used by PaiementViewSet.recharge_carte() (GET). The cashier types an
    amount in euros; comma accepted; returns cents. Minimum = the free
    price's base price (passed in the serializer context).
    """

    montant = serializers.CharField(
        max_length=12,
        error_messages={
            "required": _("Saisissez un montant"),
            "blank": _("Saisissez un montant"),
        },
    )

    def validate_montant(self, value):
        """
        Transforme "12,50" en 1250 centimes et verifie le minimum.
        / Turns "12,50" into 1250 cents and checks the minimum.
        """
        from decimal import Decimal, InvalidOperation

        texte_nettoye = value.strip().replace(",", ".")
        try:
            montant_en_euros = Decimal(texte_nettoye)
        except InvalidOperation:
            raise serializers.ValidationError(_("Montant invalide"))

        # Pas plus de deux chiffres apres la virgule
        # / No more than two decimals
        if montant_en_euros != montant_en_euros.quantize(Decimal("0.01")):
            raise serializers.ValidationError(_("Montant invalide"))

        montant_en_centimes = int(montant_en_euros * 100)

        if montant_en_centimes <= 0:
            raise serializers.ValidationError(_("Le montant doit être positif"))

        # Plafond de securite : evite une faute de frappe a 5 chiffres
        # / Safety cap: prevents a 5-digit typo
        montant_maximum_en_centimes = 1000000
        if montant_en_centimes > montant_maximum_en_centimes:
            raise serializers.ValidationError(_("Montant trop élevé"))

        montant_minimum_en_centimes = self.context.get("minimum_centimes", 0)
        if montant_en_centimes < montant_minimum_en_centimes:
            raise serializers.ValidationError(_("Montant inférieur au minimum"))

        return montant_en_centimes


class AppuiZoneRechargeClientSerializer(serializers.Serializer):
    """
    Valide un appui dans la zone « Ajouter une recharge » de l'ecran « client identifie ».
    / Validates a tap in the "Add a top-up" zone of the identified-client screen.

    LOCALISATION : laboutik/serializers.py

    Utilise par PaiementViewSet.identifier_client() (POST).
    Deux appuis possibles :
    - « +5 » : recharge_du_client vaut « <uuid produit>--<uuid tarif> ».
      Le produit doit etre une recharge PAYANTE du lieu, et le tarif un tarif
      FIXE de ce produit. La liste permise est passee dans le contexte
      (cle « produits_de_recharge_payante », voir
      views.py:_produits_de_recharge_payante_du_lieu). Une valeur forgee
      (autre produit, recharge offerte, tarif libre, texte quelconque) est refusee.
    - « Retirer la recharge » : retirer_les_recharges_du_client vaut « 1 ».
    / "+5": "<product uuid>--<price uuid>", must be a paid top-up of the venue with
      a fixed price (allowed list in the context). "Remove": the flag is "1".

    validated_data :
    - recharge_du_client : tuple (Product, Price), ou None si pas d'appui « +N » ;
    - retirer_les_recharges_du_client : bool.
    """

    recharge_du_client = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        max_length=80,
    )
    retirer_les_recharges_du_client = serializers.BooleanField(
        required=False,
        default=False,
    )

    def validate_recharge_du_client(self, value):
        """
        Transforme « <produit>--<tarif> » en (Product, Price) permis, ou None si vide.
        / Turns "<product>--<price>" into an allowed (Product, Price), or None if empty.
        """
        import uuid

        texte_nettoye = value.strip()
        if not texte_nettoye:
            return None

        uuid_du_produit_texte, separateur, uuid_du_tarif_texte = texte_nettoye.partition("--")
        if not separateur:
            raise serializers.ValidationError(_("Recharge inconnue"))
        try:
            uuid_du_produit = uuid.UUID(uuid_du_produit_texte)
            uuid_du_tarif = uuid.UUID(uuid_du_tarif_texte)
        except ValueError:
            raise serializers.ValidationError(_("Recharge inconnue"))

        produits_de_recharge_payante = self.context["produits_de_recharge_payante"]
        for produit, tarifs_fixes in produits_de_recharge_payante:
            if produit.uuid != uuid_du_produit:
                continue
            for tarif in tarifs_fixes:
                if tarif.uuid == uuid_du_tarif:
                    return (produit, tarif)

        raise serializers.ValidationError(_("Recharge inconnue"))


class StockInsuffisantSerializer(serializers.Serializer):
    """
    Valide la demande du message "stock insuffisant" (garde stock au clic).
    / Validates the "insufficient stock" message request (click stock guard).

    LOCALISATION : laboutik/serializers.py

    Utilise par PaiementViewSet.stock_insuffisant() (GET).
    articles.js:verifierStockAvantAjout() a refuse un ajout au panier et
    demande au serveur le texte du message (popup hx_messages.html).
    / Used by PaiementViewSet.stock_insuffisant() (GET).
    """

    product_uuid = serializers.UUIDField()
    # Ce que le panier demandait AVANT ce clic (en unite de stock : pieces, g, cl)
    # / What the cart already requested BEFORE this click (stock unit)
    quantite_au_panier = serializers.IntegerField(min_value=0)
    # Ce que le clic refuse voulait ajouter (1 piece, 50 cl, 200 g...)
    # / What the refused click wanted to add
    quantite_a_ajouter = serializers.IntegerField(min_value=1)


# --------------------------------------------------------------------------- #
#  Panneau article (mode édition) : écran Stock                                #
#  Article panel (edit mode): Stock screen                                     #
# --------------------------------------------------------------------------- #

# Unités proposées dans le panneau stock, selon l'unité du stock.
# Le nombre est le multiplicateur vers l'unité de base, celle de la base de données.
# La première unité de chaque liste est l'unité de base : c'est le choix par défaut.
# Un stock en pièces (UN) n'a pas de choix : il n'est pas dans ce dictionnaire.
# Lu aussi par laboutik/views.py (_build_stock_context) pour afficher les boutons.
# / Units offered in the stock panel, per stock unit. The number converts to the
# / base unit stored in the database. The first unit is the base unit (default).
UNITES_DE_SAISIE_PAR_UNITE_DE_STOCK = {
    "GR": {"g": 1, "kg": 1000},
    "CL": {"cl": 1, "L": 100},
}


class SaisieQuantiteStockSerializer(serializers.Serializer):
    """
    Convertit la quantité tapée au POS dans l'unité de base du stock.
    Exemple : 1,5 kg devient 1500 (grammes). 0,33 L devient 33 (centilitres).
    / Converts the quantity typed at the POS into the stock's base unit.

    LOCALISATION : laboutik/serializers.py

    Utilise par ArticlePanelViewSet.stock_action() (POST), AVANT
    MouvementRapideSerializer ou AjustementSerializer.
    Contexte obligatoire : {"unite_du_stock": Stock.unite} ("UN", "CL" ou "GR").

    Résultat : validated_data["quantite_en_unite_de_base"].
    - Unité de base (g, cl), unité absente ou stock en pièces : le texte est gardé
      tel quel. Le serializer suivant le valide comme un entier.
    - Grande unité (kg, L) : décimales acceptées, avec un point ou une virgule.
      Le résultat doit tomber sur un nombre entier de g ou de cl.
    - Unité inconnue pour ce stock (ex : "kg" sur un stock en cl) : refusée.
    / Result: validated_data["quantite_en_unite_de_base"]. Base unit: text kept for
    / the next serializer. kg or L: decimals accepted, whole g or cl required.
    """

    quantite = serializers.CharField(
        max_length=20,
        error_messages={
            "required": _("Saisissez une quantité."),
            "blank": _("Saisissez une quantité."),
        },
    )
    unite_choisie = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        from decimal import Decimal, InvalidOperation

        unite_du_stock = self.context["unite_du_stock"]
        unites_possibles = UNITES_DE_SAISIE_PAR_UNITE_DE_STOCK.get(unite_du_stock, {})
        unite_choisie = attrs.get("unite_choisie", "")

        # Pas d'unité envoyée, ou stock en pièces : unité de base.
        # / No unit posted, or stock in pieces: base unit.
        if not unite_choisie or not unites_possibles:
            attrs["quantite_en_unite_de_base"] = attrs["quantite"]
            return attrs

        if unite_choisie not in unites_possibles:
            raise serializers.ValidationError({"unite_choisie": _("Unité inconnue.")})

        multiplicateur = unites_possibles[unite_choisie]

        # Unité de base : rien à convertir, le serializer suivant valide.
        # / Base unit: nothing to convert, the next serializer validates.
        if multiplicateur == 1:
            attrs["quantite_en_unite_de_base"] = attrs["quantite"]
            return attrs

        # Le clavier français peut envoyer une virgule : on la remplace par un point.
        # / A French keyboard may send a comma: replace it with a dot.
        quantite_avec_point = attrs["quantite"].strip().replace(",", ".")
        try:
            quantite_en_grande_unite = Decimal(quantite_avec_point)
        except InvalidOperation:
            raise serializers.ValidationError({"quantite": _("Quantité invalide.")})

        if not quantite_en_grande_unite.is_finite():
            raise serializers.ValidationError({"quantite": _("Quantité invalide.")})

        quantite_en_unite_de_base = quantite_en_grande_unite * multiplicateur

        # Le stock se compte en g ou en cl entiers : 0,3335 L est refusé.
        # / Stock is counted in whole g or cl: 0.3335 L is refused.
        quantite_est_entiere = (
            quantite_en_unite_de_base == quantite_en_unite_de_base.to_integral_value()
        )
        if not quantite_est_entiere:
            unite_de_base = list(unites_possibles.keys())[0]
            raise serializers.ValidationError(
                {
                    "quantite": _(
                        "Quantité trop précise : le stock se compte en %(unite)s entiers."
                    )
                    % {"unite": unite_de_base}
                }
            )

        attrs["quantite_en_unite_de_base"] = int(quantite_en_unite_de_base)
        return attrs


# Types de stock proposés pour COMMENCER le suivi d'un article qui n'a pas de stock.
# Le type donne l'unité de base du stock : pièces, grammes ou centilitres.
# Le choix g/kg ou cl/L ne se fait qu'à la saisie d'une quantité.
# / Stock types offered to START tracking. g/kg or cl/L is only picked when typing a quantity.
TYPES_DE_STOCK_DU_PANNEAU = ["UN", "GR", "CL"]


class PanneauQuantiteCompteeSerializer(serializers.Serializer):
    """
    Valide la quantité comptée qui allume le suivi du stock (écran Stock du panneau).
    / Validates the counted quantity that switches stock tracking on.

    LOCALISATION : laboutik/serializers.py

    Utilise par ArticlePanelViewSet.stock_suivi_reprendre() et
    ArticlePanelViewSet.stock_suivi_commencer().

    L'unité du stock vient :
    - pour REPRENDRE, du stock existant : contexte {"unite_du_stock": Stock.unite} ;
    - pour COMMENCER, du type coché (champ unite_du_stock : UN, GR ou CL, soit
      unité, poids ou volume). Contexte vide.

    unite_choisie est l'unité de SAISIE de la quantité : g ou kg pour un stock au
    poids, cl ou L pour un stock au volume, rien pour des pièces. La conversion
    (1,5 kg devient 1500 g) passe par SaisieQuantiteStockSerializer, qui refuse une
    unité qui ne va pas avec le stock (kg sur un stock au volume).
    La quantité doit être un entier positif ou nul (0 est accepté).
    Résultat : validated_data["unite_du_stock"] et validated_data["quantite_comptee"].
    / Result: validated_data["unite_du_stock"] and validated_data["quantite_comptee"].
    """

    quantite = serializers.CharField(
        max_length=20,
        error_messages={
            "required": _("Saisissez la quantité comptée."),
            "blank": _("Saisissez la quantité comptée."),
        },
    )
    unite_choisie = serializers.CharField(required=False, allow_blank=True)
    unite_du_stock = serializers.ChoiceField(
        choices=TYPES_DE_STOCK_DU_PANNEAU,
        required=False,
        error_messages={
            "invalid_choice": _("Choisissez le type de stock : unité, poids ou volume."),
        },
    )

    def validate(self, attrs):
        # Le stock existant fait foi. Sinon, le type coché dans le formulaire.
        # / The existing stock wins. Otherwise, the checked type.
        unite_du_stock = self.context.get("unite_du_stock") or attrs.get(
            "unite_du_stock"
        )
        if not unite_du_stock:
            raise serializers.ValidationError(
                {
                    "unite_du_stock": _(
                        "Choisissez le type de stock : unité, poids ou volume."
                    )
                }
            )

        serializer_de_conversion = SaisieQuantiteStockSerializer(
            data={
                "quantite": attrs["quantite"],
                "unite_choisie": attrs.get("unite_choisie", ""),
            },
            context={"unite_du_stock": unite_du_stock},
        )
        if not serializer_de_conversion.is_valid():
            raise serializers.ValidationError(serializer_de_conversion.errors)
        quantite_en_unite_de_base = serializer_de_conversion.validated_data[
            "quantite_en_unite_de_base"
        ]

        # Entier positif ou nul : mêmes messages que la reprise du suivi dans l'admin.
        # / Whole number >= 0: same messages as the admin resume.
        from inventaire.serializers import ReprendreSuiviSerializer

        serializer_de_la_quantite = ReprendreSuiviSerializer(
            data={"quantite_comptee": quantite_en_unite_de_base}
        )
        if not serializer_de_la_quantite.is_valid():
            raise serializers.ValidationError(
                {"quantite": serializer_de_la_quantite.errors["quantite_comptee"]}
            )

        attrs["unite_du_stock"] = unite_du_stock
        attrs["quantite_comptee"] = serializer_de_la_quantite.validated_data[
            "quantite_comptee"
        ]
        return attrs


# --------------------------------------------------------------------------- #
#  Panneau article (mode édition) : écrans du mode gérant                      #
#  Article panel (edit mode): manager mode screens                             #
# --------------------------------------------------------------------------- #


def categories_proposees_dans_le_panneau():
    """
    Les catégories que le panneau article propose, dans l'ordre de la caisse.
    / The categories offered by the article panel, in POS order.

    LOCALISATION : laboutik/serializers.py

    La catégorie « Financement participatif » n'est jamais proposée : elle range le
    produit technique des contributions en ligne (`crowds`), jamais vendu en caisse.
    Sert à la fois à l'affichage (ArticlePanelViewSet._contexte_categorie) et à la
    validation (PanneauArticleCategorieSerializer) : une catégorie masquée ne peut pas
    non plus être choisie par un POST forgé.
    / The crowdfunding category is never offered: it only holds the online
    contributions product. Used for both display and validation.
    """
    from BaseBillet.models import CategorieProduct
    from laboutik.plan_comptable_par_defaut import (
        NOM_CATEGORIE_FINANCEMENT_PARTICIPATIF,
    )

    # select_related("tva") : l'écran affiche la TVA de chaque catégorie.
    # / The screen shows each category's VAT.
    return (
        CategorieProduct.objects.exclude(name=NOM_CATEGORIE_FINANCEMENT_PARTICIPATIF)
        .select_related("tva")
        .order_by("poid_liste", "name")
    )


class PanneauArticleCategorieSerializer(serializers.Serializer):
    """
    Valide la catégorie choisie dans le panneau article (écran « Catégorie »).
    / Validates the category picked in the article panel.

    LOCALISATION : laboutik/serializers.py

    Utilise par ArticlePanelViewSet.categorie_choisir() (POST).
    categorie_uuid vide = « Sans catégorie » : DRF le transforme en None
    (allow_null, donnée de formulaire). Sinon, l'UUID d'une des catégories de
    `categories_proposees_dans_le_panneau()`.
    Résultat : validated_data["categorie"], la catégorie trouvée ou None.
    / Empty = no category (None). Result: validated_data["categorie"].

    tva_de_la_categorie : la réponse du gérant quand la TVA de la catégorie
    diffère de celle de l'article (écran article_panel_categorie_tva.html) :
    « prendre » (l'article prend la TVA de la catégorie) ou « garder ». Absente :
    la question n'a pas encore été posée.
    / The manager's answer when the category VAT differs: take or keep.
    """

    TVA_PRENDRE = "prendre"
    TVA_GARDER = "garder"

    categorie_uuid = serializers.UUIDField(allow_null=True)
    tva_de_la_categorie = serializers.ChoiceField(
        choices=[TVA_PRENDRE, TVA_GARDER], required=False
    )

    def validate(self, attrs):
        uuid_de_la_categorie = attrs["categorie_uuid"]
        if uuid_de_la_categorie is None:
            attrs["categorie"] = None
            return attrs

        categorie_trouvee = categories_proposees_dans_le_panneau().filter(
            uuid=uuid_de_la_categorie
        ).first()
        if categorie_trouvee is None:
            raise serializers.ValidationError(
                {"categorie_uuid": _("Catégorie introuvable.")}
            )
        attrs["categorie"] = categorie_trouvee
        return attrs


class PanneauArticleTarifSerializer(serializers.Serializer):
    """
    Valide le nouveau montant d'un tarif (écran « Tarifs » du panneau article).
    / Validates a price's new amount (article panel "Prices" screen).

    LOCALISATION : laboutik/serializers.py

    Utilise par ArticlePanelViewSet.tarif_modifier() (POST).
    Classe mère de PanneauArticleNouveauTarifSerializer et de NouvelArticleSerializer.
    Ce dernier appelle aussi validate_prix() pour le prix d'achat : changer cette
    règle change les deux montants.
    / Parent of two serializers; validate_prix() also checks the purchase price.
    Le gérant tape un montant (ex : "3,50" ou "3.5"). On accepte la virgule.
    On renvoie un Decimal à deux décimales, comme Price.prix.
    Limite : Price.prix est un DecimalField(max_digits=6) → 9999,99 au plus.
    / Comma accepted. Returns a 2-decimal Decimal, like Price.prix (max 9999.99).
    """

    prix = serializers.CharField(
        max_length=12,
        error_messages={
            "required": _("Saisissez un montant"),
            "blank": _("Saisissez un montant"),
        },
    )

    def validate_prix(self, value):
        from decimal import Decimal, InvalidOperation

        texte_nettoye = value.strip().replace(",", ".")
        try:
            prix_saisi = Decimal(texte_nettoye)
        except InvalidOperation:
            raise serializers.ValidationError(_("Montant invalide"))

        if not prix_saisi.is_finite():
            raise serializers.ValidationError(_("Montant invalide"))

        # is_signed() refuse aussi « -0 », qui n'est pas inférieur à zéro.
        # / is_signed() also refuses "-0", which is not below zero.
        if prix_saisi.is_signed():
            raise serializers.ValidationError(_("Le montant ne peut pas être négatif"))

        # INDISPENSABLE avant quantize() : sur un nombre trop grand (« 1e30 »),
        # quantize() lève InvalidOperation.
        # / Must stay before quantize(), which raises on a huge number.
        prix_maximum = Decimal("9999.99")
        if prix_saisi > prix_maximum:
            raise serializers.ValidationError(_("Montant trop élevé"))

        # Pas plus de deux chiffres après la virgule
        # / No more than two decimals
        if prix_saisi != prix_saisi.quantize(Decimal("0.01")):
            raise serializers.ValidationError(_("Montant invalide"))

        return prix_saisi.quantize(Decimal("0.01"))


class PanneauArticleNouveauTarifSerializer(PanneauArticleTarifSerializer):
    """
    Valide un nouveau tarif créé depuis l'écran « Tarifs » du panneau article.
    / Validates a new price created from the article panel "Prices" screen.

    LOCALISATION : laboutik/serializers.py

    Utilise par ArticlePanelViewSet.tarif_creer() (POST).
    Volontairement minimal : un montant en euros (mêmes règles que
    PanneauArticleTarifSerializer, dont il hérite le champ « prix ») et « prix
    libre » oui/non. Tout le reste (nom, points, poids, contenance, réservé aux
    adhérents...) se règle dans l'administration.
    - free_price : case cochée = prix libre, « prix » est alors le minimum.
      (Une case décochée n'est pas envoyée par le navigateur : DRF la lit comme
      False.)
    / Minimal: an amount in euros and "open price" yes/no; the rest in the admin.
    """

    free_price = serializers.BooleanField(required=False, default=False)


class PanneauArticleCouleurSerializer(serializers.Serializer):
    """
    Valide les couleurs d'une tuile (écran « Apparence » du panneau article).
    / Validates a tile's colors (article panel "Appearance" screen).

    LOCALISATION : laboutik/serializers.py

    Utilise par ArticlePanelViewSet.apparence_couleur() (POST).
    - couleur_fond_pos : vide (= couleur de la catégorie) ou #rrggbb.
    - couleur_texte_pos : absent pour une pastille (la vue calcule le texte),
      ou #rrggbb pour le sélecteur libre.
    Les couleurs sont écrites dans le CSS de la caisse : on n'accepte que #rrggbb.
    / Colors are written into the POS CSS: only #rrggbb is accepted.
    """

    couleur_fond_pos = serializers.RegexField(
        regex=r"^(#[0-9a-fA-F]{6})?$",
        allow_blank=True,
        error_messages={"invalid": _("Couleur invalide : utilisez le format #rrggbb.")},
    )
    couleur_texte_pos = serializers.RegexField(
        regex=r"^#[0-9a-fA-F]{6}$",
        required=False,
        error_messages={"invalid": _("Couleur invalide : utilisez le format #rrggbb.")},
    )

    def validate_couleur_fond_pos(self, value):
        return value.lower()

    def validate_couleur_texte_pos(self, value):
        return value.lower()


class PanneauArticleIconeSerializer(serializers.Serializer):
    """
    Valide l'icône choisie (écran « Apparence » du panneau article).
    / Validates the picked icon (article panel "Appearance" screen).

    LOCALISATION : laboutik/serializers.py

    Utilise par ArticlePanelViewSet.apparence_icone() (POST).
    Vide = icône de la catégorie. Sinon, un nom de la liste ICON_POS de l'admin
    (Administration/admin/products.py) : la même liste que la fiche article.
    / Empty = category icon. Otherwise a name from the admin's ICON_POS list.
    """

    icon_pos = serializers.CharField(allow_blank=True, max_length=50)

    def validate_icon_pos(self, value):
        return _valider_un_nom_d_icone(value)


def _valider_un_nom_d_icone(nom_saisi):
    """
    Vérifie qu'un nom d'icône est vide ou dans la liste ICON_POS de l'admin
    (Administration/admin/products.py). La caisse l'affiche tel quel avec la
    police Material Symbols : un nom hors liste afficherait du texte brut.
    / Checks an icon name is empty or in the admin's ICON_POS list.

    LOCALISATION : laboutik/serializers.py

    Utilise par PanneauArticleIconeSerializer, PanneauArticleNouvelleCategorieSerializer,
    PanneauArticleNouveauPointDeVenteSerializer, CategorieModifierSerializer et
    NouvelArticleSerializer.
    Import local : Administration importe laboutik.views (import circulaire).

    :param nom_saisi: texte posté (str)
    :return: le nom d'icône nettoyé, ou "" (str)
    :raises serializers.ValidationError: nom hors liste
    """
    from Administration.admin.products import ICON_POS

    nom_icone = nom_saisi.strip()
    if not nom_icone:
        return ""

    noms_des_icones_autorisees = []
    for nom_icone_de_la_liste, _libelle in ICON_POS:
        noms_des_icones_autorisees.append(nom_icone_de_la_liste)
    if nom_icone not in noms_des_icones_autorisees:
        raise serializers.ValidationError(_("Icône inconnue."))
    return nom_icone


class PanneauArticleNouvelleCategorieSerializer(serializers.Serializer):
    """
    Valide une nouvelle catégorie créée depuis le panneau article (mode gérant).
    / Validates a new category created from the article panel.

    LOCALISATION : laboutik/serializers.py

    Utilise par ArticlePanelViewSet.categorie_nouvelle() (POST).
    - name : obligatoire, unique (sans tenir compte des majuscules).
    - couleur_fond : vide ou une couleur de la palette pastel de l'admin
      (PALETTE_PASTEL_CAISSE), comme le formulaire de catégorie de l'admin.
    - icon : vide ou un nom de ICON_POS.
    / name required and unique; pastel palette color or empty; ICON_POS icon or empty.
    """

    name = serializers.CharField(
        max_length=200,
        error_messages={
            "required": _("Donnez un nom à la catégorie."),
            "blank": _("Donnez un nom à la catégorie."),
        },
    )
    couleur_fond = serializers.CharField(allow_blank=True, required=False, default="")
    icon = serializers.CharField(
        allow_blank=True, required=False, default="", max_length=50
    )

    def validate_name(self, value):
        from BaseBillet.models import CategorieProduct

        nom_nettoye = value.strip()
        if CategorieProduct.objects.filter(name__iexact=nom_nettoye).exists():
            raise serializers.ValidationError(
                _("Une catégorie porte déjà ce nom.")
            )
        return nom_nettoye

    def validate_couleur_fond(self, value):
        from Administration.admin.products import codes_de_la_palette_pastel_caisse

        couleur = value.strip().lower()
        if couleur and couleur not in codes_de_la_palette_pastel_caisse():
            raise serializers.ValidationError(_("Couleur inconnue."))
        return couleur

    def validate_icon(self, value):
        return _valider_un_nom_d_icone(value)


class PanneauArticleNouveauPointDeVenteSerializer(serializers.Serializer):
    """
    Valide un nouveau point de vente créé depuis le panneau article (mode gérant).
    / Validates a new point of sale created from the article panel.

    LOCALISATION : laboutik/serializers.py

    Utilise par ArticlePanelViewSet.point_de_vente_nouveau() (POST).
    - name : obligatoire, unique (sans tenir compte des majuscules).
    - comportement : Direct, Billetterie ou Restaurant, comme dans l'admin. Les autres
      types ne se créent plus à la main (Cashless, Adhésions), ou se créent tout
      seuls (Tireuse).
    - accepte_especes, accepte_carte_bancaire, accepte_cheque : cases à cocher.
      Une case décochée n'est pas envoyée par le navigateur : DRF la lit comme False.
    / Direct, Ticketing or Restaurant only; unchecked boxes are not posted and read as False.
    """

    name = serializers.CharField(
        max_length=200,
        error_messages={
            "required": _("Donnez un nom au point de vente."),
            "blank": _("Donnez un nom au point de vente."),
        },
    )
    icon = serializers.CharField(
        allow_blank=True, required=False, default="", max_length=50
    )
    comportement = serializers.ChoiceField(
        choices=[
            PointDeVente.DIRECT,
            PointDeVente.BILLETTERIE,
            PointDeVente.RESTAURANT,
        ],
        error_messages={"invalid_choice": _("Type de caisse inconnu.")},
    )
    accepte_especes = serializers.BooleanField()
    accepte_carte_bancaire = serializers.BooleanField()
    accepte_cheque = serializers.BooleanField()

    def validate_name(self, value):
        nom_nettoye = value.strip()
        if PointDeVente.objects.filter(name__iexact=nom_nettoye).exists():
            raise serializers.ValidationError(
                _("Un point de vente porte déjà ce nom.")
            )
        return nom_nettoye

    def validate_icon(self, value):
        return _valider_un_nom_d_icone(value)


def filtre_des_articles_modifiables_depuis_la_caisse():
    """
    LA règle des articles que le mode édition de la caisse peut modifier : les
    articles de VENTE seulement (methode_caisse VT), jamais une adhésion ni un
    billet. Tout le reste se modifie dans l'administration.
    / THE rule of articles the POS edit mode may change: sale articles only.

    LOCALISATION : laboutik/serializers.py

    POURQUOI : une adhésion et un billet sont aussi vendus en ligne. Leurs tarifs
    demandent des réglages que la caisse ne connaît pas (durée, jauge...), et
    leur ordre (Product.poids) range aussi les pages du site. Une recharge, un
    retour de consigne ou un produit technique sont gérés par TiBillet.
    / Memberships and tickets are also sold online; others are technical.

    Utilisée partout où le mode édition touche un article : panneau article
    (garde centrale), glisser-déposer (OrdreDesProduitsSerializer), « Ajouter au
    point de vente », « Appliquer la TVA aux articles », classes des tuiles.

    :return: un Q, à passer à Product.objects.filter()
    """
    from django.db.models import Q

    from BaseBillet.models import Product

    return Q(methode_caisse=Product.VENTE) & ~Q(
        categorie_article__in=[Product.ADHESION, Product.BILLET, Product.FREERES]
    )


def l_article_se_modifie_depuis_la_caisse(produit):
    """
    La même règle que filtre_des_articles_modifiables_depuis_la_caisse(), pour
    un article déjà chargé. / Same rule, for a loaded article.
    """
    from BaseBillet.models import Product

    if produit.methode_caisse != Product.VENTE:
        return False
    categories_gerees_dans_l_admin = [Product.ADHESION, Product.BILLET, Product.FREERES]
    return produit.categorie_article not in categories_gerees_dans_l_admin


def _verifier_une_liste_d_uuid_sans_doublon_et_existante(modele, liste_d_uuid):
    """
    Vérifie une liste d'uuid envoyée par le mode édition de la caisse.
    / Checks a uuid list sent by the POS edit mode.

    LOCALISATION : laboutik/serializers.py

    Refuse les doublons et les uuid qui ne sont pas des lignes du modèle
    dans le lieu courant (le schéma du lieu isole déjà les données).
    / Rejects duplicates and uuids that are not rows of the model.
    """
    uuids_deja_vus = set()
    for uuid_recu in liste_d_uuid:
        if uuid_recu in uuids_deja_vus:
            raise serializers.ValidationError(_("Un élément est envoyé deux fois."))
        uuids_deja_vus.add(uuid_recu)

    nombre_trouves_en_base = modele.objects.filter(uuid__in=liste_d_uuid).count()
    if nombre_trouves_en_base != len(liste_d_uuid):
        raise serializers.ValidationError(_("Un élément est introuvable."))
    return liste_d_uuid


class OrdreDesProduitsSerializer(serializers.Serializer):
    """
    Valide le nouvel ordre des tuiles envoyé par le mode édition.
    / Validates the new tile order sent by edit mode.

    LOCALISATION : laboutik/serializers.py

    Utilise par ModeEditionViewSet.ordre_des_articles() (POST).
    produits : les uuid des produits, dans le nouvel ordre. Une tuile billet
    (identifiant "<event>__<tarif>") n'est pas un uuid : elle est refusée.
    Pas de point de vente : l'ordre est global au lieu.
    / produits: product uuids in the new order. Order is venue-wide.
    """

    produits = serializers.ListField(
        child=serializers.UUIDField(),
        min_length=1,
        error_messages={"empty": _("Aucun article à ranger.")},
    )

    def validate_produits(self, value):
        from BaseBillet.models import Product

        _verifier_une_liste_d_uuid_sans_doublon_et_existante(Product, value)

        # Seuls les articles de vente se rangent depuis la caisse : l'ordre d'une
        # adhésion ou d'un billet range aussi les pages du site.
        # / Only sale articles are ordered from the POS.
        nombre_d_articles_modifiables = (
            Product.objects.filter(uuid__in=value)
            .filter(filtre_des_articles_modifiables_depuis_la_caisse())
            .count()
        )
        if nombre_d_articles_modifiables != len(value):
            raise serializers.ValidationError(
                _("Seuls les articles de vente se rangent depuis la caisse.")
            )
        return value


class OrdreDesCategoriesSerializer(serializers.Serializer):
    """
    Valide le nouvel ordre des catégories du menu envoyé par le mode édition.
    / Validates the new menu category order sent by edit mode.

    LOCALISATION : laboutik/serializers.py

    Utilise par ModeEditionViewSet.ordre_des_categories() (POST).
    categories : les uuid des catégories, dans le nouvel ordre.
    / categories: category uuids in the new order.
    """

    categories = serializers.ListField(
        child=serializers.UUIDField(),
        min_length=1,
        error_messages={"empty": _("Aucune catégorie à ranger.")},
    )

    def validate_categories(self, value):
        from BaseBillet.models import CategorieProduct

        return _verifier_une_liste_d_uuid_sans_doublon_et_existante(
            CategorieProduct, value
        )


# --------------------------------------------------------------------------- #
#  Mode édition : couleur, icône et TVA d'une catégorie (crayon du menu)       #
#  Edit mode: category color, icon and VAT (menu pencil)                       #
# --------------------------------------------------------------------------- #


class CategorieModifierSerializer(serializers.Serializer):
    """
    Valide la modification d'une catégorie depuis le crayon du menu de gauche.
    / Validates a category edit from the left menu pencil.

    LOCALISATION : laboutik/serializers.py

    Utilisé par CategoriePanelViewSet.modifier() (POST).
    La catégorie modifiée est passée dans le contexte : context={"categorie": ...}.
    Le nom ne se modifie pas ici (administration).
    - couleur_fond : vide, une couleur de la palette pastel, ou la couleur
      actuelle de la catégorie, même hors palette. Sans cette exception, une
      couleur choisie dans l'admin hors palette serait refusée, ou effacée.
    - icon : vide ou un nom de ICON_POS.
    - tva_uuid : vide (aucune TVA par défaut) ou un taux Tva du lieu. Résultat
      dans validated_data["tva"] (la Tva ou None).
    - appliquer_la_tva_aux_articles : case cochée = tous les articles de la
      catégorie prennent ce taux. Exige un taux. (Une case décochée n'est pas
      envoyée par le navigateur : DRF la lit comme False.)
    / color: empty, palette, or the current one; icon: ICON_POS or empty;
      VAT: empty or a venue rate; "apply to articles" requires a rate.
    """

    couleur_fond = serializers.CharField(allow_blank=True, required=False, default="")
    icon = serializers.CharField(
        allow_blank=True, required=False, default="", max_length=50
    )
    # Vide = aucune TVA : DRF le transforme en None (allow_null, donnée de formulaire).
    # / Empty = no VAT: DRF turns it into None.
    tva_uuid = serializers.UUIDField(allow_null=True, required=False, default=None)
    appliquer_la_tva_aux_articles = serializers.BooleanField(
        required=False, default=False
    )

    def validate(self, attrs):
        from BaseBillet.models import Tva

        uuid_de_la_tva = attrs.get("tva_uuid")
        if uuid_de_la_tva is None:
            attrs["tva"] = None
        else:
            taux_choisi = Tva.objects.filter(uuid=uuid_de_la_tva).first()
            if taux_choisi is None:
                raise serializers.ValidationError(_("Taux de TVA inconnu."))
            attrs["tva"] = taux_choisi

        if attrs.get("appliquer_la_tva_aux_articles") and attrs["tva"] is None:
            raise serializers.ValidationError(
                _("Choisissez un taux de TVA à appliquer aux articles.")
            )
        return attrs

    def validate_couleur_fond(self, value):
        from Administration.admin.products import codes_de_la_palette_pastel_caisse

        categorie_modifiee = self.context["categorie"]
        couleur = value.strip().lower()
        if not couleur:
            return ""
        if couleur in codes_de_la_palette_pastel_caisse():
            return couleur

        # La couleur actuelle, même hors palette, est gardée telle quelle.
        # / The current color, even outside the palette, is kept as is.
        couleur_actuelle = categorie_modifiee.couleur_fond or ""
        if couleur == couleur_actuelle.lower():
            return couleur_actuelle
        raise serializers.ValidationError(_("Couleur inconnue."))

    def validate_icon(self, value):
        return _valider_un_nom_d_icone(value)


# --------------------------------------------------------------------------- #
#  Mode édition : ajouter un article au point de vente (vue « Tous »)          #
#  Edit mode: add an article to the point of sale ("All" view)                 #
# --------------------------------------------------------------------------- #


def articles_ajoutables_au_point_de_vente(point_de_vente):
    """
    Les articles du lieu qu'on peut ajouter à ce point de vente : pas archivés,
    articles de vente (filtre_des_articles_modifiables_depuis_la_caisse : jamais
    une adhésion, un billet, une recharge ni un produit technique), et pas déjà
    dans ce point de vente. L'ajout ne change JAMAIS la catégorie de l'article.
    / Venue articles that can be added to this POS. Adding never changes the category.

    LOCALISATION : laboutik/serializers.py

    Sert à l'affichage (ModeEditionViewSet.ajout_article_formulaire) ET à la
    validation (AjoutArticleAuPointDeVenteSerializer) : un POST forgé ne peut pas
    ajouter une recharge ni un produit technique.
    / Used for display AND validation.
    """
    from BaseBillet.models import Product

    return (
        Product.objects.filter(archive=False)
        .filter(filtre_des_articles_modifiables_depuis_la_caisse())
        .exclude(uuid__in=point_de_vente.products.values("uuid"))
        .select_related("categorie_pos", "tva")
    )


class AjoutArticleAuPointDeVenteSerializer(serializers.Serializer):
    """
    Valide l'article à ajouter au point de vente (écran « Ajouter un article »).
    / Validates the article to add to the point of sale.

    LOCALISATION : laboutik/serializers.py

    Utilise par ModeEditionViewSet.ajout_article() (POST).
    Le point de vente est passé dans le contexte : context={"point_de_vente": ...}.
    Il est validé par la vue (points de vente du responsable).
    Résultat : validated_data["produit"], le Product trouvé.
    / Result: validated_data["produit"], the Product found.
    """

    produit_uuid = serializers.UUIDField(
        error_messages={
            "required": _("Choisissez un article."),
            "invalid": _("Cet article ne peut pas être ajouté ici."),
        },
    )

    def validate(self, attrs):
        point_de_vente = self.context["point_de_vente"]
        produit = (
            articles_ajoutables_au_point_de_vente(point_de_vente)
            .filter(uuid=attrs["produit_uuid"])
            .first()
        )
        if produit is None:
            raise serializers.ValidationError(
                _("Cet article ne peut pas être ajouté ici.")
            )
        attrs["produit"] = produit
        return attrs


class NouvelArticleSerializer(PanneauArticleTarifSerializer):
    """
    Valide un article créé depuis la caisse (formulaire « Nouvel article »).
    / Validates an article created from the POS ("New article" form).

    LOCALISATION : laboutik/serializers.py

    Utilise par ModeEditionViewSet.nouvel_article() (POST).
    - name : obligatoire, pas déjà pris par un article non archivé.
    - prix : obligatoire, en euros. Champ et règles hérités de
      PanneauArticleTarifSerializer (virgule acceptée, 0 à 9999,99).
    - prix_achat : facultatif, saisi en euros avec les mêmes règles. Résultat en
      CENTIMES, comme Product.prix_achat ; vide = 0 = inconnu.
    - categorie_uuid : obligatoire. Le compte comptable d'une vente est celui de la
      catégorie (compte_pour_produit) : sans elle, l'export comptable est en erreur.
      Résultat : validated_data["categorie"].
    - couleur_fond_pos, icon_pos : vides (= ceux de la catégorie), ou un choix de la
      palette pastel et des icônes de l'admin.
    / Purchase price: typed in euros, returned in cents. Category is required: it
    carries the sale's accounting account.
    """

    name = serializers.CharField(
        max_length=200,
        error_messages={
            "required": _("Donnez un nom à l'article."),
            "blank": _("Donnez un nom à l'article."),
        },
    )
    prix_achat = serializers.CharField(
        allow_blank=True, required=False, default="", max_length=12
    )
    categorie_uuid = serializers.UUIDField(
        error_messages={
            "required": _("Choisissez une catégorie."),
            "invalid": _("Choisissez une catégorie."),
        }
    )
    couleur_fond_pos = serializers.CharField(
        allow_blank=True, required=False, default=""
    )
    icon_pos = serializers.CharField(
        allow_blank=True, required=False, default="", max_length=50
    )

    def validate_name(self, value):
        from BaseBillet.models import Product

        # Même périmètre que la contrainte unique_product_non_archive_par_categorie_et_nom :
        # un article archivé libère son nom.
        # / Same scope as the database constraint: an archived article frees its name.
        nom_deja_pris = Product.objects.filter(
            name__iexact=value,
            categorie_article=Product.NONE,
            archive=False,
        ).exists()
        if nom_deja_pris:
            raise serializers.ValidationError(
                _("Un article porte déjà ce nom. Choisissez un autre nom.")
            )
        return value

    def validate_prix_achat(self, value):
        if not value:
            return 0
        try:
            prix_achat_en_euros = self.validate_prix(value)
        except serializers.ValidationError as erreur:
            # Le formulaire a deux montants : le message dit lequel est faux.
            # / The form has two amounts: the message says which one is wrong.
            raise serializers.ValidationError(
                _("Prix d'achat : %(erreur)s") % {"erreur": erreur.detail[0]}
            )
        return int(prix_achat_en_euros * 100)

    def validate_couleur_fond_pos(self, value):
        from Administration.admin.products import codes_de_la_palette_pastel_caisse

        couleur = value.lower()
        if couleur and couleur not in codes_de_la_palette_pastel_caisse():
            raise serializers.ValidationError(_("Couleur inconnue."))
        return couleur

    def validate_icon_pos(self, value):
        return _valider_un_nom_d_icone(value)

    def validate(self, attrs):
        categorie_trouvee = (
            categories_proposees_dans_le_panneau()
            .filter(uuid=attrs["categorie_uuid"])
            .first()
        )
        if categorie_trouvee is None:
            raise serializers.ValidationError(
                {"categorie_uuid": _("Catégorie introuvable.")}
            )
        attrs["categorie"] = categorie_trouvee
        return attrs


class OffrirLeResteSerializer(serializers.Serializer):
    """
    Valide le POST de « Offrir le reste » d'une addition partagée.
    / Validates the POST of "Offer the rest" of a shared bill.

    LOCALISATION : laboutik/serializers.py

    Utilisé par PartageViewSet.offrir_le_reste() (laboutik/views.py), envoyé par le
    formulaire #partage-offrir-le-reste-form (partial/hx_partage_addition.html).
    L'addition (champs id_table ou uuid_addition) et le point de vente (uuid_pv) sont
    lus par la vue, comme pour une part (PartageViewSet._lire_l_addition).
    Le reste annoncé ne sert qu'à vérifier que l'écran du caissier est à jour : le
    serveur relit le reste sous verrou, et c'est lui qui est offert.
    La clé d'idempotence est obligatoire : elle devient l'uuid du règlement FREE, ce
    qui empêche d'offrir deux fois sur un double appui.
    / The announced remainder only checks the screen is up to date; the idempotency
    key is required (it becomes the FREE payment's uuid).
    """

    reste_annonce_centimes = serializers.IntegerField(
        error_messages={
            "required": _("Rechargez l'écran de partage."),
            "invalid": _("Rechargez l'écran de partage."),
        },
    )
    cle_idempotence_paiement = serializers.UUIDField(
        error_messages={
            "required": _("Rechargez l'écran de partage."),
            "invalid": _("Rechargez l'écran de partage."),
        },
    )


# --------------------------------------------------------------------------- #
#  Reprise de solde des anciennes cartes (borne Pi)                            #
#  Old cards balance takeover (Pi kiosk)                                       #
# --------------------------------------------------------------------------- #


class AncienneCarteSerializer(serializers.Serializer):
    """
    L'identifiant d'une ancienne carte, lu par le lecteur 125 kHz de la borne.
    / An old card's id, read by the kiosk's 125 kHz reader.

    LOCALISATION : laboutik/serializers.py
    UTILISÉ PAR : laboutik/views_reprise_de_solde.py

    Le lecteur envoie 10 caractères hexadécimaux (puce EM4100, 40 bits), ex.
    « 0119107C37 ». La valeur est rendue normalisée : majuscules, sans espaces.
    / The reader sends 10 hex characters; returned uppercase without spaces.
    """

    ancien_uid = serializers.CharField(
        required=True,
        allow_blank=False,
        error_messages={
            "required": _("L'identifiant de l'ancienne carte manque."),
            "blank": _("L'identifiant de l'ancienne carte manque."),
        },
    )

    def validate_ancien_uid(self, value):
        ancien_uid_normalise = normaliser_l_ancien_uid(value)
        caracteres_hexadecimaux = "0123456789ABCDEF"
        est_de_la_bonne_longueur = len(ancien_uid_normalise) == 10
        n_a_que_de_l_hexadecimal = True
        for caractere in ancien_uid_normalise:
            if caractere not in caracteres_hexadecimaux:
                n_a_que_de_l_hexadecimal = False
        if not est_de_la_bonne_longueur or not n_a_que_de_l_hexadecimal:
            raise serializers.ValidationError(
                _("Identifiant d'ancienne carte invalide : 10 caractères hexadécimaux attendus.")
            )
        return ancien_uid_normalise


class RepriseDeSoldeSerializer(AncienneCarteSerializer):
    """
    Une demande de reprise : l'ancienne carte et la carte TiBillet (UID lu par le
    RC522, ex. « 4B14E7EA »). Hérite du champ `ancien_uid` et de sa validation
    (`AncienneCarteSerializer`).
    / Inherits the `ancien_uid` field and its validation.
    / A takeover request: the old card and the TiBillet card UID.
    """

    tag_id = serializers.CharField(
        required=True,
        allow_blank=False,
        max_length=8,
        error_messages={
            "required": _("L'identifiant de la carte TiBillet manque."),
            "blank": _("L'identifiant de la carte TiBillet manque."),
        },
    )

    def validate_tag_id(self, value):
        """
        L'UID de la carte TiBillet, sans espaces et en majuscules (forme de
        `CarteCashless.tag_id`).
        / The TiBillet card UID, stripped and uppercase.
        """
        return value.strip().upper()
