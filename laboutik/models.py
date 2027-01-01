"""
Modeles POS (Point de Vente / Cash register) pour l'app laboutik.
Points de vente, cartes maitresses, tables de restaurant, cloture.
/ POS models for the laboutik app. Points of sale, primary cards, restaurant tables, orders, closure.

LOCALISATION : laboutik/models.py
"""
import uuid as uuid_module

from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from solo.models import SingletonModel

from AuthBillet.models import TibilletUser
from BaseBillet.models import CategorieProduct, Price, Product, Vente
from QrcodeCashless.models import CarteCashless
from root_billet.utils import fernet_encrypt, fernet_decrypt


# --- Configuration globale de l'interface caisse ---
# / Global configuration for the POS interface

class LaboutikConfiguration(SingletonModel):
    """
    Configuration globale de l'application caisse LaBoutik.
    Il n'existe qu'une seule instance par tenant (SingletonModel).
    / Global configuration for the LaBoutik POS application.
    Only one instance exists per tenant (SingletonModel).

    LOCALISATION : laboutik/models.py
    """

    # Taille de police pour les noms d'articles sur l'interface POS
    # / Font size for article names on the POS interface
    TAILLE_POLICE_CHOICES = [
        (18, _("18")),
        (20, _("20")),
        (22, _("22")),
        (24, _("24")),
        (26, _("26")),
        (28, _("28")),
    ]
    taille_police_articles = models.SmallIntegerField(
        choices=TAILLE_POLICE_CHOICES,
        default=18,
        verbose_name=_("Article font size"),
        help_text=_(
            "Taille de la police des noms d'articles sur l'interface caisse. "
            "/ Font size for article names on the POS interface."
        ),
    )

    # Identifiants Sunmi Cloud (chiffres avec Fernet)
    # Le champ stocke la valeur chiffree. Utiliser les methodes get/set pour lire/ecrire.
    # / Sunmi Cloud credentials (Fernet-encrypted)
    # The field stores the encrypted value. Use get/set methods to read/write.
    sunmi_app_id = models.CharField(
        max_length=200, blank=True, null=True,
        verbose_name=_("Sunmi App ID (encrypted)"),
        help_text=_(
            "Identifiant de l'application Sunmi Cloud (stocke chiffre). "
            "/ Sunmi Cloud application ID (stored encrypted)."
        ),
    )
    sunmi_app_key = models.CharField(
        max_length=200, blank=True, null=True,
        verbose_name=_("Sunmi App Key (encrypted)"),
        help_text=_(
            "Cle de l'application Sunmi Cloud (stockee chiffree). "
            "/ Sunmi Cloud application key (stored encrypted)."
        ),
    )

    # --- Cle HMAC pour le chainage d'integrite (conformite LNE exigence 8) ---
    # La cle est chiffree avec Fernet. L'utilisateur final n'y a jamais acces.
    # / HMAC key for integrity chaining (LNE compliance req. 8)
    # Key is Fernet-encrypted. End user never has access.
    hmac_key = models.CharField(
        max_length=200, blank=True, null=True,
        verbose_name=_("HMAC key (encrypted)"),
        help_text=_(
            "Cle HMAC pour le chainage d'integrite des donnees d'encaissement. "
            "Generee automatiquement, stockee chiffree Fernet. "
            "/ HMAC key for POS data integrity chaining. "
            "Auto-generated, Fernet-encrypted."
        ),
    )

    # --- Configuration rapports comptables ---
    # / Accounting reports configuration
    fond_de_caisse = models.IntegerField(
        default=0,
        verbose_name=_("Cash float (cents)"),
        help_text=_(
            "Montant initial du tiroir-caisse en centimes. "
            "/ Initial cash drawer amount in cents."
        ),
    )
    rapport_emails = models.JSONField(
        default=list, blank=True,
        verbose_name=_("Report email recipients"),
        help_text=_(
            "Liste d'adresses email pour l'envoi automatique des rapports. "
            "/ List of email addresses for automatic report sending."
        ),
    )
    PERIODICITE_CHOICES = [
        ('daily', _('Daily')),
        ('weekly', _('Weekly')),
        ('monthly', _('Monthly')),
        ('yearly', _('Yearly')),
    ]
    rapport_periodicite = models.CharField(
        max_length=10, choices=PERIODICITE_CHOICES, default='daily',
        verbose_name=_("Report frequency"),
        help_text=_(
            "Frequence d'envoi automatique des rapports comptables. "
            "/ Automatic accounting report sending frequency."
        ),
    )
    pied_ticket = models.TextField(
        blank=True, default='',
        verbose_name=_("Receipt footer text"),
        help_text=_(
            "Texte libre imprime en bas de chaque ticket de vente. "
            "/ Custom text printed at the bottom of every receipt."
        ),
    )

    # --- Total perpetuel (conformite LNE exigence 7) ---
    # Cumul depuis la mise en service. JAMAIS remis a 0.
    # / Cumulative total since first use. NEVER reset to 0.
    total_perpetuel = models.IntegerField(
        default=0,
        verbose_name=_("Perpetual total (cents)"),
        help_text=_(
            "Total cumule de toutes les clotures depuis la mise en service. "
            "Ne doit jamais etre remis a zero. "
            "/ Cumulative total of all closures since first use. "
            "Must never be reset to zero."
        ),
    )

    # --- Ancien compteur de tickets de vente ---
    # Plus incremente : le ticket porte le numero de la vente (chantier 05, fiche G).
    # Champ retire en fiche H. Son `help_text` dit encore l'inverse : il n'est pas
    # change ici (le changer creerait une migration).
    # / Former receipt counter, no longer incremented (the ticket carries the sale
    # number); removed in sheet H. Its help_text is left unchanged (no migration).
    compteur_tickets = models.PositiveIntegerField(
        default=0,
        verbose_name=_("Receipt counter"),
        help_text=_(
            "Compteur sequentiel de tickets de vente. "
            "Incremente automatiquement a chaque impression. "
            "/ Sequential receipt counter. "
            "Auto-incremented on each print."
        ),
    )

    # --- Mode ecole / formation (conformite LNE exigence 5) — DESACTIVE ---
    # / Training mode (LNE compliance req. 5) — DISABLED
    #
    # Le mecanisme est hors service : il marquait les ventes d'une origine
    # distincte qui n'existe pas dans `SaleOrigin`, si bien qu'activer le mode
    # levait une `AttributeError` et bloquait tout encaissement au point de
    # vente. Le champ reste ici, a False, pour ne pas perdre la donnee ni
    # imposer une migration ; il n'est plus propose dans l'admin.
    #
    # Le bandeau POS (`cotton/header.html`) et la mention « SIMULATION » sur le
    # ticket (`printing/formatters.py`) lisent toujours ce champ : ils sont
    # inertes tant qu'il vaut False. Les laisser en place evite d'avoir a les
    # reecrire quand le chantier de remise en conformite reprendra.
    #
    # / The mechanism is out of service: it tagged sales with an origin missing
    # from SaleOrigin, so enabling it raised an AttributeError and blocked every
    # sale. The field stays here, at False, and is no longer offered in the
    # admin. The POS banner and the "SIMULATION" receipt label still read it and
    # are inert while it is False.
    #
    # Voir CHANGELOG/2026-07-22-mode-ecole-desactive.md
    mode_ecole = models.BooleanField(
        default=False,
        verbose_name=_("Training mode"),
        help_text=_(
            "DESACTIVE — chantier de conformite LNE en cours. Ce reglage n'a "
            "aucun effet et n'est plus modifiable depuis l'administration. "
            "/ DISABLED — LNE compliance work in progress. This setting has no "
            "effect and is no longer editable from the administration."
        ),
    )

    # Ouverture de la caisse sans carte NFC : un bouton sur l'écran d'ouverture
    # permet de choisir son nom dans la liste des responsables de caisse.
    # Décoché : seule la carte NFC d'un responsable ouvre la caisse. Le serveur
    # refuse aussi l'ouverture par la liste (laboutik/views.py, ouvrir_par_responsable).
    # / Open the register without an NFC card: pick a name in the managers list.
    ouverture_sans_carte = models.BooleanField(
        default=True,
        verbose_name=_("Ouvrir la caisse sans carte"),
        help_text=_(
            "Affiche un bouton pour choisir le responsable dans une liste, à l'ouverture "
            "de la caisse. Décoché : seule la carte NFC d'un responsable ouvre la caisse."
        ),
    )

    # Afficher les adhésions au retour d'un paiement
    show_membership_after_payment = models.BooleanField(default=False,verbose_name=_("Afficher les adhésions au retour d'un paiement"), help_text=_("Après un paiement via la caisse (en cashless), affiche les adhésions lié à la carte."))

    def get_sunmi_app_id(self):
        """Dechiffre et retourne le Sunmi App ID, ou None si vide.
        / Decrypts and returns the Sunmi App ID, or None if empty."""
        if not self.sunmi_app_id:
            return None
        return fernet_decrypt(self.sunmi_app_id)

    def set_sunmi_app_id(self, value):
        """Chiffre et stocke le Sunmi App ID.
        / Encrypts and stores the Sunmi App ID."""
        if not value:
            self.sunmi_app_id = None
        else:
            self.sunmi_app_id = fernet_encrypt(value)

    def get_sunmi_app_key(self):
        """Dechiffre et retourne la Sunmi App Key, ou None si vide.
        / Decrypts and returns the Sunmi App Key, or None if empty."""
        if not self.sunmi_app_key:
            return None
        return fernet_decrypt(self.sunmi_app_key)

    def set_sunmi_app_key(self, value):
        """Chiffre et stocke la Sunmi App Key.
        / Encrypts and stores the Sunmi App Key."""
        if not value:
            self.sunmi_app_key = None
        else:
            self.sunmi_app_key = fernet_encrypt(value)

    def get_hmac_key(self):
        """
        La cle HMAC du lieu, dechiffree, RELUE EN BASE ; None si la ligne ou la cle
        manque.
        / The venue HMAC key, decrypted, READ FROM THE DATABASE; None if missing.

        INDISPENSABLE : on ne lit jamais `self.hmac_key`. L'objet vient souvent du cache
        de django-solo (`get_solo()`, memcached, 5 minutes). Le cache peut garder un
        objet que la base n'a pas : un objet cree dans une transaction annulee ensuite,
        ou une autre cle. Une empreinte calculee avec une cle que la base n'a pas ne se
        verifie plus (tests/PIEGES.md 9.86).
        / Never read `self.hmac_key`: the object often comes from the cache, which can
        hold an object the database does not have.
        """
        cle_chiffree_en_base = (
            LaboutikConfiguration.objects.filter(pk=self.singleton_instance_id)
            .values_list("hmac_key", flat=True)
            .first()
        )
        if not cle_chiffree_en_base:
            return None
        return fernet_decrypt(cle_chiffree_en_base)

    def set_hmac_key(self, value):
        """Chiffre et stocke la cle HMAC.
        / Encrypts and stores the HMAC key."""
        if not value:
            self.hmac_key = None
        else:
            from root_billet.utils import fernet_encrypt
            self.hmac_key = fernet_encrypt(value)

    def get_or_create_hmac_key(self):
        """
        La cle HMAC du lieu, relue en base (`get_hmac_key`). Si la ligne du singleton
        ou sa cle manque en base, les ecrit, puis vide le cache du singleton.
        Cle de 256 bits (32 octets) en hexadecimal, chiffree Fernet en base.
        / The venue HMAC key, read from the database. A missing row or key is written,
        then the singleton cache is cleared. 256-bit hex key, Fernet-encrypted.

        L'ECRITURE se fait sous verrou (`select_for_update`), sur la ligne relue en
        base : deux ventes simultanees ecrivent une seule cle. Jamais de
        `save(update_fields=...)` sur `self` : l'objet peut venir du cache sans ligne
        en base (`DatabaseError` « did not affect any rows »).
        La migration `laboutik/migrations/0002_preparer_chaque_lieu` cree
        deja la ligne et la cle dans chaque lieu : cette ecriture est un filet.
        / Written under lock on the row read from the database, never by
        save(update_fields) on self. The 0002 migration already creates them: safety net.
        """
        cle_existante = self.get_hmac_key()
        if cle_existante:
            return cle_existante

        import secrets
        from django.db import transaction

        with transaction.atomic():
            configuration_verrouillee, _ligne_creee = (
                LaboutikConfiguration.objects.select_for_update().get_or_create(
                    pk=self.singleton_instance_id
                )
            )
            # Une autre vente a pu ecrire la cle pendant qu'on attendait le verrou.
            # / Another sale may have written the key while we waited for the lock.
            if configuration_verrouillee.hmac_key:
                cle_du_lieu = fernet_decrypt(configuration_verrouillee.hmac_key)
            else:
                cle_du_lieu = secrets.token_hex(32)
                LaboutikConfiguration.objects.filter(
                    pk=self.singleton_instance_id
                ).update(hmac_key=fernet_encrypt(cle_du_lieu))

        # Le cache peut garder un objet sans cle : le prochain `get_solo()` relit la base.
        # / The cache may hold a keyless object: the next get_solo() reads the database.
        LaboutikConfiguration.clear_cache()
        return cle_du_lieu

    def __str__(self):
        return "LaBoutik Configuration"

    class Meta:
        verbose_name = _("LaBoutik Configuration")


# --- Imprimante ---
# / Printer

class Printer(models.Model):
    """
    Imprimante thermique pour tickets de vente ou commandes cuisine.
    Quatre types : Sunmi Cloud (SC, via HTTPS), Sunmi Inner (SI, via WebSocket), et
    deux imprimantes du reseau local, Sunmi (LN) et ESC/POS (EP). Les tickets du reseau
    local passent par la tablette qui a fait la vente (laboutik/printing/reseau_local.py).
    / Thermal printer for sale tickets or kitchen order tickets.
    Four types: Sunmi Cloud, Sunmi Inner, and two local network printers (Sunmi LN,
    ESC/POS EP), reached through the tablet that made the sale.

    LOCALISATION : laboutik/models.py
    """
    uuid = models.UUIDField(
        primary_key=True, default=uuid_module.uuid4, editable=False, unique=True, db_index=True,
    )
    name = models.CharField(
        max_length=100,
        verbose_name=_("Name"),
        help_text=_("Printer name (e.g. Kitchen, Bar, Main)."),
    )

    # Type d'imprimante
    # SC = Sunmi Cloud (HTTPS HMAC, imprimante distante via le cloud Sunmi)
    # SI = Sunmi Inner (WebSocket, imprimante integree dans la tablette Sunmi)
    # LN = Sunmi en reseau local (protocole HTTP de Sunmi, envoye par la tablette)
    # EP = ESC/POS en reseau local (Epson et compatibles, port 9100, par la tablette)
    # MK = Mock (affichage ASCII dans la console Celery, pour le dev/test)
    # / Printer type
    # SC = Sunmi Cloud (HTTPS HMAC, remote printer via Sunmi cloud)
    # SI = Sunmi Inner (WebSocket, built-in printer on Sunmi tablet)
    # LN = Sunmi on the local network (Sunmi HTTP protocol, sent by the tablet)
    # EP = ESC/POS on the local network (Epson and compatible, port 9100, by the tablet)
    # MK = Mock (ASCII pretty-print in Celery console, for dev/test)
    SUNMI_CLOUD = 'SC'
    SUNMI_INNER = 'SI'
    SUNMI_LAN = 'LN'
    ESCPOS_RESEAU = 'EP'
    MOCK = 'MK'
    TYPES_DU_RESEAU_LOCAL = (SUNMI_LAN, ESCPOS_RESEAU)
    PRINTER_TYPE_CHOICES = [
        (SUNMI_CLOUD, _('Sunmi Cloud')),
        (SUNMI_INNER, _('Sunmi Inner')),
        (SUNMI_LAN, _("Réseau local : Sunmi")),
        (ESCPOS_RESEAU, _("Réseau local : ESC/POS (Epson et compatibles)")),
        (MOCK, _('Mock (console)')),
    ]
    printer_type = models.CharField(
        max_length=2, choices=PRINTER_TYPE_CHOICES, default=SUNMI_CLOUD,
        verbose_name=_("Printer type"),
        help_text=_(
            "Sunmi Cloud : imprimante reliée à internet. "
            "Sunmi Inner : imprimante intégrée à la tablette. "
            "Réseau local : la tablette qui fait la vente envoie le ticket à l'adresse IP. "
            "Elle doit être sur le même réseau que l'imprimante."
        ),
    )

    # Largeur du papier, en points imprimables par ligne. Un rouleau de 57 ou 58 mm a 384
    # points, un rouleau de 80 mm en a 576. C'est le seul reglage de taille : on ne note pas
    # le modele de l'appareil.
    # / Paper width, in printable dots per line. The only size setting: no device model.
    PAPIER_57_MM = 384
    PAPIER_80_MM = 576
    PAPIER_CHOICES = [
        (PAPIER_57_MM, _("57 ou 58 mm")),
        (PAPIER_80_MM, _("80 mm")),
    ]
    dots_per_line = models.SmallIntegerField(
        choices=PAPIER_CHOICES,
        default=PAPIER_80_MM,
        verbose_name=_("Largeur du papier"),
        help_text=_("Mesurez le rouleau de papier, ou lisez l'étiquette de l'imprimante."),
    )

    # Vrai quand l'imprimante est nee de l'appairage d'une tablette : sa largeur de papier
    # est une supposition (laboutik/printing/appairage.py). L'admin le signale. Enregistrer
    # la fiche de l'imprimante remet a Faux.
    # / True when created by a tablet pairing: the paper width is a guess, flagged in admin.
    papier_a_verifier = models.BooleanField(
        default=False, editable=False, verbose_name=_("Papier à vérifier"),
    )

    # La tablette dans laquelle l'imprimante est integree (type Sunmi Inner seulement).
    # A NE PAS CONFONDRE avec Terminal.printer : celui-ci dit ou sortent les tickets d'une
    # caisse, et plusieurs caisses peuvent designer la meme imprimante. `host` dit quelle
    # tablette imprime pour de vrai. Elle seule ecoute le canal de l'imprimante
    # (wsocket/consumers.py:imprimante_appartient_au_terminal).
    # / The tablet this printer is built into. Terminal.printer says where a register's
    # tickets go (shared); `host` says which tablet really prints.
    host = models.OneToOneField(
        "Terminal",
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="imprimante_integree",
        verbose_name=_("Tablette qui porte l'imprimante"),
        help_text=_(
            "La tablette dans laquelle cette imprimante est intégrée. "
            "D'autres terminaux peuvent aussi y sortir leurs tickets."
        ),
    )

    # Numero de serie Sunmi (pour Sunmi Cloud uniquement)
    # / Sunmi serial number (Sunmi Cloud only)
    sunmi_serial_number = models.CharField(
        max_length=100, blank=True, null=True,
        verbose_name=_("Sunmi serial number"),
        help_text=_("Serial number (SN) of the Sunmi Cloud printer. Not needed for Sunmi Inner."),
    )

    # Adresse IP d'une imprimante du reseau local (types LN et EP).
    # C'est la TABLETTE qui s'y connecte, jamais le serveur.
    # / IP address of a local network printer (LN and EP types).
    # The TABLET connects to it, never the server.
    ip_address = models.GenericIPAddressField(
        blank=True, null=True,
        verbose_name=_("IP address"),
        help_text=_(
            "Adresse de l'imprimante sur le réseau local, par exemple 192.168.1.50. "
            "Inutile pour les autres types."
        ),
    )

    # Nombre de tickets identiques pour une commande en preparation.
    # / Number of identical tickets for a preparation order.
    copies_des_commandes = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
        verbose_name=_("Copies des tickets de commande"),
        help_text=_(
            "Nombre de tickets imprimés pour chaque commande (1 à 5). "
            "Les tickets des clients sortent toujours en un exemplaire."
        ),
    )

    active = models.BooleanField(
        default=True,
        verbose_name=_("Active"),
        help_text=_("Uncheck to disable printing on this printer."),
    )

    def __str__(self):
        return f"{self.name} ({self.get_printer_type_display()})"

    class Meta:
        ordering = ('name',)
        verbose_name = _('Printer')
        verbose_name_plural = _('Printers')


# --- TPE Stripe : la « location » exigee par Stripe pour creer un lecteur ---
# / Stripe Terminal location, required to create a card reader

class StripeLocation(models.Model):
    """
    Location Stripe Terminal, exigee par Stripe pour creer un lecteur (TPE).
    / Stripe Terminal location, required to create a reader (card terminal).

    LOCALISATION : laboutik/models.py

    Ce n'est PAS un singleton : le drapeau is_primary_location distingue la location
    primaire federee. get_primary_location() la cree chez Stripe si elle manque.
    """
    id = models.UUIDField(primary_key=True, default=uuid_module.uuid4, editable=False)
    name = models.CharField(max_length=200, blank=True, null=True, verbose_name=_("Nom"))
    stripe_id = models.CharField(
        max_length=21, blank=True, null=True, verbose_name=_("Identifiant Stripe"),
    )
    is_primary_location = models.BooleanField(
        default=False, verbose_name=_("Location primaire"),
    )

    def __str__(self):
        return self.name or "StripeLocation"

    @classmethod
    def get_primary_location(cls):
        """
        La location utilisee pour les recharges de monnaie federee.
        La cree chez Stripe si elle n'existe pas encore.
        / The location for federated money refills. Creates it at Stripe if missing.
        """
        if not cls.objects.filter(is_primary_location=True).exists():
            import stripe
            from root_billet.models import RootConfiguration

            stripe.api_key = RootConfiguration.get_solo().get_stripe_api()
            location = stripe.terminal.Location.create(
                display_name="Primary Asset Location",
                address={
                    "line1": "Primary Asset Location",
                    "country": "FR",
                    "city": "Villeurbanne",
                    "postal_code": "69100",
                },
            )
            return cls.objects.create(
                stripe_id=location.id,
                name="Primary Asset Location",
                is_primary_location=True,
            )
        return cls.objects.get(is_primary_location=True)


# --- Terminal ---
# / Terminal

class Terminal(models.Model):
    """
    Un appareil : tablette Sunmi, Raspberry Pi, borne libre-service.
    / A device: Sunmi tablet, Raspberry Pi, self-service kiosk.

    LOCALISATION : laboutik/models.py

    C'EST L'OBJET PIVOT DU MATERIEL. Tout s'y branche :
    - une imprimante (champ `printer`) ;
    - un lecteur de carte bancaire (champs Stripe : registration_code, stripe_id) ;
    - une tireuse le designe (controlvanne.TireuseBec.terminal).
    Ces capacites sont toutes optionnelles et independantes : un appareil peut en avoir
    plusieurs, une seule, ou aucune.

    CYCLE DE VIE — le terminal existe AVANT l'appareil physique.
    Le gestionnaire cree le terminal dans l'admin, ce qui fabrique un code PIN. Il tape ce
    code sur l'appareil, qui le reclame. Le claim ne cree donc PAS ce terminal : il le
    REMPLIT, en lui posant son compte (`term_user`).

        term_user est vide   -> en attente d'appairage (un code PIN circule)
        term_user est pose   -> appaire, l'appareil travaille

    POURQUOI CE MODELE EXISTE :
    Le compte d'authentification (TermUser) et le code PIN (PairingDevice) vivent dans le
    schema `public`. Ils ne peuvent donc PAS porter de cle etrangere vers Printer, qui est
    une table de schema tenant : PostgreSQL ne saurait pas laquelle des N tables viser.
    Il fallait un objet « appareil » cote tenant. C'est celui-ci.
    Voir TECH_DOC/SESSIONS/IMPRESSION/SPEC.md, section 3.
    """
    id = models.UUIDField(primary_key=True, default=uuid_module.uuid4, editable=False)

    # !! Ajout du unique=True pour éviter des problèmes au moment de l'appareillage (voir issue #454 sur le github) !!
    # Nom lisible de l'appareil, saisi par le gestionnaire a la creation.
    # Il est recopie sur le PairingDevice quand on fabrique le code PIN.
    # / Human-readable device name, entered by the manager. Copied onto the PairingDevice.
    name = models.CharField(
        max_length=200, blank=True, null=True,
        unique=True,
        verbose_name=_("Nom"),
        help_text=_("Nom de l'appareil, par exemple « Caisse bar 1 »."),
    )

    # A quoi sert cet appareil. Le code PIN et le compte en heriteront : c'est ce role qui
    # decide quelle classe de cle d'API le claim delivrera (une tireuse ne recoit pas la
    # meme cle qu'une caisse — les permissions de controlvanne s'appuient dessus).
    #
    # Les valeurs viennent de TibilletUser, on ne les redeclare pas ici : le meme role
    # voyage sur trois objets (Terminal -> PairingDevice -> TermUser), chacun en ayant
    # besoin a un moment ou les deux autres n'existent pas encore.
    # / What this device is for. The PIN and the account inherit it. Values come from
    # TibilletUser: the same role travels across three objects.
    terminal_role = models.CharField(
        max_length=2,
        choices=TibilletUser.TERMINAL_ROLE_CHOICES,
        default=TibilletUser.ROLE_LABOUTIK,
        verbose_name=_("Type d'appareil"),
        help_text=_("Ce que cet appareil sait faire. Ne change plus une fois appairé."),
    )

    # Cle etrangere vers le TibilletUser CONCRET, et non vers le proxy TermUser :
    # le manager de TermUser filtre par tenant, ce qui casserait l'acces hors contexte
    # tenant (schema public, shell, tache Celery). Le formulaire d'admin, lui, restreint
    # bien le choix aux TermUser.
    # / FK to the CONCRETE TibilletUser, not the TermUser proxy (its manager filters by
    # tenant, which breaks access outside a tenant context).
    term_user = models.OneToOneField(
        TibilletUser,
        on_delete=models.SET_NULL,
        blank=True, null=True,
        related_name="terminal",
        verbose_name=_("Compte du terminal"),
    )

    # --- Capacite « imprime » ---
    # L'imprimante sur laquelle CE terminal sort ses tickets : ticket de vente, billet,
    # recu de rechargement, ticket X et ticket Z.
    #
    # Plusieurs terminaux peuvent pointer la MEME imprimante. C'est voulu : un Raspberry
    # Pi peut imprimer sur une imprimante cloud, et une tablette Sunmi peut imprimer sur
    # l'imprimante integree d'une autre tablette Sunmi.
    # / The printer this terminal prints its tickets on. Several terminals may share one.
    printer = models.ForeignKey(
        Printer,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='terminaux',
        verbose_name=_("Imprimante"),
        help_text=_(
            "Imprimante utilisée par ce terminal. "
            "Laisser vide si l'appareil n'imprime pas."
        ),
    )

    # --- Capacite « encaisse par carte bancaire » ---
    # Le lecteur de carte est un OBJET a part (TPEBancaire), pas un champ. C'est LUI qui
    # designe le terminal sur lequel il est branche : voir TPEBancaire.terminal, plus bas.
    # On y accede par la relation inverse : terminal.tpe
    #
    # Pourquoi le lien est porte par le TPE et non par le terminal, alors que l'imprimante
    # fait l'inverse : un lecteur se DEPLACE d'un appareil a l'autre. Le porter cote TPE
    # rend le deplacement possible en une seule edition — on ouvre le lecteur qu'on a en
    # main, on lui change d'appareil. Une imprimante cloud, elle, est PARTAGEABLE entre
    # plusieurs terminaux : d'ou une cle etrangere dans l'autre sens.
    # / The card reader is a separate OBJECT (TPEBancaire) that points AT the terminal.
    # Accessed via the reverse relation: terminal.tpe

    archived = models.BooleanField(default=False, verbose_name=_("Archivé"))

    def a_un_tpe(self):
        """
        Vrai si un lecteur de carte bancaire est branche sur cet appareil.
        / True if a card reader is plugged into this device.
        """
        # getattr avec une valeur par defaut : la relation inverse OneToOne leve
        # RelatedObjectDoesNotExist quand aucun lecteur n'est branche, et cette exception
        # herite d'AttributeError — getattr l'avale donc et renvoie None.
        # / getattr with a default: the reverse OneToOne raises RelatedObjectDoesNotExist,
        # which inherits from AttributeError.
        return getattr(self, "tpe", None) is not None

    def est_appaire(self):
        """
        Vrai si un appareil physique a reclame ce terminal.
        / True if a physical device has claimed this terminal.

        C'est le compte qui fait foi : il n'existe qu'apres l'appairage. Tant qu'il est
        vide, un code PIN circule et attend qu'on le tape sur l'appareil.
        / The account is the source of truth: it only exists after pairing.
        """
        return self.term_user is not None

    def code_pin_en_attente(self):
        """
        Le code PIN a taper sur l'appareil, ou None s'il n'y en a pas.
        / The PIN to type on the device, or None if there is none.

        LOCALISATION : laboutik/models.py

        Renvoie None dans deux cas : le terminal est deja appaire, ou son code a expire.
        Le code vit dans le schema public (PairingDevice) : c'est la seule facon pour un
        appareil de le reclamer sans connaitre encore son lieu.
        """
        if self.est_appaire():
            return None

        from discovery.models import PairingDevice

        appairage = PairingDevice.objects.filter(
            cible_uuid=self.id,
            claimed_at__isnull=True,
        ).first()

        if appairage is None or appairage.pin_est_expire():
            return None

        return appairage.pin_code

    def __str__(self):
        return self.name or str(self.id)

    class Meta:
        ordering = ('name',)
        verbose_name = _("Terminal")
        verbose_name_plural = _("Terminaux")


# --- Lecteur de carte bancaire (TPE) ---
# / Card reader (payment terminal)

class TPEBancaire(models.Model):
    """
    Un lecteur de carte bancaire. Aujourd'hui un TPE Stripe (BBPOS WisePOS E).
    / A bank card reader. Today a Stripe terminal (BBPOS WisePOS E).

    LOCALISATION : laboutik/models.py

    C'EST UN OBJET, PAS UN REGLAGE. Deux raisons, et elles decident de tout :

    1. IL SE DEPLACE. On debranche le lecteur d'une caisse et on le rebranche sur une
       borne. C'est un objet physique, avec sa vie propre — il doit donc pouvoir changer
       d'appareil sans qu'on touche aux appareils eux-memes.

    2. IL SERA TYPE. Aujourd'hui Stripe ; demain SumUp, Stancer. Le champ `tpe_type` porte
       cette distinction, exactement comme Printer.printer_type porte la sienne.

    POURQUOI C'EST LUI QUI DESIGNE LE TERMINAL, et pas l'inverse :
    parce qu'on deplace le LECTEUR. Le lien vit donc du cote de l'objet qu'on prend en
    main : on ouvre le lecteur, on lui change d'appareil, une seule edition. S'il etait
    porte par le terminal, il faudrait deux editions — vider l'ancien, remplir le nouveau.
    (L'imprimante, elle, fait l'inverse : une imprimante cloud est PARTAGEABLE entre
    plusieurs terminaux, d'ou une cle etrangere depuis Terminal.)

    UN LECTEUR NE SE BRANCHE QUE SUR UN SEUL APPAREIL A LA FOIS : c'est ce que garantit le
    OneToOneField ci-dessous. Sans lui, deux caisses croiraient piloter le meme TPE — et un
    client verrait s'afficher, sur le lecteur devant lui, le montant de la vente d'a cote.
    """
    uuid = models.UUIDField(
        primary_key=True, default=uuid_module.uuid4, editable=False,
    )

    name = models.CharField(
        max_length=200,
        verbose_name=_("Nom"),
        help_text=_("Nom du lecteur, par exemple « TPE du bar »."),
    )

    # Le fournisseur du lecteur. Un seul aujourd'hui.
    #
    # QUAND UN DEUXIEME ARRIVERA (SumUp, Stancer), extraire un patron Strategy sur le
    # modele de laboutik/printing/ : une interface, un backend par fournisseur, un
    # dictionnaire de dispatch. On ne le fait pas maintenant : avec un seul fournisseur,
    # l'interface serait devinee, et fausse.
    # Les appels Stripe sont volontairement rassembles dans les deux methodes de cette
    # classe, plus deux methodes de kiosk.PaymentsIntent — l'extraction sera mecanique.
    # / When a second provider arrives, extract a Strategy pattern like laboutik/printing/.
    # Not now: with a single provider the interface would be guessed, and wrong.
    STRIPE_WISEPOS = "SW"
    TPE_TYPE_CHOICES = [
        (STRIPE_WISEPOS, _("Stripe — BBPOS WisePOS E")),
    ]
    tpe_type = models.CharField(
        max_length=2,
        choices=TPE_TYPE_CHOICES,
        default=STRIPE_WISEPOS,
        verbose_name=_("Type de lecteur"),
    )

    # L'appareil sur lequel ce lecteur est branche. Vide = le lecteur est au placard.
    # / The device this reader is plugged into. Empty = the reader is on the shelf.
    terminal = models.OneToOneField(
        Terminal,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="tpe",
        verbose_name=_("Branché sur le terminal"),
        help_text=_(
            "L'appareil sur lequel ce lecteur est branché. "
            "Laisser vide si le lecteur n'est branché nulle part."
        ),
    )

    # --- Champs propres au fournisseur Stripe ---
    # En dur, comme Printer.sunmi_serial_number et Printer.ip_address le sont pour leurs
    # types. Quand SumUp arrivera, ses champs viendront a cote.
    # / Stripe-specific fields, hard-coded like Printer does for its own types.
    registration_code = models.CharField(
        max_length=200, blank=True, null=True,
        verbose_name=_("Code d'enregistrement"),
        help_text=_("Code affiché par le lecteur Stripe à son premier démarrage."),
    )

    # L'identifiant du lecteur chez Stripe. Jamais saisi a la main : il est pose par
    # appairer_chez_stripe(), qui enregistre le lecteur. UNIQUE : le meme lecteur physique
    # ne peut pas exister deux fois en base.
    # / The reader's Stripe id. Never typed by hand. UNIQUE.
    stripe_id = models.CharField(
        max_length=21, blank=True, null=True, unique=True,
        verbose_name=_("Identifiant Stripe"),
    )

    active = models.BooleanField(
        default=True,
        verbose_name=_("Actif"),
        help_text=_("Décochez pour mettre ce lecteur hors service."),
    )

    def est_appaire_chez_stripe(self):
        """
        Vrai si le lecteur est enregistre chez Stripe et pret a encaisser.
        / True if the reader is registered at Stripe and ready to take payments.
        """
        return bool(self.stripe_id)

    def statut_chez_stripe(self):
        """
        Demande a Stripe l'etat du lecteur (en ligne, hors ligne...).
        / Asks Stripe for the reader's state (online, offline...).
        """
        if not self.stripe_id:
            return "Unknown"

        import stripe
        from root_billet.models import RootConfiguration

        stripe.api_key = RootConfiguration.get_solo().get_stripe_api()
        reader = stripe.terminal.Reader.retrieve(self.stripe_id)
        return reader.status

    def appairer_chez_stripe(self):
        """
        Enregistre le lecteur chez Stripe a partir de son code d'enregistrement.
        / Registers the reader at Stripe using its registration code.

        LOCALISATION : laboutik/models.py

        Ne fait rien si le lecteur est deja enregistre. Leve une exception si Stripe refuse
        le code — c'est le formulaire d'admin qui l'attrape, invalide la saisie, et evite
        ainsi de creer un lecteur orphelin, sans identifiant Stripe.
        """
        if self.stripe_id:
            return self.stripe_id

        if not self.registration_code:
            raise Exception("The registration code is not set.")

        try:
            import stripe
            from root_billet.models import RootConfiguration

            stripe.api_key = RootConfiguration.get_solo().get_stripe_api()
            location = StripeLocation.get_primary_location()
            reader = stripe.terminal.Reader.create(
                registration_code=self.registration_code,
                label=self.name,
                location=location.stripe_id,
            )
            self.stripe_id = reader.id
        except Exception as e:
            raise Exception(f"Error while creating stripe reader : {e}")

        return self.stripe_id

    def __str__(self):
        return f"{self.name} ({self.get_tpe_type_display()})"

    class Meta:
        ordering = ('name',)
        verbose_name = _("TPE bancaire")
        verbose_name_plural = _("TPE bancaires")


# --- Point de vente ---
# / Point of sale

class PointDeVente(models.Model):
    """
    Un point de vente physique ou virtuel (bar, restaurant, billetterie, etc.).
    La caisse affiche les articles du M2M products. Seul le type BILLETTERIE
    ajoute d'autres articles : les tarifs des evenements a venir.
    / A physical or virtual point of sale. The POS shows the M2M products.
    Only the BILLETTERIE type adds other articles: upcoming event prices.

    LOCALISATION : laboutik/models.py
    """
    uuid = models.UUIDField(
        primary_key=True, default=uuid_module.uuid4, editable=False, unique=True, db_index=True,
    )
    name = models.CharField(
        max_length=200, unique=True,
        verbose_name=_("Name"),
        help_text=_("Point of sale name. Must be unique."),
    )
    icon = models.CharField(
        max_length=50, blank=True, null=True,
        verbose_name=_("Icon"),
        help_text=_("Icon name (e.g. Bootstrap Icons class)."),
    )

    # Type du point de vente. Tous les types affichent les articles du M2M products.
    # DIRECT : rien de plus (bar, boutique, accueil...).
    # ADHESION : se comporte comme DIRECT. N'est plus propose dans l'admin.
    # CASHLESS : N'est plus propose dans l'admin. Les recharges et le vidage de
    #            carte se font depuis le bouton « check carte », sur tous les points
    #            de vente. Les points de vente Cashless existants sont caches
    #            (hidden=True, migration 0009). La constante reste : des lignes « C »
    #            existent en base.
    # BILLETTERIE : ajoute les tarifs des evenements a venir.
    # RESTAURANT : la caisse s'ouvre sur la grille des tables et prend des commandes.
    # TIREUSE : cree tout seul avec une tireuse (controlvanne/signals.py).
    # / POS type. Every type shows the M2M products.
    # DIRECT: nothing more. ADHESION: same as DIRECT, no longer offered.
    # CASHLESS: no longer offered, replaced by the "check card" button; hidden.
    # BILLETTERIE: adds upcoming event prices. RESTAURANT: table grid and table orders.
    # TIREUSE: auto-created.
    DIRECT = 'D'
    ADHESION = 'A'
    CASHLESS = 'C'
    BILLETTERIE = 'T'
    RESTAURANT = 'V'
    # Tireuse connectee — accepte uniquement le paiement cashless NFC
    # / Connected tap — accepts only NFC cashless payment
    TIREUSE = 'I'
    COMPORTEMENT_CHOICES = [
        (DIRECT, _('Direct')),
        (ADHESION, _('Memberships')),
        (CASHLESS, _('Cashless')),
        (BILLETTERIE, _('Ticketing')),
        (RESTAURANT, _('Restaurant')),
        (TIREUSE, _('Connected tap')),
    ]
    comportement = models.CharField(
        max_length=1, choices=COMPORTEMENT_CHOICES, default=DIRECT,
        verbose_name=_("POS type"),
        help_text=_(
            "Direct : vend les produits choisis. "
            "Billetterie : ajoute les tarifs des événements à venir. "
            "Restaurant : ouvre la caisse sur la grille des tables."
        ),
    )

    # Options de fonctionnement
    # / Operating options
    # TODO : supprimer service_direct et accepte_commandes dans la version suivante.
    # Plus aucun code ne lit ces deux champs : le type RESTAURANT decide du mode
    # tables. Les colonnes doivent rester en base pendant le deploiement, car
    # l'ancien code les lit encore tant que le serveur n'a pas redemarre.
    # / Unused fields, replaced by the RESTAURANT type. Drop them in the next release.
    service_direct = models.BooleanField(
        default=True,
        verbose_name=_("Direct service"),
        help_text=_("If checked, orders are served immediately (no table service)."),
    )
    afficher_les_prix = models.BooleanField(
        default=True,
        verbose_name=_("Show prices"),
        help_text=_("Display prices on the POS interface."),
    )

    # Moyens de paiement acceptes
    # / Accepted payment methods
    accepte_especes = models.BooleanField(
        default=True,
        verbose_name=_("Accepts cash"),
    )
    accepte_carte_bancaire = models.BooleanField(
        default=True,
        verbose_name=_("Accepts credit card"),
    )
    accepte_cheque = models.BooleanField(
        default=False,
        verbose_name=_("Accepts check"),
    )
    # Champ non lu, a supprimer : voir le TODO de service_direct.
    # / Unused field, see the service_direct TODO.
    accepte_commandes = models.BooleanField(
        default=False,
        verbose_name=_("Accepts orders"),
        help_text=_("Enable table order management for this point of sale."),
    )

    poid_liste = models.SmallIntegerField(
        default=0,
        verbose_name=_("Display order"),
        help_text=_("Lower values are displayed first."),
    )
    hidden = models.BooleanField(
        default=False,
        verbose_name=_("Hidden"),
        help_text=_("Hide this point of sale from the selection screen."),
    )

    # Le double du bon sort sur l'imprimante du terminal qui a pris la commande, en plus
    # des bons de preparation. Vaut pour une commande de table et pour une vente directe.
    # / A copy of the ticket, on the printer of the terminal that took the order.
    imprimer_le_bon_sur_le_terminal = models.BooleanField(
        default=False,
        verbose_name=_("Imprimer aussi le bon sur le terminal"),
        help_text=_(
            "Quand une commande part en préparation, le terminal qui l'a prise imprime "
            "un double avec tous les articles."
        ),
    )

    # Code du journal comptable des ventes de ce point de vente (colonne `JournalCode`
    # du FEC). Lettres majuscules seules : un code de journal reste simple pour tout
    # logiciel comptable qui importe le FEC. Le code est de toute façon nettoyé à
    # l'export (laboutik/plan_comptable.py, `code_journal_du_point_de_vente` : lettres
    # A à Z, 10 au plus). Vide : le code est dérivé du nom.
    # / Accounting journal code (FEC JournalCode). Uppercase letters only. Empty: derived
    # from the name.
    code_journal = models.CharField(
        max_length=10,
        blank=True,
        default="",
        validators=[
            RegexValidator(
                regex=r"^[A-Z]+$",
                message=_("Lettres majuscules seules, sans accent (ex. : BAR)."),
            ),
        ],
        verbose_name=_("Code journal"),
        help_text=_(
            "Code du journal comptable de ce point de vente, 10 lettres majuscules au "
            "plus (ex. : BAR). Vide : dérivé du nom du point de vente."
        ),
    )

    # NOTE : un point de vente ne porte AUCUNE imprimante. En festival, une vingtaine de
    # tablettes encaissent sur le meme point de vente « Bar », chacune avec sa propre
    # imprimante. C'est le Terminal qui porte l'imprimante, pas le point de vente.
    # / A point of sale carries NO printer: many terminals share one point of sale.

    # Produits vendus a ce point de vente.
    # Les boutons de categorie de la caisse se deduisent de leur categorie_pos
    # (laboutik/views.py, _construire_donnees_categories) : pas de M2M categories.
    # / Products sold at this point of sale. Category buttons are derived from
    #   their categorie_pos: no categories M2M.
    products = models.ManyToManyField(
        Product, blank=True,
        related_name='points_de_vente',
        verbose_name=_("Products"),
        help_text=_("Products available at this point of sale."),
    )

    def __str__(self):
        return self.name

    class Meta:
        ordering = ('poid_liste', 'name')
        verbose_name = _('Point of sale')
        verbose_name_plural = _('Points of sale')


# --- Imprimante de preparation d'une categorie, pour un point de vente ---
# / Preparation printer of a category, for one point of sale

class ImprimanteDeCategorie(models.Model):
    """
    L'imprimante qui recoit les tickets de preparation d'une categorie, pour un point de vente.
    / The printer that receives a category's preparation tickets, for one point of sale.

    LOCALISATION : laboutik/models.py

    Regle, la meme pour les tables et pour les ventes directes :
    - Une ligne existe pour (categorie, point de vente) : les articles de cette categorie,
      pris depuis ce point de vente, partent en preparation. Leur ticket sort sur cette
      imprimante : a l'envoi pour une table, au paiement pour une vente directe.
    - Aucune ligne : les articles ne partent pas en preparation (ex : boissons servies au bar).

    Deux points de vente peuvent donc envoyer la meme categorie sur deux imprimantes
    differentes. Le point de vente d'un article est celui de sa ligne de vente
    (`LigneArticle.point_de_vente`).

    Lu par / Read by : laboutik/services_table.py (preparation attendue ou non, et
    decoupage des tickets : articles_par_imprimante_de_preparation).
    Edite depuis / Edited from : la fiche d'une imprimante (Administration/admin/laboutik.py).
    """
    uuid = models.UUIDField(
        primary_key=True, default=uuid_module.uuid4, editable=False, unique=True, db_index=True,
    )
    categorie = models.ForeignKey(
        CategorieProduct,
        on_delete=models.CASCADE,
        related_name="imprimantes_par_point_de_vente",
        verbose_name=_("Catégorie"),
    )
    point_de_vente = models.ForeignKey(
        PointDeVente,
        on_delete=models.CASCADE,
        related_name="imprimantes_de_categorie",
        verbose_name=_("Point de vente"),
        help_text=_(
            "Les commandes prises depuis ce point de vente : tables et ventes directes."
        ),
    )
    printer = models.ForeignKey(
        Printer,
        on_delete=models.CASCADE,
        related_name="categories_par_point_de_vente",
        verbose_name=_("Imprimante"),
        help_text=_(
            "Imprimante qui reçoit les tickets de préparation de cette catégorie. "
            "Sans ligne pour un point de vente, les articles ne partent pas en préparation."
        ),
    )

    def __str__(self):
        return f"{self.categorie} — {self.point_de_vente} → {self.printer.name}"

    class Meta:
        verbose_name = _("Imprimante de préparation")
        verbose_name_plural = _("Imprimantes de préparation")
        constraints = [
            # Une seule imprimante par categorie et par point de vente.
            # / One printer per category and point of sale.
            models.UniqueConstraint(
                fields=["categorie", "point_de_vente"],
                name="une_imprimante_par_categorie_et_point_de_vente",
            ),
        ]


# --- Envoi en preparation ---
# / Order sent to preparation

# Un commentaire tient sur une ou deux lignes du bon. Le champ de la caisse a la meme
# limite (partial/_fenetre_commentaire.html).
# / A comment fits on one or two lines of the ticket. The register field has the same limit.
LONGUEUR_MAXIMALE_DU_COMMENTAIRE = 60


class EnvoiEnPreparation(models.Model):
    """
    Le numero du jour d'un envoi en preparation, et la personne qui l'a pris.
    / The daily number of a preparation send, and who took it.

    LOCALISATION : laboutik/models.py

    Un envoi = les lignes de vente qui partagent un `uuid_transaction`. Le numero est le
    meme sur tous les tickets de l'envoi (cuisine, bar...), et reste le meme quand on
    reimprime. Il repart a 1 chaque jour de service.
    Ecrit par / Written by : laboutik/services_table.py:enregistrer_l_envoi_en_preparation
    Lu par / Read by :
    - laboutik/printing/tasks.py:imprimer_commande (numero et personne, sur le bon) ;
    - laboutik/printing/formatters.py:formatter_double_du_terminal (le double) ;
    - laboutik/views.py : _commande_de_l_ecran_de_fin (ecran « Paiement réussi »),
      PaiementViewSet.reimprimer_bon et CommandeViewSet.reimprimer ;
    - laboutik/affichage_des_ventes.py:numeros_de_commande_en_clair (listes et fiches
      des ventes, a la caisse et dans l'admin).
    """
    uuid_de_l_envoi = models.UUIDField(
        primary_key=True, editable=False, verbose_name=_("Identifiant de l'envoi"),
    )
    jour_de_service = models.DateField(verbose_name=_("Jour de service"))
    numero_du_jour = models.PositiveIntegerField(verbose_name=_("Numéro du jour"))
    operateur = models.ForeignKey(
        TibilletUser,
        on_delete=models.SET_NULL,
        blank=True, null=True,
        related_name="envois_en_preparation",
        verbose_name=_("Pris par"),
    )
    # La vente qui contient les lignes de l'envoi. Une table envoyee en plusieurs fois a
    # donc plusieurs envois pour une seule vente. Vide : envoi enregistre sans vente
    # connue, avant l'existence de ce champ.
    # / The sale holding the send's lines. One sale may have several sends. Empty: send
    # recorded without a known sale, before this field existed.
    vente = models.ForeignKey(
        Vente,
        on_delete=models.CASCADE,
        blank=True, null=True,
        related_name="envois_en_preparation",
        verbose_name=_("Vente"),
    )
    # Le commentaire de CET envoi. La vente d'une table porte ceux de tous ses envois
    # (`Vente.commentaire`) : sans ce champ, le bon des desserts porterait aussi la
    # consigne du plat.
    # / THIS send's comment. A table's sale holds the comments of all its sends.
    commentaire = models.CharField(
        max_length=LONGUEUR_MAXIMALE_DU_COMMENTAIRE,
        blank=True,
        default="",
        verbose_name=_("Commentaire"),
    )

    def __str__(self):
        return f"{self.jour_de_service} n° {self.numero_du_jour}"

    class Meta:
        verbose_name = _("Envoi en préparation")
        verbose_name_plural = _("Envois en préparation")
        constraints = [
            models.UniqueConstraint(
                fields=["jour_de_service", "numero_du_jour"],
                name="un_numero_d_envoi_par_jour_de_service",
            ),
        ]


# --- Carte primaire ---
# Associe une carte NFC physique a un ou plusieurs points de vente.
# Permet d'identifier l'operateur/caissier.
# / Primary card. Links a physical NFC card to one or more points of sale.

class CartePrimaire(models.Model):
    """
    ANCIEN MODELE, PLUS ECRIT PAR LE CODE. A supprimer.
    / OLD MODEL, no longer written by the code. To delete.

    Seul lecteur : _trouver_le_responsable_de_la_carte (laboutik/views.py). Il
    affiche à la caisse qu'une ancienne carte primaire n'a pas de responsable.

    LOCALISATION : laboutik/models.py

    Remplace par ResponsableCaisse : la carte primaire est maintenant la carte du
    compte d'un responsable. La migration 0006 a repris ces lignes.
    TODO : supprimer cette classe et sa table (DeleteModel) au déploiement SUIVANT
    celui de la migration 0006. Pas dans le même : entre `migrate` et le
    redémarrage, l'ancien code tourne encore et lit cette table. Les cartes
    primaires sans compte (non reprises) restent aussi lisibles jusque-là.
    / TODO: delete this class and table one deployment AFTER migration 0006.
    Spec : TECH_DOC/SESSIONS/RESPONSABLE_CAISSE/CHANTIER-01-ouverture-sans-carte.md (§4.3)
    """
    uuid = models.UUIDField(
        primary_key=True, default=uuid_module.uuid4, editable=False, unique=True, db_index=True,
    )
    # Carte NFC physique associee
    # / Associated physical NFC card
    carte = models.OneToOneField(
        CarteCashless, on_delete=models.CASCADE,
        related_name='carte_primaire',
        verbose_name=_("NFC card"),
        help_text=_("Physical NFC card associated with this primary card."),
    )
    # Points de vente accessibles avec cette carte
    # / Points of sale accessible with this card
    points_de_vente = models.ManyToManyField(
        PointDeVente, blank=True,
        related_name='cartes_primaires',
        verbose_name=_("Points of sale"),
        help_text=_("Points of sale this operator can access."),
    )
    # Mode edition : permet de modifier les produits/prix depuis l'interface POS
    # / Edit mode: allows modifying products/prices from the POS interface
    edit_mode = models.BooleanField(
        default=False,
        verbose_name=_("Edit mode"),
        help_text=_("Allow this operator to modify products and prices from the POS interface."),
    )
    # Mode recharge : autorise ce caissier à recharger une carte cashless.
    # Sans lui, la zone « Recharger » du check carte et les tuiles de recharge de la
    # grille sont cachées, et le serveur refuse toute recharge.
    # Il est indépendant du mode gérant : un bénévole peut recharger sans modifier les prix.
    # / Top-up mode: allows this cashier to top up a cashless card. Independent of edit mode.
    mode_recharge = models.BooleanField(
        default=False,
        verbose_name=_("Mode recharge"),
        help_text=_(
            "Autorise ce caissier à recharger les cartes cashless, depuis le check "
            "carte et depuis les tuiles de recharge."
        ),
    )
    datetime = models.DateTimeField(
        auto_now_add=True,
        verbose_name=_("Creation date"),
    )

    @property
    def associated_user(self):
        if self.carte.user:
            return self.carte.user
        return None

    def __str__(self):
        return f"{self.carte} (primary)"

    class Meta:
        verbose_name = _('Primary card')
        verbose_name_plural = _('Primary cards')


# --- Responsable de caisse ---
# La personne qui a le droit d'ouvrir la caisse, et ses droits.
# Sa carte primaire n'est pas un objet en base : c'est la carte NFC de son compte.
# / Cash register manager: who may open the register, and with which rights.
#   Their primary card is not stored: it is the NFC card of their account.

class ResponsableCaisse(models.Model):
    """
    Responsable de caisse : un compte qui peut ouvrir la caisse LaBoutik V2.
    / Cash register manager: an account that may open the LaBoutik V2 register.

    LOCALISATION : laboutik/models.py

    On ouvre la caisse de deux façons :
    - en posant sa carte primaire : la carte NFC liée à son compte ;
    - en choisissant son nom dans une liste, si la configuration le permet
      (LaboutikConfiguration.ouverture_sans_carte).
    Les droits (points de vente, mode gérant, mode recharge) sont portés ICI,
    pas par la carte. Une carte détachée du compte n'ouvre plus rien, sans
    rien à supprimer.
    / Two ways to open: tap the account's NFC card, or pick the name in a list.
      Rights live here, not on the card.

    Spec : TECH_DOC/SESSIONS/RESPONSABLE_CAISSE/CHANTIER-01-ouverture-sans-carte.md
    """
    uuid = models.UUIDField(
        primary_key=True, default=uuid_module.uuid4, editable=False, unique=True, db_index=True,
    )
    # Le compte du responsable. Obligatoire : c'est lui qui donne la carte primaire
    # et qui est enregistré comme opérateur des ventes.
    # / The manager's account. Required: it gives the primary card and is recorded
    #   as the operator of the sales.
    user = models.OneToOneField(
        TibilletUser, on_delete=models.CASCADE,
        related_name='responsable_caisse',
        verbose_name=_("Compte"),
    )
    # Points de vente que ce responsable peut ouvrir
    # / Points of sale this manager may open
    points_de_vente = models.ManyToManyField(
        PointDeVente, blank=True,
        related_name='responsables',
        verbose_name=_("Points de vente"),
        help_text=_("Points de vente que ce responsable peut ouvrir."),
    )
    # Mode gérant : offrir, clôturer, modifier depuis la caisse
    # / Manager mode: gift, close, edit from the register
    edit_mode = models.BooleanField(
        default=False,
        verbose_name=_("Mode gérant"),
        help_text=_("Autorise ce responsable à offrir un panier et à clôturer les caisses."),
    )
    # Mode recharge : indépendant du mode gérant. Un bénévole peut recharger
    # sans pouvoir offrir.
    # / Top-up mode: independent of manager mode.
    mode_recharge = models.BooleanField(
        default=False,
        verbose_name=_("Mode recharge"),
        help_text=_(
            "Autorise ce responsable à recharger les cartes cashless, depuis le check "
            "carte et depuis les tuiles de recharge. Un responsable en mode recharge "
            "ouvre la caisse seulement avec sa carte NFC primaire."
        ),
    )
    # Coché : ce responsable n'apparaît pas dans la liste de l'écran d'ouverture.
    # Il ouvre la caisse seulement en posant sa carte NFC primaire.
    # / Checked: hidden from the opening list, opens only with the NFC card.
    carte_nfc_obligatoire = models.BooleanField(
        default=False,
        verbose_name=_("Ouverture par carte NFC uniquement"),
        help_text=_(
            "Ce responsable n'apparaît pas dans la liste de l'écran d'ouverture. "
            "Il ouvre la caisse seulement en posant sa carte NFC primaire."
        ),
    )
    # Sert aussi à trouver le plus ancien responsable (carte qui signe par défaut)
    # / Also used to find the oldest manager (default signing card)
    datetime = models.DateTimeField(
        auto_now_add=True,
        verbose_name=_("Date de création"),
    )

    def carte_primaire(self):
        """
        La carte primaire du responsable : la carte NFC de son compte, ou None.
        / The manager's primary card: their account's NFC card, or None.

        Une seule carte par compte est la règle (vérifiée à la liaison de la carte).
        Si d'anciennes données en ont deux, on prend la première : toutes ouvrent
        quand même la caisse (on remonte de la carte au compte).
        / One card per account is the rule; with old data, take the first one.
        """
        return CarteCashless.objects.filter(user=self.user).order_by("pk").first()

    def nom_affiche(self):
        """
        Nom affiché sur le bouton de la liste d'ouverture : prénom et nom, sinon l'email.
        / Name shown on the opening list button: first and last name, else the email.
        """
        prenom_et_nom = f"{self.user.first_name or ''} {self.user.last_name or ''}".strip()
        if prenom_et_nom:
            return prenom_et_nom
        return self.user.email

    def __str__(self):
        return self.nom_affiche()

    class Meta:
        ordering = ('user__first_name', 'user__last_name', 'user__email')
        verbose_name = _('Responsable de caisse')
        verbose_name_plural = _('Responsables de caisse')


def responsable_de_la_carte(carte):
    """
    Le responsable de caisse du compte lié à cette carte, ou None.
    / The cash register manager of the account linked to this card, or None.

    Une carte sans compte n'est jamais primaire.
    / A card without an account is never primary.
    """
    if carte is None or carte.user_id is None:
        return None
    return ResponsableCaisse.objects.filter(user_id=carte.user_id).first()


def responsables_choisissables_dans_la_liste():
    """
    Les responsables qu'on peut choisir sur l'écran d'ouverture, sans poser de carte.
    / The managers that can be picked on the opening screen, without a card.

    LOCALISATION : laboutik/models.py

    Sont exclus :
    - « Ouverture par carte NFC uniquement » (carte_nfc_obligatoire) ;
    - « Mode recharge » : la recharge crée de l'argent sur une carte, elle exige la
      carte primaire posée à l'ouverture.
    Lue par la liste ET par l'ouverture par la liste (laboutik/views.py) : les deux
    doivent dire la même chose, sinon un POST forcé ouvrirait ce que la liste cache.
    / Excludes "NFC card only" and "top-up mode". Read by the list AND the opening:
      they must agree, or a forced POST would open what the list hides.

    :return: QuerySet de ResponsableCaisse
    """
    return ResponsableCaisse.objects.select_related("user").filter(
        carte_nfc_obligatoire=False,
        mode_recharge=False,
    )


def carte_primaire_la_plus_ancienne_du_lieu():
    """
    La carte du plus ancien responsable qui a une carte, ou None.
    / The card of the oldest manager who has a card, or None.

    Sert de carte « qui signe » sur l'ancien Fedow quand personne d'autre ne peut :
    la tireuse (pas de caissier), ou une caisse ouverte sans carte par un
    responsable qui n'en a pas. Toujours la même, tant que la liste ne change pas.
    / Signing card on the old Fedow when nobody else can: the tap, or a register
    opened without a card by a manager who has none.
    """
    responsables_du_plus_ancien_au_plus_recent = ResponsableCaisse.objects.select_related(
        "user"
    ).order_by("datetime")
    for responsable in responsables_du_plus_ancien_au_plus_recent:
        carte_du_responsable = responsable.carte_primaire()
        if carte_du_responsable is not None:
            return carte_du_responsable
    return None


# --- Tables de restaurant ---
# / Restaurant tables

class CategorieTable(models.Model):
    """
    Categorie de table (salle, terrasse, bar, etc.).
    / Table category (indoor, terrace, bar, etc.).

    LOCALISATION : laboutik/models.py
    """
    name = models.CharField(
        max_length=200, unique=True,
        verbose_name=_("Name"),
        help_text=_("Category name (e.g. Indoor, Terrace, Bar)."),
    )
    icon = models.CharField(
        max_length=50, blank=True, null=True,
        verbose_name=_("Icon"),
        help_text=_("Icon name (e.g. Bootstrap Icons class)."),
    )

    def __str__(self):
        return self.name

    class Meta:
        ordering = ('name',)
        verbose_name = _('Table category')
        verbose_name_plural = _('Table categories')


class Table(models.Model):
    """
    Table de restaurant. Peut etre positionnee sur un plan de salle.
    / Restaurant table. Can be positioned on a floor plan.

    LOCALISATION : laboutik/models.py
    """
    uuid = models.UUIDField(
        primary_key=True, default=uuid_module.uuid4, editable=False, unique=True, db_index=True,
    )
    name = models.CharField(
        max_length=200, unique=True,
        verbose_name=_("Name"),
        help_text=_("Table name or number (e.g. Table 1, Bar 3)."),
    )
    categorie = models.ForeignKey(
        CategorieTable, on_delete=models.SET_NULL,
        blank=True, null=True,
        related_name='tables',
        verbose_name=_("Category"),
    )
    poids = models.SmallIntegerField(
        default=0,
        verbose_name=_("Display order"),
        help_text=_("Lower values are displayed first."),
    )

    # Statut de la table
    # / Table status
    LIBRE = 'L'
    OCCUPEE = 'O'
    SERVIE = 'S'
    STATUT_CHOICES = [
        (LIBRE, _('Free')),
        (OCCUPEE, _('Occupied')),
        (SERVIE, _('Served')),
    ]
    statut = models.CharField(
        max_length=1, choices=STATUT_CHOICES, default=LIBRE,
        verbose_name=_("Status"),
    )

    # Table temporaire (creee a la volee pour un service)
    # / Temporary table (created on the fly for a service)
    ephemere = models.BooleanField(
        default=False,
        verbose_name=_("Temporary"),
        help_text=_("Temporary table created for a single service."),
    )
    archive = models.BooleanField(
        default=False,
        verbose_name=_("Archived"),
    )

    # Position sur le plan de salle (pixels)
    # / Position on the floor plan (pixels)
    position_top = models.IntegerField(
        blank=True, null=True,
        verbose_name=_("Top position"),
        help_text=_("Vertical position in pixels on the floor plan."),
    )
    position_left = models.IntegerField(
        blank=True, null=True,
        verbose_name=_("Left position"),
        help_text=_("Horizontal position in pixels on the floor plan."),
    )

    def __str__(self):
        return self.name

    class Meta:
        ordering = ('poids', 'name')
        verbose_name = _('Table')
        verbose_name_plural = _('Tables')


# --- Cloture de caisse ---
# / Cash register closure

class ClotureCaisse(models.Model):
    """
    Rapport de cloture de caisse. GLOBAL au tenant (couvre tous les PV).
    Un rapport est cree a chaque fin de soiree/service.
    Les totaux sont en centimes (int).
    La ventilation par PV est dans rapport_json['ventilation_par_pv'].
    / Cash register closure report. GLOBAL to the tenant (covers all POS).
    A report is created at the end of each evening/service.
    All totals are in cents (int).
    Per-POS breakdown is in rapport_json['ventilation_par_pv'].

    LOCALISATION : laboutik/models.py
    """
    uuid = models.UUIDField(
        primary_key=True, default=uuid_module.uuid4, editable=False, unique=True, db_index=True,
    )

    # Point de vente depuis lequel la cloture a ete declenchee (informatif).
    # Nullable : la cloture couvre TOUT le tenant, pas un seul PV.
    # La ventilation par PV est dans rapport_json['ventilation_par_pv'].
    # / Point of sale from which the closure was triggered (informational).
    # Nullable: the closure covers the ENTIRE tenant, not a single POS.
    # Per-POS breakdown is in rapport_json['ventilation_par_pv'].
    point_de_vente = models.ForeignKey(
        PointDeVente, on_delete=models.SET_NULL,
        blank=True, null=True,
        related_name='clotures',
        verbose_name=_("Triggered from POS"),
        help_text=_(
            "Point de vente depuis lequel la cloture a ete declenchee (informatif). "
            "La cloture couvre tout le tenant. "
            "/ POS from which closure was triggered (informational). "
            "Closure covers the entire tenant."
        ),
    )

    # Responsable (caissier) qui a declenche la cloture
    # / Operator (cashier) who triggered the closure
    responsable = models.ForeignKey(
        TibilletUser, on_delete=models.SET_NULL,
        blank=True, null=True,
        related_name='clotures_caisse_lb',
        verbose_name=_("Operator"),
        help_text=_("Cashier who performed the closure."),
    )

    # Debut du service couvert par cette cloture
    # / Start of the service period covered by this closure
    datetime_ouverture = models.DateTimeField(
        verbose_name=_("Service start"),
        help_text=_("Start of the service period covered by this closure."),
    )

    # Moment de la cloture (explicite, pas auto_now_add)
    # / Closure timestamp (explicit, not auto_now_add)
    datetime_cloture = models.DateTimeField(
        default=timezone.now,
        verbose_name=_("Closure datetime"),
        help_text=_("Moment of the closure. Set explicitly, not auto_now_add."),
    )

    # Totaux par moyen de paiement — en centimes (ex: 50.10€ = 5010)
    # / Totals by payment method — in cents (e.g. 50.10€ = 5010)
    total_especes = models.IntegerField(
        default=0,
        verbose_name=_("Cash total (cents)"),
        help_text=_("Total cash amount in cents."),
    )
    total_carte_bancaire = models.IntegerField(
        default=0,
        verbose_name=_("Credit card total (cents)"),
        help_text=_("Total credit card amount in cents."),
    )
    total_cashless = models.IntegerField(
        default=0,
        verbose_name=_("Cashless total (cents)"),
        help_text=_("Total cashless/NFC amount in cents."),
    )
    # Le cheque a sa colonne au meme titre que les trois autres moyens : sans elle, les
    # lecteurs qui n'ont que les colonnes (export CSV, PDF de cloture, et surtout
    # l'archive fiscale LNE) ne peuvent pas le voir, et la somme des moyens ne
    # recompose plus le total general.
    # / Checks get their own column like the three other methods: without it, the
    #   readers that only have the columns (CSV, closure PDF, and above all the LNE tax
    #   archive) cannot see them, and the methods no longer sum to the grand total.
    total_cheque = models.IntegerField(
        default=0,
        verbose_name=_("Check total (cents)"),
        help_text=_("Total check amount in cents."),
    )
    total_general = models.IntegerField(
        default=0,
        verbose_name=_("Grand total (cents)"),
        help_text=_("Grand total in cents (cash + card + cashless + check)."),
    )

    nombre_transactions = models.IntegerField(
        default=0,
        verbose_name=_("Transaction count"),
        help_text=_("Number of LigneArticle records in this period."),
    )

    # --- Niveau de cloture (conformite LNE exigence 6) ---
    # J = journaliere (declenchee par le caissier)
    # M = mensuelle (automatique Celery Beat, agrege les J du mois)
    # A = annuelle (automatique Celery Beat, agrege les M de l'annee)
    # / Closure level (LNE compliance req. 6)
    JOURNALIERE = 'J'
    HEBDOMADAIRE = 'H'
    MENSUELLE = 'M'
    ANNUELLE = 'A'
    NIVEAU_CHOICES = [
        (JOURNALIERE, _('Daily')),
        (HEBDOMADAIRE, _('Weekly')),
        (MENSUELLE, _('Monthly')),
        (ANNUELLE, _('Annual')),
    ]
    niveau = models.CharField(
        max_length=1, choices=NIVEAU_CHOICES, default=JOURNALIERE,
        verbose_name=_("Closure level"),
        help_text=_(
            "J = journaliere (caissier), M = mensuelle (auto), A = annuelle (auto). "
            "/ J = daily (cashier), M = monthly (auto), A = annual (auto)."
        ),
    )

    # Numero sequentiel par niveau, sans trou (conformite LNE exigence 6)
    # Global au tenant — pas par PV (la cloture couvre tout le tenant).
    # / Sequential number per level, no gap (LNE compliance req. 6)
    # Global to the tenant — not per POS (closure covers the entire tenant).
    numero_sequentiel = models.PositiveIntegerField(
        default=0,
        verbose_name=_("Sequential number"),
        help_text=_(
            "Numero sequentiel par niveau de cloture. Sans trou. Global au tenant. "
            "/ Sequential number per closure level. No gap. Global to tenant."
        ),
    )

    # Total perpetuel snapshot au moment de la cloture (conformite LNE exigence 7)
    # / Perpetual total snapshot at closure time (LNE compliance req. 7)
    total_perpetuel = models.IntegerField(
        default=0,
        verbose_name=_("Perpetual total (cents)"),
        help_text=_(
            "Total cumule depuis la mise en service, snapshot au moment de cette cloture. "
            "/ Cumulative total since first use, snapshot at this closure time."
        ),
    )

    # Hash SHA-256 des LigneArticle couvertes (filet de securite)
    # / SHA-256 hash of covered LigneArticle (safety net)
    hash_lignes = models.CharField(
        max_length=64, blank=True, default='',
        verbose_name=_("Lines integrity hash"),
        help_text=_(
            "SHA-256 des LigneArticle couvertes. Filet de securite. "
            "/ SHA-256 of covered LigneArticle. Safety net."
        ),
    )

    # Detail complet du rapport (par categorie, produit, moyen de paiement, commandes)
    # / Full report detail (by category, product, payment method, orders)
    rapport_json = models.JSONField(
        default=dict, blank=True,
        verbose_name=_("JSON report"),
        help_text=_("Detailed report: par_categorie, par_produit, par_moyen_paiement, commandes."),
    )

    def __str__(self):
        return f"{self.point_de_vente.name} — {self.datetime_cloture}"

    class Meta:
        ordering = ('-datetime_cloture',)
        verbose_name = _('Cash register closure')
        verbose_name_plural = _('Cash register closures')


# --- Journal des impressions (conformite LNE exigence 9) ---
# Chaque impression physique ou electronique d'un justificatif est tracee.
# / Print audit log (LNE compliance req. 9).
# Every physical or electronic printing of a receipt is recorded.

class ImpressionLog(models.Model):
    """
    Journal d'audit des impressions de justificatifs (tickets de vente, clotures, billets).
    Chaque impression — y compris les duplicatas — est tracee de facon immutable.
    Requis par la certification LNE (exigence 9 : tracabilite des impressions).
    / Audit log for receipt printing (sale tickets, closures, event tickets).
    Every print — including duplicates — is recorded immutably.
    Required by LNE certification (req. 9: print traceability).

    LOCALISATION : laboutik/models.py
    """

    uuid = models.UUIDField(
        primary_key=True, default=uuid_module.uuid4, editable=False, unique=True, db_index=True,
    )

    # Horodatage de l'impression — pose automatiquement a la creation.
    # / Print timestamp — set automatically on creation.
    datetime = models.DateTimeField(
        auto_now_add=True,
        verbose_name=_("Print datetime"),
    )

    # Ligne d'article imprimee (nullable : pour les clotures ou billets sans LigneArticle)
    # / Printed article line (nullable: for closures or tickets without a LigneArticle)
    ligne_article = models.ForeignKey(
        'BaseBillet.LigneArticle',
        on_delete=models.PROTECT,
        blank=True, null=True,
        related_name='impressions',
        verbose_name=_("Article line"),
        help_text=_(
            "Ligne d'article concernee par cette impression. "
            "Null pour les clotures et billets. "
            "/ Article line for this print. Null for closures and tickets."
        ),
    )

    # UUID de transaction — regroupe plusieurs lignes d'un meme ticket de vente.
    # Un ticket multi-articles peut couvrir N LigneArticle avec le meme uuid_transaction.
    # / Transaction UUID — groups multiple lines of the same sale receipt.
    # A multi-article receipt may cover N LigneArticle with the same uuid_transaction.
    uuid_transaction = models.UUIDField(
        blank=True, null=True, db_index=True,
        verbose_name=_("Transaction UUID"),
        help_text=_(
            "Identifiant de transaction pour regrouper les lignes d'un meme ticket. "
            "/ Transaction identifier to group lines of the same receipt."
        ),
    )

    # Cloture unique du lieu associee (uniquement pour les tickets Z) : sert aussi a
    # reconnaitre un DUPLICATA (laboutik/printing/tasks.py, `imprimer_async`).
    # / The venue's single closure (Z tickets only); also used to detect a DUPLICATE.
    cloture = models.ForeignKey(
        'comptabilite.ClotureCaisse',
        on_delete=models.PROTECT,
        blank=True, null=True,
        related_name='impressions',
        verbose_name=_("Closure"),
        help_text=_(
            "Cloture de caisse concernee par cette impression. "
            "Null pour les tickets de vente et billets. "
            "/ Cash register closure for this print. Null for sale tickets and event tickets."
        ),
    )

    # Operateur qui a declenche l'impression (caissier connecte au moment de l'impression)
    # / Operator who triggered the print (cashier logged in at print time)
    operateur = models.ForeignKey(
        TibilletUser,
        on_delete=models.SET_NULL,
        blank=True, null=True,
        related_name='impressions',
        verbose_name=_("Operator"),
        help_text=_(
            "Caissier connecte au moment de l'impression. "
            "/ Cashier who triggered this print."
        ),
    )

    # Imprimante utilisee (peut etre nulle si impression electronique)
    # / Printer used (may be null for electronic receipts)
    printer = models.ForeignKey(
        Printer,
        on_delete=models.SET_NULL,
        blank=True, null=True,
        related_name='impressions',
        verbose_name=_("Printer"),
        help_text=_(
            "Imprimante physique utilisee pour cette impression. "
            "Null pour les emissions electroniques. "
            "/ Physical printer used for this print. Null for electronic receipts."
        ),
    )

    # Type de justificatif imprime
    # VENTE : ticket de vente (transaction POS)
    # CLOTURE : rapport de cloture de caisse
    # COMMANDE : bon de commande cuisine / bar
    # BILLET : billet d'entree evenement
    # / Type of receipt printed
    # VENTE: sale receipt (POS transaction)
    # CLOTURE: cash register closure report
    # COMMANDE: kitchen / bar order ticket
    # BILLET: event entry ticket
    VENTE = 'VENTE'
    CLOTURE = 'CLOT'
    COMMANDE = 'COMM'
    BILLET = 'BILL'
    TYPE_JUSTIFICATIF_CHOICES = [
        (VENTE, _('Sale receipt')),
        (CLOTURE, _('Closure report')),
        (COMMANDE, _('Order ticket')),
        (BILLET, _('Event ticket')),
    ]
    type_justificatif = models.CharField(
        max_length=10, choices=TYPE_JUSTIFICATIF_CHOICES, default=VENTE,
        verbose_name=_("Receipt type"),
        help_text=_(
            "Type de justificatif imprime : VENTE, CLOT, COMM ou BILL. "
            "/ Type of printed receipt: VENTE, CLOT, COMM or BILL."
        ),
    )

    # Duplicata : True si cette impression est une re-impression d'un justificatif deja emis.
    # Chaque duplicata doit etre mentionne sur le ticket (exigence LNE).
    # / Duplicate: True if this print is a re-print of an already-issued receipt.
    # Each duplicate must be mentioned on the ticket (LNE requirement).
    is_duplicata = models.BooleanField(
        default=False,
        verbose_name=_("Duplicate"),
        help_text=_(
            "Cocher si cette impression est un duplicata (re-impression). "
            "/ Check if this print is a duplicate (re-print)."
        ),
    )

    # Format d'emission : P = papier (imprimante thermique), E = electronique (email/PDF)
    # / Emission format: P = paper (thermal printer), E = electronic (email/PDF)
    PAPIER = 'P'
    ELECTRONIQUE = 'E'
    FORMAT_EMISSION_CHOICES = [
        (PAPIER, _('Paper')),
        (ELECTRONIQUE, _('Electronic')),
    ]
    format_emission = models.CharField(
        max_length=1, choices=FORMAT_EMISSION_CHOICES, default=PAPIER,
        verbose_name=_("Emission format"),
        help_text=_(
            "P = papier (imprimante thermique), E = electronique (email/PDF). "
            "/ P = paper (thermal printer), E = electronic (email/PDF)."
        ),
    )

    def __str__(self):
        duplicata_label = f" [{_('DUPLICATE')}]" if self.is_duplicata else ""
        return f"{self.get_type_justificatif_display()}{duplicata_label} — {self.datetime:%Y-%m-%d %H:%M}"

    class Meta:
        ordering = ('-datetime',)
        verbose_name = _('Print log')
        verbose_name_plural = _('Print logs')


# --- Correction de moyen de paiement ---
# Trace d'audit pour chaque correction de moyen de paiement sur une LigneArticle.
# Requis par la certification LNE (exigence 4 : pas de modification directe,
# seulement des operations tracees). La correction change le moyen de la ligne
# (l'empreinte par ligne ne correspond plus) ; ce modele garde l'ancien moyen, le
# nouveau, la raison et l'operateur. L'argent deplace est dans une vente CORRECTION,
# scellee dans la chaine des ventes (`laboutik/integrity.py` verifier_chaine_ventes).
# / Payment method correction audit trail (old and new method, reason, operator).
# The moved money is a CORRECTION sale, sealed in the sales chain.

class CorrectionPaiement(models.Model):
    """
    Trace d'audit immutable pour une correction de moyen de paiement.
    Chaque correction est enregistree avec l'ancien moyen, le nouveau moyen,
    la raison et l'operateur. Seules les corrections ESP <-> CB <-> CHQ sont
    autorisees. Les paiements NFC (cashless) ne peuvent pas etre corriges.
    / Immutable audit trail for a payment method correction.
    Only CASH <-> CC <-> CHECK corrections are allowed.
    NFC (cashless) payments cannot be corrected.

    LOCALISATION : laboutik/models.py
    """
    uuid = models.UUIDField(
        primary_key=True, default=uuid_module.uuid4, editable=False,
        unique=True, db_index=True,
    )

    # Ligne d'article concernee par la correction
    # / Article line affected by the correction
    ligne_article = models.ForeignKey(
        'BaseBillet.LigneArticle', on_delete=models.PROTECT,
        related_name='corrections',
        verbose_name=_("Article line"),
        help_text=_(
            "Ligne d'article dont le moyen de paiement a ete corrige. "
            "/ Article line whose payment method was corrected."
        ),
    )

    # Ancien moyen de paiement (code PaymentMethod, ex: 'CA', 'CC', 'CH')
    # / Previous payment method code
    ancien_moyen = models.CharField(
        max_length=10,
        verbose_name=_("Previous payment method"),
        help_text=_(
            "Code du moyen de paiement avant correction (ex: CA, CC, CH). "
            "/ Payment method code before correction."
        ),
    )

    # Nouveau moyen de paiement
    # / New payment method code
    nouveau_moyen = models.CharField(
        max_length=10,
        verbose_name=_("New payment method"),
        help_text=_(
            "Code du moyen de paiement apres correction. "
            "/ Payment method code after correction."
        ),
    )

    # Raison de la correction (obligatoire, conformite LNE)
    # / Correction reason (mandatory, LNE compliance)
    raison = models.TextField(
        verbose_name=_("Reason"),
        help_text=_(
            "Raison de la correction. Obligatoire pour la tracabilite. "
            "/ Correction reason. Mandatory for traceability."
        ),
    )

    # Operateur qui a effectue la correction
    # / Operator who performed the correction
    operateur = models.ForeignKey(
        TibilletUser, on_delete=models.SET_NULL,
        blank=True, null=True,
        related_name='corrections_paiement',
        verbose_name=_("Operator"),
        help_text=_(
            "Caissier qui a effectue la correction. "
            "/ Cashier who performed the correction."
        ),
    )

    # Horodatage de la correction
    # / Correction timestamp
    datetime = models.DateTimeField(
        auto_now_add=True,
        verbose_name=_("Correction date"),
    )

    def __str__(self):
        return f"{self.ancien_moyen} → {self.nouveau_moyen} ({self.datetime:%Y-%m-%d %H:%M})"

    class Meta:
        ordering = ('-datetime',)
        verbose_name = _('Payment correction')
        verbose_name_plural = _('Payment corrections')


# --- Sortie de caisse (retrait especes) ---
# Enregistre chaque retrait d'especes du tiroir-caisse avec une ventilation
# detaillee par coupure (billets et pieces). Le total est recalcule cote
# serveur pour eviter toute manipulation.
# / Cash withdrawal record.
# Records each cash withdrawal from the register with a detailed
# breakdown by denomination (bills and coins). Total is recalculated
# server-side to prevent manipulation.

class SortieCaisse(models.Model):
    """
    Sortie de caisse : retrait d'especes avec ventilation par coupure.
    Le montant total est recalcule cote serveur (ne jamais faire confiance
    au total envoye par le client).
    / Cash withdrawal with breakdown by denomination.
    Total amount is recalculated server-side.

    LOCALISATION : laboutik/models.py
    """
    uuid = models.UUIDField(
        primary_key=True, default=uuid_module.uuid4, editable=False,
        unique=True, db_index=True,
    )

    # Point de vente depuis lequel le retrait est effectue
    # / Point of sale from which the withdrawal is made
    point_de_vente = models.ForeignKey(
        'laboutik.PointDeVente', on_delete=models.PROTECT,
        related_name='sorties_caisse',
        verbose_name=_("Point of sale"),
        help_text=_(
            "Point de vente depuis lequel le retrait d'especes est effectue. "
            "/ Point of sale from which cash is withdrawn."
        ),
    )

    # Operateur qui a effectue le retrait
    # / Operator who performed the withdrawal
    operateur = models.ForeignKey(
        TibilletUser, on_delete=models.SET_NULL,
        blank=True, null=True,
        related_name='sorties_caisse',
        verbose_name=_("Operator"),
        help_text=_(
            "Caissier qui a effectue le retrait d'especes. "
            "/ Cashier who performed the cash withdrawal."
        ),
    )

    # Horodatage du retrait
    # / Withdrawal timestamp
    datetime = models.DateTimeField(
        auto_now_add=True,
        verbose_name=_("Withdrawal date"),
    )

    # Montant total retire en centimes (recalcule cote serveur)
    # / Total amount withdrawn in cents (recalculated server-side)
    montant_total = models.IntegerField(
        verbose_name=_("Total amount (cents)"),
        help_text=_(
            "Montant total retire en centimes. Recalcule cote serveur. "
            "/ Total withdrawn amount in cents. Recalculated server-side."
        ),
    )

    # Ventilation par coupure : cle = valeur de la coupure en centimes,
    # valeur = nombre de coupures de ce type.
    # Exemple : {"50000": 1, "20000": 2, "500": 3} = 1x500€ + 2x200€ + 3x5€
    # / Breakdown by denomination: key = denomination value in cents,
    # value = number of that denomination.
    ventilation = models.JSONField(
        default=dict,
        verbose_name=_("Denomination breakdown"),
        help_text=_(
            "Ventilation par coupure. Cle = valeur en centimes, valeur = quantite. "
            "/ Denomination breakdown. Key = value in cents, value = quantity."
        ),
    )

    # Note libre (optionnelle)
    # / Optional note
    note = models.TextField(
        blank=True, default='',
        verbose_name=_("Note"),
        help_text=_(
            "Note libre sur le retrait d'especes. "
            "/ Optional note about the cash withdrawal."
        ),
    )

    def __str__(self):
        montant_euros = self.montant_total / 100
        return f"{montant_euros:.2f} € ({self.datetime:%Y-%m-%d %H:%M})"

    class Meta:
        ordering = ('-datetime',)
        verbose_name = _('Cash withdrawal')
        verbose_name_plural = _('Cash withdrawals')


# --- Journal des operations techniques ---
# Piste d'audit immutable pour les operations techniques (archivage,
# verification d'integrite, export fiscal). Chaine HMAC-SHA256.
# / Immutable audit trail for technical operations (archiving,
# integrity verification, fiscal export). HMAC-SHA256 chained.

class JournalOperation(models.Model):
    """
    Journal des operations techniques : archivage, verification, export fiscal.
    Chaque entree est immutable et chainee par HMAC-SHA256.
    / Technical operations log: archiving, verification, fiscal export.
    Each entry is immutable and chained via HMAC-SHA256.

    LOCALISATION : laboutik/models.py
    """

    # Types d'operation possibles
    # / Possible operation types
    ARCHIVAGE = 'ARCHIVAGE'
    VERIFICATION = 'VERIFICATION'
    EXPORT_FISCAL = 'EXPORT_FISCAL'
    TYPE_CHOICES = [
        (ARCHIVAGE, _('Archiving')),
        (VERIFICATION, _('Verification')),
        (EXPORT_FISCAL, _('Fiscal export')),
    ]

    uuid = models.UUIDField(
        primary_key=True, default=uuid_module.uuid4, editable=False,
        unique=True, db_index=True,
    )

    # Type d'operation technique
    # / Type of technical operation
    type_operation = models.CharField(
        max_length=20,
        choices=TYPE_CHOICES,
        verbose_name=_("Operation type"),
        help_text=_(
            "Type d'operation technique (archivage, verification, export fiscal). "
            "/ Type of technical operation (archiving, verification, fiscal export)."
        ),
    )

    # Horodatage de l'operation
    # / Operation timestamp
    datetime = models.DateTimeField(
        auto_now_add=True,
        verbose_name=_("Operation date"),
    )

    # Operateur qui a declenche l'operation
    # / Operator who triggered the operation
    operateur = models.ForeignKey(
        TibilletUser, on_delete=models.SET_NULL,
        blank=True, null=True,
        related_name='operations_journal',
        verbose_name=_("Operator"),
        help_text=_(
            "Utilisateur qui a declenche l'operation technique. "
            "/ User who triggered the technical operation."
        ),
    )

    # Details de l'operation (format libre JSON)
    # / Operation details (free-form JSON)
    details = models.JSONField(
        default=dict,
        verbose_name=_("Details"),
        help_text=_(
            "Details de l'operation au format JSON. "
            "/ Operation details in JSON format."
        ),
    )

    # Hash HMAC-SHA256 pour la chaine d'integrite
    # / HMAC-SHA256 hash for integrity chain
    hmac_hash = models.CharField(
        max_length=64,
        blank=True, default='',
        verbose_name=_("HMAC hash"),
        help_text=_(
            "Hash HMAC-SHA256 pour la verification d'integrite. "
            "/ HMAC-SHA256 hash for integrity verification."
        ),
    )

    def __str__(self):
        return f"{self.get_type_operation_display()} ({self.datetime:%Y-%m-%d %H:%M})"

    class Meta:
        ordering = ('datetime',)
        verbose_name = _('Operation log')
        verbose_name_plural = _('Operation logs')


# --- Historique du fond de caisse ---
# Trace immutable de chaque changement de fond de caisse (montant initial
# dans le tiroir-caisse). Enregistre l'ancien et le nouveau montant en
# centimes, avec l'operateur et la raison du changement.
# / Immutable trace of each cash float change (initial amount in the
# cash register drawer). Records old and new amounts in cents, with
# operator and reason for the change.

class HistoriqueFondDeCaisse(models.Model):
    """
    Historique du fond de caisse : trace chaque modification du montant
    initial present dans le tiroir-caisse.
    / Cash float history: traces each change to the initial amount
    in the cash register drawer.

    LOCALISATION : laboutik/models.py
    """

    uuid = models.UUIDField(
        primary_key=True, default=uuid_module.uuid4, editable=False,
        unique=True, db_index=True,
    )

    # Point de vente concerne
    # / Concerned point of sale
    point_de_vente = models.ForeignKey(
        'laboutik.PointDeVente', on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='historique_fond_de_caisse',
        verbose_name=_("Point of sale"),
        help_text=_(
            "Point de vente dont le fond de caisse a ete modifie. "
            "/ Point of sale whose cash float was modified."
        ),
    )

    # Operateur qui a modifie le fond de caisse
    # / Operator who modified the cash float
    operateur = models.ForeignKey(
        TibilletUser, on_delete=models.SET_NULL,
        blank=True, null=True,
        related_name='historique_fond_de_caisse',
        verbose_name=_("Operator"),
        help_text=_(
            "Utilisateur qui a modifie le fond de caisse. "
            "/ User who modified the cash float."
        ),
    )

    # Horodatage de la modification
    # / Modification timestamp
    datetime = models.DateTimeField(
        auto_now_add=True,
        verbose_name=_("Modification date"),
    )

    # Ancien montant du fond de caisse en centimes
    # / Previous cash float amount in cents
    ancien_montant = models.IntegerField(
        verbose_name=_("Previous amount (cents)"),
        help_text=_(
            "Ancien montant du fond de caisse en centimes. "
            "/ Previous cash float amount in cents."
        ),
    )

    # Nouveau montant du fond de caisse en centimes
    # / New cash float amount in cents
    nouveau_montant = models.IntegerField(
        verbose_name=_("New amount (cents)"),
        help_text=_(
            "Nouveau montant du fond de caisse en centimes. "
            "/ New cash float amount in cents."
        ),
    )

    # Raison du changement (optionnelle)
    # / Reason for the change (optional)
    raison = models.TextField(
        blank=True, default='',
        verbose_name=_("Reason"),
        help_text=_(
            "Raison du changement de fond de caisse. "
            "/ Reason for the cash float change."
        ),
    )

    def __str__(self):
        ancien_euros = self.ancien_montant / 100
        nouveau_euros = self.nouveau_montant / 100
        return f"{ancien_euros:.2f} € → {nouveau_euros:.2f} € ({self.datetime:%Y-%m-%d %H:%M})"

    class Meta:
        ordering = ('-datetime',)
        verbose_name = _('Cash float history')
        verbose_name_plural = _('Cash float histories')


# --- Compte comptable (Plan Comptable General / PCG) ---
# Represente un compte du plan comptable associe au tenant.
# Utilise pour l'export FEC et CSV comptable : chaque categorie de produit
# pointe vers un compte de vente (classe 7), et chaque moyen de paiement
# pointe vers un compte de tresorerie (classe 5).
#
# Rappel des classes PCG :
#   4xx = comptes de tiers (clients, fournisseurs)
#   5xx = comptes de tresorerie (banque, caisse)
#   6xx = comptes de charges (achats, frais)
#   7xx = comptes de produits / ventes (recettes)
#
# / PCG (French Chart of Accounts) entry.
# Used for FEC and CSV accounting export: each product category
# points to a sales account (class 7), and each payment method
# points to a treasury account (class 5).
#
# PCG class reminder:
#   4xx = third-party accounts (customers, suppliers)
#   5xx = treasury accounts (bank, cash register)
#   6xx = expense accounts (purchases, fees)
#   7xx = revenue / sales accounts (income)

class CompteComptable(models.Model):
    """
    Compte du Plan Comptable General (PCG) associe au tenant.
    Exemples : 707000 (Ventes de marchandises), 530000 (Caisse),
    445711 (TVA collectee 20 %).
    / PCG (French Chart of Accounts) entry for this tenant.
    Examples: 707000 (Merchandise sales), 530000 (Cash register),
    445711 (Collected VAT 20 %).

    LOCALISATION : laboutik/models.py
    """

    # --- Natures de compte ---
    # Determine la classe comptable du compte.
    # / Account nature — determines the accounting class.
    VENTE = 'VENTE'
    TVA = 'TVA'
    TRESORERIE = 'TRESORERIE'
    TIERS = 'TIERS'
    CHARGE = 'CHARGE'
    PRODUIT_EXCEPTIONNEL = 'PRODUIT_EXCEPTIONNEL'
    SPECIAL = 'SPECIAL'
    NATURE_CHOICES = [
        (VENTE, _('Sales (class 7)')),
        (TVA, _('VAT (class 4457)')),
        (TRESORERIE, _('Treasury (class 5)')),
        (TIERS, _('Third-party (class 4)')),
        (CHARGE, _('Expense (class 6)')),
        (PRODUIT_EXCEPTIONNEL, _('Exceptional income (class 77)')),
        (SPECIAL, _('Special')),
    ]

    uuid = models.UUIDField(
        primary_key=True, default=uuid_module.uuid4, editable=False,
        unique=True, db_index=True,
    )

    # Numero du compte PCG, ex: "707000", "530000". UNIQUE dans le lieu : le chargeur
    # du plan par defaut (laboutik/plan_comptable.py) retrouve ses comptes par numero.
    # / PCG account number. UNIQUE in the venue: the default plan loader looks its
    # accounts up by number.
    numero_de_compte = models.CharField(
        max_length=20,
        unique=True,
        verbose_name=_("Account number"),
        help_text=_(
            "Numero du compte PCG (ex: 707000). "
            "/ PCG account number (e.g. 707000)."
        ),
    )

    # Libelle du compte, ex: "Ventes de marchandises"
    # / Account label, e.g. "Merchandise sales"
    libelle_du_compte = models.CharField(
        max_length=200,
        verbose_name=_("Account label"),
        help_text=_(
            "Libelle descriptif du compte (ex: Ventes de marchandises). "
            "/ Descriptive account label (e.g. Merchandise sales)."
        ),
    )

    # Nature du compte : vente, TVA, tresorerie, tiers, charge, etc.
    # / Account nature: sales, VAT, treasury, third-party, expense, etc.
    nature_du_compte = models.CharField(
        max_length=30,
        choices=NATURE_CHOICES,
        verbose_name=_("Account nature"),
        help_text=_(
            "Nature du compte : VENTE (classe 7), TVA (4457), TRESORERIE (5), etc. "
            "/ Account nature: SALES (class 7), VAT (4457), TREASURY (5), etc."
        ),
    )

    # Taux de TVA applicable (uniquement pour les comptes VENTE et TVA).
    # Null pour les comptes de tresorerie, tiers, charges, etc.
    # / Applicable VAT rate (only for SALES and VAT accounts).
    # Null for treasury, third-party, expense accounts, etc.
    taux_de_tva = models.DecimalField(
        max_digits=5, decimal_places=2,
        null=True, blank=True,
        verbose_name=_("VAT rate (%)"),
        help_text=_(
            "Taux de TVA en pourcentage (ex: 20.00, 10.00, 5.50). "
            "Renseigner uniquement pour les comptes VENTE et TVA. "
            "/ VAT rate as percentage (e.g. 20.00, 10.00, 5.50). "
            "Only fill for SALES and VAT accounts."
        ),
    )

    # Indique si le compte est actif (utilisable dans les mappings)
    # / Whether the account is active (usable in mappings)
    est_actif = models.BooleanField(
        default=True,
        verbose_name=_("Active"),
        help_text=_(
            "Decocher pour desactiver le compte sans le supprimer. "
            "/ Uncheck to deactivate the account without deleting it."
        ),
    )

    def __str__(self):
        return f"{self.numero_de_compte} — {self.libelle_du_compte}"

    class Meta:
        ordering = ['numero_de_compte']
        verbose_name = _('Accounting code')
        verbose_name_plural = _('Accounting codes')


# --- Mapping moyen de paiement → compte de tresorerie ---
# Associe chaque code de moyen de paiement (CA, CC, CH, etc.) a un compte
# de tresorerie du PCG. Utilise pour l'export comptable.
#
# Si `compte_de_tresorerie` est null, le moyen de paiement est IGNORE
# dans l'export. C'est le cas par defaut pour les paiements cashless NFC :
# l'encaissement reel a eu lieu au moment de la recharge (top-up), donc
# la vente NFC ne genere pas d'ecriture de tresorerie supplementaire.
#
# / Maps each payment method code (CA, CC, CH, etc.) to a PCG
# treasury account. Used for accounting export.
#
# If `compte_de_tresorerie` is null, the payment method is IGNORED
# in the export. This is the default for cashless NFC payments:
# the actual cash collection happened at top-up time, so the NFC
# sale does not generate an additional treasury entry.

class MappingMoyenDePaiement(models.Model):
    """
    Mapping entre un code de moyen de paiement (PaymentMethod) et un
    compte de tresorerie du PCG.
    Exemple : CA → 5311000 (Caisse), CC → 5121000 (Banque carte).
    Si compte_de_tresorerie est null, le moyen est ignore dans l'export
    (cas des paiements NFC cashless, deja encaisses a la recharge).
    / Maps a PaymentMethod code to a PCG treasury account.
    Example: CA → 5311000 (Cash register), CC → 5121000 (Card bank).
    If compte_de_tresorerie is null, the method is ignored in export
    (case of NFC cashless payments, already collected at top-up).

    LOCALISATION : laboutik/models.py
    """

    uuid = models.UUIDField(
        primary_key=True, default=uuid_module.uuid4, editable=False,
        unique=True, db_index=True,
    )

    # Code du moyen de paiement (unique par tenant).
    # Correspond aux codes de PaymentMethod : CA, CC, CH, etc.
    # / Payment method code (unique per tenant).
    # Matches PaymentMethod codes: CA, CC, CH, etc.
    moyen_de_paiement = models.CharField(
        max_length=10,
        unique=True,
        verbose_name=_("Payment method code"),
        help_text=_(
            "Code du moyen de paiement (ex: CA = especes, CC = carte bancaire, "
            "CH = cheque). Doit correspondre aux codes PaymentMethod. "
            "/ Payment method code (e.g. CA = cash, CC = credit card, "
            "CH = check). Must match PaymentMethod codes."
        ),
    )

    # Libelle lisible du moyen de paiement
    # / Human-readable payment method label
    libelle_moyen = models.CharField(
        max_length=100,
        verbose_name=_("Payment method label"),
        help_text=_(
            "Libelle lisible (ex: Especes, Carte bancaire, Cheque). "
            "/ Readable label (e.g. Cash, Credit card, Check)."
        ),
    )

    # Compte de tresorerie associe (nullable : null = ignore dans l'export).
    # Voir commentaire de classe pour l'explication du null (cas NFC cashless).
    # / Associated treasury account (nullable: null = ignored in export).
    # See class comment for null explanation (NFC cashless case).
    compte_de_tresorerie = models.ForeignKey(
        CompteComptable, on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='moyens_de_paiement',
        verbose_name=_("Treasury account"),
        help_text=_(
            "Compte de tresorerie PCG associe (ex: 5311000 pour especes). "
            "Laisser vide pour ignorer ce moyen dans l'export comptable "
            "(ex: paiements NFC cashless, deja encaisses a la recharge). "
            "/ PCG treasury account (e.g. 5311000 for cash). "
            "Leave blank to ignore this method in accounting export "
            "(e.g. NFC cashless payments, already collected at top-up)."
        ),
    )

    def __str__(self):
        return f"{self.libelle_moyen} → {self.compte_de_tresorerie or '(ignored)'}"

    class Meta:
        ordering = ['moyen_de_paiement']
        verbose_name = _('Payment method mapping')
        verbose_name_plural = _('Payment method mappings')


class MappingMonnaie(models.Model):
    """
    Le compte comptable d'une monnaie (un compte par monnaie).
    / The accounting account of a currency (one account per currency).

    LOCALISATION : laboutik/models.py

    Un règlement dans cette monnaie est écrit sur ce compte, avant le compte de son
    moyen de paiement (laboutik/plan_comptable.py, `compte_pour_reglement`). Le FED
    (ses deux uuid) est relié au 467000 par le chargeur du plan.
    / A payment in this currency goes to this account, before its payment method's.

    `asset_uuid` n'a PAS de clé étrangère : la monnaie vit dans `fedow_core.Asset` OU
    dans `fedow_public.AssetFedowPublic` (ancien Fedow).
    / No foreign key: the currency lives in fedow_core.Asset OR fedow_public.AssetFedowPublic.
    """

    uuid = models.UUIDField(
        primary_key=True, default=uuid_module.uuid4, editable=False,
        unique=True, db_index=True,
    )

    asset_uuid = models.UUIDField(
        unique=True,
        verbose_name=_("Monnaie (uuid)"),
        help_text=_(
            "Identifiant de la monnaie (fedow_core ou ancien Fedow)."
        ),
    )

    # PROTECT : un compte qui porte une monnaie ne se supprime pas en silence.
    # / PROTECT: an account carrying a currency is not deleted silently.
    compte_de_tresorerie = models.ForeignKey(
        CompteComptable, on_delete=models.PROTECT,
        related_name='monnaies',
        verbose_name=_("Compte de la monnaie"),
    )

    def __str__(self):
        return f"{self.asset_uuid} → {self.compte_de_tresorerie}"

    class Meta:
        ordering = ['asset_uuid']
        verbose_name = _('Compte d\'une monnaie')
        verbose_name_plural = _('Comptes des monnaies')
