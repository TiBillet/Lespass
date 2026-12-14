"""
Prépare des tireuses pour les Pi simulés, dans la base de DEV seulement.
/ Prepares taps for the simulated Pis, in the DEV database only.

LOCALISATION : benchmark/pi_simule/preparer.py

LANCER (depuis la racine du dépôt) :
    docker exec -i -e NOMBRE_DE_PIS=10 lespass_django poetry run python manage.py shell \\
        < benchmark/pi_simule/preparer.py > /tmp/pis_simules.json

Pour chaque Pi simulé : une tireuse « Pi simulé N » (réservoir illimité, fût à prix au
litre), une NOUVELLE clé API (l'ancienne est remplacée), et des cartes neuves avec du
solde en monnaie locale. Ne supprime rien. Rejouable : les tireuses sont réutilisées.
La dernière ligne de la sortie est le JSON lu par pi_simule.py.
/ One tap per simulated Pi, a fresh API key, fresh cards with balance. Deletes nothing.

GARDE-FOU : refuse de tourner si DEBUG est faux (jamais en production).
/ Refuses to run unless DEBUG is true.
"""

import json
import os
import sys
import uuid
from decimal import Decimal

from django.conf import settings
from django_tenants.utils import tenant_context

if not settings.DEBUG:
    print("Refusé : DEBUG est faux. Ce script ne tourne qu'en dev.")
    sys.exit(1)

sys.path.insert(0, "tests/pytest")
from fabriques_controlvanne import cle_api_de_la_tireuse  # noqa: E402

from Customers.models import Client  # noqa: E402

NOMBRE_DE_PIS = int(os.environ.get("NOMBRE_DE_PIS", "3"))
CARTES_PAR_PI = int(os.environ.get("CARTES_PAR_PI", "5"))
SOLDE_PAR_CARTE_CENTIMES = 100000  # 1 000 € : la carte ne s'épuise pas pendant l'essai
SCHEMA = os.environ.get("SCHEMA_DU_LIEU", "lespass")
NOM_DU_FUT = "Fut Pi simule"
PRIX_AU_LITRE = Decimal("5.00")

lieu = Client.objects.get(schema_name=SCHEMA)
pis_simules = []

with tenant_context(lieu):
    from AuthBillet.models import Wallet
    from BaseBillet.models import Price, Product
    from controlvanne.models import TireuseBec
    from fedow_core.models import Asset, Token
    from fedow_core.services import AssetService
    from QrcodeCashless.models import CarteCashless

    # Monnaie locale : la même que celle choisie par la facturation de la tireuse
    # / Local currency: the same one the tap billing picks
    monnaie_locale = (
        AssetService.obtenir_assets_accessibles(lieu).filter(category=Asset.TLF).first()
    )
    if monnaie_locale is None:
        print("Aucune monnaie locale (TLF) dans ce lieu : lancer d'abord les tests controlvanne.")
        sys.exit(1)

    fut, _cree = Product.objects.get_or_create(
        name=NOM_DU_FUT, categorie_article=Product.FUT, defaults={"publish": True}
    )
    if not fut.prices.filter(poids_mesure=True).exists():
        Price.objects.create(
            product=fut, name="Litre", prix=PRIX_AU_LITRE, poids_mesure=True, publish=True
        )

    for numero in range(1, NOMBRE_DE_PIS + 1):
        tireuse, _cree = TireuseBec.objects.get_or_create(
            nom_tireuse=f"Pi simule {numero}",
            defaults={"fut_actif": fut, "etat": "EN_SERVICE", "reservoir_illimite": True},
        )
        cartes = []
        for _ in range(CARTES_PAR_PI):
            tag = uuid.uuid4().hex[:8].upper()
            portefeuille = Wallet.objects.create(origin=lieu, name=f"Wallet Pi simule {tag}")
            CarteCashless.objects.create(
                tag_id=tag, number=uuid.uuid4().hex[:8].upper(), wallet_ephemere=portefeuille
            )
            Token.objects.create(
                wallet=portefeuille, asset=monnaie_locale, value=SOLDE_PAR_CARTE_CENTIMES
            )
            cartes.append(tag)
        pis_simules.append(
            {"nom": tireuse.nom_tireuse, "uuid": str(tireuse.uuid), "cartes": cartes}
        )

# Les clés hors du tenant_context : la fabrique pose elle-même son contexte
# / Keys outside the tenant_context: the factory sets its own context
for pi_simule in pis_simules:
    with tenant_context(lieu):
        tireuse = TireuseBec.objects.get(uuid=pi_simule["uuid"])
    pi_simule["cle_api"] = cle_api_de_la_tireuse(lieu, tireuse)

print(json.dumps({"domaine": lieu.get_primary_domain().domain, "pis": pis_simules}))
