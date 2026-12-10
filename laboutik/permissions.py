"""
Permission de la caisse V2 : un responsable doit avoir ouvert la caisse.
/ V2 register permission: a manager must have opened the register.

LOCALISATION : laboutik/permissions.py

Elle s'ajoute APRÈS `HasLaBoutikTerminalAccess` (BaseBillet/permissions.py), qui
vérifie le terminal ou l'admin du lieu. Celle-ci vérifie QUI encaisse.

Elle laisse passer :
- les actions de l'écran d'ouverture (on n'a pas encore de responsable) ;
- le superuser et l'admin du lieu, même sans responsable : l'admin ouvre la
  caisse dans son navigateur pour dépanner ;
- une session qui porte un responsable qui existe encore.
Un terminal sans responsable est donc refusé partout ailleurs : il ne peut ni
choisir un point de vente caché, ni clôturer.
/ Lets through: opening-screen actions, superuser and venue admin, and a session
  holding an existing manager. A terminal without a manager is refused.

Spec : TECH_DOC/SESSIONS/RESPONSABLE_CAISSE/CHANTIER-01-ouverture-sans-carte.md (§7.1)
"""

from rest_framework import permissions

from laboutik.session_caisse import responsable_de_la_session

# Les actions de l'écran d'ouverture : elles servent justement à choisir le responsable.
# / Opening-screen actions: they are used to pick the manager.
ACTIONS_DE_L_ECRAN_D_OUVERTURE = (
    "list",
    "carte_primaire",
    "liste_responsables",
    "ouvrir_par_responsable",
)


def est_admin_du_lieu(user):
    """
    Superuser, ou admin du lieu courant. Jamais `is_staff` (partagé par tous les lieux).
    / Superuser or admin of the current venue. Never is_staff.
    """
    if not user or not user.is_authenticated:
        return False
    return user.is_superuser or user.is_current_tenant_admin()


class HasResponsableCaisseEnSession(permissions.BasePermission):
    message = "Caisse non ouverte : choisissez un responsable de caisse."

    def has_permission(self, request, view):
        action_de_la_vue = getattr(view, "action", None)
        if action_de_la_vue in ACTIONS_DE_L_ECRAN_D_OUVERTURE:
            return True

        if est_admin_du_lieu(request.user):
            return True

        return responsable_de_la_session(request) is not None
