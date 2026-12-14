"""
Creer une tireuse dont le nom est deja pris par un point de vente ou un terminal.
/ Creating a tap whose name is already used by a POS or a terminal.

LOCALISATION : tests/pytest/test_controlvanne_tireuse_recreee.py

A la creation d'une tireuse, le signal tireusebec_post_save (controlvanne/signals.py)
fabrique un point de vente et un terminal qui portent le nom de la tireuse. Ces deux
noms sont uniques en base. A la suppression de la tireuse, ils restent en base
(on_delete=SET_NULL) et gardent le nom.

Le formulaire de l'admin (TireuseBecForm, controlvanne/admin.py) doit donc refuser un
nom deja pris, avec un message lisible, au lieu de laisser la base planter.

Les tests tournent sur la base de dev, sans rollback : chaque test nettoie ce qu'il cree.
"""

import uuid

from django_tenants.utils import tenant_context


def _supprimer_tout_ce_qui_porte_ce_nom(nom):
    """
    Supprime la tireuse, le point de vente, le terminal et les codes PIN de ce nom.
    / Deletes the tap, POS, terminal and PINs with this name.
    """
    from controlvanne.models import TireuseBec
    from discovery.models import PairingDevice
    from laboutik.models import PointDeVente, Terminal

    TireuseBec.objects.filter(nom_tireuse=nom).delete()
    identifiants_des_terminaux = list(
        Terminal.objects.filter(name=nom).values_list("id", flat=True)
    )
    PairingDevice.objects.filter(cible_uuid__in=identifiants_des_terminaux).delete()
    Terminal.objects.filter(name=nom).delete()
    PointDeVente.objects.filter(name=nom).delete()


def test_formulaire_admin_refuse_le_nom_d_une_tireuse_supprimee(tenant):
    """
    Une tireuse supprimee laisse son point de vente et son terminal en base, avec son
    nom. Le formulaire de l'admin doit refuser ce nom pour une nouvelle tireuse.
    / A deleted tap leaves its POS and terminal behind: the admin form must reject the name.
    """
    from controlvanne.admin import TireuseBecForm
    from controlvanne.models import TireuseBec

    nom_de_la_tireuse = f"Tireuse supprimee {uuid.uuid4().hex[:8]}"

    with tenant_context(tenant):
        try:
            TireuseBec.objects.create(nom_tireuse=nom_de_la_tireuse).delete()

            formulaire = TireuseBecForm(data={"nom_tireuse": nom_de_la_tireuse})
            formulaire.is_valid()

            assert "nom_tireuse" in formulaire.errors
        finally:
            _supprimer_tout_ce_qui_porte_ce_nom(nom_de_la_tireuse)


def test_formulaire_admin_refuse_le_nom_d_un_point_de_vente_existant(tenant):
    """
    Un point de vente DIRECT porte deja le nom voulu : le formulaire doit le refuser.
    / A DIRECT POS already has the name: the admin form must reject it.
    """
    from controlvanne.admin import TireuseBecForm
    from laboutik.models import PointDeVente

    nom_deja_pris = f"Bar {uuid.uuid4().hex[:8]}"

    with tenant_context(tenant):
        try:
            PointDeVente.objects.create(
                name=nom_deja_pris,
                comportement=PointDeVente.DIRECT,
            )

            formulaire = TireuseBecForm(data={"nom_tireuse": nom_deja_pris})
            formulaire.is_valid()

            assert "nom_tireuse" in formulaire.errors
        finally:
            _supprimer_tout_ce_qui_porte_ce_nom(nom_deja_pris)


def test_formulaire_admin_refuse_le_nom_d_un_terminal_existant(tenant):
    """
    Un terminal (une caisse, par exemple) porte deja le nom voulu : le formulaire doit
    le refuser.
    / A terminal already has the name: the admin form must reject it.
    """
    from controlvanne.admin import TireuseBecForm
    from laboutik.models import Terminal

    nom_deja_pris = f"Caisse {uuid.uuid4().hex[:8]}"

    with tenant_context(tenant):
        try:
            Terminal.objects.create(name=nom_deja_pris)

            formulaire = TireuseBecForm(data={"nom_tireuse": nom_deja_pris})
            formulaire.is_valid()

            assert "nom_tireuse" in formulaire.errors
        finally:
            _supprimer_tout_ce_qui_porte_ce_nom(nom_deja_pris)


def test_formulaire_admin_accepte_un_nom_libre(tenant):
    """
    Aucun point de vente ni terminal ne porte ce nom : le formulaire l'accepte.
    / No POS nor terminal has this name: the admin form accepts it.
    """
    from controlvanne.admin import TireuseBecForm

    nom_libre = f"Tireuse neuve {uuid.uuid4().hex[:8]}"

    with tenant_context(tenant):
        formulaire = TireuseBecForm(data={"nom_tireuse": nom_libre})
        formulaire.is_valid()

        assert "nom_tireuse" not in formulaire.errors
