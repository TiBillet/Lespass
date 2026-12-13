"""
Une mesure du banc de charge : verifications, relevés pendant la charge, Locust, controles,
resultat JSON, puis compte rendu HTML.
/ One load bench measurement: checks, sampling, Locust, controls, JSON result, HTML report.

LOCALISATION : benchmark/scripts/mesurer.py (lance par `make bench`, via banc.sh mesurer)
Spec : TECH_DOC/SESSIONS/CHARGE/SPEC.md §8, §9, §11, §12.

FLUX :
1. Le turbo doit etre coupe (`make turbo-off`). Sinon : refus, sauf --accepter-turbo, et le
   resultat est alors marque « non comparable ».
2. Rechargement de l'instantane depuis zero (sauf --sans-rechargement).
3. Releve de la machine, des versions et des empreintes d'images.
4. Pendant la charge, toutes les 5 s : CPU et RAM des conteneurs, connexions et verrous
   Postgres, file Celery.
5. Locust (benchmark/locust/locustfile.py), dans le conteneur du generateur.
6. Controles du §9 (verify_integrity, verify_transactions, OOM, erreurs).
7. Resultat `benchmark/resultats/<identifiant>.json` (format : benchmark/scripts/exemple_resultat.json),
   comparaison avec la relance precedente comparable, puis comptes rendus HTML.

Bibliotheque standard seulement : il tourne sur l'hote, avec python3.
/ Standard library only: runs on the host.
"""

import argparse
import csv
import datetime
import json
import os
import platform
import re
import subprocess
import sys
import threading
import time

DOSSIER_DU_BANC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOSSIER_DU_DEPOT = os.path.dirname(DOSSIER_DU_BANC)
FICHIER_DU_TURBO = "/sys/devices/system/cpu/intel_pstate/no_turbo"
COMPOSE = [
    "docker",
    "compose",
    "-f",
    os.path.join(DOSSIER_DU_BANC, "docker-compose.charge.yml"),
]

# Version des scenarios : a augmenter des qu'un scenario change de forme. Deux resultats
# de versions differentes ne se comparent pas (SPEC §12.2).
# / Scenario version: bump when a scenario changes; different versions are not compared.
# Version 2 (2026-12-01) : alea de +/-20 % sur le rythme des terminaux de vente
# (rythme_fixe_avec_alea, benchmark/locust/locustfile.py). Les mesures 2026-12-01-1530 et
# 2026-12-01-1542 ont deja cet alea, mais sont notees « 1 ».
# / Version 2: +/-20% jitter on sale terminal pacing.
# Version 3 (2026-12-08) : S5 suit le Pi de CHANTIER-07/08 (card_removed toujours apres
# pour_end), et chaque tireuse ouvre le WebSocket de son ecran (ligne « tireuse ecran »).
# / Version 3: S5 follows the new Pi (card_removed always) and opens each tap screen.
VERSION_DES_SCENARIOS = "3"

# Conteneurs de la pile Lespass (ceux qui partagent le cpuset du gabarit).
# / Lespass stack containers (sharing the template's cpuset).
CONTENEURS_DE_LA_PILE_LESPASS = [
    "charge_django",
    "charge_postgres",
    "charge_lespass_nginx",
    "charge_redis",
    "charge_memcached",
]

# Seuils de la decision D1 (SPEC §14). / D1 thresholds.
SEUIL_CAISSE_P95_MS = 1000
SEUIL_WEB_P95_MS = 2000
SEUIL_ERREURS_POURCENT = 0.1

# Degradation par rapport a la relance precedente comparable (point de depart, SPEC §12.1).
# / Degradation thresholds vs the previous comparable run.
DEGRADATION_P95_POURCENT = 15
DEGRADATION_DEBIT_POURCENT = 10


def lancer(commande, entree=None, verifier=True):
    """Lance une commande et renvoie sa sortie texte. / Runs a command, returns its output."""
    resultat = subprocess.run(commande, capture_output=True, text=True, input=entree)
    if verifier and resultat.returncode != 0:
        raise RuntimeError(
            f"Echec de {' '.join(commande)} :\n{resultat.stderr[-2000:]}"
        )
    return resultat.stdout.strip()


def sortie_ou_vide(commande):
    try:
        return lancer(commande, verifier=False)
    except Exception:
        return ""


# ---------------------------------------------------------------------------- machine
def lire_l_etat_du_turbo():
    """True si le turbo est coupe. / True when turbo is off."""
    try:
        with open(FICHIER_DU_TURBO) as fichier:
            return fichier.read().strip() == "1"
    except OSError:
        return None


def decrire_la_machine():
    modele_du_cpu = ""
    try:
        with open("/proc/cpuinfo") as fichier:
            for ligne in fichier:
                if ligne.startswith("model name"):
                    modele_du_cpu = ligne.split(":", 1)[1].strip()
                    break
        with open("/proc/meminfo") as fichier:
            ram_en_ko = int(fichier.readline().split()[1])
        with open("/proc/loadavg") as fichier:
            charge_de_l_hote = [float(valeur) for valeur in fichier.read().split()[:3]]
    except OSError:
        ram_en_ko = 0
        charge_de_l_hote = []
    conteneurs_actifs = sortie_ou_vide(["docker", "ps", "-q"]).split()
    return {
        "nom": platform.node(),
        "cpu": modele_du_cpu,
        "turbo_coupe": lire_l_etat_du_turbo(),
        "ram_go": round(ram_en_ko / 1024 / 1024),
        "noyau": platform.release(),
        "docker": sortie_ou_vide(
            ["docker", "version", "--format", "{{.Server.Version}}"]
        ),
        "charge_hote_avant": charge_de_l_hote,
        "conteneurs_actifs_avant": len(conteneurs_actifs),
    }


def decrire_la_version():
    commit = sortie_ou_vide(["git", "-C", DOSSIER_DU_DEPOT, "rev-parse", "HEAD"])
    arbre_modifie = bool(
        sortie_ou_vide(
            [
                "git",
                "-C",
                DOSSIER_DU_DEPOT,
                "status",
                "--porcelain",
                "--untracked-files=no",
            ]
        )
    )
    version_du_fichier = ""
    chemin_version = os.path.join(DOSSIER_DU_DEPOT, "VERSION")
    if os.path.exists(chemin_version):
        with open(chemin_version) as fichier:
            version_du_fichier = (
                fichier.read().strip().splitlines()[0] if fichier else ""
            )
    return {
        "commit": commit,
        "commit_court": commit[:8],
        "branche": sortie_ou_vide(
            ["git", "-C", DOSSIER_DU_DEPOT, "branch", "--show-current"]
        ),
        "version_fichier": version_du_fichier,
        "arbre_modifie": arbre_modifie,
        "commit_fedow": sortie_ou_vide(
            [
                "git",
                "-C",
                os.path.join(DOSSIER_DU_DEPOT, "..", "Fedow"),
                "rev-parse",
                "--short",
                "HEAD",
            ]
        ),
    }


def lire_la_configuration_de_la_pile():
    """
    La configuration reelle, lue dans les conteneurs (pas dans les intentions).
    / The actual configuration, read from the containers.
    """

    def inspecter(conteneur, format_go):
        return sortie_ou_vide(["docker", "inspect", conteneur, "-f", format_go])

    variables_de_django = inspecter(
        "charge_django", "{{range .Config.Env}}{{println .}}{{end}}"
    )
    variables = {}
    for ligne in variables_de_django.splitlines():
        if "=" in ligne:
            nom, valeur = ligne.split("=", 1)
            variables[nom] = valeur
    nano_cpus = int(inspecter("charge_django", "{{.HostConfig.NanoCpus}}") or 0)
    return {
        "gabarit": os.environ.get("BANC_GABARIT", "production"),
        "cpuset": inspecter("charge_django", "{{.HostConfig.CpusetCpus}}"),
        "cpus_django": round(nano_cpus / 1e9, 2) if nano_cpus else None,
        "ram_django_mo": int(
            int(inspecter("charge_django", "{{.HostConfig.Memory}}") or 0) / 1024 / 1024
        ),
        "ram_postgres_mo": int(
            int(inspecter("charge_postgres", "{{.HostConfig.Memory}}") or 0)
            / 1024
            / 1024
        ),
        "gunicorn_workers": int(variables.get("BANC_GUNICORN_WORKERS", "0") or 0),
        "gunicorn_threads": int(variables.get("BANC_GUNICORN_THREADS", "0") or 0),
        "celery_concurrence": int(variables.get("BANC_CELERY_CONCURRENCY", "0") or 0),
    }


def lire_les_empreintes_des_images():
    empreintes = {}
    for conteneur in [
        "charge_django",
        "charge_postgres",
        "charge_lespass_nginx",
        "charge_fedow",
        "charge_redis",
        "charge_memcached",
    ]:
        empreintes[conteneur] = sortie_ou_vide(
            ["docker", "inspect", conteneur, "-f", "{{.Image}}"]
        )[:19]
    return empreintes


# ---------------------------------------------------------------------------- releves
class Releveur(threading.Thread):
    """
    Toutes les 5 s : CPU et RAM des conteneurs, connexions et verrous Postgres, file Celery.
    / Every 5 s: container CPU/RAM, Postgres connections and locks, Celery queue.
    """

    PAS_S = 5

    def __init__(self):
        super().__init__(daemon=True)
        self.arreter = threading.Event()
        self.debut = time.time()
        self.points = []

    def lire_les_conteneurs(self):
        sortie = sortie_ou_vide(
            ["docker", "stats", "--no-stream", "--format", "{{json .}}"]
        )
        conteneurs = {}
        for ligne in sortie.splitlines():
            try:
                statistique = json.loads(ligne)
            except ValueError:
                continue
            nom = statistique.get("Name", "")
            if not nom.startswith("charge_"):
                continue
            cpu_en_pourcent = float(statistique.get("CPUPerc", "0%").rstrip("%") or 0)
            ram_en_mo = convertir_en_mo(
                statistique.get("MemUsage", "0B / 0B").split("/")[0].strip()
            )
            conteneurs[nom] = {"cpu": cpu_en_pourcent, "ram_mo": ram_en_mo}
        return conteneurs

    def lire_postgres(self):
        requete = (
            "select (select count(*) from pg_stat_activity where datname = current_database()),"
            " (select count(*) from pg_locks where not granted)"
        )
        sortie = sortie_ou_vide(
            [
                "docker",
                "exec",
                "charge_postgres",
                "bash",
                "-c",
                f'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "{requete}"',
            ]
        )
        try:
            connexions, verrous = sortie.split("|")
            return int(connexions), int(verrous)
        except ValueError:
            return None, None

    def lire_la_file_celery(self):
        sortie = sortie_ou_vide(
            ["docker", "exec", "charge_redis", "redis-cli", "LLEN", "celery"]
        )
        return int(sortie) if sortie.isdigit() else None

    def run(self):
        while not self.arreter.is_set():
            instant = time.time()
            conteneurs = self.lire_les_conteneurs()
            connexions, verrous = self.lire_postgres()
            cpu_de_la_pile = 0.0
            for nom in CONTENEURS_DE_LA_PILE_LESPASS:
                cpu_de_la_pile += conteneurs.get(nom, {}).get("cpu", 0.0)
            self.points.append(
                {
                    "temps_s": round(instant - self.debut),
                    "cpu_pile_pct": round(cpu_de_la_pile, 1),
                    "cpu_fedow_pct": conteneurs.get("charge_fedow", {}).get("cpu"),
                    "cpu_generateur_pct": conteneurs.get("charge_locust", {}).get(
                        "cpu"
                    ),
                    "ram_django_mo": conteneurs.get("charge_django", {}).get("ram_mo"),
                    "ram_postgres_mo": conteneurs.get("charge_postgres", {}).get(
                        "ram_mo"
                    ),
                    "connexions_postgres": connexions,
                    "verrous_en_attente": verrous,
                    "file_celery": self.lire_la_file_celery(),
                }
            )
            self.arreter.wait(max(0.5, self.PAS_S - (time.time() - instant)))


def convertir_en_mo(texte):
    """« 1.882GiB » -> 1927. / Converts a docker size to MiB."""
    trouve = re.match(r"([\d.]+)\s*([KMGT]?i?B)", texte)
    if not trouve:
        return None
    valeur = float(trouve.group(1))
    unite = trouve.group(2)
    multiplicateurs = {
        "B": 1 / 1024 / 1024,
        "KiB": 1 / 1024,
        "MiB": 1,
        "GiB": 1024,
        "TiB": 1024 * 1024,
        "kB": 1 / 1024,
        "MB": 1,
        "GB": 1024,
    }
    return round(valeur * multiplicateurs.get(unite, 1))


# ---------------------------------------------------------------------------- locust
def nombre_d_appareils(banc, tireuses_actives, visiteurs):
    terminaux = 0
    for festival in banc["festivals"]:
        for terminal in festival["terminaux"]:
            if (
                terminal["role"] == "vente"
                and festival["points_de_vente"][terminal["point_de_vente"]]["articles"]
            ):
                terminaux += 1
    tireuses = (
        sum(len(festival["tireuses"]) for festival in banc["festivals"])
        if tireuses_actives
        else 0
    )
    return terminaux, tireuses, visiteurs


def nombre_de_terminaux_de_recharge(banc, recharges_par_minute):
    """
    Terminaux « Recharge » qui rechargent pendant la mesure : seulement si
    --recharges-par-minute est positif, et dans les festivals qui ont des cartes locales.
    Meme regle que TERMINAUX_DE_RECHARGE dans locust/locustfile.py.
    / Refill terminals active during the measurement; same rule as the locustfile.
    """
    if recharges_par_minute <= 0:
        return 0
    terminaux_de_recharge = 0
    for festival in banc["festivals"]:
        for terminal in festival["terminaux"]:
            if (
                terminal["role"] == "recharge"
                and festival["cartes_locales"]
                and festival["points_de_vente"][terminal["point_de_vente"]]["recharges"]
            ):
                terminaux_de_recharge += 1
    return terminaux_de_recharge


def lancer_locust(identifiant, options, nombre_total_d_utilisateurs):
    dossier_brut = f"/mnt/bruts/{identifiant}"
    commande = COMPOSE + [
        "run",
        "--rm",
        "--no-deps",
        "--name",
        "charge_locust",
        "-e",
        f"BANC_VENTES_PAR_MINUTE={options.ventes_par_minute}",
        "-e",
        f"BANC_RECHARGES_PAR_MINUTE={options.recharges_par_minute}",
        "-e",
        f"BANC_TIREUSES={1 if options.tireuses else 0}",
        "-e",
        f"BANC_VISITEURS_WEB={options.visiteurs}",
        "-e",
        f"BANC_PAGES_PAR_MINUTE={options.pages_par_minute}",
        "-e",
        f"BANC_ADMINS={options.admins}",
        "-e",
        f"BANC_PAGES_ADMIN_PAR_MINUTE={options.pages_admin_par_minute}",
        "locust",
        "-f",
        "/mnt/locust/locustfile.py",
        "--headless",
        "-u",
        str(nombre_total_d_utilisateurs),
        "-r",
        str(nombre_total_d_utilisateurs),
        "--run-time",
        f"{options.duree}s",
        "--stop-timeout",
        "15",
        "--csv",
        f"{dossier_brut}/locust",
        "--only-summary",
    ]
    os.makedirs(os.path.join(DOSSIER_DU_BANC, "bruts", identifiant), exist_ok=True)
    resultat = subprocess.run(commande, capture_output=True, text=True)
    with open(
        os.path.join(DOSSIER_DU_BANC, "bruts", identifiant, "locust_sortie.txt"), "w"
    ) as fichier:
        fichier.write(resultat.stdout + "\n" + resultat.stderr)
    return resultat.returncode


def attendre_le_generateur_externe(identifiant, options, nombre_total_d_utilisateurs):
    """
    Banc distant : Locust tourne HORS du serveur (scripts/generateur_externe.sh, sur la
    machine du generateur), pour que le trafic arrive d'une vraie IP publique. Ici, on
    attend ses resultats : le script les copie dans bruts/<identifiant>/, puis ecrit le
    fichier « generateur_termine » avec le code de sortie de Locust.
    / Remote bench: Locust runs off the server; wait for its results and exit code file.

    :return: code de sortie de Locust (int), ou 2 si rien n'arrive a temps.
    """
    dossier_brut = os.path.join(DOSSIER_DU_BANC, "bruts", identifiant)
    os.makedirs(dossier_brut, exist_ok=True)
    fichier_de_fin = os.path.join(dossier_brut, "generateur_termine")
    print(
        "Generateur externe : lancer, sur la machine du generateur :\n"
        f"  BANC_RECHARGES_PAR_MINUTE={options.recharges_par_minute} "
        f"bash benchmark/scripts/generateur_externe.sh {identifiant} "
        f"{options.ventes_par_minute} {options.duree} {1 if options.tireuses else 0} "
        f"{options.visiteurs} {options.pages_par_minute} ({nombre_total_d_utilisateurs} appareils)",
        flush=True,
    )
    # La montee des terminaux (connexion progressive) s'ajoute a la duree : 2 h au plus.
    # / Terminal ramp-up comes on top of the duration: 2 h at most.
    limite = time.time() + options.duree + 7200
    while time.time() < limite:
        if os.path.exists(fichier_de_fin):
            with open(fichier_de_fin) as fichier:
                return int(fichier.read().strip() or 2)
        time.sleep(5)
    print("Generateur externe : aucun resultat a temps.", flush=True)
    return 2


def lire_les_statistiques_de_locust(identifiant):
    """Lignes de stats.csv, par (type, nom). / stats.csv rows by (type, name)."""
    chemin = os.path.join(DOSSIER_DU_BANC, "bruts", identifiant, "locust_stats.csv")
    lignes = {}
    with open(chemin, newline="") as fichier:
        for ligne in csv.DictReader(fichier):
            lignes[(ligne["Type"], ligne["Name"])] = ligne
    return lignes


def lire_l_historique_de_locust(identifiant):
    """Historique seconde par seconde (ligne « Aggregated »). / Per-second history."""
    chemin = os.path.join(
        DOSSIER_DU_BANC, "bruts", identifiant, "locust_stats_history.csv"
    )
    points = []
    if not os.path.exists(chemin):
        return points
    with open(chemin, newline="") as fichier:
        for ligne in csv.DictReader(fichier):
            if ligne.get("Name") != "Aggregated":
                continue
            points.append(
                {
                    "horodatage": int(ligne["Timestamp"]),
                    "requetes_par_s": float(ligne["Requests/s"] or 0),
                    "p95_ms": float(ligne["95%"])
                    if ligne["95%"] not in ("N/A", "")
                    else None,
                }
            )
    return points


def scenario_depuis_une_ligne(
    ligne, nom, geste, famille, seuil_p95_ms, debit_vise_par_s, duree_s
):
    if ligne is None:
        return None
    nombre_de_requetes = int(ligne["Request Count"])
    if nombre_de_requetes == 0:
        return None

    def centile(cle):
        valeur = ligne.get(cle)
        return int(float(valeur)) if valeur not in (None, "", "N/A") else None

    erreurs = int(ligne["Failure Count"])
    p95_ms = centile("95%")
    debit_atteint = round(nombre_de_requetes / duree_s, 2)
    pourcentage_d_erreurs = 100.0 * erreurs / nombre_de_requetes
    tient = True
    if seuil_p95_ms is not None and p95_ms is not None and p95_ms > seuil_p95_ms:
        tient = False
    if pourcentage_d_erreurs > SEUIL_ERREURS_POURCENT:
        tient = False
    if debit_vise_par_s and debit_atteint < 0.9 * debit_vise_par_s:
        tient = False
    return {
        "nom": nom,
        "geste": geste,
        "famille": famille,
        "debit_vise_par_s": round(debit_vise_par_s, 2) if debit_vise_par_s else None,
        "debit_atteint_par_s": debit_atteint,
        "requetes": nombre_de_requetes,
        "erreurs": erreurs,
        "p50_ms": centile("50%"),
        "p95_ms": p95_ms,
        "p99_ms": centile("99%"),
        "max_ms": centile("Max Response Time"),
        "seuil_p95_ms": seuil_p95_ms,
        "tient": tient,
    }


def construire_les_scenarios(
    statistiques, options, terminaux, tireuses, terminaux_de_recharge
):
    duree = options.duree
    debit_vise_des_ventes = terminaux * options.ventes_par_minute / 60.0
    debit_vise_des_recharges = terminaux_de_recharge * options.recharges_par_minute / 60.0
    definitions = [
        (
            ("VENTE", "vente complete"),
            "S1 caisse — vente complete",
            "geste complet (3 requetes)",
            "caisse",
            SEUIL_CAISSE_P95_MS,
            debit_vise_des_ventes,
        ),
        (
            ("POST", "caisse payer (nfc)"),
            "S1 caisse — payer NFC",
            "POST /laboutik/paiement/payer/ (NFC)",
            "caisse",
            SEUIL_CAISSE_P95_MS,
            None,
        ),
        (
            ("POST", "caisse payer (espece)"),
            "S1 caisse — payer especes",
            "POST /laboutik/paiement/payer/ (especes)",
            "caisse",
            SEUIL_CAISSE_P95_MS,
            None,
        ),
        (
            ("POST", "caisse moyens de paiement"),
            "S1 caisse — moyens de paiement",
            "POST /laboutik/paiement/moyens_paiement/",
            "caisse",
            SEUIL_CAISSE_P95_MS,
            None,
        ),
        (
            ("GET", "caisse lecture NFC"),
            "S1 caisse — ecran de lecture NFC",
            "GET /laboutik/paiement/lire_nfc/",
            "caisse",
            SEUIL_CAISSE_P95_MS,
            None,
        ),
        (
            ("RECHARGE", "recharge complete"),
            "S1 caisse — recharge complete",
            "geste complet (2 requetes, CB ou especes)",
            "caisse",
            SEUIL_CAISSE_P95_MS,
            debit_vise_des_recharges,
        ),
        (
            ("POST", "recharge payer (carte_bancaire)"),
            "S1 caisse — recharge payee en CB",
            "POST /laboutik/paiement/payer/ (recharge, carte bancaire)",
            "caisse",
            SEUIL_CAISSE_P95_MS,
            None,
        ),
        (
            ("POST", "recharge payer (espece)"),
            "S1 caisse — recharge payee en especes",
            "POST /laboutik/paiement/payer/ (recharge, especes)",
            "caisse",
            SEUIL_CAISSE_P95_MS,
            None,
        ),
        (
            ("POST", "tireuse authorize"),
            "S5 tireuses — authorize",
            "POST authorize (delai du Pi : 4 s)",
            "tireuse",
            SEUIL_CAISSE_P95_MS,
            None,
        ),
        (
            ("POST", "tireuse pour_update"),
            "S5 tireuses — pour_update",
            "POST event pour_update (delai du Pi : 1 s)",
            "tireuse",
            SEUIL_CAISSE_P95_MS,
            tireuses * 0.65 if tireuses else None,
        ),
        (
            ("POST", "tireuse pour_end"),
            "S5 tireuses — pour_end",
            "POST event pour_end (debit)",
            "tireuse",
            SEUIL_CAISSE_P95_MS,
            None,
        ),
        (
            ("ECRAN", "tireuse ecran (pour_update)"),
            "S5 tireuses — ecran (WebSocket)",
            "envoi du pour_update → message sur l'ecran du kiosk",
            "tireuse",
            SEUIL_CAISSE_P95_MS,
            None,
        ),
        (
            ("GET", "web accueil"),
            "S6 web — accueil d'un lieu",
            "GET /",
            "web",
            SEUIL_WEB_P95_MS,
            None,
        ),
        (
            ("GET", "web agenda"),
            "S6 web — agenda",
            "GET /event/",
            "web",
            SEUIL_WEB_P95_MS,
            None,
        ),
        (
            ("GET", "web robots.txt"),
            "S6 web — robots.txt",
            "GET /robots.txt (cache nginx)",
            "web",
            SEUIL_WEB_P95_MS,
            None,
        ),
        (
            ("GET", "web sitemap.xml"),
            "S6 web — sitemap.xml",
            "GET /sitemap.xml (cache nginx)",
            "web",
            SEUIL_WEB_P95_MS,
            None,
        ),
        # S9 admin : mesure, sans seuil (None) tant que le mainteneur n'en a pas fixe.
        # Sans seuil, la ligne s'affiche mais ne compte pas dans « tout tient ».
        # / S9 admin: measured, no threshold yet, so it does not affect the verdict.
        (
            ("GET", "admin tableau de bord"),
            "S9 admin — tableau de bord",
            "GET /admin/ (chiffre d'affaires de trois journees)",
            "admin",
            None,
            None,
        ),
        (
            ("GET", "admin rapport temps reel"),
            "S9 admin — rapport temps reel",
            "GET /admin/comptabilite/cloturecaisse/rapport-temps-reel/",
            "admin",
            None,
            None,
        ),
        (
            ("GET", "admin liste des ventes"),
            "S9 admin — liste des ventes",
            "GET /admin/BaseBillet/vente/",
            "admin",
            None,
            None,
        ),
    ]
    scenarios = []
    for cle, nom, geste, famille, seuil, debit_vise in definitions:
        scenario = scenario_depuis_une_ligne(
            statistiques.get(cle), nom, geste, famille, seuil, debit_vise, duree
        )
        if scenario:
            scenarios.append(scenario)
    return scenarios


def decrire_les_issues(statistiques):
    """« vente nfc fed : succes » -> nombre. / Outcome counts."""
    issues = []
    for (type_de_ligne, nom), ligne in sorted(statistiques.items()):
        if type_de_ligne == "ISSUE":
            issues.append(f"{nom} : {ligne['Request Count']}")
    return issues


# ---------------------------------------------------------------------------- controles
def controler(banc, heure_de_debut):
    # Les processus tues sont comptes AVANT les controles : seule la mesure compte.
    # / Killed processes are counted BEFORE the checks: only the measurement counts.
    journaux_django = sortie_ou_vide(
        ["docker", "logs", "--since", heure_de_debut, "charge_django"]
    )
    # Supervisor ecrit « terminated by SIGKILL » (Celery, Daphne) ; Gunicorn ecrit
    # « was sent SIGKILL » pour un de ses workers.
    # / Supervisor and Gunicorn word a SIGKILL differently.
    processus_tues = journaux_django.count(
        "terminated by SIGKILL"
    ) + journaux_django.count("was sent SIGKILL")

    image_de_django = sortie_ou_vide(
        ["docker", "inspect", "-f", "{{.Config.Image}}", "charge_django"]
    ).strip()

    controles = []
    for festival in banc["festivals"]:
        schema = festival["schema"]
        for commande, nom in [
            (f"verify_integrity --schema {schema}", f"verify_integrity {schema}"),
            (
                f"verify_transactions --tenant {schema}",
                f"verify_transactions {schema} (lecture seule)",
            ),
        ]:
            # Conteneur Django jetable : le controle a sa propre RAM. Lance dans
            # charge_django, il s'ajouterait aux workers deja au plafond et serait tue.
            # Meme image, memes volumes, meme .env.banc que charge_django, mais sans son
            # IP fixe (`docker compose run` la reprendrait : « Address already in use »).
            # / Throwaway Django container: own RAM, same image and volumes, no fixed IP.
            resultat = subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--network",
                    "charge_banc",
                    "--env-file",
                    os.path.join(DOSSIER_DU_BANC, ".env.banc"),
                    "--volumes-from",
                    "charge_django",
                    "--memory",
                    "1g",
                    "--entrypoint",
                    "bash",
                    image_de_django,
                    "-c",
                    f"cd /DjangoFiles && /home/tibillet/.local/bin/poetry run python manage.py {commande}",
                ],
                capture_output=True,
                text=True,
            )
            texte_de_sortie = resultat.stdout + resultat.stderr
            sortie = texte_de_sortie.strip().splitlines()
            # verify_transactions sort avec le code 0 meme quand il trouve des erreurs : on
            # lit aussi sa ligne « Resultat : N erreur(s) ».
            # / verify_transactions exits 0 even with errors: also read its result line.
            erreurs_annoncees = re.search(
                r"Resultat : ([1-9]\d*) erreur", texte_de_sortie
            )
            lignes_d_erreur = [
                ligne.strip()
                for ligne in sortie
                if "ERROR" in ligne or "ERREUR" in ligne
            ]
            controles.append(
                {
                    "nom": nom,
                    "reussi": resultat.returncode == 0 and erreurs_annoncees is None,
                    "detail": " | ".join((lignes_d_erreur or sortie[-3:])[:3])[:500],
                }
            )

    controles.append(
        {
            "nom": "aucun processus tue par manque de memoire (SIGKILL)",
            "reussi": processus_tues == 0,
            "detail": f"{processus_tues} processus tue(s) dans charge_django pendant la mesure",
        }
    )
    return controles, processus_tues


def lire_les_taches_planifiees(heure_de_debut):
    journaux = sortie_ou_vide(
        ["docker", "logs", "--since", heure_de_debut, "charge_django"]
    )
    taches = []
    for ligne in journaux.splitlines():
        trouve = re.search(r"Sending due task (\S+) \(([^)]+)\)", ligne)
        if trouve:
            taches.append({"nom": trouve.group(2), "heure": ligne[:19]})
    return taches


def ram_moyenne_d_un_worker_gunicorn():
    sortie = sortie_ou_vide(
        [
            "docker",
            "exec",
            "charge_django",
            "bash",
            "-c",
            "ps -eo rss,args | grep 'gunicorn TiBillet.wsgi' | grep -v grep",
        ]
    )
    tailles = []
    for ligne in sortie.splitlines():
        morceaux = ligne.split()
        if morceaux and morceaux[0].isdigit():
            tailles.append(int(morceaux[0]) / 1024)
    if len(tailles) > 1:
        tailles = sorted(tailles)[1:] if len(tailles) > 2 else tailles
    return round(sum(tailles) / len(tailles)) if tailles else None


# ---------------------------------------------------------------------------- comparaison
def trouver_la_relance_precedente(resultat):
    dossier = os.path.join(DOSSIER_DU_BANC, "resultats")
    candidats = []
    for nom_de_fichier in sorted(os.listdir(dossier)):
        if not nom_de_fichier.endswith(".json") or nom_de_fichier.startswith(
            resultat["identifiant"]
        ):
            continue
        with open(os.path.join(dossier, nom_de_fichier)) as fichier:
            ancien = json.load(fichier)
        meme_machine = (
            ancien.get("machine", {}).get("nom") == resultat["machine"]["nom"]
        )
        meme_instantane = (
            ancien.get("comparabilite", {}).get("instantane_echelle")
            == resultat["comparabilite"]["instantane_echelle"]
        )
        memes_scenarios = (
            ancien.get("comparabilite", {}).get("version_scenarios")
            == VERSION_DES_SCENARIOS
        )
        # Meme nombre de workers, meme RAM et meme quota CPU pour Django.
        # / Same workers, same RAM and same CPU quota for Django.
        ancienne_configuration = ancien.get("configuration", {})
        meme_configuration = True
        for cle in ["gunicorn_workers", "ram_django_mo", "cpus_django"]:
            if ancienne_configuration.get(cle) != resultat["configuration"][cle]:
                meme_configuration = False
        if meme_machine and meme_instantane and memes_scenarios and meme_configuration:
            candidats.append(ancien)
    return candidats[-1] if candidats else None


def comparer(resultat, precedent):
    if precedent is None:
        return {"precedent": None, "ecarts": []}
    anciens_scenarios = {
        scenario["nom"]: scenario for scenario in precedent.get("scenarios", [])
    }
    ecarts = []
    for scenario in resultat["scenarios"]:
        ancien = anciens_scenarios.get(scenario["nom"])
        if not ancien:
            continue
        for indicateur, sens in [("p95_ms", 1), ("debit_atteint_par_s", -1)]:
            avant = ancien.get(indicateur)
            apres = scenario.get(indicateur)
            if not avant or apres is None:
                continue
            ecart_pct = round(100.0 * (apres - avant) / avant, 1)
            seuil = (
                DEGRADATION_P95_POURCENT
                if indicateur == "p95_ms"
                else DEGRADATION_DEBIT_POURCENT
            )
            degradation = (sens * ecart_pct) > seuil
            ecarts.append(
                {
                    "scenario": scenario["nom"],
                    "indicateur": indicateur,
                    "avant": avant,
                    "apres": apres,
                    "ecart_pct": ecart_pct,
                    "degradation": degradation,
                }
            )
    return {"precedent": precedent["identifiant"], "ecarts": ecarts}


# ---------------------------------------------------------------------------- principal
def main():
    analyseur = argparse.ArgumentParser(description="Une mesure du banc de charge.")
    analyseur.add_argument(
        "--duree",
        type=int,
        default=600,
        help="Duree de la charge, en secondes (defaut 600).",
    )
    analyseur.add_argument(
        "--ventes-par-minute",
        type=float,
        default=2.0,
        help="Ventes par minute et par terminal (C2 = 2).",
    )
    analyseur.add_argument(
        "--sans-tireuses",
        dest="tireuses",
        action="store_false",
        help="Ne pas faire servir les tireuses.",
    )
    analyseur.add_argument(
        "--visiteurs", type=int, default=20, help="Visiteurs web anonymes."
    )
    analyseur.add_argument(
        "--recharges-par-minute",
        type=float,
        default=0.0,
        help="Recharges par minute et par terminal de recharge (0 = aucune pendant la mesure).",
    )
    analyseur.add_argument(
        "--pages-par-minute",
        type=float,
        default=6.0,
        help="Pages par minute et par visiteur.",
    )
    analyseur.add_argument(
        "--admins",
        type=int,
        default=0,
        help="Gestionnaires connectes a l'admin (S9). 0 par defaut : S9 coupe, mesure "
        "comparable aux relances d'avant S9.",
    )
    analyseur.add_argument(
        "--pages-admin-par-minute",
        type=float,
        default=2.0,
        help="Pages d'admin par minute et par gestionnaire (S9).",
    )
    analyseur.add_argument(
        "--accepter-turbo",
        action="store_true",
        help="Mesurer turbo actif (resultat non comparable).",
    )
    analyseur.add_argument(
        "--sans-rechargement",
        action="store_true",
        help="Ne pas recharger l'instantane avant (mise au point).",
    )
    analyseur.add_argument(
        "--profiler",
        action="store_true",
        help="Profil py-spy des workers Gunicorn pendant la charge (flamegraph SVG).",
    )
    analyseur.add_argument(
        "--generateur-externe",
        action="store_true",
        help="Banc distant : ne lance pas Locust, attend ses resultats (scripts/generateur_externe.sh).",
    )
    analyseur.add_argument("--type", default="bench", help="bench ou complet.")
    options = analyseur.parse_args()
    # Le generateur externe (scripts/generateur_externe.sh) ne connait pas S9 : il ne
    # lancerait pas les gestionnaires, et le nombre d'appareils attendu serait faux.
    # / The external generator does not know S9.
    if options.generateur_externe and options.admins:
        analyseur.error("--admins ne marche pas encore avec --generateur-externe.")

    turbo_coupe = lire_l_etat_du_turbo()
    if turbo_coupe is False and not options.accepter_turbo:
        print(
            "Refus : le turbo est actif. Lancer « make turbo-off » (ou --accepter-turbo, resultat non comparable)."
        )
        return 2

    if not options.sans_rechargement:
        subprocess.run(
            ["bash", os.path.join(DOSSIER_DU_BANC, "scripts", "banc.sh"), "recharger"],
            check=True,
        )

    with open(
        os.path.join(DOSSIER_DU_BANC, "instantanes", "en_cours", "banc.json")
    ) as fichier:
        banc = json.load(fichier)
    # Un gestionnaire par festival au plus : deux gestionnaires du meme festival
    # partageraient le meme compte et liraient le code de l'autre dans mailpit.
    # / At most one manager per festival: two would share the account and its codes.
    if options.admins > len(banc["festivals"]):
        analyseur.error(
            f"--admins {options.admins} : le banc n'a que {len(banc['festivals'])} "
            "festivals (un gestionnaire par festival au plus)."
        )
    fiche_de_l_instantane = {}
    chemin_fiche = os.path.join(
        DOSSIER_DU_BANC, "instantanes", "dernier", "instantane.json"
    )
    if os.path.exists(chemin_fiche):
        with open(chemin_fiche) as fichier:
            fiche_de_l_instantane = json.load(fichier)

    maintenant = datetime.datetime.now().astimezone()
    version = decrire_la_version()
    identifiant = f"{maintenant.strftime('%Y-%m-%d-%H%M')}-{version['commit_court']}"
    machine = decrire_la_machine()
    configuration = lire_la_configuration_de_la_pile()
    terminaux, tireuses, visiteurs = nombre_d_appareils(
        banc, options.tireuses, options.visiteurs
    )
    terminaux_de_recharge = nombre_de_terminaux_de_recharge(
        banc, options.recharges_par_minute
    )
    configuration["echelle"] = {
        "festivals": len(banc["festivals"]),
        "terminaux_de_vente": terminaux,
        "tireuses": tireuses,
        "visiteurs_web": visiteurs,
        "cartes": sum(
            len(f["cartes_fed"]) + len(f["cartes_locales"]) for f in banc["festivals"]
        ),
        "ventes_par_minute_et_par_terminal": options.ventes_par_minute,
        "terminaux_de_recharge": terminaux_de_recharge,
        "recharges_par_minute_et_par_terminal": options.recharges_par_minute,
        "sans_ancien_fedow": banc.get("sans_ancien_fedow", False),
        "gestionnaires_admin": options.admins,
        "pages_admin_par_minute_et_par_gestionnaire": options.pages_admin_par_minute,
    }
    print(
        f"Mesure {identifiant} : {terminaux} terminaux, {terminaux_de_recharge} terminaux de recharge, "
        f"{tireuses} tireuses, {visiteurs} visiteurs, {options.admins} gestionnaires, "
        f"{options.duree} s"
    )

    heure_de_debut = maintenant.isoformat(timespec="seconds")
    debut = time.time()
    releveur = Releveur()
    releveur.start()

    # Profil py-spy (option --profiler) : il commence apres 60 s de montee en charge et
    # s'arrete 60 s avant la fin, pour ne profiler que le regime etabli.
    # / Optional py-spy profile of the steady state only.
    profileur = None
    chemin_du_profil = os.path.join("bruts", identifiant, "profil_gunicorn.svg")
    if options.profiler:
        duree_du_profil_s = max(30, options.duree - 120)
        profileur = subprocess.Popen(
            [
                "bash",
                os.path.join(DOSSIER_DU_BANC, "scripts", "banc.sh"),
                "profiler",
                "60",
                str(duree_du_profil_s),
                chemin_du_profil,
            ]
        )

    if options.generateur_externe:
        code_de_locust = attendre_le_generateur_externe(
            identifiant,
            options,
            terminaux + terminaux_de_recharge + tireuses + visiteurs + options.admins,
        )
    else:
        code_de_locust = lancer_locust(
            identifiant,
            options,
            terminaux + terminaux_de_recharge + tireuses + visiteurs + options.admins,
        )
    if profileur is not None:
        profileur.wait(timeout=600)
    releveur.arreter.set()
    releveur.join(timeout=15)
    duree_totale = round(time.time() - debut)

    statistiques = lire_les_statistiques_de_locust(identifiant)
    scenarios = construire_les_scenarios(
        statistiques, options, terminaux, tireuses, terminaux_de_recharge
    )
    controles, processus_tues = controler(banc, heure_de_debut)
    if code_de_locust not in (0, 1):
        controles.append(
            {
                "nom": "Locust termine",
                "reussi": False,
                "detail": f"code de sortie {code_de_locust}",
            }
        )

    # Series : historique de Locust (debit, p95) aligne sur les releves de 5 s.
    # / Series: Locust history aligned on the 5 s samples.
    historique = lire_l_historique_de_locust(identifiant)
    debut_de_l_historique = historique[0]["horodatage"] if historique else 0
    series = {
        key: []
        for key in [
            "temps_s",
            "requetes_par_s",
            "p95_ms",
            "cpu_pile_pct",
            "ram_django_mo",
            "ram_postgres_mo",
            "connexions_postgres",
            "file_celery",
            "verrous_en_attente",
        ]
    }
    series["pas_s"] = Releveur.PAS_S
    for point in releveur.points:
        series["temps_s"].append(point["temps_s"])
        for cle in [
            "cpu_pile_pct",
            "ram_django_mo",
            "ram_postgres_mo",
            "connexions_postgres",
            "file_celery",
            "verrous_en_attente",
        ]:
            series[cle].append(point[cle])
        historique_proche = [
            h
            for h in historique
            if abs((h["horodatage"] - debut_de_l_historique) - point["temps_s"]) <= 2
        ]
        series["requetes_par_s"].append(
            historique_proche[-1]["requetes_par_s"] if historique_proche else None
        )
        series["p95_ms"].append(
            historique_proche[-1]["p95_ms"] if historique_proche else None
        )

    def maximum(cle):
        valeurs = [
            point[cle] for point in releveur.points if point.get(cle) is not None
        ]
        return max(valeurs) if valeurs else None

    cpu_generateur_max = maximum("cpu_generateur_pct")
    remarques = []
    if options.profiler:
        remarques.append(
            f"Mesure profilee par py-spy (leger surcout) : flamegraph dans benchmark/{chemin_du_profil}."
        )
    if turbo_coupe is not True:
        remarques.append(
            "Turbo ACTIF pendant la mesure : resultat NON comparable aux relances turbo coupe."
        )
    if cpu_generateur_max and cpu_generateur_max > 80:
        remarques.append(
            f"Le generateur a depasse 80 % de CPU ({cpu_generateur_max} %) : la mesure peut etre faussee."
        )
    remarques.append(
        "Issues des gestes : " + " ; ".join(decrire_les_issues(statistiques))
    )
    remarques.append(
        "Scenarios de cette version : S1 caisse, S5 tireuses, S6 web anonyme, S9 admin (si --admins). "
        "Pas encore : S2 WebSockets, "
        "S3 bornes, S4 scans, S7 achat de billet, S8 recharge en ligne pendant la mesure."
    )
    remarques.append(
        "Controles pas encore ecrits : chaine HMAC des LigneArticle, rapprochement des soldes et des debits "
        "de l'ancien Fedow (SPEC §9)."
    )

    scenarios_avec_seuil = [s for s in scenarios if s.get("seuil_p95_ms")]
    tous_les_scenarios_tiennent = all(s["tient"] for s in scenarios_avec_seuil)
    tous_les_controles_passent = all(c["reussi"] for c in controles)
    resultat = {
        "format": 1,
        "identifiant": identifiant,
        "date": heure_de_debut,
        "duree_s": duree_totale,
        "type": options.type,
        "version": version,
        "machine": machine,
        "configuration": configuration,
        "comparabilite": {
            "instantane": fiche_de_l_instantane.get("identifiant"),
            "instantane_echelle": (
                fiche_de_l_instantane.get("identifiant") or ""
            ).split("-")[-1],
            "version_scenarios": VERSION_DES_SCENARIOS,
            "images": lire_les_empreintes_des_images(),
            "migrations_appliquees": [],
        },
        "taches_planifiees": lire_les_taches_planifiees(heure_de_debut),
        "seuils": {
            "caisse_p95_ms": SEUIL_CAISSE_P95_MS,
            "web_p95_ms": SEUIL_WEB_P95_MS,
            "erreurs_max_pct": SEUIL_ERREURS_POURCENT,
        },
        "scenarios": scenarios,
        "series": series,
        "ressources": {
            "ram_par_worker_mo": ram_moyenne_d_un_worker_gunicorn(),
            "cpu_pile_max_pct": maximum("cpu_pile_pct"),
            "ram_django_max_mo": maximum("ram_django_mo"),
            "ram_postgres_max_mo": maximum("ram_postgres_mo"),
            "connexions_postgres_max": maximum("connexions_postgres"),
            "file_celery_max": maximum("file_celery"),
            "cpu_fedow_max_pct": maximum("cpu_fedow_pct"),
            "cpu_generateur_max_pct": cpu_generateur_max,
            "oom": processus_tues,
        },
        "controles": controles,
        "remarques": remarques,
    }
    precedent = trouver_la_relance_precedente(resultat)
    resultat["comparaison"] = comparer(resultat, precedent)
    degradation = any(e["degradation"] for e in resultat["comparaison"]["ecarts"])
    if tous_les_scenarios_tiennent and tous_les_controles_passent:
        resume = f"Le gabarit « {configuration['gabarit']} » tient {options.ventes_par_minute} ventes/min/terminal."
    else:
        en_echec = [s["nom"] for s in scenarios_avec_seuil if not s["tient"]] + [
            c["nom"] for c in controles if not c["reussi"]
        ]
        resume = (
            f"Le gabarit « {configuration['gabarit']} » ne tient pas : "
            + ", ".join(en_echec[:6])
        )
    resultat["verdict"] = {
        "tient": tous_les_scenarios_tiennent and tous_les_controles_passent,
        "degradation": degradation,
        "resume": resume,
    }

    chemin_du_resultat = os.path.join(
        DOSSIER_DU_BANC, "resultats", f"{identifiant}.json"
    )
    with open(chemin_du_resultat, "w", encoding="utf-8") as fichier:
        json.dump(resultat, fichier, indent=1, ensure_ascii=False)
    print(f"Resultat : {chemin_du_resultat}")
    print(resume)

    subprocess.run(
        [
            sys.executable,
            os.path.join(DOSSIER_DU_BANC, "scripts", "rendre_comptes_rendus.py"),
        ],
        check=False,
    )
    print(
        f"Compte rendu : {os.path.join(DOSSIER_DU_BANC, 'comptes-rendus', identifiant + '.html')}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
