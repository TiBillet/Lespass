"""
Fabrication des JPEG envoyés à Instagram, recadrés ou sur un fond flouté.
/ Building the JPEGs sent to Instagram, cropped or on a blurred background.

LOCALISATION : reseaux_sociaux/images.py

Instagram n'accepte que le JPEG, et va chercher chaque image par une adresse HTTPS
publique (SPEC §5). Ce module fabrique donc, à partir d'une image du lieu, un JPEG
aux dimensions du format (post 4:5 ou story 9:16), l'écrit dans le dossier media, et
renvoie son adresse absolue. Deux mises en forme, au choix du lieu
(ConfigurationReseauxSociaux.mode_des_images) : recadrer, ou garder l'image entière
sur un fond flouté.
/ Instagram only takes JPEG, fetched by public HTTPS URL. This module builds a JPEG
at the format's size, writes it under MEDIA_ROOT, and returns its absolute URL.

Pillow seulement : pas de variation StdImage (l'image de repli du lieu n'a pas
forcément les mêmes variations que celle de l'événement).
/ Pillow only, no StdImage variation.

APPELÉ PAR :
- reseaux_sociaux/publication.py (publier_une_annonce, branche Instagram)
- Administration/admin/reseaux_sociaux.py (aperçus de l'onglet de l'événement)
"""

import os

from django.conf import settings
from django.db import connection
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from reseaux_sociaux.instagram import ErreurInstagram

# Les dimensions des images envoyées, en pixels (largeur, hauteur).
# Post : 4:5, le ratio le plus haut accepté pour un post. Story : 9:16.
# / Sent image sizes in pixels. Post: 4:5. Story: 9:16.
TAILLE_POST, TAILLE_STORY = (1080, 1350), (1080, 1920)

# La qualité JPEG : un bon compromis entre netteté et poids.
# / JPEG quality: a good trade-off between sharpness and weight.
QUALITE_JPEG = 90

# Les deux mises en forme : mêmes valeurs que ConfigurationReseauxSociaux.mode_des_images.
# Recopiées ici pour que ce module n'importe pas les modèles.
# / The two layouts, same values as ConfigurationReseauxSociaux.mode_des_images.
MODE_RECADRER = "recadrer"
MODE_FLOU = "flou"

# Le fond flouté : rayon du flou (en pixels, pour une image de 1080 de large) et
# luminosité (1 = inchangée). Mêmes intentions que la galerie de la page événement
# (pages/static/V2/css/V2.css, .galerie__slide::before : blur, brightness 0.85).
# / Blurred background: blur radius and brightness, as on the event page gallery.
RAYON_DU_FLOU = 40
LUMINOSITE_DU_FOND = 0.85

# Le sous-dossier de MEDIA_ROOT où sont écrits les JPEG.
# / The MEDIA_ROOT subfolder where the JPEGs are written.
SOUS_DOSSIER_DES_JPEG = "reseaux_sociaux/jpeg"


def chemin_du_jpeg(nom_du_fichier: str) -> str:
    """Le chemin d'un JPEG sur le disque. / A JPEG's path on disk."""
    return os.path.join(settings.MEDIA_ROOT, SOUS_DOSSIER_DES_JPEG, f"{nom_du_fichier}.jpg")


def adresse_du_jpeg(nom_du_fichier: str) -> str:
    """
    L'adresse publique d'un JPEG, sur le domaine principal du lieu courant.
    L'adresse est construite à la main : importer api_v2.serializers pour son
    constructeur d'adresse chargerait la moitié du projet.
    / A JPEG's public URL on the current venue's primary domain.
    """
    domaine_du_lieu = connection.tenant.get_primary_domain().domain
    return (
        f"https://{domaine_du_lieu}{settings.MEDIA_URL}"
        f"{SOUS_DOSSIER_DES_JPEG}/{nom_du_fichier}.jpg"
    )


def supprimer_un_jpeg(nom_du_fichier: str):
    """
    Supprime un JPEG fabriqué, s'il existe. Ne touche jamais aux images d'origine :
    seulement au dossier des JPEG fabriqués.
    / Deletes a generated JPEG if it exists; never an original image.
    """
    chemin = chemin_du_jpeg(nom_du_fichier)
    if os.path.exists(chemin):
        os.remove(chemin)


def fabriquer_un_apercu(chemin_de_l_image_source: str, taille: tuple, nom_du_fichier: str, mode: str) -> str:
    """
    L'adresse d'un JPEG d'aperçu. Il n'est fabriqué que s'il manque, ou si l'image
    source a changé depuis (date de modification plus récente).
    / A preview JPEG's URL; built only if missing or older than its source.

    :param chemin_de_l_image_source: le chemin de l'image d'origine (str)
    :param taille: TAILLE_POST ou TAILLE_STORY
    :param nom_du_fichier: le nom du JPEG, sans l'extension
    :param mode: MODE_RECADRER ou MODE_FLOU
    :return: l'adresse absolue du JPEG
    :raises ErreurInstagram: comme fabriquer_un_jpeg()
    """
    chemin = chemin_du_jpeg(nom_du_fichier)
    l_apercu_est_a_jour = (
        os.path.exists(chemin)
        and os.path.exists(chemin_de_l_image_source)
        and os.path.getmtime(chemin) >= os.path.getmtime(chemin_de_l_image_source)
    )
    if l_apercu_est_a_jour:
        return adresse_du_jpeg(nom_du_fichier)
    return fabriquer_un_jpeg(chemin_de_l_image_source, taille, nom_du_fichier, mode=mode)


def mettre_sur_un_fond_floute(image_rgb, taille: tuple):
    """
    L'image entière, centrée sur une copie d'elle-même agrandie, floutée et assombrie.
    / The whole image, centred on an enlarged, blurred, darkened copy of itself.

    LOCALISATION : reseaux_sociaux/images.py

    Le fond est l'image recadrée pour remplir le cadre (ImageOps.fit), puis floutée.
    Par-dessus, l'image tient entière (ImageOps.contain), centrée : une affiche en
    portrait dans un post 4:5 garde son haut et son bas, une photo en paysage garde
    ses côtés.
    / Background: the image cropped to fill, then blurred. On top: the whole image.

    :param image_rgb: une image Pillow en RGB
    :param taille: (largeur, hauteur) en pixels
    :return: une nouvelle image Pillow en RGB, aux dimensions demandées
    """
    fond = ImageOps.fit(image_rgb, taille, centering=(0.5, 0.5))
    fond = fond.filter(ImageFilter.GaussianBlur(RAYON_DU_FLOU))
    fond = ImageEnhance.Brightness(fond).enhance(LUMINOSITE_DU_FOND)

    image_entiere = ImageOps.contain(image_rgb, taille)
    largeur_du_cadre, hauteur_du_cadre = taille
    position_de_l_image = (
        (largeur_du_cadre - image_entiere.width) // 2,
        (hauteur_du_cadre - image_entiere.height) // 2,
    )
    fond.paste(image_entiere, position_de_l_image)
    return fond


def fabriquer_un_jpeg(
    fichier_image_source, taille: tuple, nom_du_fichier: str, mode: str = MODE_RECADRER
) -> str:
    """
    Fabrique un JPEG aux dimensions du format, l'écrit dans le dossier media, et
    renvoie son adresse absolue en HTTPS.
    / Builds a JPEG at the format's size, writes it under MEDIA_ROOT, returns its HTTPS URL.

    LOCALISATION : reseaux_sociaux/images.py

    FLUX :
    1. Ouvrir l'image, puis la tourner selon son EXIF (photo prise de côté).
    2. La passer en RGB. Une image transparente est posée sur un fond blanc :
       une simple conversion donnerait un fond noir.
    3. La mettre aux dimensions demandées, selon `mode` : recadrée au centre
       (ImageOps.fit), ou entière sur un fond flouté (mettre_sur_un_fond_floute).
    4. L'écrire en JPEG dans MEDIA_ROOT/reseaux_sociaux/jpeg/<nom_du_fichier>.jpg.
       Un fichier du même nom est remplacé.
    5. Renvoyer l'adresse sur le domaine principal du lieu courant (adresse_du_jpeg).

    :param fichier_image_source: le chemin de l'image (str), ou un fichier ouvert
    :param taille: (largeur, hauteur) en pixels, TAILLE_POST ou TAILLE_STORY
    :param nom_du_fichier: le nom du JPEG, sans l'extension
    :param mode: MODE_RECADRER ou MODE_FLOU (ConfigurationReseauxSociaux.mode_des_images)
    :return: "https://<domaine du lieu><MEDIA_URL>reseaux_sociaux/jpeg/<nom>.jpg"
    :raises ErreurInstagram: l'image source n'existe pas, est illisible, ou le JPEG
        ne peut pas être écrit
    """
    # --- 1. Ouvrir et tourner selon l'EXIF / Open and rotate from EXIF ---
    # Les étapes 1 à 3 se font dans le `with` : le fichier source est fermé à la
    # sortie, et convert() / Image.new() ont déjà lu ses pixels.
    # / Steps 1 to 3 run inside `with`: the source file is closed on exit.
    # Toute erreur de fichier (OSError) devient une ErreurInstagram : l'annonce passe
    # ainsi en échec, avec un message lisible. Cela couvre un fichier qui n'est pas
    # une image (PIL.UnidentifiedImageError), un fichier tronqué et un disque plein.
    # Le message ne cite que le chemin de l'image source et le type de l'erreur :
    # jamais de jeton, jamais d'adresse avec des paramètres.
    # / Any file error (OSError) becomes an ErreurInstagram, so the announcement
    # fails with a readable message. Only the source path and the error type are quoted.
    try:
        with Image.open(fichier_image_source) as image_source:
            image_tournee = ImageOps.exif_transpose(image_source)

            # --- 2. Passer en RGB, fond blanc si transparence / To RGB, white if transparent ---
            l_image_peut_etre_transparente = image_tournee.mode in ("RGBA", "LA", "P")
            if l_image_peut_etre_transparente:
                image_avec_canal_alpha = image_tournee.convert("RGBA")
                image_rgb = Image.new(
                    "RGB", image_avec_canal_alpha.size, (255, 255, 255)
                )
                image_rgb.paste(
                    image_avec_canal_alpha, mask=image_avec_canal_alpha.getchannel("A")
                )
            else:
                image_rgb = image_tournee.convert("RGB")

            # --- 3. Mettre aux dimensions, selon le mode / Size it, per the mode ---
            if mode == MODE_FLOU:
                image_aux_dimensions = mettre_sur_un_fond_floute(image_rgb, taille)
            else:
                image_aux_dimensions = ImageOps.fit(image_rgb, taille, centering=(0.5, 0.5))

        # --- 4. Écrire le JPEG / Write the JPEG ---
        chemin_du_jpeg_a_ecrire = chemin_du_jpeg(nom_du_fichier)
        os.makedirs(os.path.dirname(chemin_du_jpeg_a_ecrire), exist_ok=True)
        image_aux_dimensions.save(
            chemin_du_jpeg_a_ecrire, format="JPEG", quality=QUALITE_JPEG
        )
    except FileNotFoundError:
        raise ErreurInstagram(f"Image introuvable : {fichier_image_source}") from None
    except OSError as erreur_de_fichier:
        raise ErreurInstagram(
            f"Image illisible : {fichier_image_source} "
            f"({type(erreur_de_fichier).__name__})"
        ) from None

    # --- 5. L'adresse publique / The public URL ---
    return adresse_du_jpeg(nom_du_fichier)
