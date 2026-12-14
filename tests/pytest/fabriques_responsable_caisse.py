"""
Fabriques de test : responsable de caisse, sa carte primaire, et l'ouverture de la caisse.
/ Test factories: register manager, primary card, and register opening.

LOCALISATION : tests/pytest/fabriques_responsable_caisse.py

La caisse ne lit JAMAIS le responsable dans la requête : il est dans la session Django,
posée à l'ouverture (laboutik/session_caisse.py). Un test qui encaisse doit donc :
1. créer un responsable (`creer_un_responsable_de_caisse`) ;
2. ouvrir la caisse dans la session de son client (`ouvrir_la_caisse_en_session`).
Pour un test qui encaisse avec un compte déjà connecté (un admin, par exemple) :
`ouvrir_la_caisse_pour_ce_compte` fait les deux d'un coup.
Sans responsable dans la session, tout le monde est refusé, admin du lieu compris :
renvoi vers l'écran d'ouverture.
/ The register reads the manager from the session, never from the request.

À appeler DANS le contexte du lieu (tenant_context) : ResponsableCaisse est une table
de lieu. CarteCashless et TibilletUser sont dans le schéma public.

Spec : TECH_DOC/SESSIONS/RESPONSABLE_CAISSE/CHANTIER-01-ouverture-sans-carte.md
et CHANTIER-02-recharge-par-carte-et-fin-du-passe-droit-admin.md (§4.2)
"""

import uuid

from AuthBillet.models import TibilletUser
from laboutik.models import PointDeVente, ResponsableCaisse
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


def ouvrir_la_caisse_pour_ce_compte(client, compte=None, mode_recharge=False):
    """
    Fait du compte un responsable de caisse et ouvre la caisse dans la session du
    client. Pour un test qui encaisse avec un compte déjà connecté (souvent l'admin).
    / Makes the account a register manager and opens the register in the client session.

    - `get_or_create` : `ResponsableCaisse.user` est un OneToOne, le compte peut déjà
      être responsable (un `create` planterait au deuxième appel).
    - Mode gérant à oui : il peut clôturer et offrir.
    - Mode recharge à non par défaut.
    - TOUS les points de vente qui existent À CET INSTANT : à appeler APRÈS la création
      des points de vente du test. Un point de vente créé ensuite n'est pas dans sa
      liste (refus 403).
    / get_or_create (OneToOne); manager mode on; top-up off by default; ALL points of
      sale existing NOW: call it after the test creates its points of sale.

    :param client: django.test.Client ou rest_framework.test.APIClient, déjà connecté
    :param compte: TibilletUser, le compte connecté sur ce client. Sans compte (None),
        il est relu depuis la session du client (utile quand un helper de test rend
        seulement le client connecté).
    :param mode_recharge: droit de recharger (bool)
    :return: ResponsableCaisse
    """
    if compte is None:
        compte = TibilletUser.objects.get(pk=client.session["_auth_user_id"])

    responsable, _responsable_cree = ResponsableCaisse.objects.get_or_create(
        user=compte,
        defaults={"edit_mode": True, "mode_recharge": mode_recharge},
    )
    responsable.points_de_vente.set(PointDeVente.objects.all())
    ouvrir_la_caisse_en_session(client, responsable)
    return responsable
