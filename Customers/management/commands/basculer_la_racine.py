"""
Donne le domaine racine (tibillet.coop) à la landing, ou le rend au schéma public.
/ Gives the root domain to the landing, or gives it back to the public schema.

LOCALISATION : Customers/management/commands/basculer_la_racine.py

SPEC : TECH_DOC/SESSIONS/LANDING_PUBLIQUE/SPEC.md

La landing est un lieu ordinaire. Avant la bascule, elle vit sur une adresse provisoire
(`nouveau.<DOMAIN>`) et `public` sert le domaine racine. Après, la landing sert le domaine
racine, et `public` ne sert plus que le guichet de connexion (`auth.<DOMAIN>`).
/ Before: the landing lives on a temporary address. After: it serves the root domain, and
`public` only serves the login desk.

LANCEMENT, dans l'ordre :
    manage.py basculer_la_racine preparer --landing <schema>
    manage.py basculer_la_racine basculer --landing <schema> --guichet auth.<DOMAIN>
    manage.py basculer_la_racine revenir  --landing <schema> --provisoire nouveau.<DOMAIN>

PASSAGE À BLANC PAR DÉFAUT : sans `--appliquer`, la commande fait tout dans une
transaction, montre le résultat, puis annule la transaction.
/ DRY RUN BY DEFAULT: without `--appliquer`, the transaction is rolled back.

AVANT DE BASCULER, EN PRODUCTION :
- `https://auth.<DOMAIN>/` répond déjà avec un bon certificat ;
- l'accueil, les fiches et les pages légales de la landing sont publiés ;
- heure creuse : une page de connexion ouverte pendant la bascule est à recharger.
/ Before: working certificate on `auth.`, landing pages published, quiet hours.
"""

import logging

from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django_tenants.utils import get_public_schema_name, tenant_context

from Customers.models import Client, Domain

logger = logging.getLogger(__name__)

# Le début des domaines du guichet. `public` les garde tous. seo/views_common.py s'appuie sur
# le même début pour fermer le robots.txt du guichet.
# / Login desk domains start with this. `public` keeps them all.
DEBUT_DES_DOMAINES_DU_GUICHET = "auth."

# Les catégories qui ne sont pas des lieux : elles ne peuvent pas devenir la landing.
# / Categories that are not venues: they cannot become the landing.
CATEGORIES_QUI_NE_SONT_PAS_DES_LIEUX = [
    Client.ROOT,
    Client.META,
    Client.WAITING_CONFIG,
]


class Command(BaseCommand):
    help = (
        "Donne le domaine racine à la landing (preparer, basculer), ou le rend à public "
        "(revenir). Passage à blanc par défaut : ajouter --appliquer pour écrire."
    )

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["preparer", "basculer", "revenir"])
        parser.add_argument(
            "--landing", required=True, help="Le schéma du lieu qui est la landing."
        )
        parser.add_argument(
            "--guichet",
            help="Pour basculer : le domaine du guichet, par exemple auth.tibillet.coop.",
        )
        parser.add_argument(
            "--provisoire",
            help="Pour revenir : l'adresse que la landing avait avant la bascule.",
        )
        parser.add_argument(
            "--appliquer",
            action="store_true",
            help="Écrit vraiment. Sans cette option, rien n'est changé.",
        )

    def handle(self, *args, **options):
        action = options["action"]
        appliquer = options["appliquer"]

        try:
            landing = Client.objects.get(schema_name=options["landing"])
        except Client.DoesNotExist:
            raise CommandError(f"Aucun lieu avec le schéma « {options['landing']} ».")
        tenant_public = Client.objects.get(schema_name=get_public_schema_name())

        self.stdout.write("AVANT")
        self.afficher_l_etat(tenant_public, landing)

        with transaction.atomic():
            if action == "preparer":
                self.preparer(landing)
            elif action == "basculer":
                self.basculer(tenant_public, landing, options["guichet"])
            else:
                self.revenir(tenant_public, landing, options["provisoire"])

            self.stdout.write("\nAPRÈS")
            self.afficher_l_etat(tenant_public, landing)

            if not appliquer:
                transaction.set_rollback(True)

        if not appliquer:
            self.stdout.write(
                self.style.WARNING(
                    "\nPASSAGE À BLANC : rien n'est changé. Ajouter --appliquer pour écrire."
                )
            )
            return

        if action != "preparer":
            self.oublier_les_anciens_domaines(tenant_public, landing)

        logger.info("basculer_la_racine %s : landing=%s", action, landing.schema_name)
        self.stdout.write(self.style.SUCCESS("\nFAIT."))

    # --- Les trois actions / The three actions ---

    def preparer(self, landing):
        """
        Pose la catégorie LANDING sur le lieu. Aucun domaine ne bouge.
        / Sets the LANDING category on the venue. No domain moves.
        """
        if landing.categorie in CATEGORIES_QUI_NE_SONT_PAS_DES_LIEUX:
            raise CommandError(f"« {landing.schema_name} » n'est pas un lieu.")

        landing_existante = Client.objects.filter(categorie=Client.LANDING).first()
        if landing_existante is not None:
            raise CommandError(
                f"Il y a déjà une landing : « {landing_existante.schema_name} »."
            )

        landing.categorie = Client.LANDING
        landing.save(update_fields=["categorie"])

    def basculer(self, tenant_public, landing, nom_du_guichet):
        """
        Donne à la landing les domaines de `public`, sauf ceux du guichet.
        / Gives the landing all of `public`'s domains except the login desk ones.
        """
        self.verifier_que_la_landing_est_preparee(landing)

        # 1. Le guichet : un domaine `auth.` que `public` possède déjà.
        # / The login desk: an `auth.` domain `public` already owns.
        if not nom_du_guichet:
            raise CommandError("--guichet est obligatoire pour basculer.")
        if not nom_du_guichet.startswith(DEBUT_DES_DOMAINES_DU_GUICHET):
            raise CommandError(
                f"Le guichet doit commencer par « {DEBUT_DES_DOMAINES_DU_GUICHET} »."
            )
        domaine_du_guichet = tenant_public.domains.filter(domain=nom_du_guichet).first()
        if domaine_du_guichet is None:
            raise CommandError(
                f"public ne possède pas le domaine « {nom_du_guichet} »."
            )

        # 2. Les domaines à donner. / The domains to give.
        domaines_a_donner = list(
            tenant_public.domains.exclude(
                domain__startswith=DEBUT_DES_DOMAINES_DU_GUICHET
            )
        )
        nom_du_domaine_principal = tenant_public.get_primary_domain().domain
        noms_a_donner = [domaine.domain for domaine in domaines_a_donner]
        if nom_du_domaine_principal not in noms_a_donner:
            raise CommandError(
                "Le domaine principal de public est déjà un guichet : "
                "la bascule est déjà faite."
            )

        # 3. La landing doit avoir un accueil à montrer sur le domaine racine.
        # / The landing needs a home page to show on the root domain.
        with tenant_context(landing):
            from pages.models import Page

            accueil_publie = Page.objects.filter(est_accueil=True, publie=True).exists()
            if not accueil_publie:
                raise CommandError(
                    f"« {landing.schema_name} » n'a pas de page d'accueil publiée."
                )
            # Les pages préparées sur l'adresse provisoire sont masquées des moteurs.
            # / Pages prepared on the temporary address are hidden from search engines.
            Page.objects.update(noindex=False)

        self.donner_les_domaines(domaines_a_donner, landing, nom_du_domaine_principal)
        self.rendre_principal(domaine_du_guichet)

    def revenir(self, tenant_public, landing, nom_provisoire):
        """
        L'inverse de `basculer` : tout revient à `public`, sauf l'adresse provisoire.
        / The reverse of `basculer`: everything returns except the temporary address.
        """
        self.verifier_que_la_landing_est_preparee(landing)

        if not nom_provisoire:
            raise CommandError("--provisoire est obligatoire pour revenir.")
        domaine_provisoire = landing.domains.filter(domain=nom_provisoire).first()
        if domaine_provisoire is None:
            raise CommandError(
                f"« {landing.schema_name} » ne possède pas « {nom_provisoire} »."
            )

        nom_du_domaine_principal = landing.get_primary_domain().domain
        if nom_du_domaine_principal == nom_provisoire:
            raise CommandError(
                f"« {nom_provisoire} » est le domaine principal de la landing : "
                "la bascule n'est pas faite, ou ce n'est pas l'adresse provisoire."
            )

        # Les pages retournent sur l'adresse provisoire : on les masque des moteurs.
        # / Pages go back to the temporary address: hide them from search engines.
        with tenant_context(landing):
            from pages.models import Page

            Page.objects.update(noindex=True)

        domaines_a_rendre = list(landing.domains.exclude(domain=nom_provisoire))
        self.donner_les_domaines(
            domaines_a_rendre, tenant_public, nom_du_domaine_principal
        )
        self.rendre_principal(domaine_provisoire)

    # --- Les étapes communes / Shared steps ---

    def verifier_que_la_landing_est_preparee(self, landing):
        if landing.categorie != Client.LANDING:
            raise CommandError(
                f"« {landing.schema_name} » n'est pas la landing. "
                "Lancer d'abord l'action « preparer »."
            )

    def donner_les_domaines(self, domaines, nouveau_tenant, nom_du_domaine_principal):
        """
        Change le propriétaire des domaines, et garde le même domaine principal.
        / Changes the owner of the domains and keeps the same primary domain.

        `Domain.save()` est INDISPENSABLE : lui seul retire l'ancien domaine principal du
        tenant qui reçoit. `.update()` en laisserait deux.
        / `Domain.save()` is REQUIRED: it demotes the receiver's previous primary domain.
        """
        for domaine in domaines:
            domaine.tenant = nouveau_tenant
            domaine.is_primary = domaine.domain == nom_du_domaine_principal
            domaine.save()

    def rendre_principal(self, domaine):
        """
        Fait de ce domaine le domaine principal de son tenant.
        / Makes this domain its tenant's primary one.
        """
        domaine.is_primary = True
        domaine.save()

    def oublier_les_anciens_domaines(self, tenant_public, landing):
        """
        Vide le domaine principal gardé en cache, puis relance le cache SEO.
        / Clears the cached primary domain, then rebuilds the SEO cache.

        APRÈS la transaction : sinon une visite remettrait l'ancien domaine en cache.
        DANS le `tenant_context` de chacun : la clé est préfixée par le schéma courant.
        Sans ce vidage, Customers/middleware.py renvoie le guichet vers l'ancien domaine
        pendant 1 h, et plus personne ne se connecte.
        / AFTER the transaction, and INSIDE each tenant_context (the key is prefixed by the
        schema). Otherwise the login desk redirects to the old domain for 1 h.
        """
        for tenant_concerne in (tenant_public, landing):
            with tenant_context(tenant_concerne):
                cache.delete(f"canonical_primary_domain:{tenant_concerne.schema_name}")

        # Les adresses des lieux du réseau et l'index des sitemaps sont dans ce cache.
        # / Venue addresses and the sitemap index live in this cache.
        from seo.tasks import refresh_seo_cache

        refresh_seo_cache.delay()

        domaine_du_guichet = tenant_public.get_primary_domain().domain
        self.stdout.write(
            "\nÀ vérifier maintenant : cette adresse répond sans redirection.\n"
            f"    curl -sI https://{domaine_du_guichet}/sso/"
        )

    def afficher_l_etat(self, tenant_public, landing):
        """
        Écrit la catégorie, les domaines et les pages masquées, relus en base.
        / Prints category, domains and hidden pages, read from the database.
        """
        for tenant in (tenant_public, landing):
            self.stdout.write(f"  {tenant.schema_name} (catégorie {tenant.categorie})")
            for domaine in Domain.objects.filter(tenant=tenant).order_by("domain"):
                mention = " (principal)" if domaine.is_primary else ""
                self.stdout.write(f"    {domaine.domain}{mention}")

        with tenant_context(landing):
            from pages.models import Page

            pages_masquees = Page.objects.filter(noindex=True).count()
            nombre_de_pages = Page.objects.count()
        self.stdout.write(
            f"  Pages de la landing masquées des moteurs : {pages_masquees} "
            f"sur {nombre_de_pages}"
        )
