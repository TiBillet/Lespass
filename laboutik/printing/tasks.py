"""
Taches Celery pour l'impression asynchrone.
Fire-and-forget avec retry exponentiel.
/ Celery tasks for asynchronous printing.
Fire-and-forget with exponential retry.

LOCALISATION : laboutik/printing/tasks.py

FLUX :
1. La vue Django appelle imprimer_async.delay(printer_pk, ticket_data, schema_name)
2. Celery execute la tache dans un worker
3. schema_context() isole les requetes dans le bon tenant
4. imprimer() dispatch vers le bon backend (Cloud, LAN, Inner)
5. En cas d'echec recoverable (imprimante injoignable), retry exponentiel
6. En cas d'erreur permanente (imprimante supprimee), abandon sans retry

DEPENDENCIES :
- laboutik.printing.imprimer (dispatch vers le backend)
- laboutik.printing.formatters (formatter_ticket_commande)
- laboutik.models (Printer, ImprimanteDeCategorie), BaseBillet.models (LigneArticle)
"""
import logging

from celery import shared_task
from django.core.exceptions import ObjectDoesNotExist
from django_tenants.utils import schema_context

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=10)
def imprimer_async(self, printer_pk, ticket_data, schema_name):
    """
    Imprime un ticket de maniere asynchrone via Celery.
    Cree un ImpressionLog pour la tracabilite (LNE exigence 9).
    Retry exponentiel en cas d'echec recoverable (imprimante injoignable).
    Abandon immediat si l'imprimante n'existe plus en DB (erreur permanente).
    / Prints a ticket asynchronously via Celery.
    Creates an ImpressionLog for tracking (LNE requirement 9).
    Exponential retry on recoverable failure (printer unreachable).
    Immediate abort if printer no longer exists in DB (permanent error).

    LOCALISATION : laboutik/printing/tasks.py

    :param printer_pk: UUID (str) de l'imprimante
    :param ticket_data: dict avec header, articles, total, qrcode, footer + impression_meta optionnel
    :param schema_name: nom du schema tenant (pour schema_context)
    """
    try:
        with schema_context(schema_name):
            from laboutik.models import Printer, ImpressionLog
            from laboutik.printing import imprimer

            # Erreur permanente : l'imprimante n'existe plus → pas de retry
            # / Permanent error: printer no longer exists → no retry
            try:
                printer = Printer.objects.get(pk=printer_pk)
            except (ObjectDoesNotExist, ValueError):
                logger.error(
                    f"[PRINT TASK] Imprimante {printer_pk} introuvable — "
                    f"abandon (pas de retry)"
                )
                return

            # --- Tracabilite : creer ImpressionLog (LNE exigence 9) ---
            # Le dict ticket_data peut contenir une cle "impression_meta"
            # avec les infos necessaires a la tracabilite.
            # / Tracking: create ImpressionLog (LNE requirement 9)
            # ticket_data may contain an "impression_meta" key
            # with information needed for tracking.
            impression_meta = ticket_data.pop("impression_meta", None)
            if impression_meta:
                uuid_transaction = impression_meta.get("uuid_transaction")
                cloture_uuid = impression_meta.get("cloture_uuid")
                type_justificatif = impression_meta.get("type_justificatif", "VENTE")
                operateur_pk_str = impression_meta.get("operateur_pk")
                format_emission = impression_meta.get("format_emission", "P")

                # Detecter duplicata : une impression precedente existe-t-elle ?
                # Pour un ticket de vente, `uuid_transaction` est l'uuid de la VENTE
                # (`PaiementViewSet.imprimer_ticket`) : les impressions se comptent
                # par vente. Sans uuid_transaction ni cloture_uuid, impossible de
                # determiner le duplicata — on considere que c'est un original.
                # / Detect duplicate. For a sale receipt, uuid_transaction is the SALE
                # uuid: prints are counted per sale. Without a reference: original.
                est_duplicata = False
                if uuid_transaction:
                    nb_precedentes = ImpressionLog.objects.filter(
                        uuid_transaction=uuid_transaction,
                        type_justificatif=type_justificatif,
                    ).count()
                    est_duplicata = nb_precedentes > 0
                elif cloture_uuid:
                    nb_precedentes = ImpressionLog.objects.filter(
                        cloture__uuid=cloture_uuid,
                        type_justificatif=type_justificatif,
                    ).count()
                    est_duplicata = nb_precedentes > 0

                # Injecter is_duplicata dans ticket_data pour le builder ESC/POS
                # / Inject is_duplicata into ticket_data for the ESC/POS builder
                ticket_data["is_duplicata"] = est_duplicata

                # Operateur (peut etre None si tache Celery sans user)
                # / Operator (may be None if Celery task without user)
                operateur = None
                if operateur_pk_str:
                    from AuthBillet.models import TibilletUser
                    try:
                        operateur = TibilletUser.objects.get(pk=operateur_pk_str)
                    except TibilletUser.DoesNotExist:
                        pass

                # Cloture (pour les tickets Z) : la cloture unique du lieu.
                # / Closure (for Z-tickets): the venue's single closure.
                cloture_obj = None
                if cloture_uuid:
                    from comptabilite.models import ClotureCaisse
                    try:
                        cloture_obj = ClotureCaisse.objects.get(uuid=cloture_uuid)
                    except ClotureCaisse.DoesNotExist:
                        logger.warning(
                            f"[PRINT TASK] Cloture {cloture_uuid} introuvable : "
                            f"impression du Z tracee sans lien vers sa cloture."
                        )

                ImpressionLog.objects.create(
                    uuid_transaction=uuid_transaction,
                    cloture=cloture_obj,
                    operateur=operateur,
                    printer=printer,
                    type_justificatif=type_justificatif,
                    is_duplicata=est_duplicata,
                    format_emission=format_emission,
                )

                logger.info(
                    f"[PRINT TASK] ImpressionLog cree — "
                    f"type={type_justificatif} duplicata={est_duplicata}"
                )

            result = imprimer(printer, ticket_data)

            if not result["ok"]:
                error_message = result.get("error", "Erreur inconnue")
                logger.warning(
                    f"[PRINT TASK] Echec impression — "
                    f"printer={printer.name} erreur={error_message} "
                    f"retry={self.request.retries}/{self.max_retries}"
                )
                # Erreur recoverable → retry exponentiel
                # / Recoverable error → exponential retry
                delai_retry = min(5 * (2 ** self.request.retries), 300)
                raise self.retry(
                    exc=Exception(error_message),
                    countdown=delai_retry,
                )

            logger.info(
                f"[PRINT TASK] OK — printer={printer.name}"
            )

    except self.MaxRetriesExceededError:
        logger.error(
            f"[PRINT TASK] Abandon apres {self.max_retries} retries — "
            f"printer_pk={printer_pk}"
        )


# Nouveaux essais d'un ticket de commande : le serveur attend son ticket en salle.
# Apres le dernier essai, les caisses sont alertees (_alerter_les_caisses).
# / Order ticket retries. After the last one, the POS terminals are alerted.
NOMBRE_D_ESSAIS_D_UN_TICKET_DE_COMMANDE = 3
SECONDES_ENTRE_DEUX_ESSAIS_D_UN_TICKET_DE_COMMANDE = 30


def _alerter_les_caisses(schema_name, nom_de_la_table, noms_des_imprimantes):
    """
    Previent toutes les caisses du lieu qu'un ticket de commande n'est pas sorti.
    / Tells every POS terminal of the venue that an order ticket did not print.

    LOCALISATION : laboutik/printing/tasks.py

    FLUX :
    imprimer_commande (dernier essai rate) -> group laboutik-jauges-{schema}
    -> LaboutikConsumer.notification -> swap hors bande dans #alerte-impression
    (views/common_user_interface.html). Une caisse hors ligne ne recoit pas l'alerte.

    Une alerte qui echoue ne doit pas masquer l'erreur d'impression : elle est
    journalisee, sans plus.
    """
    from wsocket.broadcast import broadcast_html

    try:
        broadcast_html(
            group_name=f"laboutik-jauges-{schema_name}",
            template_name="laboutik/partial/hx_alerte_impression.html",
            context={
                "nom_de_la_table": nom_de_la_table,
                "noms_des_imprimantes": ", ".join(noms_des_imprimantes),
            },
            message_type="notification",
        )
    except Exception as erreur_de_l_alerte:
        logger.error(f"[PRINT COMMANDE] Alerte non envoyee : {erreur_de_l_alerte}")


@shared_task(bind=True, max_retries=NOMBRE_D_ESSAIS_D_UN_TICKET_DE_COMMANDE)
def imprimer_commande(self, uuid_de_l_envoi, schema_name, uuids_des_imprimantes=None):
    """
    Imprime un envoi a la table en le decoupant par imprimante de categorie.
    Chaque categorie de produit peut avoir une imprimante differente
    (ex: cuisine, bar, patisserie), et cette imprimante depend du point de vente
    qui a saisi l'envoi (laboutik.ImprimanteDeCategorie).
    Un envoi = les `LigneArticle` qui partagent un `uuid_transaction`
    (views.py:_ecrire_les_lignes_dans_la_vente).
    Abandon immediat si l'envoi n'a plus aucune ligne en base.
    Si une imprimante echoue : nouvel essai sur cette imprimante seulement, pour ne
    pas doubler le ticket des autres. Apres le dernier essai, alerte aux caisses.
    / Prints one table send, split per category printer. A send = the lines sharing
    a `uuid_transaction`. Immediate abort if it has no line left.
    A failing printer is retried alone. After the last try, the terminals are alerted.

    LOCALISATION : laboutik/printing/tasks.py

    :param uuid_de_l_envoi: UUID (str) de l'envoi (`uuid_transaction` des lignes)
    :param schema_name: nom du schema tenant (pour schema_context)
    :param uuids_des_imprimantes: uuids (str) a imprimer, None = toutes (1er essai)
    """
    nom_de_la_table = ""
    noms_des_imprimantes_en_echec = []
    try:
        with schema_context(schema_name):
            from BaseBillet.models import LigneArticle, SaleOrigin
            from laboutik.models import ImprimanteDeCategorie
            from laboutik.printing import imprimer
            from laboutik.printing.formatters import formatter_ticket_commande

            lignes_de_l_envoi = list(
                LigneArticle.objects.filter(
                    uuid_transaction=uuid_de_l_envoi,
                    sale_origin=SaleOrigin.LABOUTIK,
                )
                .select_related(
                    "pricesold__productsold__product__categorie_pos",
                    "vente__table",
                )
                .order_by("datetime", "uuid")
            )

            # Erreur permanente : l'envoi n'existe plus → pas de retry
            # / Permanent error: the send no longer exists → no retry
            if not lignes_de_l_envoi:
                logger.error(
                    f"[PRINT COMMANDE] Envoi {uuid_de_l_envoi} introuvable — "
                    f"abandon (pas de retry)"
                )
                return

            premiere_ligne = lignes_de_l_envoi[0]
            vente_de_l_envoi = premiere_ligne.vente
            if vente_de_l_envoi is not None and vente_de_l_envoi.table is not None:
                nom_de_la_table = vente_de_l_envoi.table.name

            # Les imprimantes du point de vente de l'envoi, par categorie.
            # Un envoi sans point de vente n'a aucune imprimante : aucun ticket.
            # / The send's point of sale printers, per category.
            imprimante_par_uuid_de_categorie = {}
            if premiere_ligne.point_de_vente_id is None:
                logger.warning(
                    f"[PRINT COMMANDE] Envoi {uuid_de_l_envoi} sans point de vente — "
                    f"aucune imprimante de preparation"
                )
            else:
                imprimantes_du_point_de_vente = ImprimanteDeCategorie.objects.filter(
                    point_de_vente_id=premiere_ligne.point_de_vente_id,
                ).select_related("printer")
                for imprimante_de_categorie in imprimantes_du_point_de_vente:
                    imprimante_par_uuid_de_categorie[
                        imprimante_de_categorie.categorie_id
                    ] = imprimante_de_categorie.printer

            # Grouper les articles par imprimante de categorie.
            # Si la categorie n'a pas d'imprimante pour ce point de vente, l'article
            # est ignore.
            # Ce comportement est voulu : les articles sans imprimante
            # ne generent pas de ticket (ex: boissons sur un PV sans imprimante bar).
            # / Group articles by category printer.
            # If the category has no printer, the article is skipped.
            # This is intentional: articles without a printer
            # don't generate a ticket.
            articles_par_imprimante = {}
            for ligne in lignes_de_l_envoi:
                categorie = ligne.pricesold.productsold.product.categorie_pos
                if not categorie:
                    continue

                printer = imprimante_par_uuid_de_categorie.get(categorie.pk)
                if not printer or not printer.active:
                    continue

                printer_pk_str = str(printer.pk)
                imprimante_deja_servie = (
                    uuids_des_imprimantes is not None
                    and printer_pk_str not in uuids_des_imprimantes
                )
                if imprimante_deja_servie:
                    continue

                if printer_pk_str not in articles_par_imprimante:
                    articles_par_imprimante[printer_pk_str] = {
                        "printer": printer,
                        "articles": [],
                    }
                articles_par_imprimante[printer_pk_str]["articles"].append(ligne)

            # Imprimer un ticket par imprimante.
            # Si une imprimante echoue, on continue avec les autres
            # (on ne bloque pas la cuisine parce que le bar est en panne).
            # / Print one ticket per printer.
            # If one printer fails, continue with the others.
            uuids_en_echec = []
            for printer_pk_str, groupe in articles_par_imprimante.items():
                printer = groupe["printer"]
                articles_groupe = groupe["articles"]

                ticket_data = formatter_ticket_commande(
                    nom_de_la_table, uuid_de_l_envoi, articles_groupe, printer
                )
                result = imprimer(printer, ticket_data)

                if not result["ok"]:
                    logger.warning(
                        f"[PRINT COMMANDE] Echec — "
                        f"printer={printer.name} "
                        f"erreur={result.get('error', '')}"
                    )
                    uuids_en_echec.append(printer_pk_str)
                    noms_des_imprimantes_en_echec.append(printer.name)

            if uuids_en_echec:
                # self.retry() leve une exception, qui stoppe la tache ici.
                # Essais epuises : MaxRetriesExceededError, traitee plus bas.
                # / self.retry() raises. Exhausted tries: MaxRetriesExceededError below.
                raise self.retry(
                    args=[uuid_de_l_envoi, schema_name, uuids_en_echec],
                    countdown=SECONDES_ENTRE_DEUX_ESSAIS_D_UN_TICKET_DE_COMMANDE,
                )

            logger.info(
                f"[PRINT COMMANDE] OK — envoi={uuid_de_l_envoi} "
                f"imprimantes={len(articles_par_imprimante)}"
            )

    except self.MaxRetriesExceededError:
        logger.error(
            f"[PRINT COMMANDE] Abandon apres {self.max_retries} retries — "
            f"envoi={uuid_de_l_envoi}"
        )
        _alerter_les_caisses(
            schema_name, nom_de_la_table, noms_des_imprimantes_en_echec
        )
