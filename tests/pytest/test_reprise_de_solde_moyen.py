"""
tests/pytest/test_reprise_de_solde_moyen.py
Le moyen de paiement « Reprise de solde » : il existe, il n'est pas de l'argent, il a
un compte de contrepartie par défaut, et il ne se mélange pas aux moyens offerts.
/ The "balance takeover" payment method: exists, is not money, has a default
counter-account, and is not an "offered" method.

LOCALISATION : tests/pytest/test_reprise_de_solde_moyen.py

Spec : TECH_DOC/SESSIONS/REPRISE_SOLDE/SPEC.md §5.4.
Ces tests ne touchent pas la base : ils lisent des constantes.
/ These tests do not touch the database: they read constants.
"""

from BaseBillet.models import PaymentMethod


def test_le_moyen_reprise_de_solde_existe():
    # Le code est sur deux lettres, comme tous les moyens.
    # / Two-letter code, like every method.
    assert PaymentMethod.REPRISE_SOLDE == "RS"
    assert str(PaymentMethod.REPRISE_SOLDE.label) == "Reprise de solde"


def test_la_reprise_de_solde_n_est_pas_de_l_argent():
    # Le lieu a déjà encaissé cet argent du temps de l'ancien système :
    # une reprise ne doit jamais apparaître dans les encaissements du Z.
    # / The venue already collected this money: never a cash-in in the Z report.
    from comptabilite.rapport import (
        MOYENS_CASHLESS,
        MOYENS_HORS_ARGENT,
        MOYENS_QUI_NE_SONT_PAS_DE_L_ARGENT,
    )

    assert PaymentMethod.REPRISE_SOLDE in MOYENS_HORS_ARGENT
    assert PaymentMethod.REPRISE_SOLDE in MOYENS_QUI_NE_SONT_PAS_DE_L_ARGENT
    assert PaymentMethod.REPRISE_SOLDE not in MOYENS_CASHLESS


def test_la_reprise_a_un_compte_par_defaut():
    # Sans compte de contrepartie, la recharge créditerait 419100 sans débit :
    # l'écriture de la clôture serait refusée.
    # / Without a counter-account, the closure entry would be unbalanced.
    from laboutik.plan_comptable_par_defaut import (
        CORRESPONDANCES_DES_MOYENS_PAR_DEFAUT,
    )

    lignes_de_la_reprise = []
    for correspondance in CORRESPONDANCES_DES_MOYENS_PAR_DEFAUT:
        if correspondance["moyen"] == "RS":
            lignes_de_la_reprise.append(correspondance)

    assert len(lignes_de_la_reprise) == 1
    assert lignes_de_la_reprise[0]["numero"] == "471000"


def test_la_reprise_ne_deplace_pas_les_moyens_offerts():
    # Dans MOYENS_OFFERTS, la seconde égalité d'encaisser_vente serait rompue.
    # / In MOYENS_OFFERTS, encaisser_vente's second equality would break.
    from BaseBillet.services_vente import MOYENS_OFFERTS

    assert PaymentMethod.REPRISE_SOLDE not in MOYENS_OFFERTS


def test_la_reprise_reste_mappable_dans_l_admin():
    # L'admin du plan comptable cache les moyens de laboutik.reports.MOYENS_HORS_ARGENT
    # (Administration/admin/laboutik.py). La reprise doit rester choisissable pour
    # créer sa correspondance vers 471000.
    # / The chart-of-accounts admin hides laboutik.reports.MOYENS_HORS_ARGENT:
    # the takeover must stay selectable to map it.
    from laboutik.reports import MOYENS_HORS_ARGENT as MOYENS_CACHES_DANS_L_ADMIN

    assert PaymentMethod.REPRISE_SOLDE not in MOYENS_CACHES_DANS_L_ADMIN
