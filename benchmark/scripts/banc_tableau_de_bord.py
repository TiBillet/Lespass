"""
Banc rapide du tableau de bord de l'admin, à volume de festival.
/ Quick dashboard bench, at festival volume.

LOCALISATION : benchmark/scripts/banc_tableau_de_bord.py
Fiche : TECH_DOC/SESSIONS/POSTGRES/CHANTIER-03-psycopg-binaire.md

CE QUE FAIT LE SCRIPT :
1. Mesure le tableau de bord sur la base telle qu'elle est (3 essais).
2. Ouvre une transaction. Y copie de vraies ventes réglées du lieu (articles et
   règlements compris) : VENTES_PAR_MINUTE × 60 × HEURES_DE_SOIREE ventes par journée,
   sur chacune des trois journées de service du tableau de bord.
3. Mesure le tableau de bord (3 essais) : temps total, temps SQL, nombre de requêtes.
4. Annule la transaction : rien ne reste en base.
/ Measures the dashboard, copies real sales inside a transaction, measures again,
then rolls everything back.

À LANCER DANS UN CONTENEUR QUI MONTE LE CODE À MESURER, jamais sur la prod :
    docker exec -i <conteneur> bash -c 'cd /DjangoFiles && python manage.py shell' \\
        < benchmark/scripts/banc_tableau_de_bord.py

Le pilote psycopg utilisé est affiché en tête (`python` ou `binary`). Pour comparer,
lancer le script deux fois, avec et sans psycopg-binary (voir la fiche).
/ The psycopg driver in use is printed first; run twice to compare.

ATTENTION : pendant l'insertion (2 à 3 minutes), une vraie vente du lieu peut attendre
la fin de la transaction (numéros de vente uniques). À réserver à une base de dev.
/ During the insertion, a real sale may wait for the transaction: dev database only.

APRÈS : les lignes insérées puis annulées restent en lignes mortes (environ 50 Mo par
table et par passe). Une mesure de la « base actuelle » lancée ensuite lit des tables
gonflées. Pour rendre la place, le mainteneur lance, dans `manage.py dbshell` sur le
schéma du lieu : `VACUUM FULL "BaseBillet_vente", "BaseBillet_lignearticle",
"BaseBillet_reglement";` (verrou exclusif sur ces tables pendant l'opération).
/ Rolled-back rows stay as dead tuples; VACUUM FULL gives the space back.

Le tirage des ventes copiées est fixé (`random.seed`) : deux passes (pilote Python,
puis binaire) copient les mêmes ventes.
/ Fixed random seed: two passes copy the same sales.
"""

import random
import time
import uuid
from datetime import timedelta

import psycopg
from django.db import connection, transaction
from django.db.models import Max
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django_tenants.utils import tenant_context

from Customers.models import Client

SCHEMA_DU_LIEU = "lespass"
VENTES_PAR_MINUTE = 60
HEURES_DE_SOIREE = 8
NOMBRE_D_ESSAIS = 3
NOMBRE_DE_VENTES_MODELES = 300
GRAINE_DU_TIRAGE = 0


class AnnulerLaTransaction(Exception):
    """Levée exprès pour annuler la transaction. / Raised on purpose to roll back."""


def mesurer_le_tableau_de_bord(etiquette, tableau_de_bord):
    """
    Calcule le tableau de bord plusieurs fois et affiche le temps total, le temps SQL
    et le nombre de requêtes de chaque essai.
    / Computes the dashboard several times and prints total time, SQL time, queries.
    """
    for numero_de_l_essai in range(NOMBRE_D_ESSAIS):
        debut = time.perf_counter()
        with CaptureQueriesContext(connection) as requetes:
            chiffres = tableau_de_bord.chiffres_du_tableau_de_bord()
        duree_en_ms = (time.perf_counter() - debut) * 1000

        temps_sql_en_ms = 0
        for requete in requetes.captured_queries:
            temps_sql_en_ms += float(requete["time"]) * 1000

        totaux = chiffres["chiffre_d_affaires"]["totaux"]
        print(
            f"{etiquette} essai {numero_de_l_essai} : {duree_en_ms:.0f} ms "
            f"(SQL {temps_sql_en_ms:.0f} ms), {len(requetes)} requêtes, "
            f"totaux {totaux}"
        )


def copier_un_objet(objet_modele, modele):
    """
    Une copie non enregistrée d'un objet : mêmes valeurs de colonnes, nouvelle clé.
    / An unsaved copy of an object: same column values, new key.
    """
    valeurs = {}
    for champ in modele._meta.concrete_fields:
        valeurs[champ.attname] = getattr(objet_modele, champ.attname)
    copie = modele(**valeurs)
    copie.uuid = uuid.uuid4()
    return copie


random.seed(GRAINE_DU_TIRAGE)
print(f"psycopg {psycopg.__version__}, pilote : {psycopg.pq.__impl__}")

lieu = Client.objects.get(schema_name=SCHEMA_DU_LIEU)
with tenant_context(lieu):
    from Administration.admin import tableau_de_bord
    from BaseBillet.models import Configuration, LigneArticle
    from BaseBillet.models_vente import Reglement, Vente

    mesurer_le_tableau_de_bord("BASE ACTUELLE", tableau_de_bord)

    try:
        with transaction.atomic():
            maintenant = timezone.now()

            # Les ventes modèles : de vraies ventes réglées des 60 derniers jours.
            # / Template sales: real settled sales of the last 60 days.
            ventes_modeles = list(
                Vente.objects.filter(
                    statut=Vente.Statut.REGLEE,
                    unite="EUR",
                    nature=Vente.Nature.VENTE,
                    datetime_encaissement__gte=maintenant - timedelta(days=60),
                )[:NOMBRE_DE_VENTES_MODELES]
            )
            articles_par_vente = {}
            for article in LigneArticle.objects.filter(vente__in=ventes_modeles):
                articles_par_vente.setdefault(article.vente_id, []).append(article)
            reglements_par_vente = {}
            for reglement in Reglement.objects.filter(vente__in=ventes_modeles):
                reglements_par_vente.setdefault(reglement.vente_id, []).append(
                    reglement
                )
            ventes_modeles_avec_articles = []
            for vente_modele in ventes_modeles:
                if vente_modele.pk in articles_par_vente:
                    ventes_modeles_avec_articles.append(vente_modele)
            print(f"{len(ventes_modeles_avec_articles)} ventes modèles")

            journees = tableau_de_bord._journees_de_service(
                Configuration.get_solo(), maintenant
            )
            # `Max` et non `order_by("-numero")` : en ordre décroissant, Postgres met
            # les numéros vides (ventes non réglées) en premier.
            # / Max, not order_by: descending order puts NULL numbers first.
            dernier_numero = (
                Vente.objects.aggregate(plus_grand=Max("numero"))["plus_grand"] or 0
            )
            prochain_numero = dernier_numero + 1000
            nombre_de_ventes_par_journee = VENTES_PAR_MINUTE * 60 * HEURES_DE_SOIREE

            debut_de_l_insertion = time.perf_counter()
            for journee in journees:
                ventes_copiees = []
                articles_copies = []
                reglements_copies = []
                duree_de_la_journee = (
                    journee["fin"] - journee["debut"]
                ).total_seconds()

                for _numero in range(nombre_de_ventes_par_journee):
                    vente_modele = random.choice(ventes_modeles_avec_articles)
                    vente = copier_un_objet(vente_modele, Vente)
                    vente.numero = prochain_numero
                    prochain_numero += 1
                    vente.idempotency_key = None
                    vente.vente_liee_id = None
                    vente.datetime_encaissement = journee["debut"] + timedelta(
                        seconds=random.random() * duree_de_la_journee
                    )
                    ventes_copiees.append(vente)

                    for article_modele in articles_par_vente[vente_modele.pk]:
                        article = copier_un_objet(article_modele, LigneArticle)
                        article.vente_id = vente.uuid
                        article.idempotency_key = None
                        article.uuid_transaction = None
                        articles_copies.append(article)

                    for reglement_modele in reglements_par_vente.get(
                        vente_modele.pk, []
                    ):
                        reglement = copier_un_objet(reglement_modele, Reglement)
                        reglement.vente_id = vente.uuid
                        reglement.fedow_transaction_uuid = None
                        reglements_copies.append(reglement)

                Vente.objects.bulk_create(ventes_copiees, batch_size=5000)
                LigneArticle.objects.bulk_create(articles_copies, batch_size=5000)
                Reglement.objects.bulk_create(reglements_copies, batch_size=5000)
                print(
                    f"journée {journee['jour']} : {len(ventes_copiees)} ventes, "
                    f"{len(articles_copies)} articles, "
                    f"{len(reglements_copies)} règlements"
                )
            duree_de_l_insertion = time.perf_counter() - debut_de_l_insertion
            print(f"insertion : {duree_de_l_insertion:.0f} s")

            # Les statistiques de Postgres à jour, comme après une soirée réelle.
            # / Up-to-date Postgres statistics, as after a real evening.
            with connection.cursor() as curseur:
                for modele in (Vente, LigneArticle, Reglement):
                    curseur.execute(f'ANALYZE "{modele._meta.db_table}"')

            mesurer_le_tableau_de_bord("FESTIVAL", tableau_de_bord)
            raise AnnulerLaTransaction()
    except AnnulerLaTransaction:
        print("Transaction annulée : rien n'est resté en base.")
