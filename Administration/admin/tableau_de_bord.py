"""
Les chiffres du tableau de bord de l'admin : le chiffre d'affaires des trois dernières
journées de service, les réservations des trois prochains événements, et ce qui reste
sur le portefeuille du lieu, les comptes et les cartes dans ses monnaies (le FED à la
fin, lu chez l'ancien Fedow).
/ The admin dashboard figures: revenue of the last three service days, bookings of the
next three events, and the balances of the venue's currencies (FED last).

LOCALISATION : Administration/admin/tableau_de_bord.py

LECTURE SEULE : ce module ne fait que lire. Il n'écrit rien en base et ne propose
aucune action. Il réutilise les définitions de l'app `comptabilite` sans les modifier :
- le chiffre d'affaires est celui du rapport comptable
  (`RapportDesVentes._articles_du_chiffre_d_affaires`) : ventes réglées, en euros,
  articles du chiffre d'affaires (les recharges n'en font pas partie), avoirs déduits ;
- la journée de service est découpée comme les clôtures J automatiques : elle commence
  au seuil du filet (heure de fermeture du lieu + 2 h, `comptabilite/tasks.py`).
/ Read-only: reuses the accounting report's revenue and the automatic J closure's
service day, without changing them.

FLUX :
`Administration/admin/dashboard.py:dashboard_callback` → `chiffres_du_tableau_de_bord()`
→ gabarit `admin/partials/dashboard_chiffres.html` (inclus par `admin/index.html`).

Tests : tests/pytest/test_admin_tableau_de_bord_chiffres.py
"""

import logging
from datetime import timedelta

from django.core.cache import cache
from django.db import connection
from django.db.models import Case, CharField, Count, Q, Sum, Value, When
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from BaseBillet.models import (
    Configuration,
    Event,
    LigneArticle,
    PaymentMethod,
    Product,
    SaleOrigin,
)
from BaseBillet.models_vente import Reglement, Vente
from BaseBillet.services_vente import PREFIXE_DE_LA_CLE_D_UN_VIREMENT_RECU
from comptabilite.presentation import (
    codes_des_moyens_dans_l_ordre,
    euros_a_la_francaise,
    montant_a_la_francaise_dans_l_unite,
)
from comptabilite.rapport import (
    CLE_PLUSIEURS_MOYENS,
    MODE_CALENDAIRE,
    MOYENS_CASHLESS,
    MOYENS_HORS_ARGENT,
    NATURES_DU_CHIFFRE_D_AFFAIRES,
    RapportDesVentes,
    nom_du_moyen_de_paiement,
)
from comptabilite.models import ClotureCaisse
from comptabilite.tasks import _seuil_courant_du_filet, _seuil_du_filet_d_un_jour
from crowds.models import Contribution, GlobalFunding
from AuthBillet.models import Wallet
from Customers.models import lieu_en_moteur_legacy
from fedow_connect.fedow_api import FedowAPI
from fedow_connect.models import FedowConfig
from fedow_core.models import Asset, Token
from laboutik.plan_comptable import noms_des_monnaies

logger = logging.getLogger(__name__)

# Les apps du chiffre d'affaires, dans l'ordre d'affichage. Chaque article vendu va
# dans UNE seule app, choisie par `_app_de_l_article()`.
# / Revenue apps, in display order. Each sold item goes into ONE app.
APP_LABOUTIK = "laboutik"
APP_QRCODE = "qrcode"
APP_RESERVATION = "reservation"
APP_RESSOURCE = "ressource"
APP_BUDGET_CONTRIBUTIF = "budget_contributif"
APP_ADHESION = "adhesion"
APP_AUTRE = "autre"

APPS_DU_CHIFFRE_D_AFFAIRES = [
    (APP_LABOUTIK, _("LaBoutik (caisse)")),
    (APP_QRCODE, _("Paiements QR code / NFC")),
    (APP_RESERVATION, _("Réservations (billetterie)")),
    (APP_RESSOURCE, _("Ressources")),
    (APP_BUDGET_CONTRIBUTIF, _("Budget contributif")),
    (APP_ADHESION, _("Adhésions")),
    (APP_AUTRE, _("Autre")),
]

# Le nombre de journées et d'événements affichés.
# / Number of days and events shown.
NOMBRE_DE_JOURNEES_AFFICHEES = 3
NOMBRE_D_EVENEMENTS_AFFICHES = 3

# Les chemins vers le produit depuis un article vendu : son type (`categorie_article`)
# et sa méthode de caisse (renseignée = produit vendu à la caisse, cf. POSProduct).
# / Paths to the product from a sold item: its type and its POS method.
CHEMIN_DU_TYPE_DE_PRODUIT = "pricesold__productsold__product__categorie_article"
CHEMIN_DE_LA_METHODE_DE_CAISSE = "pricesold__productsold__product__methode_caisse"


def _app_de_l_article():
    """
    L'expression SQL qui donne l'app de chaque article vendu.
    / The SQL expression giving the app of each sold item.

    L'app vient du PRODUIT, pas de l'endroit de la vente : un billet vendu à la caisse
    compte dans « Réservations ». Les règles sont lues dans l'ordre, la première qui
    correspond gagne :
    1. l'article est lié à une contribution du budget contributif → Budget contributif
       (le produit « crowdfunding » est de type « aucun » : seul ce lien le reconnaît) ;
    2. l'article est lié à une réservation de ressource, ou son produit est une
       ressource → Ressources ;
    3. l'article est lié à une réservation d'événement, ou son produit est un billet
       ou une réservation gratuite → Réservations ;
    4. l'article est lié à une adhésion, ou son produit est une adhésion → Adhésions ;
    5. la vente est un paiement par QR code ou NFC depuis le compte d'une personne
       (origine QR ou NFC, produit « paiement QR code ») → Paiements QR code / NFC ;
    6. le produit est un produit de caisse (méthode de caisse renseignée), ou la vente
       est faite à la caisse ou à la tireuse → LaBoutik (un avoir fait dans l'admin
       sur un produit de caisse y va aussi) ;
    7. tout le reste → Autre.
    / The app comes from the PRODUCT, not from where it was sold. First match wins.

    `pk__in` et non une jointure : une jointure vers les contributions doublerait la
    somme d'un article lié à deux contributions. `pk__in` et non `Exists` : Postgres
    lit les deux petites tables une seule fois. Avec `Exists`, il estime un coût énorme
    et lance sa compilation JIT, qui coûte une demi-seconde par journée.
    / pk__in, not a join (would double an item) nor Exists (triggers a costly JIT).
    """
    articles_lies_a_une_contribution = Contribution.objects.filter(
        ligne_article__isnull=False
    ).values("ligne_article")
    articles_lies_a_un_financement_global = GlobalFunding.objects.filter(
        ligne_article__isnull=False
    ).values("ligne_article")
    article_lie_a_une_contribution = Q(pk__in=articles_lies_a_une_contribution) | Q(
        pk__in=articles_lies_a_un_financement_global
    )

    return Case(
        When(article_lie_a_une_contribution, then=Value(APP_BUDGET_CONTRIBUTIF)),
        When(
            Q(booking__isnull=False)
            | Q(**{CHEMIN_DU_TYPE_DE_PRODUIT: Product.RESOURCE}),
            then=Value(APP_RESSOURCE),
        ),
        When(
            Q(reservation__isnull=False)
            | Q(
                **{
                    f"{CHEMIN_DU_TYPE_DE_PRODUIT}__in": [
                        Product.BILLET,
                        Product.FREERES,
                    ]
                }
            ),
            then=Value(APP_RESERVATION),
        ),
        When(
            Q(membership__isnull=False)
            | Q(**{CHEMIN_DU_TYPE_DE_PRODUIT: Product.ADHESION}),
            then=Value(APP_ADHESION),
        ),
        When(
            Q(vente__origine__in=[SaleOrigin.QRCODE_MA, SaleOrigin.NFC_MA])
            | Q(**{CHEMIN_DU_TYPE_DE_PRODUIT: Product.QRCODE_MA}),
            then=Value(APP_QRCODE),
        ),
        When(
            Q(**{f"{CHEMIN_DE_LA_METHODE_DE_CAISSE}__isnull": False})
            | Q(vente__origine__in=[SaleOrigin.LABOUTIK, SaleOrigin.TIREUSE]),
            then=Value(APP_LABOUTIK),
        ),
        default=Value(APP_AUTRE),
        output_field=CharField(),
    )


# La case « plusieurs moyens » : une clé (moyen, monnaie) comme les autres.
# / The "several methods" cell: a (method, currency) key like the others.
CLE_DES_VENTES_A_PLUSIEURS_MOYENS = (CLE_PLUSIEURS_MOYENS, "")


def _reglements_nets_par_vente(ventes_de_la_periode):
    """
    Les règlements NETS de chaque vente, par moyen et par monnaie, en centimes.
    / Each sale's NET payments, by method and currency, in cents.

    C'est la règle de `reglements_nets_de_la_vente` (laboutik/affichage_des_ventes.py) :
    les règlements de la vente ET de ses ventes CORRECTION, additionnés. Une vente payée
    en espèces puis corrigée en CB vaut 0 en espèces et le montant en CB. Elle est écrite
    ici en deux requêtes groupées (`values` + `Sum`), sans charger un seul objet : le
    tableau de bord doit rester rapide un soir de festival. L'offert et les points
    (`MOYENS_HORS_ARGENT`) ne sont pas des moyens d'argent ; un net nul est retiré.
    / Same rule as `reglements_nets_de_la_vente`, in two grouped queries, no object
    loaded. Offered and points left out; zero nets removed.

    :param ventes_de_la_periode: un queryset qui donne les pk des ventes
    :return: dict {pk de la vente: {(moyen, uuid de la monnaie ou ""): centimes}}
    """
    sommes_des_reglements_des_ventes = (
        Reglement.objects.filter(vente__in=ventes_de_la_periode)
        .exclude(moyen__in=MOYENS_HORS_ARGENT)
        .values("vente", "moyen", "asset")
        .annotate(montant_en_centimes=Sum("montant"))
        .order_by()
    )
    sommes_des_reglements_des_corrections = (
        Reglement.objects.filter(
            vente__vente_liee__in=ventes_de_la_periode,
            vente__nature=Vente.Nature.CORRECTION,
        )
        .exclude(moyen__in=MOYENS_HORS_ARGENT)
        .values("vente__vente_liee", "moyen", "asset")
        .annotate(montant_en_centimes=Sum("montant"))
        .order_by()
    )

    nets_par_vente = {}
    for somme in sommes_des_reglements_des_ventes:
        nets_de_la_vente = nets_par_vente.setdefault(somme["vente"], {})
        cle_du_moyen = (somme["moyen"], str(somme["asset"] or ""))
        nets_de_la_vente[cle_du_moyen] = (
            nets_de_la_vente.get(cle_du_moyen, 0) + somme["montant_en_centimes"]
        )
    for somme in sommes_des_reglements_des_corrections:
        nets_de_la_vente = nets_par_vente.setdefault(somme["vente__vente_liee"], {})
        cle_du_moyen = (somme["moyen"], str(somme["asset"] or ""))
        nets_de_la_vente[cle_du_moyen] = (
            nets_de_la_vente.get(cle_du_moyen, 0) + somme["montant_en_centimes"]
        )

    # Un moyen corrigé à zéro n'est plus un moyen de la vente.
    # / A method corrected down to zero is no longer one of the sale's methods.
    for identifiant_de_la_vente, nets_de_la_vente in nets_par_vente.items():
        nets_non_nuls = {}
        for cle_du_moyen, montant in nets_de_la_vente.items():
            if montant != 0:
                nets_non_nuls[cle_du_moyen] = montant
        nets_par_vente[identifiant_de_la_vente] = nets_non_nuls
    return nets_par_vente


def _repartir_la_vente_par_moyen(
    montant_par_app, nets_par_moyen, a_des_articles_hors_ca
):
    """
    Répartit le chiffre d'affaires d'UNE vente entre ses moyens de paiement.
    / Splits ONE sale's revenue across its payment methods.

    - Un seul moyen : toute la vente va à ce moyen.
    - Plusieurs moyens, une seule app, aucun article hors chiffre d'affaires (recharge,
      écart) : la vente se répartit EXACTEMENT comme ses règlements nets (ex. 5 € en
      espèces + 5,50 € en monnaie locale). La somme des règlements nets vaut alors le
      chiffre d'affaires de la vente ; si ce n'est pas le cas, on ne répartit pas.
    - Sinon (plusieurs apps ET plusieurs moyens, ou une recharge payée avec plusieurs
      moyens) : on ne sait pas quel moyen a payé quel article. La vente va dans
      « Plusieurs moyens », comme dans le rapport comptable. Rien n'est inventé.
    / One method: all to it. Several methods, one app, nothing off revenue: split exactly
    like the net payments. Otherwise "several methods": nothing is made up.

    :param montant_par_app: dict {code de l'app: centimes} de la vente
    :param nets_par_moyen: dict {(moyen, monnaie): centimes} de la vente
    :param a_des_articles_hors_ca: la vente a-t-elle un article hors chiffre d'affaires
    :return: liste de (code de l'app, clé du moyen, centimes)
    """
    repartition = []

    if len(nets_par_moyen) == 1:
        cle_du_seul_moyen = list(nets_par_moyen.keys())[0]
        for code_de_l_app, montant in montant_par_app.items():
            repartition.append((code_de_l_app, cle_du_seul_moyen, montant))
        return repartition

    une_seule_app = len(montant_par_app) == 1
    les_reglements_couvrent_la_vente = sum(nets_par_moyen.values()) == sum(
        montant_par_app.values()
    )
    repartition_exacte_possible = (
        len(nets_par_moyen) > 1
        and une_seule_app
        and not a_des_articles_hors_ca
        and les_reglements_couvrent_la_vente
    )
    if repartition_exacte_possible:
        code_de_la_seule_app = list(montant_par_app.keys())[0]
        for cle_du_moyen, montant in nets_par_moyen.items():
            repartition.append((code_de_la_seule_app, cle_du_moyen, montant))
        return repartition

    for code_de_l_app, montant in montant_par_app.items():
        repartition.append((code_de_l_app, CLE_DES_VENTES_A_PLUSIEURS_MOYENS, montant))
    return repartition


def _chiffre_d_affaires_par_app_et_par_moyen(debut, fin):
    """
    Le chiffre d'affaires TTC d'une période, par app puis par moyen de paiement, en
    centimes.
    / The period's revenue incl. tax, by app then by payment method, in cents.

    QUATRE requêtes, toutes groupées en base (`values` + `Sum`) : aucun objet chargé,
    quel que soit le nombre de ventes. Python ne fait qu'additionner les lignes rendues
    (une par vente, app et moyen).
    / FOUR grouped queries, no object loaded; Python only adds up the returned rows.

    Un avoir est une vente à part : il prend le moyen par lequel il a été remboursé.
    / A credit note is a sale of its own: it takes the method it was refunded by.

    :param debut: début de la période (datetime avec fuseau), inclus
    :param fin: fin de la période (datetime avec fuseau), exclue
    :return: dict {code de l'app: {(moyen, uuid de la monnaie ou ""): centimes}}
    """
    # Seul le chiffre d'affaires est lu ici : le mode ne le change pas. Calendaire, car
    # le tableau de bord lit des fenêtres de dates.
    # / Only revenue is read: the mode does not change it. Calendar: date windows.
    articles_du_chiffre_d_affaires = RapportDesVentes(
        debut, fin, mode=MODE_CALENDAIRE
    )._articles_du_chiffre_d_affaires()
    ventes_de_la_periode = articles_du_chiffre_d_affaires.values("vente")

    # 1. Le chiffre d'affaires de chaque vente, par app. `order_by()` vide : un tri par
    #    défaut du modèle s'ajouterait au GROUP BY et couperait les sommes en morceaux.
    # / 1. Each sale's revenue by app. Empty order_by() keeps the GROUP BY whole.
    sommes_par_vente_et_par_app = (
        articles_du_chiffre_d_affaires.annotate(app=_app_de_l_article())
        .values("vente", "app")
        .annotate(total_ttc_en_centimes=Sum("total_ttc"))
        .order_by()
    )
    montant_par_app_de_chaque_vente = {}
    for somme in sommes_par_vente_et_par_app:
        montant = somme["total_ttc_en_centimes"] or 0
        if montant == 0:
            continue
        montant_par_app = montant_par_app_de_chaque_vente.setdefault(somme["vente"], {})
        montant_par_app[somme["app"]] = montant

    # 2 et 3. Les règlements nets de chaque vente.
    # / 2 and 3. Each sale's net payments.
    nets_par_vente = _reglements_nets_par_vente(ventes_de_la_periode)

    # 4. Les ventes qui ont un article hors chiffre d'affaires (recharge, écart).
    # / 4. Sales holding an off-revenue item (top-up, gap).
    ventes_avec_des_articles_hors_ca = set(
        LigneArticle.objects.filter(
            vente__in=ventes_de_la_periode,
            hors_chiffre_affaires=True,
        )
        .exclude(total_ttc=0)
        .values_list("vente", flat=True)
        .distinct()
    )

    total_par_app_et_par_moyen = {}
    for (
        identifiant_de_la_vente,
        montant_par_app,
    ) in montant_par_app_de_chaque_vente.items():
        repartition = _repartir_la_vente_par_moyen(
            montant_par_app,
            nets_par_vente.get(identifiant_de_la_vente, {}),
            identifiant_de_la_vente in ventes_avec_des_articles_hors_ca,
        )
        for code_de_l_app, cle_du_moyen, montant in repartition:
            total_par_moyen = total_par_app_et_par_moyen.setdefault(code_de_l_app, {})
            total_par_moyen[cle_du_moyen] = (
                total_par_moyen.get(cle_du_moyen, 0) + montant
            )
    return total_par_app_et_par_moyen


def _nom_du_moyen(cle_du_moyen, nom_par_uuid_de_monnaie):
    """
    Le nom lisible d'un moyen. Même règle que l'écran des ventes
    (`reglements_pour_l_affichage`) : un moyen cashless prend le nom de sa monnaie
    (« Monnaie locale du lieu », « Jetons cadeau »…), la monnaie fédérée son nom courant.
    / A method's readable name: a cashless method takes its currency's name, as on the
    sales screen.

    :param cle_du_moyen: (code du moyen, uuid de la monnaie ou "")
    :param nom_par_uuid_de_monnaie: dict de `noms_des_monnaies`
    """
    code_du_moyen, uuid_de_la_monnaie = cle_du_moyen
    if code_du_moyen == CLE_PLUSIEURS_MOYENS:
        return gettext("Plusieurs moyens")

    nom_de_la_monnaie = nom_par_uuid_de_monnaie.get(uuid_de_la_monnaie, "")
    if code_du_moyen in MOYENS_CASHLESS and nom_de_la_monnaie != "":
        return nom_de_la_monnaie
    if code_du_moyen == PaymentMethod.STRIPE_FED:
        return gettext("Monnaie fédérée")
    return nom_du_moyen_de_paiement(code_du_moyen)


def _cles_des_moyens_dans_l_ordre(cles_des_moyens, nom_par_uuid_de_monnaie):
    """
    Les clés (moyen, monnaie) dans l'ordre du rapport comptable
    (`codes_des_moyens_dans_l_ordre` : comptoir, autres moyens, cashless, plusieurs
    moyens), puis par nom de monnaie pour un même moyen.
    / (method, currency) keys in the report's order, then by currency name.
    """
    codes_des_moyens = {}
    for code_du_moyen, _uuid in cles_des_moyens:
        codes_des_moyens[code_du_moyen] = True

    cles_dans_l_ordre = []
    for code_du_moyen in codes_des_moyens_dans_l_ordre(codes_des_moyens):
        cles_de_ce_moyen = []
        for cle_du_moyen in cles_des_moyens:
            if cle_du_moyen[0] == code_du_moyen:
                cles_de_ce_moyen.append(cle_du_moyen)
        cles_de_ce_moyen.sort(
            key=lambda cle: _nom_du_moyen(cle, nom_par_uuid_de_monnaie)
        )
        cles_dans_l_ordre.extend(cles_de_ce_moyen)
    return cles_dans_l_ordre


def _journees_de_service(configuration, maintenant):
    """
    Les trois dernières journées de service, de la plus récente à la plus ancienne.
    / The last three service days, newest first.

    Une journée de service commence au seuil du filet (heure de fermeture + 2 h) et
    finit au seuil du lendemain : une soirée qui passe minuit reste sur une journée.
    La journée en cours finit maintenant.
    / A service day runs from one net threshold to the next; the current one ends now.

    LIMITE : une clôture J faite à la main AVANT le seuil (ex. à 1 h) commence la J
    suivante plus tôt. Les ventes entre cette clôture et le seuil restent ici sur la
    journée précédente.
    / A manual J closure before the threshold starts the next J earlier; such sales
    stay on the previous day here.

    :param configuration: la `Configuration` du lieu
    :param maintenant: le moment présent (datetime avec fuseau)
    :return: liste de dicts {debut, fin, jour, jour_lisible, heures_lisibles} ;
        debut et fin en heure locale du lieu
    """
    fuseau_du_lieu = configuration.get_tzinfo()
    maintenant_local = timezone.localtime(maintenant, fuseau_du_lieu)

    debut_de_la_journee_en_cours = _seuil_courant_du_filet(
        maintenant_local, configuration.heure_de_fermeture
    ).astimezone(fuseau_du_lieu)

    journees = [
        {
            "debut": debut_de_la_journee_en_cours,
            "fin": maintenant_local,
            "jour": debut_de_la_journee_en_cours.date(),
        }
    ]

    # Les journées d'avant : chacune finit là où la suivante commence.
    # / Earlier days: each ends where the next one starts.
    for nombre_de_jours_en_arriere in range(1, NOMBRE_DE_JOURNEES_AFFICHEES):
        jour = debut_de_la_journee_en_cours.date() - timedelta(
            days=nombre_de_jours_en_arriere
        )
        debut_de_la_journee = _seuil_du_filet_d_un_jour(
            jour, fuseau_du_lieu, configuration.heure_de_fermeture
        ).astimezone(fuseau_du_lieu)
        fin_de_la_journee = journees[-1]["debut"]
        journees.append(
            {
                "debut": debut_de_la_journee,
                "fin": fin_de_la_journee,
                "jour": jour,
            }
        )

    # Les textes affichés sont écrits ICI, en heure locale du lieu : le filtre
    # `date` d'un gabarit convertirait l'heure dans le fuseau actif (UTC dans
    # l'admin), pas dans celui du lieu.
    # / Display texts are written here, in the venue's time: the template `date`
    # filter would convert to the active time zone (UTC in the admin).
    for journee in journees:
        journee["jour_lisible"] = date_format(journee["jour"], "D j M")
        heure_de_debut = date_format(journee["debut"], "H:i")
        heure_de_fin = date_format(journee["fin"], "H:i")
        journee["heures_lisibles"] = f"{heure_de_debut} – {heure_de_fin}"
    return journees


# Le cache des journées closes (la veille et l'avant-veille).
# / Cache of the closed days (yesterday and the day before).
#
# Une journée close ne reçoit plus de vente : son chiffre d'affaires est calculé une
# fois, puis relu dans memcached. Trois jours suffisent : la veille devient l'avant-veille
# le lendemain (même début, même fin, donc même clé), puis sort du tableau de bord.
# La journée en cours n'est jamais mise en cache.
# / A closed day gets no more sales: computed once, then read from memcached.
#
# LIMITE ACCEPTÉE : une correction de moyen de paiement faite APRÈS la fin de la journée
# ne change pas la répartition par moyen déjà en cache. Le total reste juste.
# / Accepted limit: a later payment method correction does not update the cached split.
#
# À AUGMENTER quand la règle de calcul change (apps, moyens) : les anciennes valeurs en
# cache ne sont alors plus lues.
# / Increase when the computation rule changes: old cached values are no longer read.
VERSION_DU_CALCUL_EN_CACHE = 1
DUREE_DU_CACHE_DES_JOURNEES_CLOSES_EN_SECONDES = 3 * 24 * 60 * 60


def _chiffre_d_affaires_d_une_journee_close(journee):
    """
    Le chiffre d'affaires d'une journée close (ou de la période close de clôtures J),
    par app et par moyen : lu dans le cache, ou calculé puis mis en cache.
    / A closed day's revenue by app and method: from the cache, or computed then cached.

    La clé porte le schéma du lieu, le début et la fin de la journée (heure du lieu,
    avec son décalage) et la version du calcul. Changer l'heure de fermeture du lieu
    change les bornes, donc la clé : l'ancienne valeur n'est plus lue.
    / The key holds the venue schema, the day's bounds and the computation version.

    Memcached absent : `cache.get` rend None (option `ignore_exc` du projet) et le
    calcul se fait à chaque fois, sans erreur.
    / Without memcached, cache.get returns None: computed every time, no error.

    :param journee: un dict de `_journees_de_service()` (debut, fin)
    :return: dict {code de l'app: {(moyen, uuid de la monnaie ou ""): centimes}}
    """
    cle_du_cache = (
        f"tableau_de_bord:chiffre_d_affaires:v{VERSION_DU_CALCUL_EN_CACHE}:"
        f"{connection.schema_name}:"
        f"{journee['debut'].isoformat()}:{journee['fin'].isoformat()}"
    )
    chiffre_d_affaires_en_cache = cache.get(cle_du_cache)
    if chiffre_d_affaires_en_cache is not None:
        return chiffre_d_affaires_en_cache

    chiffre_d_affaires = _chiffre_d_affaires_par_app_et_par_moyen(
        journee["debut"], journee["fin"]
    )
    cache.set(
        cle_du_cache,
        chiffre_d_affaires,
        DUREE_DU_CACHE_DES_JOURNEES_CLOSES_EN_SECONDES,
    )
    return chiffre_d_affaires


def _clotures_j_qui_chevauchent(debut, fin):
    """
    Les clôtures journalières (J) dont la période touche [debut, fin), de la plus
    ancienne à la plus récente : leurs bornes et leur chiffre d'affaires TTC figé.
    / The daily closures (J) whose period touches [start, end), oldest first.

    `total_general` est le chiffre d'affaires TTC de la période, écrit une fois pour
    toutes à la clôture (comptabilite/tasks.py). Le rapport JSON n'est pas chargé.
    / total_general is the period's revenue, written once at closing time.

    :return: liste de dicts {uuid, datetime_debut, datetime_fin, total_general}
    """
    return list(
        ClotureCaisse.objects.filter(
            niveau=ClotureCaisse.NIVEAU_JOURNALIER,
            datetime_fin__gt=debut,
            datetime_debut__lt=fin,
        )
        .order_by("datetime_debut")
        .values("uuid", "datetime_debut", "datetime_fin", "total_general")
    )


def _cloture_d_une_journee_close(journee, total_calcule_en_centimes):
    """
    Le chiffre d'affaires FIGÉ d'une journée close, lu dans sa ou ses clôtures J, et sa
    comparaison avec le calcul du tableau de bord.
    / A closed day's FIXED revenue, read from its J closure(s), compared with the
    dashboard's computation.

    Une soirée peut avoir plusieurs J (une J faite à la main à 23 h, puis la J
    automatique à l'heure de fermeture + 2 h) : leurs totaux s'additionnent.
    / An evening may have several J: their totals add up.

    La comparaison se fait TOUJOURS sur la période des J elles-mêmes :
    - les J couvrent exactement la journée : on compare au total déjà calculé ;
    - sinon (le plus souvent : un soir sans vente n'a pas de J, la J suivante commence
      donc plus tôt et couvre plusieurs journées), le tableau de bord recalcule sa somme
      sur les bornes des J, et la période est affichée. Ce calcul ne coûte que les
      ventes de la période (peu, puisqu'un soir n'en avait aucune) et il est mis en
      cache comme une journée close.
    / Always compared on the J's own period: the day's total when they match it,
    otherwise a cached computation on the J's bounds.

    Un écart veut dire que les deux calculs ne voient pas les mêmes ventes : une vente
    encaissée avec une date passée après la clôture, ou un écart de règle entre le
    tableau de bord et le rapport comptable. Il faut alors regarder.
    / A gap means the two computations do not see the same sales: to be checked.

    Le lien mène à la fiche de la clôture si elle est seule, sinon à la liste des
    clôtures filtrée sur celles-ci (`?uuid__in=`).
    / The link goes to the closure, or to the closure list filtered on them.

    :param journee: un dict de `_journees_de_service()` (debut, fin)
    :param total_calcule_en_centimes: le total de la journée calculé par le tableau de bord
    :return: dict {existe, nombre, montant, identique, ecart, jours_lisibles, lien}
    """
    clotures = _clotures_j_qui_chevauchent(journee["debut"], journee["fin"])
    if not clotures:
        return {"existe": False}

    total_des_clotures_en_centimes = 0
    for cloture in clotures:
        total_des_clotures_en_centimes += cloture["total_general"]

    debut_des_clotures = clotures[0]["datetime_debut"]
    fin_des_clotures = clotures[-1]["datetime_fin"]
    les_clotures_couvrent_la_journee = (
        debut_des_clotures == journee["debut"] and fin_des_clotures == journee["fin"]
    )

    if les_clotures_couvrent_la_journee:
        total_calcule_sur_la_periode_des_clotures = total_calcule_en_centimes
    else:
        periode_des_clotures = {"debut": debut_des_clotures, "fin": fin_des_clotures}
        chiffre_d_affaires_de_la_periode = _chiffre_d_affaires_d_une_journee_close(
            periode_des_clotures
        )
        total_calcule_sur_la_periode_des_clotures = 0
        for montants_par_moyen in chiffre_d_affaires_de_la_periode.values():
            total_calcule_sur_la_periode_des_clotures += sum(
                montants_par_moyen.values()
            )

    # Les journées de service couvertes par les J : « sam 12 Déc », ou
    # « ven 11 Déc – sam 12 Déc ». Une J finit au seuil (ex. dimanche 4 h) : c'est la
    # fin du service du samedi, pas un jour de plus. On recule donc chaque borne de
    # l'heure du seuil (lue sur le début de la journée, qui est un seuil) avant de
    # prendre sa date, et la fin d'une seconde de plus (elle est exclue).
    # / Service days covered by the J: each bound is moved back by the threshold hour.
    fuseau_du_lieu = journee["debut"].tzinfo
    heure_du_seuil = timedelta(
        hours=journee["debut"].hour, minutes=journee["debut"].minute
    )
    premier_jour_de_service = (
        timezone.localtime(debut_des_clotures, fuseau_du_lieu) - heure_du_seuil
    ).date()
    dernier_jour_de_service = (
        timezone.localtime(fin_des_clotures, fuseau_du_lieu)
        - heure_du_seuil
        - timedelta(seconds=1)
    ).date()
    jours_lisibles = date_format(dernier_jour_de_service, "D j M")
    if premier_jour_de_service != dernier_jour_de_service:
        jours_lisibles = (
            f"{date_format(premier_jour_de_service, 'D j M')} – {jours_lisibles}"
        )

    if len(clotures) == 1:
        lien = reverse(
            "staff_admin:comptabilite_cloturecaisse_change",
            args=[clotures[0]["uuid"]],
        )
    else:
        uuids_des_clotures = []
        for cloture in clotures:
            uuids_des_clotures.append(str(cloture["uuid"]))
        lien = (
            reverse("staff_admin:comptabilite_cloturecaisse_changelist")
            + "?uuid__in="
            + ",".join(uuids_des_clotures)
        )

    ecart_en_centimes = (
        total_des_clotures_en_centimes - total_calcule_sur_la_periode_des_clotures
    )
    return {
        "existe": True,
        "nombre": len(clotures),
        "montant": euros_a_la_francaise(total_des_clotures_en_centimes),
        "identique": ecart_en_centimes == 0,
        "ecart": euros_a_la_francaise(ecart_en_centimes),
        "jours_lisibles": jours_lisibles,
        "lien": lien,
    }


def _tableau_du_chiffre_d_affaires(journees):
    """
    Le tableau du chiffre d'affaires : une ligne par app, et sous chaque app une ligne
    par moyen de paiement ; une colonne par journée.
    / The revenue table: one row per app, one sub-row per payment method under each
    app; one column per day.

    Une app sans aucune vente sur les trois journées n'a pas de ligne ; un moyen non
    plus. La ligne du total est toujours là. Les moyens sont dans l'ordre du rapport
    comptable (`codes_des_moyens_dans_l_ordre`).
    / An app or method with no sale over the three days has no row. The total row is
    always there. Methods follow the accounting report's order.

    :param journees: les journées de `_journees_de_service()`
    :return: dict {lignes, totaux, clotures} ; chaque ligne d'app porte ses `moyens` ;
        `clotures` suit les journées (None pour la journée en cours) ; chaque
        montant est déjà écrit en euros (vide pour un moyen à zéro ce jour-là)
    """
    # La journée en cours (la première) est calculée à chaque affichage. Les journées
    # closes (la veille, l'avant-veille) passent par le cache.
    # / The current day is computed on every display; closed days go through the cache.
    totaux_par_journee = []
    for position, journee in enumerate(journees):
        la_journee_est_en_cours = position == 0
        if la_journee_est_en_cours:
            totaux_par_journee.append(
                _chiffre_d_affaires_par_app_et_par_moyen(
                    journee["debut"], journee["fin"]
                )
            )
        else:
            totaux_par_journee.append(_chiffre_d_affaires_d_une_journee_close(journee))

    # Les noms des monnaies des moyens cashless, lus une seule fois pour les trois
    # journées (deux requêtes au plus).
    # / Cashless currency names, read once for the three days (two queries at most).
    uuids_des_monnaies = set()
    for total_par_app_et_par_moyen in totaux_par_journee:
        for total_par_moyen in total_par_app_et_par_moyen.values():
            for _code_du_moyen, uuid_de_la_monnaie in total_par_moyen:
                if uuid_de_la_monnaie:
                    uuids_des_monnaies.add(uuid_de_la_monnaie)
    nom_par_uuid_de_monnaie = noms_des_monnaies(uuids_des_monnaies)

    lignes = []
    for code_de_l_app, nom_de_l_app in APPS_DU_CHIFFRE_D_AFFAIRES:
        # Les montants de l'app, par journée puis par moyen.
        # / The app's amounts, by day then by method.
        montants_par_moyen_de_chaque_journee = []
        for total_par_app_et_par_moyen in totaux_par_journee:
            montants_par_moyen_de_chaque_journee.append(
                total_par_app_et_par_moyen.get(code_de_l_app, {})
            )

        montants_de_l_app_en_centimes = []
        for montants_par_moyen in montants_par_moyen_de_chaque_journee:
            montants_de_l_app_en_centimes.append(sum(montants_par_moyen.values()))

        l_app_a_des_ventes = any(montants_de_l_app_en_centimes)
        if not l_app_a_des_ventes:
            continue

        # Tous les moyens vus sur les trois journées, dans l'ordre du rapport.
        # / Every method seen over the three days, in the report's order.
        cles_des_moyens_vus = set()
        for montants_par_moyen in montants_par_moyen_de_chaque_journee:
            for cle_du_moyen in montants_par_moyen:
                cles_des_moyens_vus.add(cle_du_moyen)

        lignes_des_moyens = []
        for cle_du_moyen in _cles_des_moyens_dans_l_ordre(
            cles_des_moyens_vus, nom_par_uuid_de_monnaie
        ):
            montants_du_moyen_en_centimes = []
            for montants_par_moyen in montants_par_moyen_de_chaque_journee:
                montants_du_moyen_en_centimes.append(
                    montants_par_moyen.get(cle_du_moyen, 0)
                )

            le_moyen_a_des_ventes = any(montants_du_moyen_en_centimes)
            if not le_moyen_a_des_ventes:
                continue

            # Une case à zéro reste vide : seuls les montants réels se lisent.
            # / A zero cell stays empty: only real amounts are shown.
            montants_du_moyen_en_euros = []
            for montant in montants_du_moyen_en_centimes:
                if montant == 0:
                    montants_du_moyen_en_euros.append("")
                else:
                    montants_du_moyen_en_euros.append(euros_a_la_francaise(montant))
            code_du_moyen, uuid_de_la_monnaie = cle_du_moyen
            # Le code sert au data-testid : le moyen, puis le début de la monnaie.
            # / The code feeds the data-testid: method, then the currency's start.
            code_de_la_ligne = code_du_moyen
            if uuid_de_la_monnaie:
                code_de_la_ligne = f"{code_du_moyen}-{uuid_de_la_monnaie[:8]}"
            lignes_des_moyens.append(
                {
                    "code": code_de_la_ligne,
                    "nom": _nom_du_moyen(cle_du_moyen, nom_par_uuid_de_monnaie),
                    "montants": montants_du_moyen_en_euros,
                }
            )

        montants_de_l_app_en_euros = []
        for montant in montants_de_l_app_en_centimes:
            montants_de_l_app_en_euros.append(euros_a_la_francaise(montant))
        lignes.append(
            {
                "code": code_de_l_app,
                "nom": nom_de_l_app,
                "montants": montants_de_l_app_en_euros,
                "moyens": lignes_des_moyens,
            }
        )

    totaux_en_euros = []
    totaux_en_centimes = []
    for total_par_app_et_par_moyen in totaux_par_journee:
        total_de_la_journee = 0
        for montants_par_moyen in total_par_app_et_par_moyen.values():
            total_de_la_journee += sum(montants_par_moyen.values())
        totaux_en_centimes.append(total_de_la_journee)
        totaux_en_euros.append(euros_a_la_francaise(total_de_la_journee))

    # Les clôtures J des journées closes. La journée en cours n'a pas encore la sienne.
    # / J closures of the closed days. The current day has none yet.
    clotures = [None]
    for position in range(1, len(journees)):
        clotures.append(
            _cloture_d_une_journee_close(
                journees[position], totaux_en_centimes[position]
            )
        )

    return {"lignes": lignes, "totaux": totaux_en_euros, "clotures": clotures}


def _prochains_evenements(fuseau_du_lieu, maintenant):
    """
    Les trois prochains événements, avec leurs places et leur montant encaissé.
    / The next three events, with their seats and collected amount.

    Les événements archivés et les créneaux de bénévolat (`Event.ACTION`) n'y sont pas.
    Le montant est le chiffre d'affaires TTC des articles liés à une réservation de
    l'événement, quelle que soit la date de la vente.
    / Archived events and volunteering slots are left out. The amount is the revenue of
    the items linked to a booking of the event, whatever the sale date.

    UNE requête pour les trois montants. Elle part des réservations des événements
    (index sur `reservation_id`) et ne lit que leurs articles. Elle reprend les filtres
    de `RapportDesVentes._articles_du_chiffre_d_affaires` (vente réglée, en euros,
    nature VENTE ou AVOIR, article du chiffre d'affaires) SANS borne de date : passer
    par le rapport avec une période « depuis toujours » ferait parcourir à Postgres
    toutes les ventes de l'histoire du lieu, une fois par événement.
    / ONE query for the three amounts, driven by the bookings' index; same filters as
    the report's revenue items, without a date range (which would scan every sale).

    :param fuseau_du_lieu: le fuseau du lieu, pour écrire la date de l'événement
    :param maintenant: le moment présent (datetime avec fuseau)
    :return: liste de dicts {evenement, date_lisible, places_reservees, jauge, montant}
    """
    evenements_a_venir = (
        Event.objects.filter(datetime__gte=maintenant, archived=False)
        .exclude(categorie=Event.ACTION)
        .order_by("datetime")[:NOMBRE_D_EVENEMENTS_AFFICHES]
    )

    evenements_a_venir = list(evenements_a_venir)

    sommes_par_evenement = (
        LigneArticle.objects.filter(
            reservation__event__in=evenements_a_venir,
            vente__statut=Vente.Statut.REGLEE,
            vente__unite="EUR",
            vente__nature__in=NATURES_DU_CHIFFRE_D_AFFAIRES,
            hors_chiffre_affaires=False,
        )
        .values("reservation__event")
        .annotate(total_ttc_en_centimes=Sum("total_ttc"))
        .order_by()
    )
    montant_par_evenement = {}
    for somme in sommes_par_evenement:
        montant_par_evenement[somme["reservation__event"]] = somme[
            "total_ttc_en_centimes"
        ]

    prochains_evenements = []
    for evenement in evenements_a_venir:
        montant_en_centimes = montant_par_evenement.get(evenement.pk)

        # Date écrite en heure locale du lieu (voir _journees_de_service).
        # / Date written in the venue's local time.
        date_locale_de_l_evenement = timezone.localtime(
            evenement.datetime, fuseau_du_lieu
        )

        prochains_evenements.append(
            {
                "evenement": evenement,
                "date_lisible": date_format(date_locale_de_l_evenement, "l j F Y, H:i"),
                "places_reservees": evenement.valid_tickets_count(),
                "jauge": evenement.jauge_max,
                "montant": euros_a_la_francaise(montant_en_centimes or 0),
            }
        )
    return prochains_evenements


# Les monnaies comptées en euros (1 token = 1 centime). Les autres (temps, points de
# fidélité) s'écrivent avec leur code d'unité.
# / Currencies counted in euros; the others are written with their unit code.
CATEGORIES_DE_MONNAIE_EN_EUROS = [Asset.TLF, Asset.TNF, Asset.FED]


# Le solde FED lu chez l'ancien Fedow est gardé une minute en cache : l'appel réseau
# n'est fait qu'une fois par minute et par lieu, quel que soit le nombre d'affichages.
# Un ÉCHEC aussi est gardé une minute (valeur `SOLDE_FED_ILLISIBLE`) : un Fedow lent
# (jusqu'à 2 × 5 s avec la nouvelle tentative de `fedow_api.py`) ne bloque alors un
# worker qu'une fois par minute, pas à chaque affichage de l'accueil de l'admin.
# La clé porte le schéma du lieu (comme celle des journées closes), en plus du préfixe
# de `django_tenants.cache.make_key`.
# / The FED balance, or a failure, is cached one minute: a slow Fedow blocks a worker
# once a minute, not on every display.
CLE_DU_CACHE_DU_SOLDE_FED_DU_LIEU = "tableau_de_bord:solde_fed_du_lieu:{schema}"
DUREE_DU_CACHE_DU_SOLDE_FED_EN_SECONDES = 60
SOLDE_FED_ILLISIBLE = "illisible"


def _solde_fed_du_lieu():
    """
    Le solde FED du portefeuille du lieu, lu chez l'ancien Fedow (qui fait foi pour
    le FED, que le lieu soit legacy ou V2).
    / The venue wallet's FED balance, read from the old Fedow.

    Le FED appartient au réseau, pas au lieu : on ne lit ici QUE le portefeuille du
    lieu. Ce que les personnes détiennent en FED n'est pas lisible lieu par lieu.
    / FED belongs to the network: only the venue wallet is read here.

    Fedow injoignable ou en erreur : l'erreur est journalisée (Sentry), l'échec est
    gardé une minute en cache, et la ligne dit que le solde est indisponible. Le
    tableau de bord reste affiché.
    / Fedow down: logged, cached one minute, the row says so, the dashboard renders.

    Appelée seulement pour un lieu V2 (voir `_monnaie_federee_du_lieu`). Pour un lieu
    dont un serveur LaBoutik V1 a fait la poignée de main avec Fedow (clé RSA de
    caisse), Fedow exige une signature de la caisse sur `wallet/<uuid>/`
    (`HasKeyAndPlaceSignature`), que Lespass ne peut pas produire : la lecture
    répondrait 403.
    / Called for V2 venues only: a LaBoutik V1 venue would get a 403 from Fedow.

    :return: None si le lieu n'est pas relié à Fedow, sinon un dict
        {montant (texte, ou "" en erreur), fedow_injoignable (bool)}
    """
    configuration_fedow = FedowConfig.get_solo()
    if not configuration_fedow.can_fedow():
        return None

    ligne_en_erreur = {"montant": "", "fedow_injoignable": True}
    cle_du_cache = CLE_DU_CACHE_DU_SOLDE_FED_DU_LIEU.format(
        schema=connection.schema_name
    )

    # 1. Le cache : un solde, ou un échec de moins d'une minute.
    # / 1. The cache: a balance, or a failure less than a minute old.
    solde_en_cache = cache.get(cle_du_cache)
    if solde_en_cache == SOLDE_FED_ILLISIBLE:
        return ligne_en_erreur
    if solde_en_cache is not None:
        return {
            "montant": euros_a_la_francaise(solde_en_cache),
            "fedow_injoignable": False,
        }

    # 2. L'appel à Fedow. Seul lui est dans le `try` : une panne de memcached n'est
    #    pas une panne de Fedow (et `ignore_exc` la rend déjà silencieuse).
    # / 2. The Fedow call. Only it is inside the try.
    try:
        solde_en_centimes = FedowAPI(
            fedow_config=configuration_fedow
        ).wallet.get_total_fed_token_du_lieu()
    except Exception as erreur_de_fedow:
        logger.error(
            f"Tableau de bord : solde FED du lieu illisible chez Fedow : {erreur_de_fedow}"
        )
        cache.set(
            cle_du_cache,
            SOLDE_FED_ILLISIBLE,
            DUREE_DU_CACHE_DU_SOLDE_FED_EN_SECONDES,
        )
        return ligne_en_erreur

    cache.set(cle_du_cache, solde_en_centimes, DUREE_DU_CACHE_DU_SOLDE_FED_EN_SECONDES)
    return {
        "montant": euros_a_la_francaise(solde_en_centimes),
        "fedow_injoignable": False,
    }


def _portefeuilles_du_lieu():
    """
    Les portefeuilles du lieu dans `fedow_core`.
    / The venue's wallets in fedow_core.

    Le lieu en a deux aujourd'hui, sans contrainte qui les relie :
    - celui de `FedowConfig.wallet`, qui crée les monnaies (`Asset.wallet_origin`) et
      reçoit les paiements de la caisse ;
    - celui de `WalletService.get_or_create_wallet_tenant` (« Lieu <schéma> »), qui
      reçoit les virements, les vidages de carte et la tireuse.
    Les deux sont comptés. On ne fait que lire : aucun portefeuille n'est créé.
    / Two wallets today; both are counted. Read only: no wallet is created.

    :return: liste des pk des portefeuilles du lieu
    """
    portefeuilles = []
    configuration_fedow = FedowConfig.get_solo()
    if configuration_fedow.wallet_id is not None:
        portefeuilles.append(configuration_fedow.wallet_id)

    lieu = connection.tenant
    portefeuilles_nommes_lieu = Wallet.objects.filter(
        origin=lieu, name=f"Lieu {lieu.schema_name}"
    ).values_list("pk", flat=True)
    for portefeuille in portefeuilles_nommes_lieu:
        if portefeuille not in portefeuilles:
            portefeuilles.append(portefeuille)
    return portefeuilles


def _dernier_versement_fed():
    """
    Le dernier versement de la monnaie fédérée reçu par le lieu : la coopérative
    convertit le FED du portefeuille du lieu en euros et les vire sur son compte
    Stripe. Chaque virement est écrit dans les ventes du lieu comme une vente
    « virement reçu » (clé `virement-recu-<uuid du paiement>`, webhook Stripe
    `transfer.created`, `BaseBillet/services_vente.py:ecrire_la_vente_d_un_virement_recu`).
    / The last FED payout received by the venue, read from its "transfer received" sale.

    :return: None si aucun virement reçu, sinon un dict {montant, date_lisible}
        (date en heure du lieu)
    """
    dernier_virement = (
        Vente.objects.filter(
            idempotency_key__startswith=PREFIXE_DE_LA_CLE_D_UN_VIREMENT_RECU,
            statut=Vente.Statut.REGLEE,
        )
        .order_by("-datetime_encaissement")
        .values("datetime_encaissement", "total_ttc")
        .first()
    )
    if dernier_virement is None:
        return None

    fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
    date_locale = timezone.localtime(
        dernier_virement["datetime_encaissement"], fuseau_du_lieu
    )
    return {
        "montant": euros_a_la_francaise(dernier_virement["total_ttc"]),
        "date_lisible": date_format(date_locale, "l j F Y"),
    }


def _monnaie_federee_du_lieu(configuration):
    """
    La boîte « Monnaie fédérée (FED) » : le prochain versement (le FED qui attend sur
    le portefeuille du lieu, lu chez l'ancien Fedow) et le dernier versement reçu.
    / The FED box: next payout (FED on the venue wallet) and last payout received.

    Affichée seulement si TOUT ceci est vrai, sinon None et pas de boîte :
    - le module fédération est allumé ;
    - le lieu est sur le moteur V2 (pas legacy) ;
    - le module caisse OU le module monnaie locale est allumé ;
    - le lieu est relié à Fedow.
    Un lieu legacy n'a jamais la boîte : avec une caisse LaBoutik V1, l'ancien Fedow
    refuse de donner le solde à Lespass (403, voir `_solde_fed_du_lieu`).
    / Shown only with federation on, a V2 venue, the POS or local currency module on,
    and a Fedow link.

    Le FED du public n'est pas lisible lieu par lieu : l'ancien Fedow n'a pas de route
    qui le regroupe par origine de carte (`Asset.total_in_wallet_by_card_origin` y est
    commentée). Il n'est donc pas affiché, en attente de la migration complète.
    / The public's FED per venue is not readable yet: not shown.

    :param configuration: la `Configuration` du lieu (ses modules)
    :return: None, ou dict {prochain_versement, dernier_versement} ;
        `prochain_versement` vient de `_solde_fed_du_lieu()`, `dernier_versement` de
        `_dernier_versement_fed()` (None si aucun)
    """
    if not configuration.module_federation:
        return None
    if lieu_en_moteur_legacy():
        return None
    caisse_ou_monnaie_locale_allumee = (
        configuration.module_caisse or configuration.module_monnaie_locale
    )
    if not caisse_ou_monnaie_locale_allumee:
        return None
    prochain_versement = _solde_fed_du_lieu()
    lieu_non_relie_a_fedow = prochain_versement is None
    if lieu_non_relie_a_fedow:
        return None
    return {
        "prochain_versement": prochain_versement,
        "dernier_versement": _dernier_versement_fed(),
    }


def _soldes_des_monnaies_du_lieu(configuration):
    """
    Les soldes des monnaies créées par le lieu : où est l'argent en ce moment.
    / The balances of the venue's own currencies: where the money is right now.

    Seulement si le module monnaie locale est allumé ET que le lieu est sur le moteur
    V2 : un lieu sur l'ancien Fedow (V1) garde ses monnaies locales chez Fedow, pas
    dans `fedow_core`. Sinon None : la section n'est pas affichée. Le FED a sa propre
    boîte (`_monnaie_federee_du_lieu`).
    / Only with the local currency module on and the V2 engine; otherwise None.

    Chaque monnaie créée par le lieu (`tenant_origin`), non archivée : ce qui est sur
    le portefeuille du lieu, sur les comptes des personnes (`wallet.user`) et sur les
    cartes anonymes (`wallet.carte_ephemere`). Le portefeuille d'un autre lieu, qui
    aurait reçu la monnaie par une fédération, n'est pas compté. UNE requête groupée
    (`values` + `Sum`), une ligne par monnaie.
    / Each venue currency: venue wallet, people's accounts, anonymous cards, in ONE
    grouped query.

    :param configuration: la `Configuration` du lieu (ses modules)
    :return: None, ou une liste de dicts {identifiant, nom, portefeuille_du_lieu,
        sur_les_comptes, sur_les_cartes, total, porteurs} (montants déjà écrits,
        `porteurs` = personnes et cartes qui en détiennent)
    """
    les_monnaies_locales_sont_affichees = (
        configuration.module_monnaie_locale and not lieu_en_moteur_legacy()
    )
    if not les_monnaies_locales_sont_affichees:
        return None

    portefeuille_du_lieu = Q(wallet__in=_portefeuilles_du_lieu())
    portefeuille_d_une_personne = Q(wallet__user__isnull=False)
    portefeuille_d_une_carte_anonyme = Q(wallet__user__isnull=True) & Q(
        wallet__carte_ephemere__isnull=False
    )
    portefeuille_du_public = (
        portefeuille_d_une_personne | portefeuille_d_une_carte_anonyme
    )
    sommes_par_monnaie = (
        Token.objects.filter(
            asset__tenant_origin=connection.tenant,
            asset__archive=False,
        )
        .filter(portefeuille_du_lieu | portefeuille_du_public)
        .values("asset", "asset__name", "asset__category", "asset__currency_code")
        .annotate(
            sur_le_portefeuille_du_lieu=Sum("value", filter=portefeuille_du_lieu),
            sur_les_comptes=Sum("value", filter=portefeuille_d_une_personne),
            sur_les_cartes=Sum("value", filter=portefeuille_d_une_carte_anonyme),
            porteurs=Count("pk", filter=portefeuille_du_public & ~Q(value=0)),
        )
        .order_by("asset__name")
    )

    monnaies = []
    for somme in sommes_par_monnaie:
        sur_le_portefeuille_du_lieu = somme["sur_le_portefeuille_du_lieu"] or 0
        sur_les_comptes = somme["sur_les_comptes"] or 0
        sur_les_cartes = somme["sur_les_cartes"] or 0
        total = sur_le_portefeuille_du_lieu + sur_les_comptes + sur_les_cartes

        # Une monnaie que personne ne détient, ni le lieu ni le public, n'a pas de ligne.
        # / A currency nobody holds has no row.
        if total == 0 and somme["porteurs"] == 0:
            continue

        unite = ""
        if somme["asset__category"] not in CATEGORIES_DE_MONNAIE_EN_EUROS:
            unite = somme["asset__currency_code"]
        monnaies.append(
            {
                "identifiant": somme["asset"],
                "nom": somme["asset__name"],
                "portefeuille_du_lieu": montant_a_la_francaise_dans_l_unite(
                    sur_le_portefeuille_du_lieu, unite
                ),
                "sur_les_comptes": montant_a_la_francaise_dans_l_unite(
                    sur_les_comptes, unite
                ),
                "sur_les_cartes": montant_a_la_francaise_dans_l_unite(
                    sur_les_cartes, unite
                ),
                "total": montant_a_la_francaise_dans_l_unite(total, unite),
                "porteurs": somme["porteurs"],
            }
        )
    return monnaies


def chiffres_du_tableau_de_bord():
    """
    Tout ce que le tableau de bord affiche, calculé au chargement de la page.
    / Everything the dashboard shows, computed on page load.

    LOCALISATION : Administration/admin/tableau_de_bord.py
    Appelée par `dashboard_callback` (Administration/admin/dashboard.py).

    :return: dict {journees, chiffre_d_affaires, prochains_evenements (None si la
        billetterie est éteinte),
        soldes_des_monnaies (None sans monnaie locale ou pour un lieu V1),
        monnaie_federee (None sans fédération)}
    """
    configuration = Configuration.get_solo()
    maintenant = timezone.now()

    journees = _journees_de_service(configuration, maintenant)

    # Les prochains événements seulement si la billetterie est allumée : sinon la
    # section n'est pas affichée (None), et rien n'est lu en base.
    # / Next events only when ticketing is on; otherwise None and nothing is read.
    prochains_evenements = None
    if configuration.module_billetterie:
        prochains_evenements = _prochains_evenements(
            configuration.get_tzinfo(), maintenant
        )

    return {
        "journees": journees,
        "chiffre_d_affaires": _tableau_du_chiffre_d_affaires(journees),
        "prochains_evenements": prochains_evenements,
        "soldes_des_monnaies": _soldes_des_monnaies_du_lieu(configuration),
        "monnaie_federee": _monnaie_federee_du_lieu(configuration),
    }
