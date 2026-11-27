"""
Fabrication des JPEG recadrés envoyés à Instagram.
/ Building the cropped JPEGs sent to Instagram.

LOCALISATION : reseaux_sociaux/images.py

Instagram n'accepte que le JPEG, et va chercher chaque image par une adresse HTTPS
publique (SPEC §5). Ce module fabrique donc, à partir d'une image du lieu, un JPEG
aux dimensions du format (post 4:5 ou story 9:16), l'écrit dans le dossier media, et
renvoie son adresse absolue.
/ Instagram only takes JPEG, fetched by public HTTPS URL. This module builds a JPEG
at the format's size, writes it under MEDIA_ROOT, and returns its absolute URL.

Pillow seulement : pas de variation StdImage (l'image de repli du lieu n'a pas
forcément les mêmes variations que celle de l'événement).
/ Pillow only, no StdImage variation.

APPELÉ PAR :
- reseaux_sociaux/publication.py (publier_une_annonce, branche Instagram)
"""

import os

from django.conf import settings
from django.db import connection
from PIL import Image, ImageOps

from reseaux_sociaux.instagram import ErreurInstagram

# Les dimensions des images envoyées, en pixels (largeur, hauteur).
# Post : 4:5, le ratio le plus haut accepté pour un post. Story : 9:16.
# / Sent image sizes in pixels. Post: 4:5. Story: 9:16.
TAILLE_POST, TAILLE_STORY = (1080, 1350), (1080, 1920)

# La qualité JPEG : un bon compromis entre netteté et poids.
# / JPEG quality: a good trade-off between sharpness and weight.
QUALITE_JPEG = 90

# Le sous-dossier de MEDIA_ROOT où sont écrits les JPEG.
# / The MEDIA_ROOT subfolder where the JPEGs are written.
SOUS_DOSSIER_DES_JPEG = "reseaux_sociaux/jpeg"


def fabriquer_un_jpeg_recadre(
    fichier_image_source, taille: tuple, nom_du_fichier: str
) -> str:
    """
    Fabrique un JPEG recadré au centre, l'écrit dans le dossier media, et renvoie
    son adresse absolue en HTTPS.
    / Builds a center-cropped JPEG, writes it under MEDIA_ROOT, returns its HTTPS URL.

    LOCALISATION : reseaux_sociaux/images.py

    FLUX :
    1. Ouvrir l'image, puis la tourner selon son EXIF (photo prise de côté).
    2. La passer en RGB. Une image transparente est posée sur un fond blanc :
       une simple conversion donnerait un fond noir.
    3. La recadrer au centre, aux dimensions demandées (ImageOps.fit).
    4. L'écrire en JPEG dans MEDIA_ROOT/reseaux_sociaux/jpeg/<nom_du_fichier>.jpg.
       Un fichier du même nom est remplacé.
    5. Renvoyer l'adresse sur le domaine principal du lieu courant.

    L'adresse est construite à la main : importer api_v2.serializers pour son
    constructeur d'adresse chargerait la moitié du projet.
    / The URL is built by hand: importing api_v2.serializers would load half the project.

    :param fichier_image_source: le chemin de l'image (str), ou un fichier ouvert
    :param taille: (largeur, hauteur) en pixels, TAILLE_POST ou TAILLE_STORY
    :param nom_du_fichier: le nom du JPEG, sans l'extension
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

            # --- 3. Recadrer au centre / Center crop ---
            image_recadree = ImageOps.fit(image_rgb, taille, centering=(0.5, 0.5))

        # --- 4. Écrire le JPEG / Write the JPEG ---
        dossier_des_jpeg = os.path.join(settings.MEDIA_ROOT, SOUS_DOSSIER_DES_JPEG)
        os.makedirs(dossier_des_jpeg, exist_ok=True)
        chemin_du_jpeg = os.path.join(dossier_des_jpeg, f"{nom_du_fichier}.jpg")
        image_recadree.save(chemin_du_jpeg, format="JPEG", quality=QUALITE_JPEG)
    except FileNotFoundError:
        raise ErreurInstagram(f"Image introuvable : {fichier_image_source}") from None
    except OSError as erreur_de_fichier:
        raise ErreurInstagram(
            f"Image illisible : {fichier_image_source} "
            f"({type(erreur_de_fichier).__name__})"
        ) from None

    # --- 5. L'adresse publique / The public URL ---
    domaine_du_lieu = connection.tenant.get_primary_domain().domain
    return (
        f"https://{domaine_du_lieu}{settings.MEDIA_URL}"
        f"{SOUS_DOSSIER_DES_JPEG}/{nom_du_fichier}.jpg"
    )
