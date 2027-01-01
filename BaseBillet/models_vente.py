"""
Modèles de la vente : `Vente`, `Reglement` et `PartDesArticles`.
/ Sale models: `Vente` (sale) and `Reglement` (payment).

LOCALISATION : BaseBillet/models_vente.py

Une vente réunit des articles vendus et des règlements :

    Vente ─┬─ n × LigneArticle (article vendu, BaseBillet/models.py)
           └─ n × Reglement    (un règlement par transaction Fedow, paiement Stripe
                                ou encaissement en caisse)

L'argent est écrit une seule fois, en centimes ENTIERS, au moment de la vente. Ensuite,
on ne fait que des sommes. Deux égalités sont vraies pour toute vente réglée :
    Σ règlements                  = Σ totaux catalogue des articles
    Σ règlements hors « offert »  = Σ nets vendus des articles
/ Money is written once, in whole cents, at sale time, then only summed.

Ce module est importé à la fin de `BaseBillet/models.py` : c'est cet import qui fait
connaître `Vente` et `Reglement` à Django (application `BaseBillet`, une seule
migration pour les trois tables).
/ Imported at the end of BaseBillet/models.py, which registers both models with Django.

FLUX :
- `BaseBillet/services_vente.py` est le seul point d'entrée pour écrire une vente
  (ouverture, articles, règlements, encaissement). Ce module ne porte que les tables.
- Les liens vers `Paiement_stripe`, `laboutik.PointDeVente`, `CarteCashless` et
  `Wallet` sont écrits en chaînes (« "BaseBillet.Paiement_stripe" ») : un import direct
  créerait un import circulaire.
  / FKs are written as strings to avoid circular imports.

Spécification : TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-05-montants-entiers.md (§3)
et CHANTIER-05-A-vente-reglement.md (§2).
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import ProtectedError, Q
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from django.utils.translation import gettext_lazy as _

# Cet import lit `BaseBillet/models.py` pendant son chargement : il marche parce que
# `models.py` importe ce module à sa toute fin, quand `SaleOrigin` et `PaymentMethod`
# sont déjà définis. Ne pas remonter l'import de ce module plus haut dans `models.py`.
# / Works because models.py imports this module at its very end. Do not move that import up.
from BaseBillet.models import PaymentMethod, SaleOrigin


class Vente(models.Model):
    """
    Une vente : ses articles (`LigneArticle.vente`) et ses règlements (`Reglement.vente`).
    / A sale: its items and its payments.

    LOCALISATION : BaseBillet/models_vente.py

    CYCLE DE VIE / LIFECYCLE :
        EN_ATTENTE → REGLEE   (encaissement : numéro et empreinte posés sous verrou)
        EN_ATTENTE → ANNULEE  (Stripe a refusé ; pas de numéro, pas de retour arrière)

    Le numéro est une séquence sans trou par lieu. Il reste vide tant que la vente n'est
    pas réglée. Les totaux sont les sommes des articles, stockées à l'encaissement.
    / The number is a gapless sequence per venue, empty until the sale is settled.
    """

    class Nature(models.TextChoices):
        # Une recharge cashless n'est pas une nature : c'est un article
        # `hors_chiffre_affaires` d'une vente ordinaire.
        # / A cashless top-up is not a nature: it is an off-revenue item of a normal sale.
        VENTE = "VENTE", _("Vente")
        AVOIR = "AVOIR", _("Avoir")
        VIDAGE_CARTE = "VIDAGE_CARTE", _("Vidage de carte")
        CORRECTION = "CORRECTION", _("Correction de moyen de paiement")

    class Statut(models.TextChoices):
        EN_ATTENTE = "EN_ATTENTE", _("En attente")
        REGLEE = "REGLEE", _("Réglée")
        ANNULEE = "ANNULEE", _("Annulée")

    uuid = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # PostgreSQL accepte plusieurs valeurs vides sous `unique` : seules les ventes
    # réglées portent un numéro, et deux ventes réglées n'ont jamais le même.
    # / PostgreSQL allows several NULLs under `unique`: only settled sales have a number.
    numero = models.PositiveIntegerField(
        null=True,
        blank=True,
        unique=True,
        verbose_name=_("Numéro"),
    )
    nature = models.CharField(
        max_length=20,
        choices=Nature.choices,
        verbose_name=_("Nature"),
    )
    statut = models.CharField(
        max_length=20,
        choices=Statut.choices,
        default=Statut.EN_ATTENTE,
        verbose_name=_("Statut"),
    )
    origine = models.CharField(
        max_length=2,
        choices=SaleOrigin.choices,
        verbose_name=_("Origine"),
    )
    # "EUR", ou l'uuid de la monnaie de points : une seule monnaie par vente.
    # / "EUR", or the uuid of the points currency: one currency per sale.
    unite = models.CharField(
        max_length=36,
        default="EUR",
        verbose_name=_("Unité"),
    )

    # Contexte de la vente, tous facultatifs.
    # `point_de_vente` et `vente_liee` entrent dans l'empreinte de la vente : PROTECT
    # empêche qu'une suppression ailleurs les vide et casse la chaîne. Le client,
    # l'opérateur et la carte n'y entrent pas : SET_NULL laisse supprimer un compte.
    # / point_de_vente and vente_liee are part of the sale fingerprint: PROTECT keeps them.
    point_de_vente = models.ForeignKey(
        "laboutik.PointDeVente",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ventes",
        verbose_name=_("Point de vente"),
    )
    operateur = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ventes_operees",
        verbose_name=_("Opérateur"),
    )
    client = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ventes_achetees",
        verbose_name=_("Client"),
    )
    carte = models.ForeignKey(
        "QrcodeCashless.CarteCashless",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ventes",
        verbose_name=_("Carte"),
    )
    # La vente d'origine d'un avoir ou d'une correction.
    # / The original sale of a credit note or a correction.
    vente_liee = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ventes_derivees",
        verbose_name=_("Vente liée"),
    )
    # La table du mode restaurant dont c'est l'addition, ou None (vente au comptoir,
    # addition partagee du comptoir, vente en ligne...). Hors empreinte : la table est
    # un lieu de service, pas une donnee de la vente encaissee.
    # PROTECT : une table qui a eu une addition ne se supprime pas, elle s'archive
    # (laboutik/services_table.py:supprimer_la_table). Sinon son addition en cours
    # perdrait sa table et ressemblerait a une vente du comptoir.
    # / The restaurant table this sale is the bill of, or None. Outside the
    #   fingerprint. PROTECT: a table with a bill is archived, never deleted.
    table = models.ForeignKey(
        "laboutik.Table",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ventes",
        verbose_name=_("Table"),
    )

    # Sommes des articles, en centimes, stockées à l'encaissement.
    # / Sums of the items, in cents, stored at settlement.
    total_catalogue = models.IntegerField(default=0, verbose_name=_("Total catalogue"))
    total_offert = models.IntegerField(default=0, verbose_name=_("Total offert"))
    total_ttc = models.IntegerField(default=0, verbose_name=_("Total net vendu (TTC)"))
    total_ht = models.IntegerField(default=0, verbose_name=_("Total HT"))
    total_tva = models.IntegerField(default=0, verbose_name=_("Total TVA"))

    datetime_creation = models.DateTimeField(
        auto_now_add=True,
        verbose_name=_("Date de création"),
    )
    datetime_encaissement = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("Date d'encaissement"),
    )

    # Empreinte chaînée de la vente (posée à l'encaissement).
    # / Chained fingerprint of the sale (set at settlement).
    hmac_hash = models.CharField(
        max_length=64,
        blank=True,
        default="",
        verbose_name=_("Empreinte"),
    )
    previous_hmac = models.CharField(
        max_length=64,
        blank=True,
        default="",
        verbose_name=_("Empreinte précédente"),
    )

    # La raison écrite par le caissier quand il corrige un moyen de paiement (vente
    # CORRECTION). Vide pour les autres ventes. Posée avant l'encaissement : une
    # vente réglée ne se modifie plus. Elle n'entre ni dans l'empreinte ni dans
    # l'archive : c'est un commentaire, pas de l'argent.
    # / The cashier's reason for a payment method correction (CORRECTION sale). Empty
    # otherwise. Set before settlement. Not in the fingerprint nor in the archive.
    raison = models.TextField(
        blank=True,
        default="",
        verbose_name=_("Raison"),
        help_text=_(
            "Raison écrite par le caissier lors d'une correction de moyen de paiement."
        ),
    )

    # Le commentaire écrit par le caissier dans le panier : un prénom, un numéro de
    # bipper, une consigne. Une table a une ligne par envoi en préparation. Posé avant
    # l'encaissement : une vente réglée ne se modifie plus.
    # Un prénom est une donnée personnelle. Le commentaire n'entre donc ni dans
    # l'empreinte, ni dans l'archive, ni dans les exports : on peut l'effacer en base
    # sans casser la chaîne des ventes.
    # / The cashier's comment: a first name, a pager number, an instruction. One line
    # per send for a table. Personal data: kept out of the fingerprint, the archive and
    # the exports, so that it can be erased without breaking the sales chain.
    commentaire = models.TextField(
        blank=True,
        default="",
        verbose_name=_("Commentaire"),
        help_text=_(
            "Écrit par le caissier : un prénom, un numéro de bipper, une consigne."
        ),
    )

    # Clé anti double clic : une même clé = une seule vente.
    # / Anti double-click key: one key = one sale.
    idempotency_key = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        verbose_name=_("Clé d'idempotence"),
    )

    class Meta:
        ordering = ("-datetime_creation",)
        verbose_name = _("Vente")
        verbose_name_plural = _("Ventes")
        constraints = [
            # Unicité de la clé seulement quand elle est posée.
            # / Key uniqueness only when it is set.
            models.UniqueConstraint(
                fields=["idempotency_key"],
                condition=Q(idempotency_key__isnull=False),
                name="unique_vente_idempotency_key",
            ),
        ]
        indexes = [
            # Le rapport des ventes et les clôtures lisent les ventes réglées d'une
            # période (`comptabilite/rapport.py`, `comptabilite/tasks.py`).
            # / The sales report and the closures read the settled sales of a period.
            models.Index(
                fields=["statut", "datetime_encaissement"],
                name="vente_statut_encaissement",
            ),
        ]

    def __str__(self):
        """
        Le nom d'une vente, lu par l'admin (titre de la fiche, fil d'Ariane) :
        « Vente n° 12 », ou « Vente sans numéro — En attente » tant qu'elle n'est pas
        réglée (le numéro n'est posé qu'à l'encaissement).
        / A sale's name for the admin: "Vente n° 12", or "Vente sans numéro — <status>".
        """
        if self.numero is None:
            return _("Vente sans numéro — %(statut)s") % {
                "statut": self.get_statut_display()
            }
        return _("Vente n° %(numero)s") % {"numero": self.numero}

    def save(self, *args, **kwargs):
        """
        Garde d'immutabilité : une vente REGLEE en base refuse toute modification.
        / Immutability guard: a sale SETTLED in the database refuses any change.

        LOCALISATION : BaseBillet/models_vente.py

        On lit le statut EN BASE, pas celui de l'objet en mémoire : `encaisser_vente`
        enregistre la vente au moment où elle passe de EN_ATTENTE à REGLEE, et ce
        passage doit rester permis. Une vente encaissée ne se corrige plus : on fait
        une nouvelle vente (avoir, correction).
        `.update()` ne passe pas par `save()` : c'est l'empreinte de la vente qui
        couvre ce cas.
        / The status is read in the database: settling (PENDING → SETTLED) stays allowed.
        .update() bypasses save(): the sale fingerprint covers that case.
        """
        vente_deja_en_base = not self._state.adding
        if vente_deja_en_base:
            statut_en_base = (
                Vente.objects.filter(pk=self.pk)
                .values_list("statut", flat=True)
                .first()
            )
            if statut_en_base == Vente.Statut.REGLEE:
                raise ValueError(
                    f"La vente {self.uuid} est réglée : elle ne peut plus être "
                    f"modifiée. Pour la corriger, faire un avoir ou une correction."
                )
        super().save(*args, **kwargs)


class Reglement(models.Model):
    """
    Un règlement d'une vente : un montant en centimes entiers, signé, par un moyen.
    / A payment of a sale: a signed whole-cent amount, by one payment method.

    LOCALISATION : BaseBillet/models_vente.py

    Un règlement par transaction Fedow, par paiement Stripe, par encaissement en caisse.
    Le montant n'est jamais calculé : il est COPIÉ de sa source (transaction, paiement
    Stripe, somme encaissée). Un règlement de 0 n'existe pas : la base le refuse.
    / One payment per Fedow transaction, Stripe payment or cash-register collection.
    The amount is copied from its source, never computed. A 0 payment is refused.
    """

    uuid = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vente = models.ForeignKey(
        Vente,
        on_delete=models.PROTECT,
        related_name="reglements",
        verbose_name=_("Vente"),
    )
    moyen = models.CharField(
        max_length=2,
        choices=PaymentMethod.choices,
        verbose_name=_("Moyen de paiement"),
    )
    montant = models.IntegerField(verbose_name=_("Montant (centimes)"))

    # Monnaie, carte et portefeuille : pour le cashless, vides sinon.
    # La carte entre dans l'empreinte de la vente : PROTECT.
    # / Currency, card and wallet: for cashless only. The card is fingerprinted: PROTECT.
    asset = models.UUIDField(null=True, blank=True, verbose_name=_("Monnaie"))
    carte = models.ForeignKey(
        "QrcodeCashless.CarteCashless",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reglements",
        verbose_name=_("Carte"),
    )
    wallet = models.ForeignKey(
        "AuthBillet.Wallet",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reglements",
        verbose_name=_("Portefeuille"),
    )
    # Pas de clé étrangère : `fedow_core` est en SHARED_APPS (schéma public), et
    # `Reglement` en TENANT_APPS (schéma du lieu).
    # / No FK: fedow_core lives in the public schema, Reglement in the venue schema.
    fedow_transaction_uuid = models.UUIDField(
        null=True,
        blank=True,
        verbose_name=_("Transaction Fedow"),
    )
    paiement_stripe = models.ForeignKey(
        "BaseBillet.Paiement_stripe",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reglements",
        verbose_name=_("Paiement Stripe"),
    )
    # Identifiant de remboursement Stripe, numéro de chèque… Vide pour un avoir Stripe
    # fait sans appel à Stripe : le Z le compte « à rembourser à la main ».
    # / Stripe refund id, cheque number… Empty for a Stripe credit note done by hand.
    reference_externe = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name=_("Référence externe"),
    )
    datetime = models.DateTimeField(auto_now_add=True, verbose_name=_("Date"))

    # La clôture J qui a compté ce règlement comme « argent reçu sur une addition encore
    # ouverte » (une part payée avant le solde). Posé par `.update()` au moment de la
    # clôture, jamais par `save()`. PROTECT : une J qui a marqué un règlement ne se
    # supprime pas sans détacher le marqueur d'abord. Hors empreinte de la vente.
    # / The J closure that counted this payment as an advance on a still-open bill.
    # Set by .update() at closure time. PROTECT. Not part of the sale fingerprint.
    cloture_de_l_avance = models.ForeignKey(
        "comptabilite.ClotureCaisse",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="avances",
        verbose_name=_("Clôture de l'avance"),
    )

    class Meta:
        ordering = ("datetime",)
        verbose_name = _("Règlement")
        verbose_name_plural = _("Règlements")
        constraints = [
            # Aucun règlement de 0 : une vente gratuite n'a pas de règlement.
            # / No 0 payment: a free sale has no payment at all.
            models.CheckConstraint(
                check=~Q(montant=0),
                name="reglement_montant_non_nul",
            ),
        ]

    def est_couvert_par_une_cloture(self):
        """
        Vrai si une clôture J couvre ce règlement : il porte le marqueur
        `cloture_de_l_avance`, OU sa date est avant la fin de la dernière J du lieu.
        / True when a J closure covers this payment: it carries the flag, or its date
        is before the end of the venue's last J.

        LOCALISATION : BaseBillet/models_vente.py

        LUE PAR : `Reglement.save()` (refus de modifier) et la garde `pre_delete`
        `refuser_la_suppression_d_un_reglement_couvert` (refus de supprimer).
        Le statut de la vente n'entre PAS en jeu : une part payée sur une addition
        encore EN_ATTENTE est couverte dès qu'une J passe après elle.
        On lit le marqueur et la date EN BASE : modifier l'objet en mémoire ne sort pas
        de la garde.
        / The sale status plays no part. Flag and date are read from the database.
        """
        # Import local : `comptabilite.models` importe `BaseBillet`.
        # / Local import: comptabilite.models imports BaseBillet.
        from comptabilite.models import ClotureCaisse

        reglement_en_base = (
            Reglement.objects.filter(pk=self.pk)
            .values("cloture_de_l_avance_id", "datetime")
            .first()
        )
        reglement_pas_encore_en_base = reglement_en_base is None
        if reglement_pas_encore_en_base:
            return False

        reglement_marque = reglement_en_base["cloture_de_l_avance_id"] is not None
        if reglement_marque:
            return True

        derniere_j = ClotureCaisse.derniere_journaliere()
        aucune_j_dans_le_lieu = derniere_j is None
        if aucune_j_dans_le_lieu:
            return False
        return reglement_en_base["datetime"] < derniere_j.datetime_fin

    def save(self, *args, **kwargs):
        """
        Garde d'immutabilité : un règlement d'une vente REGLEE, ou couvert par une
        clôture J, refuse toute modification.
        / Immutability guard: a payment of a SETTLED sale, or covered by a J closure,
        refuses any change.

        LOCALISATION : BaseBillet/models_vente.py

        On lit en base la vente à laquelle le règlement appartient AUJOURD'HUI : changer
        sa vente dans l'objet en mémoire ne permet pas de sortir de la garde.
        `.update()` ne passe pas par `save()` : c'est l'empreinte de la vente qui
        couvre ce cas.
        / The sale is read in the database, so changing `vente` in memory does not escape.
        """
        reglement_deja_en_base = not self._state.adding
        if reglement_deja_en_base:
            statut_de_la_vente_en_base = (
                Reglement.objects.filter(pk=self.pk)
                .values_list("vente__statut", flat=True)
                .first()
            )
            if statut_de_la_vente_en_base == Vente.Statut.REGLEE:
                raise ValueError(
                    f"Le règlement {self.uuid} appartient à une vente réglée : il ne "
                    f"peut plus être modifié."
                )
            if self.est_couvert_par_une_cloture():
                raise ValueError(
                    f"Le règlement {self.uuid} est couvert par une clôture : il ne "
                    f"peut plus être modifié."
                )
        super().save(*args, **kwargs)


@receiver(pre_delete, sender=Reglement)
def refuser_la_suppression_d_un_reglement_couvert(sender, instance, **kwargs):
    """
    Garde de suppression : un règlement couvert par une clôture J ne se supprime pas.
    / Delete guard: a payment covered by a J closure is never deleted.

    LOCALISATION : BaseBillet/models_vente.py

    « Couvert » : voir `Reglement.est_couvert_par_une_cloture`. Le statut de la vente ne
    compte pas : les purges (`remettre_a_zero_les_ventes`, données de démo) suppriment
    des règlements de ventes réglées, mais elles suppriment les clôtures AVANT.
    Les suppressions par queryset et en cascade passent aussi ici.
    On lève `ProtectedError`, l'erreur de Django pour une suppression interdite.
    / Queryset and cascade deletes also pass here. Raises ProtectedError.
    """
    if not instance.est_couvert_par_une_cloture():
        return

    raise ProtectedError(
        f"Le règlement {instance.uuid} est couvert par une clôture : il ne peut pas "
        f"être supprimé.",
        {instance},
    )


class PartDesArticles(models.Model):
    """
    Les unités d'un article payées par une part « articles » d'une addition partagée.
    / The units of an item paid by an "articles" part of a shared bill.

    LOCALISATION : BaseBillet/models_vente.py

    Une part « articles » est un `Reglement` de la vente encore EN_ATTENTE. Elle paie
    des unités choisies : une `PartDesArticles` par ligne touchée, avec le nombre
    d'unités prises sur cette ligne. La ligne n'est jamais coupée.
    Unités encore dues d'une ligne = `qty` − Σ `quantite` de ses parts.
    / One row per touched line, with the number of units taken. The line is never split.

    Hors empreinte : c'est un détail du service (qui a payé quoi), pas une donnée
    comptable. Les égalités de la vente portent sur ses lignes et ses règlements.
    / Outside the fingerprint: a service detail, not accounting data.

    - `reglement` en CASCADE : la part n'existe pas sans son règlement ;
    - `ligne` en PROTECT : une ligne payée par une part ne s'efface pas.

    Écrit par / Written by : laboutik/services_addition_partagee.py
    (`enregistrer_les_unites_payees`).
    """

    uuid = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reglement = models.ForeignKey(
        Reglement,
        on_delete=models.CASCADE,
        related_name="parts_des_articles",
        verbose_name=_("Règlement"),
    )
    ligne = models.ForeignKey(
        "BaseBillet.LigneArticle",
        on_delete=models.PROTECT,
        related_name="parts_des_articles",
        verbose_name=_("Article"),
    )
    quantite = models.PositiveIntegerField(verbose_name=_("Quantité"))

    class Meta:
        verbose_name = _("Part des articles")
        verbose_name_plural = _("Parts des articles")
        constraints = [
            # Une part prend au moins une unité. / A part takes at least one unit.
            models.CheckConstraint(
                check=Q(quantite__gt=0),
                name="part_des_articles_quantite_positive",
            ),
        ]
