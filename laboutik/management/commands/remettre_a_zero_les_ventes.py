"""
Remet à zéro les ventes d'un lieu : tout ce qui a été fait avant devient du « mode école ».
/ Resets a venue's sales: everything done before becomes "training mode".

LOCALISATION : laboutik/management/commands/remettre_a_zero_les_ventes.py

FICHE : TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-09-remise-a-zero-mode-ecole.md

LANCEMENT :
    docker exec -it lespass_django poetry run python manage.py \
        remettre_a_zero_les_ventes <schema_name>

CETTE COMMANDE EST FAITE POUR LA PRODUCTION. Elle n'a pas le garde-fou « DEBUG et
TEST » des scripts de démo. Ses garde-fous sont :
1. un décompte détaillé avant chaque catégorie, et un « OUI » exact par catégorie ;
2. une confirmation globale : retaper le nom du schéma ;
3. une seule transaction : une erreur, ou une vérification qui échoue, annule tout ;
4. le décompte refait sous les verrous du lieu : s'il a changé, tout est annulé.
Il n'y a pas d'option `--yes` : la commande est toujours interactive.
/ Production command. Guards: detailed count and an exact "OUI" per category, a global
confirmation (retype the schema), one transaction, count re-done under the venue locks.

AVANT DE LANCER, EN PRODUCTION :
- annuler dans Stripe les abonnements listés par le décompte des adhésions ;
- sauvegarder le schéma : `pg_dump -n <schema_name>` ;
- lancer la nuit, caisses fermées, tireuses à l'arrêt.
/ Before: cancel Stripe subscriptions, dump the schema, run at night.

LES CATÉGORIES, dans l'ordre où elles sont proposées puis supprimées :
1. Ventes et caisse ; 2. Billets et réservations ; 3. Adhésions ;
4. Réservations de ressources ; 5. Inscriptions de bénévoles ;
6. Consommations des tireuses ; 7. Jetons V2 du lieu ; 8. Stock.
Les catégories 2, 3, 4 et 7 dépendent de la 1 : si la 1 est refusée, elles ne sont
pas proposées (les clés PROTECT des lignes d'articles et des paiements l'imposent).
/ Categories 2, 3, 4 and 7 depend on 1 (PROTECT keys).

JAMAIS TOUCHÉ : comptes et e-mails, portefeuilles (uuid), cartes, assets, produits,
prix, points de vente, responsables de caisse, événements, plannings de bénévoles,
tireuses et fûts, configurations (dont la clé HMAC du lieu). La commande le vérifie
avant de valider la transaction.
/ Never touched: accounts, wallets, cards, assets, products, events, configurations.
"""

import logging

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Count, Max, Min, Q, Sum
from django.utils import timezone
from django_tenants.utils import tenant_context

logger = logging.getLogger(__name__)

# Le nombre d'e-mails ou de numéros de cartes montrés dans un décompte.
# / How many e-mails or card numbers a count shows.
NOMBRE_D_EXEMPLES_AFFICHES = 6

# La seule réponse qui vaut « oui » à la question d'une catégorie.
# / The only answer that means "yes" to a category question.
REPONSE_QUI_VAUT_OUI = "OUI"


# ============================================================================
# Petites aides d'affichage
# / Small display helpers
# ============================================================================


def ecrire_une_date(valeur):
    """
    Écrit une date à la française, à l'heure du lieu : « 16/12/2026 21:05 ».
    / Writes a date the French way, in the venue's time zone.
    """
    if valeur is None:
        return "—"
    return timezone.localtime(valeur).strftime("%d/%m/%Y %H:%M")


def ecrire_une_plage_de_dates(queryset, nom_du_champ_date):
    """
    Écrit « du <première date> au <dernière date> » pour un queryset.
    / Writes "from <first date> to <last date>" for a queryset.
    """
    plage = queryset.aggregate(
        premiere=Min(nom_du_champ_date), derniere=Max(nom_du_champ_date)
    )
    return f"du {ecrire_une_date(plage['premiere'])} au {ecrire_une_date(plage['derniere'])}"


def ecrire_des_euros(montant_en_centimes):
    """
    Écrit un montant en centimes en euros, avec la fonction des rapports comptables.
    / Writes cents as euros, with the accounting reports' formatter.
    """
    from comptabilite.presentation import euros_a_la_francaise

    return euros_a_la_francaise(montant_en_centimes or 0)


def ecrire_les_premiers_exemples(liste_de_textes):
    """
    Écrit les premiers éléments d'une liste triée : « a@x, b@y, … (et 12 autres) ».
    / Writes the first items of a sorted list, and how many are left.
    """
    textes_tries = sorted(liste_de_textes)
    premiers_textes = textes_tries[:NOMBRE_D_EXEMPLES_AFFICHES]
    texte = ", ".join(premiers_textes)
    nombre_restant = len(textes_tries) - len(premiers_textes)
    if nombre_restant > 0:
        texte = f"{texte}, … (et {nombre_restant} autres)"
    if not texte:
        texte = "—"
    return texte


def emails_distincts(queryset, chemin_vers_l_email):
    """
    La liste des e-mails distincts (non vides) atteints par `chemin_vers_l_email`.
    / The distinct, non-empty e-mails reached by the given lookup path.

    Le dédoublonnage se fait en Python : le tri par défaut d'un modèle (`ordering`)
    entre dans le SELECT DISTINCT de Django, qui renvoie alors des doublons.
    / Deduplicated in Python: a model's default ordering breaks SELECT DISTINCT.
    """
    valeurs = queryset.values_list(chemin_vers_l_email, flat=True)
    emails = set()
    for email in valeurs:
        if email:
            emails.add(email)
    return list(emails)


# ============================================================================
# Catégorie 1 : ventes et caisse
# / Category 1: sales and till
# ============================================================================


def decompter_les_ventes_et_la_caisse(lieu):
    """
    Décompte de la catégorie « Ventes et caisse » (lecture seule).
    / Count of the "Sales and till" category (read only).

    Chaque décompte renvoie le même dictionnaire :
    - "nombres" : les nombres d'objets à supprimer, par nom. Ils sont recomptés sous
      les verrous avant la suppression : s'ils ont changé, tout est annulé ;
    - "total" : la somme des nombres. 0 = rien à supprimer, pas de question ;
    - "lignes" : le texte affiché à la personne qui lance la commande ;
    - "blocage" : None, ou la raison pour laquelle la catégorie ne peut pas être
      supprimée (pas de question).
    / Every count returns: "nombres" (re-checked under the locks), "total", "lignes"
    (displayed text), "blocage" (None or why the category cannot be deleted).
    """
    from BaseBillet.models import (
        Commande,
        Configuration,
        LigneArticle,
        Paiement_stripe,
        PaymentMethod,
    )
    from BaseBillet.models_vente import Reglement, Vente
    from comptabilite.models import ClotureCaisse
    from comptabilite.tasks import la_j_de_reprise_du_lieu
    from crowds.models import Contribution, GlobalFunding
    from laboutik.models import (
        ClotureCaisse as AncienneClotureCaisse,
        CorrectionPaiement,
        ImpressionLog,
        JournalOperation,
        SortieCaisse,
        Table,
    )

    ventes = Vente.objects.all()
    impressions_liees = ImpressionLog.objects.filter(
        Q(cloture__isnull=False) | Q(ligne_article__isnull=False)
    )
    paiements_stripe = Paiement_stripe.objects.all()
    statuts_payes = [Paiement_stripe.PAID, Paiement_stripe.VALID]

    nombres = {
        "ventes": ventes.count(),
        "reglements": Reglement.objects.count(),
        "lignes_d_articles": LigneArticle.objects.count(),
        "clotures": ClotureCaisse.objects.count(),
        "anciennes_clotures": AncienneClotureCaisse.objects.count(),
        "impressions": impressions_liees.count(),
        "corrections": CorrectionPaiement.objects.count(),
        "commandes": Commande.objects.count(),
        # Une table occupee a une addition : une Vente EN_ATTENTE, supprimee avec
        # les ventes. La table elle-meme reste (plan de salle), elle redevient libre.
        # / An occupied table's bill is a pending sale; the table stays, freed.
        "tables_ouvertes": Table.objects.exclude(statut=Table.LIBRE).count(),
        "paiements_stripe": paiements_stripe.count(),
        "sorties_de_caisse": SortieCaisse.objects.count(),
        "journal_des_operations": JournalOperation.objects.count(),
    }
    total = sum(nombres.values())

    lignes = []
    lignes.append(
        f"{nombres['ventes']} ventes "
        f"({ventes.filter(statut=Vente.Statut.REGLEE).count()} réglées, "
        f"{ventes.filter(statut=Vente.Statut.EN_ATTENTE).count()} en attente, "
        f"{ventes.filter(statut=Vente.Statut.ANNULEE).count()} annulées), "
        f"{ecrire_une_plage_de_dates(ventes, 'datetime_creation')}"
    )

    # Totaux par moyen de paiement, puis par nature de vente.
    # / Totals per payment method, then per sale nature.
    noms_des_moyens = dict(PaymentMethod.choices)
    totaux_par_moyen = (
        Reglement.objects.values("moyen")
        .annotate(nombre=Count("uuid"), total=Sum("montant"))
        .order_by("moyen")
    )
    for total_du_moyen in totaux_par_moyen:
        nom_du_moyen = noms_des_moyens.get(
            total_du_moyen["moyen"], total_du_moyen["moyen"]
        )
        lignes.append(
            f"  règlements « {nom_du_moyen} » : {total_du_moyen['nombre']}, "
            f"total {ecrire_des_euros(total_du_moyen['total'])}"
        )
    noms_des_natures = dict(Vente.Nature.choices)
    totaux_par_nature = (
        Reglement.objects.values("vente__nature")
        .annotate(total=Sum("montant"))
        .order_by("vente__nature")
    )
    for total_de_la_nature in totaux_par_nature:
        nature = total_de_la_nature["vente__nature"]
        lignes.append(
            f"  nature « {noms_des_natures.get(nature, nature)} » : "
            f"total {ecrire_des_euros(total_de_la_nature['total'])}"
        )

    lignes.append(
        f"{nombres['lignes_d_articles']} lignes d'articles, dont "
        f"{LigneArticle.objects.filter(vente__isnull=True).count()} sans vente"
    )

    noms_des_niveaux = dict(ClotureCaisse._meta.get_field("niveau").choices)
    clotures_par_niveau = (
        ClotureCaisse.objects.values("niveau")
        .annotate(nombre=Count("uuid"))
        .order_by("niveau")
    )
    texte_des_niveaux = []
    for cloture_du_niveau in clotures_par_niveau:
        niveau = cloture_du_niveau["niveau"]
        texte_des_niveaux.append(
            f"{cloture_du_niveau['nombre']} {noms_des_niveaux.get(niveau, niveau)}"
        )
    la_j_de_reprise = la_j_de_reprise_du_lieu()
    lignes.append(
        f"{nombres['clotures']} clôtures ({', '.join(texte_des_niveaux) or 'aucune'}), "
        f"J de reprise : {'oui' if la_j_de_reprise else 'non'} ; "
        f"{nombres['anciennes_clotures']} clôtures de l'ancien modèle"
    )

    configuration = Configuration.get_solo()
    lignes.append(
        f"{nombres['paiements_stripe']} paiements Stripe, dont "
        f"{paiements_stripe.filter(status__in=statuts_payes).count()} payés ; "
        f"mode test Stripe : {'oui' if configuration.stripe_mode_test else 'NON (paiements réels)'}"
    )

    # Les virements reçus de la coopérative : de l'argent réel, à savoir.
    # / Transfers received from the cooperative: real money.
    virements = paiements_stripe.filter(source=Paiement_stripe.TRANSFERT)
    total_des_virements = Reglement.objects.filter(
        paiement_stripe__source=Paiement_stripe.TRANSFERT
    ).aggregate(total=Sum("montant"))["total"]
    lignes.append(
        f"ARGENT RÉEL — virements reçus de la coopérative : {virements.count()}, "
        f"total {ecrire_des_euros(total_des_virements)}"
    )

    # Le FED débité sur l'ancien Fedow : le règlement n'a pas de transaction V2.
    # Ne pas filtrer sur Reglement.asset : il porte l'uuid de la monnaie de l'ancien
    # Fedow, pas celui d'un fedow_core.Asset.
    # / FED debited on the legacy Fedow: no V2 transaction on the payment.
    fed_de_l_ancien_fedow = Reglement.objects.filter(
        moyen=PaymentMethod.STRIPE_FED, fedow_transaction_uuid__isnull=True
    )
    lignes.append(
        f"ARGENT RÉEL — FED débité sur l'ancien Fedow : {fed_de_l_ancien_fedow.count()} "
        f"règlements, total "
        f"{ecrire_des_euros(fed_de_l_ancien_fedow.aggregate(total=Sum('montant'))['total'])} "
        f"(la remise à zéro ne le rend pas)"
    )

    contributions_liees = Contribution.objects.filter(
        Q(ligne_article__isnull=False) | Q(paiement_stripe__isnull=False)
    )
    lignes.append(
        f"{contributions_liees.count()} contributions au financement participatif "
        f"(total {ecrire_des_euros(contributions_liees.aggregate(total=Sum('amount'))['total'])}) "
        f"gardées, mais perdent leur lien vers la ligne et le paiement"
    )

    total_des_sorties = SortieCaisse.objects.aggregate(total=Sum("montant_total"))[
        "total"
    ]
    lignes.append(
        f"{nombres['impressions']} impressions, {nombres['corrections']} corrections, "
        f"{nombres['sorties_de_caisse']} sorties de caisse "
        f"(total {ecrire_des_euros(total_des_sorties)}), "
        f"{nombres['commandes']} commandes, {nombres['tables_ouvertes']} tables, "
        f"{nombres['journal_des_operations']} entrées du journal des opérations"
    )

    # GlobalFunding.ligne_article est en PROTECT : le financement participatif
    # n'entre pas dans cette remise à zéro.
    # / GlobalFunding.ligne_article is PROTECT: crowdfunding is out of scope.
    blocage = None
    nombre_de_financements_globaux = GlobalFunding.objects.count()
    if nombre_de_financements_globaux > 0:
        blocage = (
            f"{nombre_de_financements_globaux} financements globaux (crowds.GlobalFunding) "
            f"pointent vers des lignes d'articles : le financement participatif n'entre "
            f"pas dans cette remise à zéro."
        )

    return {"nombres": nombres, "total": total, "lignes": lignes, "blocage": blocage}


def supprimer_les_ventes_et_la_caisse(lieu):
    """
    Supprime toutes les ventes du lieu et tout ce qui les scelle ou les cite.
    / Deletes every sale of the venue and everything sealing or citing them.

    L'ORDRE est imposé par les clés PROTECT (fiche §3.1) :
    1. impressions (clôture ou ligne) et corrections de paiement ;
    2. clôtures (une seule chaîne, tous niveaux) et anciennes clôtures ;
    3. règlements (leurs `PartDesArticles` partent avec eux, en CASCADE : ces parts
       protègent les lignes, elles doivent disparaître avant l'étape 4) ;
    4. lignes d'articles ;
    5. commandes ; les tables du mode restaurant redeviennent libres ;
    6. paiements Stripe : AVANT les ventes (`Paiement_stripe.vente` est en PROTECT) ;
    7. ventes ;
    8. sorties de caisse et journal des opérations.
    / Order forced by PROTECT keys.

    LES LIGNES D'ARTICLES : la garde `pre_delete`
    (`refuser_la_suppression_d_un_article_d_une_vente_reglee`, BaseBillet/models.py)
    refuse de supprimer une ligne d'une vente réglée. `.update()` ne passe pas par
    elle : les lignes sont d'abord détachées de leur vente et de la ligne qu'elles
    annulent (`credit_note_for`, PROTECT), puis supprimées. Même chose pour
    `Vente.vente_liee` (PROTECT entre ventes).
    / The pre_delete guard refuses a settled sale's item: .update() detaches items
    first (sale and credit note link), then deletes them. Same for vente_liee.

    :return: dict {nom: nombre supprimé}
    """
    from BaseBillet.models import Commande, LigneArticle, Paiement_stripe
    from BaseBillet.models_vente import Reglement, Vente
    from comptabilite.models import ClotureCaisse
    from laboutik.models import (
        ClotureCaisse as AncienneClotureCaisse,
        CorrectionPaiement,
        ImpressionLog,
        JournalOperation,
        SortieCaisse,
        Table,
    )

    nombres_supprimes = {}

    # 1. Impressions et corrections. / Prints and corrections.
    impressions_liees = ImpressionLog.objects.filter(
        Q(cloture__isnull=False) | Q(ligne_article__isnull=False)
    )
    nombres_supprimes["impressions"] = impressions_liees.count()
    impressions_liees.delete()
    nombres_supprimes["corrections"] = CorrectionPaiement.objects.count()
    CorrectionPaiement.objects.all().delete()

    # 2. Clôtures. / Closures.
    # Le marqueur d'avance d'un règlement est en PROTECT : on le détache avant de
    # supprimer les clôtures. `.update()` passe à côté de la garde des règlements.
    # / A payment's advance flag is PROTECT: detach it before deleting the closures.
    Reglement.objects.update(cloture_de_l_avance=None)
    nombres_supprimes["clotures"] = ClotureCaisse.objects.count()
    ClotureCaisse.objects.all().delete()
    nombres_supprimes["anciennes_clotures"] = AncienneClotureCaisse.objects.count()
    AncienneClotureCaisse.objects.all().delete()

    # 3. Règlements. / Payments.
    nombres_supprimes["reglements"] = Reglement.objects.count()
    Reglement.objects.all().delete()

    # 4. Lignes d'articles : détachées par .update(), puis supprimées.
    # / Items: detached by .update(), then deleted.
    nombres_supprimes["lignes_d_articles"] = LigneArticle.objects.count()
    LigneArticle.objects.update(vente=None, credit_note_for=None)
    LigneArticle.objects.all().delete()

    # 5. Commandes et tables. / Orders and tables.
    nombres_supprimes["commandes"] = Commande.objects.count()
    Commande.objects.all().delete()
    # Les additions des tables sont des ventes EN_ATTENTE (supprimees a l'etape 7).
    # Les tables restent : elles redeviennent libres.
    # / Table bills are pending sales (deleted at step 7). Tables stay, freed.
    tables_ouvertes = Table.objects.exclude(statut=Table.LIBRE)
    nombres_supprimes["tables_ouvertes"] = tables_ouvertes.count()
    tables_ouvertes.update(statut=Table.LIBRE)

    # 6. Paiements Stripe, AVANT les ventes. / Stripe payments, BEFORE the sales.
    nombres_supprimes["paiements_stripe"] = Paiement_stripe.objects.count()
    Paiement_stripe.objects.all().delete()

    # 7. Ventes : le lien entre ventes est vidé d'abord.
    # / Sales: the link between sales is emptied first.
    nombres_supprimes["ventes"] = Vente.objects.count()
    Vente.objects.update(vente_liee=None)
    Vente.objects.all().delete()

    # 8. Sorties de caisse et journal. / Cash withdrawals and log.
    nombres_supprimes["sorties_de_caisse"] = SortieCaisse.objects.count()
    SortieCaisse.objects.all().delete()
    nombres_supprimes["journal_des_operations"] = JournalOperation.objects.count()
    JournalOperation.objects.all().delete()

    return nombres_supprimes


# ============================================================================
# Catégorie 2 : billets et réservations
# / Category 2: tickets and reservations
# ============================================================================


def decompter_les_billets_et_reservations(lieu):
    """
    Décompte des réservations et de leurs billets (lecture seule).
    / Count of reservations and their tickets (read only).
    """
    from BaseBillet.models import Reservation, Ticket

    reservations = Reservation.objects.all()
    billets = Ticket.objects.all()
    nombres = {"reservations": reservations.count(), "billets": billets.count()}

    emails = emails_distincts(reservations, "user_commande__email")
    billets_a_venir = billets.filter(
        reservation__event__datetime__gte=timezone.now()
    ).count()
    lignes = [
        f"{nombres['reservations']} réservations et {nombres['billets']} billets, "
        f"{ecrire_une_plage_de_dates(reservations, 'datetime')}",
        f"{nombres['reservations']} réservations par {len(emails)} personnes : "
        f"{ecrire_les_premiers_exemples(emails)}",
        f"{billets_a_venir} billets pour des événements à venir",
    ]
    return {
        "nombres": nombres,
        "total": sum(nombres.values()),
        "lignes": lignes,
        "blocage": None,
    }


def supprimer_les_billets_et_reservations(lieu):
    """
    Supprime toutes les réservations ; leurs billets partent en cascade.
    Les événements restent : leurs places redeviennent disponibles.
    / Deletes every reservation; tickets cascade. Events stay.
    """
    from BaseBillet.models import Reservation, Ticket

    nombres_supprimes = {
        "reservations": Reservation.objects.count(),
        "billets": Ticket.objects.count(),
    }
    Reservation.objects.all().delete()
    return nombres_supprimes


# ============================================================================
# Catégorie 3 : adhésions
# / Category 3: memberships
# ============================================================================


def decompter_les_adhesions(lieu):
    """
    Décompte des adhésions (lecture seule).
    / Count of memberships (read only).
    """
    from BaseBillet.models import Membership

    adhesions = Membership.objects.all()
    nombres = {"adhesions": adhesions.count()}

    emails = emails_distincts(adhesions, "user__email")
    total_des_cotisations = (
        adhesions.aggregate(total=Sum("contribution_value"))["total"] or 0
    )
    abonnements_stripe = adhesions.exclude(stripe_id_subscription__isnull=True).exclude(
        stripe_id_subscription=""
    )
    lignes = [
        f"{nombres['adhesions']} adhésions, {ecrire_une_plage_de_dates(adhesions, 'date_added')}, "
        f"total des cotisations {total_des_cotisations:.2f} €",
        f"{nombres['adhesions']} adhésions de {len(emails)} personnes : "
        f"{ecrire_les_premiers_exemples(emails)}",
        f"{adhesions.filter(user__isnull=True).count()} adhésions sans compte",
    ]
    nombre_d_abonnements = abonnements_stripe.count()
    if nombre_d_abonnements > 0:
        lignes.append(
            f"ATTENTION — {nombre_d_abonnements} abonnements Stripe : Stripe continuera de "
            f"prélever. Les annuler dans Stripe AVANT : "
            f"{ecrire_les_premiers_exemples(emails_distincts(abonnements_stripe, 'user__email'))}"
        )
    return {
        "nombres": nombres,
        "total": sum(nombres.values()),
        "lignes": lignes,
        "blocage": None,
    }


def supprimer_les_adhesions(lieu):
    """
    Supprime toutes les adhésions. / Deletes every membership.
    """
    from BaseBillet.models import Membership

    nombres_supprimes = {"adhesions": Membership.objects.count()}
    Membership.objects.all().delete()
    return nombres_supprimes


# ============================================================================
# Catégorie 4 : réservations de ressources
# / Category 4: resource bookings
# ============================================================================


def decompter_les_reservations_de_ressources(lieu):
    """
    Décompte des réservations de ressources (lecture seule).
    / Count of resource bookings (read only).
    """
    from booking.models import Booking

    reservations_de_ressources = Booking.objects.all()
    nombres = {"reservations_de_ressources": reservations_de_ressources.count()}

    emails = emails_distincts(reservations_de_ressources, "user__email")
    noms_des_statuts = dict(Booking._meta.get_field("status").choices)
    nombres_par_statut = (
        reservations_de_ressources.values("status")
        .annotate(nombre=Count("id"))
        .order_by("status")
    )
    texte_des_statuts = []
    for nombre_du_statut in nombres_par_statut:
        statut = nombre_du_statut["status"]
        texte_des_statuts.append(
            f"{nombre_du_statut['nombre']} {noms_des_statuts.get(statut, statut)}"
        )

    lignes = [
        f"{nombres['reservations_de_ressources']} réservations de ressources, "
        f"{ecrire_une_plage_de_dates(reservations_de_ressources, 'booked_at')}",
        f"par statut : {', '.join(texte_des_statuts) or '—'}",
        f"{nombres['reservations_de_ressources']} réservations de ressources par "
        f"{len(emails)} personnes : {ecrire_les_premiers_exemples(emails)}",
    ]
    return {
        "nombres": nombres,
        "total": sum(nombres.values()),
        "lignes": lignes,
        "blocage": None,
    }


def supprimer_les_reservations_de_ressources(lieu):
    """
    Supprime toutes les réservations de ressources. Les ressources restent.
    / Deletes every resource booking. Resources stay.
    """
    from booking.models import Booking

    nombres_supprimes = {"reservations_de_ressources": Booking.objects.count()}
    Booking.objects.all().delete()
    return nombres_supprimes


# ============================================================================
# Catégorie 5 : inscriptions de bénévoles
# / Category 5: volunteer sign-ups
# ============================================================================


def decompter_les_inscriptions_de_benevoles(lieu):
    """
    Décompte des inscriptions de bénévoles (lecture seule).
    / Count of volunteer sign-ups (read only).
    """
    from booking.models import InscriptionBenevole

    inscriptions = InscriptionBenevole.objects.all()
    nombres = {"inscriptions_de_benevoles": inscriptions.count()}

    emails = emails_distincts(inscriptions, "user__email")
    lignes = [
        f"{nombres['inscriptions_de_benevoles']} inscriptions, "
        f"{ecrire_une_plage_de_dates(inscriptions, 'created_at')}",
        f"{nombres['inscriptions_de_benevoles']} inscriptions de {len(emails)} personnes : "
        f"{ecrire_les_premiers_exemples(emails)}",
        "Les plannings, tâches, besoins et reconnaissances déjà attribuées restent.",
    ]
    return {
        "nombres": nombres,
        "total": sum(nombres.values()),
        "lignes": lignes,
        "blocage": None,
    }


def supprimer_les_inscriptions_de_benevoles(lieu):
    """
    Supprime toutes les inscriptions de bénévoles. / Deletes every volunteer sign-up.
    """
    from booking.models import InscriptionBenevole

    nombres_supprimes = {
        "inscriptions_de_benevoles": InscriptionBenevole.objects.count()
    }
    InscriptionBenevole.objects.all().delete()
    return nombres_supprimes


# ============================================================================
# Catégorie 6 : consommations des tireuses
# / Category 6: tap consumptions
# ============================================================================


def decompter_les_consommations_des_tireuses(lieu):
    """
    Décompte des sessions de service des tireuses (lecture seule).
    `HistoriqueTireuse` et `HistoriqueCarte` sont des proxys de la même table.
    / Count of tap sessions (read only). The history models are proxies of it.
    """
    from controlvanne.models import RfidSession

    sessions = RfidSession.objects.all()
    nombres = {"sessions_de_tireuse": sessions.count()}

    volume_total_en_ml = sessions.aggregate(total=Sum("volume_delta_ml"))["total"] or 0
    nombre_de_cartes = len(set(sessions.values_list("uid", flat=True)))
    lignes = [
        f"{nombres['sessions_de_tireuse']} sessions, "
        f"{ecrire_une_plage_de_dates(sessions, 'started_at')}",
        f"volume servi : {volume_total_en_ml / 1000:.2f} L, par {nombre_de_cartes} cartes",
        "Les tireuses, leurs articles et leur réglage restent.",
    ]
    return {
        "nombres": nombres,
        "total": sum(nombres.values()),
        "lignes": lignes,
        "blocage": None,
    }


def supprimer_les_consommations_des_tireuses(lieu):
    """
    Supprime toutes les sessions de service des tireuses. / Deletes every tap session.
    """
    from controlvanne.models import RfidSession

    nombres_supprimes = {"sessions_de_tireuse": RfidSession.objects.count()}
    RfidSession.objects.all().delete()
    return nombres_supprimes


# ============================================================================
# Catégorie 7 : jetons V2 du lieu
# / Category 7: the venue's V2 tokens
# ============================================================================


def les_assets_du_lieu_hors_fed(lieu):
    """
    Les monnaies V2 créées par le lieu, sauf le FED.
    / The V2 currencies created by the venue, except FED.

    Jamais le FED (ni V2 ni ancien Fedow), jamais un asset d'un autre lieu. La
    commande ne parle jamais à l'ancien Fedow.
    / Never FED, never another venue's asset, never the legacy Fedow.
    """
    from fedow_core.models import Asset

    return Asset.objects.filter(tenant_origin=lieu).exclude(category=Asset.FED)


def decompter_les_jetons_du_lieu(lieu):
    """
    Décompte des jetons V2 du lieu (lecture seule).
    / Count of the venue's V2 tokens (read only).

    Le porteur d'un jeton se lit par le compte (`Wallet.user`) ou par la carte anonyme
    (`CarteCashless.wallet_ephemere`). Le portefeuille du lieu (`Asset.wallet_origin`)
    est nommé à part.
    / A token's holder: the account, or the anonymous card. The venue wallet apart.
    """
    from AuthBillet.models import TibilletUser
    from fedow_core.models import Token, Transaction
    from QrcodeCashless.models import CarteCashless

    assets_du_lieu = les_assets_du_lieu_hors_fed(lieu)
    transactions = Transaction.objects.filter(asset__in=assets_du_lieu)
    jetons_non_nuls = Token.objects.filter(asset__in=assets_du_lieu).exclude(value=0)

    nombres = {
        "transactions": transactions.count(),
        "jetons_non_nuls": jetons_non_nuls.count(),
    }

    lignes = []
    noms_des_categories = dict(assets_du_lieu.model._meta.get_field("category").choices)
    for asset in assets_du_lieu.order_by("name"):
        transactions_de_l_asset = transactions.filter(asset=asset)
        jetons_de_l_asset = jetons_non_nuls.filter(asset=asset)
        total_des_jetons = jetons_de_l_asset.aggregate(total=Sum("value"))["total"] or 0
        lignes.append(
            f"« {asset.name} » ({noms_des_categories.get(asset.category, asset.category)}) : "
            f"{transactions_de_l_asset.count()} transactions "
            f"{ecrire_une_plage_de_dates(transactions_de_l_asset, 'datetime')} ; "
            f"{jetons_de_l_asset.count()} jetons non nuls, total {total_des_jetons / 100:.2f}"
        )

    # Les porteurs des jetons non nuls. / Holders of the non-zero tokens.
    uuids_des_portefeuilles = set(jetons_non_nuls.values_list("wallet_id", flat=True))
    uuids_des_portefeuilles_du_lieu = set(
        assets_du_lieu.values_list("wallet_origin_id", flat=True)
    )
    uuids_des_portefeuilles_des_porteurs = (
        uuids_des_portefeuilles - uuids_des_portefeuilles_du_lieu
    )

    personnes = TibilletUser.objects.filter(
        wallet__uuid__in=uuids_des_portefeuilles_des_porteurs
    )
    emails = emails_distincts(personnes, "email")
    cartes = CarteCashless.objects.filter(
        Q(wallet_ephemere__uuid__in=uuids_des_portefeuilles_des_porteurs)
        | Q(user__in=personnes)
    )
    numeros_des_cartes = set()
    for numero in cartes.values_list("number", flat=True):
        if numero:
            numeros_des_cartes.add(numero)

    lignes.append(
        f"{nombres['jetons_non_nuls']} jetons non nuls sur {len(numeros_des_cartes)} cartes "
        f"(numéros imprimés : {ecrire_les_premiers_exemples(numeros_des_cartes)}) "
        f"de {len(emails)} personnes : {ecrire_les_premiers_exemples(emails)}"
    )
    if uuids_des_portefeuilles & uuids_des_portefeuilles_du_lieu:
        lignes.append("dont le portefeuille du lieu")
    lignes.append(
        "Les portefeuilles, les cartes, les assets et les jetons restent : "
        "les jetons sont remis à 0. Le FED n'est pas touché."
    )

    # Une transaction d'un asset du lieu faite dans un AUTRE lieu (asset fédéré) :
    # la supprimer effacerait la trace d'argent de cet autre lieu.
    # / A transaction of the venue's asset made in ANOTHER venue: refused.
    blocage = None
    transactions_dans_un_autre_lieu = transactions.exclude(tenant=lieu).count()
    if transactions_dans_un_autre_lieu > 0:
        blocage = (
            f"{transactions_dans_un_autre_lieu} transactions de ces monnaies ont été "
            f"faites dans un autre lieu : les supprimer effacerait sa trace d'argent."
        )

    return {
        "nombres": nombres,
        "total": sum(nombres.values()),
        "lignes": lignes,
        "blocage": blocage,
    }


def supprimer_les_jetons_du_lieu(lieu):
    """
    Supprime les transactions des monnaies du lieu (hors FED), puis remet leurs jetons
    à 0. Les `Token`, `Wallet`, `Asset` et `CarteCashless` restent. Aucune clé
    étrangère ne pointe vers `Transaction` ni vers `Token`.
    / Deletes the venue's currencies' transactions (no FED), then zeroes their tokens.
    """
    from fedow_core.models import Token, Transaction

    assets_du_lieu = les_assets_du_lieu_hors_fed(lieu)
    transactions = Transaction.objects.filter(asset__in=assets_du_lieu)
    jetons = Token.objects.filter(asset__in=assets_du_lieu)

    nombres_supprimes = {
        "transactions": transactions.count(),
        "jetons_non_nuls": jetons.exclude(value=0).count(),
    }
    transactions.delete()
    jetons.update(value=0)
    return nombres_supprimes


# ============================================================================
# Catégorie 8 : stock
# / Category 8: stock
# ============================================================================


def decompter_le_stock(lieu):
    """
    Décompte du stock (lecture seule). / Count of the stock (read only).
    """
    from inventaire.models import MouvementStock, Stock, TypeMouvement, UniteStock

    stocks = Stock.objects.all()
    mouvements = MouvementStock.objects.all()
    stocks_a_remettre_a_zero = stocks.filter(Q(actif=True) | ~Q(quantite=0))
    nombres = {
        "mouvements_de_stock": mouvements.count(),
        "stocks_a_remettre_a_zero": stocks_a_remettre_a_zero.count(),
    }

    noms_des_types = dict(TypeMouvement.choices)
    mouvements_par_type = (
        mouvements.values("type_mouvement")
        .annotate(nombre=Count("uuid"))
        .order_by("type_mouvement")
    )
    texte_des_types = []
    for mouvement_du_type in mouvements_par_type:
        type_mouvement = mouvement_du_type["type_mouvement"]
        texte_des_types.append(
            f"{mouvement_du_type['nombre']} {noms_des_types.get(type_mouvement, type_mouvement)}"
        )

    lignes = [
        f"{stocks.count()} stocks ({stocks.filter(actif=True).count()} suivis, "
        f"{stocks.filter(actif=False).count()} non suivis ; "
        f"{stocks.filter(unite=UniteStock.CL).count()} au volume, "
        f"{stocks.filter(unite=UniteStock.GR).count()} au poids)",
        f"{nombres['mouvements_de_stock']} mouvements "
        f"({', '.join(texte_des_types) or 'aucun'}), "
        f"{ecrire_une_plage_de_dates(mouvements, 'cree_le')}",
        "Les mouvements sont supprimés. Chaque stock est gardé, à 0 et non suivi : son "
        "unité (prix au litre ou au kilo) et son seuil d'alerte restent. Le suivi se "
        "reprend produit par produit : « Reprendre le suivi » dans l'admin du stock, "
        "ou clic long sur l'article en caisse.",
    ]
    return {
        "nombres": nombres,
        "total": sum(nombres.values()),
        "lignes": lignes,
        "blocage": None,
    }


def supprimer_le_stock(lieu):
    """
    Supprime tous les mouvements de stock, puis met chaque stock à 0, non suivi.
    / Deletes every stock movement, then sets every stock to 0, not tracked.

    INDISPENSABLE : la ligne `Stock` n'est JAMAIS supprimée. Elle porte l'unité de
    vente des articles au poids ou au volume, lue même quand le suivi est coupé
    (`laboutik/views.py` `_diviseur_de_la_quantite_saisie`). Sans elle, un article
    vendu au litre est compté au kilo : son prix devient 10 fois trop bas.
    / The Stock row is NEVER deleted: it holds the unit read by the POS for weight or
    volume sales, even when tracking is off.
    """
    from inventaire.models import MouvementStock, Stock

    nombres_supprimes = {
        "mouvements_de_stock": MouvementStock.objects.count(),
        "stocks_a_remettre_a_zero": Stock.objects.filter(
            Q(actif=True) | ~Q(quantite=0)
        ).count(),
    }
    MouvementStock.objects.all().delete()
    Stock.objects.update(quantite=0, actif=False)
    return nombres_supprimes


# ============================================================================
# La liste des catégories, dans l'ordre
# / The list of categories, in order
# ============================================================================

CATEGORIES = [
    {
        "cle": "ventes_et_caisse",
        "titre": "Ventes et caisse",
        "depend_de": None,
        "decompter": decompter_les_ventes_et_la_caisse,
        "supprimer": supprimer_les_ventes_et_la_caisse,
    },
    {
        "cle": "billets_et_reservations",
        "titre": "Billets et réservations",
        "depend_de": "ventes_et_caisse",
        "decompter": decompter_les_billets_et_reservations,
        "supprimer": supprimer_les_billets_et_reservations,
    },
    {
        "cle": "adhesions",
        "titre": "Adhésions",
        "depend_de": "ventes_et_caisse",
        "decompter": decompter_les_adhesions,
        "supprimer": supprimer_les_adhesions,
    },
    {
        "cle": "reservations_de_ressources",
        "titre": "Réservations de ressources",
        "depend_de": "ventes_et_caisse",
        "decompter": decompter_les_reservations_de_ressources,
        "supprimer": supprimer_les_reservations_de_ressources,
    },
    {
        "cle": "inscriptions_de_benevoles",
        "titre": "Inscriptions de bénévoles",
        "depend_de": None,
        "decompter": decompter_les_inscriptions_de_benevoles,
        "supprimer": supprimer_les_inscriptions_de_benevoles,
    },
    {
        "cle": "consommations_des_tireuses",
        "titre": "Consommations des tireuses",
        "depend_de": None,
        "decompter": decompter_les_consommations_des_tireuses,
        "supprimer": supprimer_les_consommations_des_tireuses,
    },
    {
        "cle": "jetons_du_lieu",
        "titre": "Jetons V2 du lieu (hors FED)",
        "depend_de": "ventes_et_caisse",
        "decompter": decompter_les_jetons_du_lieu,
        "supprimer": supprimer_les_jetons_du_lieu,
    },
    {
        "cle": "stock",
        "titre": "Stock",
        "depend_de": None,
        "decompter": decompter_le_stock,
        "supprimer": supprimer_le_stock,
    },
]


# ============================================================================
# Ce qui ne doit jamais disparaître
# / What must never disappear
# ============================================================================


def photographier_ce_qui_ne_doit_jamais_disparaitre(lieu):
    """
    Relève, avant la suppression, ce qui ne doit jamais disparaître.
    / Records, before the deletion, what must never disappear.

    - les nombres de produits, prix, événements, points de vente, responsables de
      caisse, stocks et assets du lieu ;
    - les comptes, portefeuilles et cartes cités par les objets supprimés. On ne
      compte pas TOUS les comptes : le schéma `public` est partagé, un autre lieu
      peut en créer pendant la remise à zéro.
    / Venue counts, and the accounts, wallets and cards cited by deleted objects.

    :return: dict, à comparer avec `verifier_que_rien_n_a_disparu`
    """
    from BaseBillet.models import (
        Event,
        LigneArticle,
        Membership,
        Paiement_stripe,
        Price,
        Product,
        Reservation,
    )
    from BaseBillet.models_vente import Reglement, Vente
    from booking.models import Booking, InscriptionBenevole
    from controlvanne.models import RfidSession
    from fedow_core.models import Token, Transaction
    from inventaire.models import Stock
    from laboutik.models import PointDeVente, ResponsableCaisse

    ids_des_personnes = set()
    sources_des_personnes = [
        (Reservation.objects.all(), "user_commande_id"),
        (Membership.objects.all(), "user_id"),
        (Booking.objects.all(), "user_id"),
        (InscriptionBenevole.objects.all(), "user_id"),
        (Paiement_stripe.objects.all(), "user_id"),
        (Vente.objects.all(), "client_id"),
        (Vente.objects.all(), "operateur_id"),
    ]
    for queryset, champ in sources_des_personnes:
        for identifiant in queryset.values_list(champ, flat=True).distinct():
            if identifiant is not None:
                ids_des_personnes.add(identifiant)

    assets_du_lieu = les_assets_du_lieu_hors_fed(lieu)
    ids_des_portefeuilles = set()
    sources_des_portefeuilles = [
        (Token.objects.filter(asset__in=assets_du_lieu), "wallet_id"),
        (Reglement.objects.all(), "wallet_id"),
        (LigneArticle.objects.all(), "wallet_id"),
    ]
    for queryset, champ in sources_des_portefeuilles:
        for identifiant in queryset.values_list(champ, flat=True).distinct():
            if identifiant is not None:
                ids_des_portefeuilles.add(identifiant)

    ids_des_cartes = set()
    sources_des_cartes = [
        (Reglement.objects.all(), "carte_id"),
        (LigneArticle.objects.all(), "carte_id"),
        (Vente.objects.all(), "carte_id"),
        (RfidSession.objects.all(), "carte_id"),
        (Transaction.objects.filter(asset__in=assets_du_lieu), "card_id"),
    ]
    for queryset, champ in sources_des_cartes:
        for identifiant in queryset.values_list(champ, flat=True).distinct():
            if identifiant is not None:
                ids_des_cartes.add(identifiant)

    return {
        "nombres_du_lieu": {
            "produits": Product.objects.count(),
            "prix": Price.objects.count(),
            "evenements": Event.objects.count(),
            "points_de_vente": PointDeVente.objects.count(),
            "responsables_de_caisse": ResponsableCaisse.objects.count(),
            "stocks": Stock.objects.count(),
            "assets_du_lieu": assets_du_lieu.count(),
            "jetons_du_lieu": Token.objects.filter(asset__in=assets_du_lieu).count(),
        },
        "ids_des_personnes": ids_des_personnes,
        "ids_des_portefeuilles": ids_des_portefeuilles,
        "ids_des_cartes": ids_des_cartes,
    }


def verifier_que_rien_n_a_disparu(lieu, photo_d_avant):
    """
    Compare l'état d'après la suppression avec la photo d'avant.
    / Compares the state after the deletion with the photo taken before.

    :return: list — les anomalies (phrases en français) ; vide si rien n'a disparu
    """
    from AuthBillet.models import TibilletUser, Wallet
    from QrcodeCashless.models import CarteCashless

    anomalies = []
    photo_d_apres = photographier_ce_qui_ne_doit_jamais_disparaitre(lieu)
    for nom, nombre_avant in photo_d_avant["nombres_du_lieu"].items():
        nombre_apres = photo_d_apres["nombres_du_lieu"][nom]
        if nombre_apres != nombre_avant:
            anomalies.append(f"{nom} : {nombre_avant} avant, {nombre_apres} après")

    verifications_par_identifiant = [
        ("comptes", TibilletUser, photo_d_avant["ids_des_personnes"]),
        ("portefeuilles", Wallet, photo_d_avant["ids_des_portefeuilles"]),
        ("cartes", CarteCashless, photo_d_avant["ids_des_cartes"]),
    ]
    for nom, modele, identifiants in verifications_par_identifiant:
        nombre_encore_la = modele.objects.filter(pk__in=identifiants).count()
        if nombre_encore_la != len(identifiants):
            anomalies.append(
                f"{nom} : {len(identifiants) - nombre_encore_la} ont disparu sur {len(identifiants)}"
            )
    return anomalies


def verifier_les_chaines_et_les_soldes(lieu, cles_acceptees):
    """
    Vérifie, après la suppression, les chaînes d'empreintes et les soldes des jetons.
    / Checks, after the deletion, the fingerprint chains and the token balances.

    :return: list — les anomalies (phrases en français) ; vide si tout est juste
    """
    from comptabilite.integrite import (
        verifier_chaine_clotures,
        verifier_continuite_des_journees,
    )
    from fedow_core.models import Token, Transaction
    from laboutik.integrity import verifier_chaine_ventes
    from laboutik.models import LaboutikConfiguration

    anomalies = []

    if "ventes_et_caisse" in cles_acceptees:
        cle_hmac_du_lieu = LaboutikConfiguration.get_solo().get_hmac_key()
        if cle_hmac_du_lieu:
            for anomalie in verifier_chaine_ventes(cle_hmac_du_lieu):
                anomalies.append(f"chaîne des ventes : {anomalie['raison']}")
            for anomalie in verifier_chaine_clotures(cle_hmac_du_lieu):
                anomalies.append(f"chaîne des clôtures : {anomalie['raison']}")
        for anomalie in verifier_continuite_des_journees():
            anomalies.append(f"continuité des journées : {anomalie['raison']}")

    if "jetons_du_lieu" in cles_acceptees:
        # Toutes les transactions de ces monnaies sont supprimées : la somme de leurs
        # transactions vaut 0, chaque jeton doit donc valoir 0
        # (règle de verify_transactions._verifier_soldes).
        # / Every transaction is gone, so every token must be worth 0.
        assets_du_lieu = les_assets_du_lieu_hors_fed(lieu)
        if Transaction.objects.filter(asset__in=assets_du_lieu).exists():
            anomalies.append("jetons : il reste des transactions")
        if Token.objects.filter(asset__in=assets_du_lieu).exclude(value=0).exists():
            anomalies.append("jetons : un jeton ne vaut pas 0")

    return anomalies


# ============================================================================
# La commande
# / The command
# ============================================================================


class Command(BaseCommand):
    help = (
        "Remet à zéro les ventes d'un lieu (fin du mode école) : décompte, OUI par "
        "catégorie, confirmation globale, une seule transaction. "
        "/ Resets a venue's sales (end of training mode)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "schema_name", help="Le schéma du lieu / The venue's schema"
        )

    def handle(self, *args, **options):
        """
        FLUX :
        1. le lieu (refus si inconnu ou `public`) ;
        2. pour chaque catégorie : décompte, puis question ;
        3. confirmation globale (retaper le schéma) ;
        4. exécution dans une seule transaction (`executer_la_remise_a_zero`) ;
        5. compte rendu.
        / Flow: venue, per-category count and question, global confirmation, run.
        """
        from Customers.models import Client

        schema_name = options["schema_name"]
        if schema_name == "public":
            raise CommandError("Le schéma public n'est pas un lieu.")
        lieu = Client.objects.filter(schema_name=schema_name).first()
        if lieu is None:
            raise CommandError(f"Aucun lieu avec le schéma « {schema_name} ».")

        with tenant_context(lieu):
            self.derouler_la_remise_a_zero(lieu)

    def derouler_la_remise_a_zero(self, lieu):
        """
        Le décompte et les questions, puis l'exécution. Dans `tenant_context(lieu)`.
        / Count and questions, then the run. Inside tenant_context(lieu).
        """
        domaine_principal = lieu.get_primary_domain()
        self.stdout.write(
            self.style.MIGRATE_HEADING(
                f"\nREMISE À ZÉRO DES VENTES — {lieu.name} "
                f"({domaine_principal.domain if domaine_principal else 'sans domaine'}, "
                f"schéma {lieu.schema_name})"
            )
        )
        self.stdout.write(
            "Tout ce qui a été fait avant cette commande devient du « mode école ». "
            "Rien n'est supprimé avant la confirmation finale."
        )

        decomptes_affiches = {}
        etats_des_categories = {}
        categories_acceptees = []

        for numero, categorie in enumerate(CATEGORIES, start=1):
            cle = categorie["cle"]
            titre = categorie["titre"]
            self.stdout.write(self.style.MIGRATE_HEADING(f"\n{numero}. {titre}"))

            decompte = categorie["decompter"](lieu)
            decomptes_affiches[cle] = decompte
            for ligne in decompte["lignes"]:
                self.stdout.write(f"   {ligne}")

            # Une catégorie dont la catégorie mère est refusée n'est pas proposée.
            # / A category whose parent was refused is not offered.
            cle_de_la_categorie_mere = categorie["depend_de"]
            if (
                cle_de_la_categorie_mere
                and etats_des_categories[cle_de_la_categorie_mere] == "refusee"
            ):
                self.stdout.write(
                    self.style.WARNING(
                        "   Non proposée : elle dépend de « Ventes et caisse », qui est gardée. Gardée."
                    )
                )
                etats_des_categories[cle] = "refusee"
                continue

            if decompte["blocage"]:
                self.stdout.write(
                    self.style.ERROR(f"   BLOQUÉE : {decompte['blocage']} Gardée.")
                )
                etats_des_categories[cle] = "refusee"
                continue

            if decompte["total"] == 0:
                self.stdout.write("   Rien à supprimer.")
                etats_des_categories[cle] = "vide"
                continue

            reponse = input(
                f"   Tapez OUI pour supprimer : {titre} (ou Entrée pour garder) : "
            )
            if reponse.strip() == REPONSE_QUI_VAUT_OUI:
                etats_des_categories[cle] = "acceptee"
                categories_acceptees.append(categorie)
            else:
                self.stdout.write("   Gardée.")
                etats_des_categories[cle] = "refusee"

        if not categories_acceptees:
            self.stdout.write(
                self.style.SUCCESS("\nAucune catégorie acceptée : rien n'est supprimé.")
            )
            return

        # La confirmation globale. / The global confirmation.
        self.stdout.write(
            self.style.MIGRATE_HEADING("\nRÉCAPITULATIF — sera supprimé :")
        )
        for categorie in categories_acceptees:
            nombres = decomptes_affiches[categorie["cle"]]["nombres"]
            details = []
            for nom, nombre in nombres.items():
                if nombre:
                    details.append(f"{nombre} {nom}")
            self.stdout.write(f"   {categorie['titre']} : {', '.join(details)}")
        reponse_globale = input(
            f"\nPour tout supprimer, retapez le nom du schéma ({lieu.schema_name}) : "
        )
        if reponse_globale.strip() != lieu.schema_name:
            self.stdout.write(
                self.style.WARNING("Confirmation différente : rien n'est supprimé.")
            )
            return

        nombres_supprimes = self.executer_la_remise_a_zero(
            lieu, categories_acceptees, decomptes_affiches
        )

        self.stdout.write(self.style.SUCCESS("\nREMISE À ZÉRO FAITE :"))
        for categorie in categories_acceptees:
            nombres = nombres_supprimes[categorie["cle"]]
            details = []
            for nom, nombre in nombres.items():
                details.append(f"{nombre} {nom}")
            self.stdout.write(f"   {categorie['titre']} : {', '.join(details)}")
        self.stdout.write(
            self.style.SUCCESS(
                "Vérifications passées : chaînes d'empreintes, soldes des jetons, "
                "rien d'autre n'a disparu."
            )
        )
        logger.warning(
            f"Remise à zéro des ventes (mode école) du lieu {lieu.schema_name} : "
            f"{nombres_supprimes}"
        )

    def executer_la_remise_a_zero(self, lieu, categories_acceptees, decomptes_affiches):
        """
        Supprime les catégories acceptées, dans une seule transaction.
        / Deletes the accepted categories, in one transaction.

        1. Les deux verrous du lieu, mêmes noms que `encaisser_vente`
           (BaseBillet/services_vente.py) et `comptabilite/tasks.py` : un encaissement
           ou une clôture en cours attend la fin de la remise à zéro.
        2. Le décompte refait sous les verrous : s'il a changé depuis l'affichage, tout
           est annulé.
        3. La photo de ce qui ne doit jamais disparaître.
        4. Les suppressions, dans l'ordre des catégories.
        5. Les vérifications. Une anomalie annule tout.
        / Locks, recount, photo, deletions, checks. Any anomaly rolls everything back.

        :return: dict {cle de la catégorie: {nom: nombre supprimé}}
        """
        cles_acceptees = []
        for categorie in categories_acceptees:
            cles_acceptees.append(categorie["cle"])

        try:
            with transaction.atomic():
                with connection.cursor() as curseur:
                    curseur.execute(
                        "SELECT pg_advisory_xact_lock(hashtext(%s))",
                        [f"vente-{connection.schema_name}"],
                    )
                    curseur.execute(
                        "SELECT pg_advisory_xact_lock(hashtext(%s))",
                        [f"cloture-{connection.schema_name}"],
                    )

                for categorie in categories_acceptees:
                    decompte_sous_verrou = categorie["decompter"](lieu)
                    nombres_affiches = decomptes_affiches[categorie["cle"]]["nombres"]
                    if decompte_sous_verrou["nombres"] != nombres_affiches:
                        raise CommandError(
                            f"« {categorie['titre']} » a changé depuis le décompte "
                            f"({nombres_affiches} → {decompte_sous_verrou['nombres']}). "
                            f"Rien n'est supprimé : relancez la commande."
                        )

                photo_d_avant = photographier_ce_qui_ne_doit_jamais_disparaitre(lieu)

                nombres_supprimes = {}
                for categorie in categories_acceptees:
                    nombres_supprimes[categorie["cle"]] = categorie["supprimer"](lieu)

                anomalies = verifier_les_chaines_et_les_soldes(lieu, cles_acceptees)
                anomalies += verifier_que_rien_n_a_disparu(lieu, photo_d_avant)
                if anomalies:
                    raise CommandError(
                        "Vérification échouée, rien n'est supprimé : "
                        + " ; ".join(anomalies)
                    )
        except Exception:
            # INDISPENSABLE après une annulation (tests/PIEGES.md 15.1) : le rollback
            # remet aussi le `search_path` de PostgreSQL d'avant, mais django-tenants
            # croit l'avoir déjà posé. Ce rappel le lui fait reposer.
            # / REQUIRED after a rollback: django-tenants must set the search_path again.
            connection.set_tenant(connection.tenant)
            raise

        return nombres_supprimes
