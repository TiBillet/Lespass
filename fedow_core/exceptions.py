"""
fedow_core/exceptions.py — Exceptions metier du moteur de portefeuille.
fedow_core/exceptions.py — Business exceptions for the wallet engine.
"""

from django.utils.translation import gettext_lazy as _


class SoldeInsuffisant(Exception):
    """
    Levee quand un debit depasse le solde disponible sur un Token.
    Raised when a debit exceeds the available balance on a Token.

    Exemple / Example:
        Token.value = 500  (5,00 EUR)
        debiter(montant_en_centimes=800)  → SoldeInsuffisant
    """

    def __init__(self, solde_actuel_en_centimes, montant_demande_en_centimes, asset_name=""):
        self.solde_actuel_en_centimes = solde_actuel_en_centimes
        self.montant_demande_en_centimes = montant_demande_en_centimes
        self.asset_name = asset_name

        # Le message utilise _() car il peut remonter jusqu'a l'utilisateur
        # (reponse d'erreur dans une vue, toast, etc.).
        # The message uses _() because it can reach the end user
        # (error response in a view, toast, etc.).
        message = _(
            "Solde insuffisant pour '%(asset_name)s' : "
            "solde=%(solde)s centimes, "
            "demande=%(demande)s centimes."
        ) % {
            'asset_name': asset_name,
            'solde': solde_actuel_en_centimes,
            'demande': montant_demande_en_centimes,
        }
        super().__init__(message)


class NoEligibleTokens(Exception):
    """
    Levee quand une carte n'a aucun token eligible au remboursement.
    Raised when a card has no eligible tokens for refund.

    Tokens eligibles = TLF dont asset.tenant_origin == tenant courant + FED.
    Cas typiques : carte vierge, solde 0, ou tokens uniquement en categories
    non remboursables (TNF, TIM, FID).

    Le message porte le numero imprime, jamais le tag NFC : il peut finir dans les
    logs ou dans Sentry, et le tag est secret.
    / The message carries the printed number, never the secret NFC tag.
    """

    def __init__(self, numero_imprime_de_la_carte: str = ""):
        self.numero_imprime_de_la_carte = numero_imprime_de_la_carte
        message = _(
            "Aucun solde remboursable sur la carte {numero}."
        ).format(numero=numero_imprime_de_la_carte)
        super().__init__(message)


class MontantSuperieurDette(Exception):
    """
    Levee quand un superuser tente d'enregistrer un virement bancaire d'un montant
    superieur a la dette actuelle du pot central envers le tenant pour cet asset.

    Raised when a superuser attempts to record a bank transfer larger than
    the central pot's current debt to the tenant for this asset.

    Securite hard : on n'accepte jamais qu'un BANK_TRANSFER cree une dette negative
    (qui voudrait dire "le tenant doit au pot central", hors scope V2).
    / Hard security: we never accept a BANK_TRANSFER that creates negative debt
    (which would mean "tenant owes the central pot", out of V2 scope).
    """

    def __init__(self, montant_demande_en_centimes: int, dette_actuelle_en_centimes: int):
        self.montant_demande_en_centimes = montant_demande_en_centimes
        self.dette_actuelle_en_centimes = dette_actuelle_en_centimes
        message = _(
            "Montant demande %(montant)s centimes superieur a la dette actuelle "
            "%(dette)s centimes."
        ) % {
            "montant": montant_demande_en_centimes,
            "dette": dette_actuelle_en_centimes,
        }
        super().__init__(message)


class AssetFedLocalInterdit(Exception):
    """
    Levee quand on tente de creer un Asset local de categorie FED.
    / Raised when trying to create a local Asset of category FED.

    LOCALISATION : fedow_core/exceptions.py
    Levee par : Asset.save() (fedow_core/models.py)

    La monnaie federee du reseau (FED) est servie par le Fedow distant, jamais
    par le moteur local. Un Asset FED local serait pris pour la vraie monnaie
    federee par plusieurs codes qui filtrent sur la categorie : la cascade de
    paiement du point de vente le debiterait, et le remboursement en especes
    de la caisse le rendrait en billets. Tant que la migration n'est pas faite,
    il ne doit en exister aucun.

    / The network's federated currency (FED) is served by the remote Fedow, never
    by the local engine. A local FED Asset would be mistaken for the real thing
    by every piece of code filtering on the category.

    Pour lever la garde (apres migration, ou dans un test qui couvre
    explicitement le code d'apres-migration) : reglage
    settings.FEDOW_AUTORISER_ASSET_FED_LOCAL = True.
    """

    def __init__(self, message=None):
        super().__init__(message or _(
            "Creation d'un asset FED local interdite : la monnaie federee du "
            "reseau est geree par le Fedow distant."
        ))


class CarteIntrouvable(Exception):
    """
    Carte non trouvee ou pas liee au user demande.
    / Card not found or not linked to the requested user.

    LOCALISATION : fedow_core/exceptions.py
    Levee par : CarteService.declarer_perdue()
    """

    def __init__(self, message=None):
        super().__init__(message or _("Carte introuvable ou non liee a votre compte."))


class CarteDejaLiee(Exception):
    """
    Carte deja liee a un autre compte utilisateur.
    / Card already linked to another user account.

    LOCALISATION : fedow_core/exceptions.py
    Levee par : CarteService.lier_a_user() quand carte.user != user
    """

    def __init__(self, message=None):
        super().__init__(message or _("Cette carte est deja liee a un autre compte."))


class UserADejaCarte(Exception):
    """
    L'utilisateur a deja une autre carte liee a son compte.
    Protection anti-vol : empeche de lier plusieurs cartes avec un meme email.
    / User already has another card linked. Anti-theft protection.

    LOCALISATION : fedow_core/exceptions.py
    Levee par : CarteService.lier_a_user() quand user.cartecashless_set non vide
    """

    def __init__(self, message=None):
        super().__init__(message or _(
            "Vous avez deja une carte TiBillet liee a votre compte. "
            "Declarez-la perdue avant d'en associer une nouvelle."
        ))


class WalletUserAbsent(Exception):
    """
    Le user n'a pas de wallet, et le moteur refuse d'en fabriquer un.
    / The user has no wallet, and the engine refuses to make one up.

    LOCALISATION : fedow_core/exceptions.py
    Levee par : WalletService.fusionner_wallet_ephemere() quand user.wallet is None

    POURQUOI CETTE GARDE : un Wallet fabrique ici aurait un uuid ALEATOIRE, donc inconnu de
    Fedow. Or Fedow authentifie chaque requete signee via l'en-tete `Wallet: <uuid>` : cet
    usager ne pourrait plus rien signer, son FED deviendrait invisible au point de vente, et
    la prochaine declaration echouerait sur « Wallet and member mismatch », a vie.
    Le wallet d'un USER se cree TOUJOURS chez Fedow d'abord
    (`fedow_connect.services.declarer_wallet_user_a_fedow`). Les wallets locaux a uuid
    aleatoire sont reserves aux ephemeres de carte et au wallet du lieu.
    Ce moteur reste hermetique au reseau : c'est a l'appelant de resoudre le wallet.
    / A wallet made up here would carry a RANDOM uuid, unknown to Fedow, which authenticates
      every signed request through the `Wallet: <uuid>` header. A USER's wallet is ALWAYS
      created on Fedow first. This engine stays network-free: resolving the wallet is the
      caller's job.
    """

    def __init__(self, message=None):
        super().__init__(message or _(
            "Ce membre n'a pas encore de portefeuille declare. "
            "Il doit etre declare aupres du reseau avant toute fusion."
        ))
