"""
Bilan du bénévolat : les heures données, par mois et par tâche.
/ Volunteering report: hours given, per month and per task.

LOCALISATION : booking/bilan_benevolat.py

Utilisé par PlanningBenevoleAdmin (Administration/admin/benevolat.py) :
- la page « Bilan des heures » (gabarit admin/booking/bilan_benevolat.html) ;
- le téléchargement CSV de la même année.
Les deux lisent la même fonction, bilan_du_benevolat() : la page et le fichier
donnent donc toujours les mêmes chiffres.
/ The page and the CSV read the same function, so they always agree.

AUCUNE DONNÉE PERSONNELLE en sortie : ni nom, ni e-mail, ni identifiant de
personne. On ne garde que des totaux et des nombres de personnes.
/ No personal data in the output: only totals and head counts.

COMMENT ON COMPTE :
- Seuls les créneaux TERMINÉS comptent (fin du créneau passée). Une inscription
  n'a pas de statut « présent » : un créneau terminé avec une inscription est
  compté comme fait.
- Heures = la durée du créneau, pour chaque personne inscrite.
  Un créneau de 3 h avec 2 personnes donne 6 h.
- Un créneau « toute la journée » (sans heures) compte pour
  DUREE_D_UNE_JOURNEE_EN_MINUTES (7 h).
- Nombre de personnes = les personnes DIFFÉRENTES. Une personne qui vient trois
  fois dans le mois compte une fois dans le mois.
"""

import csv
import datetime
import io

from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext

from BaseBillet.models import Configuration
from booking.models import InscriptionBenevole
from comptabilite.csv_export import MARQUE_UTF_8_POUR_EXCEL
from comptabilite.presentation import texte_sans_formule


# Un créneau « toute la journée » n'a pas d'heures. On lui donne 7 h de bénévolat.
# / A whole-day slot has no hours: it counts as 7 hours.
DUREE_D_UNE_JOURNEE_EN_MINUTES = 7 * 60


def duree_du_creneau_en_minutes(besoin, fuseau_du_lieu):
    """
    La durée d'un créneau, en minutes.
    / The length of a slot, in minutes.

    - Toute la journée : DUREE_D_UNE_JOURNEE_EN_MINUTES (7 h).
    - Sinon : fin moins début. besoin.fin() gère le créneau qui finit le
      lendemain (21:00 → 00:00 donne 3 h).
    """
    if besoin.est_une_journee():
        return DUREE_D_UNE_JOURNEE_EN_MINUTES

    duree = besoin.fin(fuseau_du_lieu) - besoin.debut(fuseau_du_lieu)
    return int(duree.total_seconds() // 60)


def heures_pour_l_ecran(minutes):
    """
    « 12 h », « 12 h 30 » ou « 0 h ».
    / "12 h", "12 h 30" or "0 h".
    """
    heures = minutes // 60
    minutes_restantes = minutes % 60
    if minutes_restantes == 0:
        return f"{heures} h"
    return f"{heures} h {minutes_restantes:02d}"


def heures_pour_le_tableur(minutes):
    """
    Les heures en nombre décimal, à la française : « 12,5 », « 3 ».
    Le tableur peut les additionner.
    / Hours as a French decimal number, ready to sum in a spreadsheet.
    """
    heures_decimales = round(minutes / 60, 2)
    if heures_decimales == int(heures_decimales):
        return str(int(heures_decimales))
    return str(heures_decimales).replace(".", ",")


def annee_du_bilan(annee_demandee):
    """
    L'année à afficher. L'année en cours si le paramètre est vide, n'est pas un
    nombre, est avant 2000 ou après l'année en cours.
    / The year to show. Current year when the parameter is missing or invalid.

    :param annee_demandee: le texte du paramètre ?annee= de l'adresse (ou None)
    :return: int
    """
    fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
    annee_en_cours = timezone.localdate(timezone=fuseau_du_lieu).year
    try:
        annee = int(annee_demandee)
    except (TypeError, ValueError):
        return annee_en_cours

    if annee < 2000 or annee > annee_en_cours:
        return annee_en_cours
    return annee


def bilan_du_benevolat(annee):
    """
    Le bilan d'une année : les totaux de l'année, puis un bloc par mois, et dans
    chaque mois une ligne par tâche.
    / One year's report: year totals, then one block per month, one row per task.

    FLUX :
    1. On lit les inscriptions des créneaux de l'année (avec leur créneau et leur tâche).
    2. On écarte les créneaux pas encore terminés.
    3. Pour chaque inscription, on ajoute la durée du créneau à sa tâche, à son mois
       et à l'année. On note la personne (son identifiant) pour la compter une fois.
    4. On ne renvoie que des nombres : les identifiants des personnes restent ici.

    :param annee: int
    :return: dict {
        "annee": int,
        "minutes", "heures_affichees", "nombre_de_personnes", "nombre_de_creneaux",
        "mois": [  # du plus récent au plus ancien, seulement les mois avec du bénévolat
            {"numero", "nom", "minutes", "heures_affichees", "heures_tableur",
             "nombre_de_personnes",
             "taches": [{"nom", "minutes", "heures_affichees", "heures_tableur",
                         "nombre_de_personnes"}]  # par nom de tâche
            }
        ]
    }
    """
    fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
    maintenant = timezone.now()

    # On ne charge PAS la personne : seul user_id sert, pour compter les personnes.
    # / The user row is NOT loaded: only user_id is used, to count people.
    inscriptions_de_l_annee = InscriptionBenevole.objects.filter(
        besoin__date__year=annee,
    ).select_related("besoin__tache")

    # Les compteurs. Les ensembles (set) gardent les personnes déjà vues.
    # / Counters. The sets remember people already counted.
    minutes_de_l_annee = 0
    personnes_de_l_annee = set()
    creneaux_de_l_annee = set()
    compteurs_par_mois = {}

    for inscription in inscriptions_de_l_annee:
        besoin = inscription.besoin

        # Seuls les créneaux terminés comptent.
        # / Only finished slots count.
        creneau_termine = besoin.fin(fuseau_du_lieu) <= maintenant
        if not creneau_termine:
            continue

        duree_en_minutes = duree_du_creneau_en_minutes(besoin, fuseau_du_lieu)
        numero_du_mois = besoin.date.month

        if numero_du_mois not in compteurs_par_mois:
            compteurs_par_mois[numero_du_mois] = {
                "minutes": 0,
                "personnes": set(),
                "taches": {},
            }
        compteurs_du_mois = compteurs_par_mois[numero_du_mois]

        if besoin.tache_id not in compteurs_du_mois["taches"]:
            compteurs_du_mois["taches"][besoin.tache_id] = {
                "nom": besoin.tache.name,
                "minutes": 0,
                "personnes": set(),
            }
        compteurs_de_la_tache = compteurs_du_mois["taches"][besoin.tache_id]

        compteurs_de_la_tache["minutes"] += duree_en_minutes
        compteurs_de_la_tache["personnes"].add(inscription.user_id)
        compteurs_du_mois["minutes"] += duree_en_minutes
        compteurs_du_mois["personnes"].add(inscription.user_id)
        minutes_de_l_annee += duree_en_minutes
        personnes_de_l_annee.add(inscription.user_id)
        creneaux_de_l_annee.add(besoin.pk)

    # On transforme les compteurs en nombres. Les identifiants ne sortent pas.
    # / Counters become plain numbers. Ids never leave this function.
    mois_du_bilan = []
    for numero_du_mois in sorted(compteurs_par_mois, reverse=True):
        compteurs_du_mois = compteurs_par_mois[numero_du_mois]

        taches_du_mois = []
        for compteurs_de_la_tache in compteurs_du_mois["taches"].values():
            taches_du_mois.append(
                {
                    "nom": compteurs_de_la_tache["nom"],
                    "minutes": compteurs_de_la_tache["minutes"],
                    "heures_affichees": heures_pour_l_ecran(
                        compteurs_de_la_tache["minutes"]
                    ),
                    "heures_tableur": heures_pour_le_tableur(
                        compteurs_de_la_tache["minutes"]
                    ),
                    "nombre_de_personnes": len(compteurs_de_la_tache["personnes"]),
                }
            )
        taches_du_mois.sort(key=lambda tache: tache["nom"].lower())

        premier_jour_du_mois = datetime.date(annee, numero_du_mois, 1)
        mois_du_bilan.append(
            {
                "numero": numero_du_mois,
                "nom": date_format(premier_jour_du_mois, "F Y"),
                "minutes": compteurs_du_mois["minutes"],
                "heures_affichees": heures_pour_l_ecran(compteurs_du_mois["minutes"]),
                "heures_tableur": heures_pour_le_tableur(compteurs_du_mois["minutes"]),
                "nombre_de_personnes": len(compteurs_du_mois["personnes"]),
                "taches": taches_du_mois,
            }
        )

    return {
        "annee": annee,
        "minutes": minutes_de_l_annee,
        "heures_affichees": heures_pour_l_ecran(minutes_de_l_annee),
        "nombre_de_personnes": len(personnes_de_l_annee),
        "nombre_de_creneaux": len(creneaux_de_l_annee),
        "mois": mois_du_bilan,
    }


def _ecrire_une_ligne(ecrivain_csv, textes):
    """
    Une ligne du CSV. Chaque texte passe par texte_sans_formule : une tâche nommée
    « =SOMME(...) » n'est jamais lue comme une formule par le tableur.
    / One CSV row; every text is protected against formulas.
    """
    textes_proteges = []
    for texte in textes:
        textes_proteges.append(texte_sans_formule(texte))
    ecrivain_csv.writerow(textes_proteges)


def generer_csv_du_bilan(bilan):
    """
    Le CSV du bilan, au format des autres exports du projet : séparateur « ; »,
    UTF-8 avec BOM (Excel l'ouvre directement), nombres à la française.
    / The report CSV: « ; » separator, UTF-8 with BOM, French numbers.

    Une ligne par mois et par tâche, du plus ancien au plus récent. Après les
    tâches de chaque mois, une ligne « Toutes les tâches » : elle donne le nombre de
    personnes DIFFÉRENTES du mois. Additionner les lignes des tâches compterait deux
    fois une personne venue sur deux tâches.
    / One row per month and task, oldest first, then an "all tasks" row per month.

    :param bilan: le dict de bilan_du_benevolat()
    :return: (contenu en octets, nom du fichier, type du contenu)
    """
    tampon_du_csv = io.StringIO()
    ecrivain_csv = csv.writer(
        tampon_du_csv, delimiter=";", quotechar='"', quoting=csv.QUOTE_MINIMAL
    )

    _ecrire_une_ligne(
        ecrivain_csv,
        [
            gettext("Année"),
            gettext("Mois"),
            gettext("Tâche"),
            gettext("Nombre de personnes"),
            gettext("Total d'heures"),
        ],
    )

    mois_du_plus_ancien_au_plus_recent = list(reversed(bilan["mois"]))
    for mois in mois_du_plus_ancien_au_plus_recent:
        for tache in mois["taches"]:
            _ecrire_une_ligne(
                ecrivain_csv,
                [
                    bilan["annee"],
                    mois["numero"],
                    tache["nom"],
                    tache["nombre_de_personnes"],
                    tache["heures_tableur"],
                ],
            )
        _ecrire_une_ligne(
            ecrivain_csv,
            [
                bilan["annee"],
                mois["numero"],
                gettext("Toutes les tâches"),
                mois["nombre_de_personnes"],
                mois["heures_tableur"],
            ],
        )

    contenu_en_octets = (MARQUE_UTF_8_POUR_EXCEL + tampon_du_csv.getvalue()).encode(
        "utf-8"
    )
    nom_du_fichier = f"bilan-benevolat-{bilan['annee']}.csv"
    return contenu_en_octets, nom_du_fichier, "text/csv; charset=utf-8"
