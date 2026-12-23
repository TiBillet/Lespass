from os.path import exists
from time import sleep

import requests
import stripe
from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils.text import slugify
from django_tenants.utils import tenant_context

from AuthBillet.models import TibilletUser
from AuthBillet.utils import get_or_create_user
from BaseBillet.models import Configuration
from Customers.models import Client, Domain
import os

from fedow_connect.fedow_api import FedowAPI
from fedow_connect.models import FedowConfig
from root_billet.models import RootConfiguration

import logging

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    def add_arguments(self, parser):

        # Named (optional) arguments
        parser.add_argument(
            '--tdd',
            action='store_true',
            help='Demo data for Test drived dev',
        )

    def handle(self, *args, **options):

        # noinspection PyTestUnpassedFixture
        if Domain.objects.count() > 0:
            logger.warning("Public domain already installed")
            return "Public domain already installed -> continue"

        first_sub = os.environ['SUB']
        admin_email = os.environ['ADMIN_EMAIL']

        stripe_api_key = os.environ.get('STRIPE_KEY')
        stripe_test_api_key = os.environ.get('STRIPE_KEY_TEST')
        # Au moins une des deux clés.
        if not any([stripe_api_key, stripe_test_api_key]) and not settings.DEBUG:
            raise Exception("Need Stripe Api Key in .env file")


        fedow_domain = os.getenv("FEDOW_DOMAIN")
        if not fedow_domain:
            raise Exception("Bad FEDOW_DOMAIN in .env file")

        fedow_state = None
        ping_count = 0
        while not fedow_state:
            hello_fedow = requests.get(f'https://{fedow_domain}/helloworld/',
                                       verify=bool(not settings.DEBUG))
            # Returns True if :attr:`status_code` is less than 400, False if not
            if hello_fedow.ok:
                fedow_state = hello_fedow.status_code
                self.stdout.write(
                    self.style.SUCCESS(f'ping fedow at {fedow_domain} OK'),
                    ending='\n')
            else :
                ping_count += 1
                self.stdout.write(
                    self.style.ERROR(f'ping fedow at https://{fedow_domain}/helloworld/ without succes. sleep(1) : count {ping_count}'),
                    ending='\n')
                sleep(1)


        # crash if bad api stripe key
        stripe_mode_test = True
        try:
            if os.environ.get('STRIPE_TEST') != '1': # Si PROD
                stripe_mode_test = False
                stripe.api_key = stripe_api_key
                # Test de la cléf
                stripe.Product.list()
            else: # Si TEST
                stripe.api_key = stripe_test_api_key
                stripe.Product.list()
        except Exception as e:
            logger.error("No stripe Test nor Prod api Key !")

        tenant_public, created = Client.objects.get_or_create(
            schema_name='public',
            name=os.environ.get('PUBLIC'),
            on_trial=False,
            categorie=Client.ROOT,
        )
        tenant_public.save()

        if not created:
            raise Exception("Public already installed")

        domain_public, created = Domain.objects.get_or_create(
            domain=f'{os.getenv("DOMAIN")}',
            tenant=tenant_public,
            is_primary=True
        )
        domain_public.save()

        ### Tenant générique : créer son espace !

        # Domaine alias `www.` : NON primary (l'apex `{DOMAIN}` est le seul
        # primary). Sans cette difference, `tenant_public.get_primary_domain()`
        # peut retourner l'un ou l'autre selon l'ordre d'insertion DB, et tout
        # le code qui s'appuie sur cette methode (onboard, admin, mails) part
        # alors sur `www.` au lieu de l'apex. Cf. discussion 2026-05-16.
        # / `www.` alias: NOT primary (apex is the sole primary). Without this,
        # `get_primary_domain()` may return either depending on DB insert
        # order, and downstream code (onboard, admin, mails) ends up on `www.`
        # instead of the apex.
        domain_public, created = Domain.objects.get_or_create(
            domain=f'www.{os.getenv("DOMAIN")}',
            tenant=tenant_public,
            is_primary=False
        )
        domain_public.save()

        # Adresse du guichet de connexion commun a tous les lieux (SSO). Le schema
        # public la garde quand la landing prend le domaine racine.
        # / Shared login desk address (SSO). The public schema keeps it once the
        # landing takes over the root domain.
        domaine_du_guichet, created = Domain.objects.get_or_create(
            domain=f'auth.{os.getenv("DOMAIN")}',
            tenant=tenant_public,
            is_primary=False
        )
        domaine_du_guichet.save()

        ## Tenant META : tous les évènements de l'instance

        meta = os.getenv("META", 'agenda')
        tenant_meta, created = Client.objects.get_or_create(
            schema_name='meta',
            name=slugify(meta),
            on_trial=False,
            categorie=Client.META,
        )
        tenant_meta.save()

        domain_public, created = Domain.objects.get_or_create(
            domain=f'{slugify(meta)}.{os.getenv("DOMAIN")}',
            tenant=tenant_meta,
            is_primary=True
        )
        domain_public.save()

        ## m pour les scans de cartes,
        domain_public, created = Domain.objects.get_or_create(
            domain=f'm.{os.getenv("DOMAIN")}',
            tenant=tenant_meta,
            is_primary=False
        )
        domain_public.save()

        ### Installation du premier tenant :

        tenant_first_sub, created = Client.objects.get_or_create(
            schema_name=slugify(first_sub),
            name=slugify(first_sub),
            on_trial=False,
            categorie=Client.SALLE_SPECTACLE,
        )
        tenant_first_sub.save()

        tenant_first_sub_domain = Domain.objects.create(
            domain=f'{slugify(first_sub)}.{os.getenv("DOMAIN")}',
            tenant=tenant_first_sub,
            is_primary=True
        )
        tenant_first_sub_domain.save()


        with tenant_context(tenant_public):
            rootConfig = RootConfiguration.get_solo()
            rootConfig.stripe_test_api_key = stripe_test_api_key
            rootConfig.stripe_mode_test = stripe_mode_test
            rootConfig.save()
            if stripe_api_key:
                rootConfig.set_stripe_api(stripe_api_key)

            logger.info("Fedow handshake")
            rootConfig.root_fedow_handshake(fedow_domain)


        with tenant_context(tenant_first_sub):
            ## Création du premier admin:
            from django.contrib.auth.models import Group
            staff_group, created = Group.objects.get_or_create(name="staff")

            user: TibilletUser = get_or_create_user(admin_email)
            user.client_admin.add(tenant_first_sub)
            user.is_staff=True
            user.is_superuser=True
            user.groups.add(staff_group)
            user.save()

            config = Configuration.get_solo()
            config.organisation = first_sub.capitalize()
            config.stripe_test_api_key = stripe_test_api_key
            config.stripe_mode_test = stripe_mode_test
            config.save()
            fedowAPI = FedowAPI()
            if not FedowConfig.get_solo().can_fedow():
                raise Exception('Erreur on install : can_fedow = False')
            fedowAPI.asset.get_accepted_assets() # on récupère l'asset FED
