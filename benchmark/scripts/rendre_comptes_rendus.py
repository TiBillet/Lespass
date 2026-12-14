#!/usr/bin/env python3
"""
Transforme les résultats JSON du banc de charge en comptes rendus HTML.
/ Turns the load bench JSON results into HTML reports.

LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

USAGE :
    python3 benchmark/scripts/rendre_comptes_rendus.py
    python3 benchmark/scripts/rendre_comptes_rendus.py --resultats <dossier> --sortie <dossier>

Le script lit tous les fichiers `benchmark/resultats/*.json`.
Il écrit un fichier `benchmark/comptes-rendus/<identifiant>.html` par relance,
puis `benchmark/comptes-rendus/index.html`.
/ Reads every result JSON, writes one HTML per run, then index.html.

Le JSON reste la source : le HTML peut toujours être refait.
Bibliothèque standard uniquement. Aucun JavaScript. Les graphiques sont des SVG
écrits à la main par ce script.
/ Standard library only. No JavaScript. Charts are hand-written SVG.

Format du JSON : voir `benchmark/scripts/exemple_resultat.json` et la spec
`TECH_DOC/SESSIONS/CHARGE/SPEC.md` (§12.2 à §12.4).
"""

import argparse
import html
import json
import math
import re
import sys
from pathlib import Path

# Dossier du dépôt "benchmark/" : deux niveaux au-dessus de ce fichier.
# / The "benchmark/" folder : two levels above this file.
DOSSIER_BENCHMARK = Path(__file__).resolve().parent.parent
DOSSIER_RESULTATS_PAR_DEFAUT = DOSSIER_BENCHMARK / "resultats"
DOSSIER_SORTIE_PAR_DEFAUT = DOSSIER_BENCHMARK / "comptes-rendus"

# Les graphiques d'un compte rendu : (titre, unité, [(clé de la série, légende)]).
# / The charts of a report : (title, unit, [(series key, legend)]).
GRAPHIQUES_D_UNE_RELANCE = [
    ("Requêtes par seconde", "req/s", [("requetes_par_s", "Requêtes par seconde")]),
    ("Temps de réponse, 95e centile", "ms", [("p95_ms", "p95")]),
    ("CPU de la pile", "%", [("cpu_pile_pct", "CPU de la pile")]),
    (
        "RAM Django et Postgres",
        "Mo",
        [("ram_django_mo", "RAM Django"), ("ram_postgres_mo", "RAM Postgres")],
    ),
    (
        "Connexions Postgres",
        "connexions",
        [("connexions_postgres", "Connexions Postgres")],
    ),
    ("File d'attente Celery", "tâches", [("file_celery", "File Celery")]),
    ("Verrous en attente", "verrous", [("verrous_en_attente", "Verrous en attente")]),
]

# Le CSS du fichier. Thème clair par défaut, thème sombre via prefers-color-scheme.
# / The file CSS. Light theme by default, dark theme via prefers-color-scheme.
FEUILLE_DE_STYLE = """
:root {
  --fond: #ffffff; --fond-carte: #f4f5f7; --texte: #1a1a1a; --texte-doux: #4a4f57;
  --bordure: #c9ccd2; --bon: #0b6b2e; --mauvais: #b00020; --attention: #7a4b00;
  --fond-bon: #e3f4e8; --fond-mauvais: #fbe4e7; --fond-attention: #fff1d6;
  --serie-0: #1f5fbf; --serie-1: #c2410c; --serie-2: #0f766e;
  --serie-3: #7c3aed; --serie-4: #8a5a00; --serie-5: #be185d;
}
@media (prefers-color-scheme: dark) {
  :root {
    --fond: #121418; --fond-carte: #1b1f26; --texte: #ececec; --texte-doux: #b4bac4;
    --bordure: #3a404b; --bon: #6fdc8c; --mauvais: #ff8a80; --attention: #ffc764;
    --fond-bon: #14301d; --fond-mauvais: #3b161b; --fond-attention: #3a2c10;
    --serie-0: #6ea8ff; --serie-1: #fb923c; --serie-2: #2dd4bf;
    --serie-3: #c4a1ff; --serie-4: #fbbf24; --serie-5: #f472b6;
  }
}
* { box-sizing: border-box; }
body { margin: 0; padding: 1rem 1.25rem 3rem; background: var(--fond); color: var(--texte);
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; line-height: 1.5; }
main { max-width: 1100px; margin: 0 auto; }
h1 { font-size: 1.6rem; margin: 0.5rem 0; }
h2 { font-size: 1.25rem; margin: 2rem 0 0.75rem; border-bottom: 2px solid var(--bordure);
  padding-bottom: 0.25rem; }
h3 { font-size: 1.05rem; margin: 1.25rem 0 0.5rem; }
a { color: var(--serie-0); }
code { font-size: 0.85rem; word-break: break-all; }
table { border-collapse: collapse; width: 100%; margin: 0.5rem 0 1rem; font-size: 0.92rem; }
th, td { border: 1px solid var(--bordure); padding: 0.35rem 0.6rem; text-align: left;
  vertical-align: top; }
thead th { background: var(--fond-carte); }
tbody th { background: var(--fond-carte); font-weight: 600; white-space: nowrap; }
td.nombre { text-align: right; font-variant-numeric: tabular-nums; }
.tableau-defilant { overflow-x: auto; }
.verdict { padding: 0.9rem 1.1rem; border-radius: 8px; border: 3px solid var(--bordure);
  font-size: 1.25rem; font-weight: 700; margin: 1rem 0; }
.verdict small { display: block; font-size: 0.95rem; font-weight: 400; margin-top: 0.3rem; }
.verdict.bon { background: var(--fond-bon); border-color: var(--bon); color: var(--bon); }
.verdict.mauvais { background: var(--fond-mauvais); border-color: var(--mauvais);
  color: var(--mauvais); }
.verdict.inconnu { background: var(--fond-attention); border-color: var(--attention);
  color: var(--attention); }
.bon { color: var(--bon); font-weight: 600; }
.mauvais { color: var(--mauvais); font-weight: 600; }
.neutre { color: var(--texte-doux); }
.attention { color: var(--attention); font-weight: 600; }
.grille-graphiques { display: grid; grid-template-columns: repeat(auto-fill, minmax(460px, 1fr));
  gap: 1rem; }
figure { margin: 0; padding: 0.5rem; background: var(--fond-carte);
  border: 1px solid var(--bordure); border-radius: 8px; }
figcaption { font-size: 0.85rem; color: var(--texte-doux); padding: 0.25rem 0.25rem 0; }
svg.graphique { width: 100%; height: auto; display: block; }
svg.graphique text { fill: var(--texte); font-size: 11px; font-family: inherit; }
svg.graphique .grille { stroke: var(--bordure); stroke-width: 1; }
svg.graphique .axe { stroke: var(--texte-doux); stroke-width: 1.5; }
svg.graphique .courbe { fill: none; stroke-width: 2.2; }
svg.graphique .point { stroke: none; }
svg.graphique .serie-0 { stroke: var(--serie-0); fill: var(--serie-0); }
svg.graphique .serie-1 { stroke: var(--serie-1); fill: var(--serie-1); }
svg.graphique .serie-2 { stroke: var(--serie-2); fill: var(--serie-2); }
svg.graphique .serie-3 { stroke: var(--serie-3); fill: var(--serie-3); }
svg.graphique .serie-4 { stroke: var(--serie-4); fill: var(--serie-4); }
svg.graphique .serie-5 { stroke: var(--serie-5); fill: var(--serie-5); }
svg.graphique .courbe.serie-1 { stroke-dasharray: 7 4; }
svg.graphique .courbe.serie-2 { stroke-dasharray: 2 3; }
svg.graphique .courbe.serie-3 { stroke-dasharray: 10 3 2 3; }
svg.graphique .legende-texte { fill: var(--texte); }
.vide { color: var(--texte-doux); font-style: italic; }
ul.remarques li { margin-bottom: 0.3rem; }
footer { margin-top: 3rem; font-size: 0.8rem; color: var(--texte-doux); }
"""


# ---------------------------------------------------------------------------
# Petites fonctions de texte / Small text helpers
# ---------------------------------------------------------------------------


def echapper(valeur):
    """
    Échappe un texte pour l'écrire dans du HTML.
    / Escapes a text so it can be written in HTML.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

    Tout texte venant du JSON passe par cette fonction avant d'entrer dans le HTML.
    """
    return html.escape(str(valeur), quote=True)


def nombre_ou_rien(valeur):
    """
    Renvoie un float si la valeur est un vrai nombre, sinon None.
    / Returns a float if the value is a real number, otherwise None.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

    Les booléens, les textes et les nombres infinis ou NaN donnent None.
    """
    if isinstance(valeur, bool):
        return None
    if not isinstance(valeur, (int, float)):
        return None
    if math.isnan(valeur) or math.isinf(valeur):
        return None
    return float(valeur)


def formater_nombre(valeur, decimales_si_non_entier=1):
    """
    Écrit un nombre à la française : virgule décimale, "—" si absent.
    / Writes a number French style : decimal comma, "—" if missing.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py
    """
    nombre = nombre_ou_rien(valeur)
    if nombre is None:
        return "—"
    if nombre == int(nombre):
        return str(int(nombre))
    texte = f"{nombre:.{decimales_si_non_entier}f}"
    return texte.replace(".", ",")


def formater_valeur_quelconque(valeur):
    """
    Écrit n'importe quelle valeur JSON en texte lisible (pour les tableaux).
    / Writes any JSON value as readable text (for tables).

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

    Les dictionnaires deviennent "clé = valeur, clé = valeur".
    Les listes deviennent "a, b, c". Les booléens deviennent Oui / Non.
    """
    if valeur is None:
        return "—"
    if isinstance(valeur, bool):
        return "Oui" if valeur else "Non"
    if isinstance(valeur, (int, float)):
        return formater_nombre(valeur)
    if isinstance(valeur, dict):
        morceaux = []
        for cle, sous_valeur in valeur.items():
            morceaux.append(f"{cle} = {formater_valeur_quelconque(sous_valeur)}")
        return ", ".join(morceaux) if morceaux else "—"
    if isinstance(valeur, list):
        morceaux = []
        for element in valeur:
            morceaux.append(formater_valeur_quelconque(element))
        return ", ".join(morceaux) if morceaux else "—"
    return str(valeur)


def nom_de_fichier_sur(identifiant):
    """
    Garde seulement les caractères sûrs pour un nom de fichier.
    / Keeps only characters that are safe in a file name.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py
    """
    return re.sub(r"[^A-Za-z0-9._-]", "_", str(identifiant))


def valeur_dict(donnees, cle):
    """
    Renvoie donnees[cle] si c'est un dict, sinon un dict vide.
    / Returns donnees[cle] if it is a dict, otherwise an empty dict.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py
    """
    valeur = donnees.get(cle)
    if isinstance(valeur, dict):
        return valeur
    return {}


def valeur_liste(donnees, cle):
    """
    Renvoie donnees[cle] si c'est une liste, sinon une liste vide.
    / Returns donnees[cle] if it is a list, otherwise an empty list.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py
    """
    valeur = donnees.get(cle)
    if isinstance(valeur, list):
        return valeur
    return []


# ---------------------------------------------------------------------------
# Graphiques SVG / SVG charts
# ---------------------------------------------------------------------------


def graduations_propres(valeur_maximale, nombre_cible=5):
    """
    Calcule des graduations rondes de 0 jusqu'au maximum.
    / Computes round tick marks from 0 up to the maximum.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

    Renvoie la liste des graduations. La dernière est >= valeur_maximale.
    """
    if valeur_maximale <= 0:
        return [0.0, 1.0]
    pas_brut = valeur_maximale / nombre_cible
    puissance = 10 ** math.floor(math.log10(pas_brut))
    pas_choisi = puissance
    for multiple in (1, 2, 2.5, 5, 10):
        pas_choisi = multiple * puissance
        if pas_choisi >= pas_brut:
            break
    graduations = []
    valeur = 0.0
    while valeur < valeur_maximale + pas_choisi * 0.999:
        graduations.append(round(valeur, 10))
        valeur += pas_choisi
        if len(graduations) > 50:
            break
    return graduations


def statistiques_d_une_serie(valeurs):
    """
    Calcule minimum, maximum et moyenne en sautant les valeurs absentes.
    / Computes min, max and average, skipping missing values.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

    Renvoie None s'il n'y a aucune valeur.
    """
    valeurs_presentes = []
    for valeur in valeurs:
        nombre = nombre_ou_rien(valeur)
        if nombre is not None:
            valeurs_presentes.append(nombre)
    if not valeurs_presentes:
        return None
    moyenne = sum(valeurs_presentes) / len(valeurs_presentes)
    return {
        "minimum": min(valeurs_presentes),
        "maximum": max(valeurs_presentes),
        "moyenne": moyenne,
    }


def dessiner_graphique_svg(
    identifiant_svg,
    titre,
    description,
    unite,
    positions_x,
    graduations_x,
    legende_axe_x,
    series,
):
    """
    Dessine un graphique en lignes en SVG, sans aucune bibliothèque.
    / Draws a line chart in SVG, without any library.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

    Utilisé par le compte rendu d'une relance (temps en secondes) et par l'index
    (relances classées dans le temps).

    :param identifiant_svg: texte unique, sert aux id de <title> et <desc>
    :param titre: texte du <title> (lu par les lecteurs d'écran)
    :param description: texte du <desc>
    :param unite: unité de l'axe Y, écrite en haut de l'axe
    :param positions_x: une position numérique par point (même taille que les séries)
    :param graduations_x: liste de (position, étiquette) pour l'axe X
    :param legende_axe_x: texte sous l'axe X
    :param series: liste de dict {"nom": str, "valeurs": [nombre ou None]}
    :return: texte SVG. Les valeurs None coupent la ligne (le point est sauté).
    """
    largeur, hauteur = 640, 290
    marge_gauche, marge_droite, marge_haut, marge_bas = 58, 16, 24, 62
    largeur_dessin = largeur - marge_gauche - marge_droite
    hauteur_dessin = hauteur - marge_haut - marge_bas

    # Le maximum de l'axe Y vient de toutes les séries.
    # / The Y axis maximum comes from every series.
    maximum_y = 0.0
    for serie in series:
        for valeur in serie["valeurs"]:
            nombre = nombre_ou_rien(valeur)
            if nombre is not None and nombre > maximum_y:
                maximum_y = nombre
    graduations_y = graduations_propres(maximum_y)
    sommet_y = graduations_y[-1]

    position_x_minimale = min(positions_x) if positions_x else 0
    position_x_maximale = max(positions_x) if positions_x else 1
    etendue_x = position_x_maximale - position_x_minimale
    if etendue_x == 0:
        etendue_x = 1

    def coordonnee_x(position):
        # Un seul point : on le centre / One single point : we center it
        if position_x_maximale == position_x_minimale:
            return marge_gauche + largeur_dessin / 2
        part = (position - position_x_minimale) / etendue_x
        return marge_gauche + part * largeur_dessin

    def coordonnee_y(valeur):
        part = valeur / sommet_y
        return marge_haut + hauteur_dessin - part * hauteur_dessin

    morceaux = []
    id_titre = f"{identifiant_svg}-titre"
    id_description = f"{identifiant_svg}-desc"
    morceaux.append(
        f'<svg class="graphique" viewBox="0 0 {largeur} {hauteur}" role="img" '
        f'aria-labelledby="{echapper(id_titre)} {echapper(id_description)}" '
        f'xmlns="http://www.w3.org/2000/svg">'
    )
    morceaux.append(f'<title id="{echapper(id_titre)}">{echapper(titre)}</title>')
    morceaux.append(
        f'<desc id="{echapper(id_description)}">{echapper(description)}</desc>'
    )

    # Grille horizontale et graduations de l'axe Y.
    # / Horizontal grid and Y axis ticks.
    for graduation in graduations_y:
        y = coordonnee_y(graduation)
        morceaux.append(
            f'<line class="grille" x1="{marge_gauche}" y1="{y:.1f}" '
            f'x2="{largeur - marge_droite}" y2="{y:.1f}"/>'
        )
        morceaux.append(
            f'<text x="{marge_gauche - 6}" y="{y + 4:.1f}" text-anchor="end">'
            f"{echapper(formater_nombre(graduation))}</text>"
        )
    morceaux.append(
        f'<text x="{marge_gauche - 6}" y="{marge_haut - 10}" text-anchor="end">'
        f"{echapper(unite)}</text>"
    )

    # Graduations de l'axe X (étiquettes inclinées si elles sont textuelles).
    # / X axis ticks (slanted labels when textual).
    for position, etiquette in graduations_x:
        x = coordonnee_x(position)
        y_base = marge_haut + hauteur_dessin
        morceaux.append(
            f'<line class="axe" x1="{x:.1f}" y1="{y_base}" x2="{x:.1f}" '
            f'y2="{y_base + 5}"/>'
        )
        morceaux.append(
            f'<text x="{x:.1f}" y="{y_base + 18}" text-anchor="end" '
            f'transform="rotate(-35 {x:.1f} {y_base + 18})">'
            f"{echapper(etiquette)}</text>"
        )

    # Les deux axes.
    # / The two axes.
    y_base = marge_haut + hauteur_dessin
    morceaux.append(
        f'<line class="axe" x1="{marge_gauche}" y1="{marge_haut}" '
        f'x2="{marge_gauche}" y2="{y_base}"/>'
    )
    morceaux.append(
        f'<line class="axe" x1="{marge_gauche}" y1="{y_base}" '
        f'x2="{largeur - marge_droite}" y2="{y_base}"/>'
    )
    morceaux.append(
        f'<text x="{marge_gauche + largeur_dessin / 2:.1f}" y="{hauteur - 18}" '
        f'text-anchor="middle">{echapper(legende_axe_x)}</text>'
    )

    # Les courbes : une polyligne par suite de points consécutifs présents.
    # / The curves : one polyline per run of consecutive present points.
    numero_de_serie = 0
    for serie in series:
        classe_serie = f"serie-{numero_de_serie % 6}"
        suite_de_points = []
        toutes_les_suites = []
        for indice, valeur in enumerate(serie["valeurs"]):
            nombre = nombre_ou_rien(valeur)
            if nombre is None or indice >= len(positions_x):
                if suite_de_points:
                    toutes_les_suites.append(suite_de_points)
                suite_de_points = []
                continue
            suite_de_points.append(
                (coordonnee_x(positions_x[indice]), coordonnee_y(nombre))
            )
        if suite_de_points:
            toutes_les_suites.append(suite_de_points)
        for suite in toutes_les_suites:
            if len(suite) > 1:
                points_texte = " ".join(f"{x:.1f},{y:.1f}" for x, y in suite)
                morceaux.append(
                    f'<polyline class="courbe {classe_serie}" points="{points_texte}"/>'
                )
            # Un point isolé ou peu de points : on dessine des ronds.
            # / Isolated points or few points : we draw dots.
            if len(suite) <= 40:
                for x, y in suite:
                    morceaux.append(
                        f'<circle class="point {classe_serie}" cx="{x:.1f}" '
                        f'cy="{y:.1f}" r="3"/>'
                    )
        numero_de_serie += 1

    # Légende sous le graphique, une entrée par série.
    # / Legend under the chart, one entry per series.
    numero_de_serie = 0
    x_legende = marge_gauche
    for serie in series:
        classe_serie = f"serie-{numero_de_serie % 6}"
        y_legende = hauteur - 4
        morceaux.append(
            f'<line class="courbe {classe_serie}" x1="{x_legende}" y1="{y_legende - 4}" '
            f'x2="{x_legende + 22}" y2="{y_legende - 4}"/>'
        )
        morceaux.append(
            f'<text class="legende-texte" x="{x_legende + 27}" y="{y_legende}">'
            f"{echapper(serie['nom'])}</text>"
        )
        x_legende += 40 + 6.2 * len(str(serie["nom"]))
        numero_de_serie += 1

    morceaux.append("</svg>")
    return "".join(morceaux)


def texte_equivalent_d_un_graphique(unite, series):
    """
    Écrit le texte équivalent d'un graphique : minimum, maximum, moyenne.
    / Writes the text equivalent of a chart : min, max, average.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

    Ce texte est visible et sert aussi aux lecteurs d'écran.
    """
    phrases = []
    for serie in series:
        statistiques = statistiques_d_une_serie(serie["valeurs"])
        if statistiques is None:
            phrases.append(f"{serie['nom']} : aucune donnée.")
            continue
        phrases.append(
            f"{serie['nom']} : minimum {formater_nombre(statistiques['minimum'])} "
            f"{unite}, maximum {formater_nombre(statistiques['maximum'])} {unite}, "
            f"moyenne {formater_nombre(statistiques['moyenne'])} {unite}."
        )
    return " ".join(phrases)


def construire_figure(
    numero, titre, unite, positions_x, graduations_x, legende_x, series
):
    """
    Construit un bloc <figure> : le graphique SVG et son texte équivalent.
    / Builds a <figure> block : the SVG chart and its text equivalent.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

    Si aucune série n'a de donnée, on écrit une phrase au lieu du graphique.
    """
    texte_equivalent = texte_equivalent_d_un_graphique(unite, series)
    aucune_donnee = True
    for serie in series:
        if statistiques_d_une_serie(serie["valeurs"]) is not None:
            aucune_donnee = False
    identifiant_testid = "graphique-" + nom_de_fichier_sur(titre.lower())
    if aucune_donnee:
        return (
            f'<figure data-testid="{echapper(identifiant_testid)}">'
            f'<p class="vide">{echapper(titre)} : aucune donnée pour cette relance.</p>'
            f"</figure>"
        )
    svg = dessiner_graphique_svg(
        identifiant_svg=f"graphique-{numero}",
        titre=titre,
        description=texte_equivalent,
        unite=unite,
        positions_x=positions_x,
        graduations_x=graduations_x,
        legende_axe_x=legende_x,
        series=series,
    )
    return (
        f'<figure data-testid="{echapper(identifiant_testid)}">{svg}'
        f"<figcaption>{echapper(titre)}. {echapper(texte_equivalent)}</figcaption>"
        f"</figure>"
    )


# ---------------------------------------------------------------------------
# Morceaux de page / Page parts
# ---------------------------------------------------------------------------


def page_html(titre, corps, sous_titre_description=""):
    """
    Entoure un corps de page avec l'en-tête HTML, le CSS et le pied de page.
    / Wraps a page body with the HTML head, the CSS and the footer.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py
    """
    return (
        "<!DOCTYPE html>\n"
        '<html lang="fr">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<meta name="color-scheme" content="light dark">\n'
        f"<title>{echapper(titre)}</title>\n"
        f'<meta name="description" content="{echapper(sous_titre_description)}">\n'
        f"<style>{FEUILLE_DE_STYLE}</style>\n</head>\n<body>\n<main>\n"
        f"{corps}\n"
        "<footer>Fichier fabriqué par benchmark/scripts/rendre_comptes_rendus.py "
        "à partir du JSON de la relance. / Generated from the run JSON.</footer>\n"
        "</main>\n</body>\n</html>\n"
    )


def tableau_cle_valeur(titre_tableau, dictionnaire, identifiant_testid):
    """
    Écrit un tableau à deux colonnes (clé, valeur) à partir d'un dictionnaire.
    / Writes a two-column table (key, value) from a dictionary.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py
    """
    if not dictionnaire:
        return (
            f'<div data-testid="{echapper(identifiant_testid)}">'
            f"<h3>{echapper(titre_tableau)}</h3>"
            f'<p class="vide">Aucune information.</p></div>'
        )
    lignes = []
    for cle, valeur in dictionnaire.items():
        lignes.append(
            f'<tr><th scope="row">{echapper(cle)}</th>'
            f"<td>{echapper(formater_valeur_quelconque(valeur))}</td></tr>"
        )
    return (
        f'<div data-testid="{echapper(identifiant_testid)}">'
        f"<h3>{echapper(titre_tableau)}</h3>"
        '<div class="tableau-defilant"><table>'
        '<thead><tr><th scope="col">Champ</th><th scope="col">Valeur</th></tr></thead>'
        f"<tbody>{''.join(lignes)}</tbody></table></div></div>"
    )


def calculer_verdict(resultat):
    """
    Calcule le verdict d'une relance : tient / ne tient pas / inconnu.
    / Computes the verdict of a run : holds / does not hold / unknown.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

    Priorité : le champ `verdict.tient` du JSON. Sinon : tous les scénarios tiennent.
    Renvoie (état, résumé) où état vaut "tient", "ne_tient_pas" ou "inconnu".
    """
    verdict = valeur_dict(resultat, "verdict")
    resume = verdict.get("resume", "")
    if isinstance(verdict.get("tient"), bool):
        etat = "tient" if verdict["tient"] else "ne_tient_pas"
        return etat, resume
    scenarios = valeur_liste(resultat, "scenarios")
    tous_les_scenarios_tiennent = True
    un_scenario_a_un_verdict = False
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            continue
        if isinstance(scenario.get("tient"), bool):
            un_scenario_a_un_verdict = True
            if not scenario["tient"]:
                tous_les_scenarios_tiennent = False
    if not un_scenario_a_un_verdict:
        return "inconnu", resume
    if tous_les_scenarios_tiennent:
        return "tient", resume
    return "ne_tient_pas", resume


def phrase_de_degradation(resultat):
    """
    Dit s'il y a eu dégradation par rapport à la relance précédente.
    / Says whether there was a degradation versus the previous run.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

    Renvoie (état, phrase). État : "degradation", "stable" ou "aucune_comparaison".
    """
    comparaison = valeur_dict(resultat, "comparaison")
    if not comparaison:
        return (
            "aucune_comparaison",
            "Aucune relance précédente comparable : pas de comparaison.",
        )
    precedent = comparaison.get("precedent", "relance précédente")
    scenarios_degrades = []
    for ecart in valeur_liste(comparaison, "ecarts"):
        if isinstance(ecart, dict) and ecart.get("degradation") is True:
            nom = str(ecart.get("scenario", "?"))
            if nom not in scenarios_degrades:
                scenarios_degrades.append(nom)
    if scenarios_degrades:
        return (
            "degradation",
            f"Dégradation par rapport à {precedent} : {', '.join(scenarios_degrades)}.",
        )
    return "stable", f"Pas de dégradation par rapport à {precedent}."


def texte_d_un_ecart(ecart):
    """
    Écrit un écart en mots, sans dépendre de la couleur.
    / Writes a delta in words, without relying on color.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

    Exemple : "+12 % plus lent (dégradation)". Pour un indicateur en millisecondes,
    plus grand = plus lent. Sinon on écrit "en hausse" ou "en baisse".
    Renvoie (texte, classe_css).
    """
    pourcentage = nombre_ou_rien(ecart.get("ecart_pct"))
    est_une_degradation = ecart.get("degradation") is True
    if pourcentage is None:
        return "écart inconnu", "neutre"
    signe = "+" if pourcentage > 0 else ""
    indicateur = str(ecart.get("indicateur", ""))
    if indicateur.endswith("_ms"):
        mot_hausse, mot_baisse = "plus lent", "plus rapide"
    else:
        mot_hausse, mot_baisse = "en hausse", "en baisse"
    if pourcentage > 0:
        mot = mot_hausse
    elif pourcentage < 0:
        mot = mot_baisse
    else:
        mot = "inchangé"
    nombre_texte = formater_nombre(pourcentage)
    if est_une_degradation:
        return f"{signe}{nombre_texte} % {mot} (dégradation)", "mauvais"
    if pourcentage == 0:
        return "0 % inchangé (stable)", "neutre"
    return f"{signe}{nombre_texte} % {mot} (pas de dégradation)", "bon"


def section_des_scenarios(resultat):
    """
    Écrit un tableau par scénario, avec les écarts à la relance précédente.
    / Writes one table per scenario, with the deltas versus the previous run.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py
    """
    scenarios = valeur_liste(resultat, "scenarios")
    comparaison = valeur_dict(resultat, "comparaison")
    ecarts_de_la_comparaison = valeur_liste(comparaison, "ecarts")
    if not scenarios:
        return (
            '<section data-testid="section-scenarios"><h2>Scénarios</h2>'
            '<p class="vide">Aucun scénario dans ce résultat.</p></section>'
        )
    morceaux = ['<section data-testid="section-scenarios"><h2>Scénarios</h2>']
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            continue
        nom = str(scenario.get("nom", "Scénario sans nom"))
        geste = scenario.get("geste", "")
        titre = nom if not geste else f"{nom} — {geste}"
        tient = scenario.get("tient")
        if tient is True:
            cellule_tient = '<span class="bon">Oui, tient</span>'
        elif tient is False:
            cellule_tient = '<span class="mauvais">Non, ne tient pas</span>'
        else:
            cellule_tient = '<span class="neutre">Inconnu</span>'
        entetes = [
            "Débit visé (par s)",
            "Débit atteint (par s)",
            "Requêtes",
            "Erreurs",
            "Médiane (ms)",
            "p95 (ms)",
            "p99 (ms)",
            "Max (ms)",
            "Seuil p95 (ms)",
            "Tient ?",
        ]
        cles = [
            "debit_vise_par_s",
            "debit_atteint_par_s",
            "requetes",
            "erreurs",
            "p50_ms",
            "p95_ms",
            "p99_ms",
            "max_ms",
            "seuil_p95_ms",
        ]
        cellules_entete = "".join(
            f'<th scope="col">{echapper(e)}</th>' for e in entetes
        )
        cellules_valeurs = ""
        for cle in cles:
            cellules_valeurs += f'<td class="nombre">{echapper(formater_nombre(scenario.get(cle)))}</td>'
        cellules_valeurs += f"<td>{cellule_tient}</td>"
        identifiant_testid = "scenario-" + nom_de_fichier_sur(nom.lower())
        morceaux.append(
            f'<div data-testid="{echapper(identifiant_testid)}">'
            f"<h3>{echapper(titre)}</h3>"
            '<div class="tableau-defilant"><table>'
            f"<caption class='vide'>Mesures du scénario {echapper(nom)}</caption>"
            f"<thead><tr>{cellules_entete}</tr></thead>"
            f"<tbody><tr>{cellules_valeurs}</tr></tbody></table></div>"
        )
        # Les écarts de CE scénario (couleur ET texte).
        # / The deltas of THIS scenario (color AND text).
        lignes_ecarts = []
        for ecart in ecarts_de_la_comparaison:
            if not isinstance(ecart, dict) or str(ecart.get("scenario")) != nom:
                continue
            texte, classe = texte_d_un_ecart(ecart)
            lignes_ecarts.append(
                f'<tr><th scope="row">{echapper(ecart.get("indicateur", "?"))}</th>'
                f'<td class="nombre">{echapper(formater_nombre(ecart.get("avant")))}</td>'
                f'<td class="nombre">{echapper(formater_nombre(ecart.get("apres")))}</td>'
                f'<td class="{classe}">{echapper(texte)}</td></tr>'
            )
        if lignes_ecarts:
            morceaux.append(
                '<div class="tableau-defilant"><table>'
                "<caption class='vide'>Écart avec la relance précédente</caption>"
                '<thead><tr><th scope="col">Indicateur</th>'
                '<th scope="col">Avant</th><th scope="col">Après</th>'
                '<th scope="col">Écart</th></tr></thead>'
                f"<tbody>{''.join(lignes_ecarts)}</tbody></table></div>"
            )
        elif comparaison:
            morceaux.append('<p class="vide">Pas d\'écart relevé pour ce scénario.</p>')
        morceaux.append("</div>")
    morceaux.append("</section>")
    return "".join(morceaux)


def section_des_graphiques(resultat):
    """
    Écrit tous les graphiques d'une relance (axe X = temps en secondes).
    / Writes all charts of a run (X axis = time in seconds).

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

    Une série absente ou pleine de null ne fait pas planter : le point est sauté.
    """
    series_du_json = valeur_dict(resultat, "series")
    pas_en_secondes = nombre_ou_rien(series_du_json.get("pas_s")) or 1.0
    temps_du_json = valeur_liste(series_du_json, "temps_s")

    # Le nombre de points est celui de la plus longue série présente.
    # / The number of points is the longest present series.
    nombre_de_points = len(temps_du_json)
    for cle, valeur in series_du_json.items():
        if cle in ("pas_s", "temps_s"):
            continue
        if isinstance(valeur, list) and len(valeur) > nombre_de_points:
            nombre_de_points = len(valeur)

    positions_x = []
    for indice in range(nombre_de_points):
        temps = None
        if indice < len(temps_du_json):
            temps = nombre_ou_rien(temps_du_json[indice])
        if temps is None:
            temps = indice * pas_en_secondes
        positions_x.append(temps)

    graduations_x = []
    if positions_x:
        pas_des_graduations = max(1, math.ceil(len(positions_x) / 8))
        for indice in range(0, len(positions_x), pas_des_graduations):
            graduations_x.append(
                (positions_x[indice], formater_nombre(positions_x[indice]))
            )

    morceaux = [
        '<section data-testid="section-graphiques"><h2>Graphiques dans le temps</h2>'
    ]
    if nombre_de_points == 0:
        morceaux.append('<p class="vide">Aucune série temporelle dans ce résultat.</p>')
        morceaux.append("</section>")
        return "".join(morceaux)
    morceaux.append('<div class="grille-graphiques">')
    numero = 0
    for titre, unite, series_voulues in GRAPHIQUES_D_UNE_RELANCE:
        series_du_graphique = []
        for cle, legende in series_voulues:
            valeurs = series_du_json.get(cle)
            if not isinstance(valeurs, list):
                valeurs = []
            series_du_graphique.append({"nom": legende, "valeurs": valeurs})
        morceaux.append(
            construire_figure(
                numero,
                titre,
                unite,
                positions_x,
                graduations_x,
                "Temps depuis le début de la campagne (s)",
                series_du_graphique,
            )
        )
        numero += 1
    morceaux.append("</div></section>")
    return "".join(morceaux)


def section_des_ressources(resultat):
    """
    Écrit le tableau des maxima de ressources.
    / Writes the table of resource maxima.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py
    """
    return tableau_cle_valeur(
        "Ressources mesurées", valeur_dict(resultat, "ressources"), "section-ressources"
    )


def section_des_controles(resultat):
    """
    Écrit les contrôles (réussi ou échoué, avec le détail).
    / Writes the checks (passed or failed, with detail).

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py
    """
    controles = valeur_liste(resultat, "controles")
    morceaux = ['<section data-testid="section-controles"><h2>Contrôles</h2>']
    if not controles:
        morceaux.append(
            '<p class="vide">Aucun contrôle dans ce résultat.</p></section>'
        )
        return "".join(morceaux)
    lignes = []
    for controle in controles:
        if not isinstance(controle, dict):
            continue
        if controle.get("reussi") is True:
            etat = '<span class="bon">Réussi</span>'
        elif controle.get("reussi") is False:
            etat = '<span class="mauvais">Échoué</span>'
        else:
            etat = '<span class="neutre">Inconnu</span>'
        lignes.append(
            f'<tr><th scope="row">{echapper(controle.get("nom", "?"))}</th>'
            f"<td>{etat}</td><td>{echapper(controle.get('detail', ''))}</td></tr>"
        )
    morceaux.append(
        '<div class="tableau-defilant"><table><thead><tr>'
        '<th scope="col">Contrôle</th><th scope="col">Résultat</th>'
        '<th scope="col">Détail</th></tr></thead>'
        f"<tbody>{''.join(lignes)}</tbody></table></div></section>"
    )
    return "".join(morceaux)


def section_taches_charge_remarques(resultat):
    """
    Écrit les tâches planifiées, la charge de l'hôte au départ et les remarques.
    / Writes scheduled tasks, host load at start, and remarks.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py
    """
    morceaux = [
        '<section data-testid="section-contexte"><h2>Contexte de la mesure</h2>'
    ]

    morceaux.append("<h3>Tâches planifiées exécutées pendant la mesure</h3>")
    taches = valeur_liste(resultat, "taches_planifiees")
    if taches:
        lignes = []
        for tache in taches:
            if not isinstance(tache, dict):
                continue
            lignes.append(
                f'<tr><th scope="row">{echapper(tache.get("nom", "?"))}</th>'
                f"<td>{echapper(tache.get('heure', '—'))}</td></tr>"
            )
        morceaux.append(
            '<div class="tableau-defilant"><table><thead><tr>'
            '<th scope="col">Tâche</th><th scope="col">Heure</th></tr></thead>'
            f"<tbody>{''.join(lignes)}</tbody></table></div>"
        )
    else:
        morceaux.append('<p class="vide">Aucune tâche planifiée relevée.</p>')

    machine = valeur_dict(resultat, "machine")
    morceaux.append("<h3>Charge de l'hôte au départ</h3>")
    charge = machine.get("charge_hote_avant")
    if isinstance(charge, list) and charge:
        morceaux.append(
            "<p>Charge moyenne sur 1, 5 et 15 minutes : "
            f"<strong>{echapper(formater_valeur_quelconque(charge))}</strong>. "
            "Conteneurs actifs avant le banc : "
            f"<strong>{echapper(formater_valeur_quelconque(machine.get('conteneurs_actifs_avant')))}"
            "</strong>.</p>"
        )
    else:
        morceaux.append('<p class="vide">Charge de l\'hôte non relevée.</p>')

    morceaux.append("<h3>Remarques</h3>")
    remarques = valeur_liste(resultat, "remarques")
    if remarques:
        elements = ""
        for remarque in remarques:
            elements += f"<li>{echapper(remarque)}</li>"
        morceaux.append(f'<ul class="remarques">{elements}</ul>')
    else:
        morceaux.append('<p class="vide">Aucune remarque.</p>')
    morceaux.append("</section>")
    return "".join(morceaux)


def rendre_une_relance(resultat, identifiant):
    """
    Fabrique le HTML complet du compte rendu d'une relance.
    / Builds the full HTML of one run report.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

    Ordre : titre et verdict, version et configuration, scénarios, graphiques,
    contrôles, contexte (tâches, charge, remarques). Spec §12.4.
    """
    version = valeur_dict(resultat, "version")
    etat_du_verdict, resume_du_verdict = calculer_verdict(resultat)
    etat_de_la_comparaison, phrase_de_la_comparaison = phrase_de_degradation(resultat)

    if etat_du_verdict == "tient":
        mot_du_verdict, classe_du_verdict = "TIENT", "bon"
    elif etat_du_verdict == "ne_tient_pas":
        mot_du_verdict, classe_du_verdict = "NE TIENT PAS", "mauvais"
    else:
        mot_du_verdict, classe_du_verdict = "VERDICT INCONNU", "inconnu"
    if etat_de_la_comparaison == "degradation":
        mot_de_degradation = "dégradation"
    elif etat_de_la_comparaison == "stable":
        mot_de_degradation = "pas de dégradation"
    else:
        mot_de_degradation = "pas de comparaison"
    ligne_verdict = f"{mot_du_verdict} — {mot_de_degradation}"

    commit_court = version.get("commit_court", "?")
    titre_page = f"Banc de charge — {identifiant}"
    date_texte = resultat.get("date", "date inconnue")
    duree = nombre_ou_rien(resultat.get("duree_s"))
    duree_texte = "durée inconnue"
    if duree is not None:
        duree_texte = f"durée {formater_nombre(duree / 60)} min"
    type_de_relance = resultat.get("type", "?")

    morceaux = []
    morceaux.append('<p><a href="index.html">← Toutes les relances</a></p>')
    morceaux.append(f"<h1>{echapper(titre_page)}</h1>")
    morceaux.append(
        f"<p>{echapper(date_texte)} — {echapper(duree_texte)} — type "
        f"{echapper(type_de_relance)} — commit <code>{echapper(commit_court)}</code> "
        f"— branche {echapper(version.get('branche', '?'))}</p>"
    )
    morceaux.append(
        f'<div class="verdict {classe_du_verdict}" role="status" '
        f'data-testid="verdict"><span>{echapper(ligne_verdict)}</span>'
        f"<small>{echapper(resume_du_verdict)} {echapper(phrase_de_la_comparaison)}</small>"
        "</div>"
    )

    # Version et configuration / Version and configuration
    morceaux.append(
        '<section data-testid="section-version-configuration">'
        "<h2>Version et configuration</h2>"
    )
    morceaux.append(tableau_cle_valeur("Version", version, "tableau-version"))
    morceaux.append(
        tableau_cle_valeur(
            "Machine", valeur_dict(resultat, "machine"), "tableau-machine"
        )
    )
    morceaux.append(
        tableau_cle_valeur(
            "Configuration",
            valeur_dict(resultat, "configuration"),
            "tableau-configuration",
        )
    )
    morceaux.append(
        tableau_cle_valeur("Seuils", valeur_dict(resultat, "seuils"), "tableau-seuils")
    )
    morceaux.append(
        tableau_cle_valeur(
            "Ce qui doit rester identique pour comparer",
            valeur_dict(resultat, "comparabilite"),
            "tableau-comparabilite",
        )
    )
    morceaux.append("</section>")

    morceaux.append(section_des_scenarios(resultat))
    morceaux.append(section_des_graphiques(resultat))
    morceaux.append(
        '<section data-testid="section-ressources-bloc"><h2>Ressources</h2>'
        + section_des_ressources(resultat)
        + "</section>"
    )
    morceaux.append(section_des_controles(resultat))
    morceaux.append(section_taches_charge_remarques(resultat))

    return page_html(titre_page, "\n".join(morceaux), ligne_verdict)


# ---------------------------------------------------------------------------
# L'index / The index
# ---------------------------------------------------------------------------


def ordre_chronologique(resultat):
    """
    Clé de tri : date puis identifiant (pour classer les relances dans le temps).
    / Sort key : date then identifier (to order runs in time).

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py
    """
    return (str(resultat.get("date", "")), str(resultat.get("identifiant", "")))


def section_de_la_liste_des_relances(liste_des_relances):
    """
    Écrit le tableau de toutes les relances, la plus récente en haut.
    / Writes the table of all runs, most recent on top.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py
    """
    morceaux = ['<section data-testid="index-liste"><h2>Toutes les relances</h2>']
    if not liste_des_relances:
        morceaux.append('<p class="vide">Aucune relance trouvée.</p></section>')
        return "".join(morceaux)
    lignes = []
    for resultat in reversed(liste_des_relances):
        identifiant = resultat["identifiant"]
        version = valeur_dict(resultat, "version")
        machine = valeur_dict(resultat, "machine")
        etat, _resume = calculer_verdict(resultat)
        if etat == "tient":
            cellule_verdict = '<span class="bon">Tient</span>'
        elif etat == "ne_tient_pas":
            cellule_verdict = '<span class="mauvais">Ne tient pas</span>'
        else:
            cellule_verdict = '<span class="neutre">Inconnu</span>'
        etat_comparaison, _phrase = phrase_de_degradation(resultat)
        if etat_comparaison == "degradation":
            cellule_comparaison = '<span class="mauvais">Dégradation</span>'
        elif etat_comparaison == "stable":
            cellule_comparaison = '<span class="bon">Pas de dégradation</span>'
        else:
            cellule_comparaison = '<span class="neutre">Pas de comparaison</span>'
        nom_du_fichier = nom_de_fichier_sur(identifiant) + ".html"
        lignes.append(
            f'<tr><th scope="row"><a href="{echapper(nom_du_fichier)}">'
            f"{echapper(identifiant)}</a></th>"
            f"<td>{echapper(resultat.get('date', '—'))}</td>"
            f"<td>{echapper(resultat.get('type', '—'))}</td>"
            f"<td>{cellule_verdict}</td><td>{cellule_comparaison}</td>"
            f"<td><code>{echapper(version.get('commit_court', '—'))}</code></td>"
            f"<td>{echapper(machine.get('nom', '—'))}</td></tr>"
        )
    morceaux.append(
        '<div class="tableau-defilant"><table><thead><tr>'
        '<th scope="col">Relance</th><th scope="col">Date</th>'
        '<th scope="col">Type</th><th scope="col">Verdict</th>'
        '<th scope="col">Comparaison</th><th scope="col">Commit</th>'
        '<th scope="col">Machine</th></tr></thead>'
        f"<tbody>{''.join(lignes)}</tbody></table></div></section>"
    )
    return "".join(morceaux)


def p95_d_un_scenario_dans_une_relance(resultat, nom_du_scenario):
    """
    Cherche le p95 d'un scénario dans une relance. None si absent.
    / Looks up the p95 of a scenario in a run. None if absent.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py
    """
    for scenario in valeur_liste(resultat, "scenarios"):
        if isinstance(scenario, dict) and scenario.get("nom") == nom_du_scenario:
            return nombre_ou_rien(scenario.get("p95_ms"))
    return None


def ram_par_worker_d_une_relance(resultat):
    """
    Renvoie la RAM par worker (Mo) d'une relance. None si absente.
    / Returns the RAM per worker (MB) of a run. None if absent.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py
    """
    return nombre_ou_rien(valeur_dict(resultat, "ressources").get("ram_par_worker_mo"))


def section_de_l_evolution(liste_des_relances):
    """
    Écrit les courbes d'évolution : une figure par indicateur, une courbe par machine.
    / Writes evolution curves : one figure per indicator, one curve per machine.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

    L'axe X liste les relances dans l'ordre chronologique, étiquetées par commit court.
    Une relance d'une autre machine laisse un trou (None) dans la courbe de cette
    machine : la courbe n'est jamais tracée à travers une autre machine.
    """
    morceaux = [
        '<section data-testid="index-evolution">'
        "<h2>Évolution d'une version à l'autre</h2>"
    ]
    if len(liste_des_relances) == 0:
        morceaux.append('<p class="vide">Aucune relance à tracer.</p></section>')
        return "".join(morceaux)

    positions_x = []
    graduations_x = []
    noms_des_machines = []
    noms_des_scenarios = []
    pas_des_etiquettes = max(1, math.ceil(len(liste_des_relances) / 14))
    for indice, resultat in enumerate(liste_des_relances):
        positions_x.append(float(indice))
        commit_court = str(valeur_dict(resultat, "version").get("commit_court", "?"))
        if indice % pas_des_etiquettes == 0:
            graduations_x.append((float(indice), commit_court))
        nom_machine = str(
            valeur_dict(resultat, "machine").get("nom", "machine inconnue")
        )
        if nom_machine not in noms_des_machines:
            noms_des_machines.append(nom_machine)
        for scenario in valeur_liste(resultat, "scenarios"):
            if isinstance(scenario, dict):
                nom_scenario = str(scenario.get("nom", "?"))
                if nom_scenario not in noms_des_scenarios:
                    noms_des_scenarios.append(nom_scenario)

    # Chaque indicateur : (titre, unité, fonction qui lit la valeur dans une relance).
    # / Each indicator : (title, unit, function reading the value from a run).
    indicateurs = []
    for nom_scenario in noms_des_scenarios:
        indicateurs.append((f"p95 du scénario {nom_scenario}", "ms", nom_scenario))
    indicateurs.append(("RAM par worker", "Mo", None))

    morceaux.append('<div class="grille-graphiques">')
    numero = 100
    for titre, unite, nom_scenario in indicateurs:
        series = []
        for nom_machine in noms_des_machines:
            valeurs = []
            for resultat in liste_des_relances:
                machine_de_la_relance = str(
                    valeur_dict(resultat, "machine").get("nom", "machine inconnue")
                )
                if machine_de_la_relance != nom_machine:
                    valeurs.append(None)
                elif nom_scenario is None:
                    valeurs.append(ram_par_worker_d_une_relance(resultat))
                else:
                    valeurs.append(
                        p95_d_un_scenario_dans_une_relance(resultat, nom_scenario)
                    )
            series.append({"nom": nom_machine, "valeurs": valeurs})
        morceaux.append(
            construire_figure(
                numero,
                titre,
                unite,
                positions_x,
                graduations_x,
                "Relances dans l'ordre chronologique (commit court)",
                series,
            )
        )
        numero += 1
    morceaux.append("</div></section>")
    return "".join(morceaux)


def rendre_l_index(liste_des_relances):
    """
    Fabrique le HTML de index.html : liste des relances puis évolution.
    / Builds index.html : list of runs then evolution.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

    :param liste_des_relances: résultats triés du plus ancien au plus récent
    """
    corps = [
        "<h1>Banc de charge Lespass — toutes les relances</h1>",
        f"<p>{len(liste_des_relances)} relance(s).</p>",
        section_de_la_liste_des_relances(liste_des_relances),
        section_de_l_evolution(liste_des_relances),
    ]
    return page_html(
        "Banc de charge Lespass — index",
        "\n".join(corps),
        "Liste des relances du banc de charge et évolution des chiffres clés.",
    )


# ---------------------------------------------------------------------------
# Programme principal / Main program
# ---------------------------------------------------------------------------


def lire_les_resultats(dossier_resultats):
    """
    Lit tous les fichiers *.json d'un dossier. Un fichier illisible est signalé et sauté.
    / Reads every *.json file of a folder. An unreadable file is reported and skipped.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py

    Renvoie la liste des résultats, triée du plus ancien au plus récent.
    Si `identifiant` manque, on prend le nom du fichier sans extension.
    """
    resultats = []
    for chemin in sorted(dossier_resultats.glob("*.json")):
        try:
            with open(chemin, encoding="utf-8") as fichier:
                donnees = json.load(fichier)
        except (OSError, json.JSONDecodeError) as erreur:
            print(
                f"ATTENTION : {chemin.name} illisible, ignoré ({erreur})",
                file=sys.stderr,
            )
            continue
        if not isinstance(donnees, dict):
            print(
                f"ATTENTION : {chemin.name} n'est pas un objet JSON, ignoré",
                file=sys.stderr,
            )
            continue
        if not donnees.get("identifiant"):
            donnees["identifiant"] = chemin.stem
        resultats.append(donnees)
    resultats.sort(key=ordre_chronologique)
    return resultats


def principal():
    """
    Point d'entrée : lit les JSON, écrit un HTML par relance puis l'index.
    / Entry point : reads the JSON, writes one HTML per run then the index.

    LOCALISATION : benchmark/scripts/rendre_comptes_rendus.py
    """
    analyseur = argparse.ArgumentParser(
        description="Fabrique les comptes rendus HTML du banc de charge."
    )
    analyseur.add_argument(
        "--resultats",
        type=Path,
        default=DOSSIER_RESULTATS_PAR_DEFAUT,
        help="Dossier des JSON (défaut : benchmark/resultats)",
    )
    analyseur.add_argument(
        "--sortie",
        type=Path,
        default=DOSSIER_SORTIE_PAR_DEFAUT,
        help="Dossier des HTML (défaut : benchmark/comptes-rendus)",
    )
    arguments = analyseur.parse_args()

    if not arguments.resultats.is_dir():
        print(f"ERREUR : dossier introuvable : {arguments.resultats}", file=sys.stderr)
        return 1
    arguments.sortie.mkdir(parents=True, exist_ok=True)

    liste_des_relances = lire_les_resultats(arguments.resultats)
    for resultat in liste_des_relances:
        identifiant = resultat["identifiant"]
        chemin_html = arguments.sortie / (nom_de_fichier_sur(identifiant) + ".html")
        chemin_html.write_text(
            rendre_une_relance(resultat, identifiant), encoding="utf-8"
        )
        print(f"écrit : {chemin_html}")

    chemin_index = arguments.sortie / "index.html"
    chemin_index.write_text(rendre_l_index(liste_des_relances), encoding="utf-8")
    print(f"écrit : {chemin_index}")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
