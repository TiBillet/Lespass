"""
tests/pytest/test_rapport_cloture_lisible.py
La présentation du rapport de clôture lisible (chantier 08) : en-tête allégé, cashless
avec le nom de sa monnaie, offert hors de la somme, tiroir avec les recharges en
espèces, détail des ventes par catégorie, annexes, aide à la lecture.
/ The readable closure report display (chantier 08).

LOCALISATION : tests/pytest/test_rapport_cloture_lisible.py

Ces tests lisent `comptabilite/presentation.py` sur des rapports écrits à la main : un
rapport est un dictionnaire, la présentation ne touche pas la base (sauf pour le nom
des opérateurs des corrections, absentes ici). Les nouveaux calculs du rapport
(indicateurs, recharges en espèces, détail par produit) sont testés sur de vraies
ventes dans tests/pytest/test_rapport_unique.py.
/ These tests read the presentation on hand-written report dicts; no database.

Spécification : TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-08-rapport-cloture-lisible.md
"""

import copy

from comptabilite.presentation import (
    MENTION_VIDE,
    _section_chiffre_affaires,
    _section_controle,
    _section_en_tete,
    _section_points,
    _tableaux_des_ventes_par_categorie,
    lignes_du_tiroir,
    sections_pour_affichage,
)
from comptabilite.rapport import STATUT_INTEGRITE_OK

UUID_DE_LA_MONNAIE_LOCALE = "11111111-1111-1111-1111-111111111111"
UUID_DE_LA_CATEGORIE_BAR = "22222222-2222-2222-2222-222222222222"
UUID_DE_LA_CATEGORIE_CUISINE = "33333333-3333-3333-3333-333333333333"


def _rapport_d_une_j():
    """
    Un rapport de J écrit à la main, avec toutes les sections que lit la
    présentation. Montants en centimes.
    - Bar : 10 bières vendues à 5,00 € (HT 417 l'une), 2 offertes, achetées 1,20 € ;
    - Cuisine : 3 assiettes à 8,00 €, sans prix d'achat (coût inconnu).
    / A hand-written J report with every section the display reads.
    """
    return {
        "en_tete": {
            "lieu": "Le Bar Test",
            "mentions_legales": {},
            "fuseau_horaire": "Europe/Paris",
            "debut": "2026-12-12T16:00:00+00:00",
            "fin": "2026-12-13T02:00:00+00:00",
            "numero_premiere_vente": 1,
            "numero_derniere_vente": 15,
            "nombre_de_ventes": 15,
            "nombre_de_ventes_gratuites": 1,
            "niveau": "J",
            "numero_de_cloture": 7,
            "total_perpetuel_en_centimes": 123400,
            "nombre_de_ventes_perpetuel": 4321,
        },
        "chiffre_affaires": {
            "total_ttc_en_centimes": 7400,
            "total_ht_en_centimes": 6170,
            "total_tva_en_centimes": 1230,
            "par_moyen": {
                "CA": {"libelle": "Espèces", "total_en_centimes": 2400},
                "LE": {"libelle": "Monnaie locale", "total_en_centimes": 5000},
            },
            "par_taux": {},
            "par_categorie": {
                UUID_DE_LA_CATEGORIE_BAR: {
                    "nom": "Bar",
                    "total_ttc_en_centimes": 5000,
                    "total_ht_en_centimes": 4170,
                    "total_tva_en_centimes": 830,
                },
                UUID_DE_LA_CATEGORIE_CUISINE: {
                    "nom": "Cuisine",
                    "total_ttc_en_centimes": 2400,
                    "total_ht_en_centimes": 2000,
                    "total_tva_en_centimes": 400,
                },
            },
            "par_origine": {},
            "par_journal": {},
        },
        "indicateurs": {
            "nombre_de_paniers": 12,
            "panier_moyen_en_centimes": 617,
            "panier_median_en_centimes": 500,
            "nombre_de_cartes_nfc": 9,
        },
        "reglements": {
            "argent": {
                "total_en_centimes": 4400,
                "par_moyen": {
                    "CA": {"libelle": "Espèces", "total_en_centimes": 4400},
                },
            },
            "cashless": {
                "total_en_centimes": 5000,
                "par_moyen": {
                    "LE": {
                        "libelle": "Monnaie locale",
                        "total_en_centimes": 5000,
                        "par_monnaie": {
                            UUID_DE_LA_MONNAIE_LOCALE: {
                                "nom": "TiBeer",
                                "total_en_centimes": 5000,
                            },
                        },
                    },
                },
            },
            "hors_argent": {"offert_en_centimes": 1000, "points_par_monnaie": {}},
        },
        "caisse_especes": {
            "fond_de_caisse_en_centimes": 10000,
            "especes_recues_en_centimes": 4400,
            "especes_rendues_en_centimes": -500,
            "corrections_en_centimes": 0,
            "sorties_en_centimes": 1000,
            "solde_theorique_en_centimes": 12900,
            "recharges_en_especes_en_centimes": 2000,
        },
        "reconciliation": {
            "argent_recu_en_centimes": 3900,
            "ventes_payees_en_argent_en_centimes": 2400,
            "recharges_en_centimes": 2000,
            "recharges_remboursees_en_centimes": 0,
            "remboursements_en_centimes": 0,
            "cartes_videes_en_centimes": -500,
            "ecarts_d_encaissement_en_centimes": 0,
        },
        "offerts": {
            "quantite": "2.000000",
            "valeur_catalogue_en_centimes": 1000,
            "cout_achat_en_centimes": 240,
            "par_produit": {},
        },
        "annexe": {
            "avoirs": {
                "nombre": 0,
                "total_en_centimes": 0,
                "par_moyen": {},
                "retours_consigne": {"nombre": 0, "total_en_centimes": 0},
                "remboursements_stripe_a_faire_a_la_main": {
                    "nombre": 0,
                    "total_en_centimes": 0,
                },
            },
            "recharges_et_cartes": {
                "recharges_encaissees": {"total_en_centimes": 2000, "par_moyen": {}},
                "cadeau_emis_en_centimes": 0,
                "cartes_videes": {
                    "nombre": 1,
                    "especes_rendues_en_centimes": -500,
                    "jetons_cadeau_repris_en_centimes": 0,
                },
            },
            "ecarts_d_encaissement": {"nombre": 0, "total_en_centimes": 0},
            "corrections": {"nombre": 0, "liste": []},
        },
        "points": {},
        "marge_brute": {
            "chiffre_affaires_ht_en_centimes": 6170,
            "cout_achat_en_centimes": 1440,
            "marge_brute_en_centimes": 4730,
            "nombre_d_articles_au_cout_inconnu": 3,
        },
        "detail": {
            "billets": {},
            "adhesions": {},
            "ventes_par_produit": {
                "biere": {
                    "nom": "Bière",
                    "categorie": UUID_DE_LA_CATEGORIE_BAR,
                    "quantite": "12.000000",
                    "unite": "",
                    "total_ttc_en_centimes": 5000,
                    "total_ht_en_centimes": 4170,
                    "offert_en_centimes": 1000,
                    "cout_achat_en_centimes": 1440,
                    "quantite_offerte": "2.000000",
                    "quantite_au_cout_connu": "12.000000",
                    "au_cout_inconnu": False,
                },
                "assiette": {
                    "nom": "Assiette",
                    "categorie": UUID_DE_LA_CATEGORIE_CUISINE,
                    "quantite": "3.000000",
                    "unite": "",
                    "total_ttc_en_centimes": 2400,
                    "total_ht_en_centimes": 2000,
                    "offert_en_centimes": 0,
                    "cout_achat_en_centimes": 0,
                    "quantite_offerte": "0.000000",
                    "quantite_au_cout_connu": "0.000000",
                    "au_cout_inconnu": True,
                },
            },
        },
        "integrite": {"statut": STATUT_INTEGRITE_OK, "anomalies": []},
    }


def _textes_d_un_tableau(tableau):
    """
    Les textes des cases d'un tableau, ligne par ligne.
    / The cell texts of a table, row by row.
    """
    lignes_en_texte = []
    for ligne in tableau["lignes"]:
        textes_de_la_ligne = []
        for cellule in ligne:
            textes_de_la_ligne.append(cellule["texte"])
        lignes_en_texte.append(textes_de_la_ligne)
    return lignes_en_texte


def _libelles_d_un_tableau(tableau):
    """
    Les textes de la première colonne d'un tableau.
    / The first column texts of a table.
    """
    libelles = []
    for ligne in tableau["lignes"]:
        libelles.append(ligne[0]["texte"])
    return libelles


# ----------------------------------------------------------------------
# En-tête
# / Header
# ----------------------------------------------------------------------


def test_en_tete_sans_les_lignes_dont_ni_le_perpetuel_des_ventes():
    """
    L'en-tête garde le total perpétuel, mais plus les lignes « dont … » ni le nombre
    de ventes perpétuel (ils sont dans les annexes).
    / The header keeps the perpetual total, not the "of which" lines.
    """
    rapport = _rapport_d_une_j()
    section = _section_en_tete(rapport, None)
    libelles = _libelles_d_un_tableau(section["tableaux"][0])

    assert "Total perpétuel" in libelles
    assert "Opérations numérotées" in libelles
    assert "dont avoirs" not in libelles
    assert "dont cartes vidées" not in libelles
    assert "dont corrections" not in libelles
    assert "dont ventes gratuites" not in libelles
    assert "Nombre de ventes perpétuel" not in libelles
    assert section["phrase"] == ""


def test_en_tete_signale_une_anomalie_d_integrite_en_rouge():
    """
    Une anomalie de la chaîne des ventes est rappelée dans l'en-tête, en rouge :
    l'annexe « Contrôle » est en fin de rapport.
    / An integrity anomaly is repeated in the header, in red.
    """
    rapport = _rapport_d_une_j()
    rapport["integrite"] = {
        "statut": "ANOMALIES",
        "anomalies": [{"numero": 12, "raison": "empreinte"}],
    }
    section = _section_en_tete(rapport, None)

    assert section["phrase_en_alerte"] is True
    assert "1 anomalie" in section["phrase"]


# ----------------------------------------------------------------------
# Chiffre d'affaires par moyen
# / Revenue by method
# ----------------------------------------------------------------------


def test_cashless_porte_le_nom_de_sa_monnaie_et_l_offert_est_hors_somme():
    """
    La ligne « Monnaie locale » devient « Monnaie locale — TiBeer » (nom lu dans les
    règlements stockés). L'offert est la dernière ligne, hors de la somme : le
    tableau n'est pas en alerte.
    / The cashless line carries its currency name; the gift line is outside the sum.
    """
    rapport = _rapport_d_une_j()
    section = _section_chiffre_affaires(rapport)
    tableau_par_moyen = None
    for tableau in section["tableaux"]:
        if tableau["testid"] == "chiffre-affaires-par-moyen":
            tableau_par_moyen = tableau

    assert _textes_d_un_tableau(tableau_par_moyen)[1][0] == "Monnaie locale — TiBeer"
    assert _libelles_d_un_tableau(tableau_par_moyen)[-1] == (
        "Offert (non compté dans le chiffre d'affaires)"
    )
    assert tableau_par_moyen["alerte"] is False
    assert len(section["aide"]) > 0


def test_cashless_sans_reglements_garde_son_libelle():
    """
    Un rapport sans le bloc des règlements garde le libellé du moyen tel quel.
    / Without the payments block, the method label is unchanged.
    """
    rapport = _rapport_d_une_j()
    del rapport["reglements"]
    section = _section_chiffre_affaires(rapport)
    tableau_par_moyen = section["tableaux"][1]

    assert "Monnaie locale" in _libelles_d_un_tableau(tableau_par_moyen)


# ----------------------------------------------------------------------
# Tiroir
# / Cash drawer
# ----------------------------------------------------------------------


def test_tiroir_separe_ventes_et_recharges_en_especes():
    """
    Ventes en espèces = reçues + corrections − recharges en espèces. Les lignes
    au-dessus du solde s'additionnent en solde ; plus de ligne « Corrections ».
    / Cash sales = received + corrections − cash top-ups; lines add up to the balance.
    """
    rapport = _rapport_d_une_j()
    lignes = lignes_du_tiroir(rapport["caisse_especes"])

    libelles = []
    montants = {}
    for ligne in lignes:
        libelles.append(ligne["libelle"])
        montants[ligne["libelle"]] = ligne["montant_en_centimes"]

    assert libelles == [
        "Fond de caisse",
        "Ventes en espèces",
        "Recharges en espèces",
        "Espèces rendues",
        "Sorties de caisse",
        "Solde théorique",
    ]
    assert montants["Ventes en espèces"] == 2400
    assert montants["Recharges en espèces"] == 2000

    somme_au_dessus_du_solde = 0
    for ligne in lignes[:-1]:
        somme_au_dessus_du_solde += ligne["montant_en_centimes"]
    assert somme_au_dessus_du_solde == montants["Solde théorique"]


def test_tiroir_d_une_ancienne_cloture_une_ligne_ventes_et_recharges():
    """
    Une clôture stockée avant la clé des recharges en espèces : une seule ligne
    « Ventes et recharges » (reçues + corrections). Le solde reste juste.
    / An older closure: a single "sales and top-ups" line; the balance still holds.
    """
    section_ancienne = copy.deepcopy(_rapport_d_une_j()["caisse_especes"])
    del section_ancienne["recharges_en_especes_en_centimes"]
    lignes = lignes_du_tiroir(section_ancienne)

    assert lignes[1]["libelle"] == "Ventes et recharges"
    assert lignes[1]["montant_en_centimes"] == 4400
    somme_au_dessus_du_solde = 0
    for ligne in lignes[:-1]:
        somme_au_dessus_du_solde += ligne["montant_en_centimes"]
    assert somme_au_dessus_du_solde == lignes[-1]["montant_en_centimes"]


# ----------------------------------------------------------------------
# Détail des ventes façon V1
# / V1-like sales detail
# ----------------------------------------------------------------------


def test_detail_un_tableau_par_categorie_avec_sous_total_et_total():
    """
    Un tableau par catégorie (triées par nom : Bar, Cuisine), chacun fini par
    « Sous-total », puis un tableau « Total ». Bière : 10 vendues, 2 offertes, prix
    moyen (5000 + 1000) / 12 = 5,00 €, achat unitaire 1440 / 12 = 1,20 €, marge HT
    4170 − 1440 = 27,30 €.
    / One table per category with a subtotal, then a total table.
    """
    tableaux = _tableaux_des_ventes_par_categorie(_rapport_d_une_j())

    titres = []
    for tableau in tableaux:
        titres.append(tableau["titre"])
    assert titres == ["Bar", "Cuisine", "Total"]

    lignes_du_bar = _textes_d_un_tableau(tableaux[0])
    assert lignes_du_bar[0] == [
        "Bière",
        "10",
        "2",
        "5,00 €",
        "1,20 €",
        "14,40 €",
        "41,70 €",
        "50,00 €",
        "27,30 €",
    ]
    assert lignes_du_bar[-1][0] == "Sous-total"
    assert tableaux[0]["colonnes"][-1] == "Marge HT"


def test_detail_marge_inconnue_en_tiret_sur_le_produit_et_le_total():
    """
    L'assiette n'a pas de prix d'achat : achat unitaire et marge « — », sur la ligne,
    le sous-total de la cuisine et le total. Les montants HT et TTC restent.
    / Unknown cost: "—" on the product, its subtotal and the total.
    """
    tableaux = _tableaux_des_ventes_par_categorie(_rapport_d_une_j())
    lignes_de_la_cuisine = _textes_d_un_tableau(tableaux[1])

    assiette = lignes_de_la_cuisine[0]
    assert assiette[4] == MENTION_VIDE
    assert assiette[-1] == MENTION_VIDE
    assert assiette[6] == "20,00 €"
    assert lignes_de_la_cuisine[-1][-1] == MENTION_VIDE
    assert _textes_d_un_tableau(tableaux[2])[0][-1] == MENTION_VIDE


def test_detail_sans_aucun_cout_retire_les_colonnes_de_cout_et_de_marge():
    """
    Sans aucun coût d'achat dans le rapport, les colonnes Achat unitaire, Coût
    d'achat et Marge HT sont retirées.
    / Without any purchase cost, cost and margin columns are dropped.
    """
    rapport = _rapport_d_une_j()
    rapport["detail"]["ventes_par_produit"]["biere"]["cout_achat_en_centimes"] = 0
    tableaux = _tableaux_des_ventes_par_categorie(rapport)

    assert tableaux[0]["colonnes"] == [
        "Article",
        "Qté vendue",
        "Qté offerte",
        "Prix moyen TTC",
        "Total HT",
        "Total TTC",
    ]


def test_detail_d_une_ancienne_cloture_tirets_pour_les_colonnes_nouvelles():
    """
    Une clôture stockée avant ce tableau n'a pas `quantite_offerte` : quantité
    offerte et achat unitaire « — » ; le prix moyen est calculé (TTC + offert).
    / An older closure: offered quantity and unit cost "—"; average price computed.
    """
    rapport = _rapport_d_une_j()
    for ligne_du_produit in rapport["detail"]["ventes_par_produit"].values():
        del ligne_du_produit["quantite_offerte"]
        del ligne_du_produit["quantite_au_cout_connu"]
        del ligne_du_produit["au_cout_inconnu"]
    tableaux = _tableaux_des_ventes_par_categorie(rapport)
    biere = _textes_d_un_tableau(tableaux[0])[0]

    assert biere[1] == "12"
    assert biere[2] == MENTION_VIDE
    assert biere[3] == "5,00 €"
    assert biere[4] == MENTION_VIDE
    assert biere[-1] == "27,30 €"


def test_detail_quantite_nulle_donne_un_prix_moyen_en_tiret():
    """
    Une vente et son avoir complet dans la même période : quantité 0, le prix moyen
    est « — » (pas de division par zéro).
    / Zero quantity: the average price is "—".
    """
    rapport = _rapport_d_une_j()
    biere = rapport["detail"]["ventes_par_produit"]["biere"]
    biere["quantite"] = "0.000000"
    biere["quantite_offerte"] = "0.000000"
    biere["quantite_au_cout_connu"] = "0.000000"
    tableaux = _tableaux_des_ventes_par_categorie(rapport)

    assert _textes_d_un_tableau(tableaux[0])[0][3] == MENTION_VIDE


# ----------------------------------------------------------------------
# Annexes et ordre
# / Appendices and order
# ----------------------------------------------------------------------


def test_annexe_des_points_absente_sans_vente_en_points():
    """
    Sans vente en points, l'annexe n'existe pas (plus de section vide).
    / Without points sales, no appendix.
    """
    assert _section_points(_rapport_d_une_j()) is None


def test_annexe_controle_porte_le_perpetuel_et_l_integrite():
    """
    L'annexe « Contrôle » porte le nombre de ventes perpétuel, les ventes gratuites et
    l'intégrité ; une anomalie la met en rouge avec son tableau.
    / The control appendix: perpetual sales, free sales, integrity.
    """
    rapport = _rapport_d_une_j()
    section = _section_controle(rapport)
    assert _textes_d_un_tableau(section["tableaux"][0]) == [
        ["Nombre de ventes perpétuel", "4321"],
        ["Ventes gratuites sur la période", "1"],
        ["Intégrité de la chaîne des ventes", STATUT_INTEGRITE_OK],
    ]
    assert section["phrase_en_alerte"] is False

    rapport["integrite"] = {
        "statut": "ANOMALIES",
        "anomalies": [{"numero": 12, "raison": "empreinte"}],
    }
    section_en_anomalie = _section_controle(rapport)
    assert section_en_anomalie["phrase_en_alerte"] is True
    assert section_en_anomalie["tableaux"][1]["alerte"] is True


def test_annexe_controle_absente_du_rapport_x():
    """
    Le rapport X n'a ni perpétuel ni intégrité : pas d'annexe « Contrôle ».
    / The X report has no control appendix.
    """
    rapport_x = _rapport_d_une_j()
    del rapport_x["integrite"]
    del rapport_x["en_tete"]["nombre_de_ventes_perpetuel"]

    assert _section_controle(rapport_x) is None


def test_ordre_des_sections_toutes_ouvertes_avec_les_aides():
    """
    L'ordre du chantier 08, toutes les sections ouvertes ; « Règlements », « Points »
    (vide) et « Intégrité » ne sont plus des sections. Les sections compliquées ont
    une aide.
    / Chantier 08 order, all open; sections with a reading help.
    """
    sections = sections_pour_affichage(_rapport_d_une_j())

    cles = []
    for section in sections:
        cles.append(section["cle"])
        assert section["repliee"] is False
    assert cles == [
        "en_tete",
        "chiffre_affaires",
        "indicateurs",
        "encaissements",
        "caisse_especes",
        "offerts",
        "detail",
        "marge_brute",
        "reconciliation",
        "annexe",
        "controle",
    ]

    cles_avec_une_aide = []
    for section in sections:
        if section["aide"]:
            cles_avec_une_aide.append(section["cle"])
    assert cles_avec_une_aide == [
        "chiffre_affaires",
        "indicateurs",
        "encaissements",
        "caisse_especes",
        "offerts",
        "detail",
        "marge_brute",
        "reconciliation",
        "annexe",
        "controle",
    ]
