"""
Les chiffres du tableau de bord de l'admin : chiffre d'affaires par app sur trois
journées de service (cache des journées closes, clôtures J), les trois prochains
événements, et les soldes des monnaies du lieu (FED lu chez l'ancien Fedow).
/ Admin dashboard figures: revenue by app over three service days (closed-day cache,
J closures), next three events, the venue currencies' balances.

LOCALISATION : tests/pytest/test_admin_tableau_de_bord_chiffres.py
Code testé : Administration/admin/tableau_de_bord.py

Les tests lisent la base de dev (lieu `lespass` du seed). Ils n'écrivent rien.
/ Tests read the dev database (seed venue `lespass`). They write nothing.
"""

import uuid
from datetime import datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.core.cache import cache
from django.db.models import Q
from django.test import override_settings
from django.utils import timezone
from django_tenants.utils import tenant_context

from Administration.admin import tableau_de_bord
from BaseBillet.models import LigneArticle, PaymentMethod, Product, SaleOrigin
from BaseBillet.models_vente import Vente
from comptabilite.rapport import MODE_CALENDAIRE, RapportDesVentes

FUSEAU_DE_PARIS = ZoneInfo("Europe/Paris")


def _configuration_fermant_a(heure, minute=0):
    """
    Une fausse Configuration : fuseau de Paris, heure de fermeture donnée.
    / A fake Configuration: Paris time zone, given closing time.
    """
    return SimpleNamespace(
        get_tzinfo=lambda: FUSEAU_DE_PARIS,
        heure_de_fermeture=time(heure, minute),
    )


# --------------------------------------------------------------------------- #
# Les journées de service                                                      #
# --------------------------------------------------------------------------- #


def test_la_journee_en_cours_commence_au_seuil_du_jour():
    """
    Fermeture à 2 h → seuil à 4 h. À 15 h le 12, la journée en cours va du 12 à 4 h
    jusqu'à maintenant ; la veille du 11 à 4 h au 12 à 4 h ; l'avant-veille du 10.
    / Closing 2 am → threshold 4 am. At 3 pm on the 12th, the current day starts at 4 am.
    """
    maintenant = datetime(2026, 12, 12, 15, 0, tzinfo=FUSEAU_DE_PARIS)
    journees = tableau_de_bord._journees_de_service(
        _configuration_fermant_a(2), maintenant
    )

    assert len(journees) == 3
    assert journees[0]["debut"] == datetime(2026, 12, 12, 4, 0, tzinfo=FUSEAU_DE_PARIS)
    assert journees[0]["fin"] == maintenant
    assert journees[1]["debut"] == datetime(2026, 12, 11, 4, 0, tzinfo=FUSEAU_DE_PARIS)
    assert journees[1]["fin"] == journees[0]["debut"]
    assert journees[2]["debut"] == datetime(2026, 12, 10, 4, 0, tzinfo=FUSEAU_DE_PARIS)
    assert journees[2]["fin"] == journees[1]["debut"]


def test_avant_le_seuil_la_soiree_de_la_veille_est_encore_en_cours():
    """
    À 3 h du matin le 12 (fermeture 2 h, seuil 4 h), la soirée du 11 n'est pas finie :
    la journée en cours commence le 11 à 4 h.
    / At 3 am, before the threshold, last night's service is still the current one.
    """
    maintenant = datetime(2026, 12, 12, 3, 0, tzinfo=FUSEAU_DE_PARIS)
    journees = tableau_de_bord._journees_de_service(
        _configuration_fermant_a(2), maintenant
    )

    assert journees[0]["debut"] == datetime(2026, 12, 11, 4, 0, tzinfo=FUSEAU_DE_PARIS)
    assert journees[0]["jour"].day == 11


def test_les_heures_affichees_sont_en_heure_du_lieu():
    """
    Les heures écrites pour le gabarit sont celles du lieu, jamais l'UTC.
    / Display hours are the venue's, never UTC.
    """
    maintenant = datetime(2026, 12, 12, 15, 0, tzinfo=FUSEAU_DE_PARIS)
    journees = tableau_de_bord._journees_de_service(
        _configuration_fermant_a(2), maintenant
    )

    assert journees[0]["heures_lisibles"] == "04:00 – 15:00"
    assert journees[1]["heures_lisibles"] == "04:00 – 04:00"


# --------------------------------------------------------------------------- #
# Le tableau du chiffre d'affaires                                             #
# --------------------------------------------------------------------------- #


def _tableau_avec_ces_ventes(ventes_par_journee):
    """
    Le tableau du chiffre d'affaires, calculé sur des ventes données à la main
    (par journée : {app: {(moyen, monnaie): centimes}}), sans base de données.
    / The revenue table, computed from hand-given sales, without a database.
    """
    journees = _trois_journees_de_service()
    with override_settings(CACHES=CACHE_FACTICE):
        with patch.object(
            tableau_de_bord,
            "_chiffre_d_affaires_par_app_et_par_moyen",
            side_effect=ventes_par_journee,
        ):
            with patch.object(
                tableau_de_bord, "_clotures_j_qui_chevauchent", return_value=[]
            ):
                return tableau_de_bord._tableau_du_chiffre_d_affaires(journees)


# Un cache qui ne garde rien : chaque journée est calculée.
# / A cache that keeps nothing: every day is computed.
CACHE_FACTICE = {"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}

# Un cache en mémoire, vide au début de chaque test qui l'utilise.
# / An in-memory cache, empty at the start of each test using it.
CACHE_EN_MEMOIRE = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "test-tableau-de-bord",
    }
}


@pytest.fixture(autouse=True)
def _fedow_et_cache_isoles():
    """
    Pour TOUS les tests de ce fichier : un cache en mémoire vide, et un faux client
    Fedow (solde FED du lieu à 0). Aucun test n'appelle le vrai Fedow ni n'écrit dans
    le memcached partagé. Un test qui a besoin d'un autre comportement remplace
    `FedowAPI` lui-même (son `patch` passe devant celui-ci).
    / For every test here: empty in-memory cache and a fake Fedow client.
    """
    with override_settings(CACHES=CACHE_EN_MEMOIRE):
        cache.clear()
        with patch.object(tableau_de_bord, "FedowAPI") as faux_fedow:
            faux_fedow.return_value.wallet.get_total_fed_token_du_lieu.return_value = 0
            yield faux_fedow


def _trois_journees_de_service():
    """Trois vraies journées (fermeture à 2 h, le 12 à 15 h). / Three real days."""
    maintenant = datetime(2026, 12, 12, 15, 0, tzinfo=FUSEAU_DE_PARIS)
    return tableau_de_bord._journees_de_service(_configuration_fermant_a(2), maintenant)


ESPECES = (PaymentMethod.CASH, "")
CARTE_BANCAIRE = (PaymentMethod.CC, "")
CHEQUE = (PaymentMethod.CHEQUE, "")
STRIPE_CB = (PaymentMethod.STRIPE_NOFED, "")
MONNAIE_LOCALE = (PaymentMethod.LOCAL_EURO, "11111111-1111-1111-1111-111111111111")
PLUSIEURS_MOYENS = tableau_de_bord.CLE_DES_VENTES_A_PLUSIEURS_MOYENS


def test_une_app_sans_vente_n_a_pas_de_ligne_et_le_total_additionne_les_apps():
    """
    Une app sans vente sur les trois journées n'a pas de ligne ; le total de chaque
    journée est la somme de ses apps.
    / An app with no sale has no row; each day's total adds up its apps.
    """
    tableau = _tableau_avec_ces_ventes(
        [
            {
                tableau_de_bord.APP_LABOUTIK: {ESPECES: 1000},
                tableau_de_bord.APP_ADHESION: {STRIPE_CB: 2000},
            },
            {},
            {tableau_de_bord.APP_LABOUTIK: {ESPECES: -350}},
        ]
    )

    codes_des_lignes = [ligne["code"] for ligne in tableau["lignes"]]
    assert codes_des_lignes == [
        tableau_de_bord.APP_LABOUTIK,
        tableau_de_bord.APP_ADHESION,
    ]
    assert tableau["totaux"] == ["30,00\xa0€", "0,00\xa0€", "−3,50\xa0€"]


def test_sous_chaque_app_le_detail_par_moyen_dans_l_ordre_du_rapport():
    """
    Sous une app, une ligne par moyen de paiement : le comptoir d'abord (espèces, puis
    carte bancaire), les moyens cashless ensuite, « plusieurs moyens » en dernier. Un
    moyen sans vente sur les trois journées n'a pas de ligne. Un moyen cashless porte
    le nom de sa monnaie. Le montant de l'app est la somme de ses moyens.
    / Under an app, one row per method, in the report's order; no row for a method
    without sale; a cashless method shows its currency's name.
    """
    with patch.object(
        tableau_de_bord,
        "noms_des_monnaies",
        return_value={MONNAIE_LOCALE[1]: "Le Gaulois"},
    ):
        tableau = _tableau_avec_ces_ventes(
            [
                {
                    tableau_de_bord.APP_LABOUTIK: {
                        PLUSIEURS_MOYENS: 100,
                        MONNAIE_LOCALE: 200,
                        CARTE_BANCAIRE: 300,
                        ESPECES: 400,
                        CHEQUE: 0,
                    }
                },
                {},
                {},
            ]
        )

    ligne_de_laboutik = tableau["lignes"][0]
    noms_des_moyens = [moyen["nom"] for moyen in ligne_de_laboutik["moyens"]]
    assert noms_des_moyens == [
        "Espèces",
        "Carte bancaire",
        "Le Gaulois",
        "Plusieurs moyens",
    ]
    assert ligne_de_laboutik["montants"][0] == "10,00\xa0€"


def test_une_vente_a_un_seul_moyen_va_entierement_a_ce_moyen():
    """
    Une vente payée par un seul moyen : toutes ses apps vont à ce moyen, même avec une
    recharge dans la vente.
    / A single-method sale: all its apps go to that method, top-up or not.
    """
    repartition = tableau_de_bord._repartir_la_vente_par_moyen(
        {tableau_de_bord.APP_LABOUTIK: 500, tableau_de_bord.APP_ADHESION: 2000},
        {CARTE_BANCAIRE: 4500},
        True,
    )
    assert sorted(repartition) == sorted(
        [
            (tableau_de_bord.APP_LABOUTIK, CARTE_BANCAIRE, 500),
            (tableau_de_bord.APP_ADHESION, CARTE_BANCAIRE, 2000),
        ]
    )


def test_une_vente_d_une_seule_app_payee_en_deux_moyens_se_repartit_exactement():
    """
    Une bière à 10,50 € payée 5 € en espèces + 5,50 € en monnaie locale : 5 € vont aux
    espèces, 5,50 € à la monnaie locale. Pas de « plusieurs moyens ».
    / One app, two methods, nothing off revenue: split exactly like the payments.
    """
    repartition = tableau_de_bord._repartir_la_vente_par_moyen(
        {tableau_de_bord.APP_LABOUTIK: 1050},
        {ESPECES: 500, MONNAIE_LOCALE: 550},
        False,
    )
    assert sorted(repartition) == sorted(
        [
            (tableau_de_bord.APP_LABOUTIK, ESPECES, 500),
            (tableau_de_bord.APP_LABOUTIK, MONNAIE_LOCALE, 550),
        ]
    )


def test_deux_apps_et_deux_moyens_vont_dans_plusieurs_moyens():
    """
    Un billet et une bière payés en espèces + CB : on ne sait pas quel moyen a payé
    quel article. Chaque app va dans « plusieurs moyens ». Même chose pour une vente
    à deux moyens qui contient une recharge.
    / Two apps and two methods, or a top-up with two methods: "several methods".
    """
    deux_apps = tableau_de_bord._repartir_la_vente_par_moyen(
        {tableau_de_bord.APP_LABOUTIK: 500, tableau_de_bord.APP_RESERVATION: 1500},
        {ESPECES: 1000, CARTE_BANCAIRE: 1000},
        False,
    )
    assert sorted(deux_apps) == sorted(
        [
            (tableau_de_bord.APP_LABOUTIK, PLUSIEURS_MOYENS, 500),
            (tableau_de_bord.APP_RESERVATION, PLUSIEURS_MOYENS, 1500),
        ]
    )

    avec_une_recharge = tableau_de_bord._repartir_la_vente_par_moyen(
        {tableau_de_bord.APP_LABOUTIK: 500},
        {ESPECES: 1000, CARTE_BANCAIRE: 1500},
        True,
    )
    assert avec_une_recharge == [(tableau_de_bord.APP_LABOUTIK, PLUSIEURS_MOYENS, 500)]


@pytest.mark.django_db
def test_les_reglements_nets_d_une_vente_a_deux_moyens_du_seed(tenant):
    """
    Sur une vraie vente du lieu `lespass` payée avec deux moyens d'argent : les
    règlements nets lus en base sont ceux de la vente, sans l'offert, par moyen et par
    monnaie.
    / On a real two-method sale: the net payments read from the database.
    """
    from django.db.models import Count

    moyens_hors_argent = [PaymentMethod.FREE, PaymentMethod.NON_MONETAIRE]
    with tenant_context(tenant):
        vente_a_deux_moyens = (
            Vente.objects.filter(
                statut=Vente.Statut.REGLEE,
                nature=Vente.Nature.VENTE,
                unite="EUR",
            )
            .exclude(ventes_derivees__nature=Vente.Nature.CORRECTION)
            .annotate(
                nombre_de_moyens=Count(
                    "reglements__moyen",
                    distinct=True,
                    filter=~Q(reglements__moyen__in=moyens_hors_argent),
                )
            )
            .filter(nombre_de_moyens__gte=2)
            .first()
        )
        if vente_a_deux_moyens is None:
            pytest.fail("Le seed n'a pas de vente payée avec deux moyens.")

        nets_par_vente = tableau_de_bord._reglements_nets_par_vente(
            Vente.objects.filter(pk=vente_a_deux_moyens.pk).values("pk")
        )
        nets_attendus = {}
        for reglement in vente_a_deux_moyens.reglements.exclude(
            moyen__in=moyens_hors_argent
        ):
            cle_du_moyen = (reglement.moyen, str(reglement.asset or ""))
            nets_attendus[cle_du_moyen] = (
                nets_attendus.get(cle_du_moyen, 0) + reglement.montant
            )

    assert nets_par_vente[vente_a_deux_moyens.pk] == nets_attendus
    assert len(nets_attendus) >= 2


def test_seule_la_journee_en_cours_est_recalculee_au_second_affichage():
    """
    Premier affichage : les trois journées sont calculées. Second affichage : seule la
    journée en cours l'est ; la veille et l'avant-veille sont relues dans le cache, avec
    les mêmes montants.
    / First display computes three days; the second only the current one, the closed
    days come from the cache with the same amounts.
    """
    journees = _trois_journees_de_service()
    ventes_d_une_journee = {tableau_de_bord.APP_LABOUTIK: {ESPECES: 1000}}
    with override_settings(CACHES=CACHE_EN_MEMOIRE):
        cache.clear()
        with (
            patch.object(
                tableau_de_bord,
                "_chiffre_d_affaires_par_app_et_par_moyen",
                return_value=ventes_d_une_journee,
            ) as calcul,
            patch.object(
                tableau_de_bord, "_clotures_j_qui_chevauchent", return_value=[]
            ),
        ):
            premier_tableau = tableau_de_bord._tableau_du_chiffre_d_affaires(journees)
            nombre_de_calculs_au_premier_affichage = calcul.call_count
            second_tableau = tableau_de_bord._tableau_du_chiffre_d_affaires(journees)
            nombre_de_calculs_au_second_affichage = (
                calcul.call_count - nombre_de_calculs_au_premier_affichage
            )
            journees_calculees_au_second_affichage = [
                appel.args[0] for appel in calcul.call_args_list[3:]
            ]

    assert nombre_de_calculs_au_premier_affichage == 3
    assert nombre_de_calculs_au_second_affichage == 1
    assert journees_calculees_au_second_affichage == [journees[0]["debut"]]
    assert second_tableau == premier_tableau


def test_la_cle_du_cache_change_avec_les_bornes_de_la_journee():
    """
    Deux journées aux bornes différentes (l'heure de fermeture du lieu a changé) ne
    partagent pas leur valeur en cache.
    / Two days with different bounds do not share their cached value.
    """
    maintenant = datetime(2026, 12, 12, 15, 0, tzinfo=FUSEAU_DE_PARIS)
    veille_fermeture_2h = tableau_de_bord._journees_de_service(
        _configuration_fermant_a(2), maintenant
    )[1]
    veille_fermeture_4h = tableau_de_bord._journees_de_service(
        _configuration_fermant_a(4), maintenant
    )[1]
    with override_settings(CACHES=CACHE_EN_MEMOIRE):
        cache.clear()
        with patch.object(
            tableau_de_bord,
            "_chiffre_d_affaires_par_app_et_par_moyen",
            side_effect=[
                {tableau_de_bord.APP_LABOUTIK: {ESPECES: 1000}},
                {tableau_de_bord.APP_LABOUTIK: {ESPECES: 2000}},
            ],
        ):
            premiere = tableau_de_bord._chiffre_d_affaires_d_une_journee_close(
                veille_fermeture_2h
            )
            seconde = tableau_de_bord._chiffre_d_affaires_d_une_journee_close(
                veille_fermeture_4h
            )

    assert premiere != seconde


def _cloture(debut, fin, total_en_centimes):
    """Une clôture J telle que la lit la requête. / A J closure as the query reads it."""
    return {
        "uuid": uuid.uuid4(),
        "datetime_debut": debut,
        "datetime_fin": fin,
        "total_general": total_en_centimes,
    }


def _comparer_la_veille_a_ces_clotures(clotures, total_calcule_en_centimes):
    """La veille comparée aux clôtures données. / Yesterday against given closures."""
    veille = _trois_journees_de_service()[1]
    with patch.object(
        tableau_de_bord, "_clotures_j_qui_chevauchent", return_value=clotures
    ):
        return tableau_de_bord._cloture_d_une_journee_close(
            veille, total_calcule_en_centimes
        ), veille


def test_une_cloture_qui_couvre_la_journee_et_donne_le_meme_total_est_identique():
    """
    Une seule J, aux bornes de la journée, au même total : « identique ».
    / One J on the day's bounds, same total: identical.
    """
    from django.urls import reverse

    veille = _trois_journees_de_service()[1]
    la_cloture = _cloture(veille["debut"], veille["fin"], 12345)
    resultat, _veille = _comparer_la_veille_a_ces_clotures([la_cloture], 12345)
    assert resultat["existe"] and resultat["identique"]
    assert resultat["montant"] == "123,45\xa0€"
    assert resultat["nombre"] == 1
    assert resultat["jours_lisibles"] == "ven 11 Déc"
    assert resultat["lien"] == reverse(
        "staff_admin:comptabilite_cloturecaisse_change", args=[la_cloture["uuid"]]
    )


def test_deux_clotures_dans_la_meme_soiree_s_additionnent():
    """
    Une J faite à la main à 23 h, puis la J automatique : elles couvrent la journée à
    deux, leurs totaux s'additionnent et se comparent au calcul.
    / A manual J at 11 pm, then the automatic one: added up and compared.
    """
    veille = _trois_journees_de_service()[1]
    vingt_trois_heures = veille["debut"].replace(hour=23)
    premiere_cloture = _cloture(veille["debut"], vingt_trois_heures, 10000)
    seconde_cloture = _cloture(vingt_trois_heures, veille["fin"], 2345)
    resultat, _veille = _comparer_la_veille_a_ces_clotures(
        [premiere_cloture, seconde_cloture], 12345
    )
    assert resultat["nombre"] == 2
    assert resultat["montant"] == "123,45\xa0€"
    assert resultat["identique"]
    assert resultat["lien"].endswith(
        f"?uuid__in={premiere_cloture['uuid']},{seconde_cloture['uuid']}"
    )


def test_une_cloture_au_total_different_affiche_l_ecart():
    """
    Les J couvrent la journée mais leur total diffère du calcul : l'écart s'affiche.
    / Same period, different total: the gap is shown.
    """
    veille = _trois_journees_de_service()[1]
    resultat, _veille = _comparer_la_veille_a_ces_clotures(
        [_cloture(veille["debut"], veille["fin"], 12345)], 12000
    )
    assert not resultat["identique"]
    assert resultat["ecart"] == "3,45\xa0€"


def test_une_cloture_qui_couvre_plusieurs_journees_est_comparee_sur_sa_periode():
    """
    Pas de vente un soir, donc pas de J ce soir-là : la J suivante couvre deux
    journées. Le tableau de bord recalcule sa somme sur les bornes de la J (par le
    cache des journées closes) et compare. La période de la J est affichée.
    / A J covering two days: the dashboard recomputes on the J's bounds and compares.
    """
    veille = _trois_journees_de_service()[1]
    avant_veille = _trois_journees_de_service()[2]
    with patch.object(
        tableau_de_bord,
        "_chiffre_d_affaires_d_une_journee_close",
        return_value={tableau_de_bord.APP_LABOUTIK: {ESPECES: 50000}},
    ) as calcul_sur_la_periode:
        resultat, _veille = _comparer_la_veille_a_ces_clotures(
            [_cloture(avant_veille["debut"], veille["fin"], 50000)], 12345
        )
    assert calcul_sur_la_periode.call_args.args[0] == {
        "debut": avant_veille["debut"],
        "fin": veille["fin"],
    }
    assert resultat["identique"]
    # La J va du jeudi 10 à 4 h au samedi 12 à 4 h : services du jeudi et du vendredi.
    # / The J runs Thu 4 am to Sat 4 am: Thursday's and Friday's services.
    assert resultat["jours_lisibles"] == "jeu 10 Déc – ven 11 Déc"


def test_une_journee_sans_cloture_le_dit():
    """Aucune J sur la journée. / No J on the day."""
    resultat, _veille = _comparer_la_veille_a_ces_clotures([], 12345)
    assert resultat == {"existe": False}


@pytest.mark.django_db
def test_chaque_cloture_j_du_lieu_egale_le_calcul_du_tableau_de_bord(tenant):
    """
    Les deux moteurs donnent le même chiffre : pour CHAQUE clôture J du lieu `lespass`,
    le chiffre d'affaires figé (`total_general`) vaut la somme des cases du tableau de
    bord calculées sur les mêmes bornes.
    / Both engines agree: each J's fixed revenue equals the dashboard's computation on
    the same bounds.
    """
    from comptabilite.models import ClotureCaisse

    with tenant_context(tenant):
        clotures = list(
            ClotureCaisse.objects.filter(niveau=ClotureCaisse.NIVEAU_JOURNALIER).values(
                "datetime_debut", "datetime_fin", "total_general"
            )
        )
        if not clotures:
            pytest.fail("Le lieu `lespass` n'a aucune clôture J : rien à comparer.")

        ecarts = []
        for cloture in clotures:
            calcul = tableau_de_bord._chiffre_d_affaires_par_app_et_par_moyen(
                cloture["datetime_debut"], cloture["datetime_fin"]
            )
            total_calcule = 0
            for montants_par_moyen in calcul.values():
                total_calcule += sum(montants_par_moyen.values())
            if total_calcule != cloture["total_general"]:
                ecarts.append(
                    (cloture["datetime_debut"], cloture["total_general"], total_calcule)
                )

    assert ecarts == []


@pytest.mark.django_db
def test_le_lien_vers_plusieurs_clotures_filtre_la_liste(admin_client, tenant):
    """
    Le lien « plusieurs clôtures » (`?uuid__in=a,b`) est accepté par la liste des
    clôtures de l'admin, et ne montre que celles-ci.
    / The several-closures link is accepted by the admin list and shows only them.
    """
    from django.urls import reverse

    from comptabilite.models import ClotureCaisse

    with tenant_context(tenant):
        uuids_des_clotures = list(
            ClotureCaisse.objects.filter(
                niveau=ClotureCaisse.NIVEAU_JOURNALIER
            ).values_list("uuid", flat=True)[:3]
        )
    if len(uuids_des_clotures) < 3:
        pytest.fail("Il faut trois clôtures J dans le lieu `lespass`.")
    deux_premieres = uuids_des_clotures[:2]
    troisieme = uuids_des_clotures[2]

    reponse = admin_client.get(
        reverse("staff_admin:comptabilite_cloturecaisse_changelist")
        + "?uuid__in="
        + ",".join(str(identifiant) for identifiant in deux_premieres)
    )
    contenu = reponse.content.decode()
    assert reponse.status_code == 200
    for identifiant in deux_premieres:
        assert str(identifiant) in contenu
    assert str(troisieme) not in contenu


@pytest.mark.django_db
def test_sans_billetterie_pas_de_prochains_evenements(tenant):
    """
    Module billetterie éteint : les prochains événements valent None (la section
    n'est pas affichée) et ne sont pas lus. Allumé : c'est une liste.
    / Ticketing off: next events are None and not read. On: a list.
    """
    from BaseBillet.models import Configuration

    with tenant_context(tenant):
        configuration = Configuration.get_solo()
        with patch.object(Configuration, "get_solo", return_value=configuration):
            configuration.module_billetterie = False
            with patch.object(tableau_de_bord, "_prochains_evenements") as lecture:
                chiffres_billetterie_eteinte = (
                    tableau_de_bord.chiffres_du_tableau_de_bord()
                )
            configuration.module_billetterie = True
            chiffres_billetterie_allumee = tableau_de_bord.chiffres_du_tableau_de_bord()

    assert chiffres_billetterie_eteinte["prochains_evenements"] is None
    assert lecture.call_count == 0
    assert isinstance(chiffres_billetterie_allumee["prochains_evenements"], list)


class _AnnulerLaCorrection(Exception):
    """Levée exprès pour annuler la vente de correction. / Raised to roll back."""


@pytest.mark.django_db
def test_une_vente_corrigee_compte_dans_son_nouveau_moyen(tenant):
    """
    Une vente payée en espèces, puis corrigée en carte bancaire à la caisse : ses
    règlements nets ne sont plus en espèces mais en carte bancaire. La correction est
    écrite par les vrais services (`ouvrir_vente`, `ajouter_reglement`,
    `encaisser_vente`), comme `corriger_moyen_paiement` : une vente CORRECTION liée,
    sans article, avec −montant en espèces et +montant en carte bancaire. Tout est
    annulé à la fin du test.
    / A cash sale corrected to card: its net payments move to card. Written by the
    real services, then rolled back.
    """
    from django.db import transaction
    from django.db.models import Count

    from BaseBillet.services_vente import (
        ajouter_reglement,
        encaisser_vente,
        ouvrir_vente,
    )

    nets_avant = None
    nets_apres = None
    montant_de_la_vente = None
    with tenant_context(tenant):
        # Le compte des règlements se pose AVANT le filtre sur le moyen : posé après,
        # il ne compterait que les règlements en espèces, et une vente espèces + CB
        # passerait pour une vente en espèces seulement.
        # / Count settlements BEFORE filtering on the method, else only cash ones count.
        vente_en_especes = (
            Vente.objects.annotate(nombre_de_reglements=Count("reglements"))
            .filter(
                statut=Vente.Statut.REGLEE,
                nature=Vente.Nature.VENTE,
                unite="EUR",
                reglements__moyen=PaymentMethod.CASH,
                nombre_de_reglements=1,
            )
            .exclude(ventes_derivees__nature=Vente.Nature.CORRECTION)
            .first()
        )
        if vente_en_especes is None:
            pytest.fail("Le seed n'a pas de vente réglée en espèces seulement.")
        montant_de_la_vente = vente_en_especes.reglements.get().montant
        la_vente_seule = Vente.objects.filter(pk=vente_en_especes.pk).values("pk")

        try:
            with transaction.atomic():
                nets_avant = tableau_de_bord._reglements_nets_par_vente(la_vente_seule)

                vente_de_correction = ouvrir_vente(
                    origine=SaleOrigin.LABOUTIK,
                    nature=Vente.Nature.CORRECTION,
                    point_de_vente=vente_en_especes.point_de_vente,
                    vente_liee=vente_en_especes,
                )
                ajouter_reglement(
                    vente=vente_de_correction,
                    moyen=PaymentMethod.CASH,
                    montant=-montant_de_la_vente,
                )
                ajouter_reglement(
                    vente=vente_de_correction,
                    moyen=PaymentMethod.CC,
                    montant=montant_de_la_vente,
                )
                encaisser_vente(vente_de_correction)

                nets_apres = tableau_de_bord._reglements_nets_par_vente(la_vente_seule)
                raise _AnnulerLaCorrection()
        except _AnnulerLaCorrection:
            pass

    assert nets_avant[vente_en_especes.pk] == {ESPECES: montant_de_la_vente}
    assert nets_apres[vente_en_especes.pk] == {CARTE_BANCAIRE: montant_de_la_vente}


@pytest.mark.django_db
def test_le_total_des_apps_egale_le_chiffre_d_affaires_du_rapport(tenant):
    """
    La somme de toutes les cases (app × moyen) vaut exactement le chiffre d'affaires
    TTC du rapport comptable. Le rangement par `CASE` partitionne les articles : ce
    test protège contre une jointure qui doublerait des articles, et contre une vente
    sans moyen trouvé (KeyError).
    / All cells add up to the report's revenue: guards against a doubling join and a
    sale with no method found.
    """
    with tenant_context(tenant):
        fin = timezone.now()
        debut = fin - timedelta(days=365)
        total_par_app_et_par_moyen = (
            tableau_de_bord._chiffre_d_affaires_par_app_et_par_moyen(debut, fin)
        )
        total_du_rapport = RapportDesVentes(
            debut, fin, mode=MODE_CALENDAIRE
        ).section_chiffre_affaires()["total_ttc_en_centimes"]

    if not total_du_rapport:
        pytest.fail(
            "Aucune vente sur un an dans le lieu `lespass` : le test ne prouverait rien."
        )
    somme_de_toutes_les_cases = 0
    for total_par_moyen in total_par_app_et_par_moyen.values():
        somme_de_toutes_les_cases += sum(total_par_moyen.values())
    assert somme_de_toutes_les_cases == total_du_rapport


def _app_d_un_article(article):
    """L'app que la règle donne à un article. / The app the rule gives to an item."""
    return (
        LigneArticle.objects.filter(pk=article.pk)
        .annotate(app=tableau_de_bord._app_de_l_article())
        .values_list("app", flat=True)
        .get()
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "filtre_de_l_article, app_attendue",
    [
        ({"booking__isnull": False}, tableau_de_bord.APP_RESSOURCE),
        (
            {
                "reservation__isnull": False,
                "booking__isnull": True,
                "contributions_crowds__isnull": True,
            },
            tableau_de_bord.APP_RESERVATION,
        ),
        (
            {
                "membership__isnull": False,
                "reservation__isnull": True,
                "booking__isnull": True,
                "contributions_crowds__isnull": True,
            },
            tableau_de_bord.APP_ADHESION,
        ),
        (
            {
                "pricesold__productsold__product__methode_caisse__isnull": False,
                "pricesold__productsold__product__categorie_article": Product.NONE,
                "membership__isnull": True,
                "reservation__isnull": True,
                "booking__isnull": True,
                "contributions_crowds__isnull": True,
            },
            tableau_de_bord.APP_LABOUTIK,
        ),
    ],
)
def test_chaque_article_va_dans_l_app_de_son_produit(
    tenant, filtre_de_l_article, app_attendue
):
    """
    Chaque règle range l'article dans l'app attendue, quel que soit l'endroit de la
    vente (choix du mainteneur : l'app vient du produit).
    / Each rule puts the item in the expected app, wherever it was sold.
    """
    with tenant_context(tenant):
        article = LigneArticle.objects.filter(**filtre_de_l_article).first()
        if article is None:
            pytest.fail(
                f"Aucun article du seed pour {app_attendue} : le test ne prouverait rien."
            )
        assert _app_d_un_article(article) == app_attendue


# --------------------------------------------------------------------------- #
# La page                                                                      #
# --------------------------------------------------------------------------- #


@pytest.mark.django_db
def test_le_tableau_de_bord_affiche_les_chiffres_sans_les_modules(admin_client):
    """
    Le tableau de bord porte le chiffre d'affaires et les prochains événements ; les
    cartes des modules sont sur leur page.
    / The dashboard carries revenue and next events; module cards have their page.
    """
    reponse = admin_client.get("/admin/")
    assert reponse.status_code == 200
    contenu = reponse.content.decode()
    assert 'data-testid="dashboard-chiffre-affaires-tableau"' in contenu
    assert 'data-testid="dashboard-chiffre-affaires-total"' in contenu
    assert 'data-testid="dashboard-prochains-evenements"' in contenu
    assert 'id="dashboard-modules"' not in contenu


@pytest.mark.django_db
def test_le_detail_par_moyen_est_replie_derriere_un_chevron(admin_client, tenant):
    """
    Chaque app a un bouton à chevron, fermé au chargement (`aria-expanded="false"`).
    Ses lignes de moyens sont dans la page mais cachées, et `x-show` les affiche à
    l'ouverture. Le clic lui-même (Alpine.js) n'est pas exécuté ici : pas de navigateur.
    / Each app has a chevron button, closed on load; its method rows are hidden.
    """
    with tenant_context(tenant):
        chiffres = tableau_de_bord.chiffres_du_tableau_de_bord()
    lignes = chiffres["chiffre_d_affaires"]["lignes"]
    if not lignes:
        pytest.fail("Aucune vente sur trois journées : le test ne prouverait rien.")
    premiere_app = lignes[0]
    premier_moyen = premiere_app["moyens"][0]

    contenu = admin_client.get("/admin/").content.decode()

    marqueur_du_bouton = (
        f'data-testid="dashboard-chiffre-affaires-app-{premiere_app["code"]}'
        '-bouton-detail"'
    )
    debut_du_bouton = contenu.index(marqueur_du_bouton)
    bouton = contenu[debut_du_bouton : contenu.index(">", debut_du_bouton)]
    assert 'aria-expanded="false"' in bouton

    marqueur_du_moyen = (
        f'data-testid="dashboard-chiffre-affaires-app-{premiere_app["code"]}'
        f'-moyen-{premier_moyen["code"]}"'
    )
    debut_du_moyen = contenu.index(marqueur_du_moyen)
    ligne_du_moyen = contenu[debut_du_moyen : contenu.index(">", debut_du_moyen)]
    assert 'x-show="detailOuvert"' in ligne_du_moyen
    assert "display:none" in ligne_du_moyen


def test_un_moyen_a_zero_un_jour_laisse_sa_case_vide():
    """
    Une case d'un moyen à zéro ce jour-là est vide : seuls les montants réels
    s'affichent. Les lignes d'app et le total gardent leurs « 0,00 € ».
    / A method's zero cell is empty; app rows and the total keep their zeros.
    """
    tableau = _tableau_avec_ces_ventes(
        [{tableau_de_bord.APP_LABOUTIK: {ESPECES: 500}}, {}, {}]
    )

    ligne_de_laboutik = tableau["lignes"][0]
    assert ligne_de_laboutik["montants"] == ["5,00\xa0€", "0,00\xa0€", "0,00\xa0€"]
    assert ligne_de_laboutik["moyens"][0]["montants"] == ["5,00\xa0€", "", ""]


@pytest.mark.django_db
def test_les_prochains_evenements_sont_a_venir_et_dans_l_ordre(tenant):
    """
    Au plus trois événements, tous à venir, du plus proche au plus lointain, sans
    créneau de bénévolat ni événement archivé.
    / At most three upcoming events, soonest first, no volunteering slot, none archived.
    """
    with tenant_context(tenant):
        maintenant = timezone.now()
        prochains = tableau_de_bord._prochains_evenements(FUSEAU_DE_PARIS, maintenant)

    assert len(prochains) <= tableau_de_bord.NOMBRE_D_EVENEMENTS_AFFICHES
    dates = [ligne["evenement"].datetime for ligne in prochains]
    assert dates == sorted(dates)
    for ligne in prochains:
        assert ligne["evenement"].datetime >= maintenant
        assert ligne["evenement"].archived is False
        assert ligne["evenement"].categorie != "ACT"


@pytest.mark.django_db
def test_le_montant_d_un_evenement_suit_la_definition_du_rapport(tenant):
    """
    Le montant encaissé d'un événement est lu par une requête à part (sans borne de
    date, pour rester rapide). Il doit valoir le chiffre d'affaires TTC du rapport
    comptable « depuis toujours » sur les articles de cet événement.
    / The event amount, read by its own fast query, equals the report's all-time
    revenue for the event's items.
    """
    from datetime import datetime
    from datetime import timezone as fuseaux_python

    from django.db.models import Sum

    from BaseBillet.models import Event

    debut_de_toutes_les_ventes = datetime(2000, 1, 1, tzinfo=fuseaux_python.utc)
    with tenant_context(tenant):
        maintenant = timezone.now()
        evenement_avec_des_ventes = (
            Event.objects.filter(
                reservation__lignearticles__vente__statut=Vente.Statut.REGLEE,
                reservation__lignearticles__total_ttc__gt=0,
            )
            .distinct()
            .first()
        )
        if evenement_avec_des_ventes is None:
            pytest.fail("Aucun événement du seed n'a de vente réglée.")

        # Le calcul du tableau de bord, sur cet événement précis.
        # / The dashboard computation, on this very event.
        with patch.object(Event.objects, "filter") as faux_filtre:
            faux_filtre.return_value.exclude.return_value.order_by.return_value = [
                evenement_avec_des_ventes
            ]
            ligne = tableau_de_bord._prochains_evenements(FUSEAU_DE_PARIS, maintenant)[
                0
            ]

        montant_du_rapport = (
            RapportDesVentes(
                debut_de_toutes_les_ventes, maintenant, mode=MODE_CALENDAIRE
            )
            ._articles_du_chiffre_d_affaires()
            .filter(reservation__event=evenement_avec_des_ventes)
            .aggregate(total=Sum("total_ttc"))["total"]
        )

    assert montant_du_rapport
    assert ligne["montant"] == tableau_de_bord.euros_a_la_francaise(montant_du_rapport)


# --------------------------------------------------------------------------- #
# Les soldes des monnaies du lieu                                              #
# --------------------------------------------------------------------------- #


def _modules(federation=True, monnaie_locale=True, caisse=True):
    """Une fausse Configuration : seulement ses modules. / Fake module flags."""
    return SimpleNamespace(
        module_federation=federation,
        module_monnaie_locale=monnaie_locale,
        module_caisse=caisse,
    )


def _cle_du_solde_fed(tenant):
    """La clé du cache du solde FED du lieu. / The venue FED balance cache key."""
    return tableau_de_bord.CLE_DU_CACHE_DU_SOLDE_FED_DU_LIEU.format(
        schema=tenant.schema_name
    )


@pytest.mark.django_db
def test_les_soldes_comptent_le_lieu_les_comptes_et_les_cartes(tenant):
    """
    Pour chaque monnaie créée par le lieu, les colonnes valent la somme des tokens du
    portefeuille du lieu (ses deux portefeuilles), des comptes des personnes et des
    cartes anonymes, recalculée ici token par token.
    / Each column equals the venue wallets', people's and anonymous cards' tokens,
    recomputed here one by one.
    """
    from AuthBillet.models import Wallet
    from fedow_connect.models import FedowConfig
    from fedow_core.models import Token

    with tenant_context(tenant):
        with (
            patch.object(tableau_de_bord, "_solde_fed_du_lieu", return_value=None),
            patch.object(tableau_de_bord, "lieu_en_moteur_legacy", return_value=False),
        ):
            monnaies = tableau_de_bord._soldes_des_monnaies_du_lieu(_modules())

        portefeuilles_du_lieu = set(
            Wallet.objects.filter(
                origin=tenant, name=f"Lieu {tenant.schema_name}"
            ).values_list("pk", flat=True)
        )
        portefeuilles_du_lieu.add(FedowConfig.get_solo().wallet_id)

        attendu = {}
        tokens_des_monnaies_du_lieu = Token.objects.filter(
            asset__tenant_origin=tenant, asset__archive=False
        ).select_related("asset", "wallet")
        for token in tokens_des_monnaies_du_lieu:
            if token.wallet_id in portefeuilles_du_lieu:
                colonne = "lieu"
            elif hasattr(token.wallet, "user"):
                colonne = "comptes"
            elif hasattr(token.wallet, "carte_ephemere"):
                colonne = "cartes"
            else:
                continue
            monnaie = attendu.setdefault(
                token.asset_id,
                {"lieu": 0, "comptes": 0, "cartes": 0, "porteurs": 0, "unite": ""},
            )
            monnaie[colonne] += token.value
            if colonne != "lieu" and token.value != 0:
                monnaie["porteurs"] += 1
            if (
                token.asset.category
                not in tableau_de_bord.CATEGORIES_DE_MONNAIE_EN_EUROS
            ):
                monnaie["unite"] = token.asset.currency_code

    le_seed_a_les_trois_colonnes = any(m["lieu"] for m in attendu.values()) and any(
        m["comptes"] or m["cartes"] for m in attendu.values()
    )
    if not monnaies or not le_seed_a_les_trois_colonnes:
        pytest.fail(
            "Le seed doit avoir des tokens sur le portefeuille du lieu ET chez le "
            "public : sinon le test ne prouverait rien."
        )

    def ecrit(centimes, unite):
        return tableau_de_bord.montant_a_la_francaise_dans_l_unite(centimes, unite)

    for ligne in monnaies:
        monnaie = attendu[ligne["identifiant"]]
        unite = monnaie["unite"]
        assert ligne["portefeuille_du_lieu"] == ecrit(monnaie["lieu"], unite)
        assert ligne["sur_les_comptes"] == ecrit(monnaie["comptes"], unite)
        assert ligne["sur_les_cartes"] == ecrit(monnaie["cartes"], unite)
        total = monnaie["lieu"] + monnaie["comptes"] + monnaie["cartes"]
        assert ligne["total"] == ecrit(total, unite)
        assert ligne["porteurs"] == monnaie["porteurs"]


@pytest.mark.django_db
def test_un_lieu_sur_l_ancien_fedow_n_a_ni_monnaies_locales_ni_boite_fed(tenant):
    """
    Un lieu sur l'ancien Fedow (legacy, V1) garde ses monnaies locales chez Fedow :
    pas de section des monnaies locales. Pas de boîte FED non plus, même avec la
    fédération, la caisse et la monnaie locale allumées : Fedow n'est pas appelé.
    / A V1 venue: no local currency section, no FED box, Fedow not called.
    """
    with tenant_context(tenant):
        with (
            patch.object(tableau_de_bord, "lieu_en_moteur_legacy", return_value=True),
            patch.object(tableau_de_bord, "_solde_fed_du_lieu") as lecture_du_fed,
        ):
            soldes = tableau_de_bord._soldes_des_monnaies_du_lieu(_modules())
            boite_fed = tableau_de_bord._monnaie_federee_du_lieu(_modules())
    assert soldes is None
    assert boite_fed is None
    assert lecture_du_fed.call_count == 0


@pytest.mark.django_db
def test_le_solde_fed_du_lieu_vient_de_fedow_et_reste_une_minute_en_cache(tenant):
    """
    Le solde FED du lieu est lu chez Fedow, écrit en euros, puis gardé en cache : un
    second affichage n'appelle pas Fedow.
    / The FED balance comes from Fedow, then stays cached: no second call.

    Cache en mémoire (`CACHE_EN_MEMOIRE`) : le test ne dépend pas d'un memcached
    joignable depuis le conteneur.
    / In-memory cache: the test does not depend on a reachable memcached.
    """
    with tenant_context(tenant), override_settings(CACHES=CACHE_EN_MEMOIRE):
        cache.clear()
        with patch.object(tableau_de_bord, "FedowAPI") as faux_fedow:
            lecture = faux_fedow.return_value.wallet.get_total_fed_token_du_lieu
            lecture.return_value = 1350
            premier = tableau_de_bord._solde_fed_du_lieu()
            second = tableau_de_bord._solde_fed_du_lieu()
            sous_la_cle_du_lieu = cache.get(_cle_du_solde_fed(tenant))

    assert premier == {"montant": "13,50\xa0€", "fedow_injoignable": False}
    assert second == premier
    assert lecture.call_count == 1
    assert sous_la_cle_du_lieu == 1350


@pytest.mark.django_db
def test_fedow_injoignable_ne_casse_pas_le_tableau_de_bord(tenant):
    """
    Fedow en erreur : la ligne FED le dit, et l'échec est gardé une minute en cache.
    Le second affichage n'appelle pas Fedow : un Fedow lent ne bloque pas un worker
    à chaque affichage. Une fois le cache vidé (la minute passée), on réessaie.
    / Fedow error: the row says so, the failure is cached one minute (no second call);
    once the cache is gone, it retries.
    """
    with tenant_context(tenant), override_settings(CACHES=CACHE_EN_MEMOIRE):
        cache.clear()
        with patch.object(tableau_de_bord, "FedowAPI") as faux_fedow:
            lecture = faux_fedow.return_value.wallet.get_total_fed_token_du_lieu
            lecture.side_effect = Exception("Fedow répond 500")
            premiere_ligne_fed = tableau_de_bord._solde_fed_du_lieu()
            seconde_ligne_fed = tableau_de_bord._solde_fed_du_lieu()
            appels_dans_la_minute = lecture.call_count
            cache.delete(_cle_du_solde_fed(tenant))
            tableau_de_bord._solde_fed_du_lieu()

    ligne_en_erreur = {"montant": "", "fedow_injoignable": True}
    assert premiere_ligne_fed == ligne_en_erreur
    assert seconde_ligne_fed == ligne_en_erreur
    assert appels_dans_la_minute == 1
    assert lecture.call_count == 2


def test_la_lecture_chez_fedow_n_additionne_que_le_fed():
    """
    `get_total_fed_token_du_lieu` additionne les tokens FED du portefeuille du lieu
    rendu par Fedow, et ignore les autres monnaies. Une réponse autre que 200 lève
    une exception.
    / Adds up only FED tokens; a non-200 answer raises.
    """
    from fedow_connect.fedow_api import WalletFedow

    configuration_fedow = SimpleNamespace(fedow_place_wallet_uuid="uuid-du-lieu")
    reponse = SimpleNamespace(
        status_code=200,
        json=lambda: {
            "tokens": [
                {"asset_category": "FED", "value": 1350},
                {"asset_category": "TLF", "value": 9999},
            ]
        },
    )
    with patch("fedow_connect.fedow_api._get", return_value=reponse) as faux_get:
        total = WalletFedow(configuration_fedow).get_total_fed_token_du_lieu()
    assert total == 1350
    assert faux_get.call_args.kwargs["path"] == "wallet/uuid-du-lieu"

    reponse_en_erreur = SimpleNamespace(status_code=500, json=lambda: {})
    with patch("fedow_connect.fedow_api._get", return_value=reponse_en_erreur):
        with pytest.raises(Exception):
            WalletFedow(configuration_fedow).get_total_fed_token_du_lieu()


@pytest.mark.django_db
def test_le_tableau_de_bord_affiche_la_boite_fed_apres_les_monnaies(admin_client):
    """
    La boîte « Monnaie fédérée (FED) » est une section à part, après celle des
    monnaies du lieu : prochain versement et versement précédent.
    / The FED box is its own section, after the venue currencies.
    """
    ligne_fed = {"montant": "13,50\xa0€", "fedow_injoignable": False}
    dernier_versement = {
        "montant": "120,00\xa0€",
        "date_lisible": "lundi 7 décembre 2026",
    }
    with (
        patch.object(tableau_de_bord, "_solde_fed_du_lieu", return_value=ligne_fed),
        patch.object(
            tableau_de_bord, "_dernier_versement_fed", return_value=dernier_versement
        ),
    ):
        contenu = admin_client.get("/admin/").content.decode()

    position_des_monnaies = contenu.index('data-testid="dashboard-soldes-monnaies"')
    position_de_la_boite_fed = contenu.index('data-testid="dashboard-monnaie-federee"')
    assert position_des_monnaies < position_de_la_boite_fed
    boite_fed = contenu[position_de_la_boite_fed:]
    assert "dashboard-soldes-monnaies-fed" not in contenu
    assert "13,50\xa0€" in boite_fed
    assert "120,00\xa0€" in boite_fed
    assert (
        "Dernier versement effectué le lundi 7 décembre 2026, disponible sur votre "
        "compte Stripe." in boite_fed
    )
    assert "En attente de la migration complète" not in contenu


@pytest.mark.django_db
def test_chaque_boite_suit_son_module(tenant):
    """
    La boîte FED suit `module_federation` (éteint : Fedow n'est pas appelé), la
    section des monnaies locales suit `module_monnaie_locale`.
    / The FED box follows the federation module (off: Fedow not called), the local
    currency section the local currency module.
    """
    ligne_fed = {"montant": "1,00\xa0€", "fedow_injoignable": False}
    with tenant_context(tenant):
        with (
            patch.object(tableau_de_bord, "lieu_en_moteur_legacy", return_value=False),
            patch.object(
                tableau_de_bord, "_solde_fed_du_lieu", return_value=ligne_fed
            ) as lecture_du_fed,
            patch.object(tableau_de_bord, "_dernier_versement_fed", return_value=None),
        ):
            boite_fed_allumee = tableau_de_bord._monnaie_federee_du_lieu(
                _modules(federation=True)
            )
            boite_fed_eteinte = tableau_de_bord._monnaie_federee_du_lieu(
                _modules(federation=False)
            )
            monnaies_allumees = tableau_de_bord._soldes_des_monnaies_du_lieu(
                _modules(monnaie_locale=True)
            )
            monnaies_eteintes = tableau_de_bord._soldes_des_monnaies_du_lieu(
                _modules(monnaie_locale=False)
            )

    assert boite_fed_allumee["prochain_versement"] == ligne_fed
    assert boite_fed_eteinte is None
    assert lecture_du_fed.call_count == 1
    assert isinstance(monnaies_allumees, list)
    assert monnaies_eteintes is None


@pytest.mark.django_db
def test_lieu_non_relie_a_fedow_pas_de_boite_fed(tenant):
    """
    Fédération allumée mais lieu non relié à Fedow (`_solde_fed_du_lieu` rend None) :
    pas de boîte FED.
    / Federation on but no Fedow link: no FED box.
    """
    with tenant_context(tenant):
        with patch.object(tableau_de_bord, "_solde_fed_du_lieu", return_value=None):
            assert tableau_de_bord._monnaie_federee_du_lieu(_modules()) is None


@pytest.mark.django_db
def test_caisse_et_monnaie_locale_eteintes_pas_de_boite_fed(tenant):
    """
    Lieu V2 avec la fédération, mais sans caisse ni monnaie locale : pas de boîte
    FED, et Fedow n'est pas appelé.
    / V2 venue, federation on, no POS and no local currency: no FED box.
    """
    with tenant_context(tenant):
        with (
            patch.object(tableau_de_bord, "lieu_en_moteur_legacy", return_value=False),
            patch.object(tableau_de_bord, "_solde_fed_du_lieu") as lecture_du_fed,
        ):
            boite_fed = tableau_de_bord._monnaie_federee_du_lieu(
                _modules(caisse=False, monnaie_locale=False)
            )

    assert boite_fed is None
    assert lecture_du_fed.call_count == 0


@pytest.mark.django_db
def test_la_caisse_seule_ou_la_monnaie_locale_seule_suffit_pour_la_boite_fed(tenant):
    """
    Lieu V2 avec la fédération : la caisse seule suffit, la monnaie locale seule
    aussi.
    / V2 venue, federation on: the POS alone is enough, local currency alone too.
    """
    ligne_fed = {"montant": "1,00\xa0€", "fedow_injoignable": False}
    with tenant_context(tenant):
        with (
            patch.object(tableau_de_bord, "lieu_en_moteur_legacy", return_value=False),
            patch.object(tableau_de_bord, "_solde_fed_du_lieu", return_value=ligne_fed),
            patch.object(tableau_de_bord, "_dernier_versement_fed", return_value=None),
        ):
            boite_avec_la_caisse_seule = tableau_de_bord._monnaie_federee_du_lieu(
                _modules(caisse=True, monnaie_locale=False)
            )
            boite_avec_la_monnaie_locale_seule = (
                tableau_de_bord._monnaie_federee_du_lieu(
                    _modules(caisse=False, monnaie_locale=True)
                )
            )

    assert boite_avec_la_caisse_seule["prochain_versement"] == ligne_fed
    assert boite_avec_la_monnaie_locale_seule["prochain_versement"] == ligne_fed


class _AnnulerLeVirement(Exception):
    """Levée exprès pour annuler la vente copiée. / Raised to roll back."""


@pytest.mark.django_db
def test_le_versement_precedent_est_la_derniere_vente_virement_recu(tenant):
    """
    Le versement précédent est la vente « virement reçu » (clé `virement-recu-…`)
    réglée la plus récente : son montant et sa date, en heure du lieu. Une vente
    ordinaire plus récente ne compte pas. Sans virement reçu : None. La vente est
    copiée d'une vraie vente dans une transaction annulée.
    / The last payout is the latest settled "transfer received" sale; rolled back.
    """
    from django.db import transaction
    from django.db.models import Max

    from BaseBillet.services_vente import PREFIXE_DE_LA_CLE_D_UN_VIREMENT_RECU

    versement_sans_virement = "non lu"
    versement = None
    with tenant_context(tenant):
        if Vente.objects.filter(
            idempotency_key__startswith=PREFIXE_DE_LA_CLE_D_UN_VIREMENT_RECU
        ).exists():
            pytest.fail("Le lieu `lespass` a déjà un virement reçu : test à revoir.")
        versement_sans_virement = tableau_de_bord._dernier_versement_fed()

        vente_modele = Vente.objects.filter(statut=Vente.Statut.REGLEE).first()
        try:
            with transaction.atomic():
                plus_grand_numero = Vente.objects.aggregate(plus_grand=Max("numero"))[
                    "plus_grand"
                ]
                for numero, (jours_en_arriere, montant) in enumerate(
                    [(10, 4200), (3, 12000)], start=1
                ):
                    copie = Vente(
                        **{
                            champ.attname: getattr(vente_modele, champ.attname)
                            for champ in Vente._meta.concrete_fields
                        }
                    )
                    copie.uuid = uuid.uuid4()
                    copie.numero = plus_grand_numero + numero
                    copie.idempotency_key = (
                        f"{PREFIXE_DE_LA_CLE_D_UN_VIREMENT_RECU}{uuid.uuid4()}"
                    )
                    copie.total_ttc = montant
                    copie.datetime_encaissement = timezone.now() - timedelta(
                        days=jours_en_arriere
                    )
                    copie.save()
                versement = tableau_de_bord._dernier_versement_fed()
                raise _AnnulerLeVirement()
        except _AnnulerLeVirement:
            pass

    assert versement_sans_virement is None
    assert versement["montant"] == "120,00\xa0€"
    assert versement["date_lisible"] != ""
