"""
Cree des donnees de test POS pour un lieu (par defaut : lespass).
Categories, produits avec tarifs, points de vente, tables de restaurant, et cartes
primaires (si TEST=1).
/ Creates test POS data for a venue (default: lespass).
Categories, products with prices, points of sale, restaurant tables, and primary cards
(if TEST=1).

LOCALISATION : laboutik/management/commands/create_test_pos_data.py

Icones : Material Symbols (Outlined). Le champ icon contient le nom de l'icone,
par exemple "sports_bar" (liste proposee dans l'admin : ICON_POS).
Les templates laboutik utilisent <span class="material-symbols-outlined">{{ icon }}</span>.
/ Icons: Material Symbols (Outlined). The icon field holds the icon name,
e.g. "sports_bar". Laboutik templates use a material-symbols-outlined span.

Usage :
    docker exec lespass_django poetry run python manage.py create_test_pos_data
    docker exec lespass_django poetry run python manage.py create_test_pos_data --schema=festival

Le lieu est TOUJOURS celui de --schema, jamais le schema courant de la connexion : un
test peut laisser la connexion sur un schema de test, et Client n'ayant pas d'ordre par
defaut, « le premier lieu » tombait sur un schema test_* au hasard des UUID.
/ The venue is ALWAYS the --schema one, never the connection's current schema.
"""

import uuid as uuid_module
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django_tenants.utils import schema_context

from AuthBillet.models import TibilletUser, Wallet
from BaseBillet.models import CategorieProduct, Product, Price, Tva
from Customers.models import Client
from fedow_connect.fedow_api import CarteInconnueDeFedow
from laboutik.carte_primaire_ancien_fedow import declarer_la_carte_primaire_a_l_ancien_fedow
from laboutik.models import (
    CartePrimaire,
    CategorieTable,
    Table,
    ResponsableCaisse,
    CompteComptable,
    PointDeVente,
    ImprimanteDeCategorie,
    Printer,
    Terminal,
)
from laboutik.plan_comptable import s_assurer_que_le_plan_existe
from QrcodeCashless.models import CarteCashless, Detail

# L'uuid de transaction de toutes les lignes de demo : il les retrouve, pour ne pas
# les recreer a chaque lancement de la commande.
# / The transaction uuid of every demo line: finds them, so they are not recreated.
UUID_TRANSACTION_DES_LIGNES_DE_DEMO = uuid_module.UUID(
    "de300000-0000-4000-8000-000000000001"
)


def _qrcode_uuid_depuis_tag(tag_id):
    """
    Fabrique l'uuid de qrcode d'une carte de test a partir de son tag NFC.
    / Builds a test card's qrcode uuid from its NFC tag.

    LOCALISATION : laboutik/management/commands/create_test_pos_data.py

    `CarteCashless.uuid` EST le qrcode_uuid : c'est lui que porte l'URL `/qr/<uuid>/`, et
    c'est par lui que `CarteService.lier_a_user` retrouve la carte quand un usager scanne
    son QR code. Un uuid aleatoire ici rendrait la carte locale introuvable au moment de la
    liaison, alors meme que Fedow, lui, l'aurait liee : la carte resterait « anonyme » pour
    le point de vente, sans le moindre message.
    / CarteCashless.uuid IS the qrcode uuid: the one carried by /qr/<uuid>/ and the one
    CarteService.lier_a_user resolves the card by. A random uuid here would make the local
    card unfindable at link time, while Fedow would have linked it.

    LA FORMULE DOIT RESTER IDENTIQUE a celle de
    `Administration/management/commands/demo_data_v2.py::_seed_cartes_nfc_fedow`, qui
    declare ces memes cartes a Fedow. Les deux seeds doivent produire le meme uuid, sinon
    les deux bases ne parlent plus de la meme carte.
    / THE FORMULA MUST STAY IDENTICAL to the one in demo_data_v2._seed_cartes_nfc_fedow,
    which declares those same cards to Fedow.

    Le bloc "4xxx" garde un uuid version 4 valide.
    / The "4xxx" block keeps a valid version-4 uuid.

    :param tag_id: str, tag NFC 8 caracteres hexa
    :return: str, uuid deterministe
    """
    return f"{tag_id.lower()}-0000-4000-8000-000000000000"


def _declarer_la_carte_de_demo_a_l_ancien_fedow(commande, carte):
    """
    Déclare une carte de démo comme carte primaire du lieu auprès de l'ancien Fedow.
    / Declares a demo card as the venue's primary card on the old Fedow.

    LOCALISATION : laboutik/management/commands/create_test_pos_data.py

    Sans cette déclaration, l'ancien Fedow refuse l'ouverture de la caisse par cette
    carte, et les vidages qu'elle signe. Un refus ne plante pas la commande, mais
    s'écrit en rouge. Rattrapage :
    `declarer_cartes_primaires_ancien_fedow --schema <lieu> --appliquer`.
    / Without it, the old Fedow refuses the opening and the refunds signed by this
    card. A refusal does not crash the command but is printed loudly.

    :param commande: la commande en cours (pour écrire dans stdout / stderr)
    :param carte: CarteCashless à déclarer
    """
    try:
        carte_declaree = declarer_la_carte_primaire_a_l_ancien_fedow(carte)
        if carte_declaree:
            commande.stdout.write(f"  Carte primaire {carte.tag_id} déclarée à l'ancien Fedow.")
    except CarteInconnueDeFedow:
        commande.stderr.write(commande.style.ERROR(
            f"  Carte primaire {carte.tag_id} INCONNUE de l'ancien Fedow : "
            "non déclarée. La créer là-bas, puis lancer la commande "
            "declarer_cartes_primaires_ancien_fedow."
        ))
    except Exception as erreur_de_l_ancien_fedow:
        commande.stderr.write(commande.style.ERROR(
            f"  Carte primaire {carte.tag_id} REFUSÉE par l'ancien Fedow : "
            f"{erreur_de_l_ancien_fedow}. Lancer ensuite la commande "
            "declarer_cartes_primaires_ancien_fedow."
        ))


def _creer_le_compte_de_demo(email, prenom, nom):
    """
    Compte de démo d'un responsable de caisse, créé s'il manque.
    / Demo account of a register manager, created when missing.

    LOCALISATION : laboutik/management/commands/create_test_pos_data.py

    Créé directement (pas get_or_create_user) : sous schema_context,
    connection.tenant est un FakeTenant que get_or_create_user ne sait pas rattacher.
    Ces comptes ne se connectent jamais : l'alignement des cartes sur Fedow (à la
    connexion) détacherait leur carte, car l'ancien Fedow ne connaît pas ce lien.
    / Created directly; these accounts never log in (Fedow alignment would detach the card).
    """
    compte_de_demo, _compte_cree = TibilletUser.objects.get_or_create(
        email=email,
        defaults={
            "username": email,
            "espece": TibilletUser.TYPE_HUM,
            "first_name": prenom,
            "last_name": nom,
        },
    )
    return compte_de_demo


def creer_les_imprimantes_de_preparation(point_de_vente):
    """
    Branche les commandes du restaurant de demo sur deux imprimantes Mock.
    / Wires the demo restaurant's orders to two Mock printers.

    Une commande sort en texte dans la console Celery : les plats sur « Cuisine (mock) »,
    les boissons et les snacks sur « Comptoir bar (mock) ».
    get_or_create : relancer la commande garde les reglages faits dans l'admin.
    / get_or_create: re-running keeps the settings made in the admin.

    :param point_de_vente: le point de vente « Restaurant »
    :return: la ligne a afficher (str)
    """
    categories_par_imprimante = {
        "Cuisine (mock)": ["Restauration"],
        "Comptoir bar (mock)": ["Alcools", "Softs", "Boissons chaudes", "Snacks"],
    }
    for nom_de_l_imprimante, noms_des_categories in categories_par_imprimante.items():
        imprimante, _creee = Printer.objects.get_or_create(
            name=nom_de_l_imprimante,
            defaults={"printer_type": Printer.MOCK, "dots_per_line": 576},
        )
        for categorie in CategorieProduct.objects.filter(name__in=noms_des_categories):
            ImprimanteDeCategorie.objects.get_or_create(
                categorie=categorie,
                point_de_vente=point_de_vente,
                defaults={"printer": imprimante},
            )
    return "  Commandes du restaurant : Cuisine (mock) et Comptoir bar (mock)"


class Command(BaseCommand):
    help = "Cree des donnees de test POS (categories, produits, prix, points de vente) pour un lieu."

    def add_arguments(self, parser):
        # Meme convention que pages/management/commands/charger_site_lespass.py.
        # / Same convention as charger_site_lespass.
        parser.add_argument(
            "--schema",
            default="lespass",
            help="Schema du lieu a remplir (defaut : lespass). / Venue schema (default: lespass).",
        )

    def handle(self, *args, **options):
        # Bootstrap de l'infrastructure FED V2 (tenant federation_fed + Asset FED + Product de recharge).
        # Idempotent : si deja present, ne recree rien. Necessaire pour les tests qui
        # utilisent la recharge V2 (Session 31).
        # / V2 FED infrastructure bootstrap. Idempotent. Needed for tests using V2 refill.
        # S6 : PAS de FED local (garde anti-FED-local). bootstrap_fed_asset cree un
        # Client.FED + tenant federation_fed, interdit en S6 (le FED reste sur le Fedow legacy).
        # L'import de call_command est commente avec son appel : garde depuis
        # `Asset.save()`, la commande leverait de toute facon AssetFedLocalInterdit.
        # / S6: no local FED. bootstrap_fed_asset skipped (FED stays on the legacy Fedow).
        # The call_command import is commented along with its call.
        # from django.core.management import call_command
        # call_command('bootstrap_fed_asset')

        # Le lieu vient de --schema, et de lui seul. On ignore VOLONTAIREMENT le schema
        # courant de la connexion : un FastTenantTestCase peut l'avoir laisse sur son
        # schema de test, et le « premier lieu non-public » (.first(), trie par UUID)
        # tombait sur un schema test_* au hasard. Les donnees y etaient ecrites pour de bon.
        # / The venue comes from --schema only. The connection's current schema is
        # deliberately ignored: it may be a leftover test schema, and ".first()" (sorted
        # by UUID) landed on a random test_* schema.
        schema = options["schema"]
        if not Client.objects.filter(schema_name=schema).exists():
            # CommandError et non un simple message : appelee par call_command dans un
            # test, la commande doit echouer bruyamment, pas rendre la main en silence.
            # / CommandError, not a message: under call_command it must fail loudly.
            raise CommandError(f"Aucun lieu avec le schema « {schema} ».")

        with schema_context(schema):
            self.stdout.write(f"Tenant : {schema}")

            # --- 7 categories de produits ---
            # Trois familles de boissons, chacune avec sa couleur et sa TVA :
            # - Softs : boissons sans alcool, TVA 10 %
            # - Alcools : bieres, vins, spiritueux, TVA 20 %
            # - Boissons chaudes : cafe, the, TVA 10 %
            # Restauration et Snacks : TVA 10 %.
            # Consigne et Cashless : pas de TVA (un depot rendu, des recharges).
            # La TVA de la categorie est le taux par defaut propose dans l'admin.
            # La caisse, elle, lit la TVA du produit (voir « TVA des produits » plus bas).
            # update_or_create pour mettre a jour icone, couleur et TVA d'une categorie existante.
            # / 6 product categories. Three drink families, each with its color and VAT:
            # softs 10 %, alcohols 20 %, hot drinks 10 %. Food and snacks 10 %.
            # Category VAT is the admin default; the POS reads the product VAT.
            tva_20, _ = Tva.objects.get_or_create(tva_rate=Decimal("20.00"))
            tva_10, _ = Tva.objects.get_or_create(tva_rate=Decimal("10.00"))

            # Les anciennes categories « Bar » et « Vins & Spiritueux » sont renommees
            # sur place : elles gardent leur uuid, donc les ventes deja faites aussi.
            # Sur une base neuve, ces deux lignes ne font rien.
            # / Old "Bar" and "Vins & Spiritueux" categories are renamed in place
            # (same uuid, past sales keep their category). No-op on a fresh database.
            CategorieProduct.objects.filter(name="Bar").update(name="Softs")
            CategorieProduct.objects.filter(name="Vins & Spiritueux").update(
                name="Alcools"
            )

            categorie_softs, _ = CategorieProduct.objects.update_or_create(
                name="Softs",
                defaults={
                    "icon": "local_drink",
                    "couleur_texte": "#FFFFFF",
                    "couleur_fond": "#0891B2",
                    "tva": tva_10,
                    "poid_liste": 0,
                },
            )
            categorie_alcools, _ = CategorieProduct.objects.update_or_create(
                name="Alcools",
                defaults={
                    "icon": "wine_bar",
                    "couleur_texte": "#FFFFFF",
                    "couleur_fond": "#7C3AED",
                    "tva": tva_20,
                    "poid_liste": 1,
                },
            )
            categorie_boissons_chaudes, _ = CategorieProduct.objects.update_or_create(
                name="Boissons chaudes",
                defaults={
                    "icon": "coffee",
                    "couleur_texte": "#FFFFFF",
                    "couleur_fond": "#78350F",
                    "tva": tva_10,
                    "poid_liste": 2,
                },
            )
            categorie_restauration, _ = CategorieProduct.objects.update_or_create(
                name="Restauration",
                defaults={
                    "icon": "restaurant",
                    "couleur_texte": "#FFFFFF",
                    "couleur_fond": "#EF4444",
                    "tva": tva_10,
                    "poid_liste": 3,
                },
            )
            categorie_snacks, _ = CategorieProduct.objects.update_or_create(
                name="Snacks",
                defaults={
                    "icon": "cookie",
                    "couleur_texte": "#000000",
                    "couleur_fond": "#F59E0B",
                    "tva": tva_10,
                    "poid_liste": 4,
                },
            )
            categorie_consigne, _ = CategorieProduct.objects.update_or_create(
                name="Consigne",
                defaults={
                    "icon": "recycling",
                    "couleur_texte": "#FFFFFF",
                    "couleur_fond": "#475569",
                    "poid_liste": 5,
                },
            )
            categorie_cashless, _ = CategorieProduct.objects.update_or_create(
                name="Cashless",
                defaults={
                    "icon": "account_balance_wallet",
                    "couleur_texte": "#FFFFFF",
                    "couleur_fond": "#10B981",
                    "poid_liste": 6,
                },
            )
            self.stdout.write(
                f"  Categories : {categorie_softs}, {categorie_restauration}, "
                f"{categorie_boissons_chaudes}, {categorie_snacks}, {categorie_alcools}, "
                f"{categorie_consigne}, {categorie_cashless}"
            )

            # --- Assets fedow_core (monnaie locale, cadeau, temps) ---
            # Le signal post_save cree automatiquement les Products de recharge
            # et les attache aux PV CASHLESS.
            # / fedow_core Assets (local currency, gift, time).
            # The post_save signal auto-creates top-up Products
            # and attaches them to CASHLESS POS.
            from fedow_core.models import Asset as FedowAsset
            from fedow_core.services import AssetService
            from fedow_connect.models import FedowConfig

            # Recuperer le vrai Client pour les FK tenant
            # / Get the real Client for tenant FKs
            tenant_client = Client.objects.get(schema_name=connection.schema_name)

            # Wallet du lieu : utiliser celui de FedowConfig si disponible,
            # sinon en creer un local (dev sans serveur Fedow).
            # / Venue wallet: use FedowConfig's if available,
            # otherwise create a local one (dev without Fedow server).
            fedow_config = FedowConfig.get_solo()
            if fedow_config.wallet:
                wallet_du_lieu = fedow_config.wallet
            else:
                # IMPORTANT : inclure `name` dans la lookup (pas en defaults),
                # sinon `get_or_create(origin=...)` crash avec MultipleObjectsReturned
                # des qu'un autre Wallet (ephemere, user…) partage le meme tenant origin.
                # / IMPORTANT: include `name` in lookup (not defaults), otherwise
                # `get_or_create(origin=...)` crashes with MultipleObjectsReturned
                # as soon as another Wallet (ephemeral, user…) shares the same tenant origin.
                wallet_du_lieu, _ = Wallet.objects.get_or_create(
                    origin=tenant_client,
                    name=f"Wallet {tenant_client.name}",
                )

            # Creer les 3 Assets si inexistants
            # / Create the 3 Assets if they don't exist
            for asset_def in [
                {
                    "name": "Monnaie locale",
                    "category": FedowAsset.TLF,
                    "currency_code": "EUR",
                },
                {"name": "Cadeau", "category": FedowAsset.TNF, "currency_code": "CAD"},
                {"name": "Temps", "category": FedowAsset.TIM, "currency_code": "TMP"},
            ]:
                asset_existant = FedowAsset.objects.filter(
                    tenant_origin=tenant_client,
                    category=asset_def["category"],
                    active=True,
                ).first()
                if asset_existant is None:
                    AssetService.creer_asset(
                        tenant=tenant_client,
                        name=asset_def["name"],
                        category=asset_def["category"],
                        currency_code=asset_def["currency_code"],
                        wallet_origin=wallet_du_lieu,
                    )
                    self.stdout.write(
                        f"  Asset cree : {asset_def['name']} ({asset_def['category']})"
                    )
                else:
                    self.stdout.write(
                        f"  Asset existant : {asset_existant.name} ({asset_existant.category})"
                    )

            # --- Assets supplémentaires pour tests cascade multi-asset ---
            # / Additional assets for multi-asset cascade tests
            #
            # IMPORTANT : on ne cree PAS d'Asset FED ici. Le FED est la monnaie
            # federee TiBillet UNIQUE dans tout le systeme, cree une seule fois
            # par bootstrap_fed_asset sur le tenant 'federation_fed'. La contrainte
            # DB partielle UniqueConstraint(category='FED') refuserait un doublon.
            # Les tests cascade multi-asset utilisent l'Asset FED global (lookup via
            # Asset.objects.filter(category=Asset.FED).first()) ou un TLF local.
            # / No FED Asset creation here. FED is the UNIQUE federated TiBillet
            # currency in the whole system, created once by bootstrap_fed_asset
            # on the 'federation_fed' tenant. DB partial UniqueConstraint would
            # reject a duplicate. Cascade tests use the global FED or a local TLF.
            for asset_def in [
                {
                    "name": "Points fidélité",
                    "category": FedowAsset.FID,
                    "currency_code": "PTS",
                },
            ]:
                asset_existant = FedowAsset.objects.filter(
                    tenant_origin=tenant_client,
                    category=asset_def["category"],
                    active=True,
                ).first()
                if asset_existant is None:
                    AssetService.creer_asset(
                        tenant=tenant_client,
                        name=asset_def["name"],
                        category=asset_def["category"],
                        currency_code=asset_def["currency_code"],
                        wallet_origin=wallet_du_lieu,
                    )
                    self.stdout.write(f"  Asset '{asset_def['name']}' créé")
                else:
                    self.stdout.write(
                        f"  Asset existant : {asset_existant.name} ({asset_existant.category})"
                    )

            # --- Produits POS avec prix et icones ---
            # Chaque produit a une icone Material. Il n'a pas de couleur propre :
            # la caisse affiche la couleur de sa categorie.
            # / POS products with prices and icons.
            # Each product has a Material icon and no own color: the POS shows its category color.
            products_data = [
                # --- Softs (sans alcool) ---
                {
                    "name": "Coca",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_softs,
                    "icon_pos": "local_drink",
                    "prix": Decimal("3.00"),
                },
                {
                    "name": "Eau",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_softs,
                    "icon_pos": "water_drop",
                    "prix": Decimal("1.50"),
                },
                {
                    "name": "Jus d'orange",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_softs,
                    "icon_pos": "water_full",
                    "prix": Decimal("3.50"),
                },
                {
                    "name": "Limonade",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_softs,
                    "icon_pos": "celebration",
                    "prix": Decimal("2.50"),
                },
                # --- Restauration ---
                {
                    "name": "Pizza",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_restauration,
                    "icon_pos": "local_pizza",
                    "prix": Decimal("12.00"),
                },
                {
                    "name": "Burger",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_restauration,
                    "icon_pos": "restaurant",
                    "prix": Decimal("11.00"),
                },
                {
                    "name": "Sandwich",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_restauration,
                    "icon_pos": "bakery_dining",
                    "prix": Decimal("8.00"),
                },
                {
                    "name": "Salade",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_restauration,
                    "icon_pos": "eco",
                    "prix": Decimal("7.00"),
                },
                # --- Boissons chaudes ---
                {
                    "name": "Cafe",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_boissons_chaudes,
                    "icon_pos": "coffee",
                    "prix": Decimal("2.00"),
                },
                {
                    "name": "The",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_boissons_chaudes,
                    "icon_pos": "emoji_food_beverage",
                    "prix": Decimal("2.50"),
                },
                {
                    "name": "Cappuccino",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_boissons_chaudes,
                    "icon_pos": "coffee",
                    "prix": Decimal("3.50"),
                },
                # --- Snacks ---
                {
                    "name": "Chips",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_snacks,
                    "icon_pos": "donut_small",
                    "prix": Decimal("2.00"),
                },
                {
                    "name": "Cacahuetes",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_snacks,
                    "icon_pos": "potted_plant",
                    "prix": Decimal("1.50"),
                },
                {
                    "name": "Cookies",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_snacks,
                    "icon_pos": "cookie",
                    "prix": Decimal("2.00"),
                },
                # --- Alcools : biere, vins, spiritueux ---
                {
                    "name": "Biere",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_alcools,
                    "icon_pos": "sports_bar",
                    "prix": Decimal("5.00"),
                },
                {
                    "name": "Vin rouge",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_alcools,
                    "icon_pos": "wine_bar",
                    "prix": Decimal("5.00"),
                },
                {
                    "name": "Vin blanc",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_alcools,
                    "icon_pos": "glass_cup",
                    "prix": Decimal("5.00"),
                },
                {
                    "name": "Pastis",
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_alcools,
                    "icon_pos": "local_drink",
                    "prix": Decimal("4.00"),
                },
                # --- Cashless : recharges ---
                # Les produits de recharge sont crees automatiquement par le signal
                # post_save sur fedow_core.Asset (voir bloc Asset ci-dessus).
                # / Cashless top-up products are auto-created by the Asset post_save signal.
            ]

            for product_data in products_data:
                prix_value = product_data.pop("prix")
                # subscription_type est un champ de Price, pas de Product
                # / subscription_type is a Price field, not a Product field
                subscription_type = product_data.pop("subscription_type", Price.NA)
                product, created = Product.objects.get_or_create(
                    name=product_data["name"],
                    defaults=product_data,
                )
                if created:
                    # Cree le tarif associe (prix en euros, DecimalField)
                    # / Create associated price (in euros, DecimalField)
                    Price.objects.create(
                        product=product,
                        name=f"Tarif {product.name}",
                        prix=prix_value,
                        subscription_type=subscription_type,
                    )
                    self.stdout.write(
                        f"  Produit cree : {product.name} ({prix_value} EUR)"
                    )
                else:
                    # Met a jour les champs POS si le produit existe deja
                    # / Update POS fields if product already exists
                    pos_fields_to_update = {
                        key: value
                        for key, value in product_data.items()
                        if key != "name"
                    }
                    for field_name, field_value in pos_fields_to_update.items():
                        setattr(product, field_name, field_value)
                    product.save(update_fields=list(pos_fields_to_update.keys()))
                    self.stdout.write(f"  Produit mis a jour : {product.name}")

            # --- Produits speciaux pour tester multi-tarif, poids/mesure, prix libre ---
            # Ces produits ont des configurations speciales qui ne rentrent pas dans la boucle generique.
            # / Special products for testing multi-rate, weight/volume, free price.
            # These products have special configurations that don't fit the generic loop.

            # 1. Blonde Pression — 2 tarifs (Pinte/Demi), stock en CL avec contenance
            # Teste le multi-clic overlay + decrementation stock classique.
            # / Tests multi-click overlay + classic stock decrement.
            blonde_pression, created_blonde = Product.objects.get_or_create(
                name="Blonde Pression",
                defaults={
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_alcools,
                    "icon_pos": "sports_bar",
                },
            )
            if created_blonde:
                Price.objects.create(
                    product=blonde_pression,
                    name="Pinte",
                    prix=Decimal("7.00"),
                    contenance=50,  # 50 cl par pinte
                    order=1,
                )
                Price.objects.create(
                    product=blonde_pression,
                    name="Demi",
                    prix=Decimal("4.00"),
                    contenance=25,  # 25 cl par demi
                    order=2,
                )
                # Stock en centilitres : un fut de 3000 cl (30 litres)
                # / Stock in centiliters: a 3000 cl keg (30 liters)
                from inventaire.models import Stock, UniteStock

                Stock.objects.get_or_create(
                    product=blonde_pression,
                    defaults={
                        "quantite": 3000,
                        "unite": UniteStock.CL,
                        "seuil_alerte": 500,
                        "autoriser_vente_hors_stock": False,
                    },
                )
                self.stdout.write(
                    "  Produit cree : Blonde Pression (Pinte 7€ + Demi 4€, stock 3000cl)"
                )
            else:
                # Sur une base existante, la Blonde Pression rejoint aussi les Alcools.
                # / On an existing database, Blonde Pression also moves to Alcohols.
                blonde_pression.categorie_pos = categorie_alcools
                blonde_pression.save(update_fields=["categorie_pos"])
                self.stdout.write("  Produit existant : Blonde Pression")

            # 2. Cacahuetes en vrac — poids_mesure, prix au kg, stock en GR
            # Teste le pave numerique poids/mesure + decrementation stock par weight_quantity.
            # / Tests numpad weight/volume + stock decrement by weight_quantity.
            cacahuetes_vrac, created_caca = Product.objects.get_or_create(
                name="Cacahuetes en vrac",
                defaults={
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_snacks,
                    "icon_pos": "potted_plant",
                },
            )
            if created_caca:
                Price.objects.create(
                    product=cacahuetes_vrac,
                    name="Au poids",
                    prix=Decimal("12.00"),  # 12 EUR/kg
                    poids_mesure=True,
                    order=1,
                )
                from inventaire.models import Stock, UniteStock

                Stock.objects.get_or_create(
                    product=cacahuetes_vrac,
                    defaults={
                        "quantite": 5000,  # 5 kg en grammes
                        "unite": UniteStock.GR,
                        "seuil_alerte": 500,
                        "autoriser_vente_hors_stock": False,
                    },
                )
                self.stdout.write(
                    "  Produit cree : Cacahuetes en vrac (12€/kg, stock 5000g)"
                )
            else:
                self.stdout.write("  Produit existant : Cacahuetes en vrac")

            # 3. Affiche A4 — 2 tarifs : prix fixe + prix libre (merchandising)
            # Teste le prix libre dans l'overlay qui reste ouvert apres chaque ajout.
            # / Tests free price in the overlay that stays open after each add.
            affiche_a4, created_affiche = Product.objects.get_or_create(
                name="Affiche A4",
                defaults={
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_snacks,
                    "icon_pos": "image",
                },
            )
            if created_affiche:
                Price.objects.create(
                    product=affiche_a4,
                    name="Standard",
                    prix=Decimal("5.00"),
                    order=1,
                )
                Price.objects.create(
                    product=affiche_a4,
                    name="Prix libre",
                    prix=Decimal("2.00"),  # minimum 2€
                    free_price=True,
                    order=2,
                )
                self.stdout.write(
                    "  Produit cree : Affiche A4 (Standard 5€ + Prix libre min 2€)"
                )
            else:
                self.stdout.write("  Produit existant : Affiche A4")

            # 4. Vin en vrac — mono-tarif poids_mesure en CL, stock en CL
            # Teste que multi_tarif=True est force meme avec 1 seul tarif si poids_mesure=True.
            # Teste aussi l'unite CL (vs GR pour les cacahuetes).
            # / Tests that multi_tarif=True is forced even with 1 price if poids_mesure=True.
            # Also tests CL unit (vs GR for peanuts).
            vin_vrac, created_vin = Product.objects.get_or_create(
                name="Vin en vrac",
                defaults={
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_alcools,
                    "icon_pos": "liquor",
                },
            )
            if created_vin:
                Price.objects.create(
                    product=vin_vrac,
                    name="Au litre",
                    prix=Decimal("8.00"),  # 8 EUR/L
                    poids_mesure=True,
                    order=1,
                )
                from inventaire.models import Stock, UniteStock

                Stock.objects.get_or_create(
                    product=vin_vrac,
                    defaults={
                        "quantite": 2000,  # 20 litres en centilitres
                        "unite": UniteStock.CL,
                        "seuil_alerte": 200,
                        "autoriser_vente_hors_stock": False,
                    },
                )
                self.stdout.write("  Produit cree : Vin en vrac (8€/L, stock 2000cl)")
            else:
                self.stdout.write("  Produit existant : Vin en vrac")

            # 5. Vider la carte — bouton special POS Cashless (methode_caisse=VC)
            # Le produit systeme "Remboursement carte" est cree a la demande par
            # services_refund.get_or_create_product_remboursement() sans champs POS.
            # On l'enrichit ici pour qu'il s'affiche comme tuile cliquable au POS.
            # Le clic declenche un flow JS dedie (vider_carte.js) : scan NFC, preview,
            # confirmation, remboursement total des assets de la carte.
            # / Empty Card — special button on Cashless POS (methode_caisse=VC).
            # The system product is created on demand without POS fields. Enrich it
            # here so it shows as a clickable tile. Click triggers a dedicated JS flow
            # (vider_carte.js): NFC scan, preview, confirm, full asset refund.
            from BaseBillet.services_refund import get_or_create_product_remboursement

            produit_vider_carte = get_or_create_product_remboursement()
            produit_vider_carte.categorie_pos = categorie_cashless
            # Pas de couleur propre : la tuile prend la couleur de la categorie Cashless.
            # / No own color: the tile uses the Cashless category color.
            produit_vider_carte.couleur_fond_pos = None
            produit_vider_carte.couleur_texte_pos = None
            produit_vider_carte.icon_pos = "ink_eraser"
            produit_vider_carte.publish = True
            produit_vider_carte.save(
                update_fields=[
                    "categorie_pos",
                    "couleur_fond_pos",
                    "couleur_texte_pos",
                    "icon_pos",
                    "publish",
                ]
            )
            # Price systeme a 0 — necessaire pour que la tuile apparaisse dans le POS
            # (filtre _construire_donnees_articles exige un Price publish=True, asset=null).
            # Le clic est intercepte par vider_carte.js AVANT addArticle, donc le prix
            # affiche n'a pas d'impact fonctionnel.
            # / System Price at 0 — required for tile to show in POS (filter requires
            # a published EUR Price). Click is intercepted by vider_carte.js before
            # addArticle, so displayed price has no functional impact.
            Price.objects.get_or_create(
                product=produit_vider_carte,
                name="Refund",
                defaults={"prix": Decimal(0), "publish": True},
            )
            self.stdout.write(
                f"  Produit Vider Carte enrichi (PV Cashless) : {produit_vider_carte.name}"
            )

            # --- La consigne : deux produits, un pour chaque sens ---
            # On encaisse la consigne comme une vente ordinaire, et on la rend avec un
            # produit dont le prix est NEGATIF et la methode `RETOUR_CONSIGNE`.
            # / Two products, one per direction: the deposit is collected as an ordinary
            #   sale, and returned by a NEGATIVE-priced RETOUR_CONSIGNE product.
            #
            # L'asset se pose sur le PRODUIT, jamais sur le prix : `_extraire_articles_du_panier`
            # ne retient que les Price sans asset, un prix porteur d'asset serait ignore
            # en silence. Il designe la monnaie a crediter quand le client rend sa
            # consigne sur sa carte.
            # / The asset belongs to the PRODUCT: a Price carrying an asset is silently
            #   skipped by the cart. It names the currency credited on a cashless return.
            asset_local = FedowAsset.objects.filter(
                tenant_origin=tenant_client, category=FedowAsset.TLF, active=True
            ).first()

            produit_consigne, consigne_creee = Product.objects.get_or_create(
                name="Consigne",
                defaults={
                    "methode_caisse": Product.VENTE,
                    "categorie_pos": categorie_consigne,
                    "icon_pos": "recycling",
                },
            )
            if consigne_creee:
                Price.objects.create(
                    product=produit_consigne,
                    name="Gobelet",
                    prix=Decimal("1.00"),
                    order=1,
                )
                self.stdout.write("  Produit cree : Consigne (1,00 EUR)")
            else:
                # Sur une base existante, la consigne rejoint sa propre categorie.
                # / On an existing database, the deposit moves to its own category.
                produit_consigne.categorie_pos = categorie_consigne
                produit_consigne.save(update_fields=["categorie_pos"])
                self.stdout.write("  Produit existant : Consigne")

            produit_retour_consigne, retour_cree = Product.objects.get_or_create(
                name="Retour Consigne",
                defaults={
                    "methode_caisse": Product.RETOUR_CONSIGNE,
                    "categorie_pos": categorie_consigne,
                    "asset": asset_local,
                    "consigne_remboursee": produit_consigne,
                    "icon_pos": "undo",
                },
            )
            # Le retour rembourse le gobelet « Consigne » : la caisse rend son prix.
            # Sans ce lien, la caisse n'affiche pas la tuile du retour. Un « Retour
            # Consigne » déjà présent sans lien est relié ici : la commande est rejouable.
            # / The return refunds the "Consigne" cup. Without this link the register
            #   shows no tile. An existing unlinked return is linked here.
            if produit_retour_consigne.consigne_remboursee_id is None:
                produit_retour_consigne.consigne_remboursee = produit_consigne
                produit_retour_consigne.save(update_fields=["consigne_remboursee"])
            if retour_cree:
                # Ce prix propre du retour n'est pas lu par la caisse : elle rend le prix
                # du gobelet relié (`consigne_remboursee`, D11), sur la tuile, le total,
                # les espèces rendues et le recrédit de la carte.
                # / The return's own price is not read by the register: it gives back
                #   the linked cup's price (D11).
                Price.objects.create(
                    product=produit_retour_consigne,
                    name="Gobelet",
                    prix=Decimal("-1.00"),
                    order=1,
                )
                self.stdout.write("  Produit cree : Retour Consigne (-1,00 EUR)")
            else:
                produit_retour_consigne.categorie_pos = categorie_consigne
                produit_retour_consigne.save(update_fields=["categorie_pos"])
                self.stdout.write("  Produit existant : Retour Consigne")

            # --- Produits avec tarifs non-fiduciaires (TIM, FID) ---
            # / Products with non-fiduciary prices (TIM, FID)
            asset_tim = FedowAsset.objects.filter(
                tenant_origin=tenant_client, category=FedowAsset.TIM, active=True
            ).first()
            asset_fid = FedowAsset.objects.filter(
                tenant_origin=tenant_client, category=FedowAsset.FID, active=True
            ).first()

            # Machine 3D : 1 TIM uniquement
            produit_machine_3d, machine_creee = Product.objects.get_or_create(
                name="Machine 3D",
                defaults={
                    "categorie_article": Product.NONE,
                    "methode_caisse": Product.VENTE,
                    "poids": 50,
                },
            )
            if machine_creee and asset_tim:
                Price.objects.create(
                    product=produit_machine_3d,
                    name="1 heure",
                    prix=Decimal("1.00"),
                    non_fiduciaire=True,
                    asset=asset_tim,
                    publish=True,
                )
                self.stdout.write("  Produit 'Machine 3D' créé (1 TIM)")
            else:
                self.stdout.write("  Produit existant : Machine 3D")

            # Pin's TiBillet : 300 FID uniquement
            produit_pins, pins_cree = Product.objects.get_or_create(
                name="Pin's TiBillet",
                defaults={
                    "categorie_article": Product.NONE,
                    "methode_caisse": Product.VENTE,
                    "poids": 51,
                },
            )
            if pins_cree and asset_fid:
                Price.objects.create(
                    product=produit_pins,
                    name="300 points",
                    prix=Decimal("300.00"),
                    non_fiduciaire=True,
                    asset=asset_fid,
                    publish=True,
                )
                self.stdout.write("  Produit 'Pin's TiBillet' créé (300 FID)")
            else:
                self.stdout.write("  Produit existant : Pin's TiBillet")

            # Bière : ajouter tarif bénévole TIM en plus du tarif EUR existant
            produit_biere_tim = Product.objects.filter(name="Biere").first()
            if produit_biere_tim and asset_tim:
                tarif_tim_existant = Price.objects.filter(
                    product=produit_biere_tim, non_fiduciaire=True, asset=asset_tim
                ).exists()
                if not tarif_tim_existant:
                    Price.objects.create(
                        product=produit_biere_tim,
                        name="Bénévole",
                        prix=Decimal("1.00"),
                        non_fiduciaire=True,
                        asset=asset_tim,
                        publish=True,
                    )
                    self.stdout.write("  Tarif 'Bénévole 1 TIM' ajouté à Biere")
                else:
                    self.stdout.write("  Tarif TIM existant sur Biere")

            # --- Produits adhesion ---
            # Les produits adhesion ne sont PAS crees ici.
            # Ils sont crees par demo_data_v2.py (ou par l'admin dans l'interface).
            # Le PV de type ADHESION les charge dynamiquement via
            # Product.objects.filter(categorie_article=ADHESION, publish=True).
            # / Membership products are NOT created here.
            # They are created by demo_data_v2.py (or by admin in the interface).
            # The ADHESION-typed POS loads them dynamically.
            nb_adhesions = Product.objects.filter(
                categorie_article=Product.ADHESION,
                publish=True,
            ).count()
            self.stdout.write(
                f"  Adhesions existantes : {nb_adhesions} produit(s) publies"
            )

            # --- Imprimante Mock (dev/test) ---
            # Affiche les tickets en ASCII dans la console Celery.
            # / Mock printer (dev/test): prints tickets as ASCII art in the Celery console.
            imprimante_mock, created_mock = Printer.objects.update_or_create(
                name="Console (mock)",
                defaults={
                    "printer_type": Printer.MOCK,
                    "dots_per_line": 576,
                    "active": True,
                },
            )
            if created_mock:
                self.stdout.write(f"  Imprimante mock creee : {imprimante_mock.name}")
            else:
                self.stdout.write(
                    f"  Imprimante mock existante : {imprimante_mock.name}"
                )

            # --- Rattacher l'imprimante mock aux terminaux deja appaires ---
            #
            # L'imprimante appartient au TERMINAL, pas au point de vente : en festival,
            # vingt tablettes encaissent sur le meme point de vente et chacune a la sienne.
            # Un point de vente ne peut donc pas porter d'imprimante.
            #
            # Consequence en dev : tant qu'aucun appareil n'est appaire (code PIN), il n'y a
            # aucun terminal, donc rien n'imprime. On rattache l'imprimante mock aux
            # terminaux qui existent deja, pour que l'impression soit testable sans materiel.
            # / The printer belongs to the TERMINAL, not the point of sale. In dev, nothing
            # prints until a device is paired. Attach the mock printer to existing terminals.
            terminaux_sans_imprimante = Terminal.objects.filter(printer__isnull=True)
            nombre_de_terminaux_equipes = terminaux_sans_imprimante.update(
                printer=imprimante_mock,
            )

            if nombre_de_terminaux_equipes:
                self.stdout.write(
                    f"  Imprimante mock rattachee a {nombre_de_terminaux_equipes} terminal(aux)"
                )
            else:
                self.stdout.write(
                    "  Aucun terminal appaire : rien n'imprimera tant qu'un appareil "
                    "n'aura pas ete appaire par code PIN (admin > Appairage de terminal)."
                )

            # --- TVA des produits de caisse ---
            # La caisse lit la TVA du PRODUIT (`Product.tva`), jamais celle de la
            # categorie ; sans elle, c'est le taux par defaut du lieu (0 en demo).
            # Alcool a 20 %, le reste a 10 %. Les recharges, adhesions, la consigne et
            # « Vider la carte » restent sans TVA. Mis a jour aussi sur une base
            # existante. `update()` : aucun signal, aucun appel Stripe.
            # / POS reads the PRODUCT's VAT. Alcohol 20 %, the rest 10 %. Top-ups,
            # memberships, deposit and "empty card" keep no VAT.
            noms_des_produits_d_alcool = [
                "Biere",
                "Blonde Pression",
                "Vin rouge",
                "Vin blanc",
                "Vin en vrac",
                "Pastis",
            ]
            noms_des_produits_a_10_pour_cent = [
                "Coca",
                "Eau",
                "Jus d'orange",
                "Limonade",
                "Pizza",
                "Burger",
                "Sandwich",
                "Salade",
                "Cafe",
                "The",
                "Cappuccino",
                "Chips",
                "Cacahuetes",
                "Cookies",
                "Cacahuetes en vrac",
                "Affiche A4",
            ]
            Product.objects.filter(
                name__in=noms_des_produits_d_alcool, methode_caisse=Product.VENTE
            ).update(tva=tva_20)
            Product.objects.filter(
                name__in=noms_des_produits_a_10_pour_cent, methode_caisse=Product.VENTE
            ).update(tva=tva_10)
            self.stdout.write("  TVA des produits : alcool 20 %, le reste 10 %")

            # --- Compte comptable des categories de caisse ---
            # Sans compte, un produit vendu de ces categories bloque le FEC, l'API
            # comptable et « Plan complet ? » (« le produit … n'a pas de compte »).
            # Toutes au 707000 (ventes de marchandises). Billetterie et Cashless n'en ont
            # pas besoin : les regles du plan donnent 706000 et 419100.
            # / Without an account, a product sold in these categories blocks the FEC,
            # the accounting API and "Complete plan?". All to 707000.
            s_assurer_que_le_plan_existe()
            compte_des_ventes_de_marchandises = CompteComptable.objects.get(
                numero_de_compte="707000"
            )
            CategorieProduct.objects.filter(
                pk__in=[
                    categorie_softs.pk,
                    categorie_restauration.pk,
                    categorie_boissons_chaudes.pk,
                    categorie_snacks.pk,
                    categorie_alcools.pk,
                    categorie_consigne.pk,
                ]
            ).update(compte_comptable=compte_des_ventes_de_marchandises)
            self.stdout.write("  Categories de caisse reliees au compte 707000")

            # --- Points de vente ---
            # update_or_create pour mettre a jour l'icone meme si le PDV existait avant.
            # get_or_create n'applique les defaults qu'a la creation.
            # / update_or_create to also update the icon on already-existing POS.
            # get_or_create only applies defaults on creation.
            pdv_bar, _ = PointDeVente.objects.update_or_create(
                name="Bar",
                defaults={
                    "icon": "local_bar",
                    "comportement": PointDeVente.DIRECT,
                    "afficher_les_prix": True,
                    "accepte_especes": True,
                    "accepte_carte_bancaire": True,
                    "accepte_cheque": False,
                    "poid_liste": 0,
                },
            )
            # Restaurant : le point de vente du mode tables. La caisse s'ouvre sur la
            # grille des tables, et il prend des commandes (additions de table).
            # / Restaurant: the table-mode POS. Opens on the table grid, takes orders.
            pdv_restaurant, _ = PointDeVente.objects.update_or_create(
                name="Restaurant",
                defaults={
                    "icon": "restaurant",
                    "comportement": PointDeVente.RESTAURANT,
                    "afficher_les_prix": True,
                    "accepte_especes": True,
                    "accepte_carte_bancaire": True,
                    "accepte_cheque": False,
                    "poid_liste": 1,
                },
            )

            self.stdout.write(creer_les_imprimantes_de_preparation(pdv_restaurant))

            # --- Points de vente retires de la demo ---
            # La demo garde quatre points de vente : Bar, Restaurant, Accueil
            # Festival (billetterie) et Adhesions. « Terrasse » et « Mix » ne sont plus
            # crees. Dans une base qui les a deja, des ventes peuvent pointer vers eux :
            # on ne les supprime pas, on les cache de l'ecran de choix de la caisse.
            # / The demo keeps four POS. "Terrasse" and "Mix" are no longer created.
            #   An existing database may have sales on them: hide them, never delete.
            PointDeVente.objects.filter(name__in=["Terrasse", "Mix"]).update(
                hidden=True
            )

            # --- Tables definitives de la demo (mode restaurant) ---
            # Le point de vente « Restaurant » prend des commandes : il affiche toutes
            # les tables non archivees du lieu. Trois tables definitives, dans une
            # categorie « Salle », pour tester a la main les additions de table, le
            # partage et la cloture. get_or_create par nom : relancer la commande ne
            # cree pas de doublon et ne touche pas au statut d'une table deja occupee.
            # Le update() range dans « Salle » les tables d'une base plus ancienne, et
            # les rend definitives et visibles (une table du meme nom a pu etre creee
            # ephemere ou archivee), sans toucher a leur statut.
            # / Definitive demo tables (restaurant mode), idempotent by name.
            categorie_des_tables_de_la_salle, _ = CategorieTable.objects.get_or_create(
                name="Salle",
                defaults={"icon": "restaurant"},
            )
            noms_des_tables_de_demo = ["Table 1", "Table 2", "Table 3"]
            for poids_de_la_table, nom_de_la_table in enumerate(noms_des_tables_de_demo):
                Table.objects.get_or_create(
                    name=nom_de_la_table,
                    defaults={
                        "categorie": categorie_des_tables_de_la_salle,
                        "poids": poids_de_la_table,
                        "statut": Table.LIBRE,
                        "ephemere": False,
                    },
                )
            Table.objects.filter(name__in=noms_des_tables_de_demo).update(
                categorie=categorie_des_tables_de_la_salle,
                ephemere=False,
                archive=False,
            )
            self.stdout.write(
                f"  Tables de demo : {', '.join(noms_des_tables_de_demo)}"
            )

            # EN SOMMEIL : le point de vente Cashless n'est plus cree. Les recharges
            # et le vidage de carte se font depuis le bouton « check carte », sur
            # tous les points de vente. Ce code est garde : il pourra servir a vendre
            # des recharges dans le panier (par exemple recharge + adhesion).
            # / DORMANT: the Cashless POS is no longer created ("check card" replaces
            #   it). Kept to sell top-ups in the cart later.
            #
            # # PV Cashless : charge automatiquement les recharges (type CASHLESS)
            # # Les articles du M2M sont charges en plus.
            # # / Cashless POS: auto-loads top-up products (CASHLESS type)
            # # M2M articles are loaded in addition.
            # # accepte_especes et accepte_carte_bancaire = True :
            # # les recharges euros (RE) doivent etre payees en especes ou CB.
            # # Les recharges cadeau (RC) et temps (TM) sont gratuites (auto-creditees).
            # # / accepte_especes and accepte_carte_bancaire = True:
            # # euro top-ups (RE) must be paid with cash or card.
            # # Gift (RC) and time (TM) top-ups are free (auto-credited).
            # pdv_cashless, _ = PointDeVente.objects.update_or_create(
            #     name="Cashless",
            #     defaults={
            #         "icon": "account_balance_wallet",
            #         "comportement": PointDeVente.CASHLESS,
            #         "service_direct": True,
            #         "afficher_les_prix": True,
            #         "accepte_especes": True,
            #         "accepte_carte_bancaire": True,
            #         "accepte_cheque": False,
            #         "accepte_commandes": False,
            #         "poid_liste": 3,
            #     },
            # )

            # PV Adhesion : charge automatiquement tous les produits adhesion (type ADHESION)
            # Les articles du M2M sont charges en plus.
            # / Membership POS: auto-loads all membership products (ADHESION type)
            # M2M articles are loaded in addition.
            pdv_adhesion, _ = PointDeVente.objects.update_or_create(
                name="Adhesions",
                defaults={
                    "icon": "badge",
                    "comportement": PointDeVente.ADHESION,
                    "afficher_les_prix": True,
                    "accepte_especes": True,
                    "accepte_carte_bancaire": True,
                    "accepte_cheque": False,
                    "poid_liste": 4,
                },
            )
            # Ajouter les produits adhesion publies au M2M du PV
            # / Add published membership products to the POS M2M
            produits_adhesion = Product.objects.filter(
                categorie_article=Product.ADHESION, publish=True
            )
            pdv_adhesion.products.add(*produits_adhesion)

            # Produit adhesion de demo « Adhesion Test Mix » : les ventes de demo (plus
            # bas, mode TEST) en vendent deux. Le PV Adhesions le charge avec les
            # autres produits adhesion publies.
            # / Demo membership product, sold by the demo sales below (TEST mode).
            produit_adhesion_mix, created_adh_mix = Product.objects.get_or_create(
                name="Adhesion Test Mix",
                defaults={
                    "categorie_article": Product.ADHESION,
                    "publish": True,
                    "icon_pos": "badge",
                },
            )
            if created_adh_mix:
                Price.objects.create(
                    product=produit_adhesion_mix,
                    name="Annuelle Test",
                    prix=Decimal("20.00"),
                    subscription_type=Price.YEAR,
                )
                self.stdout.write(
                    f"  Produit adhesion Mix cree : {produit_adhesion_mix.name}"
                )

            # --- Couleur des articles : celle de leur categorie ---
            # Un article sans couleur propre prend la couleur de sa categorie
            # (voir laboutik/views.py, _construire_donnees_articles).
            # Les get_or_create ci-dessus ne touchent pas un produit qui existe deja.
            # On vide donc ici les couleurs, pour qu'une base existante suive aussi.
            # Les recharges (creees par le signal Asset) gardent leur couleur.
            # / Articles use their category color. Clear own colors here so an
            # existing database follows too. Top-ups (Asset signal) keep theirs.
            noms_des_produits_des_fixtures = []
            for donnees_du_produit in products_data:
                noms_des_produits_des_fixtures.append(donnees_du_produit["name"])
            noms_des_produits_des_fixtures += [
                "Blonde Pression",
                "Cacahuetes en vrac",
                "Affiche A4",
                "Vin en vrac",
                "Consigne",
                "Retour Consigne",
                "Adhesion Test Mix",
            ]
            Product.objects.filter(name__in=noms_des_produits_des_fixtures).update(
                couleur_fond_pos=None, couleur_texte_pos=None
            )
            self.stdout.write("  Couleur des articles : celle de leur categorie")

            # --- PV Billetterie (type BILLETTERIE) ---
            # Le PV de type BILLETTERIE construit ses articles depuis les events futurs.
            # Pas besoin de creer des Products billet ici — les events de demo_data_v2
            # fournissent les articles automatiquement.
            # Les articles M2M (Biere, Eau) sont charges en plus.
            # / BILLETTERIE POS builds articles from future events.
            # No need to create ticket Products here — demo_data_v2 events
            # provide articles automatically.
            # M2M articles (Beer, Water) are loaded in addition.
            produit_biere = Product.objects.filter(
                name="Biere", methode_caisse=Product.VENTE
            ).first()
            produit_eau = Product.objects.filter(
                name="Eau", methode_caisse=Product.VENTE
            ).first()
            pdv_festival, _ = PointDeVente.objects.update_or_create(
                name="Accueil Festival",
                defaults={
                    "icon": "confirmation_number",
                    "comportement": PointDeVente.BILLETTERIE,
                    "afficher_les_prix": True,
                    "accepte_especes": True,
                    "accepte_carte_bancaire": True,
                    "accepte_cheque": False,
                    "poid_liste": 6,
                },
            )
            # Articles M2M : boissons classiques disponibles en plus des billets
            # / M2M articles: classic drinks available in addition to tickets
            produits_festival = [p for p in [produit_biere, produit_eau] if p]
            pdv_festival.products.set(produits_festival)

            self.stdout.write(
                f"  PV Accueil Festival (BILLETTERIE) : {pdv_festival.products.count()} articles M2M"
            )

            # Associe les produits aux points de vente
            # / Link products to points of sale
            all_pos_products = Product.objects.filter(methode_caisse__isnull=False)
            bar_products = all_pos_products.filter(
                categorie_pos__in=[
                    categorie_softs,
                    categorie_alcools,
                    categorie_snacks,
                    categorie_consigne,
                ]
            )
            restaurant_products = all_pos_products.filter(
                categorie_pos__in=[
                    categorie_softs,
                    categorie_restauration,
                    categorie_boissons_chaudes,
                    categorie_alcools,
                    categorie_snacks,
                    categorie_consigne,
                ]
            )
            # Les produits cashless sont geres par le signal Asset, pas par .set()
            # / Cashless products are managed by the Asset signal, not by .set()

            # Bar : softs, alcools, snacks, consigne
            # / Bar: softs, alcohols, snacks, deposit
            pdv_bar.products.set(bar_products)
            # Bar : aussi les ventes hors argent de la demo, « Machine 3D » (vendue en
            # temps) et « Pin's TiBillet » (vendu en points). Ajoutes APRES le .set()
            # ci-dessus, qui remplace tout le M2M a chaque lancement.
            # / Bar: also the demo non-money sales (time, points), added after .set().
            if produit_machine_3d:
                pdv_bar.products.add(produit_machine_3d)
            if produit_pins:
                pdv_bar.products.add(produit_pins)

            # Restaurant : les plats, les boissons chaudes et tout ce que vend le bar.
            # Une table commande a manger et a boire.
            # / Restaurant: dishes, hot drinks and everything the bar sells.
            pdv_restaurant.products.set(restaurant_products)

            # EN SOMMEIL : les recharges ne sont plus rattachees au point de vente Cashless. Les recharges
            # et le vidage de carte se font depuis le bouton « check carte », sur
            # tous les points de vente. Ce code est garde : il pourra servir a vendre
            # des recharges dans le panier (par exemple recharge + adhesion).
            # / DORMANT: top-ups are no longer attached to the Cashless POS ("check card" replaces
            #   it). Kept to sell top-ups in the cart later.
            #
            # # Cashless : les produits de recharge sont crees par le signal Asset.
            # # Comme les Assets sont crees AVANT les PV, le signal n'a pas pu
            # # les attacher automatiquement. On les ajoute ici.
            # # / Cashless: top-up products are created by the Asset signal.
            # # Since Assets are created BEFORE POS, the signal couldn't
            # # auto-attach them. We add them here.
            # produits_recharge = Product.objects.filter(
            #     asset__isnull=False,
            #     methode_caisse__in=[
            #         Product.RECHARGE_EUROS,
            #         Product.RECHARGE_CADEAU,
            #         Product.RECHARGE_TEMPS,
            #     ],
            # )
            # for produit_recharge in produits_recharge:
            #     pdv_cashless.products.add(produit_recharge)
            # # Ajouter le bouton "Vider la carte" au PV Cashless
            # # / Add the "Empty card" button to Cashless POS
            # pdv_cashless.products.add(produit_vider_carte)

            self.stdout.write(
                f"  Points de vente : "
                f"{pdv_bar} ({bar_products.count()} produits), "
                f"{pdv_restaurant} ({restaurant_products.count()} produits), "
                f"{pdv_adhesion} ({pdv_adhesion.products.count()} produits), "
                f"{pdv_festival} ({pdv_festival.products.count()} produits)"
            )

            # --- Cartes primaires (uniquement en mode TEST) ---
            # Les cartes NFC de test permettent de simuler le scan en dev.
            # Les tag_id viennent de settings (DEMO_TAGID_*).
            # / Primary cards (TEST mode only)
            # Test NFC cards allow simulating scans in dev.
            if not settings.TEST:
                self.stdout.write(
                    "  Mode TEST inactif : pas de creation de cartes primaires."
                )
                self.stdout.write(
                    self.style.SUCCESS("Donnees de test POS creees avec succes.")
                )
                return

            self.stdout.write("  Mode TEST actif : creation des cartes primaires...")

            # tenant_client est deja defini plus haut (bloc Assets)
            # Detail et CarteCashless sont en SHARED_APPS (schema public).
            # / tenant_client is already defined above (Assets block)
            # Detail and CarteCashless are in SHARED_APPS (public schema).

            # Un Detail (batch de cartes) pour regrouper les cartes de test
            # / A Detail (card batch) to group test cards
            # base_url : l'adresse imprimee dans le QR code, avant l'uuid
            # (« https://<domaine du lieu>/qr/ », convention du CSV des cartes).
            # / base_url: the address printed in the QR code, before the uuid.
            adresse_des_qrcodes_de_test = f"https://{tenant_client.get_primary_domain().domain}/qr/"
            detail_test, _ = Detail.objects.get_or_create(
                slug="test-pos-cards",
                defaults={
                    "base_url": adresse_des_qrcodes_de_test,
                    "generation": 1,
                    "origine": tenant_client,
                },
            )

            # Carte primaire (caissier/manager) — liee a tous les PV
            # / Primary card (cashier/manager) — linked to all POS
            tag_id_cm = getattr(settings, "DEMO_TAGID_CM", "A49E8E2A").upper().strip()
            carte_cm, created_cm = CarteCashless.objects.get_or_create(
                tag_id=tag_id_cm,
                defaults={
                    "uuid": _qrcode_uuid_depuis_tag(tag_id_cm),
                    "number": tag_id_cm,
                    "detail": detail_test,
                },
            )
            # Une carte primaire est la carte du compte d'un responsable de caisse.
            # La carte de démo est liée à un compte de démo DÉDIÉ, qui ne se connecte
            # jamais : l'alignement des cartes sur Fedow (à la connexion) la
            # détacherait d'un compte qui se connecte, car l'ancien Fedow ne connaît
            # pas ce lien.
            # / The demo card is linked to a DEDICATED demo account that never logs in:
            #   the Fedow alignment at login would detach it from an active account.
            if carte_cm.user is None:
                carte_cm.user = _creer_le_compte_de_demo(
                    "caissier.demo@tibillet.localhost", "Caissier", "Démo"
                )
                carte_cm.save(update_fields=["user"])

            responsable_cm, _responsable_cm_cree = ResponsableCaisse.objects.get_or_create(
                user=carte_cm.user,
                defaults={"edit_mode": True, "mode_recharge": True},
            )

            # La carte est déclarée à l'ancien Fedow à CHAQUE lancement : la
            # déclaration est sans effet si elle est déjà faite (réponse 208), et un
            # échec passé (Fedow arrêté, carte pas encore créée) se rattrape ainsi.
            # / Declared on EVERY run: harmless when already done, and a past failure
            #   gets fixed.
            _declarer_la_carte_de_demo_a_l_ancien_fedow(self, carte_cm)
            responsable_cm.points_de_vente.set(
                [
                    pdv_bar,
                    pdv_restaurant,
                    pdv_adhesion,
                    pdv_festival,
                ]
            )
            if created_cm:
                self.stdout.write(
                    f"  Responsable de caisse de démo, carte {tag_id_cm} (tous les PV, edit_mode=True)"
                )
            else:
                self.stdout.write(f"  Carte primaire existante : {tag_id_cm}")

            # --- Les autres cas d'ouverture de la caisse ---
            # Le caissier de démo ci-dessus est en mode recharge : il ouvre seulement
            # par sa carte (laboutik.models.responsables_choisissables_dans_la_liste).
            # Les responsables suivants couvrent les autres cas :
            # 1. « Admin Gérant » : liste seulement, mode gérant SANS recharge, tous
            #    les PV. Son prénom commence par « A » : la liste est triée par prénom
            #    (ResponsableCaisse.Meta.ordering), il apparaît donc en premier ;
            # 2. « Gérante Carte Seule » : carte NFC uniquement, absente de la liste ;
            # 3. « Bénévole Avec Carte » : carte ET liste, sans recharge, deux PV ;
            # 4. « Bénévole Sans Carte » : liste seulement, aucun droit, un PV ;
            # 5. une ancienne carte primaire SANS compte : la caisse affiche
            #    « Carte primaire mais non liée à un responsable ».
            # Les cartes 2, 3 et 5 existent chez l'ancien Fedow (demo_data_v2,
            # _seed_cartes_nfc_fedow) et dans le simulateur NFC (laboutik/views.py).
            # / The other opening cases: manager without top-up (first in the list),
            #   card only, card + list, list only, and an old primary card without
            #   an account.
            cas_des_responsables_de_demo = [
                {
                    "tag_id": None,
                    "email": "admin.gerant@tibillet.localhost",
                    "prenom": "Admin",
                    "nom": "Gérant",
                    "edit_mode": True,
                    "mode_recharge": False,
                    "carte_nfc_obligatoire": False,
                    "points_de_vente": [
                        pdv_bar,
                        pdv_restaurant,
                        pdv_adhesion,
                        pdv_festival,
                    ],
                },
                {
                    "tag_id": settings.DEMO_TAGID_CM_CARTE_SEULE,
                    "email": "gerante.carte-seule@tibillet.localhost",
                    "prenom": "Gérante",
                    "nom": "Carte Seule",
                    "edit_mode": True,
                    "mode_recharge": True,
                    "carte_nfc_obligatoire": True,
                    "points_de_vente": [pdv_bar, pdv_restaurant],
                },
                {
                    "tag_id": settings.DEMO_TAGID_CM_BENEVOLE,
                    "email": "benevole.avec-carte@tibillet.localhost",
                    "prenom": "Bénévole",
                    "nom": "Avec Carte",
                    "edit_mode": False,
                    "mode_recharge": False,
                    "carte_nfc_obligatoire": False,
                    "points_de_vente": [pdv_bar, pdv_restaurant],
                },
                {
                    "tag_id": None,
                    "email": "benevole.sans-carte@tibillet.localhost",
                    "prenom": "Bénévole",
                    "nom": "Sans Carte",
                    "edit_mode": False,
                    "mode_recharge": False,
                    "carte_nfc_obligatoire": False,
                    "points_de_vente": [pdv_bar],
                },
            ]
            for cas in cas_des_responsables_de_demo:
                compte_du_responsable = _creer_le_compte_de_demo(
                    cas["email"], cas["prenom"], cas["nom"]
                )
                if cas["tag_id"] is not None:
                    carte_du_responsable, _carte_creee = CarteCashless.objects.get_or_create(
                        tag_id=cas["tag_id"],
                        defaults={
                            "uuid": _qrcode_uuid_depuis_tag(cas["tag_id"]),
                            "number": cas["tag_id"],
                            "detail": detail_test,
                        },
                    )
                    if carte_du_responsable.user is None:
                        carte_du_responsable.user = compte_du_responsable
                        carte_du_responsable.save(update_fields=["user"])

                responsable_de_demo, _responsable_cree = (
                    ResponsableCaisse.objects.get_or_create(
                        user=compte_du_responsable,
                        defaults={
                            "edit_mode": cas["edit_mode"],
                            "mode_recharge": cas["mode_recharge"],
                            "carte_nfc_obligatoire": cas["carte_nfc_obligatoire"],
                        },
                    )
                )
                responsable_de_demo.points_de_vente.set(cas["points_de_vente"])
                # Déclarée à chaque lancement, comme la carte du caissier de démo.
                # / Declared on every run, like the demo cashier's card.
                if cas["tag_id"] is not None:
                    _declarer_la_carte_de_demo_a_l_ancien_fedow(self, carte_du_responsable)
                self.stdout.write(
                    f"  Responsable de caisse de démo : {cas['prenom']} {cas['nom']}"
                )

            # Ancienne carte primaire sans compte : une ligne dans l'ancienne table
            # CartePrimaire, que la migration 0006 n'a pas pu reprendre.
            # TODO : retirer ce bloc avec la table CartePrimaire (DeleteModel).
            # / Old primary card without an account, left in the old table.
            tag_id_sans_compte = settings.DEMO_TAGID_CM_SANS_COMPTE
            carte_sans_compte, _carte_creee = CarteCashless.objects.get_or_create(
                tag_id=tag_id_sans_compte,
                defaults={
                    "uuid": _qrcode_uuid_depuis_tag(tag_id_sans_compte),
                    "number": tag_id_sans_compte,
                    "detail": detail_test,
                },
            )
            CartePrimaire.objects.get_or_create(carte=carte_sans_compte)
            self.stdout.write(
                f"  Ancienne carte primaire sans compte : {tag_id_sans_compte}"
            )

            # 2 cartes client (pour tester les paiements NFC en Phase 3)
            # Les tag_id par defaut correspondent au .env de test.
            # / 2 client cards (for testing NFC payments in Phase 3)
            client_tags = [
                getattr(settings, "DEMO_TAGID_CLIENT1", "52BE6543").upper().strip(),
                getattr(settings, "DEMO_TAGID_CLIENT2", "33BC1DAA").upper().strip(),
            ]
            for tag_id_client in client_tags:
                carte_client, created_client = CarteCashless.objects.get_or_create(
                    tag_id=tag_id_client,
                    defaults={
                        "uuid": _qrcode_uuid_depuis_tag(tag_id_client),
                        "number": tag_id_client,
                        "detail": detail_test,
                    },
                )
                if created_client:
                    self.stdout.write(f"  Carte client creee : {tag_id_client}")
                else:
                    self.stdout.write(f"  Carte client existante : {tag_id_client}")

            # --- Associer les cartes client 1 et 2 à des users identifiés ---
            clients_info = [
                (
                    getattr(settings, "DEMO_TAGID_CLIENT1", "52BE6543").upper().strip(),
                    getattr(settings, "DEMO_EMAIL_CLIENT1", "client1@test.loc"),
                    "Client",
                    "Un",
                ),
                (
                    getattr(settings, "DEMO_TAGID_CLIENT2", "33BC1DAA").upper().strip(),
                    getattr(settings, "DEMO_EMAIL_CLIENT2", "client2@test.loc"),
                    "Client",
                    "Deux",
                ),
            ]

            for tag_id_client, email_client, first_name_client, last_name_client in clients_info:
                carte_client = CarteCashless.objects.filter(tag_id=tag_id_client).first()
                if not carte_client:
                    continue

                if carte_client.user:
                    # Le rattachement au lieu est rejoue meme si la carte est deja liee :
                    # une base creee avant cette regle a des users sans client_achat.
                    # / The venue link is replayed even when the card is already linked.
                    carte_client.user.client_achat.add(tenant_client)
                    self.stdout.write(f"  Carte {tag_id_client} deja liee a {carte_client.user.email}")
                    continue

                email_lower = email_client.lower()
                user_client, created_user = TibilletUser.objects.get_or_create(
                    email=email_lower,
                    defaults={
                        "username": email_lower,
                        "espece": TibilletUser.TYPE_HUM,
                        "first_name": first_name_client,
                        "last_name": last_name_client,
                        "client_source": tenant_client,
                        "is_active": True,
                    },
                )
                if created_user:
                    self.stdout.write(f"  User cree : {email_lower}")
                else:
                    self.stdout.write(f"  User existant : {email_lower}")

                # Rattache le user au lieu (client_achat). Sans ce lien, l'admin
                # « Utilisateurs » ne le montre pas : HumanUserManager ne garde que les
                # users dont client_achat contient le lieu courant. add() ne double rien.
                # / Link the user to the venue: without it, the admin user list hides it.
                user_client.client_achat.add(tenant_client)

                # Creer le wallet si inexistant
                if not hasattr(user_client, 'wallet') or not user_client.wallet:
                    wallet_client = Wallet.objects.create(
                        origin=tenant_client,
                        name=f"Wallet {email_lower}",
                    )
                    user_client.wallet = wallet_client
                    user_client.save(update_fields=["wallet"])
                    self.stdout.write(f"  Wallet cree pour {email_lower}")
                else:
                    self.stdout.write(f"  Wallet existant pour {email_lower}")

                # Lier la carte au user
                carte_client.user = user_client
                carte_client.wallet_ephemere = None
                carte_client.save(update_fields=["user", "wallet_ephemere"])
                self.stdout.write(f"  Carte {tag_id_client} liee a {email_lower}")

            # Carte client 3 "jetable" — remise a zero a chaque run en mode DEBUG.
            # Utilisee par les tests Playwright pour avoir une carte propre a chaque test.
            # En mode DEBUG, son user et son wallet_ephemere sont supprimes.
            # / Client card 3 "disposable" — reset on each run in DEBUG mode.
            # Used by Playwright tests to have a clean card for each test.
            # In DEBUG mode, its user and wallet_ephemere are removed.
            tag_id_client3 = getattr(settings, "DEMO_TAGID_CLIENT3", "D74B1B5D").upper().strip()
            carte_client3, created_client3 = CarteCashless.objects.get_or_create(
                tag_id=tag_id_client3,
                defaults={
                    "uuid": _qrcode_uuid_depuis_tag(tag_id_client3),
                    "number": tag_id_client3,
                    "detail": detail_test,
                },
            )
            if created_client3:
                self.stdout.write(
                    f"  Carte client 3 (jetable) creee : {tag_id_client3}"
                )
            else:
                self.stdout.write(
                    f"  Carte client 3 (jetable) existante : {tag_id_client3}"
                )

            # Reset de la carte 3 en mode DEBUG
            # / Reset card 3 in DEBUG mode
            if settings.DEBUG:
                from laboutik.utils.test_helpers import reset_carte

                reset_carte(tag_id_client3)
                self.stdout.write("  Carte 3 remise a zero (DEBUG=True)")

            # --- Garnir le wallet test avec des tokens pour la cascade ---
            # On utilise la 1re carte client (DEMO_TAGID_CLIENT1) comme carte de test.
            # / Top up test wallet with tokens for cascade testing
            # We use the first client card (DEMO_TAGID_CLIENT1) as the test card.
            from fedow_core.services import WalletService
            from django.db import transaction as db_transaction

            tag_id_cascade = getattr(settings, "DEMO_TAGID_CLIENT1", "52BE6543")
            carte_cascade = CarteCashless.objects.filter(tag_id=tag_id_cascade).first()
            if carte_cascade:
                wallet_test = None
                if carte_cascade.user and hasattr(carte_cascade.user, "wallet"):
                    wallet_test = carte_cascade.user.wallet
                elif carte_cascade.wallet_ephemere:
                    wallet_test = carte_cascade.wallet_ephemere

                if wallet_test:
                    # Créditer les assets manquants pour tester la cascade
                    # / Credit missing assets to test cascade
                    asset_tnf_cascade = FedowAsset.objects.filter(
                        tenant_origin=tenant_client,
                        category=FedowAsset.TNF,
                        active=True,
                    ).first()
                    # CHANTIER EN COURS — recherche du FED local desactivee.
                    # La monnaie federee du reseau vient du Fedow distant, et
                    # `Asset.save()` interdit d'en creer une locale
                    # (AssetFedLocalInterdit). Cette requete ne pouvait de toute
                    # facon rien trouver : elle exige `tenant_origin=tenant_client`,
                    # alors qu'un FED local appartiendrait au tenant federation_fed.
                    # A reactiver apres la migration.
                    # / WORK IN PROGRESS — local FED lookup disabled. The federated
                    # currency comes from the remote Fedow and Asset.save() forbids
                    # creating a local one. This query could never match anyway:
                    # it requires tenant_origin=tenant_client, while a local FED
                    # would belong to the federation_fed tenant.
                    # asset_fed_cascade = FedowAsset.objects.filter(
                    #     tenant_origin=tenant_client,
                    #     category=FedowAsset.FED,
                    #     active=True,
                    # ).first()
                    asset_fed_cascade = None
                    asset_tim_cascade = FedowAsset.objects.filter(
                        tenant_origin=tenant_client,
                        category=FedowAsset.TIM,
                        active=True,
                    ).first()
                    asset_fid_cascade = FedowAsset.objects.filter(
                        tenant_origin=tenant_client,
                        category=FedowAsset.FID,
                        active=True,
                    ).first()

                    # Seuils : TNF 500 centimes, FED 300, TIM 500, FID 100000
                    # / Thresholds: TNF 500 cents, FED 300, TIM 500, FID 100000
                    credits_a_faire = []
                    if asset_tnf_cascade:
                        solde = WalletService.obtenir_solde(
                            wallet_test, asset_tnf_cascade
                        )
                        if solde < 500:
                            credits_a_faire.append(
                                (asset_tnf_cascade, 500 - solde, "TNF")
                            )
                    if asset_fed_cascade:
                        solde = WalletService.obtenir_solde(
                            wallet_test, asset_fed_cascade
                        )
                        if solde < 300:
                            credits_a_faire.append(
                                (asset_fed_cascade, 300 - solde, "FED")
                            )
                    if asset_tim_cascade:
                        solde = WalletService.obtenir_solde(
                            wallet_test, asset_tim_cascade
                        )
                        if solde < 500:
                            credits_a_faire.append(
                                (asset_tim_cascade, 500 - solde, "TIM")
                            )
                    if asset_fid_cascade:
                        solde = WalletService.obtenir_solde(
                            wallet_test, asset_fid_cascade
                        )
                        if solde < 100000:
                            credits_a_faire.append(
                                (asset_fid_cascade, 100000 - solde, "FID")
                            )

                    for asset_a_crediter, montant, label in credits_a_faire:
                        with db_transaction.atomic():
                            WalletService.crediter(
                                wallet_test, asset_a_crediter, montant
                            )
                        self.stdout.write(
                            f"  Wallet test crédité +{montant} centimes {label}"
                        )
                    if not credits_a_faire:
                        self.stdout.write("  Wallet test déjà suffisamment garni")
                else:
                    self.stdout.write(
                        f"  Carte {tag_id_cascade} sans wallet — garnissage ignoré"
                    )
            else:
                self.stdout.write(
                    f"  Carte {tag_id_cascade} introuvable — garnissage ignoré"
                )

            # ================================================================ #
            #  Lignes de demo de tous les types                                #
            #  Remplissent les tableaux du rapport comptable                    #
            #  Demo LigneArticle of all types                                  #
            #  Fill the accounting report tables                               #
            # ================================================================ #

            from BaseBillet.models import (
                LigneArticle,
                ProductSold,
                PriceSold,
                PaymentMethod,
                SaleOrigin,
                Event,
            )
            from laboutik.models import ClotureCaisse
            from django.utils import timezone
            from datetime import timedelta

            now = timezone.now()

            # Idempotent : les lignes de demo portent toutes le meme uuid de
            # transaction (UUID_TRANSACTION_DES_LIGNES_DE_DEMO). Une base qui a deja
            # l'ancienne cloture de demo (`laboutik.ClotureCaisse`, lue seulement) a
            # aussi deja ses lignes : on ne les recree pas.
            # / Idempotent: demo lines share one transaction uuid. A database that
            # already has the old demo closure (read only) already has its lines.
            lignes_de_demo_deja_creees = LigneArticle.objects.filter(
                uuid_transaction=UUID_TRANSACTION_DES_LIGNES_DE_DEMO,
            ).exists()
            ancienne_cloture_de_demo_existe = ClotureCaisse.objects.filter(
                nombre_transactions__gte=10,
            ).exists()

            if lignes_de_demo_deja_creees or ancienne_cloture_de_demo_existe:
                self.stdout.write("  Lignes de demo existantes — pas de recreation")
            else:
                self.stdout.write("  Creation des lignes de demo...")

                uuid_transaction_demo = UUID_TRANSACTION_DES_LIGNES_DE_DEMO
                lignes_demo = []

                def creer_ligne_demo(
                    produit,
                    prix_obj,
                    quantite,
                    methode_paiement,
                    asset_uuid=None,
                    carte=None,
                    wallet=None,
                ):
                    """Cree ProductSold + PriceSold + LigneArticle."""
                    # Tolerant aux doublons existants en base (tests precedents
                    # ont pu laisser plusieurs ProductSold/PriceSold) : on prend
                    # le 1er match, sinon on cree.
                    # / Tolerant to existing duplicates in DB (previous tests may
                    # have left multiple ProductSold/PriceSold): take first match,
                    # create otherwise.
                    product_sold = ProductSold.objects.filter(
                        product=produit,
                        event=None,
                    ).first()
                    if product_sold is None:
                        product_sold = ProductSold.objects.create(
                            product=produit,
                            event=None,
                            categorie_article=produit.categorie_article,
                        )
                    price_sold = PriceSold.objects.filter(
                        productsold=product_sold,
                        price=prix_obj,
                    ).first()
                    if price_sold is None:
                        price_sold = PriceSold.objects.create(
                            productsold=product_sold,
                            price=prix_obj,
                            prix=prix_obj.prix,
                        )
                    prix_centimes = int(round(float(prix_obj.prix) * 100))
                    ligne = LigneArticle.objects.create(
                        pricesold=price_sold,
                        qty=quantite,
                        amount=prix_centimes * quantite,
                        sale_origin=SaleOrigin.LABOUTIK,
                        payment_method=methode_paiement,
                        status=LigneArticle.VALID,
                        uuid_transaction=uuid_transaction_demo,
                        asset=asset_uuid,
                        carte=carte,
                        wallet=wallet,
                    )
                    lignes_demo.append(ligne)
                    return ligne

                # Recuperer les produits existants
                produit_biere = Product.objects.filter(
                    name="Biere", methode_caisse=Product.VENTE
                ).first()
                produit_coca = Product.objects.filter(
                    name="Coca", methode_caisse=Product.VENTE
                ).first()
                produit_eau = Product.objects.filter(
                    name="Eau", methode_caisse=Product.VENTE
                ).first()
                produit_chips = Product.objects.filter(
                    name="Chips", methode_caisse=Product.VENTE
                ).first()
                produit_vin_rouge = Product.objects.filter(
                    name="Vin rouge", methode_caisse=Product.VENTE
                ).first()
                # Les produits recharge sont crees par le signal Asset
                # / Top-up products are created by the Asset signal
                produit_recharge_eur = Product.objects.filter(
                    methode_caisse=Product.RECHARGE_EUROS
                ).first()
                produit_recharge_cadeau = Product.objects.filter(
                    methode_caisse=Product.RECHARGE_CADEAU
                ).first()
                produit_adhesion = Product.objects.filter(
                    name="Adhesion POS Test", methode_caisse=Product.ADHESION
                ).first()
                produit_adhesion_mix = Product.objects.filter(
                    name="Adhesion Test Mix", methode_caisse=Product.ADHESION
                ).first()

                # Assets fedow pour les paiements NFC
                from fedow_core.models import Asset as FedowAsset

                asset_tlf = FedowAsset.objects.filter(
                    category=FedowAsset.TLF, active=True
                ).first()

                # Carte NFC
                tag_id_client1 = getattr(settings, "DEMO_TAGID_CLIENT1", "52BE6543")
                carte_nfc = CarteCashless.objects.filter(tag_id=tag_id_client1).first()
                wallet_nfc = (
                    carte_nfc.user.wallet if carte_nfc and carte_nfc.user else None
                )

                # Toutes les lignes de demo, ou aucune : une erreur au milieu annule
                # celles deja ecrites. Sinon le relancement les sauterait (l'uuid de
                # transaction existe deja) et la demo resterait a moitie faite.
                # / All demo lines or none: otherwise a rerun would skip a half-made
                # demo (the transaction uuid already exists).
                with db_transaction.atomic():
                    # 1. Ventes bar (especes + CB + NFC)
                    if produit_biere:
                        tarif = Price.objects.filter(product=produit_biere).first()
                        if tarif:
                            creer_ligne_demo(produit_biere, tarif, 10, PaymentMethod.CASH)
                            creer_ligne_demo(produit_biere, tarif, 5, PaymentMethod.CC)
                            if asset_tlf and carte_nfc:
                                creer_ligne_demo(
                                    produit_biere,
                                    tarif,
                                    3,
                                    PaymentMethod.LOCAL_EURO,
                                    asset_uuid=asset_tlf.uuid,
                                    carte=carte_nfc,
                                    wallet=wallet_nfc,
                                )

                    if produit_coca:
                        tarif = Price.objects.filter(product=produit_coca).first()
                        if tarif:
                            creer_ligne_demo(produit_coca, tarif, 4, PaymentMethod.CASH)
                            creer_ligne_demo(produit_coca, tarif, 2, PaymentMethod.CC)

                    if produit_eau:
                        tarif = Price.objects.filter(product=produit_eau).first()
                        if tarif:
                            creer_ligne_demo(produit_eau, tarif, 3, PaymentMethod.CASH)

                    if produit_chips:
                        tarif = Price.objects.filter(product=produit_chips).first()
                        if tarif:
                            creer_ligne_demo(produit_chips, tarif, 2, PaymentMethod.CASH)

                    if produit_vin_rouge:
                        tarif = Price.objects.filter(product=produit_vin_rouge).first()
                        if tarif:
                            creer_ligne_demo(
                                produit_vin_rouge, tarif, 2, PaymentMethod.CC
                            )
                            if asset_tlf and carte_nfc:
                                creer_ligne_demo(
                                    produit_vin_rouge,
                                    tarif,
                                    1,
                                    PaymentMethod.LOCAL_EURO,
                                    asset_uuid=asset_tlf.uuid,
                                    carte=carte_nfc,
                                    wallet=wallet_nfc,
                                )

                    # 2. Recharges cashless (especes)
                    if produit_recharge_eur:
                        tarif = Price.objects.filter(
                            product=produit_recharge_eur
                        ).first()
                        if tarif:
                            creer_ligne_demo(
                                produit_recharge_eur, tarif, 2, PaymentMethod.CASH
                            )

                    if produit_recharge_cadeau:
                        tarif = Price.objects.filter(
                            product=produit_recharge_cadeau
                        ).first()
                        if tarif:
                            creer_ligne_demo(
                                produit_recharge_cadeau, tarif, 1, PaymentMethod.CASH
                            )

                    # 3. Adhesions (especes + CB)
                    if produit_adhesion:
                        tarif = Price.objects.filter(product=produit_adhesion).first()
                        if tarif:
                            creer_ligne_demo(
                                produit_adhesion, tarif, 3, PaymentMethod.CASH
                            )
                            creer_ligne_demo(produit_adhesion, tarif, 1, PaymentMethod.CC)

                    if produit_adhesion_mix:
                        tarif = Price.objects.filter(
                            product=produit_adhesion_mix
                        ).first()
                        if tarif:
                            creer_ligne_demo(
                                produit_adhesion_mix, tarif, 2, PaymentMethod.CASH
                            )

                    # 4. Billets (si un event existe)
                    event_futur = Event.objects.filter(
                        datetime__gte=now - timedelta(days=30)
                    ).first()
                    if event_futur:
                        produit_billet = Product.objects.filter(
                            event=event_futur,
                            categorie_article__in=[Product.BILLET, Product.FREERES],
                        ).first()
                        if produit_billet:
                            tarif = Price.objects.filter(product=produit_billet).first()
                            if tarif:
                                creer_ligne_demo(
                                    produit_billet, tarif, 3, PaymentMethod.CASH
                                )
                                creer_ligne_demo(
                                    produit_billet, tarif, 1, PaymentMethod.CC
                                )

                # Ces lignes sont ecrites sans vente ni cloture : elles remplissent
                # les ecrans qui lisent encore les lignes. Les clotures du lieu sont
                # ecrites par `comptabilite/tasks.py` (bouton « Clôturer » de la
                # caisse, filet horaire), sur les ventes reglees.
                # / These lines have no sale and no closure; closures are written by
                # comptabilite/tasks.py on settled sales.
                self.stdout.write(f"  Lignes de demo : {len(lignes_demo)} lignes")

            self.stdout.write(
                self.style.SUCCESS("Donnees de test POS creees avec succes.")
            )
