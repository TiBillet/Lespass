"""
La session d'ouverture de la caisse : qui a ouvert la caisse sur ce terminal.
/ The register opening session: who opened the register on this terminal.

LOCALISATION : laboutik/session_caisse.py

Le navigateur ne dit JAMAIS au serveur qui encaisse. Le serveur range le
responsable de caisse choisi dans la session Django au moment de l'ouverture
(`laboutik_responsable_uuid`), puis le relit à chaque requête.

FLUX :
1. Écran d'ouverture (GET /laboutik/caisse/) : `fermer_la_session_de_caisse`.
2. Badge (POST carte_primaire) ou choix dans la liste (POST ouvrir_par_responsable) :
   `ouvrir_la_session_de_caisse`.
3. Toutes les autres requêtes de la caisse : `responsable_de_la_session`, et la
   permission `HasResponsableCaisseEnSession` (laboutik/permissions.py).

Le responsable est RELU EN BASE à chaque requête : un droit retiré dans l'admin,
ou un responsable supprimé, s'applique tout de suite.
/ The manager is re-read from the database on every request.

Spec : TECH_DOC/SESSIONS/RESPONSABLE_CAISSE/CHANTIER-01-ouverture-sans-carte.md (§5)
"""

from laboutik.models import ResponsableCaisse

CLE_SESSION_RESPONSABLE = "laboutik_responsable_uuid"


def ouvrir_la_session_de_caisse(request, responsable):
    """
    Range le responsable dans la session du terminal.
    / Stores the manager in the terminal session.

    :param responsable: ResponsableCaisse
    """
    request.session[CLE_SESSION_RESPONSABLE] = str(responsable.uuid)


def fermer_la_session_de_caisse(request):
    """
    Oublie le responsable.
    / Forgets the manager.
    """
    request.session.pop(CLE_SESSION_RESPONSABLE, None)


def responsable_de_la_session(request):
    """
    Le responsable qui a ouvert la caisse sur ce terminal, relu en base, ou None.
    / The manager who opened the register on this terminal, re-read, or None.
    """
    uuid_du_responsable = request.session.get(CLE_SESSION_RESPONSABLE)
    if not uuid_du_responsable:
        return None
    return (
        ResponsableCaisse.objects.select_related("user")
        .filter(uuid=uuid_du_responsable)
        .first()
    )
