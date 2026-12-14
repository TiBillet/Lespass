"""
Signaler un problème aux admins du lieu.
/ Report a problem to the venue admins.

LOCALISATION : alertes/services.py

Spec : TECH_DOC/SESSIONS/ALERTES_ADMIN/SPEC.md (§5)
"""

from django.db.models import F
from django.utils import timezone

from alertes.models import Alerte

# Au-delà, le détail est coupé : il sert au diagnostic, pas à tout garder.
# / Beyond this, the detail is cut.
LONGUEUR_MAXIMALE_DU_DETAIL = 1000


def signaler_aux_admins(code, detail="", lien=""):
    """
    Signale un problème que l'admin du lieu doit régler.
    / Reports a problem the venue admin has to fix.

    LOCALISATION : alertes/services.py

    Appelée dans le tenant du lieu : une requête HTTP, ou une tâche Celery lancée
    par un trigger du lieu.
    / Called inside the venue's tenant.

    FLUX :
    1. S'il existe une alerte de ce code pas encore envoyée dans le récap : on ajoute
       1 à son nombre, on met à jour la date, le détail et le lien.
    2. Sinon : on crée une nouvelle alerte.
    Le récap du matin (Administration/recap_quotidien.py) l'envoie ensuite aux admins.

    Le F() rend l'ajout atomique : Celery traite plusieurs tâches en même temps.
    Deux signalements au même instant, sans alerte ouverte, peuvent créer deux lignes :
    sans gravité, le récap montre deux lignes.
    / F() makes the increment atomic. Two simultaneous first reports may create two rows.

    :param code: une valeur de alertes.models.CodeAlerte
    :param detail: le message technique (jamais l'e-mail d'une personne)
    :param lien: un chemin dans l'admin du lieu, par exemple « /admin/BaseBillet/brevoconfig/ »
    """
    detail_coupe = str(detail)[:LONGUEUR_MAXIMALE_DU_DETAIL]
    maintenant = timezone.now()

    nombre_de_lignes_mises_a_jour = Alerte.objects.filter(
        code=code,
        envoyee_dans_le_recap=False,
    ).update(
        nombre=F("nombre") + 1,
        derniere_le=maintenant,
        detail=detail_coupe,
        lien=lien,
    )

    aucune_alerte_ouverte = nombre_de_lignes_mises_a_jour == 0
    if aucune_alerte_ouverte:
        Alerte.objects.create(
            code=code,
            detail=detail_coupe,
            lien=lien,
            premiere_le=maintenant,
            derniere_le=maintenant,
        )
