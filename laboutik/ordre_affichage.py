"""
Ordre d'affichage des tuiles et des catégories de la caisse.
/ Display order of POS tiles and categories.

LOCALISATION : laboutik/ordre_affichage.py

L'ordre est GLOBAL au lieu : `Product.poids` range les tuiles, et
`CategorieProduct.poid_liste` range les catégories du menu. Toutes les caisses
du lieu suivent le même ordre.

PRINCIPE : on redistribue les places déjà occupées.
La caisse envoie une liste d'éléments, dans le nouvel ordre voulu.
On lit les places (poids) que ces éléments occupent déjà, on les trie,
puis on donne la plus petite place au premier élément, la suivante au deuxième...
Les éléments qui ne sont pas dans la liste ne bougent pas.

Conséquence voulue :
- vue « Tous » : la liste contient toutes les tuiles, l'ordre est libre ;
- vue d'une catégorie : seules ses tuiles échangent leurs places. Leur rang
  par rapport aux autres catégories, dans « Tous », ne change pas.

DOUBLONS : deux éléments peuvent avoir le même poids (valeur par défaut 0,
suppressions...). Échanger deux places égales ne change rien. Si le lieu a un
doublon, on renumérote donc d'abord TOUS ses éléments de 1 à N, sans changer
leur ordre (les ex-aequo sont départagés par nom, puis par uuid).

FLUX :
mode_edition.js (fin d'un glissé) -> POST /laboutik/mode-edition/ordre-des-.../
-> ModeEditionViewSet (laboutik/views.py) -> CES FONCTIONS.

/ Order is venue-wide. The given items swap the places (weights) they already
hold; other items keep theirs. Duplicated weights are first renumbered 1..N.
"""

from django.db import transaction
from django.db.models import Count

from BaseBillet.models import CategorieProduct, Product


def _le_champ_a_des_doublons(modele, nom_du_champ):
    """
    Vrai si au moins deux lignes du modèle ont la même valeur pour ce champ.
    / True if at least two rows share the same value for this field.
    """
    valeurs_en_double = (
        modele.objects.values(nom_du_champ)
        .annotate(nombre_de_lignes=Count("pk"))
        .filter(nombre_de_lignes__gt=1)
    )
    return valeurs_en_double.exists()


def _renumeroter_tout_le_lieu(modele, nom_du_champ):
    """
    Renumérote toutes les lignes du modèle de 1 à N, sans changer leur ordre.
    Les ex-aequo sont départagés par nom, puis par uuid.
    / Renumbers every row 1..N, keeping the order (ties broken by name, then uuid).
    """
    toutes_les_lignes_dans_l_ordre = list(
        modele.objects.order_by(nom_du_champ, "name", "uuid")
    )
    numero = 1
    for ligne in toutes_les_lignes_dans_l_ordre:
        setattr(ligne, nom_du_champ, numero)
        numero = numero + 1
    modele.objects.bulk_update(toutes_les_lignes_dans_l_ordre, [nom_du_champ])


def _redistribuer_les_places(modele, nom_du_champ, uuids_dans_le_nouvel_ordre):
    """
    Donne aux éléments, dans l'ordre reçu, les places qu'ils occupaient déjà.
    / Gives the items, in the received order, the places they already held.

    :param modele: Product ou CategorieProduct
    :param nom_du_champ: "poids" ou "poid_liste"
    :param uuids_dans_le_nouvel_ordre: liste d'uuid, déjà validée (tous existent,
        aucun doublon) par le serializer de la vue.
    """
    with transaction.atomic():
        if _le_champ_a_des_doublons(modele, nom_du_champ):
            _renumeroter_tout_le_lieu(modele, nom_du_champ)

        elements_par_uuid = {}
        for element in modele.objects.filter(uuid__in=uuids_dans_le_nouvel_ordre):
            elements_par_uuid[element.uuid] = element

        # Les places occupées, de la plus petite à la plus grande.
        # / Held places, smallest first.
        places_occupees = []
        for element in elements_par_uuid.values():
            places_occupees.append(getattr(element, nom_du_champ))
        places_occupees.sort()

        elements_a_enregistrer = []
        for rang, uuid_de_l_element in enumerate(uuids_dans_le_nouvel_ordre):
            element = elements_par_uuid[uuid_de_l_element]
            setattr(element, nom_du_champ, places_occupees[rang])
            elements_a_enregistrer.append(element)

        # bulk_update n'émet aucun signal : aucun signal ne dépend de l'ordre.
        # / bulk_update emits no signal; no signal depends on the order.
        modele.objects.bulk_update(elements_a_enregistrer, [nom_du_champ])


def redistribuer_les_places_des_produits(uuids_des_produits_dans_le_nouvel_ordre):
    """
    Range les tuiles : redistribue les `Product.poids` des produits reçus.
    / Orders tiles: redistributes the given products' `Product.poids`.
    """
    _redistribuer_les_places(
        Product, "poids", uuids_des_produits_dans_le_nouvel_ordre
    )


def redistribuer_les_places_des_categories(uuids_des_categories_dans_le_nouvel_ordre):
    """
    Range le menu : redistribue les `CategorieProduct.poid_liste` reçus.
    / Orders the menu: redistributes the given categories' `poid_liste`.
    """
    _redistribuer_les_places(
        CategorieProduct, "poid_liste", uuids_des_categories_dans_le_nouvel_ordre
    )
