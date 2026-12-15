"""
Les notes de release et le message Discord fabriqués par scripts/notes_de_release.py.
/ The release notes and Discord message built by scripts/notes_de_release.py.

LOCALISATION : tests/pytest/test_notes_de_release.py

Code testé / Tested code : scripts/notes_de_release.py (fonctions pures : lecture d'un
CHANGELOG, notes GitHub, message Discord). L'appel à git et l'envoi à Discord ne sont pas
testés ici : `make check-release` les montre sans rien publier.

Lancer / Run : make test ARGS="tests/pytest/test_notes_de_release.py"
"""

import importlib.util
from pathlib import Path

CHEMIN_DU_SCRIPT = (
    Path(__file__).resolve().parents[2] / "scripts" / "notes_de_release.py"
)


def charger_le_script():
    # Le script n'est pas dans un paquet Python : on le charge par son chemin.
    # / The script is not in a Python package: load it from its path.
    specification = importlib.util.spec_from_file_location(
        "notes_de_release", CHEMIN_DU_SCRIPT
    )
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


notes_de_release = charger_le_script()

CHANGELOG_COMPLET = """# Groupes : filtre et action groupée / Groups: filter and bulk action

**Date :** 2026-12-15
**Migration :** Oui (0042)
**Documentation :** https://doc.tibillet.coop/docs/badges-et-valorisation (section 4)

## Resume / Summary
**Quoi / What :** dans l'admin, la liste des personnes a un filtre « Groupe »
et une action groupée.
/ The admin people list gets a filter and a bulk action.

**Pourquoi / Why :** écrire à un groupe.

![Filtre Par groupe](images/2026-12-15-groupes/01-filtre.jpg)
![Autre](images/2026-12-15-groupes/02-action.jpg)

### Documentation

La page est mise à jour : nouvelle sous-section
« Plusieurs personnes d'un coup ».
/ The page is updated.

---
"""

CHANGELOG_ANCIEN = """# Correction du panier / Cart fix

**Date :** 2026-10-01
**Migration :** Non

## Resume / Summary
**Quoi / What :** le total est juste. / The total is right.
"""


def un_changement(
    numero,
    url_image="",
    url_documentation="",
    a_une_migration=False,
    changement_de_la_doc="",
    quoi=None,
):
    if quoi is None:
        quoi = f"Résumé {numero}"
    return {
        "titre": f"Changement {numero} / Change {numero}",
        "quoi": quoi,
        "url_documentation": url_documentation,
        "changement_de_la_doc": changement_de_la_doc,
        "image_relative": "",
        "a_une_migration": a_une_migration,
        "url_changelog": f"https://github.com/TiBillet/Lespass/blob/abc/CHANGELOG/{numero}.md",
        "url_image": url_image,
    }


# ---------------------------------------------------------------------------
# Lecture d'un CHANGELOG / Reading a CHANGELOG
# ---------------------------------------------------------------------------


def test_lire_un_changelog_complet():
    changement = notes_de_release.lire_un_changelog(CHANGELOG_COMPLET)

    assert (
        changement["titre"]
        == "Groupes : filtre et action groupée / Groups: filter and bulk action"
    )
    # Le « Quoi » français sur deux lignes, sans la ligne anglaise qui suit.
    # / The two-line French "Quoi", without the English line after it.
    assert changement["quoi"] == (
        "dans l'admin, la liste des personnes a un filtre « Groupe » et une action groupée."
    )
    assert (
        changement["url_documentation"]
        == "https://doc.tibillet.coop/docs/badges-et-valorisation"
    )
    assert changement["image_relative"] == "images/2026-12-15-groupes/01-filtre.jpg"
    assert changement["a_une_migration"] is True
    # Le premier paragraphe français sous « ### Documentation », sans l'anglais.
    # / The first French paragraph under "### Documentation", without the English.
    assert changement["changement_de_la_doc"] == (
        "La page est mise à jour : nouvelle sous-section « Plusieurs personnes d'un coup »."
    )


def test_lire_un_ancien_changelog_sans_doc_ni_image():
    changement = notes_de_release.lire_un_changelog(CHANGELOG_ANCIEN)

    # L'anglais sur la même ligne, après « / », est retiré.
    # / Inline English after "/" is removed.
    assert changement["quoi"] == "le total est juste."
    assert changement["url_documentation"] == ""
    assert changement["image_relative"] == ""
    assert changement["a_une_migration"] is False
    assert changement["changement_de_la_doc"] == ""


def test_une_liste_a_puces_dans_quoi_garde_ses_retours_a_la_ligne():
    contenu = (
        "# Tireuse / Tap\n\n"
        "**Quoi / What :**\n"
        "- le code se repare au demarrage ;\n"
        "- un bandeau dit si le code est a jour.\n"
        "\n"
    )

    changement = notes_de_release.lire_un_changelog(contenu)

    assert changement["quoi"] == (
        "- le code se repare au demarrage ;\n- un bandeau dit si le code est a jour."
    )


# ---------------------------------------------------------------------------
# Notes GitHub / GitHub notes
# ---------------------------------------------------------------------------


def test_les_notes_github_montrent_migrations_doc_et_capture():
    changement_illustre = un_changement(
        1,
        url_image="https://raw.githubusercontent.com/x/1.jpg",
        url_documentation="https://doc.tibillet.coop/docs/page",
        a_une_migration=True,
        changement_de_la_doc="Nouvelle section.",
    )
    changement_simple = un_changement(2)
    texte_de_fin = {"aucun_changement": "Aucun.", "pied_de_page": "Image : test"}

    notes = notes_de_release.construire_les_notes_github(
        [changement_illustre, changement_simple], texte_de_fin
    )

    section_des_migrations = notes.split("## Changements")[0]
    assert "## ⚠ Migrations" in section_des_migrations
    assert "Changement 1" in section_des_migrations
    assert "Changement 2" not in section_des_migrations
    assert "· [Documentation](https://doc.tibillet.coop/docs/page)" in notes
    assert "\n  📖 Doc : Nouvelle section." in notes
    # Indentée de deux espaces : l'image reste dans l'élément de la liste.
    # / Indented by two spaces: the image stays inside the list item.
    assert (
        "\n  ![Changement 1 / Change 1](https://raw.githubusercontent.com/x/1.jpg)"
        in notes
    )
    assert notes.rstrip().endswith("Image : test")


# ---------------------------------------------------------------------------
# Message Discord / Discord message
# ---------------------------------------------------------------------------


def test_le_message_discord_a_un_cadre_par_changement_avec_sa_capture():
    changement_illustre = un_changement(
        1,
        url_image="https://raw.githubusercontent.com/x/1.jpg",
        url_documentation="https://doc.tibillet.coop/docs/page",
    )
    changement_simple = un_changement(2)

    message = notes_de_release.construire_le_message_discord(
        "2.5.7",
        "https://github.com/TiBillet/Lespass/releases/tag/v2.5.7",
        [changement_simple, changement_illustre],
    )

    assert message["content"].startswith(
        "**Lespass 2.5.7 est en ligne** : 2 changement(s)."
    )
    assert (
        "<https://github.com/TiBillet/Lespass/releases/tag/v2.5.7>"
        in message["content"]
    )
    assert message["allowed_mentions"] == {"parse": []}

    premier_cadre, second_cadre = message["embeds"]
    # Le changement illustré passe en premier, titre en français, lien vers la doc.
    # / The illustrated change comes first, French title, link to the doc.
    assert premier_cadre["title"] == "Changement 1"
    assert premier_cadre["url"] == "https://doc.tibillet.coop/docs/page"
    assert premier_cadre["image"] == {
        "url": "https://raw.githubusercontent.com/x/1.jpg"
    }
    assert (
        "[Fiche du changement](https://github.com/TiBillet/Lespass/blob/abc/CHANGELOG/1.md)"
        in premier_cadre["description"]
    )
    # Sans doc, le titre mène au CHANGELOG ; sans capture, pas d'image.
    # / Without a doc, the title links to the CHANGELOG; without a screenshot, no image.
    assert (
        second_cadre["url"]
        == "https://github.com/TiBillet/Lespass/blob/abc/CHANGELOG/2.md"
    )
    assert "image" not in second_cadre


def test_le_message_discord_signale_les_migrations():
    message = notes_de_release.construire_le_message_discord(
        "2.5.7", "https://example.org/release", [un_changement(1, a_une_migration=True)]
    )

    assert "⚠ 1 changement(s) avec migration de la base." in message["content"]
    assert message["embeds"][0]["color"] == notes_de_release.COULEUR_D_UNE_MIGRATION


def test_au_dela_de_dix_changements_les_autres_sont_listes_dans_le_texte():
    changements = []
    for numero in range(1, 14):
        changements.append(un_changement(numero))

    message = notes_de_release.construire_le_message_discord(
        "2.5.7", "https://example.org/r", changements
    )

    assert len(message["embeds"]) == 10
    for numero in range(11, 14):
        assert (
            f"- [Changement {numero}](<https://github.com/TiBillet/Lespass/blob/abc/CHANGELOG/{numero}.md>)"
            in message["content"]
        )


def test_le_texte_discord_reste_sous_la_limite_de_discord():
    changements = []
    for numero in range(1, 200):
        changements.append(un_changement(numero))

    message = notes_de_release.construire_le_message_discord(
        "2.5.7", "https://example.org/r", changements
    )

    assert len(message["content"]) <= notes_de_release.LONGUEUR_MAXIMUM_DU_TEXTE_DISCORD
    assert "autre(s), dans les notes complètes." in message["content"]


def test_le_cadre_discord_dit_ce_qui_a_change_dans_la_doc():
    changement = un_changement(
        1,
        url_documentation="https://doc.tibillet.coop/docs/page",
        changement_de_la_doc="Nouvelle section « Plusieurs personnes ».",
    )

    message = notes_de_release.construire_le_message_discord(
        "2.5.7", "https://example.org/r", [changement]
    )

    assert (
        "📖 Nouvelle section « Plusieurs personnes »."
        in message["embeds"][0]["description"]
    )


def test_dix_cadres_tres_longs_restent_sous_les_6000_caracteres_de_discord():
    changements = []
    for numero in range(1, 11):
        changements.append(
            un_changement(
                numero,
                url_documentation="https://doc.tibillet.coop/docs/page",
                a_une_migration=True,
                changement_de_la_doc="d" * 1000,
                quoi="q" * 1000,
            )
        )

    message = notes_de_release.construire_le_message_discord(
        "2.5.7", "https://example.org/r", changements
    )

    longueur_totale_des_cadres = 0
    for cadre in message["embeds"]:
        longueur_totale_des_cadres += len(cadre["title"]) + len(cadre["description"])
        # Les lignes fixes ne sont jamais coupées : le lien reste un vrai lien.
        # / Fixed lines are never cut: the link stays a real link.
        assert cadre["description"].endswith(")")
    assert longueur_totale_des_cadres <= 6000


def test_l_apercu_sans_couleurs_garde_le_texte_et_les_liens_lisibles():
    couleurs_eteintes = notes_de_release.Couleurs(actives=False)

    texte = notes_de_release.markdown_discord_vers_terminal(
        "**Lespass 2.5.7** : [Fiche](<https://exemple.org/f>) et <https://exemple.org/r>",
        couleurs_eteintes,
    )

    assert (
        texte
        == "Lespass 2.5.7 : Fiche (https://exemple.org/f) et https://exemple.org/r"
    )


def test_une_coupure_au_milieu_d_un_gras_ne_laisse_pas_d_asterisques():
    texte = "Le mode édition : **toucher une tuile** ouvre le panneau."

    texte_coupe = notes_de_release.couper(texte, 30)

    assert "**" not in texte_coupe
    assert texte_coupe == "Le mode édition : toucher u…"


def test_un_titre_francais_qui_contient_lui_meme_une_barre_reste_entier():
    titre = (
        "Recharge au check carte : boutons « +1 / +5 / +10 » qui s'additionnent"
        ' / Check card top-up: adding "+1 / +5 / +10" buttons'
    )

    assert notes_de_release.titre_en_francais(titre) == (
        "Recharge au check carte : boutons « +1 / +5 / +10 » qui s'additionnent"
    )
    assert (
        notes_de_release.titre_en_francais("Titre simple / Simple title")
        == "Titre simple"
    )
    assert notes_de_release.titre_en_francais("Sans anglais") == "Sans anglais"
