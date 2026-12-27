import logging
import os
import random
import shutil
from datetime import timedelta

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.utils.text import slugify
from django_tenants.utils import tenant_context, schema_context
from django.db import connection
from faker import Faker

from AuthBillet.models import TibilletUser
from AuthBillet.utils import get_or_create_user
from BaseBillet.models import Product, OptionGenerale, Price, Configuration, Event, Tag, PostalAddress, \
    ProductFormField, FederatedPlace, Membership, Tva, EvenementDuPass
from Customers.models import Client, Domain
from fedow_connect.fedow_api import FedowAPI, AssetFedow
from fedow_connect.models import FedowConfig
from fedow_public.models import AssetFedowPublic
from crowds.models import Initiative, Contribution, Participation, BudgetItem, Vote
from decimal import Decimal

logger = logging.getLogger(__name__)

"""
Récap — Cas d'usage à couvrir pour la démo TiBillet (fixtures JSON)

Évènements (Le Tiers‑Lustre doit contenir l'ensemble des cas) :
- Évènement payant avec tarif préférentiel si adhérent.
- Évènement à prix libre.
- Scène ouverte avec réservation gratuite (FREERES).
- Conférence en entrée libre, sans réservation.
- Journée apprenante avec formulaire dynamique (nom, prénom, téléphone, type de lieu — multi‑sélection, plusieurs cases à cocher, booléen « je veux être bénévole »).
- Chantier participatif avec sous‑évènements de type ACTION.

Adhésions (Le Tiers‑Lustre) :
- Adhésion classique avec deux tarifs (Plein, Solidaire).
- Adhésion à prix libre.
- Abonnement récurrent AMAP (hebdomadaire, mensuel, annuel).
- Adhésion à validation manuelle (non sélective : tous les tarifs nécessitent validation).
- Adhésion danse avec limites par tarif (ex.: 20 places Débutant, 15 places Avancé).

Règles générales :
- Chaque objet (évènement, produit, tarif) devrait idéalement comporter short_description et long_description.
- Ajouter des tags cohérents (type de musique, Entrée libre, Visio, Présentiel, etc.).
- Les clés du JSON correspondent aux champs des modèles et sont utilisées via get_or_create pour assurer l'idempotence.
"""


def moteur_de_monnaie_du_lieu_de_demo(fixture_du_lieu):
    """
    Choisit le moteur de monnaie d'un lieu de demo, d'apres sa fixture.
    / Picks a demo venue's currency engine from its fixture.

    LOCALISATION : Administration/management/commands/demo_data_v2.py

    Un lieu marque `caisse_v1_legacy` accueille une caisse LaBoutik V1 : sa monnaie vit
    dans l'ancien Fedow, il est donc `legacy`. Il joue le role du reseau CLAF dans les
    tests (spec 14). Tout autre lieu est `v2`. On lit le drapeau, jamais le nom du lieu.
    / A venue flagged `caisse_v1_legacy` is legacy; any other is v2. Flag, never name.

    :param fixture_du_lieu: le dictionnaire du lieu dans `fixtures` (dict)
    :return: Client.MOTEUR_LEGACY ou Client.MOTEUR_V2 (str)
    """
    lieu_reserve_a_la_caisse_v1 = bool(fixture_du_lieu.get('caisse_v1_legacy'))
    if lieu_reserve_a_la_caisse_v1:
        return Client.MOTEUR_LEGACY
    return Client.MOTEUR_V2


def aligner_wallet_user_sur_fedow(carte):
    """
    Declare le user d'une carte aupres de Fedow, puis fait absorber par son wallet le
    wallet ephemere que Fedow a cree pour cette carte.
    / Declares a card's user to Fedow, then has their wallet absorb the ephemeral wallet
    Fedow created for that card.

    LOCALISATION : Administration/management/commands/demo_data_v2.py

    POURQUOI : create_test_pos_data cree un Wallet LOCAL a uuid aleatoire pour les cartes
    clientes liees a un user (CLIENT1/CLIENT2). Fedow, lui, ne connait ni ce user ni sa cle
    publique : il n'a qu'un WALLET EPHEMERE anonyme, fabrique a la volee des qu'on lit la
    carte. Sans declaration, la carte porte deux wallets etrangers l'un a l'autre, et le
    scan utilise le mauvais.
    / create_test_pos_data creates a random-uuid LOCAL wallet, while Fedow only knows an
    anonymous EPHEMERAL wallet built on the fly when the card is read.

    LE SENS DE LA FUSION EST CRITIQUE : c'est le wallet du USER qui absorbe le wallet
    ephemere, jamais l'inverse. Un wallet ephemere n'a PAS de cle publique — cote Fedow,
    `wallet_creator()` n'en stocke une que si on la lui passe, et `Card.get_wallet()` ne
    lui en passe aucune. Donner son uuid au user produit un wallet que Fedow ne peut pas
    authentifier : toute requete signee au nom de ce user casse sur `wallet.public_key()`
    (AttributeError sur `public_pem` a None), et la carte ne peut porter aucun FED.
    / MERGE DIRECTION IS CRITICAL: the USER wallet absorbs the ephemeral one, never the
    other way round. An ephemeral wallet has NO public key, so Fedow cannot authenticate
    anything signed on behalf of that user.

    Trois etapes, dans cet ordre :
      1. `wallet.get_or_create_wallet(user)` — Fedow cree le wallet du user AVEC sa cle
         publique ; le miroir local prend le meme uuid.
      2. `wallet.linkwallet_card_number(user, carte.number)` — Fedow fusionne le wallet
         ephemere de la carte dans celui du user et pose `card.user`.
      3. Migration locale du solde (Token) et de l'historique (Transaction, LigneArticle)
         de l'ancien wallet local vers le nouveau, puis suppression du doublon.

    A appeler DANS le tenant_context du lieu (LigneArticle est en TENANT_APPS).
    Idempotent : no-op si le user porte deja son wallet Fedow, ou si Fedow n'est pas
    configure sur ce lieu.
    / Call INSIDE the venue tenant_context. Idempotent.

    :param carte: CarteCashless (doit avoir un user porteur d'un wallet)
    :return: bool — True si un alignement a eu lieu, False sinon.
    """
    # Imports locaux : evite un import circulaire et garde le module de seed leger au
    # chargement. / Local imports: avoid a circular import, keep the seed module light.
    from fedow_core.models import Token, Transaction
    from BaseBillet.models import LigneArticle

    user = getattr(carte, "user", None)
    if user is None or user.wallet is None:
        return False

    # Sans Fedow configure sur ce lieu, il n'y a pas de wallet distant a declarer.
    # / Without Fedow on this venue there is no remote wallet to declare.
    if not FedowConfig.get_solo().can_fedow():
        return False

    wallet_local = user.wallet
    uuid_local = wallet_local.uuid

    fedowAPI = FedowAPI()

    # ETAPE 1 — Fedow cree (ou retrouve) le wallet du user, avec sa cle publique.
    # On DETACHE d'abord le wallet local : get_or_create_wallet compare l'uuid renvoye par
    # Fedow a `user.wallet.uuid` et leve "Wallet and member mismatch" quand ils different —
    # ce qui est toujours le cas ici, le wallet local ayant un uuid aleatoire.
    # / STEP 1 — detach the local wallet first, otherwise get_or_create_wallet raises
    #   "Wallet and member mismatch" on the differing uuid.
    user.wallet = None
    user.save(update_fields=["wallet"])
    try:
        wallet_fedow, _cree = fedowAPI.wallet.get_or_create_wallet(user)
    except Exception:
        # Fedow injoignable ou refus : on rend son wallet au user plutot que de le laisser
        # sans wallet du tout. L'appelant journalise l'echec.
        # / On failure, give the user their wallet back instead of leaving them with none.
        user.wallet = wallet_local
        user.save(update_fields=["wallet"])
        raise

    # ETAPE 2 — Fedow fusionne le wallet ephemere de la carte dans le wallet du user et
    # pose `card.user`. Apres cet appel la carte n'est plus anonyme cote Fedow, et son
    # wallet porte une cle publique.
    # / STEP 2 — Fedow merges the card's ephemeral wallet into the user's wallet.
    #
    # L'ECHEC EST TOLERE, ET C'EST VOLONTAIRE. Fedow ne prend que des cartes libres
    # (`Card.objects.filter(user__isnull=True)`, cote serializer) : relancer le seed sur une
    # carte DEJA liee renvoie donc 400. Ce n'est pas une anomalie, c'est l'etat attendu au
    # second passage. On journalise et on continue : l'ETAPE 3 doit s'executer dans tous les
    # cas, sinon le user pointe son wallet Fedow pendant que son solde reste sur le wallet
    # local orphelin — soit un solde a zero au point de vente, sans le moindre message.
    # / FAILURE IS TOLERATED ON PURPOSE. Fedow only accepts unlinked cards, so re-running the
    #   seed on an already-linked card returns 400 — the expected state on a second pass. We
    #   log and carry on: STEP 3 must always run, otherwise the user points at their Fedow
    #   wallet while the balance stays on the orphaned local one (zero balance at the POS,
    #   silently).
    try:
        fedowAPI.NFCcard.linkwallet_card_number(user=user, card_number=carte.number)
    except Exception as erreur_liaison:
        logger.warning(
            f"Liaison Fedow de la carte {carte.tag_id} au user {user.email} refusee "
            f"(carte deja liee ? anti-vol ?) : {erreur_liaison}"
        )

    # Le user portait deja son wallet Fedow : la declaration ci-dessus suffisait, il n'y a
    # aucun doublon local a resorber.
    # / The user already held their Fedow wallet: no local duplicate to merge.
    if str(uuid_local) == str(wallet_fedow.uuid):
        return False

    # ETAPE 3 — Migration locale : on bascule le solde (Token) et l'historique (Transaction,
    # LigneArticle) de l'ancien wallet local vers le wallet Fedow, puis on supprime le
    # doublon. Token (wallet, asset) est unique, mais le wallet Fedow vient d'etre miroite
    # en local (get_or_create), donc aucun conflit d'unicite.
    # / STEP 3 — move balance and history onto the Fedow wallet, then drop the duplicate.
    Token.objects.filter(wallet=wallet_local).update(wallet=wallet_fedow)
    Transaction.objects.filter(sender=wallet_local).update(sender=wallet_fedow)
    Transaction.objects.filter(receiver=wallet_local).update(receiver=wallet_fedow)
    LigneArticle.objects.filter(wallet=wallet_local).update(wallet=wallet_fedow)

    wallet_local.delete()

    logger.info(
        f"Wallet de la carte {carte.tag_id} aligne sur Fedow "
        f"(local {uuid_local} -> fedow {wallet_fedow.uuid})."
    )
    return True


class Command(BaseCommand):
    def add_arguments(self, parser):
        # Options du script
        parser.add_argument(
            '--flush',
            action='store_true',
            help=(
                "Purge les contenus (évènements, adhésions, initiatives, produits, tarifs, options, fédérations, tags) "
                "des tenants de démo avant réimport. Ne supprime pas les assets ni la configuration."
            ),
        )
        parser.add_argument(
            '--quick',
            action='store_true',
            help=(
                "Mode rapide : restaure un dump SQL généré par une exécution précédente (sans --quick). "
                "Drop + recreate la base puis importe le dump. Nécessite que le dump existe."
            ),
        )
        # --- Options ventes comptables de demo (cf. CHANTIER-02-demo-data-ventes.md)
        # / Demo accounting sales options.
        # Les ventes sont generees PAR DEFAUT. Utiliser --no-sales pour skipper.
        # / Sales are generated BY DEFAULT. Use --no-sales to skip.
        parser.add_argument(
            '--no-sales',
            action='store_true',
            help=(
                "Skip la generation des ventes comptables (LigneArticle [DEMO]). "
                "Par defaut, demo_data_v2 lance toujours le seed des ventes apres "
                "creation/restauration des tenants."
            ),
        )
        parser.add_argument(
            '--sales-only',
            action='store_true',
            help=(
                "Genere UNIQUEMENT les ventes de demo (suppose que les tenants/produits "
                "existent deja). Skip _handle_full et _handle_quick."
            ),
        )
        parser.add_argument(
            '--reset-sales',
            action='store_true',
            help=(
                "Avant de regenerer les ventes, supprime TOUTES les ventes, reglements, "
                "articles vendus et clotures du lieu lespass, et les objets de demo "
                "('[DEMO] ', personnes de demo). Dev seulement : refuse sans DEBUG=1 et "
                "TEST=1. Passage a blanc d'abord, puis reel."
            ),
        )
        parser.add_argument(
            '--e2e-only',
            action='store_true',
            help=(
                "Genere UNIQUEMENT les fixtures de la suite E2E (events/produits "
                "'E2E Test — ...' dans le tenant lespass). Skip _handle_full / "
                "_handle_quick / ventes. Idempotent — ideal apres un flush."
            ),
        )
        parser.add_argument(
            '--no-e2e',
            action='store_true',
            help=(
                "Ne cree PAS les fixtures de la suite E2E ('E2E Test — ...'). "
                "A utiliser pour un flush de DEMONSTRATION : ces objets de test "
                "apparaissent sinon dans l'agenda et la page des adhesions du "
                "tenant lespass. Les tests E2E les recreent avec --e2e-only."
            ),
        )

    def handle(self, *args, **options):
        quick_mode = options.get('quick', False)
        sales_only = options.get('sales_only', False)
        no_sales = options.get('no_sales', False)
        e2e_only = options.get('e2e_only', False)

        # Mode --e2e-only : skip tout sauf les fixtures E2E (rapide, post-flush).
        # / --e2e-only: skip everything but the E2E fixtures (fast, post-flush).
        if e2e_only:
            self._seed_e2e_fixtures(options)
            return

        # Mode --sales-only : skip _handle_full / _handle_quick, juste seed les ventes.
        # / --sales-only: skip full/quick, just seed sales.
        if sales_only:
            self._handle_seed_ventes(options)
            return

        if quick_mode:
            self._handle_quick(options)
        else:
            # FALC: Mode complet (par défaut).
            # - On prépare une grande liste d'objets (fixtures) pour 6 tenants.
            # - On crée chaque tenant (Client + Domain) si besoin.
            # - Puis, on ajoute les objets (adresse, adhésions, évènements, tarifs…).
            # - On utilise toujours get_or_create → pas de doublons si on relance.
            self._handle_full(options)

        # Ventes comptables : generees par defaut (sauf --no-sales), APRES le seed de
        # la caisse (etape 2ter ci-dessous) : les ventes de caisse ont besoin du point
        # de vente Bar, de ses produits et des monnaies du lieu.
        # / Accounting sales: generated by default (unless --no-sales), AFTER the POS
        # seed (step 2ter below).
        if no_sales:
            self.stdout.write(self.style.WARNING(
                "Ventes comptables non generees (--no-sales). "
                "Lancer 'demo_data_v2 --sales-only' pour les ajouter."
            ))

        # Fixtures dediees aux tests E2E (tests/e2e/) : seedees apres la creation
        # (--full) ou la restauration (--quick) du tenant lespass, sauf si
        # --no-e2e. Ces objets s'appellent « E2E Test — ... » et sont visibles du
        # public : pour un flush de DEMONSTRATION, on les laisse de cote.
        # / E2E test fixtures: seeded after the lespass tenant is created or
        # restored, unless --no-e2e. These objects are named "E2E Test — ..." and
        # are publicly visible: a DEMO flush leaves them out.
        if options.get('no_e2e', False):
            self.stdout.write(self.style.WARNING(
                "Fixtures E2E non generees (--no-e2e). "
                "Lancer 'demo_data_v2 --e2e-only' avant la suite E2E."
            ))
        else:
            self._seed_e2e_fixtures(options)

        # 1. Cartes du simulateur NFC creees D'ABORD dans Fedow (source de verite des
        # wallets de carte), via l'API key de place. Doit PRECEDER le seed POS pour que
        # l'alignement des wallets clients (etape 3) trouve les wallets Fedow.
        # / 1. NFC simulator cards created FIRST in Fedow (source of truth for card wallets).
        # Must PRECEDE the POS seed so the client-wallet alignment (step 3) finds them.
        self._seed_cartes_nfc_fedow(options)

        # 2. Donnees de test du POS LaBoutik (points de vente, produits POS, carte
        # primaire + cartes clientes LOCALES). SANS ce seed, un flush complet ne cree
        # aucun PointDeVente ni ResponsableCaisse → la carte primaire est refusee a l'ouverture.
        # create_test_pos_data cree un Wallet LOCAL pour CLIENT1/CLIENT2 (INCHANGE : les
        # tests pytest mockent Fedow et s'appuient sur ce wallet local).
        # / 2. LaBoutik POS test data. create_test_pos_data creates a LOCAL wallet for
        # CLIENT1/CLIENT2 (UNCHANGED: pytest mocks Fedow and relies on this local wallet).
        self._seed_pos_test_data(options)

        # 2bis. Borne kiosk de demonstration : un TPE Stripe SIMULE + une borne KI,
        # pour presenter le parcours de recharge cashless sans materiel physique.
        # / 2bis. Demo kiosk: a SIMULATED Stripe reader + a KI device.
        self._seed_kiosk_demo(options)

        # 2bis-2. Caisse de demonstration de l'admin : un Terminal LaBoutik lie au compte
        # admin, equipe de l'imprimante mock. L'admin qui tient la caisse dans son
        # navigateur voit alors ses tickets dans les logs Celery.
        # / 2bis-2. Admin demo till: a LaBoutik Terminal linked to the admin account,
        # with the mock printer. Tickets show up in the Celery logs.
        self._seed_caisse_admin_demo(options)

        # 2ter. Les ventes par le vrai moteur (24 mois d'historique, puis hier) et
        # leurs clôtures J, H, M, A : de quoi tester rapports, clôtures et export
        # comptable (FEC, API, Dolibarr) juste après un flush. Après le seed POS : il
        # faut le point de vente Bar, ses produits et leur TVA.
        # / 2ter. Sales through the real engine (24-month history, then yesterday) and
        # their J, H, M, A closures.
        if not no_sales:
            self._handle_seed_ventes(options)

        # 3. Alignement des wallets clients sur Fedow : fusionne le wallet LOCAL de chaque
        # carte cliente dans son wallet Fedow (meme uuid), supprimant le doublon « wallet
        # interne fantome ». Demo REEL uniquement (Fedow joignable) ; no-op sinon.
        # / 3. Align client wallets on Fedow: merge each client card's LOCAL wallet into its
        # Fedow wallet (same uuid), removing the phantom duplicate. Real demo only; no-op otherwise.
        self._aligner_wallets_clients_sur_fedow(options)

        # SMOKE CHECK FINAL : la caisse DOIT pouvoir s'ouvrir avec la carte
        # primaire du .env, ET la carte CM doit avoir son wallet dans Fedow.
        # Sinon on PLANTE le flush (CommandError) — jamais de caisse silencieusement
        # cassee (les tests mockent Fedow et ne voyaient pas le 403 reel).
        # / FINAL SMOKE CHECK: the POS must open with the .env primary card AND the
        # CM card must have its Fedow wallet. Otherwise ABORT the flush.
        self._verifier_caisse_ouvrable_ou_planter(options)


        # Site web complet (app pages) du tenant lespass : 5 pages cohérentes
        # utilisant tous les types de blocs (skin V2). Lancé en dernier, une
        # fois la Configuration remplie et les évènements créés (le bloc EVENEMENTS
        # est dynamique). / Complete website (pages app) for the lespass tenant: 5
        # coherent pages using all block types (V2 skin). Run last, once the
        # Configuration is filled and the events created (EVENEMENTS is dynamic).
        self._seed_site_pages_lespass()

        # Site vitrine du tenant festival en skin faire_festival. Avec lespass en
        # V2 et les autres tenants en classic (skin « reunion » par défaut), la
        # démo couvre TROIS skins après un flush, sans manipulation manuelle.
        # / Showcase website for the festival tenant with the faire_festival
        # skin: after a flush the demo covers THREE skins (V2, ff, classic).
        self._seed_site_pages_festival()

        # Site documentaire du tenant « La Maison des Communs » : arborescence
        # de rubriques et d'articles, avec menu latéral. C'est le seul des trois
        # à exercer l'arbre de pages en profondeur (le seul aussi à charger du
        # contenu markdown depuis les fixtures bundlées).
        # / Documentation website for the "La Maison des Communs" tenant: a tree
        # of sections and articles, with a side menu. The only one of the three
        # exercising the page tree in depth.
        self._seed_site_pages_codecommun()

        # Le site de TiBillet dans la landing du réseau.
        # / The TiBillet website, in the network landing.
        self._seed_site_pages_tibillet()

        # Les trois seeds ci-dessus sont gardés par un try/except : un échec y
        # laisserait un site VIDE sans que le flush ne signale quoi que ce soit.
        # On vérifie donc le résultat.
        # / The three seeds above are guarded by try/except: a failure would
        # leave an EMPTY site with the flush reporting success. So we check.
        self._verifier_les_sites_de_demo()

        # La landing prend le domaine racine, le guichet de connexion passe sur auth.
        # / The landing takes the root domain; the login desk moves to auth.
        self._donner_la_racine_a_la_landing()

        # En dernier : le récap du matin de lespass, envoyé à son admin, avec la J
        # créée plus haut. Sans les ventes (--no-sales), rien à résumer.
        # / Last: lespass's morning recap, sent to its admin, with the J created above.
        if not no_sales:
            self._envoyer_le_recap_de_demo(options)

    def _envoyer_le_recap_de_demo(self, options):
        """
        Envoie tout de suite le récap du matin de 'lespass' à ses admins : l'activité
        d'hier et le PDF de la J du flush. Le marqueur du récap horaire n'est pas posé.
        Une erreur d'envoi remonte et arrête le flush, comme
        `_verifier_caisse_ouvrable_ou_planter`.
        / Sends lespass's morning recap right away. The hourly marker is not set. A
        sending error propagates and stops the flush.
        """
        from Customers.models import Client as TenantClient
        from Administration.management.commands._demo_data_v2_recap import (
            envoyer_le_recap_de_demo,
        )

        tenant = TenantClient.objects.filter(schema_name='lespass').first()
        if tenant is None:
            return

        with tenant_context(tenant):
            resultat = envoyer_le_recap_de_demo()

        recap = resultat["recap"]
        if recap is None:
            self.stdout.write(self.style.WARNING("Récap du matin (lespass) : rien à envoyer."))
            return
        if not resultat["mail_envoye"]:
            self.stdout.write(self.style.WARNING(
                f"Récap du matin (lespass) : non envoyé "
                f"(destinataires : {', '.join(recap['destinataires']) or 'aucun'})."
            ))
            return
        self.stdout.write(self.style.SUCCESS(
            f"Récap envoyé à {', '.join(recap['destinataires'])} : "
            f"{len(recap['rubriques'])} rubrique(s), {len(recap['clotures'])} Z joint(s)."
        ))

    def _seed_site_pages_lespass(self):
        """
        Construit le site web complet du tenant lespass via la commande
        `charger_site_lespass`. Gardé (try/except) : un échec côté pages ne doit
        jamais casser le seed des données de démo.
        / Builds the lespass complete website via `charger_site_lespass`. Guarded:
        a pages failure must never break the demo data seed.
        """
        from django.core.management import call_command

        try:
            call_command("charger_site_lespass", schema="lespass")
        except Exception as erreur:
            self.stderr.write(self.style.WARNING(
                f"Site web pages 'lespass' non généré (non bloquant) : {erreur}"
            ))

    def _seed_site_pages_festival(self):
        """
        Construit le site vitrine du tenant festival via la commande
        `charger_site_faire_festival --contenu=demo` (qui force le skin).
        Gardé (try/except) : en mode light le tenant festival n'existe pas,
        et un échec côté pages ne doit jamais casser le seed.
        / Builds the festival showcase website via `charger_site_faire_festival`
        (which forces the faire_festival skin). Guarded: in light mode the
        festival tenant does not exist, and a pages failure must never
        break the seed.
        """
        from django.core.management import call_command

        try:
            call_command("charger_site_faire_festival", schema="festival", contenu="demo")
        except Exception as erreur:
            self.stderr.write(self.style.WARNING(
                f"Site vitrine 'festival' (faire_festival) non généré "
                f"(non bloquant) : {erreur}"
            ))

    def _verifier_les_sites_de_demo(self):
        """
        Verifie que les trois sites de demo ont bien ete construits.
        / Checks the three demo websites were actually built.

        Les seeds pages sont volontairement non bloquants (un tenant absent en
        mode light ne doit pas casser le flush). Le revers, c'est qu'un vrai
        echec — fixture manquante, import casse — passerait inapercu et
        laisserait un site vide le jour d'une demonstration. On relit donc la
        base et on affiche un recapitulatif, avec un avertissement VISIBLE si
        un site manque a l'appel.
        / The page seeds are deliberately non-blocking (a missing tenant in
        light mode must not break the flush). The flip side is that a real
        failure would go unnoticed and leave an empty site on demo day. So we
        read the database back and print a summary, with a VISIBLE warning if a
        site is missing.
        """
        from django_tenants.utils import schema_context

        from Customers.models import Client as TenantClient

        attendus = {
            "lespass": "charger_site_lespass",
            "festival": "charger_site_faire_festival",
            "la-maison-des-communs": "charger_site_codecommun",
            "landing": "charger_site_tibillet",
        }

        self.stdout.write("Sites web de demonstration :")
        for schema, commande in attendus.items():
            if not TenantClient.objects.filter(schema_name=schema).exists():
                # Tenant absent : normal en mode light, rien a verifier.
                # / Tenant absent: expected in light mode, nothing to check.
                continue
            with schema_context(schema):
                from pages.models import Bloc, Page

                nb_pages = Page.objects.count()
                nb_blocs = Bloc.objects.count()
                # Publiee ou non : l'accueil de lespass est un brouillon voulu
                # (charger_site_lespass), l'accueil du skin V2 reste sur « / ».
                # / Published or not: lespass's home page is a deliberate draft.
                accueil = Page.objects.filter(est_accueil=True).first()

            if accueil is None or nb_blocs < 5:
                self.stdout.write(self.style.ERROR(
                    f"  ✗ {schema} : site incomplet "
                    f"({nb_pages} page(s), {nb_blocs} bloc(s), "
                    f"accueil : {'oui' if accueil else 'NON'}). "
                    f"Relancer : manage.py {commande} --schema={schema}"
                ))
            else:
                self.stdout.write(self.style.SUCCESS(
                    f"  ✓ {schema} : {nb_pages} page(s), {nb_blocs} bloc(s)"
                ))

    def _seed_site_pages_codecommun(self):
        """
        Construit le site documentaire de « La Maison des Communs » via la
        commande `charger_site_codecommun`.
        / Builds the "La Maison des Communs" documentation website.

        Le schéma vaut `slugify(nom du tenant)`, soit `la-maison-des-communs`
        (la commande a `codecommun` pour défaut, qui ne correspond à aucun
        tenant de la démo).
        Gardé (try/except) : en mode light le tenant n'existe pas, et un échec
        côté pages ne doit jamais casser le seed.
        / The schema is `slugify(tenant name)`. Guarded: in light mode the
        tenant does not exist, and a pages failure must never break the seed.
        """
        from django.core.management import call_command

        try:
            call_command("charger_site_codecommun", schema="la-maison-des-communs")
        except Exception as erreur:
            self.stderr.write(self.style.WARNING(
                f"Site documentaire 'la-maison-des-communs' non généré "
                f"(non bloquant) : {erreur}"
            ))

    def _seed_site_pages_tibillet(self):
        """
        Construit le site de TiBillet dans le lieu `landing`, avec la commande
        `charger_site_tibillet`. Gardé (try/except) comme les trois autres sites : en mode
        light le lieu n'existe pas, et un échec des pages ne casse jamais les données de démo.
        / Builds the TiBillet website in the `landing` venue. Guarded like the others.
        """
        from django.core.management import call_command

        try:
            call_command("charger_site_tibillet", schema="landing")
        except Exception as erreur:
            self.stderr.write(self.style.WARNING(
                f"Site 'landing' non généré (non bloquant) : {erreur}"
            ))


    def _donner_la_racine_a_la_landing(self):
        """
        Donne le domaine racine au lieu `landing`, comme en production : `public` ne garde
        que le guichet de connexion, sur auth.<DOMAIN>.
        Ne fait rien si le lieu n'existe pas, ou s'il porte déjà la racine.
        / Gives the root domain to `landing`, as in production. No-op when already done.
        """
        from django.core.management import call_command

        from Customers.models import tenant_de_la_racine

        if not Client.objects.filter(schema_name="landing").exists():
            return
        if tenant_de_la_racine().schema_name == "landing":
            return
        call_command(
            "basculer_la_racine",
            "basculer",
            "--landing", "landing",
            "--guichet", f"auth.{os.environ['DOMAIN']}",
            "--appliquer",
            stdout=self.stdout,
        )

    def _verifier_caisse_ouvrable_ou_planter(self, options):
        """
        Smoke check : verifie qu'on peut OUVRIR LA CAISSE avec les cartes du .env,
        sinon PLANTE le flush (CommandError → arret immediat, flush.sh en set -e).

        Deux conditions, toutes deux requises pour une caisse fonctionnelle :
        1. La carte primaire LOCALE (DEMO_TAGID_CM) est valide
           (CarteCashless liee au compte d'un ResponsableCaisse → create_test_pos_data
           a tourne).
        2. La carte CM est presente DANS Fedow (donc dote d'un wallet → peut porter
           du FED). Verifie uniquement si can_fedow() (Fedow configure).

        But : ne JAMAIS laisser un flush se terminer "vert" avec une caisse cassee.
        Les tests POS mockent Fedow et ne detectaient pas le 403 reel sur POST /card/.
        / Smoke check: the POS must be openable with the .env cards, else ABORT the
        flush. POS tests mock Fedow and missed the real 403 on card creation.
        """
        from Customers.models import Client as TenantClient
        from django_tenants.utils import tenant_context
        from django.core.management.base import CommandError
        from django.conf import settings

        tenant = TenantClient.objects.filter(schema_name='lespass').first()
        if tenant is None:
            return

        tag_cm = settings.DEMO_TAGID_CM
        erreurs = []

        with tenant_context(tenant):
            # 1) Carte primaire LOCALE valide ?
            # / Local primary card valid?
            from laboutik.views import _trouver_le_responsable_de_la_carte
            responsable, _carte, err = _trouver_le_responsable_de_la_carte(tag_cm)
            if responsable is None:
                erreurs.append(
                    f"carte primaire LOCALE {tag_cm} refusee ({err}) "
                    f"— create_test_pos_data n'a pas seede PointDeVente/ResponsableCaisse ?"
                )

            # 2) Carte CM presente dans Fedow (avec wallet) ?
            # / CM card present in Fedow (with wallet)?
            from fedow_connect.models import FedowConfig
            if FedowConfig.get_solo().can_fedow():
                from fedow_connect.fedow_api import FedowAPI
                try:
                    serialized = FedowAPI().NFCcard.card_tag_id_retrieve(tag_cm)
                except Exception as e:
                    serialized = None
                    erreurs.append(f"lecture Fedow de {tag_cm} impossible ({e})")
                if serialized is None:
                    erreurs.append(
                        f"carte {tag_cm} ABSENTE de Fedow (pas de wallet, pas de FED) "
                        f"— POST /card/ a echoue (403 = extension de permission S6 "
                        f"absente sur le Fedow qui tourne ?)."
                    )

        if erreurs:
            raise CommandError(
                "FLUSH INTERROMPU — la caisse ne peut PAS s'ouvrir avec les cartes "
                "du .env (DEMO_TAGID_*) :\n  - " + "\n  - ".join(erreurs)
            )

        self.stdout.write(self.style.SUCCESS(
            f"Smoke caisse OK : carte primaire {tag_cm} acceptee en local ET presente "
            f"dans Fedow."
        ))

    def _seed_pos_test_data(self, options):
        """
        Seede les donnees de test du POS LaBoutik sur le tenant 'lespass' en
        deleguant a la commande create_test_pos_data, FORCEE dans le schema
        lespass (sinon, lancee depuis public, elle prend le premier tenant non
        public via .first()). Cree : PointDeVente, produits POS, carte primaire
        de test (ResponsableCaisse + CarteCashless LOCALE), cartes clientes locales.
        Idempotent (get_or_create) et non bloquant pour le flush.
        / Seeds LaBoutik POS test data on the 'lespass' tenant via
        create_test_pos_data, forced into the lespass schema. Creates points of
        sale, POS products, the test primary card (ResponsableCaisse + LOCAL
        CarteCashless) and local client cards. Idempotent, non-blocking.
        """
        from Customers.models import Client as TenantClient
        from django_tenants.utils import tenant_context
        from django.core.management import call_command

        tenant = TenantClient.objects.filter(schema_name='lespass').first()
        if tenant is None:
            return

        try:
            # En contexte lespass, create_test_pos_data n'active PAS la detection
            # "public" → elle seede bien le tenant lespass.
            # / In lespass context, create_test_pos_data targets lespass directly.
            with tenant_context(tenant):
                call_command('create_test_pos_data')
            self.stdout.write(self.style.SUCCESS(
                "Donnees de test POS LaBoutik creees (PV + carte primaire) sur lespass."
            ))
        except Exception as e:
            self.stdout.write(self.style.WARNING(
                f"Donnees de test POS non creees : {e}"
            ))

    def _seed_kiosk_demo(self, options):
        """
        Seede la borne kiosk de demonstration sur le tenant 'lespass' :
          - un TPE Stripe SIMULE (registration_code 'simulated-wpe') appaire, pour
            presenter le parcours de recharge sans materiel physique ;
          - une borne KI (TermUser role Kiosque) liee a ce TPE.
        Le module_kiosk est deja active dans la Configuration du tenant (bloc fixture).

        Idempotent (get_or_create) et NON bloquant : l'appairage Stripe (creation du
        reader simule sur le compte de test) est enveloppe. Si Stripe est injoignable,
        le flush continue — le TPE reste appairable plus tard depuis l'admin.
        / Seeds the demo kiosk on 'lespass': a SIMULATED Stripe reader (simulated-wpe)
        and a KI device linked to it. Idempotent and non-blocking: the Stripe pairing
        is wrapped; if unreachable, the flush continues.
        """
        from Customers.models import Client as TenantClient
        from django_tenants.utils import tenant_context

        tenant = TenantClient.objects.filter(schema_name='lespass').first()
        if tenant is None:
            return

        try:
            with tenant_context(tenant):
                from AuthBillet.models import TermUser, TibilletUser
                from laboutik.models import Terminal, TPEBancaire

                # 1. La borne de demonstration : un compte + son Terminal.
                # / The demo kiosk: an account + its Terminal.
                borne_compte, _cree = TermUser.objects.get_or_create(
                    email='kiosk-demo@terminals.local',
                    defaults={
                        'username': 'kiosk-demo@terminals.local',
                        'terminal_role': TibilletUser.ROLE_KIOSQUE,
                        'first_name': 'Borne de démonstration',
                        'accept_newsletter': False,
                    },
                )
                borne_terminal, _cree = Terminal.objects.get_or_create(
                    name='Borne Démo',
                    defaults={
                        'terminal_role': TibilletUser.ROLE_KIOSQUE,
                        'term_user': borne_compte,
                    },
                )
                if borne_terminal.term_user_id is None:
                    borne_terminal.term_user = borne_compte
                    borne_terminal.save(update_fields=['term_user'])

                # 2. Le lecteur de carte SIMULE, branche sur la borne.
                # / The simulated card reader, plugged into the kiosk.
                lecteur, _cree = TPEBancaire.objects.get_or_create(
                    name='TPE Démo (simulé)',
                    defaults={
                        'tpe_type': TPEBancaire.STRIPE_WISEPOS,
                        'registration_code': 'simulated-wpe',
                        'terminal': borne_terminal,
                    },
                )
                if lecteur.terminal_id is None:
                    lecteur.terminal = borne_terminal
                    lecteur.save(update_fields=['terminal'])

                # 3. Enregistrement chez Stripe : cree le reader simule.
                # / Stripe registration: creates the simulated reader.
                if not lecteur.stripe_id:
                    lecteur.appairer_chez_stripe()
                    lecteur.save(update_fields=['stripe_id'])

            self.stdout.write(self.style.SUCCESS(
                "Borne kiosk de démonstration créée (TPE Stripe simulé) sur lespass."
            ))
        except Exception as e:
            self.stdout.write(self.style.WARNING(
                f"Borne kiosk démo non créée (Stripe injoignable ?) : {e}"
            ))

    def _seed_caisse_admin_demo(self, options):
        """
        Seede la caisse de demonstration de l'admin sur le tenant 'lespass' :
        un Terminal LaBoutik dont le compte est l'admin humain (ADMIN_EMAIL), et dont
        l'imprimante est la mock « Console (mock) » creee par create_test_pos_data.
        / Seeds the admin's demo till on 'lespass': a LaBoutik Terminal whose account
        is the human admin (ADMIN_EMAIL), with the mock printer.

        LOCALISATION : Administration/management/commands/demo_data_v2.py

        POURQUOI : une imprimante appartient a un TERMINAL (imprimante_du_terminal,
        laboutik/views.py). Un humain en session admin n'en a pas, donc rien ne
        s'imprime. Ici, l'admin DEVIENT le compte d'un terminal : la regle de prod
        s'applique telle quelle, ticket de vente comme websocket d'impression.
        L'admin garde tous ses droits : le garde des sessions terminal
        (TerminalSessionGuardMiddleware) se base sur l'espece du compte, pas sur
        l'existence d'un terminal.
        / Why: a printer belongs to a TERMINAL. Here the admin BECOMES a terminal's
        account, so the production rule applies unchanged. The admin keeps all rights.

        ATTENTION : l'action admin « Générer un nouveau code PIN » sur ce terminal
        desactive son compte (is_active=False), c'est-a-dire le compte admin.
        / WARNING: "Generate a new PIN" on this terminal deactivates the admin account.

        Doit tourner APRES create_test_pos_data (qui cree l'imprimante mock) et APRES
        _handle_full / _handle_quick (qui creent le compte admin).
        Idempotent (get_or_create) et non bloquant pour le flush.
        / Must run AFTER create_test_pos_data and after the admin account exists.
        Idempotent and non-blocking.
        """
        from Customers.models import Client as TenantClient
        from django_tenants.utils import tenant_context

        tenant = TenantClient.objects.filter(schema_name='lespass').first()
        if tenant is None:
            return

        try:
            with tenant_context(tenant):
                from laboutik.models import Printer, Terminal

                # 1. Le compte admin, cree plus tot par les fixtures.
                # / 1. The admin account, created earlier by the fixtures.
                admin_email = os.environ['ADMIN_EMAIL']
                compte_admin = TibilletUser.objects.filter(email__iexact=admin_email).first()
                if compte_admin is None:
                    self.stdout.write(self.style.WARNING(
                        f"Caisse admin démo non créée : compte {admin_email} introuvable."
                    ))
                    return

                # 2. L'imprimante mock, creee par create_test_pos_data.
                # / 2. The mock printer, created by create_test_pos_data.
                imprimante_mock = Printer.objects.filter(
                    printer_type=Printer.MOCK,
                    active=True,
                ).first()
                if imprimante_mock is None:
                    self.stdout.write(self.style.WARNING(
                        "Caisse admin démo non créée : aucune imprimante mock active."
                    ))
                    return

                # 3. Le terminal de caisse, lie au compte admin et a l'imprimante mock.
                # / 3. The till terminal, linked to the admin account and the mock printer.
                caisse_admin, _cree = Terminal.objects.get_or_create(
                    name='Caisse admin (démo)',
                    defaults={
                        'terminal_role': TibilletUser.ROLE_LABOUTIK,
                        'term_user': compte_admin,
                        'printer': imprimante_mock,
                    },
                )
                champs_a_completer = []
                if caisse_admin.term_user_id is None:
                    caisse_admin.term_user = compte_admin
                    champs_a_completer.append('term_user')
                if caisse_admin.printer_id is None:
                    caisse_admin.printer = imprimante_mock
                    champs_a_completer.append('printer')
                if champs_a_completer:
                    caisse_admin.save(update_fields=champs_a_completer)

            self.stdout.write(self.style.SUCCESS(
                "Caisse admin démo créée sur lespass (imprimante mock → logs Celery)."
            ))
        except Exception as e:
            self.stdout.write(self.style.WARNING(
                f"Caisse admin démo non créée : {e}"
            ))

    def _seed_cartes_nfc_fedow(self, options):
        """
        Cree les cartes du simulateur NFC (settings.DEMO_TAGID_*) directement
        dans Fedow, sur la place du tenant 'lespass', via l'API key de place
        (extension de permission cote Fedow : une place Lespass sans cashless
        RSA est authentifiee par sa seule API key). Plus besoin de LaBoutik V1.
        Idempotent (tolere le 409 si les cartes existent deja). Ne bloque jamais
        le flush si Fedow est injoignable.
        / Creates the NFC simulator cards (settings.DEMO_TAGID_*) directly in
        Fedow, on the 'lespass' tenant place, via the place API key. No LaBoutik
        V1 needed. Idempotent; never blocks the flush if Fedow is unreachable.
        """
        from Customers.models import Client as TenantClient
        from django_tenants.utils import tenant_context
        from django.conf import settings

        tenant = TenantClient.objects.filter(schema_name='lespass').first()
        if tenant is None:
            return

        # Les 5 cartes du simulateur viennent du .env (settings.DEMO_TAGID_*), qui
        # DOIT differer des cartes LEGACY de LaBoutik V1 (DEMO_TAGID_*_LEGACY) pour
        # ne pas creer de doublon dans le Fedow partage (sinon "cards create error
        # 400" cote V1).
        # Pour le DEV : le numero imprime ET le qrcode reprennent le tag_id (le 1er
        # bloc du qrcode = le tag_id), pour reperer une carte d'un coup d'oeil. Le
        # bloc "4xxx" garde un uuid version 4 valide.
        # / The 5 simulator cards come from .env (MUST differ from V1 LEGACY tags).
        # For DEV: printed number AND qrcode echo the tag_id (qrcode 1st block = tag_id).
        # DEMO_TAGID_CLIENT4 n'est PAS créée chez Fedow : c'est le bouton « Carte
        # inconnue » des simulateurs (caisse, borne, tireuse). Une carte que Fedow
        # connaît est rapatriée au premier scan (QrcodeCashless/services.py) : elle
        # cesserait d'être inconnue.
        # / DEMO_TAGID_CLIENT4 is NOT created on Fedow: it is the simulators'
        # "Unknown card" button. A card known by Fedow is fetched on first scan.
        tags_simulateur = [
            settings.DEMO_TAGID_CM,
            settings.DEMO_TAGID_CLIENT1,
            settings.DEMO_TAGID_CLIENT2,
            settings.DEMO_TAGID_CLIENT3,
            settings.DEMO_TAGID_CM_CARTE_SEULE,
            settings.DEMO_TAGID_CM_BENEVOLE,
            settings.DEMO_TAGID_CM_SANS_COMPTE,
        ]
        cartes = []
        for tag_id in tags_simulateur:
            cartes.append({
                "first_tag_id": tag_id,
                # LA FORMULE DOIT RESTER IDENTIQUE a
                # `laboutik/management/commands/create_test_pos_data.py::_qrcode_uuid_depuis_tag`,
                # qui cree les CarteCashless LOCALES de ces memes cartes. Cet uuid est celui
                # que porte l'URL `/qr/<uuid>/` et par lequel `CarteService.lier_a_user`
                # retrouve la carte locale : deux formules divergentes, et les deux bases ne
                # parlent plus de la meme carte.
                # / THE FORMULA MUST STAY IDENTICAL to create_test_pos_data._qrcode_uuid_depuis_tag,
                #   which creates the LOCAL CarteCashless for these same cards.
                "qrcode_uuid": f"{tag_id.lower()}-0000-4000-8000-000000000000",
                "number_printed": tag_id,
            })

        # Une création PAR CARTE : l'ancien Fedow refuse tout le lot si une seule
        # carte existe déjà. Créées une à une, les cartes déjà connues sont refusées
        # sans bloquer les nouvelles.
        # / One call PER CARD: the old Fedow refuses the whole batch if one card exists.
        from fedow_connect.fedow_api import FedowAPI

        with tenant_context(tenant):
            for carte in cartes:
                try:
                    FedowAPI().NFCcard.create([carte])
                    self.stdout.write(self.style.SUCCESS(
                        f"Carte NFC simulateur creee dans Fedow : {carte['first_tag_id']}"
                    ))
                except Exception as e:
                    # Cas courant : la carte existe deja chez Fedow (flush de Lespass
                    # seul). Sinon, BRUYANT : sans carte chez Fedow, pas de wallet,
                    # pas de FED, et le scan POS la refuse. Causes frequentes :
                    # extension de permission S6 ABSENTE sur le Fedow qui tourne
                    # (POST /card/ -> 403), ou Fedow injoignable. On NE plante PAS :
                    # le smoke check final (_verifier_caisse_ouvrable_ou_planter) tranche.
                    # / Usually the card already exists. Otherwise LOUD; never abort here.
                    self.stdout.write(self.style.WARNING(
                        f"Carte NFC {carte['first_tag_id']} non creee dans Fedow "
                        f"(deja connue, ou Fedow refuse) : {e}"
                    ))

    def _aligner_wallets_clients_sur_fedow(self, options):
        """
        Aligne le wallet des cartes clientes (CLIENT1/CLIENT2) sur leur wallet Fedow.
        Aligns client cards' (CLIENT1/CLIENT2) wallet onto their Fedow wallet.

        create_test_pos_data lie CLIENT1/CLIENT2 a un user dote d'un Wallet LOCAL (uuid
        aleatoire) — inchange, car les tests pytest mockent Fedow et s'appuient dessus.
        En demo REEL, Fedow est la source de verite du wallet de carte : on FUSIONNE donc
        le wallet local dans le wallet Fedow (meme uuid) via aligner_wallet_user_sur_fedow,
        ce qui supprime le doublon « wallet interne fantome ». Idempotent ; ne plante jamais
        le flush (le smoke check final tranche sur l'ouvrabilite de la caisse).
        / In a REAL demo, Fedow is the source of truth: we MERGE the local wallet into the
        Fedow wallet (same uuid), removing the phantom duplicate. Idempotent; never aborts
        the flush.
        """
        from Customers.models import Client as TenantClient
        from django_tenants.utils import tenant_context
        from django.conf import settings
        from QrcodeCashless.models import CarteCashless

        tenant = TenantClient.objects.filter(schema_name='lespass').first()
        if tenant is None:
            return

        # Seules les cartes clientes liees a un user portent un wallet (la carte primaire CM
        # n'en a pas). On aligne donc uniquement CLIENT1/CLIENT2.
        # / Only user-linked client cards carry a wallet (the CM primary card doesn't).
        tags_clients = [
            getattr(settings, 'DEMO_TAGID_CLIENT1', None),
            getattr(settings, 'DEMO_TAGID_CLIENT2', None),
        ]

        with tenant_context(tenant):
            for tag_id in tags_clients:
                if not tag_id:
                    continue
                carte = CarteCashless.objects.filter(
                    tag_id=tag_id.upper().strip()
                ).first()
                if carte is None:
                    continue
                try:
                    a_aligne = aligner_wallet_user_sur_fedow(carte)
                except Exception as e:
                    # BRUYANT mais non bloquant : un echec d'alignement ne doit pas casser
                    # tout le flush. Le smoke check final reste le juge de paix.
                    # / LOUD but non-blocking: an alignment failure must not break the flush.
                    self.stdout.write(self.style.ERROR(
                        f"Alignement du wallet de {tag_id} sur Fedow impossible : {e}"
                    ))
                    continue
                if a_aligne:
                    self.stdout.write(self.style.SUCCESS(
                        f"Wallet de la carte {tag_id} aligne sur son wallet Fedow "
                        f"(doublon local supprime)."
                    ))
                else:
                    self.stdout.write(
                        f"Wallet de la carte {tag_id} : deja aligne ou carte absente de Fedow."
                    )

    def _handle_seed_ventes(self, options):
        """
        Les ventes de demo du lieu 'lespass', ecrites par le vrai moteur de vente, puis
        leurs clotures J, H, M, A.
        / The demo sales of 'lespass' through the real sales engine, then their
        J, H, M, A closures.

        TROIS ETAPES, dans cet ordre (les numeros des ventes suivent leurs heures) :
        1. l'historique : 24 mois complets avant le mois en cours (`seed_ventes_demo`) ;
        2. les ventes d'hier et l'activite du recap du matin ;
        3. les clotures des periodes finies, jour apres jour (`seed_clotures_demo`),
           HORS de tout tenant_context et de toute transaction (verrous courts).
        `--reset-sales` efface d'abord toutes les ventes et clotures du lieu (garde-fou
        DEBUG + TEST, passage a blanc puis reel).
        / Three steps: history, yesterday, closures. --reset-sales wipes first.

        Voir TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-07-seed-ventes-reelles.md
        """
        from Customers.models import Client as TenantClient
        from Administration.management.commands._demo_data_v2_ventes import (
            afficher_warning_cas_non_couverts,
            seed_ventes_demo,
        )
        from django.utils import timezone
        from BaseBillet.models import LigneArticle
        from BaseBillet.models_vente import Vente
        from comptabilite.models import ClotureCaisse

        tenant = TenantClient.objects.filter(schema_name='lespass').first()
        if tenant is None:
            self.stderr.write(self.style.ERROR(
                "Tenant 'lespass' introuvable. Lancez d'abord demo_data_v2 sans "
                "--sales-only pour creer les tenants."
            ))
            return

        reset = options.get('reset_sales', False)
        self.stdout.write(
            f"\nVentes de demo par le moteur de vente sur '{tenant.schema_name}' "
            f"(reset={reset})..."
        )

        # 1. L'historique. / 1. The history.
        with tenant_context(tenant):
            stats = seed_ventes_demo(reset=reset)
        if stats["reset_a_blanc"] is not None:
            self.stdout.write(f"  Reset, passage a blanc : {stats['reset_a_blanc']}")
            self.stdout.write(f"  Reset, reel : {stats['reset']}")
        if stats["deja_des_ventes"]:
            self.stdout.write(self.style.WARNING(
                "  - Historique : le lieu a deja des ventes ou des clotures, rien "
                "d'ajoute (relancer avec --reset-sales pour tout refaire)."
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f"  + Historique : {stats['nombre_de_ventes']} ventes, "
                f"{stats['nombre_d_articles']} articles, {len(stats['mois_ecrits'])} mois "
                f"({stats['chiffre_d_affaires_attendu_par_mois_en_centimes'] / 100:.2f} EUR "
                f"de CA par mois)."
            ))
        for cas in stats["cas_sautes"]:
            self.stdout.write(self.style.WARNING(f"  - {cas}"))

        # 2 et 3. Les ventes d'hier et l'activite du recap, puis les clotures.
        # / 2 and 3. Yesterday's sales and the recap activity, then the closures.
        self._seed_ventes_de_la_veille(options)

        # Le bilan du lieu. / The venue's summary.
        with tenant_context(tenant):
            fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
            nombre_de_ventes_reglees = Vente.objects.filter(
                statut=Vente.Statut.REGLEE
            ).count()
            articles_de_demo_sans_vente = LigneArticle.objects.filter(
                vente__isnull=True,
                pricesold__productsold__product__name__startswith="[DEMO] ",
            ).count()
            clotures_par_niveau = {}
            for niveau, _libelle in ClotureCaisse.NIVEAU_CHOICES:
                clotures_par_niveau[niveau] = ClotureCaisse.objects.filter(
                    niveau=niveau
                ).count()
            trois_dernieres_m = ClotureCaisse.objects.filter(
                niveau=ClotureCaisse.NIVEAU_MENSUEL
            ).order_by("-datetime_debut")[:3]
            self.stdout.write(
                f"  Bilan : {nombre_de_ventes_reglees} ventes reglees, "
                f"{articles_de_demo_sans_vente} article(s) [DEMO] sans vente, "
                f"clotures par niveau {clotures_par_niveau}."
            )
            for cloture_m in trois_dernieres_m:
                self.stdout.write(
                    f"  Cloture M n° {cloture_m.numero_sequentiel} "
                    f"({timezone.localtime(cloture_m.datetime_debut, fuseau_du_lieu).strftime('%Y-%m')}) : "
                    f"CA {cloture_m.total_general / 100:.2f} EUR, "
                    f"{cloture_m.nombre_transactions} ventes."
                )

        afficher_warning_cas_non_couverts(self.stdout)

    def _seed_ventes_de_la_veille(self, options):
        """
        Les ventes d'hier sur 'lespass' (vrai moteur de vente), l'activite d'hier des
        quatre personnes du recap, puis les clotures des periodes finies
        (`seed_clotures_demo`) : la J d'hier est creee tout de suite, l'API comptable
        la donne (journaux BAR, WEB, ADMIN ; TVA 20 %, 10 %, 5,5 %).
        / Yesterday's sales on 'lespass' through the real engine, the recap people's
        activity, then the closures of finished periods: yesterday's J right away.

        Appele par `_handle_seed_ventes`, APRES l'historique : ces ventes sont plus
        recentes, leurs numeros suivent.
        / Called by _handle_seed_ventes, AFTER the history.
        """
        from Customers.models import Client as TenantClient
        from Administration.management.commands._demo_data_v2_ventes import (
            seed_clotures_demo,
            seed_ventes_de_la_veille_par_le_moteur,
        )
        from Administration.management.commands._demo_data_v2_recap import (
            seed_activite_de_la_veille_pour_le_recap,
        )

        tenant = TenantClient.objects.filter(schema_name='lespass').first()
        if tenant is None:
            return

        # Les ventes d'hier, puis l'activite du recap : avant les clotures, qui
        # reprennent ainsi leurs ventes.
        # / Yesterday's sales, then the recap activity: before the closures.
        with tenant_context(tenant):
            resultat = seed_ventes_de_la_veille_par_le_moteur()
            resultat_du_recap = seed_activite_de_la_veille_pour_le_recap()
        for phrase in resultat["ecrites"] + resultat_du_recap["ecrites"]:
            self.stdout.write(self.style.SUCCESS(f"  + {phrase}"))
        for phrase in resultat["sautees"] + resultat_du_recap["sautees"]:
            self.stdout.write(self.style.WARNING(f"  - {phrase}"))

        # Les clotures, hors de tout tenant_context : la fonction pose le sien.
        # / Closures, outside any tenant_context: the function sets its own.
        clotures_creees = seed_clotures_demo(schema_name=tenant.schema_name)
        self.stdout.write(self.style.SUCCESS(f"  + Clotures creees : {clotures_creees}"))

    def _seed_e2e_fixtures(self, options):
        """Cree les fixtures dediees a la suite E2E (tests/e2e/).
        / Seed fixtures dedicated to the E2E suite (tests/e2e/).

        Contrat consomme par la fixture `e2e_slugs` de tests/e2e/conftest.py :
        dans le tenant 'lespass', 3 events + 4 produits (+ tarifs) nommes
        "E2E Test — ...". Idempotent (get_or_create) : relancable sans doublon.
        Events publies + futurs + tagges pour que les tests /explorer/
        (cards event, tag chips) ne SKIP plus.

        / Contract consumed by the `e2e_slugs` fixture (tests/e2e/conftest.py):
        in the 'lespass' tenant, 3 events + 4 products (+ prices) named
        "E2E Test — ...". Idempotent (get_or_create). Events are published +
        future + tagged so the /explorer/ tests (event cards, tag chips) no
        longer SKIP.
        """
        from django.utils import timezone

        tenant = Client.objects.filter(schema_name='lespass').first()
        if tenant is None:
            self.stderr.write(self.style.ERROR(
                "Tenant 'lespass' introuvable : lancez demo_data_v2 (sans "
                "--sales-only) avant de seeder les fixtures E2E."
            ))
            return

        # Date future commune : garantit la visibilite dans /explorer/.
        # Volontairement PLUS LOINTAINE que les evenements de demo (qui vont
        # jusqu'a +540 jours) : l'agenda trie par date croissante, donc a +30
        # jours ces objets de test occupaient les premieres cartes de la page
        # d'accueil de lespass — « E2E Test — Event gratuit », sans image, en
        # tete de la vitrine. Les tests E2E resolvent ces fixtures par NOM, pas
        # par date : les eloigner ne change rien pour eux.
        # / Common future date, deliberately FURTHER OUT than the demo events
        # (up to +540 days): the agenda sorts by ascending date, so at +30 days
        # these test objects took the first cards of the lespass home page. The
        # E2E tests resolve these fixtures by NAME, not by date.
        when = timezone.now() + timedelta(days=700)

        with tenant_context(tenant):
            # Adresse + tag partages par les 3 events de test.
            # / Address + tag shared by the 3 test events.
            adresse, _ = PostalAddress.objects.get_or_create(
                name="E2E Test — Lieu",
                defaults={
                    'street_address': "1 rue des Tests",
                    'address_locality': "Villeurbanne",
                    'postal_code': "69100",
                    'address_country': "FR",
                    'latitude': "45.7676",
                    'longitude': "4.8799",
                },
            )
            tag, _ = Tag.objects.get_or_create(
                name="E2E Test", defaults={'color': "#2196F3"},
            )

            # 1) Adhesion (creee en premier : referencee par le billet gated).
            # / Membership (created first: referenced by the gated ticket).
            adhesion, _ = Product.objects.get_or_create(
                name="E2E Test — Adhesion",
                defaults={
                    'categorie_article': Product.ADHESION,
                    'short_description': "Adhesion de test E2E.",
                },
            )
            Price.objects.get_or_create(
                product=adhesion, name="Gratuite",
                defaults={'prix': Decimal("0"), 'publish': True},
            )

            # Helper local : cree (ou recupere) un event publie/futur/tagge.
            # / Local helper: create (or fetch) a published/future/tagged event.
            def _ensure_event(name):
                event, _created = Event.objects.get_or_create(
                    name=name,
                    defaults={
                        'datetime': when,
                        'categorie': Event.CONCERT,
                        'postal_address': adresse,
                        'jauge_max': 100,
                        'max_per_user': 10,
                        'published': True,
                    },
                )
                event.tag.add(tag)
                return event

            # 2) Event gratuit + billet FREERES.
            # Le tarif "Tarif gratuit" est auto-cree par le signal post_save du
            # Product FREERES (BaseBillet/models.py) — ne pas le creer ici.
            # / Free event + FREERES ticket. The "Tarif gratuit" price is
            # auto-created by the FREERES Product post_save signal — do NOT
            # create it here.
            event_gratuit = _ensure_event("E2E Test — Event gratuit")
            billet_gratuit, _ = Product.objects.get_or_create(
                name="E2E Test — Billet gratuit",
                defaults={'categorie_article': Product.FREERES},
            )
            event_gratuit.products.add(billet_gratuit)

            # 3) Event payant + billet a prix plein.
            # / Paid event + full-price ticket.
            event_payant = _ensure_event("E2E Test — Event payant")
            billet_payant, _ = Product.objects.get_or_create(
                name="E2E Test — Billet payant",
                defaults={'categorie_article': Product.BILLET},
            )
            Price.objects.get_or_create(
                product=billet_payant, name="Plein tarif",
                defaults={'prix': Decimal("10"), 'publish': True},
            )
            event_payant.products.add(billet_payant)

            # 4) Event gated + billet reserve aux adherents (adhesion obligatoire).
            # / Gated event + members-only ticket (required membership).
            event_gated = _ensure_event("E2E Test — Event gated")
            billet_gated, _ = Product.objects.get_or_create(
                name="E2E Test — Billet gated",
                defaults={'categorie_article': Product.BILLET},
            )
            prix_gated, _ = Price.objects.get_or_create(
                product=billet_gated, name="Tarif adherent",
                defaults={'prix': Decimal("5"), 'publish': True},
            )
            prix_gated.adhesions_obligatoires.add(adhesion)
            event_gated.products.add(billet_gated)

            # 4bis) Pass sur l'event gratuit (0 €) et l'event payant (8 €) : la page admin
            # « Pass » a ainsi un objet à ouvrir (tests/pytest/test_admin_barre_de_module.py).
            # Le prix du tarif est la somme des lignes, comme après un enregistrement admin.
            # / Pass over the free and paid events: gives the "Pass" admin page an object.
            pass_e2e, _ = Product.objects.get_or_create(
                name="E2E Test — Pass deux événements",
                defaults={'categorie_article': Product.BILLET, 'est_un_pass': True},
            )
            for event_du_pass, prix_dans_le_pass in [(event_gratuit, Decimal("0")), (event_payant, Decimal("8"))]:
                EvenementDuPass.objects.get_or_create(
                    produit=pass_e2e, evenement=event_du_pass,
                    defaults={'prix': prix_dans_le_pass},
                )
                event_du_pass.products.add(pass_e2e)
            Price.objects.get_or_create(
                product=pass_e2e, name="Pass 2 événements",
                defaults={'prix': pass_e2e.prix_total_du_pass(), 'publish': True},
            )

            # 5) Adhesion a validation selective : deux tarifs, dont "Solidaire".
            # Ce produit est lu par test_membership_fix_solidaire.py, qui cherche
            # un Product dont le nom contient "validation selective" et un Price
            # nomme exactement "Solidaire". Sans lui en base, ce test se met en
            # SKIP : il tourne avant test_membership_validation_product.py (ordre
            # alphabetique des fichiers), qui est le seul a creer ce produit.
            # Le nom et le libelle des tarifs sont donc un CONTRAT : les changer
            # remet le test en SKIP silencieux.
            # / Membership with selective validation: two prices, one "Solidaire".
            # Read by test_membership_fix_solidaire.py, which looks for a Product
            # whose name contains "validation selective" and a Price named exactly
            # "Solidaire". Without it, that test SKIPs: it runs before
            # test_membership_validation_product.py (alphabetical file order),
            # the only test that creates this product. Names are a CONTRACT.
            adhesion_validation_selective, _ = Product.objects.get_or_create(
                name="Adhésion à validation sélective (Le Tiers-Lustre)",
                defaults={
                    'categorie_article': Product.ADHESION,
                    'short_description': "Adhesion dont chaque demande est validee a la main.",
                },
            )
            Price.objects.get_or_create(
                product=adhesion_validation_selective, name="Solidaire",
                defaults={
                    'prix': Decimal("2"),
                    'subscription_type': Price.YEAR,
                    'publish': True,
                },
            )
            Price.objects.get_or_create(
                product=adhesion_validation_selective, name="Plein tarif",
                defaults={
                    'prix': Decimal("30"),
                    'subscription_type': Price.YEAR,
                    'publish': True,
                },
            )

            # 6 à 9) Fixtures des E2E du panier (tests/e2e/test_panier_flow.py).
            # Noms et libellés de tarifs = CONTRAT lu par la fixture `e2e_slugs`.
            # / 6 to 9) Cart E2E fixtures. Names and price labels = CONTRACT read by `e2e_slugs`.
            self._seed_e2e_fixtures_du_panier(tenant)

        self.stdout.write(self.style.SUCCESS(
            "Fixtures E2E assurees sur 'lespass' : 3 events + 10 produits "
            "(prefixe 'E2E Test — ' + adhesion a validation selective) + 1 salle."
        ))

    def _seed_e2e_fixtures_du_panier(self, tenant):
        """
        Fixtures des E2E du panier : adhésion payante, adhésion récurrente, adhésion qui
        verse une récompense monnaie, et une salle réservable. Appelé dans le
        `tenant_context` de `_seed_e2e_fixtures`. Idempotent (get_or_create).
        / Cart E2E fixtures: paid membership, recurring membership, membership paying a
        currency reward, and a bookable room. Idempotent.

        LOCALISATION : Administration/management/commands/demo_data_v2.py
        """
        import datetime

        from booking.models import (
            Calendar,
            OpeningEntry,
            Resource,
            ResourceGroup,
            WeeklyOpening,
        )

        # 6) Adhésion payante : achetée avec un billet dans un vrai paiement de panier.
        # / Paid membership: bought with a ticket in a real cart payment.
        adhesion_payante, _created = Product.objects.get_or_create(
            name="E2E Test — Adhesion payante",
            defaults={
                'categorie_article': Product.ADHESION,
                'short_description': "Adhesion payante de test E2E (panier).",
            },
        )
        Price.objects.get_or_create(
            product=adhesion_payante, name="Annuelle",
            defaults={
                'prix': Decimal("15"),
                'subscription_type': Price.YEAR,
                'publish': True,
            },
        )

        # 7) Adhésion récurrente : le panier doit la refuser proprement (paiement direct seul).
        # / Recurring membership: the cart must refuse it cleanly (direct payment only).
        adhesion_recurrente, _created = Product.objects.get_or_create(
            name="E2E Test — Adhesion recurrente",
            defaults={
                'categorie_article': Product.ADHESION,
                'short_description': "Adhesion recurrente de test E2E (refusee par le panier).",
            },
        )
        Price.objects.get_or_create(
            product=adhesion_recurrente, name="Mensuelle",
            defaults={
                'prix': Decimal("5"),
                'subscription_type': Price.MONTH,
                'recurring_payment': True,
                'publish': True,
            },
        )

        # 8) Adhésion qui verse 5 unités de la monnaie locale du lieu à chaque paiement.
        # Il faut une monnaie encaissable (catégorie TLF) déjà déclarée pour ce lieu : sans
        # elle, on ne crée pas ce produit et on le signale (l'E2E échouera en le disant).
        # / Membership paying 5 units of the venue's local currency. Needs an existing TLF
        # asset for this venue; otherwise the product is not created and a warning is shown.
        monnaie_locale = AssetFedowPublic.objects.filter(
            origin=tenant,
            category=AssetFedowPublic.TOKEN_LOCAL_FIAT,
            archive=False,
        ).first()
        if monnaie_locale is None:
            self.stderr.write(self.style.WARNING(
                "Aucune monnaie locale (TLF) pour 'lespass' : fixture "
                "'E2E Test — Adhesion recompense' non creee."
            ))
        else:
            adhesion_recompense, _created = Product.objects.get_or_create(
                name="E2E Test — Adhesion recompense",
                defaults={
                    'categorie_article': Product.ADHESION,
                    'short_description': "Adhesion de test E2E qui verse de la monnaie locale.",
                },
            )
            Price.objects.get_or_create(
                product=adhesion_recompense, name="Annuelle",
                defaults={
                    'prix': Decimal("2"),
                    'subscription_type': Price.YEAR,
                    'publish': True,
                    'fedow_reward_enabled': True,
                    'fedow_reward_asset': monnaie_locale,
                    'fedow_reward_amount': Decimal("5"),
                },
            )

        # 9) Salle réservable tous les jours de 10 h à 18 h, créneaux d'une heure.
        # / Room bookable every day from 10:00 to 18:00, one-hour slots.
        produit_de_la_salle, _created = Product.objects.get_or_create(
            name="E2E Test — Salle",
            defaults={'categorie_article': Product.RESOURCE},
        )
        Price.objects.get_or_create(
            product=produit_de_la_salle, name="Horaire",
            defaults={'prix': Decimal("10"), 'publish': True},
        )
        calendrier, _created = Calendar.objects.get_or_create(name="E2E Test — Calendrier")
        ouverture, _created = WeeklyOpening.objects.get_or_create(name="E2E Test — Ouverture")
        for jour_de_la_semaine in range(7):
            OpeningEntry.objects.get_or_create(
                weekly_opening=ouverture,
                weekday=jour_de_la_semaine,
                defaults={
                    'start_time': datetime.time(10, 0),
                    'slot_duration_minutes': 60,
                    'slot_count': 8,
                },
            )
        # Le groupe est facultatif. On en pose un pour que la démo montre
        # l'affichage des ressources rangées par groupe.
        # / The group is optional; one is set so the demo shows the grouped display.
        groupe_espace, _created = ResourceGroup.objects.get_or_create(name="Espace")
        Resource.objects.get_or_create(
            name="E2E Test — Salle",
            defaults={
                'group': groupe_espace,
                'product': produit_de_la_salle,
                'calendar': calendrier,
                'weekly_opening': ouverture,
                'capacity': 1,
            },
        )

    # Chemin du dump SQL généré par le mode full, utilisé par --quick pour restaurer la base
    DUMP_PATH = '/DjangoFiles/demo_data.sql.gz'

    def _handle_quick(self, options):
        """Mode rapide : restaure un dump SQL généré par le mode full (sans --quick)."""
        import subprocess

        dump_path = self.DUMP_PATH
        if not os.path.isfile(dump_path):
            self.stderr.write(self.style.ERROR(
                f"Dump introuvable : {dump_path}\n"
                f"Lancez d'abord la commande sans --quick pour générer les données et le dump."
            ))
            return

        pg_host = os.environ.get('POSTGRES_HOST', 'postgres')
        pg_user = os.environ['POSTGRES_USER']
        pg_password = os.environ['POSTGRES_PASSWORD']
        pg_db = os.environ['POSTGRES_DB']

        env = {
            **os.environ,
            'PGPASSWORD': pg_password,
            'PGUSER': pg_user,
            'PGHOST': pg_host,
        }

        self.stdout.write("Fermeture des connexions Django…")
        from django.db import connections
        for conn_name in connections:
            connections[conn_name].close()

        # 1) Terminer les connexions actives sur la base
        self.stdout.write(f"Terminaison des connexions actives sur '{pg_db}'…")
        subprocess.run(
            ['psql', '-d', 'postgres', '-c',
             f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{pg_db}' AND pid <> pg_backend_pid();"],
            env=env, check=False,
        )

        # 2) Drop + create
        self.stdout.write(f"Suppression et recréation de la base '{pg_db}'…")
        subprocess.run(['dropdb', '--if-exists', pg_db], env=env, check=True)
        subprocess.run(['createdb', pg_db], env=env, check=True)

        # 3) Restauration du dump gzippé
        self.stdout.write(f"Restauration depuis {dump_path}…")
        gunzip = subprocess.Popen(['gunzip', '-c', dump_path], stdout=subprocess.PIPE, env=env)
        psql = subprocess.Popen(
            ['psql', '-d', pg_db, '--quiet', '--no-psqlrc'],
            stdin=gunzip.stdout, env=env,
        )
        gunzip.stdout.close()
        psql.communicate()

        if psql.returncode != 0:
            self.stderr.write(self.style.ERROR(f"Erreur lors de la restauration (code {psql.returncode})."))
            return

        self.stdout.write(self.style.SUCCESS(
            f"Base restaurée depuis {dump_path}. Mode --quick terminé."
        ))

    def _dump_database(self):
        """Exporte la base complète dans un dump SQL gzippé pour --quick."""
        import subprocess

        dump_path = self.DUMP_PATH
        pg_host = os.environ.get('POSTGRES_HOST', 'postgres')
        pg_user = os.environ['POSTGRES_USER']
        pg_password = os.environ['POSTGRES_PASSWORD']
        pg_db = os.environ['POSTGRES_DB']

        env = {
            **os.environ,
            'PGPASSWORD': pg_password,
            'PGUSER': pg_user,
            'PGHOST': pg_host,
        }

        self.stdout.write(f"Export de la base '{pg_db}' vers {dump_path}…")
        try:
            pg_dump = subprocess.Popen(
                ['pg_dump', pg_db],
                stdout=subprocess.PIPE, env=env,
            )
            with open(dump_path, 'wb') as f:
                gzip_proc = subprocess.Popen(
                    ['gzip'],
                    stdin=pg_dump.stdout, stdout=f,
                )
                pg_dump.stdout.close()
                gzip_proc.communicate()

            if pg_dump.wait() != 0 or gzip_proc.returncode != 0:
                self.stderr.write(self.style.ERROR("Erreur lors de l'export du dump SQL."))
                return

            self.stdout.write(self.style.SUCCESS(
                f"Dump exporté : {dump_path}. Utilisez --quick pour restaurer rapidement."
            ))
        except Exception as e:
            self.stderr.write(self.style.ERROR(f"Impossible d'exporter le dump : {e}"))

    def _handle_full(self, options):
        # Gros objet JSON de démonstration pour 4 lieux, 1 réseau régional (adhésions uniquement) et la landing
        fake = Faker('fr_FR')
        fixtures = [
            {
               "name": "Lespass",
               "short_description": f"Instance de démonstration  du collectif imaginaire «Lespass».",
               "long_description": (
                    "Bienvenue sur Lespass, la plateforme en ligne de TiBillet."
                    "\nVous trouverez ici des exemples d'évènements à réserver et d'adhésions à prendre."
                    " Vous pouvez choisir entre tarifs gratuits, payants, en prix libre ou soumis à adhésion."
                    " Les adhésions peuvent être mensuelles ou annuelles, ponctuelles ou réccurentes."
                    "\nEnfin, vous avez en démonstration une badgeuse pour la gestion d'accès d'un espace de co-working."),
               "tva_number": fake.bban()[:20],
               "siren": fake.siret()[:20],
               "phone": fake.phone_number()[:20],
               "email": os.environ['ADMIN_EMAIL'],
               "stripe_mode_test": True,
               "stripe_connect_account_test": os.environ.get('TEST_STRIPE_CONNECT_ACCOUNT'),
               "stripe_payouts_enabled": True,
               # Accepte le prélèvement SEPA (adhésions à validation manuelle).
               # Nécessite que la capability SEPA soit active sur le compte connecté.
               # / Accept SEPA direct debit (manual-validation memberships).
               # Requires the SEPA capability to be active on the connected account.
               "stripe_accept_sepa": True,
               "site_web": "https://tibillet.coop",
               "legal_documents": "https://tibillet.coop/cgucgv",
               "adresse": {
                    "name": "En bas de chez moi",
                    "street_address": "",
                    "address_locality": "Villeurbanne",
                    "postal_code": "69100",
                    "address_country": "FR",
                    "latitude": "45.7676",
                    "longitude": "4.8799",
                },
                "events": [
                    {  # Gratuit, entrée libre (aucune réservation)
                        "name": "Conférence : Présenter TiBillet (entrée libre)",
                        "categorie": "CONFERENCE",
                        "short_description": "Entrée libre, sans réservation, paske c'est en visio !",
                        "long_description": "Conférence de présentation de l'outil TiBillet. Entrée libre, pas de réservation nécessaire. Tout les premier lundi de chaque mois sur https://communlundi.tiers-lieux.org/",
                        "tags": ["Entrée libre", "Conférence", "Visio"],
                    },
                    {  # Scène ouverte avec réservation gratuite (FREERES)
                        "name": "Scène ouverte — Viens comme tu es ! (réservation gratuite)",
                        "categorie": "CONCERT",
                        "jauge_max": 120,
                        "max_per_user": 4,
                        "short_description": "Scène ouverte : Viens comme tu es avec ton instrument !",
                        "long_description": "Entrée libre mais avec réservation. 4 places maximum par réservation. Soyez à l'heure, ça se remplit vite !",
                        "tags": ["Scène ouverte", "Gratuit", "Entrée libre", "Rock"],
                        "products": [
                            {
                                "name": "Réservation gratuite",
                                "categorie_article": "FREERES",
                                "nominative": False,
                                "short_description": "Réservez gratuitement vos places",
                                "long_description": "Billets gratuits, réservations recommandées pour fluidifier l'accueil.",
                            }
                        ],
                    },
                    {  # Gratuit mais réservation obligatoire (free reservation)
                        "name": "Disco Caravane — Gratuit avec réservation",
                        "categorie": "CONCERT",
                        "jauge_max": 200,
                        "max_per_user": 4,
                        "short_description": "Gratuit, réservation obligatoire",
                        "long_description": "Soirée Disco Caravane. Réservez vos places (gratuit) pour garantir votre entrée.",
                        "tags": ["Jazz", "Gratuit", "Disco"],
                        "products": [
                            {
                                "name": "Réservation gratuite",
                                "categorie_article": "FREERES",
                                "nominative": False,
                                "short_description": "Billet gratuit",
                                "long_description": "Billet gratuit nominatif non requis.",
                            }
                        ],
                    },
                    {  # Prix libre
                        "name": "Concert caritatif — Entrée à prix libre",
                        "categorie": "CONCERT",
                        "jauge_max": 200,
                        "max_per_user": 4,
                        "short_description": "Entrée à prix libre",
                        "long_description": "Les recettes soutiennent un projet solidaire. Donnez ce que vous pouvez.",
                        "tags": ["Jazz", "Prix libre"],
                        "products": [
                            {
                                "name": "Réservation à prix libre",
                                "categorie_article": "BILLET",
                                "nominative": False,
                                "short_description": "Réservation à prix libre",
                                "long_description": "Vous choisissez le montant (minimum symbolique).",
                                "prices": [
                                    {"name": "Prix libre", "prix": 1, "free_price": True,
                                     "short_description": "Prix libre",
                                     "long_description": "Montant libre fixé par vous lors du paiement."}
                                ],
                            }
                        ],
                    },
                    {  # Payant nominatif avec tarif préférentiel adhérent
                        "name": "What the Funk ? — Spectacle payant",
                        "categorie": "CONCERT",
                        "jauge_max": 600,
                        "max_per_user": 10,
                        "short_description": "Concert payant, tarifs adhérents disponibles",
                        "long_description": "Billets nominatifs. Un tarif préférentiel est proposé aux adhérents à jour de leur cotisation.",
                        "tags": ["World", "Groove"],
                        "products": [
                            {
                                "name": "Billet",
                                "categorie_article": "BILLET",
                                "nominative": True,
                                "short_description": "Billet standard",
                                "long_description": "Accès au concert What the Funk ?",
                                "prices": [
                                    {"name": "Plein tarif", "prix": 20,
                                     "short_description": "Tarif normal"},
                                    {
                                        "name": "Tarif adhérent",
                                        "prix": 10,
                                        "adhesion_obligatoire": "Adhésion Tiers Lustre",
                                        "short_description": "Réservé aux adhérent·es",
                                    },
                                ],
                            }
                        ],
                    },
                    {  # Journée apprenante avec formulaire dynamique
                        "name": "Journée apprenante — Découverte TiBillet",
                        "categorie": "CONFERENCE",
                        "jauge_max": 60,
                        "max_per_user": 2,
                        "short_description": "Atelier découverte avec formulaire d'inscription",
                        "long_description": "Formulaire dynamique: nom, prénom, téléphone, type de lieu (multi), centres d'intérêt (multi) et proposition de bénévolat.",
                        "tags": ["Atelier", "Formation", "Présentiel"],
                        "products": [
                            {
                                "name": "Inscription journée",
                                "categorie_article": "FREERES",
                                "nominative": False,
                                "short_description": "Inscription gratuite",
                                "long_description": "Participation gratuite sur inscription.",
                                "form_fields": [
                                    {"label": "Nom", "field_type": "SHORT_TEXT", "required": True, "order": 1},
                                    {"label": "Prénom", "field_type": "SHORT_TEXT", "required": True, "order": 2},
                                    {"label": "Téléphone", "field_type": "SHORT_TEXT", "required": False, "order": 3, "help_text": "Indiquez un numéro pour vous joindre le jour J."},
                                    {"label": "Type de lieu", "field_type": "MULTI_SELECT", "required": True, "order": 4, "options": ["Tiers-lieu", "MJC", "Bibliothèque", "Fablab", "Autre"]},
                                    {"label": "Centres d'intérêt", "field_type": "MULTI_SELECT", "required": False, "order": 5, "options": ["Programmation", "Billetterie", "Ateliers", "Communauté", "Numérique"]},
                                    {"label": "Je veux être bénévole", "field_type": "BOOLEAN", "required": False, "order": 6},
                                    {"label": "Votre motivation", "field_type": "LONG_TEXT", "required": False, "order": 7, "help_text": "Dites-nous en quelques phrases ce qui vous motive."},
                                    {"label": "Thématique principale", "field_type": "SINGLE_SELECT", "required": True, "order": 8, "options": ["Billetterie", "Adhésions", "Compta", "Animation", "Technique"]},
                                    {"label": "Préférence de contact", "field_type": "RADIO_SELECT", "required": True, "order": 9, "options": ["Email", "Téléphone", "Signal"]},
                                ],
                            }
                        ],
                    },
                    {  # Chantier participatif — sous-évènements d'action
                        "name": "Chantier participatif : besoin de volontaires",
                        "categorie": "CHANTIER",
                        "short_description": "Venez participer à nos chantiers collectifs !",
                        "long_description": "Plusieurs créneaux d'actions (jardinage, peinture, bricolage). Inscription par créneau.",
                        "tags": ["Chantier", "Gratuit", "Présentiel"],
                        "children": [
                            {"name": "Jardinage et plantation", "categorie": "ACTION", "jauge_max": 10},
                            {"name": "Peinture et décoration", "categorie": "ACTION", "jauge_max": 8},
                            {"name": "Bricolage et réparations", "categorie": "ACTION", "jauge_max": 5},
                        ],
                    },
                    {  # Evènements de type réunion pour tester les filtres de fédération
                        "name": "Réunion d'équipe",
                        "categorie": "CONFERENCE",
                        "short_description": "Réunion interne de l'équipe",
                        "long_description": "Point d'équipe mensuel.",
                        "tags": ["Réunion"],
                    },
                    {
                        "name": "Assemblée générale annuelle",
                        "categorie": "CONFERENCE",
                        "short_description": "AG statutaire",
                        "long_description": "Assemblée générale de l'association.",
                        "tags": ["Réunion"],
                    },
                ],
                # Actifs (assets) Fedow à créer/assurer pour ce tenant uniquement si déclarés
                # - MonaLocalim: jeton local fiat (code SSA) utilisé pour récompenser certaines adhésions
                # - MTemps: monnaie temps (code H) pour récompenser le scan de billets bénévole
                "assets": [
                    {"name": "MonaLocalim", "currency_code": "SSA", "category": "TOKEN_LOCAL_FIAT"},
                    {"name": "MTemps", "currency_code": "H", "category": "TIME"},
                ],
                "adhesions": [
                    {  # Adhésion classique plein/solidaire
                        "name": "Adhésion associative Tiers Lustre",
                        "categorie_article": "ADHESION",
                        "short_description": "Adhésion annuelle, tarif solidaire et prix libre !",
                        "long_description": "Plusieurs tarifs sont possible suivant votre bourse.",
                        # FALC: Formulaire simple lié à l'adhésion (2 champs demandés)
                        # - Un booléen: souhaite participer aux chantiers bénévoles
                        # - Un choix multiple: centres d'intérêt
                        "form_fields": [
                            {
                                "label": "je veux participer aux chantiers bénévoles",
                                "field_type": "BOOLEAN",
                                "required": False,
                                "order": 1
                            },
                            {
                                "label": "mes centres d'interet",
                                "field_type": "MULTI_SELECT",
                                "required": False,
                                "order": 2,
                                "options": ["Jardin", "Musique", "Fablab", "Hackerspace"]
                            }
                        ],
                        "prices": [
                            {"name": "Plein tarif", "prix": 30, "subscription_type": "YEAR",
                             "short_description": "Tarif normal"},
                            {"name": "Solidaire", "prix": 10, "subscription_type": "YEAR",
                             "short_description": "Tarif solidaire"},
                            {"name": "Prix libre", "prix": 1, "free_price": True, "subscription_type": "YEAR",
                             "short_description": "Prix libre"},
                        ],
                    },
                    {  # Nouvelle adhésion SSA
                        "name": "Caisse de sécurité sociale alimentaire",
                        "categorie_article": "ADHESION",
                        "short_description": "Souscrivez à la SSA ! Payez selon vos moyens, recevez selon vos besoins.",
                        "long_description": (
                            "Souscrivez à la SSA !\n"
                            "Payez selon vos moyens recevez selon vos besoins…\n"
                            "L'adhésion à la SSA vous donne droit à 100 MonaLocalims (équivalents à 100€) sur votre carte à dépenser chez tous les producteurs et commerces conventionnés. "
                            "Une validation par un.e administrateur.ice est nécessaire."
                        ),
                        "prices": [
                            {
                                "name": "Souscription mensuelle",
                                "short_description": "Prix libre récurrent — engagement 3 mois",
                                "prix": 1,
                                "free_price": True,
                                "recurring_payment": True,
                                "subscription_type": "MONTH",
                                "iteration": 3,
                                "commitment": True,
                                "manual_validation": False,
                                "fedow_reward_enabled": True,
                                "fedow_reward_amount": 100,
                                "fedow_reward_asset_name": "MonaLocalim"
                            }
                        ],
                    },
                    {
                        "name": "Panier Amap",
                        "categorie_article": "ADHESION",
                        "options_radio": ["Livraison à l'asso", "Livraison à la maison"],
                        "short_description": "Abonnement AMAP. Chaque tarif est limité en quantité, soyez les premiers ! Engagement demandée de 6 mois.",
                        "long_description": "Recevez votre panier via l'AMAP partenaire.",
                        "prices": [
                            {"name": "Panier DUO", "prix": 40, "recurring_payment": True, "subscription_type": "MONTH",
                             "short_description": "Panier DUO chaque mois — engagement 6 mois", "iteration": 6, "commitment": True, "stock": 30},
                            {"name": "Panier Famille", "prix": 60, "recurring_payment": True, "subscription_type": "MONTH",
                             "short_description": "Panier chaque mois — engagement 6 mois", "iteration": 6, "commitment": True, "stock": 20},
                            {"name": "Annuelle", "prix": 400, "subscription_type": "YEAR",
                             "short_description": "Engagement annuel", "stock": 50},
                        ],
                    },
                    {  # Adhésion à validation manuelle (non sélective)
                        "name": "Souscription à la coopérative : validation manuelle",
                        "categorie_article": "ADHESION",
                        "short_description": "Devenez sociétaire de la coopérative. Postulez ici, nous vous confirmerons par mail votre adhésion. Un lien de paiement vous sera alors envoyé.",
                        "long_description": "Tous les tarifs nécessitent une validation manuelle avant paiement.",
                        "form_fields": [
                            # FALC: Formulaire d'adhésion pour une coopérative (tous les types inclus)
                            {"label": "Nom légal complet", "field_type": "SHORT_TEXT", "required": True, "order": 1, "help_text": "Indiquez votre nom et prénom, ou la dénomination de la structure."},
                            {"label": "Adresse postale", "field_type": "SHORT_TEXT", "required": True, "order": 2, "help_text": "Rue, code postal et ville."},
                            {"label": "Type de souscripteur", "field_type": "SINGLE_SELECT", "required": True, "order": 3, "options": ["Particulier", "Association", "SCOP", "SCIC", "Entreprise", "Autre"]},
                            {"label": "Domaines d'intérêt dans la coopérative", "field_type": "MULTI_SELECT", "required": False, "order": 4, "options": ["Gouvernance", "Finances", "Animation", "Communication", "Juridique", "Technique"]},
                            {"label": "Préférence de convocation aux AG", "field_type": "RADIO_SELECT", "required": True, "order": 5, "options": ["Email", "Courrier postal"]},
                            {"label": "J'atteste avoir lu et accepte les statuts", "field_type": "BOOLEAN", "required": True, "order": 6, "help_text": "Case obligatoire pour poursuivre."},
                            {"label": "J'accepte de figurer sur le registre des sociétaires", "field_type": "BOOLEAN", "required": False, "order": 7},
                            {"label": "Numéro de pièce d'identité (optionnel)", "field_type": "SHORT_TEXT", "required": False, "order": 8},
                            {"label": "Motivations et projet au sein de la coopérative", "field_type": "LONG_TEXT", "required": False, "order": 9},
                        ],
                        "prices": [
                            {"name": "Souscription structure morale", "prix": 500, "subscription_type": "LIFE", "manual_validation": True,
                             "short_description": "Validation requise"},
                            {"name": "Souscription particulier", "prix": 50, "subscription_type": "LIFE",
                             "manual_validation": True,
                             "short_description": "Validation requise"},
                        ],
                    },
                ],
                "initiatives": [
                    # FALC: Les initiatives ci‑dessous couvrent tous les cas d’usage (LES PASS uniquement)
                    {
                        "name": "Crowdfunding simple : Financer un projet concret : H2G2, la suite !",
                        "short_description": "Un projet classique financé par des dons en €.",
                        "description": "Exemple de financement participatif classique. Franchement celui la il est génial. Si quelqu'un veut bien le lancer dans la vraie vie ... Adapter tout le guide du routard galactique en série ! Ah ! Et on veut la suite aussi de Dirk Gently !",
                        "archived": False,
                        "budget_contributif": False,
                        "adaptative_funding_goal_on_participation": False,
                        "funding_mode": "cascade",
                        "currency": "€",
                        "direct_debit": False,
                        "tags": ["Crowdfunding"],
                        "budget_items" : [
                            {"contributor": "douglas.adams@example.org", "description": "Frais d'auto-stop", "amount" : 15},
                            {"contributor": "thor@dirkgently.org", "description": "Scénario", "amount" : 800},
                            {"contributor": "fondation@example.org", "description": "Script", "amount" : 600},
                            {"contributor": "fondation@example.org", "description": "Tournage", "amount" : 1500},
                        ],
                        "contributions": [
                            {"amount_eur": 1200, "name": "Fondation H2G2"},
                            {"amount_eur": 80, "name": "Douglas Adams"},
                            {"amount_eur": 60, "name": "Arthur Dent"},
                            {"amount_eur": 30, "name": "Ford Perfect"},
                            {"amount_eur": 1200, "name": "Zaphod Beeblebrox"},
                            {"amount_eur": 40, "name": "Tricia Mc Millan"},
                            {"amount_eur": 100, "name": "Marvin"},
                        ]
                    },
                    {
                        "name": "Budget contributif ouvert à tous.tes : Aide nous à construire notre Tiers lieux de rêve !",
                        "short_description": "Budget contributif avec objectif fixe : contributions en Monnaie Temps !",
                        "description": "Objectif de financement qui peut être mouvant suivant les idées de chantier",
                        "vote": False,
                        "archived": False,
                        "budget_contributif": True,
                        "adaptative_funding_goal_on_participation": False,
                        "funding_mode": "cascade",
                        "currency": "MTemps",
                        "direct_debit": False,
                        "tags": ["Difficultée : Intermédiaire"],
                        "budget_items": [
                            {"contributor": "zaphod@example.org", "description": "Aménagement du garage pour le coeur en or", "amount": 10000},
                            {"contributor": "douglas.adams@example.org", "description": "Fyord", "amount": 600},
                            {"contributor": "souris@example.org", "description": "Charpente", "amount": 4000},
                        ],
                        "contributions": [
                            {"amount_eur": 1000, "name": "Collecte en ligne"},
                            {"amount_eur": 1500, "name": "Subvention locale"},
                            {"amount_eur": 25000, "name": "Mécénat"}
                        ],
                        "participations": [
                            {"user_email": f"arthur.dent@example.org", "requested_value": 100, "description": f"Frais de pressing pour robe de chambre", "state": "APPROVED_ADMIN"},
                            {"user_email": f"zaphod@example.org", "requested_value": 1000, "description": f"Décoration : Portrait du président de la galaxie", "state": "REQUESTED"},
                            {"user_email": f"souris@example.org", "requested_value": 4200, "description": f"Construction de Compute-1", "state": "APPROVED_ADMIN"},
                            {"user_email": f"dauphins@example.org", "requested_value": 420, "description": f"Salut, et merci pour le poisson !", "state": "APPROVED_ADMIN"},
                            {"user_email": f"ford@example.org", "requested_value": 200, "description": f"Impression du guide sur papier", "state": "REQUESTED"},
                        ]
                    },
                    {
                        "name": "Idée ! Votez et on le fabrique !",
                        "short_description": "Voici une idée géniale : Un tutoriel pour apprendre à voler en loupant le sol. Votez, proposez des budgets et on s'y met tous si ça prend !",
                        "description": "Cette initiative sert d'exemple pour la collecte d'idées. Les membres votent pour les plus pertinentes. Quand ça prend, on spécifie, on planifie… et on se lance !",
                        "archived": False,
                        "vote": True,
                        "budget_contributif": True,
                        "adaptative_funding_goal_on_participation": True,
                        "funding_mode": "cascade",
                        "currency": "€",
                        "direct_debit": False,
                        "tags": ["Idée : Votez !", "Difficultée : Facile", "Communauté", "Rigolo"],
                        "budget_items": [
                            {"contributor": "arthur.dent@example.org", "description": "La méthode : Louper le sol en une trilogie de 5 volumes", "amount": 10000},
                        ],
                        "votes":[
                            {"user_email": "arthur.dent@example.org"},
                            {"user_email": "fenchurch@example.org"},
                            {"user_email": "dauphins@example.org"},
                            {"user_email": "marvin@example.org"},
                            {"user_email": "alea.dent@example.org"},
                            {"user_email": "tricia@example.org"},
                        ]
                    },
                ],
                # Fédérations: ce lieu affiche des contenus d'autres tenants (avec filtres de tags)
                "federations": [
                    {
                        "tenant": "Festival",
                        "include_tags": [],
                        "exclude_tags": ["Réunion"],
                        "membership_visible": True
                    },
                    {
                        "tenant": "La Maison des Communs",
                        "include_tags": ["Prix libre"],
                        "exclude_tags": ["Réunion"],
                        "membership_visible": True
                    },
                    {
                        # Scénario fédération : lieu SANS adresse géocodée ET SANS event.
                        # Le Réseau régional a une adresse sans lat/lng et events=[] :
                        # il teste l'option "afficher_lieux_sans_adresse" (apparait en liste,
                        # pas sur la carte) et l'option "afficher_seulement_lieux_avec_event".
                        # / Federation scenario: addressless AND eventless venue.
                        "tenant": "Le Réseau des lieux en réseau",
                        "include_tags": [],
                        "exclude_tags": [],
                        "membership_visible": True
                    }
                ],
            },
            {
                "name": "Festival",
                # Ce lieu est reserve a la caisse LaBoutik V1 (conteneur separe,
                # dont la monnaie vit dans le Fedow distant). Le flag eteint la
                # caisse V2 plus bas : deux caisses sur un meme lieu tiendraient
                # deux soldes dans deux moteurs differents, sans reconciliation.
                # / This venue is reserved for the V1 POS (separate container, money
                #   in the remote Fedow). The flag keeps the V2 cash register off.
                "caisse_v1_legacy": True,
                "short_description": "Lieu de démo: un festival, ses scènes et ses ateliers.",
                "long_description": (
                    "Bienvenue au Festival. Trois jours de concerts, d'ateliers et de rencontres. "
                    "Exemples d'évènements payants, gratuits et à prix libre, ainsi que des adhésions simples ou récurrentes."
                ),
                "tva_number": fake.bban()[:20],
                "siren": fake.siret()[:20],
                "phone": fake.phone_number()[:20],
                "email": os.environ.get('ADMIN_EMAIL').replace("@", "+fest@", 1),
                "stripe_mode_test": True,
                "stripe_connect_account_test": None,
                "stripe_payouts_enabled": False,
                "site_web": "https://tibillet.org/festival",
                "legal_documents": "https://tibillet.org/cgucgv",
                "adresse": {
                    "name": "Le parc du festival",
                    "street_address": "",
                    "address_locality": "Villeurbanne",
                    "postal_code": "69100",
                    "address_country": "FR",
                    "latitude": "45.7660",
                    "longitude": "4.8730",
                },
                "events": [
                    {"name": "Concert d'ouverture", "categorie": "CONCERT", "reservation": "payante",
                     "products": [{"name": "Billet", "categorie_article": "BILLET", "nominative": True,
                                    "prices": [{"name": "Plein tarif", "prix": 12}, {"name": "Réduit", "prix": 8}]}],
                     "tags": ["World"]},
                    {"name": "Atelier sérigraphie — prix libre", "categorie": "ATELIER", "reservation": "payante",
                     "products": [{"name": "Réservation à prix libre", "categorie_article": "BILLET",
                                    "nominative": False,
                                    "prices": [{"name": "Prix libre", "prix": 1, "free_price": True}]}],
                     "tags": ["Prix libre"]},
                    # Deux évènements festifs de plus : sans eux, l'agenda de la
                    # page d'accueil du festival est occupé pour moitié par les
                    # réunions internes ci-dessous (qui existent pour tester les
                    # filtres de fédération, pas pour être montrées au public).
                    # / Two more festive events: without them, the festival home
                    # page agenda is half filled with the internal meetings below
                    # (which exist to test federation filters, not to be shown).
                    {"name": "Bal de clôture — fanfare et guinguette", "categorie": "CONCERT",
                     "reservation": "payante",
                     "short_description": "Trois fanfares, une piste de danse, jusqu'au bout de la nuit.",
                     "products": [{"name": "Billet bal", "categorie_article": "BILLET", "nominative": False,
                                    "prices": [{"name": "Plein tarif", "prix": 10},
                                               {"name": "Adhérent·e", "prix": 6}]}],
                     "tags": ["World"]},
                    {"name": "Atelier bois — fabriquer son tabouret", "categorie": "ATELIER",
                     "reservation": "payante",
                     "short_description": "Une journée à l'établi : vous repartez avec votre tabouret.",
                     "products": [{"name": "Inscription atelier", "categorie_article": "BILLET",
                                    "nominative": True,
                                    "prices": [{"name": "Tarif unique", "prix": 15}]}],
                     "tags": ["Prix libre"]},
                    {  # Evènements de type réunion pour tester les filtres de fédération
                        "name": "Point Coop' du festival",
                        "categorie": "CONFERENCE",
                        "short_description": "Réunion interne de l'équipe",
                        "long_description": "Point d'équipe mensuel.",
                        "tags": ["Réunion"],
                    },
                    {
                        "name": "AG Ordinaire du festival",
                        "categorie": "CONFERENCE",
                        "short_description": "AG statutaire",
                        "long_description": "Assemblée générale de l'association.",
                        "tags": ["Réunion"],
                    },

                ],
                "adhesions": [
                    {"name": "Adhésion Festival", "categorie_article": "ADHESION",
                     "prices": [
                         {"name": "Annuelle", "prix": 15, "subscription_type": "YEAR"},
                         {"name": "Mensuelle", "prix": 1.5, "recurring_payment": True, "subscription_type": "MONTH"},
                     ]},
                ],
                "initiatives": [
                    {"name": "Financer la scène solaire", "budget_contributif": True, "currency": "€"},
                ],
            },
            {
                "name": "Le Coeur en or",
                "short_description": "Lieu de démo: arts et causeries engagées.",
                "long_description": (
                    "Le Coeur en or propose des scènes ouvertes et des conférences. "
                    "Réservations gratuites, entrées libres et adhésions à prix libre en exemple."
                ),
                "tva_number": fake.bban()[:20],
                "siren": fake.siret()[:20],
                "phone": fake.phone_number()[:20],
                "email": os.environ.get('ADMIN_EMAIL').replace("@", "+co@", 1),
                "stripe_mode_test": True,
                "stripe_connect_account_test": "",
                "stripe_payouts_enabled": True,
                "site_web": "https://tibillet.org/coeur-en-or",
                "legal_documents": "https://tibillet.org/cgucgv",
                "adresse": {
                    "name": "Maison du projet",
                    "street_address": "",
                    "address_locality": "Villeurbanne",
                    "postal_code": "69100",
                    "address_country": "FR",
                    "latitude": "45.7715",
                    "longitude": "4.8622",
                },
                "events": [
                    {"name": "Scène ouverte acoustique (entrée libre)", "categorie": "CONCERT", "reservation": "aucune",
                     "tags": ["Gratuit", "Entrée libre", "Jazz"]},
                    {"name": "Conférence écologie populaire", "categorie": "CONFERENCE", "reservation": "gratuite",
                     "products": [{"name": "Réservation gratuite", "categorie_article": "FREERES", "nominative": False}]},
                ],
                "adhesions": [
                    {"name": "Adhésion Coeur en or", "categorie_article": "ADHESION",
                     "prices": [
                         {"name": "Annuelle", "prix": 25, "subscription_type": "YEAR"},
                         {"name": "Prix libre", "prix": 1, "free_price": True, "subscription_type": "YEAR"},
                     ]},
                ],
                "initiatives": [
                    {"name": "Fresque murale participative", "budget_contributif": False, "currency": "€"},
                ],
                "federations": [
                    {
                        "tenant": "La Maison des Communs",
                        "include_tags": ["Jazz"],
                        "exclude_tags": ["Réunion"],
                        "membership_visible": False
                    },
                    {
                        # Scénario fédération : voisin ENTRANT non-réciproque.
                        # Le Cœur en or fédère Lespass, mais Lespass ne fédère PAS Le Cœur
                        # en or. Sur /federation/ de Lespass, ce lieu n'apparait que si
                        # l'option "afficher_lieux_entrants" est activée.
                        # / Federation scenario: non-reciprocal incoming neighbor.
                        "tenant": "Lespass",
                        "include_tags": [],
                        "exclude_tags": [],
                        "membership_visible": True
                    }
                ],
            },
            {
                "name": "La Maison des Communs",
                "short_description": "Lieu de démo: atelier partagé et entraide.",
                "long_description": (
                    "La Maison des Communs met en avant ateliers, fêtes de quartier et adhésions récurrentes. "
                    "Découvrez les réservations à tarif unique et à prix libre."
                ),
                "tva_number": fake.bban()[:20],
                "siren": fake.siret()[:20],
                "phone": fake.phone_number()[:20],
                "email": os.environ.get('ADMIN_EMAIL').replace("@", "+mc@", 1),
                "stripe_mode_test": True,
                "stripe_connect_account_test": "",
                "stripe_payouts_enabled": True,
                "site_web": "https://tibillet.org/maison-des-communs",
                "legal_documents": "https://tibillet.org/cgucgv",
                "adresse": {
                    "name": "L'atelier partagé",
                    "street_address": "",
                    "address_locality": "Villeurbanne",
                    "postal_code": "69100",
                    "address_country": "FR",
                    "latitude": "45.7740",
                    "longitude": "4.8855",
                },
                "events": [
                    {"name": "Atelier bois débutant", "categorie": "ATELIER", "reservation": "payante",
                     "products": [{"name": "Billet", "categorie_article": "BILLET", "nominative": False,
                                    "prices": [{"name": "Tarif unique", "prix": 15}]}]},
                    {"name": "Fête des voisins — prix libre", "categorie": "FETE", "reservation": "payante",
                     "products": [{"name": "Réservation à prix libre", "categorie_article": "BILLET",
                                    "nominative": False,
                                    "prices": [{"name": "Prix libre", "prix": 1, "free_price": True}]}],
                     "tags": ["Prix libre"]},
                ],
                "adhesions": [
                    {"name": "Adhésion Maison des Communs", "categorie_article": "ADHESION",
                     "prices": [
                         {"name": "Mensuelle", "prix": 3, "recurring_payment": True, "subscription_type": "MONTH"},
                         {"name": "Annuelle", "prix": 30, "subscription_type": "YEAR"},
                     ]},
                ],
                "initiatives": [
                    {"name": "Outils partagés — achat collectif", "budget_contributif": True, "currency": "€"},
                    {"name": "Documentation des savoir-faire", "budget_contributif": False, "currency": "€"},
                ],
                "federations": [
                    {
                        "tenant": "Le Coeur en or",
                        "include_tags": ["Jazz"],
                        "exclude_tags": ["Réunion"],
                        "membership_visible": True
                    }
                ],
            },
            {
                "name": "Le Réseau des lieux en réseau",
                "type": "reseau_regional",
                "short_description": "Réseau régional (démo) — adhésions uniquement.",
                "long_description": (
                    "Ce tenant représente un réseau régional de lieux. "
                    "Il ne contient que des adhésions (individuelles et structures), dont certaines récurrentes."
                ),
                "tva_number": fake.bban()[:20],
                "siren": fake.siret()[:20],
                "phone": fake.phone_number()[:20],
                "email": os.environ.get('ADMIN_EMAIL').replace("@", "+rlr@", 1),
                "stripe_mode_test": True,
                "stripe_connect_account_test": "",
                "stripe_payouts_enabled": True,
                "site_web": "https://tibillet.org/reseau",
                "legal_documents": "https://tibillet.org/cgucgv",
                "adresse": {
                    "name": "Maison du Réseau",
                    "street_address": "",
                    "address_locality": "Villeurbanne",
                    "postal_code": "69100",
                    "address_country": "FR",
                    # Pas de lat/lng : réseau régional sans lieu physique unique.
                    # -> PostalAddress.latitude=None -> exclu d'AGGREGATE_POINTS (pas de
                    # marqueur carte), mais le tenant reste "vivant" via ses adhésions.
                    # Sert de scénario "lieu sans adresse" pour /federation/.
                    # / No lat/lng: regional network, addressless scenario.
                },
                # Réseau régional: uniquement des adhésions
                "adhesions": [
                    {"name": "Adhésion réseau — Individuel", "categorie_article": "ADHESION",
                     "prices": [
                         {"name": "Annuelle", "prix": 10, "subscription_type": "YEAR"},
                         {"name": "Prix libre", "prix": 1, "free_price": True, "subscription_type": "YEAR"},
                     ]},
                    {"name": "Adhésion réseau — Structure", "categorie_article": "ADHESION",
                     "prices": [
                         {"name": "Annuelle", "prix": 50, "subscription_type": "YEAR"},
                         {"name": "Mensuelle", "prix": 5, "recurring_payment": True, "subscription_type": "MONTH"},
                     ]},
                ],
                "events": [],
                "initiatives": [
                    {
                        "name": "Financement participatif du réseau",
                        "short_description": "Appel à dons pour soutenir les actions du réseau.",
                        "description": "Soutenez les actions du réseau: mutualisation d'outils, rencontres et accompagnements.",
                        "funding_goal": 2500,
                        "archived": False,
                        "budget_contributif": False,
                        "adaptative_funding_goal_on_participation": False,
                        "funding_mode": "cascade",
                        "currency": "€",
                        "direct_debit": False,
                        "tags": ["Communauté"],
                        "contributions": [
                            {"amount_eur": 300, "name": "Entreprise solidaire"},
                            {"amount_eur": 150, "name": "Don individuel"}
                        ]
                    }
                ],
            },
            {
                # La landing du réseau : un lieu ordinaire, de catégorie LANDING. Son
                # adresse est landing.<DOMAIN> tant qu'elle ne porte pas la racine.
                # / The network landing: an ordinary venue, LANDING category.
                "name": "Landing",
                "categorie": Client.LANDING,
                "short_description": "Lieu de démo : la page d'accueil du réseau TiBillet.",
                "long_description": (
                    "La landing présente TiBillet, les lieux du réseau et leurs prochains évènements. "
                    "Elle a les mêmes outils qu'un lieu : pages, adhésions, panier, bénévolat."
                ),
                "tva_number": fake.bban()[:20],
                "siren": fake.siret()[:20],
                "phone": fake.phone_number()[:20],
                "email": os.environ['ADMIN_EMAIL'],
                "stripe_mode_test": True,
                "stripe_connect_account_test": "",
                "stripe_payouts_enabled": True,
                "site_web": "https://tibillet.coop",
                "legal_documents": "https://tibillet.coop/cgucgv",
            },
        ]
        # -----------------------------
        # 0) Option --flush: purge sélective des données existantes des tenants ciblés
        # -----------------------------
        if options.get('flush'):
            try:
                confirmation = input(
                    "Êtes-vous bien sûr de PURGER les évènements, adhésions, initiatives, produits, tarifs, options, fédérations et tags des tenants de démo ? Tapez 'oui' pour confirmer: "
                )
            except Exception:
                confirmation = ''
            if confirmation.strip().lower() not in ['oui', 'yes']:
                self.stdout.write(self.style.WARNING("Opération annulée: aucune donnée supprimée. Relancez avec --flush et confirmez par 'oui'."))
            else:
                # Pour chaque tenant listé dans les fixtures, si le tenant existe, on purge uniquement:
                # - Events (et sous-évènements)
                # - Membership (adhésions des personnes)
                # - Initiatives et leurs objets liés (crowds: votes, participations, contributions, budget items)
                from django.db.models import ProtectedError

                with schema_context('public'):
                    for fx in fixtures:
                        name = fx.get('name')
                        if not name:
                            continue
                        schema = slugify(name)
                        tenant = Client.objects.filter(schema_name=schema).first()
                        if not tenant:
                            logger.info(f"--flush: tenant '{name}' introuvable, rien à purger.")
                            continue
                        try:
                            with tenant_context(tenant):
                                ev_deleted = 0
                                memb_deleted = 0
                                init_deleted = 0
                                price_deleted = 0
                                product_deleted = 0
                                option_deleted = 0
                                fed_deleted = 0
                                tag_deleted = 0

                                # Purge des évènements
                                try:
                                    qs = Event.objects.all()
                                    ev_deleted = qs.count()
                                    if ev_deleted:
                                        qs.delete()
                                except Exception as e:
                                    logger.warning(f"--flush {tenant.name}: erreur lors de la suppression des évènements: {e}")

                                # Purge des adhésions (instances), pas des produits/prix
                                try:
                                    qs = Membership.objects.all()
                                    memb_deleted = qs.count()
                                    if memb_deleted:
                                        qs.delete()
                                except Exception as e:
                                    logger.warning(f"--flush {tenant.name}: erreur lors de la suppression des adhésions: {e}")

                                # Purge des initiatives et des objets crowds associés
                                try:
                                    # Supprimer d'abord les objets enfants pour éviter des ProtectedError éventuelles
                                    Vote.objects.all().delete()
                                    Participation.objects.all().delete()
                                    BudgetItem.objects.all().delete()
                                    Contribution.objects.all().delete()
                                    init_deleted = Initiative.objects.count()
                                    if init_deleted:
                                        Initiative.objects.all().delete()
                                except ProtectedError as e:
                                    logger.warning(f"--flush {tenant.name}: contrainte de protection lors de la purge des initiatives: {e}")
                                except Exception as e:
                                    logger.warning(f"--flush {tenant.name}: erreur lors de la suppression des initiatives: {e}")

                                # Purge des tarifs (Price) puis des produits (Product)
                                try:
                                    qs = Price.objects.all()
                                    price_deleted = qs.count()
                                    if price_deleted:
                                        qs.delete()
                                except Exception as e:
                                    logger.warning(f"--flush {tenant.name}: erreur lors de la suppression des tarifs (Price): {e}")

                                try:
                                    qs = Product.objects.all()
                                    product_deleted = qs.count()
                                    if product_deleted:
                                        qs.delete()
                                except Exception as e:
                                    logger.warning(f"--flush {tenant.name}: erreur lors de la suppression des produits (Product): {e}")

                                # Purge des options générales
                                try:
                                    qs = OptionGenerale.objects.all()
                                    option_deleted = qs.count()
                                    if option_deleted:
                                        qs.delete()
                                except Exception as e:
                                    logger.warning(f"--flush {tenant.name}: erreur lors de la suppression des options (OptionGenerale): {e}")

                                # Purge des fédérations (puis tags)
                                try:
                                    qs = FederatedPlace.objects.all()
                                    fed_deleted = qs.count()
                                    if fed_deleted:
                                        qs.delete()
                                except Exception as e:
                                    logger.warning(f"--flush {tenant.name}: erreur lors de la suppression des fédérations (FederatedPlace): {e}")

                                try:
                                    qs = Tag.objects.all()
                                    tag_deleted = qs.count()
                                    if tag_deleted:
                                        qs.delete()
                                except Exception as e:
                                    logger.warning(f"--flush {tenant.name}: erreur lors de la suppression des tags: {e}")

                                logger.info(
                                    f"--flush {tenant.name}: évènements supprimés={ev_deleted}, adhésions supprimées={memb_deleted}, "
                                    f"initiatives supprimées={init_deleted}, tarifs supprimés={price_deleted}, produits supprimés={product_deleted}, "
                                    f"options supprimées={option_deleted}, fédérations supprimées={fed_deleted}, tags supprimés={tag_deleted}"
                                )
                        except Exception as e:
                            logger.error(f"--flush: échec de purge pour '{name}': {e}")

                # Nettoyage du dossier media (images uploadees par les runs precedents).
                # StdImageField genere des variations (fhd, hdr, med, thumbnail, crop, etc.)
                # qui s'accumulent a chaque flush + reimport. On supprime le contenu de
                # MEDIA_ROOT/images/ (pas le dossier lui-meme).
                # / Clean up media directory (images uploaded by previous runs).
                # StdImageField generates variations that accumulate with each flush + reimport.
                # We delete the contents of MEDIA_ROOT/images/ (not the directory itself).
                try:
                    media_images_dir = os.path.join(settings.MEDIA_ROOT, "images")
                    if os.path.isdir(media_images_dir):
                        shutil.rmtree(media_images_dir)
                        os.makedirs(media_images_dir, exist_ok=True)
                        self.stdout.write("  Media images nettoyees / Media images cleaned")
                except Exception as e:
                    logger.warning(f"--flush: erreur nettoyage media: {e}")

                self.stdout.write(self.style.SUCCESS("Purge sélective terminée. Réimport en cours…"))

        # -----------------------------
        # 1) Création des tenants (public)
        # -----------------------------
        # FALC: On crée 1 tenant par lieu. On définit aussi son sous-domaine.
        from django.utils import timezone

        def map_event_categorie(label: str):
            label = (label or '').upper()
            try:
                if label == 'CONCERT':
                    return Event.CONCERT
                if hasattr(Event, 'ATELIER') and label == 'ATELIER':
                    return getattr(Event, 'ATELIER')
                if hasattr(Event, 'CHANTIER') and label == 'CHANTIER':
                    return getattr(Event, 'CHANTIER')
                if hasattr(Event, 'ACTION') and label == 'ACTION':
                    return getattr(Event, 'ACTION')
                if hasattr(Event, 'FETE') and label == 'FETE':
                    return getattr(Event, 'FETE')
                if hasattr(Event, 'CONFERENCE') and label == 'CONFERENCE':
                    return getattr(Event, 'CONFERENCE')
            except Exception:
                pass
            return Event.CONCERT

        def map_product_categorie(label: str):
            label = (label or '').upper()
            return {
                'BILLET': Product.BILLET,
                'FREERES': Product.FREERES,
                'ADHESION': Product.ADHESION,
                'BADGE': Product.BADGE,
            }.get(label, Product.NONE)

        def map_form_field_type(label: str):
            if not label:
                return ProductFormField.FieldType.SHORT_TEXT
            m = {
                'SHORT_TEXT': ProductFormField.FieldType.SHORT_TEXT,
                'LONG_TEXT': ProductFormField.FieldType.LONG_TEXT,
                'SINGLE_SELECT': ProductFormField.FieldType.SINGLE_SELECT,
                'RADIO_SELECT': ProductFormField.FieldType.RADIO_SELECT,
                'MULTI_SELECT': ProductFormField.FieldType.MULTI_SELECT,
                'BOOLEAN': ProductFormField.FieldType.BOOLEAN,
            }
            return m.get(label.upper(), ProductFormField.FieldType.SHORT_TEXT)

        # Palette Material Design (classiques) — couleurs lisibles
        MATERIAL_COLORS = [
            # Reds / Pinks
            "#F44336", "#E91E63", "#FF5252", "#FF4081",
            # Purples / Deep Purples
            "#9C27B0", "#673AB7", "#BA68C8", "#9575CD",
            # Blues / Light Blues / Cyan
            "#3F51B5", "#2196F3", "#03A9F4", "#00BCD4", "#64B5F6", "#4DD0E1",
            # Teal / Green / Light Green
            "#009688", "#4CAF50", "#8BC34A", "#26A69A", "#66BB6A", "#9CCC65",
            # Lime / Amber / Orange / Deep Orange
            "#CDDC39", "#FFC107", "#FF9800", "#FF5722", "#FFD54F", "#FFA726", "#FF7043",
            # Brown / Blue Grey / Grey
            "#795548", "#607D8B", "#9E9E9E",
        ]

        def random_material_color() -> str:
            return random.choice(MATERIAL_COLORS)

        def ensure_tag(name: str):
            if not name:
                return None
            # FALC: On crée le tag s'il n'existe pas. On lui donne une couleur aléatoire (palette Material Design).
            t, created = Tag.objects.get_or_create(
                name=name,
                defaults={"color": random_material_color()},
            )
            # Si le tag existait mais sans couleur, on lui en assigne une maintenant (idempotent sinon).
            if not getattr(t, "color", None):
                t.color = random_material_color()
                try:
                    t.save(update_fields=["color"])
                except Exception:
                    # Si le modèle Tag n'a pas de champ color dans certains environnements, on ignore gentiment.
                    pass
            return t

        def ensure_option(name: str):
            if not name:
                return None
            opt, _ = OptionGenerale.objects.get_or_create(name=name)
            return opt

        def map_participation_state(label: str) -> str:
            """Mappe une chaîne vers une constante de Participation.State."""
            if not label:
                return Participation.State.APPROVED_ADMIN
            u = label.upper()
            mapping = {
                'REQUESTED': Participation.State.REQUESTED,
                'APPROVED_ADMIN': Participation.State.APPROVED_ADMIN,
                'COMPLETED_USER': Participation.State.COMPLETED_USER,
                'VALIDATED_ADMIN': Participation.State.VALIDATED_ADMIN,
                # Les anciennes fixtures pouvaient contenir REJECTED_ADMIN
                # Le modèle n'expose que "REJECTED"
                'REJECTED_ADMIN': Participation.State.REJECTED,
                'REJECTED': Participation.State.REJECTED,
            }
            return mapping.get(u, Participation.State.APPROVED_ADMIN)

        created_tenants: list[Client] = []
        with schema_context('public'):
            domain_base = os.getenv("DOMAIN", "example.org")

            for fx in fixtures:
                name = fx.get('name')
                admin_email = fx.get('email')

                if not name:
                    continue

                schema = slugify(name)
                # Le moteur de monnaie suit le drapeau `caisse_v1_legacy` de la fixture.
                # / The currency engine follows the fixture's `caisse_v1_legacy` flag.
                moteur_du_lieu = moteur_de_monnaie_du_lieu_de_demo(fx)
                # Sans clé `categorie`, c'est un lieu ordinaire.
                # / Without a `categorie` key, it is an ordinary venue.
                categorie_du_lieu = fx.get('categorie', Client.SALLE_SPECTACLE)

                # Étape 1: création/maj du tenant sans auto_create_schema
                tenant = Client.objects.filter(schema_name=schema).first()
                if not tenant:
                    tenant = Client(
                        schema_name=schema,
                        name=name,
                        on_trial=False,
                        categorie=categorie_du_lieu,
                        moteur_monnaie=moteur_du_lieu,
                    )
                    tenant.auto_create_schema = False
                    tenant.save()
                else:
                    # Harmoniser les champs principaux si le tenant existait déjà
                    updated = False
                    if tenant.name != name:
                        tenant.name = name
                        updated = True
                    if tenant.on_trial:
                        tenant.on_trial = False
                        updated = True
                    if tenant.categorie != categorie_du_lieu:
                        tenant.categorie = categorie_du_lieu
                        updated = True
                    if tenant.moteur_monnaie != moteur_du_lieu:
                        tenant.moteur_monnaie = moteur_du_lieu
                        updated = True
                    if updated:
                        tenant.save()

                # Création idempotente du schéma via SQL (même philosophie que cron_morning)
                try:
                    with connection.cursor() as cursor:
                        cursor.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}";')
                except Exception as e:
                    logger.warning(f"Impossible de créer le schéma '{schema}' pour le tenant {name}: {e}")
                    raise ValueError(f"Impossible de créer le schéma '{schema}' pour le tenant {name}: {e}")

                # Domaine principal idempotent et rattaché au tenant
                try:
                    domain_str = f"{schema}.{domain_base}"
                    domain_obj, _ = Domain.objects.get_or_create(
                        domain=domain_str,
                        tenant=tenant,
                        defaults=dict(is_primary=True)
                    )
                    # La landing garde le domaine racine comme domaine principal.
                    # / The landing keeps the root domain as its primary one.
                    porte_la_racine = tenant.domains.filter(domain=domain_base).exists()
                    if not getattr(domain_obj, 'is_primary', False) and not porte_la_racine:
                        domain_obj.is_primary = True
                        try:
                            domain_obj.save(update_fields=['is_primary'])
                        except Exception:
                            domain_obj.save()
                except Exception as e:
                    logger.warning(f"Impossible d'assurer le domaine principal pour {name}: {e}")


                created_tenants.append(tenant)

        # -----------------------------
        # 1.b) Migrations des tenants via subprocess, un lieu après l'autre
        # -----------------------------
        try:
            import subprocess, sys
            logger.info("Lancement des migrations des tenants (un lieu après l'autre)...")
            # Ne pas capturer stdout/stderr pour laisser la sortie s'afficher dans le terminal.
            # Exécuteur standard, JAMAIS --executor=multiprocessing : deux lieux migrés en
            # parallèle s'interbloquent dans PostgreSQL (clés étrangères vers les tables
            # partagées du schéma public).
            # / Standard executor: parallel tenant migrations deadlock in PostgreSQL.
            subprocess.run(
                [sys.executable, "manage.py", "migrate_schemas"],
                check=True,
            )
            logger.info("Migrations terminées.")
        except subprocess.CalledProcessError as e:
            logger.error(
                "Erreur de migration (return code: %s). Voir la sortie ci-dessus pour les détails.",
                e.returncode,
            )
            raise e

        # -----------------------------
        # 2) Remplissage des données par tenant
        # -----------------------------
        logger.info(f"created_tenants : {created_tenants}")
        for tenant in created_tenants:
            with (tenant_context(tenant)):
                logger.info(f"\nSeed démo pour le tenant: {tenant.name}\n")
                # Adresse principale (optionnelle)
                fx = next((f for f in fixtures if f.get('name') == tenant.name), None)
                if not fx:
                    continue

                # FALC: On ajoute l'admin comme gestionnaire du tenant.
                try:
                    admin_user: TibilletUser = get_or_create_user(fx.get('email'), send_mail=False)
                    admin_user.client_admin.add(tenant)
                    admin_user.is_staff = True
                    admin_user.save()
                    # Comme l'onboarding : le premier admin reçoit le récap du matin et
                    # les rapports. Ajout par pk (le M2M vise le proxy HumanUser).
                    # / Like the onboarding: the first admin gets the mails.
                    from comptabilite.models import ConfigurationDesRapports
                    ConfigurationDesRapports.get_solo().destinataires.add(admin_user.pk)
                except Exception as e:
                    logger.error(f"Impossible d'ajouter l'admin au tenant {name}: {e}")
                    raise e


                addr_data = fx.get('adresse') or {}
                addr_obj = None
                if addr_data:
                    addr_defaults = {
                        'street_address': addr_data.get('street_address') or '',
                        'address_locality': addr_data.get('address_locality') or '',
                        'address_region': addr_data.get('address_region') if 'address_region' in addr_data else None,
                        'postal_code': addr_data.get('postal_code') or '',
                        'address_country': addr_data.get('address_country') or 'FR',
                        'latitude': addr_data.get('latitude') or None,
                        'longitude': addr_data.get('longitude') or None,
                        'is_main': True,
                    }
                    addr_obj, _ = PostalAddress.objects.get_or_create(
                        name=addr_data.get('name') or f"Adresse {tenant.name}",
                        defaults=addr_defaults,
                    )

                # -----------------------------
                # Configuration du tenant
                # -----------------------------
                # FALC: On remplit les infos de configuration (texte d'accueil, TVA, SIREN, contact, Stripe).
                try:
                    config = Configuration.get_solo()
                    config.organisation = tenant.name
                    # Champs texte d'accueil
                    config.short_description = fx.get('short_description')
                    config.long_description = fx.get('long_description')
                    # Coordonnées et identifiants
                    config.tva_number = fx.get('tva_number')
                    config.siren = fx.get('siren')
                    config.phone = fx.get('phone')

                    config.email = admin_user.email

                    # Liens publics
                    config.site_web = fx.get('site_web')
                    config.legal_documents = fx.get('legal_documents')
                    # Stripe (mode test pour la démo)
                    config.stripe_mode_test = bool(fx.get('stripe_mode_test'))
                    config.stripe_connect_account_test = fx.get('stripe_connect_account_test')
                    config.stripe_payouts_enabled = bool(fx.get('stripe_payouts_enabled'))

                    # Adresse principale liée à la config
                    if addr_obj:
                        config.postal_address = addr_obj

                    # Démo/dev : on active par défaut les modules du dashboard qui
                    # valent pour tous les lieux (billetterie, adhésion, financement
                    # participatif, fédération, inventaire, réservation de ressources,
                    # bénévolat, badges),
                    # pour que l'admin ET les tests disposent de tout. Les modules de la
                    # caisse V2 dépendent du lieu : ils sont traités juste en dessous.
                    # / Demo/dev: enable by default the dashboard modules that apply to
                    #   every venue, so the admin AND the tests get everything. The V2
                    #   cash register modules depend on the venue: handled below.
                    config.module_billetterie = True
                    config.module_adhesion = True
                    config.module_crowdfunding = True
                    config.module_federation = True
                    config.module_inventaire = True
                    config.module_booking = True
                    config.module_benevolat = True
                    config.module_openbadge = True

                    # Un lieu marque "caisse_v1_legacy" dans les fixtures accueille une
                    # caisse LaBoutik V1 (conteneur separe). Sa monnaie locale ne vit PAS
                    # dans fedow_core mais dans le Fedow distant : on laisse donc la caisse
                    # V2 eteinte. Trois raisons, toutes verifiables :
                    #   1. deux caisses actives sur un meme lieu tiennent deux soldes
                    #      distincts, et rien ne les reconcilie ;
                    #   2. l'onboard LaBoutik V1 est refuse tant que module_caisse est actif
                    #      (cf. ApiBillet.views.Onboard_laboutik) ;
                    #   3. le handshake V1 pose une cle RSA cashless sur la place Fedow, ce
                    #      qui retire a Lespass le droit d'appeler Fedow avec sa seule cle de
                    #      place (Fedow exige alors une signature de place) : les appels du
                    #      kiosk et de la caisse V2 tomberaient en 403.
                    # / A venue flagged "caisse_v1_legacy" hosts a V1 POS: keep the V2 cash
                    #   register off (two registers = two diverging balances, onboard refused,
                    #   and Fedow then requires a place signature Lespass cannot produce).
                    lieu_reserve_a_la_caisse_v1 = bool(fx.get('caisse_v1_legacy'))
                    config.module_monnaie_locale = not lieu_reserve_a_la_caisse_v1
                    config.module_caisse = not lieu_reserve_a_la_caisse_v1
                    config.module_kiosk = not lieu_reserve_a_la_caisse_v1

                    config.save()

                    # Active le prélèvement SEPA si la fixture le demande.
                    # On le fait APRÈS le save principal et dans un bloc isolé :
                    # Configuration.save() vérifie la capability SEPA via l'API
                    # Stripe et lève une erreur si elle n'est pas active sur le
                    # compte connecté. Sans cet isolement, un compte sans SEPA
                    # ferait perdre toute la configuration du tenant.
                    # / Enable SEPA only if requested, after the main save and in an
                    # isolated block: Configuration.save() checks the Stripe SEPA
                    # capability and raises if inactive. Without isolation, a compte
                    # without SEPA would discard the whole tenant configuration.
                    if fx.get('stripe_accept_sepa'):
                        try:
                            config.stripe_accept_sepa = True
                            config.save()
                            logger.info(f"SEPA activé pour {tenant.name}")
                        except Exception as e:
                            logger.warning(
                                f"SEPA non activé pour {tenant.name} "
                                f"(capability Stripe absente ou inactive ?) : {e}"
                            )

                except Exception as e:
                    logger.warning(f"Impossible de configurer Configuration pour {tenant.name}: {e}")

                FedowAPI()
                if not FedowConfig.get_solo().can_fedow():
                    raise Exception('Erreur on install : can_fedow = False')


                # Actifs Fedow (création sur demande seulement)
                def map_asset_category(cat: str):
                    c = (cat or '').upper()
                    try:
                        if c == 'TOKEN_LOCAL_FIAT':
                            return AssetFedowPublic.TOKEN_LOCAL_FIAT
                        if c == 'TIME':
                            return AssetFedowPublic.TIME
                        if hasattr(AssetFedowPublic, c):
                            return getattr(AssetFedowPublic, c)
                    except Exception:
                        pass
                    return AssetFedowPublic.TOKEN_LOCAL_FIAT

                assets_by_name: dict[str, AssetFedowPublic] = {}
                try:
                    declared_assets = fx.get('assets', []) or []
                except Exception:
                    declared_assets = []
                if declared_assets:
                    try:
                        fedow_config = FedowConfig.get_solo()
                        fedow_asset = AssetFedow(fedow_config=fedow_config)
                        for a in declared_assets:
                            try:
                                payload = AssetFedowPublic(
                                    name=a.get('name'),
                                    currency_code=a.get('currency_code'),
                                    category=map_asset_category(a.get('category')),
                                )
                                asset_data, _created = fedow_asset.get_or_create_token_asset(payload)
                                obj = AssetFedowPublic.objects.filter(uuid=asset_data.get('uuid')).first()
                                if obj:
                                    assets_by_name[obj.name] = obj
                            except Exception as e:
                                logger.warning(f"Asset Fedow non créé/assuré pour '{tenant.name}': {e}")
                    except Exception as e:
                        logger.warning(f"Impossible d'initialiser les assets Fedow pour {tenant.name}: {e}")

                # Adhésions (produits)
                for adh in fx.get('adhesions', []) or []:
                    prod, _ = Product.objects.get_or_create(
                        name=adh['name'],
                        defaults={
                            'categorie_article': map_product_categorie(adh.get('categorie_article') or 'ADHESION'),
                            'short_description': adh.get('short_description') or '',
                            'long_description': adh.get('long_description') or '',
                        }
                    )
                    # Options (checkbox)
                    for opt_name in adh.get('options', []) or []:
                        opt = ensure_option(opt_name)
                        if opt:
                            prod.option_generale_checkbox.add(opt)
                    # Options (radio)
                    for opt_name in adh.get('options_radio', []) or []:
                        opt = ensure_option(opt_name)
                        if opt:
                            prod.option_generale_radio.add(opt)
                    # FALC: Champs de formulaire dynamiques au niveau de l'adhésion (si fournis dans la fixture)
                    for ff in adh.get('form_fields', []) or []:
                        try:
                            ProductFormField.objects.get_or_create(
                                product=prod,
                                label=ff.get('label') or 'Champ',
                                defaults={
                                    'field_type': map_form_field_type(ff.get('field_type')),
                                    'required': bool(ff.get('required')),
                                    'order': ff.get('order') or 0,
                                    'help_text': ff.get('help_text'),
                                    'options': ff.get('options'),
                                }
                            )
                        except Exception as e:
                            logger.warning(f"Impossible de créer ProductFormField pour l'adhésion '{prod.name}': {e}")
                    # Tarifs
                    for pr in adh.get('prices', []) or []:
                        sub_label = (pr.get('subscription_type') or 'YEAR').upper()
                        sub_value = getattr(Price, sub_label, Price.YEAR)
                        # Prépare les champs Fedow éventuels
                        fedow_defaults = {}
                        try:
                            if pr.get('fedow_reward_enabled'):
                                fedow_defaults['fedow_reward_enabled'] = True
                                fedow_defaults['fedow_reward_amount'] = pr.get('fedow_reward_amount')
                                # Priorité: uuid direct, sinon par nom, sinon asset local par défaut
                                asset_uuid = pr.get('fedow_reward_asset')
                                asset_name = pr.get('fedow_reward_asset_name')
                                asset_obj = None
                                if asset_uuid:
                                    asset_obj = AssetFedowPublic.objects.filter(uuid=asset_uuid).first()
                                    if not asset_obj:
                                        logger.warning(f"Asset UUID '{asset_uuid}' introuvable pour le tenant {tenant.name}. Récompense ignorée.")
                                if not asset_obj and asset_name:
                                    # Cherche dans la base du tenant, sinon dans les assets déclarés
                                    asset_obj = AssetFedowPublic.objects.filter(name=asset_name).first() or assets_by_name.get(asset_name)
                                if asset_obj:
                                    fedow_defaults['fedow_reward_asset'] = asset_obj
                                else:
                                    logger.info(f"Aucun asset Fedow lié pour le tarif '{pr.get('name')}' (produit '{prod.name}') — définissez 'fedow_reward_asset' ou 'fedow_reward_asset_name' et déclarez l'asset dans le JSON.")
                        except Exception as e:
                            logger.warning(f"Impossible de traiter la récompense Fedow pour '{adh.get('name')}': {e}")

                        price_obj, created_price = Price.objects.get_or_create(
                            product=prod,
                            name=pr['name'],
                            defaults={
                                'prix': pr.get('prix', 0),
                                'short_description': pr.get('short_description') or '',
                                'long_description': pr.get('long_description') or '',
                                'stock': pr.get('stock'),
                                'manual_validation': bool(pr.get('manual_validation')),
                                'max_per_user': pr.get('max_per_user'),
                                'iteration': pr.get('iteration'),
                                'commitment': bool(pr.get('commitment')),
                                'recurring_payment': bool(pr.get('recurring_payment')),
                                'subscription_type': sub_value,
                                'free_price': bool(pr.get('free_price')),
                                **fedow_defaults,
                            }
                        )
                        # FALC: Vérification simple — si la fixture demande LIFE, on log l'état réel en base
                        if sub_label == 'LIFE':
                            try:
                                logger.info(
                                    f"Tarif LIFE détecté pour '{prod.name}' → '{price_obj.name}' (créé={created_price}). "
                                    f"Valeur enregistrée: subscription_type='{price_obj.subscription_type}' (attendu='{Price.LIFE}')"
                                )
                            except Exception:
                                pass

                # Évènements
                for ev in fx.get('events', []) or []:
                    # FALC: Date aléatoire dans les semaines qui viennent (entre +7 et +90 jours).
                    # La Salle de résidence et concert a un horizon de 90 jours
                    # (booking/management/commands/create_booking_fixtures.py) : ses
                    # créneaux bloqués par ces événements doivent être visibles.
                    # / Random date in the coming weeks: within the concert room's
                    # 90-day booking horizon, so its blocked slots are visible.
                    try:
                        when = fake.date_time_between(
                            start_date="+7d",
                            end_date="+90d",
                            tzinfo=timezone.get_current_timezone(),
                        )
                    except Exception:
                        # Secours: +30 jours
                        when = timezone.now() + timedelta(days=30)
                    # L'heure aussi est tirée au hasard par faker : sans cette
                    # remise à l'heure, la démo affiche « Journée apprenante,
                    # 03H47 » ou « Concert, 06H12 ». On garde la date tirée et
                    # on pose une heure de programmation plausible, à la
                    # demi-heure. / faker also randomises the time: without this
                    # reset the demo shows a concert at 06:12. We keep the drawn
                    # date and set a believable programme time, on the half hour.
                    when = when.replace(
                        hour=random.choice([10, 14, 17, 18, 19, 20, 21]),
                        minute=random.choice([0, 30]),
                        second=0,
                        microsecond=0,
                    )
                    # Fin = début + 3 h. Indispensable pour la démo du blocage de
                    # salle : un événement sans fin ne bloque aucun créneau
                    # (booking_engine.get_event_intervals_blocking_resource).
                    # / End = start + 3 h: an event without an end blocks no slot.
                    event_obj, created_event = Event.objects.get_or_create(
                        name=ev['name'],
                        defaults={
                            'datetime': when,
                            'end_datetime': when + timedelta(hours=3),
                            'categorie': map_event_categorie(ev.get('categorie') or 'CONCERT'),
                            'postal_address': addr_obj,
                            'jauge_max': ev.get('jauge_max') or 50,
                            'max_per_user': ev.get('max_per_user') or 10,
                            'short_description': ev.get('short_description') or '',
                            'long_description': ev.get('long_description') or '',
                        }
                    )

                    for tag_name in ev.get('tags', []) or []:
                        tag = ensure_tag(tag_name)
                        if tag:
                            event_obj.tag.add(tag)

                    # FALC: Pour l'évènement Chantier participatif, on ajoute une mention de récompense en monnaie temps
                    # et on s'assure que le tag « Monnaie temps » est présent.
                    if ev.get('name') == "Chantier participatif : besoin de volontaires":
                        bonus_text = (
                            "\n\nRécompense en monnaie temps :\n"
                            "Inscrivez‑vous aux missions bénévoles et recevez de la monnaie temps sur votre portefeuille TiBillet.\n"
                            "Dépensez cette monnaie temps dans le FabLab', à l'espace coworking ou réservez un atelier musique."
                        )
                        try:
                            new_ld = (event_obj.long_description or "")
                            if "monnaie temps".lower() not in new_ld.lower():
                                new_ld = (ev.get('long_description') or new_ld or "") + bonus_text
                                event_obj.long_description = new_ld
                                event_obj.save(update_fields=['long_description'])
                        except Exception:
                            pass
                        tag_mt = ensure_tag("Monnaie temps")
                        if tag_mt:
                            event_obj.tag.add(tag_mt)

                    # Produits liés à l'évènement
                    for prod_def in ev.get('products', []) or []:
                        p, _ = Product.objects.get_or_create(
                            name=prod_def['name'],
                            defaults={
                                'categorie_article': map_product_categorie(prod_def.get('categorie_article')),
                                'nominative': bool(prod_def.get('nominative')),
                                'short_description': prod_def.get('short_description') or '',
                                'long_description': prod_def.get('long_description') or '',
                            }
                        )
                        # Billet de spectacle : TVA 5,5 %. `update()` : aucun signal,
                        # aucun appel Stripe. / Show ticket: 5.5 % VAT, no signal.
                        if p.categorie_article == Product.BILLET:
                            tva_des_billets, _ = Tva.objects.get_or_create(tva_rate=Decimal("5.50"))
                            Product.objects.filter(pk=p.pk).update(tva=tva_des_billets)
                        # Tarifs du produit
                        for pr in prod_def.get('prices', []) or []:
                            defaults = {
                                'prix': pr.get('prix', 0),
                                'free_price': bool(pr.get('free_price')),
                                'short_description': pr.get('short_description') or '',
                                'long_description': pr.get('long_description') or '',
                                'stock': pr.get('stock'),
                                'manual_validation': bool(pr.get('manual_validation')),
                                'max_per_user': pr.get('max_per_user'),
                                'iteration': pr.get('iteration'),
                                'commitment': bool(pr.get('commitment')),
                                'recurring_payment': bool(pr.get('recurring_payment')),
                                'subscription_type': getattr(Price, (pr.get('subscription_type') or 'NA').upper(), Price.NA),
                            }
                            adhesion_name = pr.get('adhesion_obligatoire')
                            price_obj, _created = Price.objects.get_or_create(
                                product=p,
                                name=pr['name'],
                                defaults=defaults,
                            )
                            if adhesion_name and _created:
                                try:
                                    adhesion_prod = Product.objects.get(name=adhesion_name)
                                    price_obj.adhesions_obligatoires.add(adhesion_prod)
                                except Product.DoesNotExist:
                                    logger.warning(f"Adhésion requise '{adhesion_name}' introuvable pour '{p.name}'.")
                        event_obj.products.add(p)

                        # Champs de formulaire optionnels
                        for ff in prod_def.get('form_fields', []) or []:
                            try:
                                ProductFormField.objects.get_or_create(
                                    product=p,
                                    label=ff.get('label') or 'Champ',
                                    defaults={
                                        'field_type': map_form_field_type(ff.get('field_type')),
                                        'required': bool(ff.get('required')),
                                        'order': ff.get('order') or 0,
                                        'help_text': ff.get('help_text'),
                                        'options': ff.get('options'),
                                    }
                                )
                            except Exception as e:
                                logger.warning(f"Impossible de créer ProductFormField pour '{p.name}': {e}")

                    # Sous-évènements (actions) avec parent
                    for child in ev.get('children', []) or []:
                        # FALC: Chaque sous‑évènement se place après le parent, avec un petit décalage aléatoire
                        child_when = when + timedelta(days=random.randint(0, 14), hours=random.randint(1, 6))
                        child_event, _ = Event.objects.get_or_create(
                            name=child['name'],
                            defaults={
                                'datetime': child_when,
                                'end_datetime': child_when + timedelta(hours=3),
                                'categorie': map_event_categorie(child.get('categorie') or 'ACTION'),
                                'postal_address': addr_obj,
                                'jauge_max': child.get('jauge_max') or 10,
                                'max_per_user': child.get('max_per_user') or 1,
                                'parent': event_obj,
                            }
                        )

                        # FALC: Pour les sous‑évènements d'action, on crée un produit de réservation gratuite
                        # et on active une récompense de monnaie temps au scan du billet.
                        try:
                            action_prod, _ = Product.objects.get_or_create(
                                name=f"Inscription bénévolat — {child['name']}",
                                defaults={
                                    'categorie_article': Product.FREERES,
                                    'nominative': False,
                                    'short_description': "Inscription gratuite pour cette action",
                                    'long_description': "Votre aide est précieuse ! Une petite récompense en monnaie temps vous sera créditée lors du scan de votre billet.",
                                }
                            )
                            # Lier le produit à l'évènement enfant
                            child_event.products.add(action_prod)

                            # Récupère/crée le tarif gratuit (post_save crée normalement un 0€)
                            price = Price.objects.filter(product=action_prod).order_by('order').first()
                            if not price:
                                price, _ = Price.objects.get_or_create(
                                    product=action_prod,
                                    name="Tarif gratuit",
                                    defaults={'prix': 0}
                                )
                            # Activer la récompense au scan.
                            #
                            # La tâche qui verse la récompense
                            # (BaseBillet/tasks.py, refill_..._from_ticket_scanned)
                            # exige les TROIS champs ENSEMBLE :
                            #     reward_on_ticket_scanned AND fedow_reward_asset
                            #                              AND fedow_reward_amount
                            # Poser le drapeau sans l'asset rend donc le mécanisme
                            # INERTE, et rien ne le signale : ni erreur, ni log,
                            # ni billet en anomalie. On cherche l'asset D'ABORD,
                            # et on n'active rien si on ne le trouve pas.
                            # / The reward task requires all THREE fields together.
                            # Setting the flag without the asset makes the whole
                            # mechanism silently inert. Resolve the asset FIRST.
                            #
                            # La recherche va en BASE puis dans les assets déclarés
                            # par ce run — même ordre que la récompense d'adhésion
                            # plus haut. Se fier au seul dict du run échoue dès que
                            # l'appel Fedow qui le remplit n'a pas abouti : le dict
                            # reste vide alors que l'asset existe bien en base.
                            # / Look in the DB first, then in this run's declared
                            # assets — same order as the membership reward above.
                            nom_asset_recompense = 'MTemps'
                            asset_de_recompense = (
                                AssetFedowPublic.objects.filter(
                                    name=nom_asset_recompense,
                                ).first()
                                or assets_by_name.get(nom_asset_recompense)
                            )

                            if not asset_de_recompense:
                                logger.warning(
                                    f"Asset '{nom_asset_recompense}' introuvable : "
                                    f"la récompense au scan de "
                                    f"'{child.get('name')}' n'est PAS activée. "
                                    f"L'activer sans asset la rendrait inerte en silence."
                                )
                            else:
                                updated_fields = []
                                if not price.reward_on_ticket_scanned:
                                    price.reward_on_ticket_scanned = True
                                    updated_fields.append('reward_on_ticket_scanned')
                                if price.fedow_reward_asset_id != asset_de_recompense.uuid:
                                    price.fedow_reward_asset = asset_de_recompense
                                    updated_fields.append('fedow_reward_asset')
                                # Montant symbolique par scan (1 unité de temps)
                                if price.fedow_reward_amount != 1:
                                    price.fedow_reward_amount = 1
                                    updated_fields.append('fedow_reward_amount')
                                if updated_fields:
                                    try:
                                        price.save(update_fields=updated_fields)
                                    except Exception:
                                        price.save()
                        except Exception as e:
                            logger.warning(f"Impossible de configurer la récompense monnaie temps pour '{child.get('name')}' : {e}\n")

                logger.info(f"Données importées pour {tenant.name} (idempotent)")

                # -----------------------------
                # Initiatives (crowds) — import depuis les fixtures
                # -----------------------------
                # FALC: On intègre les initiatives ici pour centraliser toutes les données démo dans ce JSON.
                inits = fx.get('initiatives', []) or []
                if inits:
                    # Préparer des tags utiles (couleurs déjà gérées par ensure_tag)
                    admin_email_env = config.email

                    for init in inits:
                        # Préparer une variable d'initiative hors try pour éviter UnboundLocalError en cas d'échec
                        initiative_obj = None
                        try:
                            name = init.get('name')
                            if not name:
                                continue
                            # funding_goal (en unités) peut exister dans les fixtures uniquement
                            # Il n'est plus stocké sur le modèle. On le conserve pour éventuellement
                            # générer des lignes budgétaires par défaut si aucune n'est fournie.
                            currency = init.get('currency') or '€'
                            goal_units = init.get('funding_goal') or 0

                            initiative_obj, _ = Initiative.objects.get_or_create(
                                name=name,
                                defaults=dict(
                                    short_description=init.get('short_description') or '',
                                    description=init.get('description') or '',
                                    archived=bool(init.get('archived', False)),
                                    vote=bool(init.get('vote', False)),
                                    budget_contributif=bool(init.get('budget_contributif', False)),
                                    adaptative_funding_goal_on_participation=bool(init.get('adaptative_funding_goal_on_participation', False)),
                                    funding_mode=init.get('funding_mode') or 'cascade',
                                    currency=currency,
                                    direct_debit=bool(init.get('direct_debit', False)),
                                )
                            )
                            # Mise à jour minimale si l'objet existait déjà (idempotent + refresh)
                            fields_to_update = []
                            for fld, fxkey, transform in [
                                ('short_description', 'short_description', str),
                                ('description', 'description', str),
                                ('currency', 'currency', str),
                            ]:
                                val = init.get(fxkey)
                                if val is not None and getattr(initiative_obj, fld) != transform(val):
                                    setattr(initiative_obj, fld, transform(val))
                                    fields_to_update.append(fld)
                            for bfield in ['archived', 'budget_contributif', 'adaptative_funding_goal_on_participation', 'direct_debit']:
                                if bfield in init and getattr(initiative_obj, bfield) != bool(init.get(bfield)):
                                    setattr(initiative_obj, bfield, bool(init.get(bfield)))
                                    fields_to_update.append(bfield)
                            if 'funding_mode' in init and initiative_obj.funding_mode != init.get('funding_mode'):
                                initiative_obj.funding_mode = init.get('funding_mode')
                                fields_to_update.append('funding_mode')
                            if fields_to_update:
                                initiative_obj.save(update_fields=fields_to_update)

                            # Tags
                            for tag_name in init.get('tags', []) or []:
                                t = ensure_tag(tag_name)
                                if t:
                                    initiative_obj.tags.add(t)

                            # Lier un asset (ex: monnaie temps) si demandé
                            asset_name = init.get('asset_name')
                            if asset_name:
                                try:
                                    asset_obj = AssetFedowPublic.objects.filter(name=asset_name).first()
                                    if asset_obj and getattr(initiative_obj, 'asset_id', None) != asset_obj.uuid:
                                        initiative_obj.asset = asset_obj
                                        initiative_obj.save(update_fields=['asset'])
                                except Exception as e:
                                    logger.warning(f"Impossible de lier l'asset '{asset_name}' à l'initiative '{name}': {e}")

                            # -----------------------------
                            # Lignes budgétaires (BudgetItem)
                            # -----------------------------
                            # Nouveau: l'objectif total affiché provient de la somme des BudgetItem approuvés.
                            # Le JSON de démo peut fournir init['budget_items'] comme liste de dicts:
                            #   { description, amount_eur, state(optional: requested/approved/rejected),
                            #     contributor_email(optional), validator_email(optional) }
                            try:
                                budget_items = init.get('budget_items') or []
                            except Exception:
                                budget_items = []

                            # Helper pour récupérer un utilisateur par email (ou créer un placeholder)
                            def _get_user(email: str) -> TibilletUser | None:
                                try:
                                    if not email:
                                        return None
                                    user = TibilletUser.objects.filter(email=email).first()
                                    if user:
                                        return user
                                    # fallback: créer un user minimal via utilitaire
                                    try:
                                        u = get_or_create_user(email=email, send_mail=False)
                                        return u
                                    except Exception:
                                        return None
                                except Exception:
                                    return None

                            # Création depuis fixtures si fournis
                            created_any_bi = False
                            for bi in budget_items:
                                try:
                                    desc = (bi.get('description') or '').strip()
                                    # Supporte amount_eur (clé historique) et amount (nouvelle clé en unités)
                                    raw_amount = bi.get('amount_eur')
                                    if raw_amount is None:
                                        raw_amount = bi.get('amount')
                                    amt_eur = Decimal(str(raw_amount or 0))
                                except Exception:
                                    desc = ''
                                    amt_eur = Decimal('0')
                                if not desc or amt_eur <= 0:
                                    continue
                                # Les BudgetItem.amount sont stockés en centimes (int)
                                try:
                                    amt_cents = int((amt_eur * 100).to_integral_value())
                                except Exception:
                                    amt_cents = int(round(float(amt_eur) * 100))
                                state = (bi.get('state') or 'approved').strip().lower()
                                if state not in ['requested', 'approved', 'rejected']:
                                    state = 'approved'
                                # Supporte contributor_email (historique) et contributor (nouvelle clé email)
                                contributor_email = bi.get('contributor_email') or bi.get('contributor')
                                contributor = _get_user(contributor_email or admin_email_env)
                                validator = None
                                if state in ['approved', 'rejected']:
                                    validator = _get_user(bi.get('validator_email') or admin_email_env)

                                # Idempotence renforcée: utiliser (initiative, description, contributor) comme clé
                                try:
                                    contributor_key = contributor or TibilletUser.objects.filter(email=admin_email_env).first()
                                    bi_obj, created = BudgetItem.objects.get_or_create(
                                        initiative=initiative_obj,
                                        description=desc,
                                        contributor=contributor_key,
                                        defaults={
                                            'amount': amt_cents,
                                            'state': state,
                                            'validator': validator if state in ['approved', 'rejected'] else None,
                                        }
                                    )
                                    if not created:
                                        updates = []
                                        if bi_obj.amount != amt_cents:
                                            bi_obj.amount = amt_cents
                                            updates.append('amount')
                                        if bi_obj.state != state:
                                            bi_obj.state = state
                                            updates.append('state')
                                        if state in ['approved', 'rejected'] and validator and bi_obj.validator_id != getattr(validator, 'id', None):
                                            bi_obj.validator = validator
                                            updates.append('validator')
                                        if updates:
                                            try:
                                                bi_obj.save(update_fields=updates)
                                            except Exception:
                                                bi_obj.save()
                                    created_any_bi = created_any_bi or created
                                except Exception as e:
                                    logger.warning(f"BudgetItem non créé pour '{name}': {e}")

                            # Si aucune ligne n'est fournie dans le JSON, générer une répartition simple (60/40)
                            if not budget_items and (goal_units or 0) > 0:
                                try:
                                    admin_user = TibilletUser.objects.filter(email=admin_email_env).first()
                                    if not admin_user:
                                        admin_user = _get_user(admin_email_env)
                                    g = Decimal(str(goal_units))
                                    p1 = (g * Decimal('0.6')).quantize(Decimal('0.01'))
                                    p2 = (g - p1).quantize(Decimal('0.01'))
                                    # Conversion en centimes
                                    p1_cents = int((p1 * 100).to_integral_value())
                                    p2_cents = int((p2 * 100).to_integral_value())
                                    defaults_common = {
                                        'contributor': admin_user,
                                        'state': 'approved',
                                        'validator': admin_user,
                                    }
                                    # BI 1
                                    BudgetItem.objects.get_or_create(
                                        initiative=initiative_obj,
                                        description=f"{name} – Poste A",
                                        amount=p1_cents,
                                        defaults=defaults_common,
                                    )
                                    # BI 2
                                    BudgetItem.objects.get_or_create(
                                        initiative=initiative_obj,
                                        description=f"{name} – Poste B",
                                        amount=p2_cents,
                                        defaults=defaults_common,
                                    )
                                except Exception as e:
                                    logger.warning(f"Impossible de générer des BudgetItem par défaut pour '{name}': {e}")

                            # Contributions (financières ou en unité)
                            for c in init.get('contributions', []) or []:
                                try:
                                    amount_eur = float(c.get('amount_eur', 0))
                                    amount_cents = int(round(amount_eur * 100))
                                except Exception:
                                    amount_cents = 0
                                contributor_name = (c.get('name') or '')
                                if amount_cents <= 0:
                                    continue
                                exists = Contribution.objects.filter(
                                    initiative=initiative_obj,
                                    amount=amount_cents,
                                    contributor_name=contributor_name or "",
                                    payment_status=Contribution.PaymentStatus.PAID_ADMIN,
                                ).exists()
                                if not exists:
                                    Contribution.objects.create(
                                        initiative=initiative_obj,
                                        amount=amount_cents,
                                        contributor_name=contributor_name,
                                        payment_status=Contribution.PaymentStatus.PAID_ADMIN,
                                    )

                            # Si des participations sont fournies dans le JSON, activer automatiquement
                            # l'affichage du budget contributif pour rendre la section visible sur le front.
                            try:
                                provided_parts = (init.get('participations', []) or [])
                                if provided_parts and not getattr(initiative_obj, 'budget_contributif', False):
                                    initiative_obj.budget_contributif = True
                                    initiative_obj.save(update_fields=['budget_contributif'])
                            except Exception:
                                # ne bloque pas le seed si erreur
                                pass

                            # Participations (demandes de budget)
                            for p in init.get('participations', []) or []:
                                # Remplacement de variable d'env dans l'email si nécessaire
                                raw_email = p.get('user_email') or ''
                                user_email = raw_email.replace('${ADMIN_EMAIL}', admin_email_env) if raw_email else admin_email_env
                                try:
                                    # Autoriser la participation bénévole si requested_value est vide/0
                                    requested_raw = p.get('requested_value')
                                    requested_val = float(requested_raw) if (requested_raw is not None and requested_raw != "") else 0.0
                                except Exception:
                                    requested_val = 0
                                requested_cents = int(round(requested_val * 100)) if requested_val > 0 else None
                                desc = p.get('description') or ''
                                state = map_participation_state(p.get('state'))
                                time_spent = p.get('time_spent_minutes')

                                user = get_or_create_user(user_email, send_mail=False)
                                # Idempotence: ne pas inclure le montant dans la clé, car il peut évoluer
                                part, created = Participation.objects.get_or_create(
                                    initiative=initiative_obj,
                                    participant=user,
                                    description=desc,
                                    defaults={"state": state, "amount": requested_cents},
                                )
                                updates = []
                                if part.amount != requested_cents:
                                    part.amount = requested_cents
                                    updates.append('amount')
                                if part.state != state:
                                    part.state = state
                                    updates.append('state')
                                if time_spent is not None and state in (Participation.State.COMPLETED_USER, Participation.State.VALIDATED_ADMIN):
                                    if part.time_spent_minutes != int(time_spent):
                                        part.time_spent_minutes = int(time_spent)
                                        updates.append('time_spent_minutes')
                                if updates:
                                    part.save(update_fields=updates)
                        except Exception as e:
                            logger.warning(f"Erreur lors de l'import de l'initiative '{init.get('name')}' pour {tenant.name}: {e}")
                        
                        # -----------------------------
                        # Votes depuis fixtures
                        # -----------------------------
                        try:
                            provided_votes = init.get('votes') or []
                        except Exception:
                            provided_votes = []
                        if provided_votes and initiative_obj:
                            # S'assurer que l'initiative a bien l'option de vote activée si des votes sont fournis
                            if not getattr(initiative_obj, 'vote', False):
                                try:
                                    initiative_obj.vote = True
                                    initiative_obj.save(update_fields=['vote'])
                                except Exception:
                                    pass
                            for v in provided_votes:
                                try:
                                    u_email = (v.get('user_email') or '').strip()
                                except Exception:
                                    u_email = ''
                                if not u_email:
                                    continue
                                try:
                                    voter = get_or_create_user(u_email, send_mail=False)
                                    Vote.objects.get_or_create(initiative=initiative_obj, user=voter)
                                except Exception as e:
                                    logger.warning(f"Vote non créé pour '{initiative_obj.name}' ({u_email}): {e}")
                        elif provided_votes and not initiative_obj:
                            # Si l'initiative a échoué à être créée, on ne peut pas créer les votes
                            logger.warning(
                                f"Votes fournis mais initiative introuvable/non créée pour '{init.get('name')}' sur tenant {tenant.name}. Votes ignorés."
                            )

                # -----------------------------
                # Fédérations (agenda + adhésions)
                # -----------------------------
                # FALC: Après la création de TOUS les tenants, on peut lier des fédérations
                # entre lieux. Ici, on lit le bloc "federations" du JSON du tenant courant.
                feds = fx.get('federations', []) or []
                if feds:
                    for fed in feds:
                        try:
                            target_name = fed.get('tenant')
                            if not target_name:
                                continue
                            # Récupérer le tenant cible (dans le schéma public)
                            with schema_context('public'):
                                target_client = Client.objects.filter(name=target_name).first()
                            if not target_client:
                                logger.warning(f"Federation ignorée: tenant cible '{target_name}' introuvable pour {tenant.name}")
                                continue
                            # Créer/mettre à jour la fédération
                            fp, created_fp = FederatedPlace.objects.get_or_create(tenant=target_client)
                            updates = []
                            membership_visible = bool(fed.get('membership_visible'))
                            if fp.membership_visible != membership_visible:
                                fp.membership_visible = membership_visible
                                updates.append('membership_visible')
                            if updates:
                                try:
                                    fp.save(update_fields=updates)
                                except Exception:
                                    fp.save()

                            # Tags: include (tag_filter) et exclude (tag_exclude)
                            include_tags = [t for t in (fed.get('include_tags') or []) if t]
                            exclude_tags = [t for t in (fed.get('exclude_tags') or []) if t]

                            if include_tags is not None:
                                tag_objs = []
                                for name in include_tags:
                                    t = ensure_tag(name)
                                    if t:
                                        tag_objs.append(t)
                                # set() est idempotent et remplace la liste courante par la souhaitée
                                if tag_objs is not None:
                                    fp.tag_filter.set(tag_objs)

                            if exclude_tags is not None:
                                tag_objs = []
                                for name in exclude_tags:
                                    t = ensure_tag(name)
                                    if t:
                                        tag_objs.append(t)
                                if tag_objs is not None:
                                    fp.tag_exclude.set(tag_objs)
                        except Exception as e:
                            logger.warning(f"Erreur lors de la configuration d'une fédération pour {tenant.name}: {e}")

        # -----------------------------
        # 3) Diversité des origines utilisateurs (demo)
        # -----------------------------
        try:
            user_emails = set()
            for fx in fixtures:
                for init in (fx.get('initiatives') or []):
                    for v in (init.get('votes') or []):
                        email = (v.get('user_email') or '').strip()
                        if email:
                            user_emails.add(email)
                    for p in (init.get('participations') or []):
                        email = (p.get('user_email') or '').strip()
                        if email:
                            user_emails.add(email)
            if user_emails and created_tenants:
                seed_tenant = created_tenants[0]
                with tenant_context(seed_tenant):
                    for email in user_emails:
                        get_or_create_user(email, send_mail=False)
                with schema_context('public'):
                    for email in user_emails:
                        user = TibilletUser.objects.filter(email=email).first()
                        if not user:
                            continue
                        user.client_source = random.choice(created_tenants)
                        user.save(update_fields=['client_source'])
        except Exception as e:
            logger.warning(f"Erreur lors de l'assignation aléatoire des origines utilisateur: {e}")

        # -----------------------------

        # 4) Données booking de démonstration (si booking est installé)
        # -----------------------------
        if 'booking' in settings.INSTALLED_APPS:
            from django.core.management import call_command as _call_command
            for tenant in created_tenants:
                with tenant_context(tenant):
                    self.stdout.write(f"Création des données booking pour {tenant.name}…")
                    _call_command('create_booking_fixtures')
                    # Les badges après le booking : ils se relient aux plannings, tâches
                    # et ressources que create_booking_fixtures vient de créer.
                    # / Badges after booking: they link to its plannings and resources.
                    self.stdout.write(f"Création des badges de démo pour {tenant.name}…")
                    _call_command('create_openbadge_fixtures')

        # 5) Images de demo (logos tenants, backgrounds, events)
        # Les images sont pre-telechargees dans Administration/fixtures/
        # et assignees aux objets via StdImageField.save().
        # / Demo images (tenant logos, backgrounds, events)
        # Images are pre-downloaded in Administration/fixtures/
        # and assigned to objects via StdImageField.save().
        # -----------------------------
        # NB : on n'importe ici QUE ce qui sert a la landing SEO V1 (lieux + events).
        # Les images d'adhesions, stickers et initiatives ne sont pas portees.
        # / NB: only what powers the V1 SEO landing (venues + events) is imported here.
        # Membership, sticker and initiative images are intentionally skipped.
        self.stdout.write("Assignation des images de demo…")
        fixtures_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            "fixtures",
        )

        # Images 404 reduites (960x640) — fallback "joli" pour le tenant Lespass.
        # / Resized 404 images (960x640) — pretty fallback for the Lespass tenant.
        images_404_dir = os.path.join(fixtures_dir, "demo_404")
        images_404 = sorted([
            f for f in os.listdir(images_404_dir)
            if f.startswith("404-") and f.endswith(".jpg")
        ]) if os.path.isdir(images_404_dir) else []

        # 5a) Logos des tenants → Configuration.logo
        # Le fichier PNG porte le nom du schema (ex: lespass.png)
        # / Tenant logos → Configuration.logo
        # The PNG file is named after the schema (e.g. lespass.png)
        logos_dir = os.path.join(fixtures_dir, "demo_logos")
        for tenant in created_tenants:
            # Chercher le logo par schema_name OU par slugify(name).
            # Certains tenants ont un schema different du slug de leur nom
            # (ex: tenant "agenda" a schema_name="meta").
            # / Look for logo by schema_name OR by slugify(name).
            # Some tenants have a schema different from their name slug
            # (e.g. tenant "agenda" has schema_name="meta").
            logo_path = os.path.join(logos_dir, f"{tenant.schema_name}.png")
            if not os.path.isfile(logo_path):
                logo_path = os.path.join(logos_dir, f"{slugify(tenant.name)}.png")
            if not os.path.isfile(logo_path):
                continue
            with tenant_context(tenant):
                config = Configuration.get_solo()
                # Verifier que le logo existe PHYSIQUEMENT sur le disque.
                # Apres un flush, le champ Django est encore renseigne mais
                # le fichier a ete supprime par le nettoyage media.
                # / Check that the logo physically EXISTS on disk.
                # After a flush, the Django field is still set but
                # the file was deleted by the media cleanup.
                if config.logo:
                    try:
                        logo_exists = config.logo.storage.exists(config.logo.name)
                    except Exception:
                        logo_exists = False
                    if logo_exists:
                        continue
                with open(logo_path, "rb") as f:
                    config.logo.save(
                        f"{tenant.schema_name}_logo.png",
                        ContentFile(f.read()),
                        save=True,
                    )
                self.stdout.write(f"  Logo: {tenant.name}")

        # 5b) Background du tenant → Configuration.img
        # Image de fond + social_card (Open Graph) du lieu.
        # Lespass → image 404 (jolie). Autres → image picsum.
        # / Tenant background → Configuration.img
        # Background image + social_card (Open Graph) of the venue.
        # Lespass → 404 image (pretty). Others → picsum image.
        backgrounds_dir = os.path.join(fixtures_dir, "demo_backgrounds")
        background_images = sorted([
            f for f in os.listdir(backgrounds_dir)
            if f.endswith(".jpg")
        ]) if os.path.isdir(backgrounds_dir) else []

        bg_index = 0
        for tenant in created_tenants:
            with tenant_context(tenant):
                # L'image de la landing est posée par charger_site_tibillet.
                # / The landing's image is set by charger_site_tibillet.
                if tenant.schema_name == "landing":
                    continue
                config = Configuration.get_solo()
                if config.img:
                    try:
                        img_exists = config.img.storage.exists(config.img.name)
                    except Exception:
                        img_exists = False
                    if img_exists:
                        bg_index += 1
                        continue

                # Lespass → image 404, autres → picsum
                # / Lespass → 404 image, others → picsum
                if tenant.schema_name == "lespass" and images_404:
                    img_file = images_404[0]
                    img_path = os.path.join(images_404_dir, img_file)
                elif background_images:
                    img_file = background_images[bg_index % len(background_images)]
                    img_path = os.path.join(backgrounds_dir, img_file)
                else:
                    bg_index += 1
                    continue

                with open(img_path, "rb") as f:
                    config.img.save(
                        f"{tenant.schema_name}_bg.jpg",
                        ContentFile(f.read()),
                        save=True,
                    )
                self.stdout.write(f"  Background: {tenant.name}")
            bg_index += 1

        # 5c) Event.img (image principale)
        # Pour Lespass → image 404 du projet. Pour les autres → image picsum.
        # / Event main image
        # For Lespass → project 404 image. For others → picsum image.
        events_dir = os.path.join(fixtures_dir, "demo_events")
        event_images = sorted([
            f for f in os.listdir(events_dir)
            if f.endswith(".jpg")
        ]) if os.path.isdir(events_dir) else []

        def _choisir_image_event(tenant, index):
            """
            Pour Lespass → image 404 du projet. Pour les autres → image picsum.
            / For Lespass → project 404 image. For others → picsum image.
            """
            if tenant.schema_name == "lespass" and images_404:
                img_file = images_404[index % len(images_404)]
                return os.path.join(images_404_dir, img_file)
            elif event_images:
                img_file = event_images[index % len(event_images)]
                return os.path.join(events_dir, img_file)
            return None

        img_count = 0
        for tenant in created_tenants:
            idx = 0
            with tenant_context(tenant):
                for event_obj in Event.objects.filter(img="").order_by("datetime"):
                    img_path = _choisir_image_event(tenant, idx)
                    if img_path:
                        with open(img_path, "rb") as f:
                            event_obj.img.save(
                                f"event_{event_obj.slug or event_obj.pk}.jpg",
                                ContentFile(f.read()),
                                save=True,
                            )
                        img_count += 1
                    idx += 1
        self.stdout.write(f"  Events: {img_count} images assignees")

        # Export du dump SQL pour --quick
        # self._dump_database()
