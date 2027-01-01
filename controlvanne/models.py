"""
Modeles du module tireuse connectee (controlvanne).
/ Models for the connected tap module (controlvanne).

LOCALISATION : controlvanne/models.py

Modeles definis ici :
- TireuseBec : une tireuse physique avec son etat (en service / rincage / maintenance),
  son fut, son debitmetre (modele et facteur), son point de vente
- CaracteristiqueDuFut : un texte affiche en pastille sur l'ecran de la tireuse
- RfidSession : session de service d'un liquide (de la pose a la depose de la carte NFC),
  avec son mode (client / offert / rincage / etalonnage)
- HistoriqueTireuse : proxy RfidSession pour les debits par tireuse
- HistoriqueCarte : proxy RfidSession pour les mouvements par carte

Dependances externes :
- QrcodeCashless.CarteCashless : carte NFC physique (SHARED_APPS)
- BaseBillet.Product : produit unifie (categorie_article='U' pour les futs)
- BaseBillet.LigneArticle : ligne de vente POS
- laboutik.PointDeVente : point de vente physique ou virtuel
- discovery.PairingDevice : appareil en attente d'appairage
- inventaire.Stock : stock d'un produit (OneToOne Product)
"""

import logging
from uuid import uuid4
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from rest_framework_api_key.models import AbstractAPIKey

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────
# TireuseAPIKey — clé API dédiée aux Raspberry Pi des tireuses
# / TireuseAPIKey — API key dedicated to tap Raspberry Pi devices
# ──────────────────────────────────────────────────────────────────────


class TireuseAPIKey(AbstractAPIKey):
    """
    Clé API dédiée aux tireuses connectées (controlvanne).
    Même pattern que LaBoutikAPIKey mais pour les tireuses.
    Créée par discovery lors de l'appairage d'un Pi.
    / API key dedicated to connected taps (controlvanne).
    Same pattern as LaBoutikAPIKey but for taps.
    Created by discovery when pairing a Pi.
    LOCALISATION : controlvanne/models.py
    """

    # Le compte du terminal auquel cette cle appartient.
    #
    # Sans ce lien, revoquer une tireuse etait impossible : on ne savait pas quelle cle
    # appartenait a quel appareil. Desormais l'action « Revoquer le terminal » de l'admin
    # coupe les DEUX acces — le compte (is_active) et la cle (revoked) — pour une tireuse
    # comme pour une caisse.
    #
    # Les deux systemes de cles restent SEPARES (TireuseAPIKey / LaBoutikAPIKey) : les
    # permissions de controlvanne s'appuient dessus, et les fusionner elargirait la surface
    # d'attaque sans rien apporter.
    #
    # Nullable : les cles creees avant cette version n'ont pas de compte.
    # / The terminal account this key belongs to. Without it, revoking a tap was impossible.
    # The two key systems stay SEPARATE on purpose. Nullable for keys created before.
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="tireuse_api_key",
        null=True, blank=True,
        verbose_name=_("Compte du terminal"),
    )

    class Meta:
        ordering = ("-created",)
        verbose_name = _("Tap API Key")
        verbose_name_plural = _("Tap API Keys")


# ──────────────────────────────────────────────────────────────────────
# TireuseBec — tireuse physique
# ──────────────────────────────────────────────────────────────────────


class TireuseBec(models.Model):
    """
    Une tireuse physique (un bec) avec son fut actif, son debitmetre, et son POS.
    / A physical tap (one spout) with its active keg, flow meter, and POS.
    LOCALISATION : controlvanne/models.py
    """

    # --- Etat de la tireuse ---
    # Un seul selecteur decide de ce que fait une carte posee.
    # - En service : la carte client paie ; la carte gerant se sert en offert
    #   (ou etalonne si une demande d'etalonnage est active).
    # - Rincage : la carte client est refusee ; la carte gerant ouvre la vanne,
    #   rien n'est compte (ni fut, ni vente, ni stock).
    # - Maintenance : toutes les cartes sont refusees.
    # / One selector decides what a card does: in service, rinse, maintenance.
    EN_SERVICE = "EN_SERVICE"
    RINCAGE = "RINCAGE"
    MAINTENANCE = "MAINTENANCE"
    ETATS = [
        (EN_SERVICE, _("En service")),
        (RINCAGE, _("Rinçage")),
        (MAINTENANCE, _("Maintenance")),
    ]

    uuid = models.UUIDField(default=uuid4, primary_key=True, editable=False)

    nom_tireuse = models.CharField(
        max_length=50,
        unique=True,
        verbose_name=_("Tap name"),
        help_text=_("Display name: e.g. 'Beer', 'Soft drink'"),
    )
    etat = models.CharField(
        max_length=12,
        choices=ETATS,
        default=EN_SERVICE,
        verbose_name=_("État"),
    )
    notes = models.CharField(
        max_length=200,
        blank=True,
        verbose_name=_("Notes"),
    )

    # --- Relations ---

    point_de_vente = models.OneToOneField(
        "laboutik.PointDeVente",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tireuse",
        verbose_name=_("Point of sale"),
        help_text=_("POS linked to this tap (auto-created or manually assigned)."),
    )

    fut_actif = models.ForeignKey(
        "BaseBillet.FutProduct",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tireuses_actives",
        verbose_name=_("Active keg"),
        limit_choices_to={"categorie_article": "U"},
        help_text=_("Product of type FUT currently on this tap."),
    )

    # --- Débitmètre de la tireuse ---
    # Chaque tireuse a son propre capteur, avec son propre écart : le facteur de
    # calibration est donc rangé sur la tireuse. Le Pi le reçoit au démarrage
    # (ping) et à chaque badge (authorize). La page de calibration le corrige.
    # / Each tap has its own sensor and its own error: the calibration factor
    # lives on the tap. The Pi gets it on ping and on every authorize.
    flow_meter_model = models.CharField(
        max_length=100,
        blank=True,
        verbose_name=_("Flow meter"),
        help_text=_("Flow meter model (e.g. YF-S201, FS300A)"),
    )
    flow_calibration_factor = models.FloatField(
        default=6.5,
        verbose_name=_("Calibration factor"),
        help_text=_("Calibration factor (Hz per L/min) — 1 L = factor × 60 pulses"),
    )

    # Le Raspberry Pi qui pilote cette tireuse.
    #
    # C'est le MEME modele Terminal que les caisses et les bornes : un appareil, avec son
    # compte, sa cle d'API et ses capacites materielles. Une tireuse se revoque donc comme
    # n'importe quel autre terminal.
    #
    # POSE DES LA CREATION de la tireuse, par le signal post_save — PAS a l'appairage.
    # Le terminal nait donc « en attente », avec un code PIN. Il devient appaire quand un
    # Pi reclame ce code (`terminal.est_appaire()`).
    #
    # LA TIREUSE ET SON PI SONT DEUX CHOSES DIFFERENTES, et c'est le point important :
    # la tireuse porte le metier (fut, prix, historique des services), le terminal porte le
    # materiel. Un Pi qui grille se remplace sans rien emporter — on regenere un code PIN
    # sur le meme terminal, et la tireuse garde tout.
    # / The Raspberry Pi driving this tap. Set AT CREATION by the post_save signal, NOT at
    # pairing time. The tap holds the business (keg, price, history); the terminal holds the
    # hardware, and hardware is disposable.
    terminal = models.OneToOneField(
        "laboutik.Terminal",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tireuse",
        verbose_name=_("Terminal (Raspberry Pi)"),
        help_text=_("Le Raspberry Pi qui pilote cette tireuse."),
    )

    # Adresses du Raspberry Pi, relevées à chaque « ping » (démarrage du Pi).
    # Écrites par la vue ping (viewsets.py), jamais par l'admin.
    # - ip_locale : l'adresse du Pi sur le réseau du lieu, envoyée par le Pi.
    #   Sert à s'y connecter en SSH.
    # - ip_publique : l'adresse vue par le serveur (sortie de la box ou 4G).
    #   C'est l'adresse client du journal d'accès de Traefik.
    # / Pi addresses, recorded on each ping (Pi startup). Written by the ping view.
    ip_locale = models.GenericIPAddressField(
        null=True,
        blank=True,
        verbose_name=_("Adresse IP locale du Pi"),
        help_text=_("Adresse du Raspberry Pi sur le réseau du lieu, envoyée au démarrage."),
    )
    ip_publique = models.GenericIPAddressField(
        null=True,
        blank=True,
        verbose_name=_("Adresse IP publique du Pi"),
        help_text=_("Adresse vue par le serveur (box ou 4G), relevée au démarrage du Pi."),
    )
    dernier_ping = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("Dernier démarrage du Pi"),
        help_text=_("Heure du dernier « ping » reçu du Raspberry Pi."),
    )

    # --- Volume / jauge ---

    reservoir_illimite = models.BooleanField(
        default=True,
        verbose_name=_("Unlimited reservoir"),
        help_text=_("If checked, the empty-keg check is bypassed (no volume tracking)."),
    )
    reservoir_ml = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name=_("Remaining volume"),
        help_text=_("Current volume in ml (decremented in real time). Ignored if unlimited."),
    )
    # --- Demande d'etalonnage ---
    # Ecrite par le bouton 25 / 33 / 50 cl de la page /controlvanne/kiosk/.
    # Une demande est active pendant 15 minutes (voir etat_ecran.etat_d_etalonnage).
    # La carte gerant posee ensuite sert cette dose, puis le gerant saisit le
    # volume lu sur le verre doseur.
    # / Calibration request, active for 15 minutes.
    etalonnage_demande_ml = models.PositiveIntegerField(
        null=True,
        blank=True,
        editable=False,
        verbose_name=_("Dose d'étalonnage demandée (ml)"),
    )
    etalonnage_demande_le = models.DateTimeField(
        null=True,
        blank=True,
        editable=False,
        verbose_name=_("Étalonnage demandé le"),
    )

    # --- Proprietes calculees ---

    @property
    def liquid_label(self) -> str:
        """Nom du liquide affiche sur le kiosk.
        Deduit du fut actif ; retourne 'Liquide' si aucun fut n'est assigne.
        / Liquid name displayed on the kiosk.
        Derived from the active keg; returns 'Liquide' if none assigned."""
        if self.fut_actif:
            return self.fut_actif.name
        # gettext (pas gettext_lazy) : ce texte part en JSON sur le WebSocket
        # / gettext (not lazy): this text is sent as JSON over the WebSocket
        from django.utils.translation import gettext

        return gettext("Liquide")

    @property
    def prix_litre(self) -> Decimal:
        """Prix au litre depuis le premier Price poids_mesure du fut actif.
        Retourne Decimal('0.00') si aucun prix n'est trouve.
        / Per-liter price from the first poids_mesure Price of the active keg.
        Returns Decimal('0.00') if no price found."""
        if self.fut_actif:
            # Tarif en euros seulement : la tireuse ne facture pas en points.
            # / Euro price only: the tap never bills in points.
            price = self.fut_actif.prices.filter(
                poids_mesure=True, asset__isnull=True, archived=False
            ).first()
            if price and price.prix:
                return price.prix
        return Decimal("0.00")

    @property
    def prix_verre_25cl(self) -> Decimal:
        """Prix d'un verre de 25 cl, pour l'écran de la tireuse.
        Django n'a pas de filtre de multiplication dans les templates.
        / Price of a 25 cl glass, for the tap screen.
        Django templates have no multiplication filter."""
        return self.prix_litre * Decimal("0.25")

    @property
    def prix_pinte_50cl(self) -> Decimal:
        """Prix d'une pinte de 50 cl, pour la liste de prix de l'écran.
        / Price of a 50 cl pint, for the screen price list."""
        return self.prix_litre * Decimal("0.5")

    @property
    def reservoir_max_ml(self) -> float:
        """Volume de reference (fut plein) en ml, pour calcul du % jauge.
        Lit la quantite initiale depuis le Stock inventaire du fut actif.
        / Reference volume (full keg) in ml, for gauge % calculation.
        Reads initial quantity from the active keg's inventory Stock."""
        if self.fut_actif:
            try:
                from inventaire.models import Stock

                # Stock non suivi (actif=False) : même repli qu'un fût sans stock
                # / Untracked stock: same fallback as a keg without stock
                stock = Stock.objects.filter(
                    product=self.fut_actif, actif=True
                ).first()
                if stock and stock.quantite > 0:
                    # Stock en centilitres → conversion en ml
                    # / Stock in centiliters → convert to ml
                    return float(stock.quantite) * 10
            except Exception:
                # Jauge approximative plutôt qu'une erreur sur l'écran, mais tracée
                # / Approximate gauge rather than a screen error, but logged
                logger.warning(
                    f"Volume max du réservoir illisible pour la tireuse {self.pk}",
                    exc_info=True,
                )
        return float(self.reservoir_ml) if self.reservoir_ml else 1.0

    class Meta:
        verbose_name = _("Tap")
        verbose_name_plural = _("Taps")

    def __str__(self):
        return self.nom_tireuse


# ──────────────────────────────────────────────────────────────────────
# CaracteristiqueDuFut — pastilles de l'écran de la tireuse
# / CaracteristiqueDuFut — chips on the tap screen
# ──────────────────────────────────────────────────────────────────────


class CaracteristiqueDuFut(models.Model):
    """
    Un texte court qui décrit la boisson d'un fût : « Blanche », « 4,4° », « IBU 25 ».
    Un fût a autant de textes que le lieu le souhaite.
    / A short text describing a keg's drink. A keg has as many as the venue wants.

    LOCALISATION : controlvanne/models.py

    Saisi dans la fiche du fût (CaracteristiqueDuFutInline, Administration/admin/products.py).
    Affiché en pastille sur le kiosk (controlvanne/partial/biere_pastilles.html).
    / Entered in the keg admin form, shown as a chip on the kiosk.
    """

    uuid = models.UUIDField(default=uuid4, primary_key=True, editable=False)

    # Le lien vise Product, la vraie table. FutProduct est un modèle proxy.
    # / Points to Product, the real table. FutProduct is a proxy model.
    fut = models.ForeignKey(
        "BaseBillet.Product",
        on_delete=models.CASCADE,
        related_name="caracteristiques_du_fut",
        verbose_name=_("Fût"),
    )
    texte = models.CharField(
        max_length=50,
        verbose_name=_("Texte affiché"),
        help_text=_("Exemples : « Blanche », « 4,4° », « IBU 25 »."),
    )

    # Position de la pastille, enregistrée par le glisser-déposer de l'admin.
    # / Chip position, saved by the admin drag and drop.
    ordre = models.PositiveSmallIntegerField(
        default=0,
        verbose_name=_("Ordre d'affichage"),
    )

    class Meta:
        ordering = ("ordre", "uuid")
        verbose_name = _("Caractéristique de la boisson")
        verbose_name_plural = _("Caractéristiques de la boisson")

    def __str__(self):
        return self.texte


# ──────────────────────────────────────────────────────────────────────
# RfidSession — session de service (pose → depose de la carte NFC)
# ──────────────────────────────────────────────────────────────────────


class RfidSession(models.Model):
    """
    Presence continue d'une carte NFC sur une tireuse (de present=True a present=False).
    Chaque session enregistre le volume servi, la tireuse, et la carte utilisee.
    / Continuous presence of an NFC card on a tap (from present=True to present=False).
    Each session records the volume served, the tap, and the card used.
    LOCALISATION : controlvanne/models.py
    """

    uid = models.CharField(
        max_length=32,
        db_index=True,
        verbose_name=_("Card UID"),
    )
    carte = models.ForeignKey(
        "QrcodeCashless.CarteCashless",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="rfid_sessions",
        verbose_name=_("NFC card"),
    )
    label_snapshot = models.CharField(
        max_length=100,
        blank=True,
        verbose_name=_("Card name"),
        help_text=_("Copy of the card label at session start."),
    )
    authorized = models.BooleanField(
        default=False,
        verbose_name=_("Authorized"),
    )
    tireuse_bec = models.ForeignKey(
        "controlvanne.TireuseBec",
        on_delete=models.CASCADE,
        related_name="sessions",
        null=True,
        blank=True,
        verbose_name=_("Tap"),
    )
    liquid_label_snapshot = models.CharField(
        max_length=100,
        blank=True,
        verbose_name=_("Beverage name"),
        help_text=_("Copy of the liquid name at session start."),
    )
    allowed_ml_session = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name=_("Allowed ml"),
        help_text=_("Maximum volume allowed for this session (ml)."),
    )

    # --- Lien vers la ligne de vente POS ---

    ligne_article = models.ForeignKey(
        "BaseBillet.LigneArticle",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="rfid_sessions",
        verbose_name=_("Sale line"),
        help_text=_("POS sale line created for this session."),
    )

    # --- Temps ---

    started_at = models.DateTimeField(
        default=timezone.now,
        db_index=True,
        verbose_name=_("Start"),
    )
    ended_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name=_("End"),
    )

    # --- Volume ---

    volume_start_ml = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name=_("Volume start (ml)"),
    )
    volume_end_ml = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name=_("Volume end (ml)"),
    )
    volume_delta_ml = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name=_("Volume served (ml)"),
    )
    dernier_volume_ml = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name=_("Last volume (ml)"),
    )

    # --- Mode de la session ---
    # Fixe a l'autorisation (authorize), selon la carte et l'etat de la tireuse.
    # - CLIENT : service paye.
    # - OFFERT : carte gerant, tireuse en service. Fut et stock decrementes,
    #   vente entierement offerte.
    # - RINCAGE : carte gerant, tireuse en rincage. Rien n'est compte.
    # - ETALONNAGE : carte gerant, demande d'etalonnage active. Comme OFFERT,
    #   avec un plafond egal a la dose demandee.
    # / Session mode, set at authorize time.
    MODE_CLIENT = "CLIENT"
    MODE_OFFERT = "OFFERT"
    MODE_RINCAGE = "RINCAGE"
    MODE_ETALONNAGE = "ETALONNAGE"
    MODES = [
        (MODE_CLIENT, _("Client")),
        (MODE_OFFERT, _("Offert (carte gérant)")),
        (MODE_RINCAGE, _("Rinçage")),
        (MODE_ETALONNAGE, _("Étalonnage")),
    ]

    mode = models.CharField(
        max_length=10,
        choices=MODES,
        default=MODE_CLIENT,
        verbose_name=_("Mode"),
    )

    # Volume lu sur le verre doseur, saisi apres un etalonnage.
    # / Volume read on the measuring glass, entered after a calibration.
    volume_reel_ml = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name=_("Actual volume (ml)"),
        help_text=_("Volume physically measured in a graduated glass."),
    )

    # --- Divers ---

    last_message = models.TextField(
        blank=True,
        default="",
        verbose_name=_("Last message"),
    )

    class Meta:
        ordering = ["-started_at"]
        verbose_name = _("Session")
        verbose_name_plural = _("Sessions")

    @property
    def duration_seconds(self):
        """Duree de la session en secondes. None si la session est encore ouverte.
        / Session duration in seconds. None if session is still open."""
        if not self.ended_at:
            return None
        return (self.ended_at - self.started_at).total_seconds()

    def close_with_volume(self, served_volume_ml: float):
        """
        Clot la session avec le volume cumulatif servi depuis le debut de la session.
        `served_volume_ml` est le volume total verse (Pi: flow_meter.volume_l()*1000 - session_start_vol),
        coherent avec ce que views.py stocke dans volume_delta_ml.
        / Close the session with the cumulative volume served since session start.
        """
        self.ended_at = timezone.now()
        vol = Decimal(str(float(served_volume_ml or 0))).quantize(Decimal("0.01"))
        self.volume_delta_ml = max(Decimal("0.00"), vol)
        self.volume_end_ml = self.volume_delta_ml
        # Aussi mis a jour ici : un tirage court sans aucun pour_update
        # laissait dernier_volume_ml a 0 et le kiosk affichait "0 cl" servi
        # (fix review 2026-07-06, finding I4).
        # / Also updated here: a short pour without any pour_update left
        # dernier_volume_ml at 0 and the kiosk displayed "0 cl" served.
        self.dernier_volume_ml = self.volume_delta_ml
        self.save()

    def __str__(self):
        status = "OPEN" if not self.ended_at else "CLOSED"
        # La tireuse peut avoir été supprimée (FK à null) / The tap may have been deleted
        nom_de_la_tireuse = self.tireuse_bec.nom_tireuse if self.tireuse_bec else "—"
        return f"{nom_de_la_tireuse}:{self.uid} [{status}] {self.started_at:%Y-%m-%d %H:%M:%S}"


# ──────────────────────────────────────────────────────────────────────
# Proxy models — vues filtrees de RfidSession pour l'admin
# ──────────────────────────────────────────────────────────────────────


class HistoriqueTireuse(RfidSession):
    """Vue proxy de RfidSession centree sur les debits par tireuse.
    / Proxy view of RfidSession focused on volumes per tap."""

    class Meta:
        proxy = True
        verbose_name = _("Tap history")
        verbose_name_plural = _("Tap history")


class HistoriqueCarte(RfidSession):
    """Vue proxy de RfidSession centree sur les mouvements par carte.
    / Proxy view of RfidSession focused on movements per card."""

    class Meta:
        proxy = True
        verbose_name = _("Card history")
        verbose_name_plural = _("Card history")
