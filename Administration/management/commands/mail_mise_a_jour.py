"""
Envoie à ADMIN_EMAIL le résultat d'une mise à jour de la prod : réussie, échouée ou rien à faire.
/ Mails ADMIN_EMAIL the result of a production update: succeeded, failed or nothing to do.

LOCALISATION : Administration/management/commands/mail_mise_a_jour.py

FLUX :
1. scripts/mise_a_jour_prod.sh se termine (réussite, arrêt, ou plantage imprévu).
2. Son gestionnaire de sortie (a_la_sortie) envoie la fin du journal sur l'entrée standard :
   tail -n 80 <journal> | docker exec -i lespass_django poetry run python manage.py mail_mise_a_jour ...
3. CETTE COMMANDE fabrique le mail et l'envoie avec la configuration mail de Django.

Seulement pour une mise à jour programmée (make update_nuit pose PREVENIR_PAR_MAIL=1) : la
nuit, personne ne lit la sortie. Le serveur n'a pas de serveur mail à lui : le mail passe
par Django, dans le conteneur.
/ Only for scheduled updates. The host has no mail server: the mail goes through Django.

Le destinataire est ADMIN_EMAIL, lu dans l'environnement : le projet n'a pas de
settings.ADMIN_EMAIL (voir AuthBillet/connexion_par_code.py).
/ The recipient is ADMIN_EMAIL from the environment (there is no settings.ADMIN_EMAIL).

Textes en français, non traduits : c'est un message technique pour le mainteneur.
/ French only, not translated: a technical message for the maintainer.
"""

import os
import sys

from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError

TITRE_SELON_LE_RESULTAT = {
    "reussie": "réussie",
    "echouee": "ÉCHOUÉE",
    "rien_a_faire": "rien à faire",
}


def construire_le_mail(
    resultat,
    serveur,
    version,
    ancien_commit,
    nouveau_commit,
    duree_en_secondes,
    raison,
    fin_du_journal,
    chemin_du_journal,
):
    """
    Le sujet et le texte du mail. Fonction pure : testée sans envoyer de mail.
    / The mail subject and body. Pure function: tested without sending.

    :return: (sujet, texte)
    """
    sujet = (
        f"[Lespass prod {serveur}] Mise à jour {version} : "
        f"{TITRE_SELON_LE_RESULTAT[resultat]}"
    )

    lignes = []
    if resultat == "reussie":
        lignes.append(f"La mise à jour de la prod vers {version} est terminée.")
        lignes.append(f"Commit : {ancien_commit} -> {nouveau_commit}.")
    elif resultat == "rien_a_faire":
        lignes.append(
            f"La mise à jour programmée n'avait rien à faire : la prod est déjà sur {nouveau_commit}."
        )
    else:
        lignes.append("La mise à jour de la prod s'est ARRÊTÉE.")
        if raison:
            lignes.append(f"Raison : {raison}")
        else:
            lignes.append("Raison : arrêt imprévu (voir la fin du journal ci-dessous).")
        lignes.append(f"Commit en prod avant la mise à jour : {ancien_commit}.")
        lignes.append(f"Commit visé : {nouveau_commit}.")
        lignes.append(
            "Pour relancer : make update_nuit (ce soir) ou make update (tout de suite), sur le serveur."
        )

    lignes.append("")
    lignes.append(f"Durée : {duree_en_secondes} s. Serveur : {serveur}.")
    lignes.append(f"Journal complet sur le serveur : {chemin_du_journal}")
    lignes.append("")
    lignes.append("----- Fin du journal -----")
    lignes.append(fin_du_journal.rstrip())

    return sujet, "\n".join(lignes) + "\n"


class Command(BaseCommand):
    help = "Envoie à ADMIN_EMAIL le résultat d'une mise à jour de la prod (fin du journal sur l'entrée standard)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--resultat", required=True, choices=list(TITRE_SELON_LE_RESULTAT)
        )
        parser.add_argument("--serveur", default="?")
        parser.add_argument("--version-lespass", default="?")
        parser.add_argument("--ancien-commit", default="?")
        parser.add_argument("--nouveau-commit", default="?")
        parser.add_argument("--duree", type=int, default=0)
        parser.add_argument("--raison", default="")
        parser.add_argument(
            "--journal", default="?", help="chemin du journal sur le serveur"
        )

    def handle(self, *args, **options):
        destinataire = os.environ.get("ADMIN_EMAIL", "").strip()
        if not destinataire:
            raise CommandError(
                "ADMIN_EMAIL est vide : aucun destinataire pour le mail de mise à jour."
            )

        fin_du_journal = sys.stdin.read()

        sujet, texte = construire_le_mail(
            resultat=options["resultat"],
            serveur=options["serveur"],
            version=options["version_lespass"],
            ancien_commit=options["ancien_commit"],
            nouveau_commit=options["nouveau_commit"],
            duree_en_secondes=options["duree"],
            raison=options["raison"],
            fin_du_journal=fin_du_journal,
            chemin_du_journal=options["journal"],
        )

        # DEFAULT_FROM_EMAIL n'a pas de valeur par défaut dans les settings : sans elle,
        # l'expéditeur serait « None » et le serveur SMTP refuserait le mail. Même repli
        # que le reste du projet (BaseBillet/tasks.py) : EMAIL_HOST_USER.
        # / DEFAULT_FROM_EMAIL has no default: fall back to EMAIL_HOST_USER, like BaseBillet/tasks.py.
        expediteur = settings.DEFAULT_FROM_EMAIL or os.environ.get(
            "EMAIL_HOST_USER", ""
        )
        if not expediteur:
            raise CommandError(
                "Ni DEFAULT_FROM_EMAIL ni EMAIL_HOST_USER : pas d'expéditeur pour le mail de mise à jour."
            )

        send_mail(
            subject=sujet,
            message=texte,
            from_email=expediteur,
            recipient_list=[destinataire],
            fail_silently=False,
        )
        self.stdout.write(f"Mail de mise à jour envoyé à {destinataire} : {sujet}")
