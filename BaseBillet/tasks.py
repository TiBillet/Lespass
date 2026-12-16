# import base64
import datetime
import json
import logging
import os
import smtplib
import time
from decimal import Decimal
from html.parser import HTMLParser
from io import BytesIO
from time import sleep
from uuid import UUID

import jwt
import requests
import segno
from celery import shared_task
from celery.exceptions import MaxRetriesExceededError
from django.conf import settings
from django.contrib.auth import get_user_model
# from django.contrib.auth.tokens import default_token_generator
from django.core.mail import EmailMultiAlternatives
from django.core.files.images import get_image_dimensions
from django.core.serializers.json import DjangoJSONEncoder
from django.core.signing import TimestampSigner
from django.db import connection
from django.db.models import Q
from django.template.loader import render_to_string, get_template
from django.utils import timezone, translation
from django.utils.encoding import force_bytes, force_str
from django.utils.formats import date_format
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from django.utils.translation import activate, gettext, ngettext
from django.utils.translation import gettext_lazy as _
from django_tenants.utils import get_tenant_model, tenant_context
from weasyprint import HTML, CSS
from weasyprint.text.fonts import FontConfiguration

from Administration.utils import clean_html
from alertes.models import CodeAlerte
from alertes.services import signaler_aux_admins
from ApiBillet.serializers import LigneArticleSerializer, MembershipSerializer
from AuthBillet.models import TibilletUser
from AuthBillet.otp_service import envoyer_email_otp
from BaseBillet.models import Reservation, Ticket, Configuration, Membership, Webhook, LigneArticle, \
    GhostConfig, BrevoConfig, Product, Price, Paiement_stripe, Event, DemandeDePaiement
from Customers.models import Client
from MetaBillet.models import WaitingConfiguration
from TiBillet.celery import app
from TiBillet.identifiants_pour_les_logs import uuid_court
from fedow_connect.fedow_api import FedowAPI
from fedow_connect.utils import dround

logger = logging.getLogger(__name__)


def encode_uid(pk):
    return force_str(urlsafe_base64_encode(force_bytes(pk)))


def decode_uid(pk):
    return force_str(urlsafe_base64_decode(pk))


def contexte_commun_des_mails(adresses_de_reponse):
    """
    Les variables dont la base des mails a besoin (emails/base.html).
    / The variables the email base template needs.

    LOCALISATION : BaseBillet/tasks.py

    Appelée par CeleryMailerClass avant le rendu du gabarit. Le contexte de l'appelant
    passe par-dessus : une tâche qui donne déjà « organisation » garde la sienne.
    / Called by CeleryMailerClass before rendering. The caller's context wins.

    - organisation : le nom du lieu. Dans le schéma public, c'est TiBillet qui parle.
    - logo_du_lieu_url et largeur_du_logo : le LOGO du lieu (Configuration.logo, pas
      Configuration.img qui est l'image de fond), affiché à 48 px de haut.
      Outlook Windows a besoin de la largeur en pixels : sans elle, il affiche l'image
      à sa taille réelle. Pas de logo : l'en-tête n'affiche que le nom.
    - url_des_images_mail : le dossier des images du mail (fond, icônes).
    - url_du_site : https://<domaine du lieu>, pour rendre absolus les liens relatifs.
    - adresse_de_reponse : l'adresse du Reply-To. Vide : le pied de page ne propose pas
      de répondre.

    :param adresses_de_reponse: la liste renvoyée par CeleryMailerClass.adresse_de_reponse()
    :return: un dictionnaire de contexte
    """
    # On relit le lieu en base : schema_context() pose un FakeTenant sans domaine.
    # / Read the tenant from DB: schema_context() sets a FakeTenant without a domain.
    lieu_courant = Client.objects.get(schema_name=connection.schema_name)
    domaine = lieu_courant.get_primary_domain().domain
    url_du_site = f"https://{domaine}"

    if connection.schema_name == "public":
        # Le logo TiBillet fait 218 x 96 : 48 px de haut donnent 109 px de large.
        # / The TiBillet logo is 218 x 96: 48 px tall means 109 px wide.
        return {
            "organisation": "TiBillet",
            "logo_du_lieu_url": f"{url_du_site}/static/assets/logo-couleur.png",
            "largeur_du_logo": 109,
            "url_des_images_mail": f"{url_du_site}/static/emails/",
            "url_du_site": url_du_site,
            "adresse_de_reponse": "",
        }

    config = Configuration.get_solo()

    logo_du_lieu_url = ""
    largeur_du_logo = 48
    if config.logo:
        # La vignette (300 x 120 au plus) suffit pour 48 px de haut, même sur un écran Retina.
        # Un fichier de logo manquant ne doit pas empêcher l'envoi d'un billet : on affiche
        # alors le nom seul, et on le note dans les logs.
        # / The thumbnail is enough. A missing logo file must not block the email.
        try:
            largeur_de_la_vignette, hauteur_de_la_vignette = get_image_dimensions(config.logo.thumbnail)
        except OSError:
            logger.warning(f"Logo illisible pour les mails : {config.logo.name}")
            largeur_de_la_vignette, hauteur_de_la_vignette = None, None
        if largeur_de_la_vignette and hauteur_de_la_vignette:
            logo_du_lieu_url = f"{url_du_site}{config.logo.thumbnail.url}"
            # Un logo très large est limité à 160 px, pour laisser la place au nom.
            # / A very wide logo is capped at 160 px, to leave room for the name.
            largeur_du_logo = min(160, round(largeur_de_la_vignette * 48 / hauteur_de_la_vignette))

    adresse_de_reponse = ""
    if adresses_de_reponse:
        adresse_de_reponse = adresses_de_reponse[0]

    return {
        "organisation": config.organisation,
        "logo_du_lieu_url": logo_du_lieu_url,
        "largeur_du_logo": largeur_du_logo,
        "url_des_images_mail": f"{url_du_site}/static/emails/",
        "url_du_site": url_du_site,
        "adresse_de_reponse": adresse_de_reponse,
    }


class _LecteurDeTexteDuMail(HTMLParser):
    """
    Lit le HTML d'un mail et garde le texte visible, ligne par ligne.
    Utilisé seulement par texte_brut_depuis_le_html.
    / Reads an email's HTML and keeps the visible text, line by line.
    Only used by texte_brut_depuis_le_html.
    """

    # Balises dont le contenu ne s'affiche pas. / Tags whose content is not displayed.
    BALISES_INVISIBLES = {"head", "style", "script", "title"}
    # Balises qui passent à la ligne. / Tags that start a new line.
    BALISES_DE_BLOC = {"p", "div", "tr", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.morceaux = []
        self.profondeur_invisible = 0
        # Pile des <div> ouvertes : True si la div est masquée (texte d'aperçu).
        # / Stack of open <div>: True if the div is hidden (preview text).
        self.pile_des_div_masquees = []
        self.lien_en_cours = None

    def handle_starttag(self, balise, attributs):
        attributs = dict(attributs)
        if balise in self.BALISES_INVISIBLES:
            self.profondeur_invisible += 1
        if balise == "div":
            style = (attributs.get("style") or "").replace(" ", "")
            div_masquee = "display:none" in style
            self.pile_des_div_masquees.append(div_masquee)
            if div_masquee:
                self.profondeur_invisible += 1
        if balise in self.BALISES_DE_BLOC:
            self.morceaux.append("\n")
        if balise == "a":
            self.lien_en_cours = attributs.get("href")

    def handle_endtag(self, balise):
        if balise in self.BALISES_INVISIBLES:
            self.profondeur_invisible -= 1
        if balise == "div" and self.pile_des_div_masquees:
            if self.pile_des_div_masquees.pop():
                self.profondeur_invisible -= 1
        if balise in self.BALISES_DE_BLOC:
            self.morceaux.append("\n")
        if balise == "a":
            # Le lien est écrit après son texte, sinon le lecteur ne peut pas cliquer.
            # / The link is written after its text, otherwise the reader cannot click.
            lien = self.lien_en_cours
            if lien and lien.startswith("http") and self.profondeur_invisible == 0:
                self.morceaux.append(f" ({lien})")
            self.lien_en_cours = None

    def handle_data(self, texte):
        if self.profondeur_invisible == 0:
            self.morceaux.append(texte)


def texte_brut_depuis_le_html(html):
    """
    Fabrique la version texte brut (text/plain) d'un mail à partir de son HTML.
    Sans elle, le text/plain part vide : SpamAssassin ajoute MIME_HTML_ONLY et
    MPART_ALT_DIFF (texte et HTML différents), et le mail perd des points anti-spam.
    / Builds the plain-text (text/plain) version of an email from its HTML.
    Without it, text/plain is empty: SpamAssassin adds MIME_HTML_ONLY and
    MPART_ALT_DIFF (text and HTML differ), and the email loses anti-spam points.

    LOCALISATION : BaseBillet/tasks.py
    """
    lecteur = _LecteurDeTexteDuMail()
    lecteur.feed(html)
    lecteur.close()
    texte = "".join(lecteur.morceaux)

    # Espaces insécables et caractères invisibles : des espaces simples, ou rien.
    # / Non-breaking spaces and invisible characters: plain spaces, or nothing.
    texte = texte.replace("\xa0", " ").replace("‌", "")

    # Une ligne = ses mots séparés par un seul espace. Au plus une ligne vide d'affilée.
    # / One line = its words separated by a single space. At most one blank line in a row.
    lignes_propres = []
    for ligne in texte.split("\n"):
        ligne = " ".join(ligne.split())
        if ligne == "" and (not lignes_propres or lignes_propres[-1] == ""):
            continue
        lignes_propres.append(ligne)
    return "\n".join(lignes_propres).strip()


class CeleryMailerClass():

    def __init__(self,
                 email: str or list,
                 title: str,
                 text=None,
                 html=None,
                 template=None,
                 context=None,
                 attached_files=None,
                 reply_to=None,
                 ):

        self.title = title
        # Nom du gabarit, pour le journal. Le titre n'y est JAMAIS écrit : celui du
        # mail de connexion commence par le code à 6 chiffres (otp_service).
        # / Template name, for the log. The title is never logged: the login-code
        # email title starts with the 6-digit code.
        self.nom_du_gabarit = template or "texte brut"
        # Adresse de réponse imposée par l'appelant (ex. : le visiteur du formulaire
        # de contact). Vide : c'est l'adresse du lieu (voir adresse_de_reponse).
        # / Reply-To forced by the caller; empty means the venue address.
        self.reply_to = reply_to
        self.email = email
        self.text = text
        self.html = html
        self.context = context
        self.attached_files = attached_files
        self.sended = None
        self.return_email = os.environ.get('DEFAULT_FROM_EMAIL', os.environ['EMAIL_HOST_USER'])
        if template:
            # Un gabarit est toujours rendu, même sans contexte de l'appelant :
            # la base des mails a son propre contexte commun.
            # / A template is always rendered, even without a caller context.
            # Le contexte commun (logo, nom du lieu, adresse de réponse) d'abord,
            # puis celui de l'appelant, qui passe par-dessus.
            # / Common context first, then the caller's, which wins.
            contexte_complet = contexte_commun_des_mails(self.adresse_de_reponse())
            contexte_complet["title"] = title
            if context:
                contexte_complet.update(context)
            self.html = render_to_string(template, context=contexte_complet)
            # Sans texte fourni (gabarit .txt), on le tire du HTML : un text/plain vide
            # coûte des points anti-spam (MIME_HTML_ONLY, MPART_ALT_DIFF).
            # / Without a given text (.txt template), derive it from the HTML: an empty
            # text/plain costs anti-spam points (MIME_HTML_ONLY, MPART_ALT_DIFF).
            if not self.text:
                self.text = texte_brut_depuis_le_html(self.html)
        else:
            self.html = self.text

    def config_valid(self):
        EMAIL_HOST = os.environ.get('EMAIL_HOST')
        EMAIL_PORT = os.environ.get('EMAIL_PORT')

        # Adresse d'envoi peut/doit être différente du login du serveur mail.
        # Error si ni DEFAULT ni HOST

        if all([
            EMAIL_HOST,
            EMAIL_PORT,
            # Not required for local server
            # EMAIL_HOST_USER,
            # EMAIL_HOST_PASSWORD,
            self.return_email,  # return email
            self.title,
            self.email,
        ]):
            return True
        else:
            return False

    def adresse_de_reponse(self):
        """
        L'adresse de l'en-tête Reply-To : celle donnée par l'appelant (reply_to),
        sinon l'adresse du lieu (Configuration.email).
        Quand la personne clique sur « Répondre », elle écrit au lieu,
        et pas à l'adresse d'expédition (souvent noreply).
        / The venue address (Configuration.email), for the Reply-To header.

        LOCALISATION : BaseBillet/tasks.py

        Le From ne change pas : c'est lui que SPF, DKIM et DMARC contrôlent.
        Changer le From pour l'adresse du lieu ferait échouer DMARC.
        / The From stays: SPF, DKIM and DMARC check it, not the Reply-To.

        Dans le schéma public, la table Configuration n'existe pas : pas de Reply-To.
        / No Reply-To in the public schema: the Configuration table does not exist there.

        :return: une liste d'adresses, ou une liste vide
        """
        if self.reply_to:
            return self.reply_to

        if connection.schema_name == "public":
            return []

        adresse_du_lieu = Configuration.get_solo().email
        if not adresse_du_lieu:
            return []
        return [adresse_du_lieu]

    def send(self):
        # logger.info("SELF.HTML : ",self.html)
        # import ipdb; ipdb.set_trace()

        if self.html and self.config_valid():
            to = self.email if type(self.email) is list else [self.email, ]

            logger.info(f'  WORKDER CELERY : send_mail - {self.nom_du_gabarit}')
            mail = EmailMultiAlternatives(
                self.title,
                self.text,
                self.return_email,
                to,
                reply_to=self.adresse_de_reponse(),
                # Pas d'en-tête List-Unsubscribe : ces mails sont transactionnels (billets,
                # achats, réservations, bénévolat, codes). On ne se désabonne pas d'un billet,
                # et Gmail ou Yahoo afficheraient un lien « Se désabonner » trompeur.
                # / No List-Unsubscribe: these emails are transactional.
            )
            mail.attach_alternative(self.html, "text/html")

            if self.attached_files:
                for filename, file in self.attached_files.items():
                    mail.attach(filename, file, 'application/pdf')

            mail_return = mail.send(fail_silently=False)

            if mail_return == 1:
                self.sended = True
                # logger.info(f'      WORKER CELERY mail envoyé : {mail_return} - {self.email}')
                # logger.info(f'          title : {self.title}')
                # logger.info(f'          text : {self.text}')
                # logger.info(f'          html len : {len(str(self.html))}')
                # logger.info(f'          return_email : {self.return_email}')
            else:
                # Jamais l'adresse entiere dans les logs : seul le domaine sert au diagnostic.
                # / Never the full address in logs: only the domain helps the diagnosis.
                domaine_de_l_email = str(self.email).split("@")[-1]
                logger.error(f'     WORKER CELERY mail non envoyé : {mail_return} - @{domaine_de_l_email}')

            return mail_return
        else:
            logger.error(f'Pas de contenu HTML ou de configuration email valide')
            raise ValueError('Pas de contenu HTML ou de configuration email valide')





def create_membership_invoice_pdf(membership: Membership):
    config = Configuration.get_solo()
    activate(config.language)
    template_name = 'invoice/invoice.html'
    font_config = FontConfiguration()
    template = get_template(template_name)

    user = membership.user

    # Email du destinataire (peut être absent pour une adhésion anonyme)
    # / Recipient email (may be absent for an anonymous membership)
    email = getattr(user, 'email', None) or ''

    # QUE PORTE LA FACTURE ? Une facture par paiement : celui de la DERNIÈRE ligne
    # payée de l'adhésion (l'achat, ou le dernier renouvellement), par date.
    # - Cette ligne a un paiement Stripe : la facture porte CE paiement en entier,
    #   comme il a été payé (un billet du même panier compris). Les montants sont les
    #   nets vendus des lignes (`LigneArticle.total_decimal`, `Paiement_stripe.total`,
    #   sur `total_ttc`).
    # - Sinon (hors Stripe) : les lignes de l'adhésion de la vente de cette ligne. La
    #   caisse écrit UNE ligne par adhésion, quels que soient les moyens ; une vente de
    #   l'historique (ancienne forme) peut en avoir plusieurs « parts » (une par moyen),
    #   dont une seule porte l'adhésion (FK `membership`) : on prend les lignes de
    #   cette vente au même tarif, de cette adhésion ou sans adhésion (jamais la part
    #   d'une autre adhésion). Les parts sans adhésion ne sont
    #   prises que si la vente ne porte qu'UNE adhésion à ce tarif ; sinon, seulement
    #   les lignes de cette adhésion, et un avertissement au journal. Elles sont regroupées en UN
    #   article (`articles_de_la_vente_pour_l_affichage`), part offerte montrée. Les
    #   autres articles de la vente (une bière du même panier) et les ventes plus
    #   anciennes n'y sont pas. Une dernière ligne sans vente compte seule. Le total
    #   est la somme de leurs nets vendus (`total_ttc`) ; sans ligne payée, il vaut 0.
    #   Le mode de paiement : les moyens nets de la vente (corrections comprises,
    #   sans l'offert), lus dans ses règlements.
    # / ONE invoice per payment: the latest paid line's. If it has a Stripe payment,
    # the whole payment. Otherwise the membership's parts of that line's sale (this
    # membership or none), grouped in one item with the offered part shown; total =
    # their net sold (0 without line); payment mode = the sale's net methods.
    # Imports locaux : ce module est chargé par les signaux de BaseBillet, avant que
    # laboutik et comptabilite soient prêts (cycle d'imports).
    # / Local imports: this module loads with BaseBillet's signals (import cycle).
    from comptabilite.presentation import euros_a_la_francaise
    from laboutik.affichage_des_ventes import (
        articles_de_la_vente_pour_l_affichage,
        noms_des_monnaies_des_ventes,
        noms_des_moyens_nets_de_la_vente,
    )

    statuts_des_lignes_payees = [LigneArticle.PAID, LigneArticle.VALID]
    derniere_ligne_de_l_adhesion = (
        membership.lignearticles.filter(status__in=statuts_des_lignes_payees)
        .select_related('pricesold', 'paiement_stripe', 'vente')
        .order_by('-datetime')
        .first()
    )

    paiement_stripe = None
    if derniere_ligne_de_l_adhesion is not None:
        paiement_stripe = derniere_ligne_de_l_adhesion.paiement_stripe

    articles_hors_ligne = []
    taux_tva_hors_ligne = None
    total_hors_ligne_a_la_francaise = None
    moyens_hors_ligne = "—"
    if not paiement_stripe:
        lignes_hors_ligne = []
        if derniere_ligne_de_l_adhesion is not None:
            taux_tva_hors_ligne = derniere_ligne_de_l_adhesion.vat
            if derniere_ligne_de_l_adhesion.vente_id is None:
                parts_de_l_adhesion = LigneArticle.objects.filter(
                    pk=derniere_ligne_de_l_adhesion.pk
                )
            else:
                lignes_payees_au_meme_tarif = LigneArticle.objects.filter(
                    vente_id=derniere_ligne_de_l_adhesion.vente_id,
                    pricesold__price_id=derniere_ligne_de_l_adhesion.pricesold.price_id,
                    status__in=statuts_des_lignes_payees,
                )
                # Une part sans adhésion (FK vide) n'appartient sûrement à CETTE
                # adhésion que si la vente ne porte qu'UNE adhésion à ce tarif. Avec
                # deux adhérents au même tarif, on ne sait pas à qui elle est : la
                # facture ne prend que les lignes de cette adhésion.
                # / A part without membership surely belongs to THIS membership only
                # when the sale carries ONE membership of this price.
                nombre_d_adhesions_au_meme_tarif = (
                    lignes_payees_au_meme_tarif.filter(membership__isnull=False)
                    .values("membership_id")
                    .distinct()
                    .count()
                )
                if nombre_d_adhesions_au_meme_tarif <= 1:
                    parts_de_l_adhesion = lignes_payees_au_meme_tarif.filter(
                        Q(membership=membership) | Q(membership__isnull=True)
                    )
                else:
                    parts_de_l_adhesion = lignes_payees_au_meme_tarif.filter(
                        membership=membership
                    )
                    il_y_a_des_parts_sans_adhesion = lignes_payees_au_meme_tarif.filter(
                        membership__isnull=True
                    ).exists()
                    if il_y_a_des_parts_sans_adhesion:
                        logger.warning(
                            f"create_membership_invoice_pdf : la vente "
                            f"{derniere_ligne_de_l_adhesion.vente.uuid} porte "
                            f"{nombre_d_adhesions_au_meme_tarif} adhésions au même tarif "
                            f"et des parts sans adhésion : la facture de l'adhésion "
                            f"{membership.uuid} ne porte que ses propres lignes"
                        )
                vente_de_l_adhesion = derniere_ligne_de_l_adhesion.vente
                noms_des_moyens = noms_des_moyens_nets_de_la_vente(
                    vente_de_l_adhesion,
                    noms_des_monnaies_des_ventes([vente_de_l_adhesion]),
                )
                if noms_des_moyens:
                    moyens_hors_ligne = ", ".join(noms_des_moyens)
            lignes_hors_ligne = list(
                parts_de_l_adhesion
                .select_related(
                    'pricesold__price',
                    'pricesold__productsold__product',
                    'pricesold__productsold__event',
                )
                .order_by('datetime')
            )

        articles_hors_ligne = articles_de_la_vente_pour_l_affichage(lignes_hors_ligne, "")
        total_hors_ligne_en_centimes = 0
        for part_de_l_adhesion in lignes_hors_ligne:
            total_hors_ligne_en_centimes += part_de_l_adhesion.total_ttc
        total_hors_ligne_a_la_francaise = euros_a_la_francaise(total_hors_ligne_en_centimes)

    context = {
        'config': config,
        'paiement': paiement_stripe,
        'articles_hors_ligne': articles_hors_ligne,
        'taux_tva_hors_ligne': taux_tva_hors_ligne,
        'total_hors_ligne_a_la_francaise': total_hors_ligne_a_la_francaise,
        'moyens_hors_ligne': moyens_hors_ligne,
        'membership': membership,
        'email': email,
        # Variables utilisées directement par le template (indépendantes de config.*)
        # / Variables used directly by the template (independent from config.*)
        'title': f"{config.organisation} — Reçu",
        'tva_number': config.tva_number,
        'siren': config.siren,
    }

    html = template.render(context)
    css = CSS(string=
              '''
                @font-face {
                  font-family: BeStrong;
                  src: url(file:///DjangoFiles/BaseBillet/static/polices/Playwrite_IS/PlaywriteIS-VariableFont_wght.ttf);
                }
                @font-face {
                  font-family: Libre Barcode;
                  src: url(file:///DjangoFiles/ApiBillet/templates/ticket/librebarcode128-regular.ttf);
                }
                @font-face {
                  font-family: Barlow Condensed;
                  src: url(file:///DjangoFiles/ApiBillet/templates/ticket/barlowcondensed-regular.otf)
                }
                @font-face {
                  font-family: Barlow Condensed;
                  font-weight: 300;
                  src: url(file:///DjangoFiles/ApiBillet/templates/ticket/barlowcondensed-light.otf);
                }
                @font-face {
                  font-family: Barlow Condensed;
                  font-weight: 700;
                  src: url(file:///DjangoFiles/ApiBillet/templates/ticket/barlowcondensed-bold.otf);
                }
              ''',
              font_config=font_config)

    pdf_binary = HTML(string=html).write_pdf(
        stylesheets=[css],
        font_config=font_config,
    )

    return pdf_binary


def context_for_membership_email(membership: "Membership"):
    config = Configuration.get_solo()
    activate(config.language)
    domain = connection.tenant.get_primary_domain().domain

    additionnal_text_3 = None
    if membership.price.fedow_reward_enabled:
        if membership.price.fedow_reward_amount > 0 and membership.price.fedow_reward_asset :
            additionnal_text_3 = _("Your membership entitles you to ") + f"{dround(membership.price.fedow_reward_amount)} {membership.price.fedow_reward_asset.name.upper()} " + _("credited to your TiBillet wallet. You can check your balance in the ‘My Account’ section.")

    membership.refresh_from_db()

    # Les dates peuvent etre absentes : adhesion en attente de validation
    # manuelle, ou creee sans paiement (user/email optionnels par design).
    # On ne formate que si la date existe, sinon le mail crashe sur
    # date_format(None) — incident Celery du 2026-06-11.
    # / Dates may be missing: membership pending manual validation, or
    # created without payment. Only format when present, otherwise the
    # email task crashes on date_format(None) — 2026-06-11 Celery incident.
    date_derniere_contribution = None
    if membership.last_contribution:
        date_derniere_contribution = date_format(membership.last_contribution, format='DATE_FORMAT', use_l10n=True)
    deadline_adhesion = membership.get_deadline()
    date_fin_validite = None
    if deadline_adhesion:
        date_fin_validite = date_format(deadline_adhesion, format='DATE_FORMAT', use_l10n=True)

    # Le texte ajouté au mail : celui du produit s'il en a un, sinon celui du lieu.
    # Le texte du produit REMPLACE celui du lieu : les deux ne partent jamais ensemble.
    # Un champ vide vaut None ou "" : dans les deux cas, on passe au texte du lieu.
    # / Mail extra text: the product's own text if set, otherwise the venue's. Never both.
    produit_de_l_adhesion = membership.price.product
    texte_ajoute_au_mail = (
        produit_de_l_adhesion.additional_text_in_membership_mail
        or config.additional_text_in_membership_mail
    )

    context = {
        'username': membership.member_name(),
        'title': f"{config.organisation} : {produit_de_l_adhesion.name}",
        'sub_title': _("Welcome aboard !"),
        'main_text': _("Your payment for ") + f"{produit_de_l_adhesion.name}" + _(" has been received."),
        'main_text_2': clean_html(texte_ajoute_au_mail) if texte_ajoute_au_mail else None,
        'main_text_3': additionnal_text_3,
        'table_info': {
            _('Receipt for:'): f'{membership.member_name()}',
            _('Product'): f'{produit_de_l_adhesion.name} - {membership.price.name}',
            _('Contribution'): f'{membership.contribution_value} {config.currency_code}',
        },
        'button': {
            'text': _('REQUEST RECEIPT'),
            'url': f'https://{domain}/memberships/{membership.uuid}/invoice/',
        },
        'next_text_1': _("If you receive this email by mistake, please contact the TiBillet team."),
        # 'next_text_2': "next_text_2",
        'end_text': _('See you soon!'),
        'signature': _("Marvin, the TiBillet robot"),
    }

    # Lignes de dates ajoutees seulement si la date existe (cf. commentaire plus haut)
    # / Date rows added only when the date exists (see comment above)
    if date_derniere_contribution:
        context['table_info'][_('Date')] = date_derniere_contribution
    if date_fin_validite:
        context['table_info'][_('Valid until')] = date_fin_validite

    if membership.price.recurring_payment:
        context['table_info'][_('Recurring payment')] = _("Yes")
        if date_fin_validite:
            context['table_info'][_('Next payment withdrawal')] = date_fin_validite

    # Ajout des options str si il y en a :
    if membership.option_generale.count() > 0:
        context['table_info']['Options'] = f"{membership.options()}"
    return context


@app.task
def send_membership_invoice_to_email(membership_uuid: str):
    time.sleep(1)  # pour donner le tps de récupérer l'objet

    # Retry mechanism for getting membership
    attempts = 0
    max_attempts = 10
    wait_time = 2  # seconds

    while attempts < max_attempts:
        try:
            membership = Membership.objects.get(uuid=membership_uuid)
            user = membership.user
            # Mails de confirmation qui contient un lien vers la facture :
            logger.info(f"    app.task send_membership_invoice_to_email : Envoi de la confirmation par email")
            send_email_generique(
                context=context_for_membership_email(membership),
                email=f"{user.email}",
            )
            return True
        except Membership.DoesNotExist:
            attempts += 1
            if attempts >= max_attempts:
                logger.error(f"Membership with uuid {membership_uuid} not found after {max_attempts} attempts")
                raise Exception(f"Membership with uuid {membership_uuid} not found after {max_attempts} attempts")
            logger.warning(
                f"Membership with uuid {membership_uuid} not found, retrying in {wait_time} seconds (attempt {attempts}/{max_attempts})")
            time.sleep(wait_time)

    # This should never be reached due to the exception in the loop
    return False


@app.task
def send_membership_pending_admin(membership_uuid: str):
    """Envoie un mail aux administrateurs du tenant pour prévenir d'une demande d'adhésion à valider."""
    # Attendre un peu que l'objet soit disponible en DB
    time.sleep(1)

    attempts, max_attempts, wait_time = 0, 10, 2
    membership = None
    while attempts < max_attempts:
        try:
            membership = Membership.objects.get(uuid=membership_uuid)
            break
        except Membership.DoesNotExist:
            attempts += 1
            if attempts >= max_attempts:
                logger.error(f"send_membership_pending_admin: membership {membership_uuid} introuvable")
                return False
            time.sleep(wait_time)

    config = Configuration.get_solo()
    activate(config.language)

    tenant = connection.tenant
    domain = tenant.get_primary_domain().domain

    # Récupération des emails des admins du tenant
    try:
        admin_emails = list(TibilletUser.objects.filter(client_admin=tenant).values_list('email', flat=True))
    except Exception:
        admin_emails = []
    if not admin_emails and getattr(config, 'email', None):
        admin_emails = [config.email]


    title = _(f"{config.organisation} : Nouvelle demande d'adhésion en attente")

    context = {
        'username': _("Administrateur"),
        'title': title,
        'sub_title': _("Administration"),
        'main_text': _("Une nouvelle demande d'adhésion est en attente de validation manuelle."),
        'main_text_2': clean_html(f"{membership.member_name()} — {membership.price.product.name} — {membership.price.name}"),
        'table_info': {
            _('Adhérent'): f'{membership.member_name()}',
            _('Produit'): f'{membership.price.product.name} - {membership.price.name}',
            _('Contribution'): f'{membership.contribution_value} - {config.currency_code}',
            _('Email'): f"{membership.user.email if membership.user else ''}",
            _('Date de demande'): date_format(membership.date_added, format='DATETIME_FORMAT', use_l10n=True),
        },
        'button': {
            'text': _("Ouvrir l’administration"),
            'url': f'https://{domain}/admin/BaseBillet/membership/'
        },
        'end_text': _('Merci'),
        'signature': _("Marvin, le TiBillet robot"),
    }

    try:
        if admin_emails:
            send_email_generique(context=context, email=admin_emails)
            logger.info("send_membership_pending_admin: mail envoyé")
            return True
        else:
            logger.warning("send_membership_pending_admin: aucun email admin trouvé")
            return False
    except Exception as e:
        logger.error(f"send_membership_pending_admin: erreur d'envoi {e}")
        return False


@app.task
def send_membership_pending_user(membership_uuid: str):
    """Envoie un mail à l'utilisateur pour lui indiquer que sa demande est en attente de validation manuelle."""
    time.sleep(1)
    attempts, max_attempts, wait_time = 0, 10, 2
    while attempts < max_attempts:
        try:
            membership = Membership.objects.get(uuid=membership_uuid)
            break
        except Membership.DoesNotExist:
            attempts += 1
            if attempts >= max_attempts:
                logger.error(f"send_membership_pending_user: membership {membership_uuid} introuvable")
                return False
            time.sleep(wait_time)

    config = Configuration.get_solo()
    activate(config.language)
    tenant = connection.tenant
    domain = tenant.get_primary_domain().domain

    user = membership.user
    if not user or not getattr(user, 'email', None):
        logger.warning("send_membership_pending_user: aucun destinataire")
        return False


    title = _(f"{config.organisation} : Votre demande d'adhésion est en attente")

    # Texte principal
    main_text = _("Votre demande d'adhésion a bien été enregistrée.") + " " + \
                _("Elle est maintenant en attente de validation manuelle par un.e administrateur.ice.")

    # Texte additionnel si prix > 0
    main_text_2 = None
    try:
        if membership.price and membership.contribution_value > 0:
            main_text_2 = _("Dès validation, un lien de paiement vous sera envoyé par email.")
    except Exception:
        pass

    # Bouton de validation d'email si nécessaire
    button = None
    try:
        if hasattr(user, 'email_valid') and not user.email_valid:
            button = {
                'text': _("Valider mon email"),
                'url': forge_connexion_url(user, f"https://{domain}")
            }
    except Exception:
        button = None

    context = {
        'username': membership.member_name() or user.full_name() or user.email,
        'title': title,
        'sub_title': _("Adhésion"),
        'main_text': main_text,
        'main_text_2': main_text_2,
        'table_info': {
            _('Produit'): f'{membership.price.product.name} - {membership.price.name}',
            _('Tarif'): f'{membership.price.name}',
            _('Montant'): f"{dround(membership.contribution_value)} {config.currency_code}",
            _('Date de demande'): date_format(membership.date_added, format='DATETIME_FORMAT', use_l10n=True),
        },
        'button': button,
        'next_text_1': _("Si vous n'êtes pas à l'origine de cette demande, merci de contacter l'équipe TiBillet."),
        'end_text': _("À bientôt !"),
        'signature': _("Marvin, le robot TiBillet"),
    }

    try:
        send_email_generique(context=context, email=f"{user.email}")
        logger.info("send_membership_pending_user: mail envoyé")
        return True
    except Exception as e:
        logger.error(f"send_membership_pending_user: erreur d'envoi {e}")
        return False


@app.task
def send_membership_sepa_pending_user(membership_uuid: str):
    """
    Email SEPA (FALC) pour l'utilisateur.
    Objectif: informer simplement que la demande est prise en compte
    et que l'adhésion sera activée après réception du prélèvement SEPA.

    - Ton simple et clair (FALC).
    - Pas de jargon technique.
    - Utilise le template générique 'emails/email_generique.html'.
    """
    # Attendre légèrement au cas où la transaction/membership vient juste d'être créée
    time.sleep(1)
    # Récupération du membership
    try:
        membership = Membership.objects.get(uuid=UUID(membership_uuid))
    except Membership.DoesNotExist:
        logging.getLogger(__name__).warning(
            f"send_membership_sepa_pending_user: membership {membership_uuid} introuvable")
        return False


@app.task
def send_payment_refused_user(paiement_stripe_uuid: str, reason: str = None):
    """
    Envoie un email (FALC) lorsque la banque a refusé le paiement.

    - Texte simple et clair.
    - Utilise le template dédié: 'emails/payment_refused.html'.

    Paramètres:
    - paiement_stripe_uuid: UUID de l'objet Paiement_stripe (en texte)
    - reason: texte optionnel pour préciser la raison affichée (ex: fonds insuffisants)
    """
    time.sleep(1)
    try:
        paiement: Paiement_stripe = Paiement_stripe.objects.get(uuid=UUID(paiement_stripe_uuid))
    except Paiement_stripe.DoesNotExist:
        logger.error(f"send_payment_refused_user: paiement {paiement_stripe_uuid} introuvable")
        return False

    config = Configuration.get_solo()
    activate(config.language)
    tenant = connection.tenant
    try:
        domain = tenant.get_primary_domain().domain
    except Exception:
        domain = os.environ.get('DOMAIN', 'tibillet.coop')

    # Utilisateur depuis le paiement, sinon depuis l'adhésion liée
    user = paiement.user
    membership = None
    if not user:
        try:
            membership = paiement.lignearticles.filter(membership__isnull=False).first()
            if membership:
                membership = membership.membership
                user = membership.user
        except Exception:
            membership = None

    if not user or not getattr(user, 'email', None):
        logger.warning("send_payment_refused_user: aucun destinataire")
        return False


    title = _(f"{config.organisation} : Paiement refusé par la banque")
    main_text = _("La banque a refusé le paiement.")
    main_text_2 = _("Cela peut arriver en cas de fonds insuffisants ou d'un blocage.")
    if reason:
        main_text_2 = f"{main_text_2} " + _(f"Raison: {reason}")
    main_text_3 = _("Vous pouvez vérifier votre compte ou essayer un autre moyen de paiement.")

    try:
        button = {
            'text': _("Ouvrir mon espace"),
            'url': forge_connexion_url(user, f"https://{domain}")
        }
    except Exception:
        button = None

    produit_label = None
    if membership and getattr(membership, 'price', None):
        try:
            produit_label = f"{membership.price.product.name} - {membership.price.name}"
        except Exception:
            produit_label = _("Adhésion")
    else:
        try:
            produit_label = paiement.articles()
        except Exception:
            produit_label = _("Commande")

    table_info = {
        _('Produit'): produit_label,
        _('Montant'): f"{dround(paiement.total())} {config.currency_code}",
        _('Date'): date_format(paiement.order_date, format='DATETIME_FORMAT', use_l10n=True),
        _('Référence'): paiement.uuid_8(),
    }

    context = {
        'username': (membership.member_name() if membership else None) or getattr(user, 'full_name', lambda: None)() or user.email,
        'title': title,
        'sub_title': _("Paiement"),
        'main_text': main_text,
        'main_text_2': main_text_2,
        'main_text_3': main_text_3,
        'table_info': table_info,
        'button': button,
        'next_text_1': _("Besoin d'aide ? Répondez à cet email."),
        'end_text': _("Merci"),
        'signature': _("Marvin, le robot TiBillet"),
    }

    try:
        mail = CeleryMailerClass(
            email=f"{user.email}",
            title=f"{context.get('title')}",
            template='emails/payment_refused.html',
            context=context,
        )
        mail.send()
        logger.info("send_payment_refused_user: mail envoyé")
        return True
    except Exception as e:
        logger.error(f"send_payment_refused_user: erreur d'envoi {e}")
        return False

    config = Configuration.get_solo()
    activate(config.language)
    tenant = connection.tenant
    domain = tenant.get_primary_domain().domain

    user = membership.user
    if not user or not getattr(user, 'email', None):
        logging.getLogger(__name__).warning(
            "send_membership_sepa_pending_user: aucun destinataire (user/email manquant)")
        return False


    # Contenus FALC
    title = _(f"{config.organisation} : Votre demande est prise en compte (SEPA)")
    main_text = _(
        "Nous avons bien reçu votre demande d’adhésion."
    )
    main_text_2 = _(
        "Vous avez choisi de payer par prélèvement SEPA. Le prélèvement peut prendre quelques jours."
    )
    main_text_3 = _(
        "Votre adhésion sera active après réception du prélèvement."
    )

    # Bouton simple: Ouvrir mon espace (si l'email n'est pas validé, cela permettra aussi de se connecter)
    button = None

    # Tableau d’infos simples
    table_info = {
        _('Produit'): f'{membership.price.product.name} - {membership.price.name}' if membership.price else _('Adhésion'),
        _('Montant'): f"{dround(membership.contribution_value)} {config.currency_code}",
        _('Date de demande'): date_format(membership.date_added, format='DATETIME_FORMAT', use_l10n=True),
    }

    context = {
        'username': membership.member_name() or user.full_name() or user.email,
        'title': title,
        'sub_title': _("Adhésion"),
        'main_text': main_text,
        'main_text_2': main_text_2,
        'main_text_3': main_text_3,
        'table_info': table_info,
        'button': button,
        'next_text_1': _("Vous n’avez rien à faire. Nous vous écrirons quand ce sera validé."),
        'end_text': _("Merci et à bientôt !"),
        'signature': _("Marvin, le robot TiBillet"),
    }

    try:
        send_email_generique(context=context, email=f"{user.email}")
        logging.getLogger(__name__).info("send_membership_sepa_pending_user: mail envoyé")
        return True
    except Exception as e:
        logging.getLogger(__name__).error(
            f"send_membership_sepa_pending_user: erreur d'envoi {e}")
        return False


@app.task
def send_membership_payment_link_user(membership_uuid: str):
    """Envoie un email à l'adhérent avec le lien de paiement Stripe après validation admin."""
    time.sleep(1)
    try:
        membership = Membership.objects.get(uuid=UUID(membership_uuid))
    except Membership.DoesNotExist:
        logger.error(f"send_membership_payment_link_user: membership {membership_uuid} introuvable")
        return False

    config = Configuration.get_solo()
    activate(config.language)

    tenant = connection.tenant
    tenant_url = tenant.get_primary_domain().domain

    # Construit l'email
    user = membership.user
    if not user or not getattr(user, 'email', None):
        logger.warning("send_membership_payment_link_user: destinataire manquant")
        return False

    try:
        amount = dround(membership.contribution_value)
    except Exception:
        amount = dround(membership.price.prix)

    title = _(f"{config.organisation} : Paiement de votre adhésion")
    context = {
        'username': membership.member_name() or user.full_name() or user.email,
        'title': title,
        'sub_title': _("Adhésion"),
        'main_text': _("Votre demande a été acceptée. Vous pouvez régler votre adhésion en cliquant sur le bouton ci-dessous."),
        'table_info': {
            _('Produit'): f'{membership.price.product.name} - {membership.price.name}',
            _('Montant'): f"{amount} {config.currency_code}",
        },
        'button': {
            'text': _("Payer maintenant"),
            'url': f"https://{tenant_url}/memberships/{membership.uuid}/get_checkout_for_membership",
        },
        'end_text': _("Merci !"),
        'signature': _("Marvin, le robot TiBillet"),
    }

    try:
        send_email_generique(context=context, email=f"{user.email}")
        logger.info("send_membership_payment_link_user: mail envoyé")
        return True
    except Exception as e:
        logger.error(f"send_membership_payment_link_user: erreur d'envoi {e}")
        return False


#### SEND INFO TO LABOUTIK"}

def lire_les_metadonnees_en_dictionnaire(metadonnees):
    """
    Rend les métadonnées d'une ligne de vente sous forme de dictionnaire.
    / Returns the metadata of a sale line as a dict.

    LOCALISATION : BaseBillet/tasks.py

    Le champ `metadata` est un JSONField. Une ligne historique (reprise des anciennes
    ventes, QR) peut y porter un TEXTE JSON au lieu d'un dictionnaire : le texte est
    relu en dictionnaire. Un texte vide ou blanc vaut « aucune métadonnée »
    (`json.loads` le refuserait). Même règle que `ajouter_l_article_d_avoir`
    (BaseBillet/services_vente.py).
    / Older lines may store a JSON TEXT: it is read back as a dict; blank text means {}.

    :param metadonnees: dict, texte JSON, ou None
    :return: un nouveau dictionnaire (le contenu de la ligne n'est jamais modifié)
    """
    if isinstance(metadonnees, str):
        texte_des_metadonnees = metadonnees.strip()
        if texte_des_metadonnees == "":
            return {}
        return dict(json.loads(texte_des_metadonnees))
    if not metadonnees:
        return {}
    return dict(metadonnees)


def trouver_ligne_de_vente_originale(ligne_de_remboursement):
    """
    Retrouve la vente d'origine d'une ligne de remboursement ou d'avoir.
    / Finds the original sale line of a refund or credit note line.

    LOCALISATION : BaseBillet/tasks.py

    Un remboursement est une NOUVELLE ligne (qty negative).
    LaBoutik a besoin de l'uuid de la vente d'origine pour l'enregistrer.
    On cherche d'abord la cle etrangere credit_note_for (avoirs).
    Sinon, on lit metadata['original_lignearticle_uuid'] (remboursements Stripe).

    :param ligne_de_remboursement: LigneArticle REFUNDED ou CREDIT_NOTE
    :return: la LigneArticle d'origine, ou None si introuvable
    """
    if ligne_de_remboursement.credit_note_for_id:
        return ligne_de_remboursement.credit_note_for

    metadata_de_la_ligne = lire_les_metadonnees_en_dictionnaire(ligne_de_remboursement.metadata)
    uuid_de_la_vente_originale = metadata_de_la_ligne.get('original_lignearticle_uuid')
    if not uuid_de_la_vente_originale:
        return None

    return LigneArticle.objects.filter(uuid=uuid_de_la_vente_originale).first()


@shared_task(bind=True, max_retries=20)
def send_stripe_bank_deposit_to_laboutik(self, payload):
    # Plafond du delai entre deux retries.
    # DOIT rester sous le visibility_timeout Redis (3600s, voir settings.py
    # CELERY_BROKER_TRANSPORT_OPTIONS). Si le countdown depasse ce timeout,
    # Redis croit la tache perdue et la redelivre en boucle (meme task_id)
    # -> duplication exponentielle des taches -> RAM du VPS saturee.
    # / Max delay between two retries. MUST stay below Redis visibility_timeout,
    # otherwise Redis keeps redelivering the same task forever (memory blowup).
    MAX_RETRY_TIME = 1800  # 30 min
    config = Configuration.get_solo()
    # On check si le serveur cashless est bien opérationnel :
    # / Check if the cashless server is operational:
    try:
        if not config.check_serveur_cashless():
            logger.warning(f"No serveur cashless on config. send_stripe_bank_deposit_to_laboutik not sended")
            return True
    except MaxRetriesExceededError:
        logger.error(f"send_stripe_bank_deposit_to_laboutik abandonnée après {self.request.retries} retries (check_serveur_cashless)")
        return False
    except Exception as exc:
        # On donne le detail de l'erreur et le tenant : "Serveur down ?" seul ne permettait
        # pas de savoir quel serveur LaBoutik ne repondait pas, ni pourquoi.
        # / Log the error detail and tenant, so we know which LaBoutik server failed and why.
        logger.error(
            f"{self.name} : serveur LaBoutik {config.server_cashless} injoignable "
            f"(tenant {connection.schema_name}, tentative {self.request.retries + 1}) : {exc}"
        )
        retry_delay = min(3 ** self.request.retries, MAX_RETRY_TIME)
        raise self.retry(exc=exc, countdown=retry_delay)

    json_data = json.dumps(payload, cls=DjangoJSONEncoder)

    url = f"{config.server_cashless}/api/stripebankdepositfromlespass"
    try:
        logger.info(f"start celery_post_request to {url}")
        response = requests.post(
            url,
            headers={
                "Authorization": f"Api-Key {config.key_cashless}",
                "Content-type": "application/json",
            },
            data=json_data,
            verify=bool(not settings.DEBUG),
            timeout=10,
        )
        if response.status_code == 200:
            logger.info("send_stripe_bank_deposit_to_laboutik sended_to_laboutik = True")
            return True
        elif response.status_code == 429 or 500 <= response.status_code < 600:
            logger.warning(f"LaBoutik a répondu {response.status_code} pour {url}")
            retry_delay = min(3 ** self.request.retries, MAX_RETRY_TIME)
            raise self.retry(countdown=retry_delay)
        elif response.status_code == 404:
            logger.error(f"LaBoutik 404 pour {url} — endpoint introuvable")
            return False
        else:
            logger.error(f"LaBoutik a répondu {response.status_code} pour {url} — abandon (pas de retry)")
            return False

    except MaxRetriesExceededError:
        logger.error(f"send_stripe_bank_deposit_to_laboutik abandonnée après {self.request.retries} retries pour {url}")
        return False
    except requests.exceptions.RequestException as exc:
        logger.error(f"Erreur réseau lors de l’envoi à {url}: {exc}")
        retry_delay = min(3 ** self.request.retries, MAX_RETRY_TIME)
        raise self.retry(exc=exc, countdown=retry_delay)


@shared_task(bind=True, max_retries=20)
def send_refund_to_laboutik(self, ligne_article_pk):
    # Plafond du delai entre deux retries.
    # DOIT rester sous le visibility_timeout Redis (3600s, voir settings.py
    # CELERY_BROKER_TRANSPORT_OPTIONS). Si le countdown depasse ce timeout,
    # Redis croit la tache perdue et la redelivre en boucle (meme task_id)
    # -> duplication exponentielle des taches -> RAM du VPS saturee.
    # / Max delay between two retries. MUST stay below Redis visibility_timeout,
    # otherwise Redis keeps redelivering the same task forever (memory blowup).
    MAX_RETRY_TIME = 1800  # 30 min
    logger.info(f"send_refund_to_laboutik - waiting for save: {ligne_article_pk}")
    time.sleep(5)
    config = Configuration.get_solo()

    # Tache lancée sur celery. Le save n’est peut-être pas encore réalisé côté trigger.
    # / Task launched on celery. The save may not be done yet on the trigger side.
    ligne_article = LigneArticle.objects.get(pk=ligne_article_pk)
    if ligne_article.sended_to_laboutik:
        logger.info("refund déjà envoyé à Laboutik – skip")
        return True

    # On check si le serveur cashless est bien opérationnel :
    # / Check if the cashless server is operational:
    try:
        if not config.check_serveur_cashless():
            logger.warning(f"No serveur cashless on config. Article not sended")
            return True
    except MaxRetriesExceededError:
        logger.error(f"send_refund_to_laboutik abandonnée après {self.request.retries} retries (check_serveur_cashless)")
        return False
    except Exception as exc:
        # On donne le detail de l'erreur et le tenant : "Serveur down ?" seul ne permettait
        # pas de savoir quel serveur LaBoutik ne repondait pas, ni pourquoi.
        # / Log the error detail and tenant, so we know which LaBoutik server failed and why.
        logger.error(
            f"{self.name} : serveur LaBoutik {config.server_cashless} injoignable "
            f"(tenant {connection.schema_name}, tentative {self.request.retries + 1}) : {exc}"
        )
        retry_delay = min(3 ** self.request.retries, MAX_RETRY_TIME)
        raise self.retry(exc=exc, countdown=retry_delay)

    logger.info(f"send_refund_to_laboutik -> ligne_article status : {ligne_article.get_status_display()}")

    # LaBoutik enregistre un remboursement en le rattachant a la vente d'origine.
    # Si LaBoutik ne connait pas cette vente, il repond 404 (issue #319).
    # Donc on verifie d'abord que la vente d'origine existe et a ete envoyee.
    # / LaBoutik links a refund to its original sale and answers 404 if it does
    # not know that sale (issue #319). Check the original sale first.
    ligne_de_vente_originale = trouver_ligne_de_vente_originale(ligne_article)
    if ligne_de_vente_originale is None:
        logger.error(
            f"send_refund_to_laboutik : ligne {ligne_article_pk} sans vente d'origine "
            f"(ni credit_note_for, ni metadata original_lignearticle_uuid). "
            f"LaBoutik ne peut pas l'enregistrer — abandon"
        )
        return False

    vente_originale_pas_encore_envoyee = not ligne_de_vente_originale.sended_to_laboutik
    if vente_originale_pas_encore_envoyee:
        # La vente d'origine n'est jamais arrivee dans LaBoutik.
        # Si elle est payee, on relance son envoi, puis on reessaie le remboursement plus tard.
        # On ne relance l'envoi qu'au premier passage, pour ne pas creer une tache par retry.
        # / The original sale never reached LaBoutik. If it is paid, send it again
        # (first pass only), then retry the refund later.
        vente_originale_est_payee = ligne_de_vente_originale.status in [LigneArticle.VALID, LigneArticle.PAID]
        if not vente_originale_est_payee:
            logger.error(
                f"send_refund_to_laboutik : la vente d'origine {ligne_de_vente_originale.uuid} "
                f"n'est pas payee ({ligne_de_vente_originale.get_status_display()}), "
                f"elle ne sera jamais dans LaBoutik — abandon du remboursement {ligne_article_pk}"
            )
            return False

        premier_passage_de_la_tache = self.request.retries == 0
        if premier_passage_de_la_tache:
            logger.warning(
                f"send_refund_to_laboutik : vente d'origine {ligne_de_vente_originale.uuid} "
                f"pas encore envoyee a LaBoutik -> on relance send_sale_to_laboutik"
            )
            send_sale_to_laboutik.delay(ligne_de_vente_originale.pk)

        # Au moins 30s : la vente doit avoir le temps d'arriver dans LaBoutik.
        # / At least 30s so the sale has time to reach LaBoutik.
        retry_delay = max(30, min(3 ** self.request.retries, MAX_RETRY_TIME))
        try:
            raise self.retry(countdown=retry_delay)
        except MaxRetriesExceededError:
            logger.error(
                f"send_refund_to_laboutik : la vente d'origine {ligne_de_vente_originale.uuid} "
                f"n'est jamais arrivee dans LaBoutik — abandon du remboursement {ligne_article_pk}"
            )
            return False

    # Même charge utile que la vente : le moyen, la monnaie et le portefeuille se lisent
    # dans le règlement de la vente d'avoir (`LigneArticleSerializer`). Une ligne de
    # remboursement ne passe REFUNDED qu'APRÈS l'encaissement de sa vente d'avoir
    # (PaiementStripe/utils.py, tout ou rien) : son règlement existe toujours ici.
    # / Same payload as a sale, read from the credit note sale's payment; a refund line
    # turns REFUNDED only after its sale is settled, so the payment always exists.
    serialized_ligne_article = LigneArticleSerializer(ligne_article).data

    # Certains avoirs anciens n'ont pas l'uuid d'origine dans leurs metadata.
    # Sans lui, LaBoutik repond 400. On l'ajoute dans ce qu'on envoie.
    # / Some older credit notes lack the original uuid in metadata (LaBoutik answers 400).
    metadata_envoyee = lire_les_metadonnees_en_dictionnaire(serialized_ligne_article.get('metadata'))
    if not metadata_envoyee.get('original_lignearticle_uuid'):
        metadata_envoyee['original_lignearticle_uuid'] = str(ligne_de_vente_originale.uuid)
        serialized_ligne_article['metadata'] = metadata_envoyee

    json_data = json.dumps(serialized_ligne_article, cls=DjangoJSONEncoder)

    url = f"{config.server_cashless}/api/refundfromlespass"
    try:
        logger.info(f"start celery_post_request to {url}")
        response = requests.post(
            url,
            headers={
                "Authorization": f"Api-Key {config.key_cashless}",
                "Content-type": "application/json",
            },
            data=json_data,
            verify=bool(not settings.DEBUG),
            timeout=(5, 10),  # 5s de connexion, 10s de lecture
        )

        if response.status_code == 200:
            logger.info("sended_to_laboutik = True")
            ligne_article.sended_to_laboutik = True
            ligne_article.save()
            return True
        elif response.status_code == 429 or 500 <= response.status_code < 600:
            # Erreur serveur ou rate limit : retry avec backoff exponentiel
            # / Server error or rate limit: retry with exponential backoff
            logger.warning(f"LaBoutik a répondu {response.status_code} pour {url}")
            retry_delay = min(3 ** self.request.retries, MAX_RETRY_TIME)
            raise self.retry(countdown=retry_delay)
        elif response.status_code == 404:
            # Sur cet endpoint, LaBoutik repond 404 quand il ne trouve pas la vente d'origine
            # (get_object_or_404 sur original_lignearticle_uuid), pas quand l'URL n'existe pas.
            # / On this endpoint, 404 means LaBoutik does not know the original sale.
            logger.error(
                f"LaBoutik 404 pour {url} : vente d'origine {ligne_de_vente_originale.uuid} "
                f"inconnue de LaBoutik (remboursement {ligne_article_pk}) — abandon"
            )
            return False
        else:
            # Erreur client inattendue (400, 403, etc.) : ne pas retry, c’est une erreur permanente
            # / Unexpected client error (400, 403, etc.): don’t retry, it’s a permanent error
            logger.error(
                f"LaBoutik a répondu {response.status_code} pour {url} "
                f"(remboursement {ligne_article_pk}) : {response.text[:500]} — abandon (pas de retry)"
            )
            return False

    except MaxRetriesExceededError:
        logger.error(f"send_refund_to_laboutik abandonnée après {self.request.retries} retries pour {url}")
        return False
    except requests.exceptions.RequestException as exc:
        logger.error(f"Erreur réseau lors de l’envoi à {url}: {exc}")
        retry_delay = min(3 ** self.request.retries, MAX_RETRY_TIME)
        raise self.retry(exc=exc, countdown=retry_delay)


# @app.task
@shared_task(bind=True, max_retries=20)
def send_sale_to_laboutik(self, ligne_article_pk):
    # Plafond du delai entre deux retries.
    # DOIT rester sous le visibility_timeout Redis (3600s, voir settings.py
    # CELERY_BROKER_TRANSPORT_OPTIONS). Si le countdown depasse ce timeout,
    # Redis croit la tache perdue et la redelivre en boucle (meme task_id)
    # -> duplication exponentielle des taches -> RAM du VPS saturee.
    # / Max delay between two retries. MUST stay below Redis visibility_timeout,
    # otherwise Redis keeps redelivering the same task forever (memory blowup).
    MAX_RETRY_TIME = 1800  # 30 min
    config = Configuration.get_solo()

    # Tache lancé sur un celery. Le save n'est peut être pas encore réalisé coté trigger.
    try :
        ligne_article = LigneArticle.objects.get(pk=ligne_article_pk)
    except LigneArticle.DoesNotExist:
        sleep(3)
        ligne_article = LigneArticle.objects.get(pk=ligne_article_pk)
    except Exception as exc:
        logger.error(f"Erreur lors de get ligne_article {ligne_article_pk} : {exc}")
        raise exc

    if getattr(ligne_article, "sended_to_laboutik", False) or ligne_article.status == LigneArticle.REFUNDED:
        logger.info("refund déjà envoyé à Laboutik – skip")
        return True

    logger.info(f"send_sale_to_laboutik -> ligne_article status : {ligne_article.get_status_display()}")


    # On check si le serveur cashless est bien opérationnel :
    # / Check if the cashless server is operational:
    try:
        if not config.check_serveur_cashless():
            logger.warning(f"No serveur cashless on config. Article not sended")
            return True
    except MaxRetriesExceededError:
        logger.error(f"send_sale_to_laboutik abandonnée après {self.request.retries} retries (check_serveur_cashless)")
        return False
    except Exception as exc:
        # On donne le detail de l'erreur et le tenant : "Serveur down ?" seul ne permettait
        # pas de savoir quel serveur LaBoutik ne repondait pas, ni pourquoi.
        # / Log the error detail and tenant, so we know which LaBoutik server failed and why.
        logger.error(
            f"{self.name} : serveur LaBoutik {config.server_cashless} injoignable "
            f"(tenant {connection.schema_name}, tentative {self.request.retries + 1}) : {exc}"
        )
        retry_delay = min(3 ** self.request.retries, MAX_RETRY_TIME)
        raise self.retry(exc=exc, countdown=retry_delay)

    # La tache peut demarrer avant que le commit du statut VALID soit en base :
    # le .delay() est lance dans un signal pre_save (cf. triggers.py trigger_B/A),
    # donc le worker Celery peut lire la ligne avant que le VALID soit committe.
    # Si la ligne n'est pas encore VALID, on relance la tache un peu plus tard
    # au lieu de bloquer le worker (l'ancien while + time.sleep gelait le worker
    # jusqu'a 100s par tache et saturait le pool sous charge).
    # La validation de la vente ne depend pas de LaBoutik : seul le flag
    # sended_to_laboutik traduit la synchro POS.
    # / Task may start before the VALID status is committed (delay() fired in a
    # pre_save signal). Retry shortly instead of blocking the worker.
    ligne_article.refresh_from_db()
    if ligne_article.status != LigneArticle.VALID:
        logger.info(f"send_sale_to_laboutik -> ligne pas encore VALID ({ligne_article.get_status_display()}), retry court")
        try:
            raise self.retry(countdown=3)
        except MaxRetriesExceededError:
            logger.error(f"send_sale_to_laboutik : ligne {ligne_article_pk} jamais passee VALID apres retries — abandon")
            return False

    # La charge utile lit le moyen dans le règlement de la vente
    # (`LigneArticleSerializer`). Une vente pas encore réglée n'a pas encore son
    # règlement : c'est un encaissement en échec (BaseBillet/signals.py le laisse en
    # attente, à rejouer). On ne poste RIEN : la tâche se relance, avec une attente
    # croissante plafonnée (3^essais, au plus MAX_RETRY_TIME), puis abandonne et le
    # journalise. Une ligne héritée, sans vente, part telle quelle (ses propres champs).
    # / The payload reads the method from the sale's payment. An unsettled sale (failed
    # settlement) is not posted: the task retries with a growing capped delay, then
    # gives up and logs it. A legacy line without a sale is sent as is.
    vente_de_la_ligne = ligne_article.vente

    # Import local : ce module est chargé par les signaux de BaseBillet, avant que le
    # module des ventes soit prêt (cycle d'imports).
    # / Local import: this module loads with BaseBillet's signals (import cycle).
    from BaseBillet.models_vente import Vente

    # Une vente ANNULÉE (Stripe a dit « non ») ne sera jamais réglée : relancer ne
    # servirait à rien. Abandon tout de suite. Une ligne VALIDÉE dans une vente annulée
    # n'est pas normale : un avertissement au journal.
    # / A CANCELLED sale will never be settled: give up at once; a VALID line in a
    # cancelled sale is not normal: a warning.
    vente_annulee = (
        vente_de_la_ligne is not None
        and vente_de_la_ligne.statut == Vente.Statut.ANNULEE
    )
    if vente_annulee:
        logger.warning(
            f"send_sale_to_laboutik : ligne {ligne_article_pk} validée, mais sa vente "
            f"{vente_de_la_ligne.uuid} est annulée — rien n'est envoyé à LaBoutik"
        )
        return False

    vente_pas_encore_reglee = (
        vente_de_la_ligne is not None
        and vente_de_la_ligne.statut != Vente.Statut.REGLEE
    )
    if vente_pas_encore_reglee:
        attente_avant_le_prochain_essai = min(3 ** self.request.retries, MAX_RETRY_TIME)
        logger.info(
            f"send_sale_to_laboutik -> vente {vente_de_la_ligne.uuid} pas encore réglée "
            f"({vente_de_la_ligne.statut}), nouvel essai dans {attente_avant_le_prochain_essai} s"
        )
        try:
            raise self.retry(countdown=attente_avant_le_prochain_essai)
        except MaxRetriesExceededError:
            logger.error(
                f"send_sale_to_laboutik : ligne {ligne_article_pk}, vente "
                f"{vente_de_la_ligne.uuid} jamais réglée après les essais — abandon, "
                f"rien n'est envoyé à LaBoutik"
            )
            return False

    serialized_ligne_article = LigneArticleSerializer(ligne_article).data
    json_data = json.dumps(serialized_ligne_article, cls=DjangoJSONEncoder)

    url = f"{config.server_cashless}/api/salefromlespass"
    try:
        logger.info(f"start celery_post_request to {url}")
        response = requests.post(
            url,
            headers={
                "Authorization": f"Api-Key {config.key_cashless}",
                "Content-type": "application/json",
            },
            data=json_data,
            verify=bool(not settings.DEBUG),
            timeout=(5, 10),
        )
        if response.status_code == 200:
            logger.info("sended_to_laboutik = True")
            ligne_article.sended_to_laboutik = True
            ligne_article.save()
            return True
        elif response.status_code == 429 or 500 <= response.status_code < 600:
            logger.warning(f"LaBoutik a répondu {response.status_code} pour {url}")
            retry_delay = min(3 ** self.request.retries, MAX_RETRY_TIME)
            raise self.retry(countdown=retry_delay)
        elif response.status_code == 404:
            logger.error(f"LaBoutik 404 pour {url} — endpoint introuvable")
            return False
        else:
            logger.error(f"LaBoutik a répondu {response.status_code} pour {url} — abandon (pas de retry)")
            return False

    except MaxRetriesExceededError:
        logger.error(f"send_sale_to_laboutik abandonnée après {self.request.retries} retries pour {url}")
        return False
    except requests.exceptions.RequestException as exc:
        logger.error(f"Erreur réseau lors de l’envoi à {url}: {exc}")
        retry_delay = min(3 ** self.request.retries, MAX_RETRY_TIME)
        raise self.retry(exc=exc, countdown=retry_delay)


def create_ticket_pdf(ticket: Ticket):
    # logger_weasy = logging.getLogger("weasyprint")
    # logger_weasy.addHandler(logging.NullHandler())
    # logger_weasy.setLevel(50)  # Only show errors, use 50
    # PROGRESS_LOGGER = logging.getLogger('weasyprint.progress')
    # PROGRESS_LOGGER.addHandler(logging.NullHandler())
    # PROGRESS_LOGGER.setLevel(50)  # Only show errors, use 50

    # Pour faire le qrcode
    qr = segno.make(f"{ticket.qrcode()}", micro=False)
    buffer_svg = BytesIO()
    qr.save(buffer_svg, kind='svg', scale=4.6)

    config = Configuration.get_solo()
    activate(config.language)

    context = {
        'ticket': ticket,
        'config': config,
        'img_svg': buffer_svg.getvalue().decode('utf-8'),
    }

    template_name = 'ticket/ticket.html'
    # template_name = 'ticket/ticket_V2.html'

    # template_name = 'ticket/example_flight_ticket.html'
    font_config = FontConfiguration()
    template = get_template(template_name)
    html = template.render(context)

    css = CSS(string=
              '''
                @font-face {
                  font-family: Libre Barcode;
                  src: url(file:///DjangoFiles/ApiBillet/templates/ticket/librebarcode128-regular.ttf);
                }
                @font-face {
                  font-family: Barlow Condensed;
                  src: url(file:///DjangoFiles/ApiBillet/templates/ticket/barlowcondensed-regular.otf)
                }
                @font-face {
                  font-family: Barlow Condensed;
                  font-weight: 300;
                  src: url(file:///DjangoFiles/ApiBillet/templates/ticket/barlowcondensed-light.otf);
                }
                @font-face {
                  font-family: Barlow Condensed;
                  font-weight: 700;
                  src: url(file:///DjangoFiles/ApiBillet/templates/ticket/barlowcondensed-bold.otf);
                }
              ''',
              font_config=font_config)

    pdf_binary = HTML(string=html).write_pdf(
        stylesheets=[css],
        font_config=font_config,
    )

    return pdf_binary


@app.task
def redirect_post_webhook_stripe_from_public(url, data):
    headers = {"Content-type": "application/json"}
    redirect_to_tenant = requests.request(
        "POST",
        f"{url}",
        headers={"Content-type": "application/json"},
        data=json.dumps(data),
    )
    logger.info(redirect_to_tenant.content)


@app.task
def contact_mailer(sender, subject, message):
    """
    Envoie le message du formulaire de contact au lieu, avec une copie à `sender`.
    `sender` DOIT être l'adresse du compte connecté (request.user.email), jamais
    une adresse saisie : un robot y mettait l'adresse de sa cible, et TiBillet lui
    envoyait du spam à notre nom (incident du 2026-11-10).
    / Sends the contact form message to the venue, with a copy to `sender`.
    `sender` MUST be the logged-in account's address (request.user.email), never
    a typed address: a bot typed its target's address there, and TiBillet
    spammed it in our name (incident of 2026-11-10).
    """
    configuration = Configuration.get_solo()
    mail = CeleryMailerClass(
        email=[sender, configuration.email],
        title=subject,
        text=message,
        # Le lieu répond au visiteur, pas à sa propre adresse.
        # / The venue replies to the visitor, not to its own address.
        reply_to=[sender],
        template='emails/contact_email.html',
        context={
            "organisation": configuration.organisation,
            "sender": sender,
            "subject": subject,
            "message": message,
        }
    )
    mail.send()
    logger.info(f"mail.sended : {mail.sended}")


def forge_connexion_url(user, base_url):
    User = get_user_model()

    signer = TimestampSigner()
    token = urlsafe_base64_encode(signer.sign(f"{user.pk}").encode('utf8'))

    ### VERIFICATION SIGNATURE AVANT D'ENVOYER
    user_pk = signer.unsign(urlsafe_base64_decode(token).decode('utf8'), max_age=(3600 * 72))  # 3 jours
    designed_user = User.objects.get(pk=user_pk)
    assert user == designed_user

    connexion_url = f"{base_url}/emailconfirmation/{token}"
    return connexion_url

@app.task(bind=True, autoretry_for=(smtplib.SMTPException, smtplib.SMTPServerDisconnected, smtplib.SMTPAuthenticationError, ConnectionError, TimeoutError), retry_backoff=True, retry_backoff_max=600, retry_jitter=True, max_retries=6)
def connexion_celery_mailer(self, user_email,
                            base_url,
                            title=None,
                            template=None,
                            next_url=None,):
    """
    :param title: Sujet de l'email
    :type user_email: str
    :type url: str
    :type tenant_name: str
    """
    # Jamais l'adresse entiere dans les logs : seul le domaine sert au diagnostic.
    # / Never the full address in logs: only the domain helps the diagnosis.
    domaine_de_l_email = str(user_email).split("@")[-1]
    logger.info(f'WORKDER CELERY app.task connexion_celery_mailer : adresse @{domaine_de_l_email}')
    User = get_user_model()
    user = User.objects.get(email=user_email)
    connexion_url = forge_connexion_url(user, base_url)
    if next_url:
        logger.info(f"next_url : {next_url}")
        connexion_url += f"?next={next_url}"


    logger.info(f"connexion_celery_mailer -> connection.tenant.schema_name : {connection.tenant.schema_name}")
    # JAMAIS le lien de connexion dans les logs hors DEBUG : son jeton ouvre le compte
    # pendant 72 h, et les logs restent un an dans la supervision. Il est loggé plus bas,
    # sous `if settings.DEBUG`, pour le dev.
    # / NEVER the login link in logs outside DEBUG: its token opens the account for 72 h.

    config = Configuration.get_solo()
    activate(config.language)
    organisation = config.organisation

    # Premier mail ou config non renseignée, on mets TiBIllet
    if not organisation:
        organisation = "TiBillet"


    logger.info(f'connection.tenant.schema_name != "public" : {connection.tenant.schema_name}')
    logger.info(f'    {organisation}')

    # Internal SMTP and html template
    if title is None:
        title = f"{organisation} : Confirmez votre email"  # celery ne prend pas la traduction
    if template is None:
        template = 'emails/connexion.html'

    logger.info(f'    title : {title}')
    if settings.DEBUG:
        logger.info(f"{connexion_url}")

    try:
        mail = CeleryMailerClass(
            user.email,
            title,
            template=template,
            context={
                'organisation': organisation,
                'connexion_url': connexion_url,
                'base_url': base_url,
            },
        )
        try:
            mail.send()
            logger.info(f"mail.sent: {mail.sended}")

        except smtplib.SMTPRecipientsRefused as e:
            logger.error(f"ERROR {timezone.now()} Erreur envoie de mail pour connexion user {uuid_court(user.pk)} : {e}")
            logger.error(f"mail.sent: {mail.sended}")
            User = get_user_model()
            # ATTENTION : Jamais de user.save() dans celery : s'il ya un traitement en cours dans Django, ça va ecraser l'objet.
            User.objects.filter(pk=user.pk).update(is_active=False, email_error=True)

    except Exception as e:
        logger.error(f"{timezone.now()} Erreur envoie de mail pour connexion user {uuid_court(user.pk)} : {e}")
        raise Exception


@app.task(autoretry_for=(smtplib.SMTPException, ConnectionError, TimeoutError), retry_backoff=True,
          retry_backoff_max=60, retry_jitter=True, max_retries=2)
def code_de_connexion_celery_mailer(email, code, langue):
    """
    Envoie le mail qui contient le code de connexion à 6 chiffres.
    / Sends the email holding the 6-digit login code.

    LOCALISATION : BaseBillet/tasks.py

    FLUX : AuthBillet/connexion_par_code.py::envoyer_un_code_de_connexion
    appelle `.delay()` DANS `tenant_context(lieu)`. La tâche tourne donc sur le
    schéma du lieu (TenantAwareCeleryApp) : `Configuration.get_solo()` donne le
    nom du lieu, qui est écrit dans le mail.
    / Called with .delay() inside tenant_context(venue): the task runs on the
    venue schema, so the email carries the venue name.

    Nouvelles tentatives courtes (2 au plus, 60 s au plus entre deux) : le code
    expire au bout de 10 minutes. Des tentatives plus longues livreraient un
    code déjà mort.
    / Short retries: the code expires after 10 minutes.

    Le code n'est jamais écrit dans le journal ici.
    / The code is never logged here.

    :param email: adresse du destinataire, déjà normalisée / recipient email
    :param code: code en clair à 6 chiffres / cleartext code
    :param langue: langue de la personne (get_language() de la requête) / user language
    """
    # Celery n'a pas de LocaleMiddleware : sans activate(), le sujet part en anglais.
    # / No LocaleMiddleware in Celery: without activate() the subject is English.
    activate(langue)

    config = Configuration.get_solo()
    mail_est_parti = envoyer_email_otp(
        email,
        code,
        libelle_action=_("Connexion"),
        nom_organisation=config.organisation,
    )

    if not mail_est_parti:
        # Jamais l'adresse entiere dans les logs : seul le domaine sert au diagnostic.
        # / Never the full address in logs: only the domain helps the diagnosis.
        domaine_de_l_email = str(email).split("@")[-1]
        logger.error(f"code_de_connexion_celery_mailer : mail du code de connexion NON envoyé à @{domaine_de_l_email}")


# NOTE 2026-05-16 : les tasks `new_tenant_mailer` et
# `new_tenant_after_stripe_mailer` ont ete SUPPRIMEES.
# Elles servaient au flow legacy `/tenant/new/` (creation de tenant via
# magic-link mail + notif superadmin post-Stripe), remplace par l'app
# `onboard/` (wizard OTP + SSO magic-link + mail "espace pret").
# Cf. `TECH_DOC/SESSIONS/ONBOARD/03-session-recap.md`.
# / Removed: legacy tenant-creation mail tasks. Replaced by `onboard/`.




@app.task
def send_email_generique(context: dict = None, email: str = None, attached_files: dict = None):
    template_name = "emails/email_generique.html"
    try:
        mail = CeleryMailerClass(
            email,
            f"{context.get('title')}",
            template=template_name,
            context=context,
            attached_files=attached_files,
        )
        mail.send()
        logger.info(f"    send_email_generique : mail.sended : {mail.sended}")

    except smtplib.SMTPRecipientsRefused as e:
        logger.error(
            f"ERROR {timezone.now()} Erreur mail SMTPRecipientsRefused pour send_email_generique : {e}")


@app.task
def ticket_celery_mailer(reservation_uuid: str):
    logger.info(f'      WORKDER CELERY app.task ticket_celery_mailer : {reservation_uuid}')
    config = Configuration.get_solo()
    activate(config.language)

    reservation = None
    resa_try = 0
    while reservation is None and resa_try < 10:
        try :
            logger.info(f"ticket_celery_mailer -> reservation_uuid : {reservation_uuid}")
            reservation = Reservation.objects.get(pk=reservation_uuid)
        except Reservation.DoesNotExist:
            resa_try += 1
            sleep(1)

    domain = connection.tenant.get_primary_domain().domain
    # L'image de l'événement s'affiche dans le mail. Pas d'image : pas de bloc image.
    # Le logo du lieu vient du contexte commun des mails (contexte_commun_des_mails).
    # / The event image is shown; the venue logo comes from the common email context.
    # Sans image principale, la 1re image de la galerie de l'événement est utilisée.
    # / Without a main image, the event's first gallery image is used.
    image_url_event = ""
    if reservation.event:
        image_de_l_evenement = reservation.event.image_de_l_evenement_ou_de_sa_galerie()
        if image_de_l_evenement:
            image_url_event = f"https://{domain}{image_de_l_evenement.med.url}"

    if not reservation.to_mail:
        reservation.status = Reservation.PAID_NOMAIL
        reservation.save()
        logger.info(f"CELERY mail reservation.to_mail : {reservation.to_mail}. On passe en PAID_NOMAIL")

    else:
        attached_files = {}
        for ticket in reservation.tickets.filter(status=Ticket.NOT_SCANNED):
            attached_files[ticket.pdf_filename()] = create_ticket_pdf(ticket)

        try:
            mail = CeleryMailerClass(
                reservation.user_commande.email,
                f"Votre reservation pour {config.organisation}",
                template='emails/buy_confirmation.html',
                context={
                    'custom_confirmation_message': clean_html(reservation.event.custom_confirmation_message) if reservation.event.custom_confirmation_message else None,
                    'reservation': reservation,
                    'event': reservation.event,
                    # L'heure de l'événement dans le fuseau du lieu, pas en UTC.
                    # / The event time in the venue's timezone, not UTC.
                    'date_de_l_evenement': timezone.localtime(reservation.event.datetime, config.get_tzinfo()),
                    'nombre_de_billets_joints': len(attached_files),
                    'image_url_event': image_url_event,
                    'url_de_mon_espace': f"https://{domain}/my_account/",
                    'url_de_l_evenement': f"https://{domain}/event/{reservation.event.slug}/",
                },
                attached_files=attached_files,
            )
            try:
                mail.send()
                logger.info(f"mail.sended : {mail.sended}")

                if mail.sended:
                    logger.info("reservation.mail_send & reservation.status = Reservation.VALID & reservation.save()")
                    reservation.mail_send = True
                    reservation.status = Reservation.VALID
                    reservation.save()

            except smtplib.SMTPRecipientsRefused as e:

                logger.error(
                    f"ERROR {timezone.now()} Erreur mail SMTPRecipientsRefused pour reservation {reservation} : {e}")
                logger.error(f"mail.sended : {mail.sended}")
                reservation.mail_send = False
                reservation.mail_error = True

                reservation.status = Reservation.PAID_ERROR
                reservation.save()


        except Exception as e:
            logger.error(f"{timezone.now()} Erreur envoie de mail pour reservation {uuid_court(reservation.pk)} : {e}")
            raise Exception


@app.task
def webhook_reservation(reservation_pk):
    logger.info(f"webhook_reservation : {reservation_pk}")
    webhooks = Webhook.objects.filter(event=Webhook.RESERVATION_V, active=True)
    if webhooks.exists():
        reservation = Reservation.objects.get(pk=reservation_pk)
        json = {
            "object": "reservation",
            "uuid": f"{reservation.uuid}",
            "state": f"{reservation.status}",
            "datetime": f"{reservation.datetime}",
        }

        for webhook in webhooks:
            logger.info(f"webhook_reservation : {webhook.url}")
            try:
                response = requests.request("POST", webhook.url, data=json, timeout=2, verify=bool(not settings.DEBUG))
                webhook.last_response = f"{timezone.now()} - status code {response.status_code} - {response.content}"
                if not response.ok:
                    logger.error(f"webhook_reservation ERROR : {reservation_pk} {timezone.now()} {response.content}")
                    webhook.active = False
            except Exception as e:
                logger.error(f"webhook_reservation ERROR : {reservation_pk} {timezone.now()} {e}")
                webhook.last_response = f"{timezone.now()} - {e}"
                webhook.active = False
            webhook.save()


@app.task
def webhook_membership(membership_pk):
    logger.info(f"webhook_membership : {membership_pk}")
    # On lance tous les webhook ou juste un seul ?
    webhooks = Webhook.objects.filter(event=Webhook.MEMBERSHIP_V, active=True)
    if webhooks.exists():
        membership = Membership.objects.get(pk=membership_pk)
        data_sended = json.dumps(MembershipSerializer(membership).data, cls=DjangoJSONEncoder)

        for webhook in webhooks:
            logger.info(f"webhook_membership : {webhook.url}")
            try:
                response = requests.request("POST", webhook.url, data=data_sended, timeout=2,
                                            headers={"Content-type": "application/json"},
                                            verify=bool(not settings.DEBUG))
                logger.debug(f"webhook_membership response : {response.content}")
                webhook.last_response = f"{timezone.now()} - status code {response.status_code} - {response.content}"
                if not response.ok:
                    logger.error(f"webhook_membership ERROR : {membership_pk} {timezone.now()} {response.content}")
                    webhook.active = False
            except Exception as e:
                logger.error(f"webhook_membership ERROR : {membership_pk} {timezone.now()} {e}")
                webhook.last_response = f"{timezone.now()} - {e}"
                webhook.active = False
            webhook.save()


@app.task
def send_to_brevo(membership_pk):
    brevo_config = BrevoConfig.get_solo()
    if brevo_config.api_key:
        try:
            # Excpet avec nouvel essaie 3 secondes plus tard.
            # Lorsque c'est créé par l'admin, le trigger se lance avant que l'objet se soit save en db.
            membership = Membership.objects.get(pk=membership_pk)
        except Membership.DoesNotExist:
            time.sleep(2)
            membership = Membership.objects.get(pk=membership_pk)

        import sib_api_v3_sdk
        from sib_api_v3_sdk.rest import ApiException
        configuration = sib_api_v3_sdk.Configuration()
        configuration.api_key['api-key'] = brevo_config.get_api_key()
        api_instance = sib_api_v3_sdk.ContactsApi(sib_api_v3_sdk.ApiClient(configuration))

        try:
            # First, check if the contact already exists
            api_instance.get_contact_info(membership.user.email)
            logger.info(f"Contact of user {uuid_court(membership.user.pk)} already exists in Brevo")
            brevo_config.last_log = f"Contact already exists: {membership.user.email}"
            # update_fields : un save() complet réécrirait brevo_folder_id (app openbadge)
            # avec la valeur lue avant que la tâche des badges ne crée le dossier.
            # / update_fields: a full save would overwrite brevo_folder_id.
            brevo_config.save(update_fields=["last_log"])
            return  # Exit as there's nothing more to do

        except ApiException as e:
            # If we get a 404, the contact doesn't exist, which is what we want
            if e.status == 404:
                # Contact doesn't exist, create it
                create_contact = sib_api_v3_sdk.CreateContact(email=membership.user.email)
                api_response = api_instance.create_contact(create_contact)
                brevo_config.last_log = f"Contact created: {api_response}"
                # Même raison que plus haut : update_fields protège brevo_folder_id.
                # / Same reason as above: update_fields protects brevo_folder_id.
                brevo_config.save(update_fields=["last_log"])
            else:
                # Un 401 : Brevo refuse la clé API du lieu. Seul l'admin du lieu peut
                # régler ça : le récap du matin le lui dira (app alertes).
                # Le raise reste : Sentry doit voir l'erreur.
                # Jamais l'e-mail de l'adhérent dans le détail : seulement la réponse de Brevo.
                # / A 401: Brevo refuses the key. The morning recap tells the admin.
                # The raise stays for Sentry. Never the member's e-mail in the detail.
                if e.status == 401:
                    signaler_aux_admins(
                        code=CodeAlerte.BREVO_CLE_REFUSEE,
                        detail=f"{e.status} {e.reason} — {e.body}",
                        lien="/admin/BaseBillet/brevoconfig/",
                    )
                # Any other API exception should be handled as an error
                logger.error(f"send_to_brevo ERROR : {e}")
                raise e


@app.task
def send_to_ghost_email(email, name=None, etiquettes_en_plus=None):
    """
    Inscrit un email à la lettre d'information Ghost du lieu.
    / Subscribes an email to the venue's Ghost newsletter.

    etiquettes_en_plus : étiquettes Ghost ajoutées à celles par défaut (« TiBillet »,
    « import <date> »). Exemple : ["Bénévolat"] depuis le planning des bénévoles
    (booking/views_benevolat.py). Un membre qui existe déjà reçoit les étiquettes
    qui lui manquent ; sans etiquettes_en_plus, un membre existant n'est pas touché.
    / Extra Ghost labels. An existing member gets the missing ones.
    """
    etiquettes_en_plus = etiquettes_en_plus or []
    # Jamais l'adresse entiere dans les logs : seul le domaine sert au diagnostic.
    # / Never the full address in logs: only the domain helps the diagnosis.
    domaine_de_l_email = str(email).split("@")[-1]
    ghost_config = GhostConfig.get_solo()
    ghost_url = ghost_config.ghost_url
    ghost_key = ghost_config.get_api_key()

    if ghost_url and ghost_key:

        ###################################
        ## Génération du token JWT
        ###################################

        # Split the key into ID and SECRET
        id, secret = ghost_key.split(':')

        # Prepare header and payload
        iat = int(datetime.datetime.now().timestamp())

        header = {'alg': 'HS256', 'typ': 'JWT', 'kid': id}
        payload = {
            'iat': iat,
            'exp': iat + 5 * 60,
            'aud': '/admin/'
        }

        # Create the token (including decoding secret)
        token = jwt.encode(payload, bytes.fromhex(secret), algorithm='HS256', headers=header)
        logger.debug(f"JWT token: " + token)

        ###################################
        ## Appels de l'API Ghost
        ###################################

        # Définir les critères de filtrage
        filter = {
            "filter": f"email:{email}"
        }
        headers = {'Authorization': f'Ghost {token}'}

        # Récupérer la liste des membres de l'instance Ghost
        response = requests.get(ghost_url + "/ghost/api/admin/members/", params=filter, headers=headers, timeout=10)

        # Vérifier que la réponse de l'API est valide
        if response.ok:
            # Décoder la réponse JSON
            j = response.json()
            members = j['members']

            # Si aucun membre n'a été trouvé avec l'adresse e-mail spécifiée
            if len(members) == 0:
                # Définir les informations du nouveau membre
                member_data = {
                    "members": [
                        {
                            "email": email,
                            "name": name if name else "",
                            "labels": ["TiBillet", f"import {timezone.now().strftime('%d/%m/%Y')}"] + etiquettes_en_plus
                        }
                    ]
                }

                # Ajouter le nouveau membre à l'instance Ghost
                response = requests.post(ghost_url + "/ghost/api/admin/members/", json=member_data, headers=headers,
                                         timeout=10)

                # Vérifier que la réponse de l'API est valide
                if response.status_code == 201:
                    # Décoder la réponse JSON
                    j = response.json()
                    members = j['members']
                    # Pas la reponse de Ghost : elle contient l'e-mail et le nom du membre.
                    # / Not Ghost's answer: it holds the member's email and name.
                    logger.info(f"Le nouveau membre @{domaine_de_l_email} a été créé avec succès dans Ghost")
                elif response.status_code == 422 and 'Member already exists' in response.text:
                    # Idempotent case: member already exists in Ghost, treat as success
                    logger.info(f"Le membre @{domaine_de_l_email} existe déjà (détection via 422), aucune action nécessaire.")
                else:
                    logger.warning(
                        f"Erreur lors de la création du nouveau membre Ghost : "
                        f"status={response.status_code}, email=@{domaine_de_l_email}, "
                        f"response={response.text[:500] if response.text else '(vide)'}"
                    )
            else:
                # Afficher la liste des membres
                logger.info(f"Le membre @{domaine_de_l_email} existe déja dans Ghost")

                # Membre existant : on lui ajoute les étiquettes demandées qu'il n'a pas.
                # Ghost remplace la liste entière : on renvoie ses étiquettes + les manquantes.
                # / Existing member: add the missing requested labels (Ghost replaces the list).
                membre_existant = members[0]
                etiquettes_du_membre = [etiquette["name"] for etiquette in membre_existant.get("labels", [])]
                etiquettes_manquantes = [
                    etiquette for etiquette in etiquettes_en_plus if etiquette not in etiquettes_du_membre
                ]
                if etiquettes_manquantes:
                    member_data = {"members": [{"labels": etiquettes_du_membre + etiquettes_manquantes}]}
                    response = requests.put(
                        ghost_url + f"/ghost/api/admin/members/{membre_existant['id']}/",
                        json=member_data, headers=headers, timeout=10,
                    )
                    if not response.ok:
                        logger.warning(
                            f"Ghost : ajout des étiquettes {etiquettes_manquantes} refusé pour @{domaine_de_l_email} : "
                            f"status={response.status_code}"
                        )
        else:
            logger.error(
                f"Erreur lors de la récupération des membres Ghost : "
                f"status={response.status_code}, url={ghost_url}, email=@{domaine_de_l_email}, "
                f"response={response.text[:500] if response.text else '(vide)'}"
            )

        # On met à jour les logs pour debug
        try:
            if response is not None and response.status_code == 422 and 'Member already exists' in response.text:
                # Ne pas enregistrer le message d'erreur complet pour un doublon, message explicite et bénin
                ghost_config.ghost_last_log = f"{timezone.now()} : Membre déjà existant (aucune action nécessaire)."
            else:
                ghost_config.ghost_last_log = f"{timezone.now()} : {response.text}"
            ghost_config.save()
        except Exception as e:
            logger.error(f"Erreur lors de la mise à jour du log : {e}")
    else:
        logger.warning(
            f"send_to_ghost_email : ghost_url or ghost_key is empty on {connection.tenant.get_primary_domain()}")


@app.task
def send_to_ghost(membership_pk):
    ghost_config = GhostConfig.get_solo()
    ghost_url = ghost_config.ghost_url
    ghost_key = ghost_config.get_api_key()

    if ghost_url and ghost_key:
        try:
            # Excpet avec nouvel essaie 3 secondes plus tard.
            # Lorsque c'est créé par l'admin, le trigger se lance avant que l'objet se soit save en db.
            membership = Membership.objects.get(pk=membership_pk)
        except Membership.DoesNotExist:
            time.sleep(2)
            membership = Membership.objects.get(pk=membership_pk)

        # Email du compte :
        user = membership.user
        email = user.email
        first_name = membership.first_name.capitalize() if membership.first_name else ""
        last_name = membership.last_name.capitalize() if membership.last_name else ""
        name = f"{first_name} {last_name}".strip()
        send_to_ghost_email(email, name)


@app.task
def membership_renewal_reminder():
    """
    Envoie d'un mail de renouvellement si l'adhésion arrive a expiration le lendemain
    """
    # On saute les emplacements vides (`WAITING_CONFIG`) : ils n'ont aucune adhésion,
    # et leur schéma peut être vide ou en cours de migration par `cron_morning`.
    # / Skip the empty WAITING_CONFIG slots: no membership, schema maybe not migrated.
    lieux_a_relancer = (
        get_tenant_model().objects.exclude(schema_name='public')
        .exclude(categorie=Client.WAITING_CONFIG)
    )
    for tenant in lieux_a_relancer:
        # Un lieu en erreur est journalisé et n'empêche pas les rappels des lieux suivants.
        # / A failing venue is logged and does not stop the next venues' reminders.
        try:
            with tenant_context(tenant):
                memberships = Membership.objects.filter(deadline__gte=timezone.now(),
                                                        deadline__lte=timezone.now() + timezone.timedelta(days=1),
                                                        price__recurring_payment=False, # on ne prend pas les adhésions avec paiement récurents
                                                        )

                if memberships.exists():
                    count = memberships.count()
                    progress = 0
                    logger.info(f"membership_renewal_reminder : {count} memberships to renew - tenant :{tenant.schema_name}")

                    for membership in memberships:
                        progress += 1
                        logger.info(f'    progress : {progress}/{count}')

                        config = Configuration.get_solo()
                        user = membership.user
                        if not user:
                            logger.warning(f"membership_renewal_reminder : membership {membership.pk} has no user. Skipping.")
                            continue
                        email = user.email

                        context = {
                            'title': _(f"Votre adhésion au collectif {config.organisation} arrive à expiration"),
                            'membership': membership,
                            'renewal_url': f"https://{tenant.get_primary_domain().domain}/memberships/"
                        }

                        # On ne sort JAMAIS de la boucle ici : chaque adhérent doit recevoir
                        # sa relance. Une erreur sur un email ne bloque pas les suivants.
                        # / Never return inside this loop: every member must get their
                        # reminder. One failed email must not block the others.
                        try:
                            mail = CeleryMailerClass(
                                email,
                                f"{context.get('title')}",
                                template="emails/membership_renewal_reminder.html",
                                context=context,
                            )
                            mail.send()
                            logger.info(f"membership_renewal_reminder : mail.sended : {mail.sended}")
                        except Exception as e:
                            logger.error(
                                f"ERROR {timezone.now()} Erreur lors de l'envoi de membership_renewal_reminder à {email}: {e}")
        except Exception:
            logger.exception(
                f"membership_renewal_reminder : échec pour le lieu {tenant.schema_name}")


@app.task
def trigger_product_update_tasks(product_pk):
    """
    Previent LaBoutik V1 qu'un produit adhesion a change.
    / Tells LaBoutik V1 that a membership product changed.

    LOCALISATION : BaseBillet/tasks.py

    Lancee par le signal post_save de CHAQUE produit (BaseBillet/signals.py,
    trigger_product_update). Elle ne sert que si LaBoutik V1 est configure, et
    seulement pour une adhesion. Les verifications vont donc de la moins chere a
    la plus chere, et la tache sort des la premiere qui echoue :
    1. LaBoutik V1 configure ? (lecture de la configuration, sans reseau)
    2. le produit existe ? (boucle courte, voir plus bas)
    3. c'est une adhesion ?
    4. LaBoutik V1 repond ? (check_serveur_cashless : appel reseau)
    / Checks go from cheapest to most expensive; the task exits at the first failure.
    """
    # 1. LaBoutik V1 configure ? Sans adresse ni cle, il n'y a personne a
    # prevenir : on sort tout de suite, sans occuper le processus Celery.
    # / 1. LaBoutik V1 set up? Otherwise there is nobody to tell: exit at once.
    config = Configuration.get_solo()
    laboutik_v1_est_configure = bool(config.server_cashless and config.key_cashless)
    if not laboutik_v1_est_configure:
        return

    # 2. Le produit. La tache part au post_save : le save() qui l'a lancee peut ne
    # pas etre encore visible (transaction pas encore validee). On le cherche
    # plusieurs fois, avec une courte pause entre deux essais (au plus 1 s).
    # Toujours introuvable : il a ete supprime (tests, suppression rapide dans
    # l'admin), il n'y a rien a notifier — log info, pas une ERROR.
    # / 2. The product may not be visible yet: short retry loop (1 s max).
    #   Still missing: deleted, nothing to notify.
    nombre_d_essais = 10
    pause_entre_deux_essais_en_secondes = 0.1
    product = None
    for numero_de_l_essai in range(nombre_d_essais):
        product = Product.objects.filter(pk=product_pk).first()
        if product is not None:
            break
        if numero_de_l_essai < nombre_d_essais - 1:
            time.sleep(pause_entre_deux_essais_en_secondes)
    if product is None:
        logger.info(
            f"trigger_product_update_tasks : produit {product_pk} introuvable, rien a notifier")
        return

    # 3. et 4. On prévient LaBoutik qu'un produit adhésion a changé, s'il répond.
    # / 3. and 4. Tell LaBoutik a membership product changed, if it answers.
    if product.categorie_article in [Product.ADHESION]:
        if config.check_serveur_cashless():
            send_to_laboutik = requests.post(
                f'{config.server_cashless}/api/trigger_product_update',
                headers={
                    'Authorization': f'Api-Key {config.key_cashless}',
                    'Origin': config.domain(),
                },
                data={"product_pk": product.pk},
                timeout=10,
                verify=bool(not settings.DEBUG),
            )
            logger.info(f"    send_to_laboutik : {send_to_laboutik.status_code} {send_to_laboutik.text}")


@app.task
def refill_from_lespass_to_user_wallet_from_ticket_scanned(ticket_pk):
    time.sleep(1)  # wait for trigger pre_save
    ticket = Ticket.objects.get(pk=ticket_pk, status__in=[Ticket.NOT_SCANNED, Ticket.SCANNED])
    metadata = ticket.metadata if ticket.metadata else {}

    if metadata.get('rewarded_from_ticket_scanned'):
        logger.info("    TASKS TICKET SCANNED -> Fedow reward already sent for this ticket, skipping")
        return "Fedow reward already sent for this ticket"

    metadata['rewarded_from_ticket_scanned'] = {
        "sent_at": timezone.now().isoformat()
    }

    try:
        price: Price = ticket.pricesold.price

        if price.reward_on_ticket_scanned and price.fedow_reward_asset and price.fedow_reward_amount:
            fedowAPI = FedowAPI()
            asset = price.fedow_reward_asset
            float_amount = price.fedow_reward_amount
            amount = int(dround(float_amount) * 100)
            user = ticket.reservation.user_commande


            from fedow_connect.models import FedowConfig
            if FedowConfig.get_solo().can_fedow():
                logger.info("    TASKS TICKET SCANNED -> Fedow reward enabled: sending tokens to user wallet")
                reward_tx = fedowAPI.transaction.refill_from_lespass_to_user_wallet(
                    user=user,
                    amount=amount,
                    asset=asset,
                    metadata=metadata,
                )

                # Mise à jour du dict local metadata avec les détails de la transaction
                # Update local metadata dict with transaction details
                # On utilise la variable locale "metadata" (pas ticket.metadata directement)
                # car ticket.metadata peut être None en base — cf. JSONField(null=True)
                # We use the local "metadata" variable (not ticket.metadata directly)
                # because ticket.metadata can be None in DB — see JSONField(null=True)
                metadata["rewarded_from_ticket_scanned"] = {
                    "transaction_uuid": str(reward_tx.get("uuid")),
                    "hash": reward_tx.get("hash"),
                    "asset": str(asset.uuid),
                    "amount": int(amount),
                    "sent_at": timezone.now().isoformat(),
                }
                # On réaffecte ticket.metadata avec le dict local enrichi avant le save
                # We reassign ticket.metadata with the enriched local dict before saving
                ticket.metadata = metadata
                logger.info(f"    TASKS TICKET SCANNED -> Fedow reward sent: {ticket.metadata['rewarded_from_ticket_scanned']}")
                ticket.save(update_fields=["metadata"])

    except Exception as e:
        logger.error(f"refill_from_lespass_to_user_wallet_from_ticket_scanned error: {e}")

@app.task
def refill_from_lespass_to_user_wallet_from_price_solded(ligne_article_pk):
    time.sleep(1)  # wait for trigger pre_save
    ligne_article = LigneArticle.objects.get(pk=ligne_article_pk)

    try:
        product: Product = ligne_article.pricesold.productsold.product
        price: Price = ligne_article.pricesold.price

        if price.fedow_reward_enabled and price.fedow_reward_asset and price.fedow_reward_amount:
        # if getattr(price, "fedow_reward_enabled", False) and getattr(price, "fedow_reward_asset", None) and getattr(
        #         price, "fedow_reward_amount", None):
            fedowAPI = FedowAPI()
            asset = getattr(price, "fedow_reward_asset", None)
            float_amount = getattr(price, "fedow_reward_amount", None)
            amount = int(dround(float_amount) * 100)

            membership = ligne_article.membership
            if asset and amount and membership.user:
                from fedow_connect.models import FedowConfig
                if FedowConfig.get_solo().can_fedow():
                    logger.info("    TASK ADHESION PAID -> Fedow reward enabled: sending tokens to user wallet")

                    checkout_session_id_stripe, invoice_stripe_id = None, None # Restera None si adhésion réalisé depuis l'admin
                    if ligne_article.paiement_stripe :
                        checkout_session_id_stripe = ligne_article.paiement_stripe.checkout_session_id_stripe
                        invoice_stripe_id = ligne_article.paiement_stripe.invoice_stripe # on est peut être sur un renouvellement

                    metadata = {
                        "ligne_article_uuid": str(ligne_article.uuid),
                        "membership_uuid": str(membership.uuid),
                        "product_uuid": str(product.uuid),
                        "price_uuid": str(price.uuid),
                        "checkout_session_id_stripe": checkout_session_id_stripe,
                        "invoice_stripe_id" : invoice_stripe_id,
                        "reason": f"Membership reward for {product.name} - {price.name} : {float_amount} {asset.name} ",
                    }
                    # Prevent duplicate reward if metadata already present
                    already_sent = False
                    if ligne_article.metadata and isinstance(ligne_article.metadata, dict):
                        already_sent = bool(ligne_article.metadata.get("fedow_reward"))
                    if not already_sent:
                        reward_tx = fedowAPI.transaction.refill_from_lespass_to_user_wallet(
                            user=membership.user,
                            amount=amount,
                            asset=asset,
                            metadata=metadata,
                        )
                        # Link transaction to membership and payment for traceability
                        try:
                            from BaseBillet.models import FedowTransaction
                            fedow_tx = FedowTransaction.objects.get(pk=reward_tx.get("uuid"))
                            membership.fedow_transactions.add(fedow_tx)
                            if membership.stripe_paiement.exists():
                                membership.stripe_paiement.latest('last_action').fedow_transactions.add(fedow_tx)
                        except Exception as e:
                            logger.warning(f"Could not link Fedow reward transaction: {e}")
                        # Mark on ligne_article to avoid duplicates
                        try:
                            meta = ligne_article.metadata or {}
                            meta["fedow_reward"] = {
                                "transaction_uuid": str(reward_tx.get("uuid")),
                                "hash": reward_tx.get("hash"),
                                "asset": str(asset.uuid),
                                "amount": int(amount),
                                "sent_at": timezone.now().isoformat(),
                            }
                            ligne_article.metadata = meta
                            ligne_article.save(update_fields=["metadata"])
                        except Exception as e:
                            logger.warning(f"Could not save fedow_reward metadata on LigneArticle: {e}")
                    else:
                        logger.info("    TRIGGER_A ADHESION PAID -> Fedow reward already sent for this line, skipping")
            else:
                logger.info("    TRIGGER_A ADHESION PAID -> Fedow reward config incomplete or no user, skipping")
    except Exception as e:
        logger.error(f"Fedow reward error: {e}")


@app.task
def send_payment_success_admin(amount: int, payment_time_str: str, place: str, user_email: str):
    """
    Envoie un email à l'admin de l'instance pour confirmer la réception d'un paiement.
    """
    config = Configuration.get_solo()
    activate(config.language)
    tenant : Client = connection.tenant

    emails = sorted({
        e.strip().lower()
        for e in (
                [u.email for u in tenant.user_admin.all()] +
                [u.email for u in tenant.initiate_payment.all()]
        )
        if e and e.strip()
    })

    title = f"{config.organisation.capitalize()} - {str(dround(amount))}€ : " + _("Payment received.")
    # Variables sémantiques pour le template
    try:
        dt = datetime.datetime.strptime(payment_time_str, '%d/%m/%Y %H:%M')
        aware_dt = timezone.make_aware(dt, timezone.get_current_timezone())
        payment_time_iso = aware_dt.isoformat()
    except Exception:
        payment_time_iso = timezone.now().isoformat()

    currency_symbol = "€"
    context = {
        'title': title,
        'amount': amount,
        'payment_time': payment_time_str,
        'payment_time_iso': payment_time_iso,
        'place': place,
        'user_email': user_email,
        'organisation': config.organisation,
        'currency_symbol': currency_symbol,
    }
    mail = CeleryMailerClass(
        emails,
        title,
        template="emails/qrcode_scan_pay/payment_success_admin.html",
        context=context,
    )
    mail.send()
    return bool(mail.sended)


@app.task
def send_payment_success_user(user_email: str, amount: int, payment_time_str: str, place: str):
    """
    Envoie un email à l'utilisateur pour confirmer que son paiement est bien passé.
    """
    config = Configuration.get_solo()
    activate(config.language)

    title = f"{config.organisation.capitalize()} - {str(dround(amount))}€ : " + _("Your payment has been validated.")
    # Variables sémantiques pour le template
    try:
        dt = datetime.datetime.strptime(payment_time_str, '%d/%m/%Y %H:%M')
        aware_dt = timezone.make_aware(dt, timezone.get_current_timezone())
        payment_time_iso = aware_dt.isoformat()
    except Exception:
        payment_time_iso = timezone.now().isoformat()
    currency_symbol = "€"
    context = {
        'title': title,
        'amount': amount,
        'payment_time': payment_time_str,
        'payment_time_iso': payment_time_iso,
        'place': place,
        'organisation': config.organisation,
        'currency_symbol': currency_symbol,
    }
    mail = CeleryMailerClass(
        user_email,
        title,
        template="emails/qrcode_scan_pay/payment_success_user.html",
        context=context,
    )
    mail.send()
    return bool(mail.sended)


@app.task
def test_logger():
    logger.debug(f"{timezone.now()} debug")
    logger.info(f"{timezone.now()} info")
    logger.warning(f"{timezone.now()} warning")
    logger.error(f"{timezone.now()} error")


@app.task
def send_reservation_cancellation_user(reservation_uuid: str, montant_rembourse_en_centimes=None):
    """
    Envoie un email à l'utilisateur pour confirmer l'annulation de sa réservation.
    / Emails the user to confirm the cancellation of their reservation.

    LOCALISATION : BaseBillet/tasks.py

    `montant_rembourse_en_centimes` : ce que l'annulation a vraiment rendu (donné par
    l'appelant). S'il est positif, le mail annonce le remboursement et ce montant, même
    après le délai (l'admin peut rembourser après lui). Sinon, le texte et le montant
    dépendent de la date (can_refund).
    / The amount actually refunded; when positive, the mail announces it, whatever the date.
    """
    config = Configuration.get_solo()
    activate(config.language)

    try:
        reservation = Reservation.objects.get(pk=reservation_uuid)
    except Reservation.DoesNotExist:
        logger.error(f"send_reservation_cancellation_user: reservation {reservation_uuid} does not exist")
        return False

    title = f"{config.organisation.capitalize()} - " + _("Your reservation has been cancelled.")


    # Montant potentiel associé à ce ticket (indicatif)
    refund_amount = 0
    try:
        if reservation.can_refund():
            for ticket in reservation.tickets.all():
                refund_amount += ticket.paid()
    except Exception:
        refund_amount = None
    cancel_text = reservation.cancel_text()

    if montant_rembourse_en_centimes:
        refund_amount = Decimal(montant_rembourse_en_centimes) / 100
        cancel_text = reservation.texte_d_annulation_remboursee()

    currency_symbol = "€"
    context = {
        'title': title,
        'organisation': config.organisation,
        'reservation': reservation,
        'cancel_text': cancel_text,
        'refund_amount': refund_amount,
        'currency_symbol': currency_symbol,
    }

    mail = CeleryMailerClass(
        reservation.user_commande.email,
        title,
        template="emails/reservation_cancellation.html",
        context=context,
    )
    mail.send()
    return bool(mail.sended)


@app.task
def send_ticket_cancellation_user(ticket_uuid: str, montant_rembourse_en_centimes=None):
    """
    Envoie un email à l'utilisateur pour confirmer l'annulation d'un billet (ticket) individuel,
    avec indication sur le remboursement selon la politique en vigueur.
    / Emails the user to confirm a single ticket cancellation.

    LOCALISATION : BaseBillet/tasks.py

    `montant_rembourse_en_centimes` : voir send_reservation_cancellation_user.
    """
    config = Configuration.get_solo()
    activate(config.language)

    try:
        ticket = Ticket.objects.get(pk=ticket_uuid)
    except Ticket.DoesNotExist:
        logger.error(f"send_ticket_cancellation_user: ticket {ticket_uuid} does not exist")
        return False

    reservation = ticket.reservation

    title = f"{config.organisation.capitalize()} - " + _("Your ticket has been cancelled.")


    # Texte d'annulation (remboursement ou pas) réutilise la logique de réservation
    cancel_text = reservation.cancel_text()

    # Montant potentiel associé à ce ticket (indicatif)
    refund_amount = None
    try:
        if reservation.can_refund():
            refund_amount = ticket.paid()
    except Exception:
        refund_amount = None

    if montant_rembourse_en_centimes:
        refund_amount = Decimal(montant_rembourse_en_centimes) / 100
        cancel_text = reservation.texte_d_annulation_remboursee()

    currency_symbol = "€"
    context = {
        'title': title,
        'organisation': config.organisation,
        'ticket': ticket,
        'event': reservation.event,
        'event_datetime': reservation.event.datetime if reservation.event else None,
        'cancel_text': cancel_text,
        'refund_amount': refund_amount,
        'currency_symbol': currency_symbol,
    }

    mail = CeleryMailerClass(
        reservation.user_commande.email,
        title,
        template="emails/ticket_cancellation.html",
        context=context,
    )
    mail.send()
    return bool(mail.sended)


# ---------------------------------------------------------------------------
# LES MAILS IMMÉDIATS DE L'ÉQUIPE
# / THE TEAM'S IMMEDIATE MAILS
# Spec : TECH_DOC/SESSIONS/RECAP_QUOTIDIEN/CHANTIER-03-mails-immediats.md
#
# Un mail dès que la chose arrive : proposition d'évènement, adhésion, réservation,
# contribution. Le récap du matin les montre aussi, le lendemain.
# Le booléen de chaque mail est lu par l'APPELANT, avant de demander la tâche : une case
# décochée ne demande aucune tâche.
# / One mail as soon as it happens. The CALLER reads the boolean before requesting the task.
# ---------------------------------------------------------------------------


def envoyer_une_notification_aux_destinataires(
    titre, etiquette, texte, informations, texte_du_bouton, chemin_dans_l_admin
):
    """
    Envoie un mail immédiat aux destinataires de la page « Envoi des rapports ».
    Liste vide : aucun mail, aucun repli sur les admins.
    / Sends an immediate mail to the recipients of the mail settings page. Empty list:
    no mail, no fallback to the admins.

    LOCALISATION : BaseBillet/tasks.py

    Appelée par les quatre tâches ci-dessous, dans `translation.override` : les textes
    reçus sont déjà dans la langue du lieu.
    / Called by the four tasks below, inside translation.override.

    :param titre: le titre du mail, sans le nom du lieu (str)
    :param etiquette: le petit libellé au-dessus du titre (str)
    :param texte: la phrase d'explication (str)
    :param informations: le tableau du mail, {libellé: valeur} (dict)
    :param texte_du_bouton: le texte du bouton (str)
    :param chemin_dans_l_admin: l'adresse du bouton, sans le domaine (str)
    :return: True si le mail est parti
    """
    # Imports locaux : comptabilite et Administration importent ce module.
    # / Local imports: comptabilite and Administration import this module.
    from Administration.recap_quotidien import lien_des_reglages_des_envois
    from comptabilite.models import ConfigurationDesRapports

    adresses = ConfigurationDesRapports.get_solo().adresses_des_destinataires()
    if not adresses:
        logger.info("Mail immédiat : aucun destinataire, aucun mail envoyé.")
        return False

    configuration = Configuration.get_solo()
    domaine = connection.tenant.get_primary_domain().domain
    mail = CeleryMailerClass(
        email=adresses,
        title=f"[{configuration.organisation}] {titre}",
        template="emails/notification_equipe.html",
        context={
            "title": f"[{configuration.organisation}] {titre}",
            "sub_title": etiquette,
            "main_text": texte,
            "table_info": informations,
            "button": {
                "text": texte_du_bouton,
                "url": f"https://{domaine}{chemin_dans_l_admin}",
            },
            "lien_des_reglages_des_envois": lien_des_reglages_des_envois(domaine),
        },
    )
    return bool(mail.send())


@app.task
def notifier_des_propositions_d_evenement(uuids_des_evenements):
    """
    Une personne vient de proposer un ou plusieurs évènements : UN mail pour l'envoi.
    / Someone just proposed one or several events: ONE mail per submission.

    LOCALISATION : BaseBillet/tasks.py

    Demandée par EventWizard.step2_event (BaseBillet/views.py), après le commit.
    :param uuids_des_evenements: liste d'uuid (str) des évènements créés
    """
    configuration = Configuration.get_solo()
    evenements = list(
        Event.objects.filter(pk__in=uuids_des_evenements)
        .select_related("created_by", "postal_address")
        .order_by("datetime")
    )
    # Propositions supprimées entre-temps : plus rien à annoncer.
    # / Proposals deleted meanwhile: nothing left to announce.
    if not evenements:
        return False

    with translation.override(configuration.language):
        informations = {}
        for numero, evenement in enumerate(evenements, start=1):
            date_locale = timezone.localtime(
                evenement.datetime, configuration.get_tzinfo()
            )
            libelle = gettext("Évènement")
            if len(evenements) > 1:
                libelle = f"{libelle} {numero}"
            informations[libelle] = (
                f"{evenement.name} — {date_format(date_locale, 'DATETIME_FORMAT')}"
            )

        # Toutes les propositions d'un envoi ont le même lieu et le même auteur.
        # / All proposals of one submission share the same place and author.
        premiere_proposition = evenements[0]
        if premiere_proposition.postal_address:
            informations[gettext("Lieu")] = str(premiere_proposition.postal_address)
        if premiere_proposition.created_by:
            informations[gettext("Proposé par")] = premiere_proposition.created_by.email

        # Un seul évènement : le bouton ouvre sa fiche. Plusieurs : la liste.
        # / One event: the button opens its page. Several: the list.
        chemin_dans_l_admin = "/admin/BaseBillet/event/"
        if len(evenements) == 1:
            chemin_dans_l_admin += f"{premiere_proposition.pk}/change/"

        return envoyer_une_notification_aux_destinataires(
            titre=ngettext(
                "Nouvelle proposition d'évènement",
                "Nouvelles propositions d'évènements",
                len(evenements),
            ),
            etiquette=gettext("Agenda"),
            texte=ngettext(
                "Une proposition vient d'arriver depuis l'agenda. "
                "Elle attend votre décision : rien n'est publié.",
                "Des propositions viennent d'arriver depuis l'agenda. "
                "Elles attendent votre décision : rien n'est publié.",
                len(evenements),
            ),
            informations=informations,
            texte_du_bouton=ngettext(
                "Voir la proposition", "Voir les propositions", len(evenements)
            ),
            chemin_dans_l_admin=chemin_dans_l_admin,
        )


@app.task
def notifier_une_adhesion(uuid_de_l_adhesion):
    """
    Une adhésion vient d'être prise en ligne.
    / A membership was just taken online.

    LOCALISATION : BaseBillet/tasks.py

    Demandée par trigger_A (BaseBillet/triggers.py), après le commit.
    """
    from Administration.recap_quotidien import _nom_de_la_personne

    configuration = Configuration.get_solo()
    adhesion = Membership.objects.select_related("user", "price__product").get(
        uuid=uuid_de_l_adhesion
    )
    with translation.override(configuration.language):
        informations = {
            gettext("Personne"): _nom_de_la_personne(
                adhesion.user, adhesion.first_name, adhesion.last_name
            ),
            gettext("Adhésion"): f"{adhesion.price.product.name} — {adhesion.price.name}",
            gettext("Montant"): f"{adhesion.contribution_value} {configuration.currency_code}",
        }
        if adhesion.user:
            informations[gettext("E-mail")] = adhesion.user.email

        return envoyer_une_notification_aux_destinataires(
            titre=gettext("Nouvelle adhésion"),
            etiquette=gettext("Adhésions"),
            texte=gettext("Une personne vient d'adhérer en ligne."),
            informations=informations,
            texte_du_bouton=gettext("Voir l'adhésion"),
            chemin_dans_l_admin=f"/admin/BaseBillet/membership/{adhesion.pk}/change/",
        )


@app.task
def notifier_une_reservation(uuid_de_la_reservation):
    """
    Une réservation de billets vient d'être confirmée en ligne.
    / A ticket booking was just confirmed online.

    LOCALISATION : BaseBillet/tasks.py

    Demandée par reservation_paid (BaseBillet/signals.py), après le commit.
    """
    from Administration.recap_quotidien import _nom_de_la_personne

    configuration = Configuration.get_solo()
    reservation = Reservation.objects.select_related("user_commande", "event").get(
        pk=uuid_de_la_reservation
    )
    with translation.override(configuration.language):
        date_locale = timezone.localtime(
            reservation.event.datetime, configuration.get_tzinfo()
        )
        informations = {
            gettext("Personne"): _nom_de_la_personne(reservation.user_commande),
            gettext("E-mail"): reservation.user_commande.email,
            gettext("Évènement"): reservation.event.name,
            gettext("Date"): date_format(date_locale, "DATETIME_FORMAT"),
            gettext("Nombre de billets"): reservation.tickets.count(),
        }
        return envoyer_une_notification_aux_destinataires(
            titre=gettext("Nouvelle réservation"),
            etiquette=gettext("Réservations"),
            texte=gettext("Une personne vient de réserver en ligne."),
            informations=informations,
            texte_du_bouton=gettext("Voir la réservation"),
            chemin_dans_l_admin=f"/admin/BaseBillet/reservation/{reservation.pk}/change/",
        )


@app.task
def notifier_une_contribution(uuid_de_la_contribution):
    """
    Une contribution à un projet de financement participatif vient d'être payée en ligne.
    / A contribution to a crowdfunding project was just paid online.

    LOCALISATION : BaseBillet/tasks.py

    Demandée par contribution_stripe_return (crowds/views.py) ou par le webhook Stripe
    (ApiBillet/views.py) : le premier des deux qui passe la contribution à « payée ».
    / Requested by whichever of the return page or the webhook marks it paid first.
    """
    from Administration.recap_quotidien import (
        _montant_dans_la_devise_du_projet,
        _nom_de_la_personne,
    )
    from crowds.models import Contribution

    configuration = Configuration.get_solo()
    contribution = Contribution.objects.select_related("initiative", "contributor").get(
        pk=uuid_de_la_contribution
    )
    projet = contribution.initiative
    with translation.override(configuration.language):
        informations = {
            gettext("Projet"): projet.name,
            gettext("Personne"): _nom_de_la_personne(
                contribution.contributor, contribution.contributor_name
            ),
            gettext("Montant"): _montant_dans_la_devise_du_projet(
                contribution.amount, projet
            ),
        }
        if contribution.contributor:
            informations[gettext("E-mail")] = contribution.contributor.email
        if contribution.description:
            informations[gettext("Message")] = contribution.description

        return envoyer_une_notification_aux_destinataires(
            titre=gettext("Nouvelle contribution payée"),
            etiquette=gettext("Financement participatif"),
            texte=gettext("Une contribution vient d'être payée en ligne."),
            informations=informations,
            texte_du_bouton=gettext("Voir le projet"),
            chemin_dans_l_admin=f"/admin/crowds/initiative/{projet.pk}/change/",
        )
@app.task
def envoyer_la_demande_de_paiement(uuid_de_la_demande):
    """
    Envoie le lien de paiement d'une demande de paiement à son client.
    / Sends a payment request's link to its customer.

    LOCALISATION : BaseBillet/tasks.py

    Lancée par api_v2/views_payment_requests.py une fois la demande créée. Elle
    reçoit seulement l'uuid de la demande et relit le reste en base : la valeur lue
    est toujours la plus récente.
    / Started by the API view once the request exists. It only gets the uuid and
    reads the rest from the database.

    FLUX :
    1. Relire la demande. Introuvable → erreur dans les logs, arrêt.
    2. `date_envoi` déjà remplie → la tâche a été relancée, arrêt sans rien envoyer.
    3. Trouver ou créer le compte du client à partir de l'e-mail, sans e-mail de
       validation. Adresse connue comme invalide → avertissement, arrêt.
    4. Rattacher le compte à la demande, AVANT l'envoi.
    5. Envoyer l'e-mail avec le bouton « Payer maintenant ».
    6. Envoi réussi → remplir `date_envoi`. Échec → `date_envoi` reste vide, pour
       qu'un nouvel essai puisse envoyer l'e-mail.
    / FLOW: read the request, stop if already sent, get or create the account,
    attach it, send the e-mail, fill `date_envoi` only if the e-mail left.

    Les logs ne contiennent jamais l'adresse e-mail entière : seulement son domaine.
    / Logs never hold the full e-mail address, only its domain.

    Tests : tests/pytest/test_api_v2_payment_requests.py
    (classe TestTacheEnvoyerLaDemandeDePaiement).

    :param uuid_de_la_demande: uuid de la DemandeDePaiement, en texte
    :return: True si l'e-mail est parti, sinon False
    """
    # Import local : AuthBillet/utils.py importe ce module (BaseBillet.tasks) dès son
    # chargement. Un import en haut du fichier ferait une boucle d'imports.
    # / Local import: AuthBillet/utils.py imports this module at load time.
    from AuthBillet.utils import get_or_create_user

    # 1. Relire la demande. / 1. Read the request again.
    try:
        demande = DemandeDePaiement.objects.get(uuid=UUID(uuid_de_la_demande))
    except DemandeDePaiement.DoesNotExist:
        logger.error(
            f"envoyer_la_demande_de_paiement : demande {uuid_de_la_demande} introuvable"
        )
        return False

    # Le domaine seul, pour les logs. / The domain only, for the logs.
    domaine_de_l_email = demande.email.split("@")[-1]

    # 2. Déjà envoyée : la tâche a été relancée. On ne renvoie pas l'e-mail.
    # / 2. Already sent: the task was retried. Do not send again.
    if demande.date_envoi is not None:
        logger.info(
            f"envoyer_la_demande_de_paiement : demande {demande.reference} déjà "
            f"envoyée le {demande.date_envoi}. Rien à faire."
        )
        return False

    configuration = Configuration.get_solo()
    activate(configuration.language)

    # 3. Le compte du client. `send_mail=False` : pas d'e-mail de validation, le
    # client reçoit seulement l'e-mail de paiement.
    # `None` veut dire que l'adresse est connue comme invalide (un envoi a déjà échoué).
    # / 3. The customer's account, without validation e-mail. `None` means the address
    # is known as invalid.
    utilisateur = get_or_create_user(demande.email, send_mail=False)
    if utilisateur is None:
        logger.warning(
            f"envoyer_la_demande_de_paiement : demande {demande.reference}, adresse "
            f"@{domaine_de_l_email} connue comme invalide. Aucun e-mail envoyé."
        )
        return False

    # 4. Le compte est rattaché AVANT l'envoi : il reste rattaché même si l'envoi
    # échoue. / 4. Attached BEFORE sending: it stays attached if sending fails.
    demande.utilisateur = utilisateur
    demande.save(update_fields=["utilisateur"])

    # 5. L'e-mail. / 5. The e-mail.
    montant_avec_la_devise = f"{demande.montant} {configuration.currency_code}"
    # Le nom du lieu est inséré APRÈS la traduction : le texte à traduire reste le
    # même pour tous les lieux. / The venue name is inserted AFTER translation.
    titre_de_l_email = _("%(organisation)s : Demande de paiement") % {
        "organisation": configuration.organisation,
    }
    contexte_de_l_email = {
        'username': demande.email,
        'title': titre_de_l_email,
        'sub_title': _("Demande de paiement"),
        'main_text': _("Vous avez une somme à régler. Vous pouvez payer en cliquant sur le bouton ci-dessous."),
        'table_info': {
            _('Référence'): demande.reference,
            _('Libellé'): demande.libelle,
            _('Montant'): montant_avec_la_devise,
        },
        'button': {
            'text': _("Payer maintenant"),
            'url': demande.lien_de_paiement(),
        },
        'end_text': _("Merci !"),
        'signature': _("Marvin, le robot TiBillet"),
    }

    email_de_paiement = CeleryMailerClass(
        demande.email,
        titre_de_l_email,
        template="emails/email_generique.html",
        context=contexte_de_l_email,
    )

    # Seules les erreurs du serveur d'e-mail sont rattrapées (SMTP, connexion).
    # Une autre erreur est un bug de notre code : elle doit remonter.
    # / Only mail server errors are caught (SMTP, connection). Anything else is a
    # bug in our code and must surface.
    try:
        email_de_paiement.send()
    except (smtplib.SMTPException, OSError):
        logger.exception(
            f"envoyer_la_demande_de_paiement : demande {demande.reference}, échec de "
            f"l'envoi vers @{domaine_de_l_email}. date_envoi reste vide."
        )
        return False

    if not email_de_paiement.sended:
        logger.error(
            f"envoyer_la_demande_de_paiement : demande {demande.reference}, e-mail "
            f"non envoyé vers @{domaine_de_l_email}. date_envoi reste vide."
        )
        return False

    # 6. L'e-mail est parti. / 6. The e-mail was sent.
    demande.date_envoi = timezone.now()
    demande.save(update_fields=["date_envoi"])
    logger.info(
        f"envoyer_la_demande_de_paiement : demande {demande.reference} envoyée "
        f"vers @{domaine_de_l_email}."
    )
    return True
