"""
Le mail de fin d'une mise à jour programmée de la prod.
/ The end-of-update mail of a scheduled production update.

LOCALISATION : tests/pytest/test_mail_mise_a_jour.py

Code testé / Tested code : Administration/management/commands/mail_mise_a_jour.py
Le gestionnaire de sortie de scripts/mise_a_jour_prod.sh, qui l'appelle, n'est pas testé ici
(il ne tourne que sur le serveur de prod).

Lancer / Run : make test ARGS="tests/pytest/test_mail_mise_a_jour.py"
"""

import io

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from Administration.management.commands.mail_mise_a_jour import construire_le_mail

FIN_DU_JOURNAL = "== Etat final des services\nMise a jour terminee : 67dd84bba3ef.\n"


def un_mail(resultat, raison=""):
    return construire_le_mail(
        resultat=resultat,
        serveur="prodbill",
        version="2.5.8",
        ancien_commit="d821522c",
        nouveau_commit="67dd84bb",
        duree_en_secondes=312,
        raison=raison,
        fin_du_journal=FIN_DU_JOURNAL,
        chemin_du_journal="logs/mise_a_jour_2026-12-16_02h05.journal",
    )


def test_le_mail_de_reussite_donne_les_commits_et_la_fin_du_journal():
    sujet, texte = un_mail("reussie")

    assert sujet == "[Lespass prod prodbill] Mise à jour 2.5.8 : réussie"
    assert "Commit : d821522c -> 67dd84bb." in texte
    assert "Durée : 312 s." in texte
    assert texte.rstrip().endswith("Mise a jour terminee : 67dd84bba3ef.")


def test_le_mail_d_echec_donne_la_raison_et_comment_relancer():
    sujet, texte = un_mail(
        "echouee", raison="tibillet/lespass:latest est la release 2.5.9"
    )

    assert sujet == "[Lespass prod prodbill] Mise à jour 2.5.8 : ÉCHOUÉE"
    assert "Raison : tibillet/lespass:latest est la release 2.5.9" in texte
    assert "Pour relancer : make update_nuit" in texte


def test_un_arret_impreve_sans_raison_renvoie_au_journal():
    _sujet, texte = un_mail("echouee")

    assert "Raison : arrêt imprévu (voir la fin du journal ci-dessous)." in texte


def test_le_mail_rien_a_faire_dit_ou_en_est_la_prod():
    sujet, texte = un_mail("rien_a_faire")

    assert sujet == "[Lespass prod prodbill] Mise à jour 2.5.8 : rien à faire"
    assert "la prod est déjà sur 67dd84bb" in texte


def test_la_commande_envoie_le_mail_a_admin_email(monkeypatch, mailoutbox):
    monkeypatch.setenv("ADMIN_EMAIL", "mainteneur@example.org")
    monkeypatch.setattr("sys.stdin", io.StringIO(FIN_DU_JOURNAL))

    call_command(
        "mail_mise_a_jour",
        "--resultat=reussie",
        "--version-lespass=2.5.8",
        "--serveur=prodbill",
        stdout=io.StringIO(),
    )

    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == ["mainteneur@example.org"]
    assert (
        mailoutbox[0].subject == "[Lespass prod prodbill] Mise à jour 2.5.8 : réussie"
    )
    assert "Mise a jour terminee" in mailoutbox[0].body


def test_sans_admin_email_la_commande_refuse(monkeypatch, mailoutbox):
    monkeypatch.setenv("ADMIN_EMAIL", "")
    monkeypatch.setattr("sys.stdin", io.StringIO(""))

    with pytest.raises(CommandError):
        call_command("mail_mise_a_jour", "--resultat=reussie", stdout=io.StringIO())
    assert mailoutbox == []


def test_sans_default_from_email_l_expediteur_est_email_host_user(
    monkeypatch, settings, mailoutbox
):
    settings.DEFAULT_FROM_EMAIL = None
    monkeypatch.setenv("EMAIL_HOST_USER", "robot@example.org")
    monkeypatch.setenv("ADMIN_EMAIL", "mainteneur@example.org")
    monkeypatch.setattr("sys.stdin", io.StringIO(""))

    call_command("mail_mise_a_jour", "--resultat=rien_a_faire", stdout=io.StringIO())

    assert mailoutbox[0].from_email == "robot@example.org"
