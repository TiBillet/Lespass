"""
tests/pytest/test_reprise_de_solde_csv.py
La lecture du CSV des anciens soldes, posé sur le disque du serveur.
/ Reading the old balances CSV, stored on the server's disk.

LOCALISATION : tests/pytest/test_reprise_de_solde_csv.py

Spec : TECH_DOC/SESSIONS/REPRISE_SOLDE/SPEC.md §5.1.
Le dossier des CSV est remplacé par un dossier temporaire (`tmp_path`). Le nom du
fichier suit le schéma courant : on le force avec `monkeypatch`.
/ The CSV folder is replaced by a temp folder; the file name follows the current
schema, forced with monkeypatch.
"""

import logging

import pytest

from laboutik import reprise_de_solde


@pytest.fixture
def dossier_des_csv(tmp_path, monkeypatch):
    """
    Le dossier des CSV pointe vers un dossier temporaire, et le fichier du lieu
    s'appelle `lieu_de_test.csv`.
    / The CSV folder points to a temp folder; the venue file is lieu_de_test.csv.
    """
    monkeypatch.setattr(reprise_de_solde, "DOSSIER_DES_CSV_DE_REPRISE", tmp_path)
    monkeypatch.setattr(
        reprise_de_solde,
        "chemin_du_csv_du_lieu",
        lambda: tmp_path / "lieu_de_test.csv",
    )
    return tmp_path


def ecrire_le_csv(dossier, contenu, encodage="utf-8"):
    chemin = dossier / "lieu_de_test.csv"
    chemin.write_text(contenu, encoding=encodage)
    return chemin


def test_un_solde_en_euros_est_lu_en_centimes(dossier_des_csv):
    ecrire_le_csv(dossier_des_csv, "N° Carte;Solde actuel\n0119107C37;23,50\n")
    assert reprise_de_solde.lire_le_solde_d_une_ancienne_carte("0119107C37") == 2350


def test_l_uid_est_compare_sans_casse_ni_espaces(dossier_des_csv):
    ecrire_le_csv(dossier_des_csv, "N° Carte;Solde actuel\n 0119107c37 ;5\n")
    assert reprise_de_solde.lire_le_solde_d_une_ancienne_carte("0119107C37") == 500
    assert reprise_de_solde.lire_le_solde_d_une_ancienne_carte(" 0119107c37") == 500


def test_une_carte_absente_rend_none(dossier_des_csv):
    ecrire_le_csv(dossier_des_csv, "N° Carte;Solde actuel\n0119107C37;23,50\n")
    assert reprise_de_solde.lire_le_solde_d_une_ancienne_carte("AAAAAAAAAA") is None


def test_pas_de_fichier_leve_fichier_de_reprise_absent(dossier_des_csv):
    with pytest.raises(reprise_de_solde.FichierDeRepriseAbsent):
        reprise_de_solde.lire_le_solde_d_une_ancienne_carte("0119107C37")


@pytest.mark.parametrize("solde_illisible", ["abc", "", "1,234"])
def test_un_solde_illisible_rend_none_et_journalise(
    dossier_des_csv, caplog, solde_illisible
):
    ecrire_le_csv(
        dossier_des_csv, f"N° Carte;Solde actuel\n0119107C37;{solde_illisible}\n"
    )
    with caplog.at_level(logging.ERROR):
        solde = reprise_de_solde.lire_le_solde_d_une_ancienne_carte("0119107C37")
    assert solde is None
    assert "0119107C37" in caplog.text


def test_un_fichier_excel_bom_et_virgule_est_lu(dossier_des_csv):
    # Export Excel : BOM UTF-8 en tête, séparateur virgule, décimale point.
    # / Excel export: UTF-8 BOM, comma separator, dot decimal.
    ecrire_le_csv(
        dossier_des_csv,
        "N° Carte,Solde actuel\n0119107C37,12.00\n",
        encodage="utf-8-sig",
    )
    assert reprise_de_solde.lire_le_solde_d_une_ancienne_carte("0119107C37") == 1200


def test_une_carte_en_double_dans_le_csv_rend_none_et_journalise(
    dossier_des_csv, caplog
):
    # Deux lignes pour la même carte : on ne choisit pas au hasard.
    # / Two lines for the same card: no arbitrary choice.
    ecrire_le_csv(
        dossier_des_csv,
        "N° Carte;Solde actuel\n0119107C37;10,00\n0119107c37;20,00\n",
    )
    with caplog.at_level(logging.ERROR):
        solde = reprise_de_solde.lire_le_solde_d_une_ancienne_carte("0119107C37")
    assert solde is None
    assert "0119107C37" in caplog.text


def test_le_fichier_est_relu_a_chaque_appel(dossier_des_csv):
    # On peut corriger le CSV sans redémarrer le serveur.
    # / The CSV can be fixed without restarting the server.
    chemin = ecrire_le_csv(dossier_des_csv, "N° Carte;Solde actuel\n0119107C37;1\n")
    assert reprise_de_solde.lire_le_solde_d_une_ancienne_carte("0119107C37") == 100
    chemin.write_text("N° Carte;Solde actuel\n0119107C37;2\n", encoding="utf-8")
    assert reprise_de_solde.lire_le_solde_d_une_ancienne_carte("0119107C37") == 200


def test_le_format_de_l_export_de_l_ancien_systeme_est_lu(dossier_des_csv):
    # La vraie ligne d'en-tête et le vrai format de solde (« 3,74 € », avec une
    # espace avant le symbole), séparateur virgule, solde entre guillemets.
    # / The real header and amount format of the old system's export.
    ecrire_le_csv(
        dossier_des_csv,
        "N° Carte,Nom Client,Solde actuel,Dernier passage,Encours autorisé\n"
        '011910CEF6,Camille Exemple,"3,74 €",11/12/2026 19:05:34,"0,00 €"\n'
        '0116757EA6,Alex Exemple,"18,18\u00a0€",18/11/2026 10:00:00,"0,00 €"\n',
    )
    assert reprise_de_solde.lire_le_solde_d_une_ancienne_carte("011910CEF6") == 374
    assert reprise_de_solde.lire_le_solde_d_une_ancienne_carte("0116757EA6") == 1818


def test_un_compte_suffixe_n_est_pas_pris_pour_la_carte(dossier_des_csv):
    # L'ancien système crée des comptes « N° de carte + lettres » (ex. 010C3F778EFFF).
    # Seul le compte au numéro EXACT de la carte lue est repris.
    # / Only the account with the EXACT card number is taken over.
    ecrire_le_csv(
        dossier_des_csv,
        "N° Carte,Nom Client,Solde actuel,Dernier passage,Encours autorisé\n"
        '010C3F778EFFF,Camille Exemple,"5,46 €",17/10/2026 17:03:57,"0,00 €"\n'
        '010C3F778E,Alex Exemple,"6,29 €",17/10/2026 17:03:57,"0,00 €"\n',
    )
    assert reprise_de_solde.lire_le_solde_d_une_ancienne_carte("010C3F778E") == 629
