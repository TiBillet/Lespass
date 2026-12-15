"""
Notes de release : lit les CHANGELOG ajoutés depuis la release précédente, et écrit
les notes de la release GitHub et le message Discord.
/ Release notes: reads the CHANGELOG files added since the previous release, and writes
the GitHub release notes and the Discord message.

LOCALISATION : scripts/notes_de_release.py

Appelé par scripts/release.sh (make release et make check-release), sur la machine du
mainteneur. Python standard seulement : il tourne hors du conteneur.
/ Called by scripts/release.sh. Standard library only: it runs outside the container.

FLUX :
1. `git diff` liste les fichiers CHANGELOG/20*.md AJOUTÉS entre le point de départ et
   le commit de la release.
2. Chaque fichier est lu DANS LE COMMIT (`git show`), pas dans le dossier local.
3. On en tire : le titre, la ligne « Quoi » en français, le lien de la ligne
   « Documentation », la première capture (CHANGELOG/images/...), et le drapeau migration.
4. On écrit deux fichiers :
   - les notes GitHub (Markdown) : migrations d'abord, puis tous les changements, avec le
     lien vers la doc et la capture ;
   - le message Discord (JSON pour un webhook Discord) : une phrase d'accueil, puis un
     cadre (embed) par changement, avec la capture.

Les images sont servies par raw.githubusercontent.com, au commit de la release : le
dépôt TiBillet/Lespass est public.
/ Images are served by raw.githubusercontent.com at the release commit (public repository).
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

# Limites de Discord pour un message de webhook.
# / Discord limits for a webhook message.
NOMBRE_MAXIMUM_DE_CADRES_DISCORD = 10
LONGUEUR_MAXIMUM_DU_TEXTE_DISCORD = 2000
LONGUEUR_MAXIMUM_DU_TITRE_D_UN_CADRE = 256

# Choisies par nous, pour rester loin de la limite de 6000 caractères pour tous les
# cadres d'un message : 10 cadres x (200 + 300) = 5000.
# / Chosen by us, to stay well under Discord's 6000-character total for all embeds.
LONGUEUR_DU_TITRE_DANS_UN_CADRE = 200
LONGUEUR_DU_RESUME_DANS_UN_CADRE = 300
LONGUEUR_DU_TEXTE_AVANT_DE_COUPER_LA_LISTE = 1800
LONGUEUR_DU_CHANGEMENT_DE_DOC_DANS_UN_CADRE = 200
# Discord refuse un message dont les cadres dépassent 6000 caractères EN TOUT. On garde
# une marge, et on partage ce total entre les cadres du message.
# / Discord refuses a message whose embeds exceed 6000 characters IN TOTAL. Shared budget.
LONGUEUR_TOTALE_DES_CADRES = 5800

# Couleurs de la barre à gauche d'un cadre Discord (entiers RGB).
# / Colour of a Discord embed's side bar (RGB integers).
COULEUR_D_UN_CHANGEMENT = 0x2E7D32
COULEUR_D_UNE_MIGRATION = 0xD97706


def partie_francaise(texte_bilingue):
    """
    « Texte FR / Text EN » → « Texte FR ». Un texte sans « / » reste entier.
    / "FR text / EN text" → "FR text".

    Le français peut lui-même contenir « / » (« boutons +1 / +5 / +10 »), et l'anglais
    le reprend : il y a alors un nombre IMPAIR de « / ». Le séparateur est celui du
    milieu. Avec un nombre pair, on ne peut pas savoir : on coupe au premier.
    / French may contain " / " too, mirrored in English: with an odd count, the middle
    one is the separator. With an even count, cut at the first one.
    """
    morceaux = texte_bilingue.split(" / ")
    nombre_de_separateurs = len(morceaux) - 1
    if nombre_de_separateurs % 2 == 1:
        nombre_de_morceaux_francais = len(morceaux) // 2
    else:
        nombre_de_morceaux_francais = 1
    return " / ".join(morceaux[:nombre_de_morceaux_francais]).strip()


def titre_en_francais(titre_complet):
    """Le titre français d'un CHANGELOG. / The French title of a CHANGELOG."""
    return partie_francaise(titre_complet)


def couper(texte, longueur_maximum):
    """
    Coupe un texte trop long et termine par « … ».
    / Cuts a text that is too long and ends it with "…".
    """
    if len(texte) <= longueur_maximum:
        return texte
    texte_coupe = texte[: longueur_maximum - 1].rstrip()
    # Une coupure au milieu d'un **gras** laisse un « ** » ouvert : Discord afficherait
    # les astérisques. On retire alors le dernier « ** ».
    # / A cut inside **bold** leaves an open "**": remove the last one.
    if texte_coupe.count("**") % 2 == 1:
        position_du_dernier = texte_coupe.rfind("**")
        texte_coupe = (
            texte_coupe[:position_du_dernier] + texte_coupe[position_du_dernier + 2 :]
        )
    return texte_coupe + "…"


def lire_un_changelog(contenu):
    """
    Tire d'un fichier CHANGELOG ce que montrent les notes et le message Discord.
    / Extracts from a CHANGELOG file what the notes and the Discord message show.

    :param contenu: le texte du fichier Markdown
    :return: un dict avec titre, quoi, url_documentation, image_relative, a_une_migration.
        Une information absente vaut "" (texte) ou False (migration).
    """
    lignes = contenu.splitlines()

    titre = ""
    for ligne in lignes:
        if ligne.startswith("# "):
            titre = ligne[2:].strip()
            break

    # « Quoi » : la fin de la ligne « **Quoi / What :** », puis les lignes qui suivent,
    # jusqu'à une ligne vide, une ligne anglaise (« / ... ») ou un autre champ (« ** »).
    # Si l'anglais est sur la même ligne, après « / », on le retire.
    # / "Quoi": the rest of the "**Quoi / What :**" line, then the next lines, up to a blank
    # line, an English line ("/ ...") or another field. Inline English is removed.
    # Une puce (« - ») garde son retour à la ligne : Discord affiche alors une vraie liste.
    # Les autres lignes sont recollées avec une espace.
    # / A bullet ("- ") keeps its line break, so Discord shows a real list.
    quoi = ""
    for numero_de_ligne, ligne in enumerate(lignes):
        if not ligne.startswith("**Quoi"):
            continue
        quoi = ligne.split(":**", 1)[-1].strip()
        for ligne_suivante in lignes[numero_de_ligne + 1 :]:
            ligne_suivante = ligne_suivante.strip()
            fin_du_paragraphe = (
                ligne_suivante == ""
                or ligne_suivante.startswith("/")
                or ligne_suivante.startswith("**")
                or ligne_suivante.startswith("#")
            )
            if fin_du_paragraphe:
                break
            if ligne_suivante.startswith("- "):
                quoi += "\n" + ligne_suivante
            else:
                quoi += " " + ligne_suivante
        break
    quoi = partie_francaise(quoi)

    url_documentation = ""
    for ligne in lignes:
        if ligne.startswith("**Documentation"):
            liens_de_la_ligne = re.findall(r"https?://[^\s)>\]]+", ligne)
            if liens_de_la_ligne:
                url_documentation = liens_de_la_ligne[0]
            break

    # Ce qui a changé dans la doc : le premier paragraphe français sous « ### Documentation ».
    # / What changed in the docs: the first French paragraph under "### Documentation".
    changement_de_la_doc = ""
    for numero_de_ligne, ligne in enumerate(lignes):
        if ligne.strip() != "### Documentation":
            continue
        for ligne_suivante in lignes[numero_de_ligne + 1 :]:
            ligne_suivante = ligne_suivante.strip()
            if ligne_suivante == "" and changement_de_la_doc == "":
                continue
            fin_du_paragraphe = (
                ligne_suivante == ""
                or ligne_suivante.startswith("/")
                or ligne_suivante.startswith("#")
                or ligne_suivante.startswith("---")
            )
            if fin_du_paragraphe:
                break
            changement_de_la_doc = (changement_de_la_doc + " " + ligne_suivante).strip()
        break
    changement_de_la_doc = partie_francaise(changement_de_la_doc)

    # La première image du fichier rangée dans CHANGELOG/images/ (chemin relatif au fichier).
    # / The file's first image stored in CHANGELOG/images/ (path relative to the file).
    image_relative = ""
    premiere_image = re.search(r"!\[[^\]]*\]\((images/[^)\s]+)\)", contenu)
    if premiere_image:
        image_relative = premiere_image.group(1)

    # Même règle qu'avant dans release.sh : « **Migration :** Oui ».
    # / Same rule as before in release.sh.
    a_une_migration = bool(
        re.search(
            r"^\*\*Migration[^*]*\*\* *Oui", contenu, re.IGNORECASE | re.MULTILINE
        )
    )

    return {
        "titre": titre,
        "quoi": quoi,
        "url_documentation": url_documentation,
        "changement_de_la_doc": changement_de_la_doc,
        "image_relative": image_relative,
        "a_une_migration": a_une_migration,
    }


def construire_les_notes_github(changements, texte_de_fin):
    """
    Les notes de la release GitHub, en Markdown.
    / The GitHub release notes, in Markdown.

    :param changements: liste de dicts (lire_un_changelog + url_changelog + url_image)
    :param texte_de_fin: la ligne sous le trait final (image Docker, commit, point de départ)
    :return: le texte Markdown
    """
    lignes_des_notes = []

    changements_avec_migration = []
    for changement in changements:
        if changement["a_une_migration"]:
            changements_avec_migration.append(changement)

    if changements_avec_migration:
        lignes_des_notes.append("## ⚠ Migrations")
        lignes_des_notes.append("")
        for changement in changements_avec_migration:
            lignes_des_notes.append(
                f"- [{changement['titre']}]({changement['url_changelog']})"
            )
        lignes_des_notes.append("")

    lignes_des_notes.append("## Changements / Changes")
    lignes_des_notes.append("")
    if not changements:
        lignes_des_notes.append(texte_de_fin["aucun_changement"])
    for changement in changements:
        ligne = f"- [{changement['titre']}]({changement['url_changelog']})"
        if changement["url_documentation"]:
            ligne += f" · [Documentation]({changement['url_documentation']})"
        lignes_des_notes.append(ligne)
        if changement["changement_de_la_doc"]:
            lignes_des_notes.append(f"  📖 Doc : {changement['changement_de_la_doc']}")
        # Indentée de deux espaces : GitHub l'affiche DANS l'élément de la liste.
        # / Indented by two spaces: GitHub shows it INSIDE the list item.
        if changement["url_image"]:
            lignes_des_notes.append(
                f"  ![{changement['titre']}]({changement['url_image']})"
            )
    lignes_des_notes.append("")
    lignes_des_notes.append("---")
    lignes_des_notes.append(texte_de_fin["pied_de_page"])
    return "\n".join(lignes_des_notes) + "\n"


def construire_le_message_discord(version, url_de_la_release, changements):
    """
    Le message Discord : une phrase d'accueil, puis un cadre par changement.
    / The Discord message: a welcome line, then one embed per change.

    Les changements avec une capture ou une page de doc passent en premier : ce sont eux
    qu'on a le plus envie de voir. Au-delà de 10 cadres (limite de Discord), les autres
    sont listés en lignes simples dans le texte.
    / Changes with a screenshot or a doc page come first. Beyond 10 embeds (Discord's
    limit), the others are plain lines in the text.

    :return: un dict prêt à envoyer en JSON au webhook Discord
    """
    changements_illustres = []
    changements_sans_illustration = []
    for changement in changements:
        if changement["url_image"] or changement["url_documentation"]:
            changements_illustres.append(changement)
        else:
            changements_sans_illustration.append(changement)
    changements_dans_l_ordre = changements_illustres + changements_sans_illustration

    changements_en_cadre = changements_dans_l_ordre[:NOMBRE_MAXIMUM_DE_CADRES_DISCORD]
    changements_en_ligne = changements_dans_l_ordre[NOMBRE_MAXIMUM_DE_CADRES_DISCORD:]

    nombre_de_migrations = 0
    for changement in changements:
        if changement["a_une_migration"]:
            nombre_de_migrations += 1

    lignes_du_texte = []
    if changements:
        lignes_du_texte.append(
            f"**Lespass {version} est en ligne** : {len(changements)} changement(s)."
        )
    else:
        lignes_du_texte.append(f"**Lespass {version} est en ligne.**")
    if nombre_de_migrations:
        lignes_du_texte.append(
            f"⚠ {nombre_de_migrations} changement(s) avec migration de la base."
        )
    # Les < > autour d'un lien empêchent Discord d'ajouter son propre aperçu.
    # / < > around a link stop Discord from adding its own preview.
    lignes_du_texte.append(f"Notes complètes : <{url_de_la_release}>")

    if changements_en_ligne:
        lignes_du_texte.append("")
        lignes_du_texte.append("Et aussi :")
        texte_en_cours = "\n".join(lignes_du_texte)
        for position, changement in enumerate(changements_en_ligne):
            ligne = f"- [{titre_en_francais(changement['titre'])}](<{changement['url_changelog']}>)"
            if (
                len(texte_en_cours) + len(ligne)
                > LONGUEUR_DU_TEXTE_AVANT_DE_COUPER_LA_LISTE
            ):
                nombre_restant = len(changements_en_ligne) - position
                lignes_du_texte.append(
                    f"… et {nombre_restant} autre(s), dans les notes complètes."
                )
                break
            lignes_du_texte.append(ligne)
            texte_en_cours += "\n" + ligne

    # La part du total de 6000 caractères qui revient à chaque cadre.
    # / Each embed's share of Discord's 6000-character total.
    longueur_disponible_par_cadre = LONGUEUR_TOTALE_DES_CADRES
    if changements_en_cadre:
        longueur_disponible_par_cadre = LONGUEUR_TOTALE_DES_CADRES // len(
            changements_en_cadre
        )

    cadres = []
    for changement in changements_en_cadre:
        titre_du_cadre = couper(
            titre_en_francais(changement["titre"]), LONGUEUR_DU_TITRE_DANS_UN_CADRE
        )

        # Le titre du cadre mène à la doc s'il y en a une, sinon au fichier CHANGELOG.
        # / The embed title links to the doc if any, else to the CHANGELOG file.
        lignes_fixes = []
        if changement["a_une_migration"]:
            lignes_fixes.append("⚠ Migration de la base.")
        if changement["url_documentation"]:
            lignes_fixes.append(f"[Fiche du changement]({changement['url_changelog']})")
            lien_du_titre = changement["url_documentation"]
        else:
            lien_du_titre = changement["url_changelog"]

        # Ce qui reste pour le résumé et le changement de doc, une fois le titre et les
        # lignes fixes comptés. Le changement de doc prend au plus 40 % de cette place.
        # / What is left for the summary and the doc change; the doc change takes <= 40 %.
        place_pour_les_textes = longueur_disponible_par_cadre - len(titre_du_cadre) - 10
        for ligne_fixe in lignes_fixes:
            place_pour_les_textes -= len(ligne_fixe) + 1

        ligne_de_la_doc = ""
        if changement["changement_de_la_doc"]:
            place_pour_la_doc = min(
                LONGUEUR_DU_CHANGEMENT_DE_DOC_DANS_UN_CADRE,
                place_pour_les_textes * 40 // 100,
            )
            ligne_de_la_doc = "📖 " + couper(
                changement["changement_de_la_doc"], place_pour_la_doc
            )
            place_pour_les_textes -= len(ligne_de_la_doc) + 1

        lignes_du_cadre = []
        if changement["quoi"]:
            lignes_du_cadre.append(
                couper(
                    changement["quoi"],
                    min(LONGUEUR_DU_RESUME_DANS_UN_CADRE, place_pour_les_textes),
                )
            )
        if ligne_de_la_doc:
            lignes_du_cadre.append(ligne_de_la_doc)
        lignes_du_cadre += lignes_fixes

        couleur = COULEUR_D_UN_CHANGEMENT
        if changement["a_une_migration"]:
            couleur = COULEUR_D_UNE_MIGRATION

        cadre = {
            "title": titre_du_cadre,
            "url": lien_du_titre,
            "description": "\n".join(lignes_du_cadre),
            "color": couleur,
        }
        if changement["url_image"]:
            cadre["image"] = {"url": changement["url_image"]}
        cadres.append(cadre)

    return {
        "content": couper(
            "\n".join(lignes_du_texte), LONGUEUR_MAXIMUM_DU_TEXTE_DISCORD
        ),
        "embeds": cadres,
        # Aucune mention : un « @everyone » dans un titre ne doit prévenir personne.
        # / No mentions: an "@everyone" in a title must not ping anyone.
        "allowed_mentions": {"parse": []},
    }


# ---------------------------------------------------------------------------
# Aperçu dans le terminal (make check-release)
# / Terminal preview (make check-release)
# ---------------------------------------------------------------------------

# Couleurs de Discord (thème sombre) : liens, texte discret.
# / Discord colours (dark theme): links, muted text.
COULEUR_DES_LIENS_DISCORD = 0x00A8FC
COULEUR_DU_TEXTE_DISCRET = 0x949BA4

# Largeur maximum d'une capture dans le terminal, en colonnes.
# / Max width of a screenshot in the terminal, in columns.
LARGEUR_MAXIMUM_D_UNE_IMAGE = 72


class Couleurs:
    """
    Les séquences ANSI de l'aperçu. Toutes vides si la sortie n'est pas un terminal, ou si
    NO_COLOR est défini (convention https://no-color.org) : le texte reste lisible.
    / The preview's ANSI sequences. All empty when stdout is not a terminal or NO_COLOR is set.
    """

    def __init__(self, actives):
        self.actives = actives

    def texte(self, couleur_rgb):
        if not self.actives:
            return ""
        rouge, vert, bleu = (
            (couleur_rgb >> 16) & 255,
            (couleur_rgb >> 8) & 255,
            couleur_rgb & 255,
        )
        return f"\x1b[38;2;{rouge};{vert};{bleu}m"

    def gras(self):
        return "\x1b[1m" if self.actives else ""

    def souligne(self):
        return "\x1b[4m" if self.actives else ""

    def normal(self):
        return "\x1b[0m" if self.actives else ""


def markdown_discord_vers_terminal(texte, couleurs):
    """
    Traduit le Markdown que Discord affiche (gras, liens) en couleurs de terminal.
    / Turns the Markdown Discord renders (bold, links) into terminal colours.

    - **gras** → gras ;
    - [texte](<url>) ou [texte](url) → texte souligné en bleu, puis l'URL en gris ;
    - <url> → l'URL en bleu.
    """
    lien = couleurs.texte(COULEUR_DES_LIENS_DISCORD)
    discret = couleurs.texte(COULEUR_DU_TEXTE_DISCRET)
    normal = couleurs.normal()

    def remplacer_un_lien_nomme(correspondance):
        texte_du_lien, adresse = correspondance.group(1), correspondance.group(2)
        return f"{lien}{couleurs.souligne()}{texte_du_lien}{normal} {discret}({adresse}){normal}"

    texte = re.sub(r"\[([^\]]+)\]\(<?([^)>\s]+)>?\)", remplacer_un_lien_nomme, texte)
    texte = re.sub(
        r"(?<!\()<(https?://[^>\s]+)>", lambda c: f"{lien}{c.group(1)}{normal}", texte
    )
    texte = re.sub(
        r"\*\*([^*]+)\*\*", lambda c: f"{couleurs.gras()}{c.group(1)}{normal}", texte
    )
    return texte


def image_en_demi_blocs(chemin_de_l_image, largeur_en_colonnes, couleurs):
    """
    Dessine une image dans le terminal avec le caractère « ▀ » : sa couleur de texte peint
    le pixel du haut, sa couleur de fond celui du bas. Deux pixels par caractère.
    / Draws an image with "▀": foreground paints the top pixel, background the bottom one.

    ImageMagick (`convert`) réduit l'image et la rend en PPM (pixels bruts) : Python seul ne
    sait pas lire un JPEG.
    / ImageMagick shrinks the image to PPM: plain Python cannot read a JPEG.

    :return: la liste des lignes à afficher, ou [] si l'image ne peut pas être dessinée
    """
    if not couleurs.actives or shutil.which("convert") is None:
        return []
    resultat = subprocess.run(
        ["convert", chemin_de_l_image, "-resize", f"{largeur_en_colonnes}x", "ppm:-"],
        capture_output=True,
    )
    if resultat.returncode != 0:
        return []

    # En-tête PPM : « P6 », largeur, hauteur, valeur maximum, puis les pixels (3 octets).
    # / PPM header: "P6", width, height, max value, then the pixels (3 bytes each).
    donnees = resultat.stdout
    morceaux_de_l_en_tete = []
    position = 0
    while len(morceaux_de_l_en_tete) < 4:
        while donnees[position : position + 1].isspace():
            position += 1
        debut_du_morceau = position
        while not donnees[position : position + 1].isspace():
            position += 1
        morceaux_de_l_en_tete.append(donnees[debut_du_morceau:position].decode())
    position += 1
    largeur, hauteur = int(morceaux_de_l_en_tete[1]), int(morceaux_de_l_en_tete[2])
    pixels = donnees[position:]

    def pixel(colonne, rangee):
        decalage = (rangee * largeur + colonne) * 3
        return pixels[decalage], pixels[decalage + 1], pixels[decalage + 2]

    lignes_de_l_image = []
    for rangee_du_haut in range(0, hauteur - 1, 2):
        ligne = ""
        for colonne in range(largeur):
            haut = pixel(colonne, rangee_du_haut)
            bas = pixel(colonne, rangee_du_haut + 1)
            ligne += f"\x1b[38;2;{haut[0]};{haut[1]};{haut[2]}m\x1b[48;2;{bas[0]};{bas[1]};{bas[2]}m▀"
        lignes_de_l_image.append(ligne + "\x1b[0m")
    return lignes_de_l_image


def afficher_l_apercu(notes_github, message_discord, images_locales):
    """
    Affiche les notes GitHub, puis le message Discord tel que Discord le montrera à peu
    près : le texte, puis chaque cadre avec sa barre de couleur à gauche et sa capture.
    / Prints the GitHub notes, then the Discord message roughly as Discord shows it.

    :param images_locales: dict url de l'image → fichier local extrait du commit
    """
    couleurs = Couleurs(sys.stdout.isatty() and "NO_COLOR" not in os.environ)
    largeur_du_terminal = shutil.get_terminal_size((100, 40)).columns
    largeur_des_images = min(LARGEUR_MAXIMUM_D_UNE_IMAGE, largeur_du_terminal - 4)
    discret = couleurs.texte(COULEUR_DU_TEXTE_DISCRET)
    normal = couleurs.normal()

    print()
    print(f"{couleurs.gras()}===== Notes de la release GitHub ====={normal}")
    print(notes_github)
    print(f"{couleurs.gras()}===== Message Discord ====={normal}")
    print(
        f"{discret}(aperçu : les couleurs et les images sont celles que Discord affichera){normal}"
    )
    print()
    print(markdown_discord_vers_terminal(message_discord["content"], couleurs))

    for cadre in message_discord["embeds"]:
        barre = f"{couleurs.texte(cadre['color'])}┃{normal} "
        print()
        lien = couleurs.texte(COULEUR_DES_LIENS_DISCORD)
        print(f"{barre}{couleurs.gras()}{lien}{cadre['title']}{normal}")
        print(f"{barre}{discret}{cadre['url']}{normal}")
        for ligne in cadre["description"].splitlines():
            print(f"{barre}{markdown_discord_vers_terminal(ligne, couleurs)}")
        if "image" in cadre:
            url_de_l_image = cadre["image"]["url"]
            lignes_de_l_image = []
            if url_de_l_image in images_locales:
                lignes_de_l_image = image_en_demi_blocs(
                    images_locales[url_de_l_image], largeur_des_images, couleurs
                )
            if lignes_de_l_image:
                print(barre)
                for ligne in lignes_de_l_image:
                    print(f"{barre}{ligne}")
            else:
                print(f"{barre}{discret}[capture : {url_de_l_image}]{normal}")
    print()


def git(*arguments):
    """Lance git et rend sa sortie. / Runs git and returns its output."""
    return subprocess.run(
        ["git", *arguments], check=True, capture_output=True, text=True
    ).stdout


def le_fichier_existe_dans_le_commit(commit, chemin):
    """Vrai si le fichier est dans le commit. / True if the file is in the commit."""
    resultat = subprocess.run(
        ["git", "cat-file", "-e", f"{commit}:{chemin}"], capture_output=True
    )
    return resultat.returncode == 0


def main():
    lecteur_d_arguments = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    lecteur_d_arguments.add_argument("--commit", required=True)
    lecteur_d_arguments.add_argument("--depuis", required=True)
    lecteur_d_arguments.add_argument("--version", required=True)
    lecteur_d_arguments.add_argument("--depot", required=True)
    lecteur_d_arguments.add_argument("--image-docker", required=True)
    lecteur_d_arguments.add_argument(
        "--notes", required=True, help="fichier des notes GitHub"
    )
    lecteur_d_arguments.add_argument(
        "--discord", required=True, help="fichier du message Discord"
    )
    lecteur_d_arguments.add_argument(
        "--apercu",
        action="store_true",
        help="affiche aussi les notes et le message Discord, en couleurs (make check-release)",
    )
    arguments = lecteur_d_arguments.parse_args()

    commit = arguments.commit
    depot = arguments.depot

    chemins_des_changelogs = git(
        "diff",
        "--diff-filter=A",
        "--name-only",
        arguments.depuis,
        commit,
        "--",
        "CHANGELOG/20*.md",
    ).split()
    # Les noms commencent par la date : l'ordre alphabétique est l'ordre chronologique.
    # / Names start with the date: alphabetical order is chronological order.
    chemins_des_changelogs.sort()

    changements = []
    for chemin in chemins_des_changelogs:
        changement = lire_un_changelog(git("show", f"{commit}:{chemin}"))
        if not changement["titre"]:
            changement["titre"] = chemin.rsplit("/", 1)[-1].removesuffix(".md")
        changement["url_changelog"] = (
            f"https://github.com/{depot}/blob/{commit}/{chemin}"
        )

        # L'image n'est gardée que si elle est bien dans le commit : sinon Discord
        # afficherait un cadre cassé.
        # / The image is kept only if it is in the commit: otherwise a broken embed.
        changement["url_image"] = ""
        changement["chemin_de_l_image"] = ""
        if changement["image_relative"]:
            chemin_de_l_image = "CHANGELOG/" + changement["image_relative"]
            if le_fichier_existe_dans_le_commit(commit, chemin_de_l_image):
                changement["url_image"] = (
                    f"https://raw.githubusercontent.com/{depot}/{commit}/{chemin_de_l_image}"
                )
                changement["chemin_de_l_image"] = chemin_de_l_image
            else:
                print(
                    f"Attention : image absente du commit, ignorée : {chemin_de_l_image}"
                )
        changements.append(changement)

    texte_de_fin = {
        "aucun_changement": (
            f"Aucun changelog ajouté depuis {arguments.depuis}. "
            f"/ No changelog added since {arguments.depuis}."
        ),
        "pied_de_page": (
            f"Image : `{arguments.image_docker}:{arguments.version}` — commit `{commit[:12]}`"
            f" — depuis `{arguments.depuis}`"
        ),
    }
    notes_github = construire_les_notes_github(changements, texte_de_fin)
    with open(arguments.notes, "w", encoding="utf-8") as fichier_des_notes:
        fichier_des_notes.write(notes_github)

    url_de_la_release = f"https://github.com/{depot}/releases/tag/v{arguments.version}"
    message_discord = construire_le_message_discord(
        arguments.version, url_de_la_release, changements
    )
    with open(arguments.discord, "w", encoding="utf-8") as fichier_discord:
        json.dump(message_discord, fichier_discord, ensure_ascii=False, indent=2)

    nombre_de_migrations = sum(
        1 for changement in changements if changement["a_une_migration"]
    )
    nombre_avec_capture = sum(
        1 for changement in changements if changement["url_image"]
    )
    nombre_avec_doc = sum(
        1 for changement in changements if changement["url_documentation"]
    )
    print(
        f"Notes : {len(changements)} changelog(s), dont {nombre_de_migrations} avec migration,"
        f" {nombre_avec_capture} avec capture, {nombre_avec_doc} avec documentation,"
        f" depuis {arguments.depuis}."
    )

    if arguments.apercu:
        # Les captures sont lues DANS LE COMMIT (comme les CHANGELOG), dans un dossier
        # temporaire effacé à la fin.
        # / Screenshots are read FROM THE COMMIT, into a temp folder removed at the end.
        with tempfile.TemporaryDirectory() as dossier_des_images:
            images_locales = {}
            for numero, changement in enumerate(changements):
                if not changement["chemin_de_l_image"]:
                    continue
                contenu_de_l_image = subprocess.run(
                    ["git", "show", f"{commit}:{changement['chemin_de_l_image']}"],
                    check=True,
                    capture_output=True,
                ).stdout
                extension = os.path.splitext(changement["chemin_de_l_image"])[1]
                chemin_local = os.path.join(dossier_des_images, f"{numero}{extension}")
                with open(chemin_local, "wb") as fichier_image:
                    fichier_image.write(contenu_de_l_image)
                images_locales[changement["url_image"]] = chemin_local
            afficher_l_apercu(notes_github, message_discord, images_locales)


if __name__ == "__main__":
    main()
