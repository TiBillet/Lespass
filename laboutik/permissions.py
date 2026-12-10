"""
Permission de la caisse V2 : un responsable doit avoir ouvert la caisse.
/ V2 register permission: a manager must have opened the register.

LOCALISATION : laboutik/permissions.py

Elle s'ajoute APRÈS `HasLaBoutikTerminalAccess` (BaseBillet/permissions.py), qui
vérifie le terminal ou l'admin du lieu. Celle-ci vérifie QUI encaisse.

Elle laisse passer :
- les actions de l'écran d'ouverture (on n'a pas encore de responsable) ;
- une session qui porte un responsable qui existe encore.
Tout le reste est refusé, admin du lieu compris : un admin ouvre la caisse comme
tout le monde (badge, ou liste). Les vues de caisse peuvent donc compter sur un
responsable en session.
/ Lets through: opening-screen actions and a session holding an existing manager.
  Everything else is refused, venue admin included.

Spec : TECH_DOC/SESSIONS/RESPONSABLE_CAISSE/CHANTIER-02-recharge-par-carte-et-fin-du-passe-droit-admin.md (§3.2)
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


class HasResponsableCaisseEnSession(permissions.BasePermission):
    message = "Caisse non ouverte : choisissez un responsable de caisse."

    def has_permission(self, request, view):
        action_de_la_vue = getattr(view, "action", None)
        if action_de_la_vue in ACTIONS_DE_L_ECRAN_D_OUVERTURE:
            return True

        return responsable_de_la_session(request) is not None
