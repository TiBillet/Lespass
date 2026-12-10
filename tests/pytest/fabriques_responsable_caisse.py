"""
Fabriques de test : responsable de caisse, sa carte primaire, et l'ouverture de la caisse.
/ Test factories: register manager, primary card, and register opening.

LOCALISATION : tests/pytest/fabriques_responsable_caisse.py

La caisse ne lit JAMAIS le responsable dans la requête : il est dans la session Django,
posée à l'ouverture (laboutik/session_caisse.py). Un test qui encaisse doit donc :
1. créer un responsable (`creer_un_responsable_de_caisse`) ;
2. ouvrir la caisse dans la session de son client (`ouvrir_la_caisse_en_session`).
Sans responsable dans la session, seul un admin du lieu passe (sans mode gérant ni
recharge). Un terminal (TermUser) est renvoyé vers l'écran d'ouverture.
/ The register reads the manager from the session, never from the request.

À appeler DANS le contexte du lieu (tenant_context) : ResponsableCaisse est une table
de lieu. CarteCashless et TibilletUser sont dans le schéma public.

Spec : TECH_DOC/SESSIONS/RESPONSABLE_CAISSE/CHANTIER-01-ouverture-sans-carte.md
"""

import uuid

from AuthBillet.models import TibilletUser
from laboutik.models import ResponsableCaisse
from laboutik.session_caisse import CLE_SESSION_RESPONSABLE
from QrcodeCashless.models import CarteCashless


def creer_un_responsable_de_caisse(
    points_de_vente=(),
    edit_mode=False,
    mode_recharge=False,
    avec_carte=True,
):
    """
    Un compte neuf, responsable de caisse, avec (ou sans) sa carte primaire.
    / A fresh account, register manager, with (or without) its primary card.

    `tag_id` et `number` font 8 caractères au plus (tests/PIEGES.md 9.31).

    :param points_de_vente: points de vente que le responsable peut ouvrir
    :param edit_mode: mode gérant (Offrir, clôture)
    :param mode_recharge: droit de recharger
    :param avec_carte: True → une CarteCashless liée au compte (sa carte primaire)
    :return: ResponsableCaisse (sa carte : `responsable.carte_primaire()`)
    """
    identifiant = uuid.uuid4().hex[:8].upper()
    email_du_responsable = f"responsable-{identifiant.lower()}@test.local"
    compte_du_responsable = TibilletUser.objects.create(
        email=email_du_responsable,
        username=email_du_responsable,
        espece=TibilletUser.TYPE_HUM,
        first_name="Responsable",
        last_name=identifiant,
    )

    if avec_carte:
        CarteCashless.objects.create(
            tag_id=identifiant,
            number=identifiant,
            uuid=uuid.uuid4(),
            user=compte_du_responsable,
        )

    responsable = ResponsableCaisse.objects.create(
        user=compte_du_responsable,
        edit_mode=edit_mode,
        mode_recharge=mode_recharge,
    )
    for point_de_vente in points_de_vente:
        responsable.points_de_vente.add(point_de_vente)
    return responsable


def ouvrir_la_caisse_en_session(client, responsable):
    """
    Pose le responsable dans la session du client de test, comme le fait l'ouverture
    de la caisse (badge ou liste). Le client doit déjà être connecté (force_login).
    / Puts the manager in the test client's session, like the register opening does.

    :param client: django.test.Client ou rest_framework.test.APIClient connecté
    :param responsable: ResponsableCaisse
    """
    session_du_client = client.session
    session_du_client[CLE_SESSION_RESPONSABLE] = str(responsable.uuid)
    session_du_client.save()
