"""
Prepare la structure du banc de charge : festivals, points de vente, terminaux, tireuses,
cartes et personnes. C'est le « temps 1 » des fixtures.
/ Builds the load bench structure: festivals, points of sale, terminals, taps, cards
and people. This is "step 1" of the fixtures.

LOCALISATION : Administration/management/commands/preparer_banc_de_charge.py

Spec : TECH_DOC/SESSIONS/CHARGE/SPEC.md §6. Cette commande vit dans une app Django parce
que `manage.py` l'exige ; tout le reste du banc est dans benchmark/.
/ Lives in a Django app because manage.py requires it; the rest is in benchmark/.

GARDE-FOUS (regle du projet pour un script qui ecrit en masse) :
- refuse de tourner si `settings.DEBUG and settings.TEST` n'est pas vrai ;
- refuse de tourner si le nom de la base ne contient pas « banc » ;
- `--a-blanc` affiche ce qui serait cree, sans rien ecrire ;
- idempotente : relancee, elle complete sans dupliquer.
Elle est lancee par benchmark/scripts/banc.sh, dans un conteneur jetable DEBUG=1 TEST=1
de la pile du banc (jamais sur la base de dev).
/ Guards: DEBUG+TEST, bench database only, dry-run, idempotent.

CE QU'ELLE CREE, POUR CHAQUE FESTIVAL :
1. le lieu (schema `festival-NN`, moteur V2, caisse et monnaie locale actives), relie a
   l'ancien Fedow du banc ;
2. les articles et les points de vente, par `create_test_pos_data` (meme catalogue que
   les tests de caisse) ;
3. les terminaux LaBoutik (Terminal -> TermUser -> LaBoutikAPIKey, comme l'appairage
   discovery, sans code PIN), chacun avec sa carte primaire declaree a l'ancien Fedow ;
4. les tireuses (grand festival seulement), chacune avec son terminal et sa cle ;
5. les cartes clientes : creees chez l'ancien Fedow ET en local. Les cartes « FED »
   (80 % par defaut) sont liees a une personne : leur FED arrivera par la recharge en
   ligne (temps 2). Les autres restent anonymes : elles seront rechargees en caisse.

VARIANTE `--sans-ancien-fedow` (moteur Lespass seul) : les festivals ne sont jamais relies a
l'ancien Fedow. Aucune carte n'y est creee, aucune carte primaire n'y est declaree, et
toutes les cartes clientes sont locales (rechargees en caisse au temps 2). La caisse ne
parle alors qu'a fedow_core : chaque appel a l'ancien Fedow y est garde par
`FedowConfig.can_fedow()`, faux pour un lieu jamais relie.
/ `--sans-ancien-fedow`: festivals never linked to the old Fedow, all cards local.

A LA FIN, elle ecrit `banc.json` : tout ce que le generateur doit savoir (domaines,
cles API, cartes, articles de chaque point de vente). Ce fichier contient des cles du
banc : il va dans benchmark/instantanes/ (ignore par git).
/ At the end it writes banc.json for the load generator (bench keys, git-ignored).
"""

import json
import os
from decimal import Decimal

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.test.utils import override_settings
from django_tenants.utils import tenant_context

# Domaine des lieux du banc : celui du .env du banc (DOMAIN=tibillet.banc).
# / Domain of the bench venues.
DOMAINE_DU_BANC = os.environ.get("DOMAIN", "tibillet.banc")

# Repartition des terminaux d'un festival, sur les points de vente de create_test_pos_data.
# Le grand festival : 50 au bar, puis restauration, boutique, recharge, billetterie, accueil
# (TECH_DOC/SESSIONS/CHARGE/SPEC.md §6.2). Les proportions servent aussi aux petits festivals.
# / Terminal split per point of sale (proportions reused for smaller festivals).
REPARTITION_DES_TERMINAUX = [
    # (nom du point de vente cree par create_test_pos_data, part du total, role)
    ("Bar", 0.50, "vente"),
    ("Restaurant", 0.15, "vente"),
    ("Terrasse", 0.10, "vente"),
    # Les recharges se font par le bouton « check carte », sur n'importe quel point
    # de vente : le point de vente Cashless n'existe plus. L'accueil recharge.
    # / Top-ups go through "check card" on any POS: the welcome desk tops up.
    # ("Cashless", 0.10, "recharge"),
    ("Accueil Festival", 0.10, "recharge"),
    ("Accueil Festival", 0.10, "vente"),
    ("Mix", 0.05, "vente"),
]


def tag_d_une_carte_cliente(numero_du_festival, index_de_la_carte):
    """
    Tag NFC d'une carte cliente : 8 caracteres hexadecimaux, uniques sur tout le banc.
    Le premier octet est le numero du festival (01 a 0A), le reste l'index de la carte.
    / Client card NFC tag: 8 hex chars, unique bench-wide.
    """
    return f"{numero_du_festival:02X}{index_de_la_carte:06X}"


def tag_d_une_carte_primaire(numero_du_festival, index_du_terminal):
    """
    Tag NFC d'une carte primaire : premier octet E0 + numero du festival, jamais
    confondu avec une carte cliente (premier octet <= 0A).
    / Primary card tag: first byte E0 + festival number, never a client card's.
    """
    return f"{0xE0 + numero_du_festival:02X}{index_du_terminal:06X}"


def uuid_du_qrcode(tag_id):
    """
    Meme formule que create_test_pos_data._qrcode_uuid_depuis_tag et demo_data_v2 :
    la carte locale et celle de l'ancien Fedow doivent porter le meme uuid.
    / Same formula as the dev fixtures: local and old Fedow cards share this uuid.
    """
    return f"{tag_id.lower()}-0000-4000-8000-000000000000"


class Command(BaseCommand):
    help = "Prepare la structure du banc de charge (temps 1). Voir TECH_DOC/SESSIONS/CHARGE/SPEC.md §6."

    def add_arguments(self, parser):
        parser.add_argument(
            "--festivals", type=int, default=10, help="Nombre de festivals (defaut 10)."
        )
        parser.add_argument(
            "--terminaux-grand",
            type=int,
            default=100,
            help="Terminaux du grand festival.",
        )
        parser.add_argument(
            "--terminaux-moyen",
            type=int,
            default=10,
            help="Terminaux de chaque autre festival.",
        )
        parser.add_argument(
            "--tireuses", type=int, default=10, help="Tireuses du grand festival."
        )
        parser.add_argument(
            "--cartes-grand",
            type=int,
            default=30000,
            help="Cartes clientes du grand festival.",
        )
        parser.add_argument(
            "--cartes-moyen",
            type=int,
            default=2000,
            help="Cartes de chaque autre festival.",
        )
        parser.add_argument(
            "--part-fed",
            type=float,
            default=0.8,
            help="Part des cartes en FED (defaut 0.8).",
        )
        parser.add_argument(
            "--sans-ancien-fedow",
            action="store_true",
            help="Festivals jamais relies a l'ancien Fedow ; toutes les cartes sont locales.",
        )
        parser.add_argument(
            "--sortie",
            default="/DjangoFiles/benchmark/instantanes/en_cours/banc.json",
            help="Chemin du fichier banc.json a ecrire.",
        )
        parser.add_argument(
            "--a-blanc", action="store_true", help="Affiche le plan sans rien ecrire."
        )

    # ------------------------------------------------------------------ garde-fous
    def verifier_qu_on_est_sur_la_base_du_banc(self):
        """
        Les deux garde-fous de la regle « script destructif » du projet.
        / The project's two guards for a mass-writing script.
        """
        if not (settings.DEBUG and settings.TEST):
            raise CommandError(
                "Refus : il faut DEBUG=1 et TEST=1 (conteneur jetable du banc)."
            )
        nom_de_la_base = connection.settings_dict.get("NAME") or ""
        if "banc" not in nom_de_la_base:
            raise CommandError(
                f"Refus : la base « {nom_de_la_base} » n'est pas celle du banc."
            )

    # ------------------------------------------------------------------ point d'entree
    def handle(self, *args, **options):
        self.verifier_qu_on_est_sur_la_base_du_banc()

        # Lu par configurer_le_lieu et par la creation des cartes.
        # / Read by configurer_le_lieu and by card creation.
        self.sans_ancien_fedow = options["sans_ancien_fedow"]
        part_fed = options["part_fed"]
        if self.sans_ancien_fedow:
            part_fed = 0
            self.stdout.write("Variante sans ancien Fedow : toutes les cartes sont locales.")

        nombre_de_festivals = options["festivals"]
        plan_des_festivals = []
        for numero_du_festival in range(1, nombre_de_festivals + 1):
            est_le_grand_festival = numero_du_festival == 1
            plan_des_festivals.append(
                {
                    "numero": numero_du_festival,
                    "schema": f"festival-{numero_du_festival:02d}",
                    "nom": f"Festival {numero_du_festival:02d}"
                    + (" (grand)" if est_le_grand_festival else ""),
                    "terminaux": options["terminaux_grand"]
                    if est_le_grand_festival
                    else options["terminaux_moyen"],
                    "tireuses": options["tireuses"] if est_le_grand_festival else 0,
                    "cartes": options["cartes_grand"]
                    if est_le_grand_festival
                    else options["cartes_moyen"],
                }
            )

        for festival in plan_des_festivals:
            self.stdout.write(
                f"{festival['schema']} : {festival['terminaux']} terminaux, "
                f"{festival['tireuses']} tireuses, {festival['cartes']} cartes"
            )
        if options["a_blanc"]:
            self.stdout.write(self.style.WARNING("Passage a blanc : rien n'est ecrit."))
            return

        description_du_banc = {
            "domaine": DOMAINE_DU_BANC,
            "sans_ancien_fedow": self.sans_ancien_fedow,
            "festivals": [],
        }
        for festival in plan_des_festivals:
            description_du_festival = self.preparer_un_festival(festival, part_fed)
            description_du_banc["festivals"].append(description_du_festival)

        dossier_de_sortie = os.path.dirname(options["sortie"])
        os.makedirs(dossier_de_sortie, exist_ok=True)
        with open(options["sortie"], "w", encoding="utf-8") as fichier:
            json.dump(description_du_banc, fichier, indent=1)
        self.stdout.write(self.style.SUCCESS(f"banc.json ecrit : {options['sortie']}"))

    # ------------------------------------------------------------------ un festival
    def preparer_un_festival(self, festival, part_fed):
        lieu = self.creer_ou_retrouver_le_lieu(festival)
        domaine_du_lieu = f"{festival['schema']}.{DOMAINE_DU_BANC}"

        with tenant_context(lieu):
            self.configurer_le_lieu(lieu, festival)

            # Articles et points de vente : le catalogue des tests de caisse. Sa partie
            # « cartes de demo » ne tourne qu'avec settings.TEST : on l'eteint ici, le banc
            # fabrique ses propres cartes (les cartes de demo ont des tags fixes, qui
            # entreraient en collision d'un festival a l'autre).
            # / The POS test catalog, without its fixed-tag demo cards.
            with override_settings(TEST=False):
                call_command(
                    "create_test_pos_data",
                    schema=lieu.schema_name,
                    stdout=open(os.devnull, "w"),
                )

            # Les stocks du catalogue de test sont petits (un fut de 30 litres) : vides en
            # quelques minutes de mesure, ils font refuser les ventes (« stock
            # insuffisant »). On leur donne la taille d'un festival. Le stock reste suivi :
            # chaque vente le decremente toujours, ce cout fait partie de la mesure.
            # / Test catalog stocks are tiny: give them festival size. Still decremented.
            from inventaire.models import Stock

            Stock.objects.update(quantite=100_000_000)

            # Le portefeuille du lieu existe deja dans un lieu qui a servi. Sans lui, les
            # tireuses le creent toutes en meme temps au debut de la mesure, et
            # get_or_create (sans contrainte d'unicite en base) en fabrique plusieurs :
            # chaque tirage du lieu repond alors 500 (MultipleObjectsReturned).
            # Bug connu, signale dans TECH_DOC/SESSIONS/CHARGE/INDEX.md.
            # / The venue wallet exists in a venue that has already run. Created here.
            from fedow_core.services import WalletService

            WalletService.get_or_create_wallet_tenant(lieu)

            # Meme raison pour la « photo » de chaque article vendu (ProductSold) : dans un
            # lieu qui a deja vendu, elle existe. Sinon la premiere vente d'un article sur
            # deux terminaux a la fois en cree deux, et chaque paiement de cet article
            # repond ensuite 500 (MultipleObjectsReturned dans _creer_lignes_articles_cascade).
            # / Same for each product's ProductSold snapshot.
            from BaseBillet.models import Product, ProductSold

            for produit in Product.objects.all():
                ProductSold.objects.get_or_create(
                    product=produit,
                    event=None,
                    defaults={"categorie_article": produit.categorie_article},
                )

            terminaux = self.creer_les_terminaux(lieu, festival)
            tireuses = self.creer_les_tireuses(lieu, festival)
            cartes_fed, cartes_locales = self.creer_les_cartes_clientes(
                lieu, festival, part_fed
            )
            points_de_vente = self.decrire_les_points_de_vente()

        self.stdout.write(self.style.SUCCESS(f"{festival['schema']} pret."))
        return {
            "schema": festival["schema"],
            "nom": festival["nom"],
            "domaine": domaine_du_lieu,
            "terminaux": terminaux,
            "tireuses": tireuses,
            "cartes_fed": cartes_fed,
            "cartes_locales": cartes_locales,
            "points_de_vente": points_de_vente,
        }

    def creer_ou_retrouver_le_lieu(self, festival):
        """
        Lieu en moteur V2, avec son domaine principal. La creation du lieu cree son schema
        et y joue toutes les migrations (auto_create_schema de django-tenants).
        / V2 venue with its primary domain; creating it migrates its schema.
        """
        from Customers.models import Client, Domain

        lieu = Client.objects.filter(schema_name=festival["schema"]).first()
        if lieu is None:
            self.stdout.write(
                f"Creation du lieu {festival['schema']} (migrations du schema)..."
            )
            lieu = Client.objects.create(
                schema_name=festival["schema"],
                name=festival["nom"],
                on_trial=False,
                categorie=Client.SALLE_SPECTACLE,
                moteur_monnaie=Client.MOTEUR_V2,
            )
        Domain.objects.get_or_create(
            domain=f"{festival['schema']}.{DOMAINE_DU_BANC}",
            tenant=lieu,
            defaults={"is_primary": True},
        )
        return lieu

    def configurer_le_lieu(self, lieu, festival):
        """
        Modules du festival, puis liaison avec l'ancien Fedow (FedowAPI() cree la place),
        sauf dans la variante sans ancien Fedow.
        / Festival modules, then link to the old Fedow, except without the old Fedow.
        """
        from AuthBillet.utils import get_or_create_user
        from BaseBillet.models import Configuration
        from fedow_connect.fedow_api import FedowAPI
        from fedow_connect.models import FedowConfig

        # Un admin du lieu : l'ancien Fedow cree la place au nom de son premier admin
        # (fedow_connect/fedow_api.py, create_place). Sans lui, la liaison plante.
        # / A venue admin: the old Fedow creates the place on behalf of its first admin.
        email_de_l_admin = f"admin-{lieu.schema_name}@{DOMAINE_DU_BANC}"
        admin_du_lieu = get_or_create_user(email_de_l_admin, send_mail=False)
        if not admin_du_lieu.is_active:
            admin_du_lieu.is_active = True
            admin_du_lieu.save(update_fields=["is_active"])
        admin_du_lieu.client_admin.add(lieu)

        configuration = Configuration.get_solo()
        configuration.email = email_de_l_admin
        configuration.organisation = festival["nom"]
        configuration.module_billetterie = True
        configuration.module_adhesion = True
        configuration.module_caisse = True
        configuration.module_monnaie_locale = True
        configuration.module_tireuse = festival["tireuses"] > 0
        configuration.module_kiosk = False
        configuration.save()

        # Variante sans ancien Fedow : on ne cree JAMAIS FedowAPI(). Son constructeur
        # cree la place chez l'ancien Fedow, et le lieu serait relie.
        # / Without the old Fedow: never build FedowAPI(), its constructor links the venue.
        if self.sans_ancien_fedow:
            if FedowConfig.get_solo().can_fedow():
                raise CommandError(
                    f"{lieu.schema_name} : le lieu est deja relie a l'ancien Fedow. "
                    "Preparer le banc sans ancien Fedow sur une base neuve."
                )
            return

        FedowAPI()
        if not FedowConfig.get_solo().can_fedow():
            raise CommandError(
                f"{lieu.schema_name} : le lieu n'est pas relie a l'ancien Fedow."
            )

    # ------------------------------------------------------------------ terminaux
    def creer_les_terminaux(self, lieu, festival):
        """
        Un terminal LaBoutik par appareil : Terminal -> TermUser -> LaBoutikAPIKey, comme
        l'appairage (discovery/views.py), sans code PIN. Chaque terminal a sa carte
        primaire, creee chez l'ancien Fedow puis declaree primaire.
        La cle API en clair n'est lisible qu'a la creation : un terminal qui existe deja
        recoit une NOUVELLE cle (l'ancienne est supprimee).
        / One LaBoutik terminal per device, like pairing, with its own primary card.
        """
        from AuthBillet.models import TermUser, TibilletUser
        from BaseBillet.models import LaBoutikAPIKey
        from laboutik.models import PointDeVente, Terminal

        repartition = self.repartir_les_terminaux(festival["terminaux"])
        terminaux_a_creer = []
        index_du_terminal = 0
        for nom_du_point_de_vente, nombre, role in repartition:
            point_de_vente = PointDeVente.objects.get(name=nom_du_point_de_vente)
            for _numero in range(nombre):
                index_du_terminal += 1
                terminaux_a_creer.append((index_du_terminal, point_de_vente, role))

        # Les cartes primaires d'abord chez l'ancien Fedow, en un seul envoi.
        # / Primary cards first on the old Fedow, in one batch.
        tags_des_cartes_primaires = [
            tag_d_une_carte_primaire(festival["numero"], index)
            for index, _pdv, _role in terminaux_a_creer
        ]
        self.creer_les_cartes_chez_l_ancien_fedow_et_en_local(
            lieu, tags_des_cartes_primaires
        )

        terminaux_decrits = []
        for index_du_terminal, point_de_vente, role in terminaux_a_creer:
            nom_du_terminal = f"Banc {point_de_vente.name} {index_du_terminal:03d}"
            email_du_terminal = (
                f"banc-{lieu.schema_name}-{index_du_terminal:03d}@terminals.local"
            )

            terminal, _cree = Terminal.objects.get_or_create(
                name=nom_du_terminal,
                defaults={"terminal_role": TibilletUser.ROLE_LABOUTIK},
            )
            compte_du_terminal = TermUser.objects.filter(
                email=email_du_terminal
            ).first()
            if compte_du_terminal is None:
                compte_du_terminal = TermUser.objects.create(
                    email=email_du_terminal,
                    username=email_du_terminal,
                    first_name=nom_du_terminal,
                    terminal_role=TibilletUser.ROLE_LABOUTIK,
                    accept_newsletter=False,
                )
            if terminal.term_user_id != compte_du_terminal.pk:
                terminal.term_user = compte_du_terminal
                terminal.save(update_fields=["term_user"])

            LaBoutikAPIKey.objects.filter(user=compte_du_terminal).delete()
            _cle_en_base, cle_api = LaBoutikAPIKey.objects.create_key(
                name=f"banc-{lieu.schema_name}-{index_du_terminal:03d}",
                user=compte_du_terminal,
            )

            tag_de_la_carte_primaire = tag_d_une_carte_primaire(
                festival["numero"], index_du_terminal
            )
            self.faire_de_la_carte_une_carte_primaire(
                tag_de_la_carte_primaire,
                point_de_vente,
                mode_recharge=(role == "recharge"),
            )

            terminaux_decrits.append(
                {
                    "nom": nom_du_terminal,
                    "role": role,
                    "point_de_vente": point_de_vente.name,
                    "point_de_vente_uuid": str(point_de_vente.uuid),
                    "cle_api": cle_api,
                    "carte_primaire": tag_de_la_carte_primaire,
                }
            )
        self.stdout.write(f"  {len(terminaux_decrits)} terminaux")
        return terminaux_decrits

    def repartir_les_terminaux(self, nombre_total):
        """
        Repartit les terminaux selon REPARTITION_DES_TERMINAUX ; le reste va au bar.
        / Splits terminals by REPARTITION_DES_TERMINAUX; leftovers go to the bar.
        """
        repartition = []
        deja_repartis = 0
        for nom_du_point_de_vente, part, role in REPARTITION_DES_TERMINAUX:
            nombre = int(nombre_total * part)
            repartition.append([nom_du_point_de_vente, nombre, role])
            deja_repartis += nombre
        repartition[0][1] += nombre_total - deja_repartis

        # Toujours au moins un terminal de recharge (des 3 terminaux) : sans lui, les cartes
        # locales d'un petit festival ne seraient jamais rechargees (temps 2).
        # / Always at least one refill terminal: small festivals need it for local cards.
        for ligne in repartition:
            if ligne[2] == "recharge" and ligne[1] == 0 and nombre_total >= 3:
                ligne[1] = 1
                repartition[0][1] -= 1
        return [tuple(ligne) for ligne in repartition if ligne[1] > 0]

    def faire_de_la_carte_une_carte_primaire(
        self, tag_id, point_de_vente, mode_recharge
    ):
        """
        Fait de la carte une carte primaire : elle est liee a un compte de banc dedie,
        ce compte devient responsable de caisse du point de vente, puis la carte est
        declaree a l'ancien Fedow (sans cette declaration, l'ancien Fedow refuse les
        debits signes par cette carte).
        Une carte primaire est la carte du compte d'un responsable de caisse
        (laboutik.ResponsableCaisse) : un compte par carte.
        `mode_recharge` est obligatoire pour les points de vente de recharge
        (laboutik/views.py, controle de la recharge).
        / The card is linked to a dedicated bench account, which becomes a register
        manager of the POS; then the card is declared to the old Fedow.
        """
        from AuthBillet.models import TibilletUser
        from laboutik.carte_primaire_ancien_fedow import (
            declarer_la_carte_primaire_a_l_ancien_fedow,
        )
        from laboutik.models import ResponsableCaisse
        from QrcodeCashless.models import CarteCashless

        carte = CarteCashless.objects.get(tag_id=tag_id)
        if carte.user is None:
            email_du_responsable_de_banc = f"caissier-banc-{tag_id.lower()}@bench.local"
            compte_du_responsable, _compte_cree = TibilletUser.objects.get_or_create(
                email=email_du_responsable_de_banc,
                defaults={
                    "username": email_du_responsable_de_banc,
                    "espece": TibilletUser.TYPE_HUM,
                },
            )
            carte.user = compte_du_responsable
            carte.save(update_fields=["user"])

        responsable, responsable_cree = ResponsableCaisse.objects.get_or_create(
            user=carte.user,
            defaults={"edit_mode": False, "mode_recharge": mode_recharge},
        )
        if responsable.mode_recharge != mode_recharge:
            responsable.mode_recharge = mode_recharge
            responsable.save(update_fields=["mode_recharge"])
        responsable.points_de_vente.add(point_de_vente)
        if responsable_cree:
            declarer_la_carte_primaire_a_l_ancien_fedow(carte)

    # ------------------------------------------------------------------ tireuses
    def creer_les_tireuses(self, lieu, festival):
        """
        Tireuses du grand festival : un fut (vendu au litre), une tireuse, son terminal
        (cree par le signal post_save de TireuseBec), un compte TermUser de role tireuse
        et sa TireuseAPIKey, comme tests/pytest/fabriques_controlvanne.py.
        / Taps: keg product, tap, its terminal, a tap TermUser and its API key.
        """
        if festival["tireuses"] == 0:
            return []

        from AuthBillet.models import TermUser, TibilletUser
        from BaseBillet.models import Price, Product
        from controlvanne.models import TireuseAPIKey, TireuseBec
        from laboutik.models import Terminal

        produit_fut, _cree = Product.objects.get_or_create(
            name="Biere du banc (fut)",
            categorie_article="U",
            defaults={"publish": True},
        )
        if not produit_fut.prices.filter(poids_mesure=True).exists():
            Price.objects.create(
                product=produit_fut,
                name="Litre",
                prix=Decimal("6.00"),
                poids_mesure=True,
            )

        tireuses_decrites = []
        for index_de_la_tireuse in range(1, festival["tireuses"] + 1):
            nom_de_la_tireuse = f"Tireuse banc {index_de_la_tireuse:02d}"
            tireuse = TireuseBec.objects.filter(nom_tireuse=nom_de_la_tireuse).first()
            if tireuse is None:
                tireuse = TireuseBec.objects.create(
                    nom_tireuse=nom_de_la_tireuse,
                    etat=TireuseBec.EN_SERVICE,
                    fut_actif=produit_fut,
                    reservoir_illimite=True,
                    reservoir_ml=Decimal("30000.00"),
                )
            tireuse = TireuseBec.objects.select_related("terminal").get(pk=tireuse.pk)
            terminal_de_la_tireuse = tireuse.terminal

            email_du_compte = f"banc-{lieu.schema_name}-tireuse-{index_de_la_tireuse:02d}@terminals.local"
            compte_du_terminal = TermUser.objects.filter(email=email_du_compte).first()
            if compte_du_terminal is None:
                compte_du_terminal = TermUser.objects.create(
                    email=email_du_compte,
                    username=email_du_compte,
                    first_name=nom_de_la_tireuse,
                    terminal_role=TibilletUser.ROLE_TIREUSE,
                    accept_newsletter=False,
                )
            Terminal.objects.filter(term_user=compte_du_terminal).exclude(
                pk=terminal_de_la_tireuse.pk
            ).update(term_user=None)
            terminal_de_la_tireuse.term_user = compte_du_terminal
            terminal_de_la_tireuse.save(update_fields=["term_user"])

            TireuseAPIKey.objects.filter(user=compte_du_terminal).delete()
            _cle_en_base, cle_api = TireuseAPIKey.objects.create_key(
                name=f"banc-{lieu.schema_name}-tireuse-{index_de_la_tireuse:02d}",
                user=compte_du_terminal,
            )
            tireuses_decrites.append(
                {
                    "nom": nom_de_la_tireuse,
                    "uuid": str(tireuse.uuid),
                    "cle_api": cle_api,
                }
            )
        self.stdout.write(f"  {len(tireuses_decrites)} tireuses")
        return tireuses_decrites

    # ------------------------------------------------------------------ cartes
    def creer_les_cartes_chez_l_ancien_fedow_et_en_local(self, lieu, tags):
        """
        Cree les cartes chez l'ancien Fedow (par paquets de 500), puis en local
        (CarteCashless, schema public), avec le meme uuid de qrcode des deux cotes.
        Une carte deja presente en local n'est pas renvoyee a l'ancien Fedow.
        Variante sans ancien Fedow : les cartes sont creees en local seulement.
        / Creates cards on the old Fedow (batches of 500), then locally, same qrcode uuid.
        """
        from fedow_connect.fedow_api import FedowAPI
        from QrcodeCashless.models import CarteCashless, Detail

        tags_deja_en_local = set(
            CarteCashless.objects.filter(tag_id__in=tags).values_list(
                "tag_id", flat=True
            )
        )
        tags_a_creer = [tag for tag in tags if tag not in tags_deja_en_local]
        if not tags_a_creer:
            return

        if not self.sans_ancien_fedow:
            api_de_l_ancien_fedow = FedowAPI()
            taille_d_un_paquet = 500
            for debut in range(0, len(tags_a_creer), taille_d_un_paquet):
                paquet = tags_a_creer[debut : debut + taille_d_un_paquet]
                cartes_du_paquet = []
                for tag_id in paquet:
                    cartes_du_paquet.append(
                        {
                            "first_tag_id": tag_id,
                            "qrcode_uuid": uuid_du_qrcode(tag_id),
                            "number_printed": tag_id,
                        }
                    )
                api_de_l_ancien_fedow.NFCcard.create(cartes_du_paquet)

        detail_du_banc, _cree = Detail.objects.get_or_create(
            slug=f"banc-{lieu.schema_name}",
            defaults={
                "base_url": f"https://{lieu.schema_name}.{DOMAINE_DU_BANC}/qr/",
                "generation": 1,
                "origine": lieu,
            },
        )
        cartes_locales = []
        for tag_id in tags_a_creer:
            cartes_locales.append(
                CarteCashless(
                    tag_id=tag_id,
                    uuid=uuid_du_qrcode(tag_id),
                    number=tag_id,
                    detail=detail_du_banc,
                )
            )
        CarteCashless.objects.bulk_create(cartes_locales, batch_size=1000)

    def creer_les_cartes_clientes(self, lieu, festival, part_fed):
        """
        Cartes clientes du festival. Les cartes FED sont liees a une personne (compte
        actif, email du banc), comme le fait `lier_carte` : portefeuille chez l'ancien
        Fedow, fusion du portefeuille de la carte, puis liaison locale. Les autres restent
        anonymes (rechargees en caisse au temps 2).
        / Client cards; FED cards are linked to a person like `lier_carte`.
        """
        from AuthBillet.utils import get_or_create_user
        from fedow_connect.fedow_api import FedowAPI
        from fedow_core.services import CarteService
        from QrcodeCashless.models import CarteCashless

        tags = [
            tag_d_une_carte_cliente(festival["numero"], index)
            for index in range(festival["cartes"])
        ]
        self.creer_les_cartes_chez_l_ancien_fedow_et_en_local(lieu, tags)

        nombre_de_cartes_fed = int(len(tags) * part_fed)
        tags_fed = tags[:nombre_de_cartes_fed]
        tags_locaux = tags[nombre_de_cartes_fed:]

        # FedowAPI() n'est cree que s'il y a des cartes FED : son constructeur relie le
        # lieu a l'ancien Fedow (variante sans ancien Fedow : part_fed vaut 0).
        # / FedowAPI() only when there are FED cards: its constructor links the venue.
        cartes_fed_decrites = []
        if tags_fed:
            api_de_l_ancien_fedow = FedowAPI()
        for index_de_la_carte, tag_id in enumerate(tags_fed):
            email_de_la_personne = f"client-{tag_id.lower()}@{DOMAINE_DU_BANC}"
            carte = CarteCashless.objects.get(tag_id=tag_id)
            if carte.user_id is None:
                personne = get_or_create_user(email_de_la_personne, send_mail=False)
                if not personne.is_active:
                    personne.is_active = True
                    personne.save(update_fields=["is_active"])
                api_de_l_ancien_fedow.wallet.get_or_create_wallet(personne)
                carte_liee = api_de_l_ancien_fedow.NFCcard.linkwallet_cardqrcode(
                    user=personne, qrcode_uuid=carte.uuid
                )
                if not carte_liee:
                    raise CommandError(
                        f"L'ancien Fedow refuse de lier la carte {tag_id}."
                    )
                CarteService.lier_a_user(
                    qrcode_uuid=carte.uuid, user=personne, ip="127.0.0.1"
                )
            cartes_fed_decrites.append({"tag": tag_id, "email": email_de_la_personne})
            if (index_de_la_carte + 1) % 100 == 0:
                self.stdout.write(
                    f"  {index_de_la_carte + 1}/{len(tags_fed)} cartes FED liees"
                )

        self.stdout.write(
            f"  {len(cartes_fed_decrites)} cartes FED, {len(tags_locaux)} cartes locales"
        )
        return cartes_fed_decrites, tags_locaux

    # ------------------------------------------------------------------ articles
    def decrire_les_points_de_vente(self):
        """
        Pour chaque point de vente : ses articles vendables simplement (prix fixe en euros,
        ni poids, ni prix libre, ni points), au format attendu par la caisse
        (`repid-<produit>--<prix>`). Les articles de recharge sont a part.
        / For each point of sale, its simply sellable articles.
        """
        from BaseBillet.models import Product
        from laboutik.models import PointDeVente

        points_de_vente_decrits = {}
        for point_de_vente in PointDeVente.objects.prefetch_related("products__prices"):
            articles_de_vente = []
            articles_de_recharge = []
            for produit in point_de_vente.products.all():
                for prix in produit.prices.all():
                    prix_simple = (
                        not prix.poids_mesure
                        and not prix.free_price
                        and prix.asset_id is None
                        and not prix.archived
                        and prix.prix is not None
                        and prix.prix > 0
                    )
                    if not prix_simple:
                        continue
                    article = {
                        "nom": f"{produit.name} {prix.name}",
                        "produit": str(produit.uuid),
                        "prix": str(prix.uuid),
                        "centimes": int(prix.prix * 100),
                    }
                    if produit.methode_caisse == Product.VENTE:
                        articles_de_vente.append(article)
                    elif produit.methode_caisse == Product.RECHARGE_EUROS:
                        articles_de_recharge.append(article)
            points_de_vente_decrits[point_de_vente.name] = {
                "uuid": str(point_de_vente.uuid),
                "articles": articles_de_vente,
                "recharges": articles_de_recharge,
            }
        return points_de_vente_decrits
