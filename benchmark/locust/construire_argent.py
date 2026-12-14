"""
Temps 2 des fixtures : l'argent des cartes, par les VRAIS parcours (decision M9).
/ Fixtures step 2: money on the cards, through the REAL journeys.

LOCALISATION : benchmark/locust/construire_argent.py (lance dans le conteneur charge_locust)

- Cartes FED (liees a une personne) : connexion par code, puis recharge en ligne sur
  /my_account -> session creee par l'ancien Fedow sur le faux Stripe -> paiement ->
  webhook signe -> FED credite par l'ancien Fedow.
- Cartes locales (anonymes) : recharge en especes sur un terminal « Recharge » de la caisse
  LaBoutik -> monnaie locale (TLF) creditee dans fedow_core.
- Banc sans ancien Fedow (banc.json : « sans_ancien_fedow ») : toutes les cartes sont
  locales. Chacune recoit une recharge de MONTANT_D_UNE_RECHARGE_LOCALE_SANS_FEDOW, payee
  une fois sur deux en carte bancaire, une fois sur deux en especes.

Ce temps est lui-meme une premiere mesure (campagne KF0, SPEC §11) : la duree de chaque
recharge est notee. A la fin, il ecrit `argent.json` a cote de banc.json : le solde de
depart de chaque carte, que les controles comparent apres une campagne.
/ Also a first measurement (KF0). Writes argent.json: each card's starting balance.

Lancement : benchmark/scripts/banc.sh argent
"""

import concurrent.futures
import json
import os
import random
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import commun  # noqa: E402

# Montant d'une recharge FED en ligne, et nombre de recharges menees en parallele.
# / Amount of one online FED refill, and how many run in parallel.
MONTANT_D_UNE_RECHARGE_FED = int(os.environ.get("BANC_RECHARGE_FED_CENTIMES", "10000"))
NOMBRE_DE_RECHARGES_EN_PARALLELE = int(
    os.environ.get("BANC_RECHARGES_EN_PARALLELE", "6")
)

# Banc sans ancien Fedow : montant de la recharge locale de chaque carte. Il remplace le
# FED de 100 EUR des cartes FED : la mesure doit vendre sans tomber sur des cartes vides.
# / Without the old Fedow: each card's local refill amount (replaces the 100 EUR FED).
MONTANT_D_UNE_RECHARGE_LOCALE_SANS_FEDOW = int(
    os.environ.get("BANC_RECHARGE_LOCALE_CENTIMES", "10000")
)


class SessionDuBanc(requests.Session):
    """
    Session requests qui accepte (et ignore) l'argument `name` des clients Locust :
    commun.py sert aux deux.
    / requests session ignoring Locust's `name` argument.
    """

    def request(self, method, url, name=None, **arguments):
        arguments.setdefault("timeout", 60)
        return super().request(method, url, **arguments)


def recharger_une_carte_fed(adresse_du_lieu, carte, numero):
    session = commun.preparer_une_session(
        SessionDuBanc(), commun.ip_d_un_appareil(10000 + numero)
    )
    debut = time.time()
    try:
        commun.se_connecter_par_code(session, adresse_du_lieu, carte["email"])
        commun.recharger_en_ligne(session, adresse_du_lieu, MONTANT_D_UNE_RECHARGE_FED)
        return carte["tag"], MONTANT_D_UNE_RECHARGE_FED, time.time() - debut, None
    except Exception as erreur:
        return carte["tag"], 0, time.time() - debut, str(erreur)


def panier_d_une_recharge(articles_de_recharge, montant_vise_en_centimes):
    """
    Panier d'une recharge d'environ `montant_vise_en_centimes` : l'article de recharge le
    plus gros, repete autant de fois qu'il faut.
    / Refill cart: the biggest refill article, repeated up to the target amount.
    """
    plus_gros_article = max(articles_de_recharge, key=lambda article: article["centimes"])
    nombre_d_articles = max(1, montant_vise_en_centimes // plus_gros_article["centimes"])
    return [plus_gros_article] * nombre_d_articles


def recharger_les_cartes_locales(festival, sans_ancien_fedow):
    """
    Recharges sur un terminal « Recharge » du festival, une carte apres l'autre (un
    caissier).
    - Banc habituel : en especes, d'un des articles de recharge du point de vente.
    - Banc sans ancien Fedow : MONTANT_D_UNE_RECHARGE_LOCALE_SANS_FEDOW par carte, payee
      une fois sur deux en carte bancaire, une fois sur deux en especes.
    / Refills on a "Recharge" terminal, one card after another.
    """
    soldes_locaux = {}
    durees = []
    erreurs = []
    terminaux_de_recharge = [
        t for t in festival["terminaux"] if t["role"] == "recharge"
    ]
    if not terminaux_de_recharge or not festival["cartes_locales"]:
        return soldes_locaux, durees, erreurs

    terminal = terminaux_de_recharge[0]
    articles_de_recharge = festival["points_de_vente"][terminal["point_de_vente"]][
        "recharges"
    ]
    session = commun.preparer_une_session(
        SessionDuBanc(), commun.ip_d_un_appareil(5000)
    )
    caisse = commun.CaisseConnectee(session, f"https://{festival['domaine']}", terminal)
    caisse.ouvrir()
    for index_de_la_carte, tag_de_la_carte in enumerate(festival["cartes_locales"]):
        if sans_ancien_fedow:
            panier = panier_d_une_recharge(
                articles_de_recharge, MONTANT_D_UNE_RECHARGE_LOCALE_SANS_FEDOW
            )
            if index_de_la_carte % 2 == 0:
                moyen_de_paiement = "carte_bancaire"
            else:
                moyen_de_paiement = "espece"
        else:
            panier = [random.choice(articles_de_recharge)]
            moyen_de_paiement = "espece"
        debut = time.time()
        resultat = caisse.vendre(panier, moyen_de_paiement, tag_de_la_carte)
        durees.append(time.time() - debut)
        if resultat == "succes":
            montant_du_panier = sum(article["centimes"] for article in panier)
            soldes_locaux[tag_de_la_carte] = (
                soldes_locaux.get(tag_de_la_carte, 0) + montant_du_panier
            )
        else:
            erreurs.append(f"{tag_de_la_carte} : {resultat}")
    return soldes_locaux, durees, erreurs


def main():
    banc = commun.lire_banc_json()
    soldes_de_depart = {}
    rapport = {"recharges_fed": {}, "recharges_locales": {}}

    for festival in banc["festivals"]:
        adresse_du_lieu = f"https://{festival['domaine']}"

        # 1. Les cartes FED, en parallele (plusieurs personnes a la fois).
        # / 1. FED cards, in parallel.
        debut = time.time()
        durees = []
        erreurs = []
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=NOMBRE_DE_RECHARGES_EN_PARALLELE
        ) as executeur:
            travaux = []
            for numero, carte in enumerate(festival["cartes_fed"]):
                travaux.append(
                    executeur.submit(
                        recharger_une_carte_fed, adresse_du_lieu, carte, numero
                    )
                )
            for travail in concurrent.futures.as_completed(travaux):
                tag, montant, duree, erreur = travail.result()
                durees.append(duree)
                if erreur:
                    erreurs.append(f"{tag} : {erreur}")
                else:
                    soldes_de_depart.setdefault(tag, {"fed": 0, "local": 0})["fed"] += (
                        montant
                    )
        rapport["recharges_fed"][festival["schema"]] = resumer(
            durees, erreurs, time.time() - debut
        )
        print(
            f"{festival['schema']} : recharges FED {rapport['recharges_fed'][festival['schema']]}",
            flush=True,
        )

        # 2. Les cartes locales, sur un terminal de recharge.
        # / 2. Local cards, on a refill terminal.
        debut = time.time()
        soldes_locaux, durees_locales, erreurs_locales = recharger_les_cartes_locales(
            festival, banc.get("sans_ancien_fedow", False)
        )
        for tag, montant in soldes_locaux.items():
            soldes_de_depart.setdefault(tag, {"fed": 0, "local": 0})["local"] += montant
        rapport["recharges_locales"][festival["schema"]] = resumer(
            durees_locales, erreurs_locales, time.time() - debut
        )
        print(
            f"{festival['schema']} : recharges locales {rapport['recharges_locales'][festival['schema']]}",
            flush=True,
        )

    chemin_de_sortie = os.path.join(
        os.path.dirname(commun.CHEMIN_DE_BANC_JSON), "argent.json"
    )
    with open(chemin_de_sortie, "w", encoding="utf-8") as fichier:
        json.dump(
            {"soldes_de_depart": soldes_de_depart, "rapport": rapport},
            fichier,
            indent=1,
        )
    print(f"argent.json ecrit : {chemin_de_sortie}", flush=True)

    nombre_d_erreurs = sum(
        len(r["erreurs"])
        for r in list(rapport["recharges_fed"].values())
        + list(rapport["recharges_locales"].values())
    )
    return 1 if nombre_d_erreurs else 0


def resumer(durees, erreurs, duree_totale):
    """Nombre, temps median et 95e centile, erreurs. / Count, median and p95, errors."""
    durees_triees = sorted(durees)
    if durees_triees:
        mediane = durees_triees[len(durees_triees) // 2]
        centile_95 = durees_triees[
            min(len(durees_triees) - 1, int(len(durees_triees) * 0.95))
        ]
    else:
        mediane = centile_95 = 0
    return {
        "nombre": len(durees),
        "duree_totale_s": round(duree_totale, 1),
        "mediane_s": round(mediane, 2),
        "p95_s": round(centile_95, 2),
        "erreurs": erreurs[:20],
        "nombre_d_erreurs": len(erreurs),
    }


if __name__ == "__main__":
    sys.exit(main())
