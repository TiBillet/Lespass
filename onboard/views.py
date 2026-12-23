"""
Vues du wizard d'onboarding.
/ Onboarding wizard views.

LOCALISATION: onboard/views.py

ViewSet DRF explicite (`viewsets.ViewSet`, PAS `ModelViewSet`) : chaque
etape du wizard est une `@action` explicite. Cf. djc / FALC guidelines
du projet.

Etapes :
  - identity : prenom, nom, e-mail, CGU, anti-spam, puis envoi du code
  - verify   : saisie du code recu par e-mail
  - venue    : nom, adresse web, adresse facultative, puis lancement de la creation
  - launch   : attente de la creation, puis lien vers l'admin

Helpers de session : `_get_or_none_wc`, `_set_session_wc`, `_clear_session_wc`
encapsulent la clef `onboard_wc_uuid` pour ne pas la dupliquer dans chaque
step. `_redirect_to_current_step` factorise la redirection vers la step
courante d'un brouillon, via la table `STEP_TO_URL_NAME`.

/ Explicit DRF `ViewSet` (NOT `ModelViewSet`) : each wizard step is its
own `@action`. Session helpers wrap the `onboard_wc_uuid` key.
"""

import logging

from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _
from django_tenants.utils import schema_context
from rest_framework import permissions, viewsets
from rest_framework.decorators import action
from rest_framework.throttling import AnonRateThrottle

from MetaBillet.models import WaitingConfiguration

logger = logging.getLogger(__name__)


# Clef de session unique pour le wizard : on stocke l'UUID du brouillon
# WaitingConfiguration (vit dans le schema `meta`, partage entre ROOT et
# tenants). Volontairement courte mais prefixee `onboard_` pour eviter
# toute collision avec d'autres apps qui pourraient utiliser la session.
# / Single session key for the wizard: stores the UUID of the
# WaitingConfiguration draft (living in the `meta` schema, shared across
# ROOT and tenants). Short but prefixed with `onboard_` to avoid collisions
# with other apps using the session.
SESSION_KEY = "onboard_wc_uuid"


# Rate-limit anti-spam sur identity POST : 20 creations de WC par minute
# par IP. Friction ZERO pour un user normal (qui POST 1 fois identity).
# Bloque silencieusement (HTTP 429) un bot single-IP qui itere vite.
# `rate` declare directement sur la classe car le projet n'a pas active
# `DEFAULT_THROTTLE_RATES` dans REST_FRAMEWORK (cf. settings.py:300-310).
# `allow_request` filtre : on n'applique le throttle qu'au POST. Sans
# ca un user qui refresh la page (GET) consommerait son quota et
# resterait bloque apres 5 GET innocents.
# / Anti-spam rate-limit on identity POST: 20 WC/min/IP. ZERO friction
# for normal users (who POST identity once). Silently blocks (429) a
# single-IP bot iterating fast. `allow_request` filter: throttle only
# POST (a refresh of GET shouldn't burn the user's quota).
class IdentityPostRateThrottle(AnonRateThrottle):
    """10 POST/minute/IP — anti-spam creation WC + envoi OTP."""

    # Abaisse de 20 a 10/min (2026-06-15). Combine au captcha de la step
    # identity, 10/min/IP coupe un bot tout en laissant large pour un vrai
    # createur (qui POST 1 fois, ~2-3 avec erreurs de saisie).
    # / Lowered 20 -> 10/min: combined with the identity captcha, blocks a
    # bot while leaving plenty of room for a real creator.
    rate = "10/minute"
    # `scope` doit etre unique pour ne pas partager le compteur DRF avec
    # d'autres throttles (ex: WidgetReverseGeocodeRateThrottle si re-introduit).
    # / Unique `scope` to avoid sharing the DRF counter with other throttles.
    scope = "onboard_identity_post"

    def get_ident(self, request):
        # Identifie le client par sa VRAIE IP (X-Forwarded-For via
        # get_client_ip), pas par l'IP du proxy Traefik. Coherent avec le
        # rate-limit de resend_otp : meme semantique d'IP partout dans l'app.
        # / Identify the client by its REAL IP (X-Forwarded-For), like
        # resend_otp. Consistent IP semantics across the app.
        from AuthBillet.utils import get_client_ip
        return get_client_ip(request) or "unknown"

    def allow_request(self, request, view):
        if request.method != "POST":
            return True
        return super().allow_request(request, view)


# Table de routage des steps : `WaitingConfiguration.current_step` (chaine
# parmi `STEP_IDENTITY`, ...) -> nom d'URL Django (`onboard-identity`, ...).
# Permet de centraliser la correspondance pour `redirect()` et faciliter
# les futurs renommages. Lecture : `STEP_TO_URL_NAME[wc.current_step]`.
# / Step routing table: `WaitingConfiguration.current_step` -> Django URL
# name. Centralised mapping for `redirect()`, easy to refactor.
STEP_TO_URL_NAME = {
    WaitingConfiguration.STEP_IDENTITY: "onboard-identity",
    WaitingConfiguration.STEP_VERIFY: "onboard-verify",
    WaitingConfiguration.STEP_VENUE: "onboard-venue",
    # Le wizard n'a plus ces trois étapes. Un brouillon qui les porte reprend à
    # « Votre lieu », la dernière étape de saisie.
    # / The wizard no longer has these steps: such drafts resume at "Your venue".
    WaitingConfiguration.STEP_PLACE: "onboard-venue",
    WaitingConfiguration.STEP_DESCRIPTIONS: "onboard-venue",
    WaitingConfiguration.STEP_EVENTS: "onboard-venue",
    WaitingConfiguration.STEP_LAUNCH: "onboard-launch",
}


def _get_or_none_wc(request):
    """
    Lit l'UUID du brouillon dans la session et renvoie l'instance
    WaitingConfiguration associee, ou None si pas de brouillon en session
    ou si l'UUID ne correspond a aucun enregistrement.
    / Read the draft UUID from the session and return the matching
    WaitingConfiguration instance, or None if no draft is in session or
    the UUID doesn't match any row.

    PIEGE : WaitingConfiguration vit dans le schema `meta`, pas dans le
    schema courant. On force `schema_context("meta")` avant la requete.
    / PITFALL: WaitingConfiguration lives in the `meta` schema, not the
    current one. We force `schema_context("meta")` before the query.
    """
    wc_uuid = request.session.get(SESSION_KEY)
    if not wc_uuid:
        return None
    with schema_context("meta"):
        try:
            return WaitingConfiguration.objects.get(uuid=wc_uuid)
        except WaitingConfiguration.DoesNotExist:
            # Brouillon supprime entre-temps (purge cron, admin manuel, etc.).
            # / Draft removed in the meantime (cron purge, manual admin, etc.).
            return None


def _set_session_wc(request, wc):
    """
    Stocke l'UUID du brouillon dans la session courante.
    / Store the draft UUID in the current session.
    """
    request.session[SESSION_KEY] = str(wc.uuid)
    request.session.modified = True


def _clear_session_wc(request):
    """
    Retire l'UUID du brouillon de la session courante (sans erreur si absent).
    / Remove the draft UUID from the current session (no error if missing).
    """
    request.session.pop(SESSION_KEY, None)
    request.session.modified = True


def _redirect_to_current_step(request, wc):
    """
    Renvoie un `redirect` HTTP vers l'URL nommee de la step courante du
    brouillon `wc`. Si `wc.current_step` n'est pas dans la table (donnees
    incoherentes), on tombe par defaut sur `onboard-identity`.
    / Return an HTTP redirect to the URL name of `wc.current_step`. If the
    step value is not in the table (inconsistent data), fall back to
    `onboard-identity`.
    """
    url_name = STEP_TO_URL_NAME.get(wc.current_step, "onboard-identity")
    return redirect(url_name)


def _get_confirmed_wc_or_redirect(request):
    """
    Garde de session des etapes qui suivent le code (venue, launch).

    Verifie 3 conditions :
      1. Un brouillon est present en session.
      2. L'email du brouillon a ete confirme par OTP (`email_confirmed`).
      3. L'utilisateur Django est `is_authenticated` (login fait au moment
         du verify success — defense en profondeur en cas de logout
         silencieux entre 2 steps).

    Si OK -> retourne `(wc, None)`. Si KO -> retourne
    `(None, redirect("onboard-identity"))` : l'utilisateur ne doit pas
    pouvoir sauter l'OTP ni se "deconnecter" en cours de wizard sans
    refaire la verification.

    Usage attendu dans une action :
        wc, redirect_response = _get_confirmed_wc_or_redirect(request)
        if redirect_response is not None:
            return redirect_response
        # ... suite de la vue, `wc` est garanti non-None et confirme.

    / Session guard for navigational wizard views. Three checks:
      1. Draft in session.
      2. Email confirmed by OTP.
      3. Django user is authenticated (login set at verify success —
         defense in depth in case of silent logout between steps).
    Returns `(wc, None)` if OK; otherwise `(None, redirect("onboard-identity"))`.
    """
    wc = _get_or_none_wc(request)
    if wc is None or not wc.email_confirmed:
        return None, redirect("onboard-identity")
    if not request.user.is_authenticated:
        # Logout silencieux entre 2 steps (cookie expire, admin force_logout,
        # nettoyage manuel). On force la re-verification : retour identity
        # qui re-creera un WC + OTP.
        # / Silent logout between 2 steps. Force re-verification.
        return None, redirect("onboard-identity")
    return wc, None


# Cooldown anti-spam entre 2 envois d'OTP pour le meme brouillon. Mesure
# COMPLEMENTAIRE au rate-limit IP existant (3/h/IP via `cache.add(key)`) :
# le rate-limit IP empeche un attaquant de spammer la plateforme entiere,
# le cooldown WC empeche un user de double-cliquer "Renvoyer".
# / Anti-spam cooldown between two OTP sends for the same draft.
# Complements the existing per-IP rate-limit (3/h): the cooldown prevents
# the user from double-clicking "Resend".
OTP_RESEND_COOLDOWN_SECONDS = 60


def _generate_and_send_otp_for_wc(wc, is_resend=False):
    """
    Genere un nouvel OTP, le persiste sur le brouillon `wc` (schema
    `meta`), et enqueue l'envoi par email via Celery.

    Cette fonction est appelee a 2 endroits :
      1. `identity` POST : envoi automatique apres creation du brouillon
         (sauf branche `skip_otp` user authentifie). `is_resend=False`.
      2. `resend_otp` action : sur clic explicite "Renvoyer le code" par
         l'utilisateur. `is_resend=True` (incremente `otp_resend_count`
         pour l'audit).

    Champs mis a jour :
      - otp_hash, otp_expires_at : nouveau code (l'ancien est invalide).
      - otp_attempts : reset 0 (nouveau quota de 5 tentatives).
      - otp_sent_at : timestamp now (sert au cooldown 60s).
      - otp_resend_count : +1 si `is_resend=True` uniquement.

    Effets de bord :
      - Update DB dans le schema `meta`.
      - Enqueue `onboard_otp_mailer.delay()` (Celery, async).

    / Generates a fresh OTP, persists it on the draft `wc`, and enqueues
    the email send via Celery. Called both from `identity` POST (auto-send
    after draft creation, `is_resend=False`) and from `resend_otp` (user
    click, `is_resend=True` increments `otp_resend_count` for audit).
    """
    # Imports locaux : evitent les dependances circulaires au chargement
    # du module `views` (services et tasks importent indirectement views).
    # / Local imports: avoid circular dependencies at module load time.
    from django.utils import timezone

    from onboard.services import generate_otp
    from onboard.tasks import onboard_otp_mailer

    otp_clair, otp_hash, expires_at = generate_otp()
    sent_at = timezone.now()

    update_fields = {
        "otp_hash": otp_hash,
        "otp_expires_at": expires_at,
        "otp_attempts": 0,
        "otp_sent_at": sent_at,
    }
    if is_resend:
        # Incremente uniquement sur resend explicite : le premier envoi
        # (depuis identity POST) n'est pas un "resend" et ne doit pas
        # gonfler le compteur d'audit.
        # / Increment only on explicit resend.
        update_fields["otp_resend_count"] = wc.otp_resend_count + 1

    with schema_context("meta"):
        WaitingConfiguration.objects.filter(uuid=wc.uuid).update(**update_fields)

    onboard_otp_mailer.delay(wc_uuid=str(wc.uuid), otp_clair=otp_clair)
    return sent_at


def _finalize_otp_success(request, wc):
    """
    Finalise une verification OTP reussie : avance le brouillon, cree/active
    le TibilletUser, et logue l'utilisateur dans la session Django.

    Appele a 2 endroits dans `verify` POST :
      1. Branche DEBUG (bypass : tout code 6 chiffres accepte en dev local).
      2. Branche prod (apres `verify_otp(saisie, wc.otp_hash)` OK).

    Les deux branches doivent faire EXACTEMENT le meme travail post-succes,
    sinon le user ne sera pas authentifie sur la step suivante et le garde
    `_get_confirmed_wc_or_redirect` le renverra a `onboard-identity`.
    C'est le bug qui a motive cette factorisation (DEBUG bypass faisait
    update WC + get_or_create_user mais sautait l'activation et `login()`).

    Etapes :
      - Update WC en schema `meta` : `email_confirmed=True`,
        `current_step=VENUE`, purge OTP (`otp_hash=""`, `otp_expires_at=None`).
      - get_or_create_user(wc.email) : idempotent, cree si absent.
      - Si retour None (cas `email_error` sur user existant) -> on retourne
        None pour signaler l'echec a l'appelant qui rendra son template.
      - Force `email_valid=True` (preuve OTP) + `is_active=True` (les
        nouveaux users sortent inactifs de get_or_create_user).
      - `login(request, user, backend=...)` : pose le cookie session auth.

    / Finalise a successful OTP verification: advance the draft, create/
    activate the TibilletUser, and log the user in via Django session.
    Called from both DEBUG-bypass and prod branches of `verify` POST.
    Both branches must do the SAME post-success work, otherwise the user
    won't be authenticated on the next step and `_get_confirmed_wc_or_redirect`
    will send them back to `onboard-identity`.

    Returns the user object on success, or `None` on failure (caller
    renders its own 422 template).
    """
    # Imports locaux : evite la dependance circulaire au chargement du
    # module et le cout d'import sur les requetes qui ne passent pas par
    # ici. / Local imports to avoid circular dep + load cost.
    from django.contrib.auth import login

    from AuthBillet.utils import get_or_create_user

    # 1. Avance du brouillon. Atomique via `.update()` (pas besoin de re-fetch).
    # / 1. Advance the draft. Atomic via `.update()` (no re-fetch).
    with schema_context("meta"):
        WaitingConfiguration.objects.filter(uuid=wc.uuid).update(
            email_confirmed=True,
            current_step=WaitingConfiguration.STEP_VENUE,
            otp_hash="",
            otp_expires_at=None,
        )

    # 2. Cree ou recupere le user (idempotent). `send_mail=False` car la
    # confirmation email est deja faite via l'OTP.
    # / 2. Create-or-get user (idempotent). `send_mail=False` since OTP
    # already confirmed the email.
    user = get_or_create_user(wc.email, send_mail=False)
    if user is None:
        # Cas extreme : `email_error` positionne sur un user existant.
        # On signale l'echec a l'appelant.
        # / Edge case: `email_error` set on existing user — signal failure.
        return None

    # 3. Force `email_valid` + `is_active` + report first_name / last_name.
    # `get_or_create_user` cree les users avec `is_active=False` par defaut ;
    # sans activation, certains backends refuseraient l'auth. Les champs
    # first_name / last_name viennent du wizard step 1 (wc.first_name /
    # wc.last_name) et n'ont jamais ete persistes sur le TibilletUser
    # auparavant — bug observe 2026-05-17 : un user nouvellement cree
    # arrive sans prenom ni nom dans son profil admin. On ne re-ecrit que
    # si le user n'a pas deja un nom (on ne ecrase pas un user existant
    # qui aurait deja change son nom dans son admin).
    # / Force email_valid + is_active + report first_name / last_name from
    # the wizard. We only overwrite empty fields to respect a user who has
    # already updated their name from their admin. `update_fields` scopes
    # the write.
    update_fields = []
    if not user.email_valid:
        user.email_valid = True
        update_fields.append("email_valid")
    if not user.is_active:
        user.is_active = True
        update_fields.append("is_active")
    if wc.first_name and not user.first_name:
        user.first_name = wc.first_name
        update_fields.append("first_name")
    if wc.last_name and not user.last_name:
        user.last_name = wc.last_name
        update_fields.append("last_name")
    if update_fields:
        user.save(update_fields=update_fields)

    # 4. Login Django : pose le cookie session auth. Le projet n'a qu'un
    # backend (ModelBackend, AUTHENTICATION_BACKENDS non defini) : `backend=`
    # est facultatif. On l'ecrit quand meme : sans lui, `login()` sans
    # `authenticate()` prealable planterait le jour ou l'on ajoute un backend.
    # / 4. Django login: set auth session cookie. The project has a single
    # backend (ModelBackend): `backend=` is optional, but writing it keeps
    # `login()` working if a second backend is ever added.
    login(
        request, user,
        backend="django.contrib.auth.backends.ModelBackend",
    )

    # 5. RE-ECRIT `onboard_wc_uuid` dans la session APRES le login.
    # Django `login()` appelle `request.session.cycle_key()` (anonyme ->
    # authentifie) ou `request.session.flush()` (changement d'user). En
    # theorie cycle_key() preserve les donnees ; en pratique, on a observe
    # 2026-05-17 une perte de la clef `onboard_wc_uuid` apres verify success
    # (probablement liee a `SESSION_SAVE_EVERY_REQUEST=True` + cycle_key qui
    # interagissent mal cote backend session DB). Symptome : verify OK ->
    # redirect vers `onboard-venue` -> `_get_or_none_wc()` retourne None ->
    # `_get_confirmed_wc_or_redirect` renvoie sur `onboard-identity`, qui
    # tombe sur la branche "Priorite 2" (user authentifie + pas de wc) et
    # pre-remplit email depuis `request.user` mais laisse first_name /
    # last_name vides. L'utilisateur croit avoir perdu sa saisie.
    # Le re-set ici est defensif : si la session a survecu, c'est un no-op
    # (meme valeur). Sinon, on restaure le pointeur vers le brouillon.
    # / 5. RE-WRITE `onboard_wc_uuid` after login. Django `login()` calls
    # cycle_key() (anon -> auth) or flush() (user change). In theory
    # cycle_key preserves data; in practice we observed 2026-05-17 a loss
    # of the `onboard_wc_uuid` key after verify success — leading the next
    # `place` GET to redirect to identity with empty first_name/last_name.
    # Defensive re-set: no-op if session survived, restore otherwise.
    _set_session_wc(request, wc)

    return user


def forge_admin_magic_link(user, tenant, next_path="/admin/"):
    """
    Forge une URL magic-link qui logue `user` sur `tenant` et redirige
    vers `next_path` (par defaut `/admin/`).

    Reutilise le pattern existant du projet :
      - `user.get_connect_token()` -> TimestampSigner(user.pk), TTL 72h
        (cf. `AuthBillet/models.py::TibilletUser.get_connect_token`).
      - Vue `/emailconfirmation/<token>` -> `activate(request, token)` qui
        fait `login(request, user)` puis redirect vers `?next=<signed>`
        (cf. `BaseBillet/views.py::emailconfirmation`).
      - `signing.dumps(next_path)` : le param `?next=` est SIGNED cote
        emetteur et VERIFIE cote recepteur (`signing.loads`) — empeche
        un attaquant de detourner le redirect vers un site externe.

    Securite : on ne hardcode pas /admin/ — le code de la vue
    `emailconfirmation` re-deserialise via `signing.loads(next_url)`,
    donc la signature suffit pour bloquer toute redirection malicieuse.

    / Forge a magic-link URL that logs `user` in on `tenant` and redirects
    to `next_path` (default `/admin/`). Reuses the project's existing
    pattern: `user.get_connect_token()` (TimestampSigner, 72h TTL) +
    `signing.dumps(next_path)` (the receiver verifies via `signing.loads`,
    which prevents redirect tampering).

    LOCALISATION: onboard/views.py::forge_admin_magic_link

    :param user: instance TibilletUser cible.
    :param tenant: instance Client (tenant) cible.
    :param next_path: chemin a atteindre apres login (str, defaut "/admin/").
    :return: str URL absolue (`https://...`) avec token + next signed.
    """
    # Imports locaux : evitent de charger AuthBillet au top du module.
    # / Local imports: avoid loading AuthBillet at module-top.
    from django.core import signing

    primary_domain = tenant.get_primary_domain().domain
    token = user.get_connect_token()
    next_signed = signing.dumps(next_path)
    return (
        f"https://{primary_domain}/emailconfirmation/{token}"
        f"?next={next_signed}"
    )


# --- SSO transitoire tenant -> ROOT --------------------------------------
# Quand un utilisateur deja authentifie sur un tenant est redirige vers le
# wizard servi par ROOT (cf. `_redirect_to_root_if_tenant`), on perd la
# session cross-domain (cookie scope au domaine du tenant). Pour eviter de
# lui redemander OTP / login a froid, on lui forge un token tres court qui
# transporte son identite jusqu'a ROOT.
#
# Securite (durcissement vs `TibilletUser.get_connect_token` qui sert pour
# les magic-link mail) :
#   - Scope explicite `onboard_sso:` dans le payload signe : un token vole
#     ailleurs (mail de connexion) ne marche PAS ici, et inversement.
#   - TTL court (`ONBOARD_SSO_TTL_SECONDS`) : 120s suffit pour un redirect
#     HTTP automatique, vs 72h pour le mail de connexion.
#   - One-shot via Redis : `cache.add()` est atomique ; une 2e tentative
#     avec le meme token (rejeu, capture) est refusee.
#   - Cle Redis derivee d'un SHA256 du token : on ne stocke jamais le
#     token brut en cache pour eviter sa fuite en cas de dump Redis.
#
# Le token transite en query string `?sso=<token>` lors du 302 ; sur ROOT,
# `dispatch()` le consomme immediatement et fait un 2e 302 vers le meme
# path SANS le param, pour nettoyer l'URL (history navigateur, Referer).
#
# / Transient SSO from tenant to ROOT. We mint a short-lived signed token
# when the user is authenticated on a tenant and we redirect to ROOT, so
# they don't have to re-OTP. Hardened vs the mail magic-link token:
# explicit `onboard_sso:` scope, 120s TTL, one-shot via Redis (cache.add),
# Redis key derived from SHA256 of the token (never the raw value).
ONBOARD_SSO_SCOPE = "onboard_sso"
ONBOARD_SSO_TTL_SECONDS = 120
ONBOARD_SSO_QUERY_PARAM = "sso"


def _hash_for_cache(token):
    """
    Renvoie un SHA256 hex du token, utilise comme cle Redis. On ne stocke
    jamais le token brut en cache.
    / Returns the token's SHA256 (hex), used as Redis key. We never store
    the raw token in the cache.
    """
    import hashlib
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _generate_onboard_sso_token(user):
    """
    Forge un token SSO signe et scope, lie a `user.pk`.

    Format : `urlsafe_base64( TimestampSigner().sign("onboard_sso:<pk>") )`.
    Le scope `onboard_sso:` est inclus DANS le payload signe — un token
    forge sans la `SECRET_KEY` Django est impossible, et un token venant
    d'un autre scope (mail magic-link) ne passe pas le check de scope.

    SECURITE : on ne genere un token QUE pour un user humain
    (`espece == TYPE_HUM`). Un terminal (POS, borne) ou un android n'a
    aucune raison de creer un tenant via le wizard. Retourne `None` si
    l'utilisateur n'est pas humain — l'appelant decide quoi faire (en
    pratique : ne pas ajouter le param `sso` au redirect).

    Le timestamp est embarque par `TimestampSigner` (verifie via `max_age`
    au moment du `unsign`), donc pas besoin de le serialiser nous-memes.

    / Mint a signed, scoped SSO token bound to `user.pk`. Format:
    `urlsafe_base64(TimestampSigner.sign("onboard_sso:<pk>"))`. The scope
    is part of the signed payload, preventing cross-scope reuse.
    SECURITY: only mint a token for human users (`espece == TYPE_HUM`).
    Terminals (POS) and android terminals have no business creating a
    tenant via the wizard. Returns `None` if user is not human.
    """
    from AuthBillet.models import TibilletUser
    from django.core.signing import TimestampSigner
    from django.utils.http import urlsafe_base64_encode

    # Garde 1 — type d'utilisateur. Un terminal compromis ne doit pas
    # pouvoir creer un tenant en se faisant passer pour un humain via SSO.
    # / Guard 1 — user type. A compromised terminal must not be able to
    # create a tenant by SSO-ing as a human.
    if getattr(user, "espece", None) != TibilletUser.TYPE_HUM:
        logger.warning(
            "Onboard SSO: refus de generer un token pour user pk=%s "
            "(espece=%s, attendu=HU).",
            getattr(user, "pk", None),
            getattr(user, "espece", "?"),
        )
        return None

    signer = TimestampSigner()
    payload = f"{ONBOARD_SSO_SCOPE}:{user.pk}"
    signed = signer.sign(payload)
    return urlsafe_base64_encode(signed.encode("utf-8"))


def _consume_onboard_sso_token(token):
    """
    Verifie le token SSO et renvoie l'instance `TibilletUser` cible, ou
    `None` en cas d'echec (signature, expiration, scope incorrect, user
    introuvable, deja consomme).

    Quatre garde-fous :
      1. `signer.unsign(..., max_age=120)` -> rejette signature invalide
         ET expiration > 120s.
      2. Scope : le payload demuxe doit commencer par `onboard_sso:`.
         Un token magic-link mail (scope different) est refuse.
      3. One-shot : `cache.add(redis_key, 1, timeout=120)` est atomique ;
         si la cle existe deja, c'est un rejeu, on refuse.
      4. User : on charge `User.objects.get(pk=user_pk)`. Si supprime
         entre-temps, on refuse.

    / Verifies the SSO token and returns the matching `TibilletUser`, or
    `None` on any failure (signature, expiry, wrong scope, missing user,
    already-consumed). Four guards: TimestampSigner with max_age=120s,
    scope check, atomic one-shot via cache.add(), user existence check.
    """
    # Imports locaux : on n'a besoin d'eux que sur le chemin SSO.
    # / Local imports: only needed on the SSO path.
    from django.contrib.auth import get_user_model
    from django.core.cache import caches
    from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
    from django.utils.http import urlsafe_base64_decode

    if not token:
        return None

    # Decode base64 -> string signe.
    # / Decode base64 -> signed string.
    try:
        signed = urlsafe_base64_decode(token).decode("utf-8")
    except (UnicodeDecodeError, ValueError):
        logger.info("Onboard SSO: token base64 invalide.")
        return None

    # Verifie signature + TTL.
    # / Verify signature + TTL.
    signer = TimestampSigner()
    try:
        payload = signer.unsign(signed, max_age=ONBOARD_SSO_TTL_SECONDS)
    except SignatureExpired:
        logger.info("Onboard SSO: token expire (TTL %ss).", ONBOARD_SSO_TTL_SECONDS)
        return None
    except BadSignature:
        logger.warning("Onboard SSO: signature invalide (tentative de forge ?).")
        return None

    # Verifie scope : le payload doit commencer par `onboard_sso:`. Sans
    # ce check, un token magic-link mail (scope different) pourrait servir.
    # / Scope check: payload must start with `onboard_sso:`. Without this,
    # a mail magic-link token (different scope) could be reused.
    prefix = f"{ONBOARD_SSO_SCOPE}:"
    if not payload.startswith(prefix):
        logger.warning(
            "Onboard SSO: scope invalide (payload='%s', attendu='%s*').",
            payload[:30], prefix,
        )
        return None

    user_pk_str = payload[len(prefix):]
    if not user_pk_str:
        logger.warning("Onboard SSO: pk vide dans le payload.")
        return None

    # One-shot via cache.add() — atomique entre workers. Si la cle existe
    # deja, c'est un rejeu (replay attack ou refresh trop tardif).
    # / Atomic one-shot via cache.add(). Existing key = replay attempt.
    # Alias "verrous" (settings.CACHES), sans ignore_exc : si memcached est en
    # panne, on a une erreur visible au lieu de refuser un jeton valide comme
    # un « rejeu ». / "verrous" alias: an outage raises instead of looking like a replay.
    cache_des_verrous = caches["verrous"]
    cache_key = f"onboard:sso:consumed:{_hash_for_cache(token)}"
    got_lock = cache_des_verrous.add(cache_key, "1", timeout=ONBOARD_SSO_TTL_SECONDS)
    if not got_lock:
        logger.warning(
            "Onboard SSO: token deja consomme (rejeu user_pk=%s).",
            user_pk_str,
        )
        return None

    # Charge l'utilisateur. Si supprime entre-temps : refuse.
    # / Load the user. If deleted in the meantime: refuse.
    User = get_user_model()
    try:
        user = User.objects.get(pk=user_pk_str)
    except (User.DoesNotExist, ValueError):
        logger.warning("Onboard SSO: user pk=%s introuvable.", user_pk_str)
        return None

    # Garde 5 — type d'utilisateur (defense en profondeur). Si jamais un
    # terminal a reussi a forger / capturer un token humain et que la
    # garde cote `_generate_onboard_sso_token` est buggee, on bloque ici
    # aussi. Le wizard ne sert qu'a creer un tenant, ce n'est jamais un
    # terminal qui le fait.
    # / Guard 5 — user type (defense in depth). Even if the generation-time
    # guard were buggy and a terminal got a human token, we block here.
    # Only humans create tenants via the wizard.
    from AuthBillet.models import TibilletUser

    if user.espece != TibilletUser.TYPE_HUM:
        logger.warning(
            "Onboard SSO: refus de consommer un token pour user pk=%s "
            "(espece=%s, attendu=HU).",
            user.pk, user.espece,
        )
        return None

    return user


def _consume_sso_in_request_if_present(request):
    """
    Sur ROOT, si la query string contient `?sso=<token>` :
      - consomme le token et logue l'utilisateur via Django session ;
      - retourne un `HttpResponseRedirect` vers le meme path mais SANS le
        param `sso` (URL propre dans l'history navigateur et le Referer).

    Renvoie `None` si :
      - pas de `sso=` en query (cas nominal) ;
      - token invalide (logge le motif, mais ne bloque pas le wizard :
        l'utilisateur sera juste considere comme anonyme).

    / On ROOT, if the query string contains `?sso=<token>`: consume +
    Django login, then return a 302 to the same path WITHOUT the `sso`
    param (clean URL). Returns `None` if no `sso=` or invalid token (we
    log the reason but don't block the wizard — user just stays anonymous).
    """
    token = request.GET.get(ONBOARD_SSO_QUERY_PARAM, "").strip()
    if not token:
        return None

    user = _consume_onboard_sso_token(token)
    if user is None:
        # Token invalide / expire / rejeu : on ne bloque pas, on retire
        # juste le param de l'URL pour ne pas le re-tenter en boucle.
        # / Invalid/expired/replayed token: don't block, just strip the
        # param to avoid retrying it in a loop.
        return _redirect_stripping_sso_param(request)

    # Login Django : backend explicite (cf. _finalize_otp_success).
    # / Django login: explicit backend (cf. _finalize_otp_success).
    from django.contrib.auth import login

    login(
        request, user,
        backend="django.contrib.auth.backends.ModelBackend",
    )
    logger.info(
        "Onboard SSO: user pk=%s logue via token transitoire (tenant -> ROOT).",
        user.pk,
    )
    return _redirect_stripping_sso_param(request)


def _redirect_stripping_sso_param(request):
    """
    Renvoie un 302 vers le path courant, query string nettoyee du param
    `sso`. Si la query string devient vide, on supprime aussi le `?`.

    / Returns a 302 to the current path with the `sso` param stripped.
    """
    from django.http import HttpResponseRedirect

    # `request.GET` est un QueryDict immuable ; on en fait une copie mutable.
    # / `request.GET` is immutable; copy it to mutate.
    params_copies = request.GET.copy()
    params_copies.pop(ONBOARD_SSO_QUERY_PARAM, None)
    suffix = f"?{params_copies.urlencode()}" if params_copies else ""
    target = f"{request.path}{suffix}"
    return HttpResponseRedirect(target)


def _redirect_to_root_if_tenant(request):
    """
    Si la personne ouvre le wizard ailleurs que sur le domaine racine, on la renvoie
    vers la meme adresse sur le tenant qui porte ce domaine.
    / If the wizard is opened anywhere but on the root domain, redirect to the same
    path on the tenant owning it.

    LOCALISATION : onboard/views.py

    Pourquoi : le wizard `base_wizard.html` etend `seo/base.html`, dont la navbar est
    celle du reseau TiBillet (Explorer, Documentation, logo TiBillet). Sur un lieu, elle
    remplacerait celle du lieu. Le wizard vit donc a une seule adresse.
    / The wizard uses the network navbar, so it lives at a single address.

    Le tenant de la racine est le schema `public`, ou la landing quand elle a recu ce
    domaine : voir `tenant_de_la_racine()` (Customers/models.py).
    / The root tenant is `public`, or the landing once it owns the domain.

    Le chemin complet est garde (identity / verify / ...), ainsi que la query string
    (`?invite=<code>`), pour ne pas casser les invitations.
    / Full path and query string are preserved.

    :return: None si on est deja sur la racine, sinon un HttpResponseRedirect
    """
    # Import local : evite de charger django.db.connection au top du module.
    # / Local import: avoid loading django.db.connection at module top.
    from django.db import connection
    from django.http import HttpResponseRedirect

    from Customers.models import tenant_de_la_racine

    # On compare les schemas : sous `schema_context()`, connection.tenant est un
    # FakeTenant, qui n'a pas de cle primaire.
    # / Compare schemas: under schema_context(), connection.tenant is a FakeTenant.
    racine = tenant_de_la_racine()
    if connection.schema_name == racine.schema_name:
        return None

    root_domain = racine.get_primary_domain().domain

    # Construit la query string cible : on conserve TOUS les params actuels
    # (ex: `?invite=abc`) et on injecte `?sso=<token>` si l'utilisateur est
    # authentifie. Cela permet de transporter son identite cross-domain
    # sans qu'il refasse OTP / login.
    # / Build the target query string: keep all current params (e.g.
    # `?invite=abc`) and add `?sso=<token>` if the user is authenticated.
    # This transports identity cross-domain without re-OTP / re-login.
    params_pour_root = request.GET.copy()
    if request.user.is_authenticated:
        # Token a TTL court (120s), one-shot, scope `onboard_sso:`. Cf.
        # `_generate_onboard_sso_token` pour le detail securite.
        # `_generate_onboard_sso_token` retourne `None` si l'utilisateur
        # n'est pas humain (terminal POS, android) : dans ce cas on ne
        # met pas de param `sso` -> l'utilisateur arrivera anonyme sur
        # ROOT et devra refaire le flow d'identite + OTP (normal).
        # / Short-TTL (120s), one-shot, scoped token. Returns None for
        # non-human users (terminals) — in which case we skip the param
        # and the user lands anonymous on ROOT.
        token = _generate_onboard_sso_token(request.user)
        if token is not None:
            params_pour_root[ONBOARD_SSO_QUERY_PARAM] = token
            logger.info(
                "Onboard: user authenticated on tenant '%s', issuing SSO "
                "token for ROOT redirect.",
                connection.schema_name,
            )

    query_string = params_pour_root.urlencode()
    suffix = f"?{query_string}" if query_string else ""
    target_url = f"https://{root_domain}{request.path}{suffix}"
    logger.info(
        "Onboard: redirecting from tenant '%s' to ROOT.",
        connection.schema_name,
    )
    return HttpResponseRedirect(target_url)


class OnboardViewSet(viewsets.ViewSet):
    """
    Wizard d'onboarding en 6 etapes pour creer un nouveau tenant.

    Routing tenant -> ROOT (decision mainteneur 2026-05-16) : le wizard
    est techniquement SHARED (URLs branchees dans urls_public ET dans les
    schemas tenants), mais on ne le SERT que depuis ROOT. Si un utilisateur
    arrive depuis un tenant (lien footer "Creer son espace"), `dispatch()`
    le redirige vers le meme path sur `https://<root_domain>/onboard/...`.
    Cf. helper `_redirect_to_root_if_tenant`.

    / 6-step onboarding wizard. Tenant -> ROOT routing (maintainer choice
    2026-05-16): the wizard is technically SHARED but only SERVED from ROOT.
    A user landing from a tenant is redirected to the same path on ROOT
    via `dispatch()`. See `_redirect_to_root_if_tenant` helper.
    """

    # Le wizard est public : pas d'authentification requise pour commencer
    # un brouillon. L'utilisateur s'authentifiera via l'OTP en step 2.
    # / The wizard is public: no auth required to start a draft. The user
    # authenticates via the OTP at step 2.
    permission_classes = [permissions.AllowAny]

    def dispatch(self, request, *args, **kwargs):
        """
        Garde commune a toutes les actions du ViewSet.

        Sequence :
          1. Sur ROOT, si la query contient `?sso=<token>`, on consomme le
             token, on logue l'utilisateur, puis 302 vers le meme path
             SANS le param `sso` (nettoie l'URL navigateur). Cf.
             `_consume_sso_in_request_if_present`.
          2. Sur un tenant, on redirige vers ROOT (avec un token SSO en
             query string si l'utilisateur etait deja authentifie). Cf.
             `_redirect_to_root_if_tenant`.
          3. Sinon, on laisse passer vers l'action demandee.

        / Common guard. Order matters:
          1. On ROOT with `?sso=<token>`: consume + login + clean redirect.
          2. On tenant: redirect to ROOT (with SSO if authenticated).
          3. Otherwise pass through.
        """
        # 1. Consommation du token SSO si present (uniquement sur ROOT,
        # le helper retourne None si pas de param `sso=`).
        # / 1. Consume SSO token if present (only on ROOT — returns None
        # if no `sso=` param).
        sso_redirect = _consume_sso_in_request_if_present(request)
        if sso_redirect is not None:
            return sso_redirect

        # 2. Redirect tenant -> ROOT si on n'est pas deja sur ROOT.
        # / 2. Redirect tenant -> ROOT if we're not already on ROOT.
        redirect_to_root = _redirect_to_root_if_tenant(request)
        if redirect_to_root is not None:
            return redirect_to_root

        return super().dispatch(request, *args, **kwargs)

    # ------------------------------------------------------------------
    # Root : redirige vers la step courante (Task 9 + refactor Task 10).
    # / Root: redirect to current step (Task 9 + Task 10 refactor).
    # ------------------------------------------------------------------

    def root(self, request):
        """
        GET `/onboard/` — point d'entree du wizard.

        Comportement :
          - Pas de brouillon en session -> redirige vers `onboard-identity`.
          - Brouillon en session -> redirige vers `onboard-<wc.current_step>`
            via la table `STEP_TO_URL_NAME`.

        / GET `/onboard/` — wizard entry point.
          - No draft in session -> redirect to `onboard-identity`.
          - Draft in session -> redirect to `onboard-<wc.current_step>`
            via the `STEP_TO_URL_NAME` table.
        """
        wc = _get_or_none_wc(request)
        if wc is None:
            logger.debug("Onboard root hit without draft in session, -> identity.")
            return redirect("onboard-identity")

        logger.debug(
            "Onboard root hit with draft uuid=%s step=%s",
            wc.uuid, wc.current_step,
        )
        return _redirect_to_current_step(request, wc)

    # ------------------------------------------------------------------
    # Helper interne pour les placeholders des steps 11-15.
    # / Internal helper for placeholders of steps 11-15.
    # ------------------------------------------------------------------

    def _placeholder(self, request, step_name, todo_task):
        """
        Reponse HTML minimale pour une step pas encore implementee.
        Utilise un `data-testid="onboard-step-<step>-placeholder"` pour
        que les tests automatises distinguent un placeholder d'un vrai
        rendu. / Minimal HTML response for not-yet-implemented steps.
        Uses a `data-testid` so automated tests can tell apart a
        placeholder from a real render.
        """
        html = (
            f'<!doctype html><html><body>'
            f'<h1 data-testid="onboard-step-{step_name}-placeholder">'
            f'Step {step_name} &mdash; TODO {todo_task}'
            f'</h1></body></html>'
        )
        return HttpResponse(html)

    # ------------------------------------------------------------------
    # Step 1 — Identity (Task 10).
    # ------------------------------------------------------------------

    def get_throttles(self):
        """
        Throttle dynamique selon `self.action`.

        Nécessaire car le ViewSet est expose via `OnboardViewSet.as_view(
        {"post": "identity"})` direct dans `urls.py` (pas via DefaultRouter
        ni via le routing automatique de `@action`). Du coup l'argument
        `throttle_classes=[...]` du decorateur `@action` est ignore par
        DRF (il n'est consulte que par le routing auto).

        On override `get_throttles()` pour restaurer ce comportement.
        Pour l'instant : seul `identity` a un throttle (anti-spam creation
        WC). Ajouter ici si d'autres actions ont besoin.

        / Dynamic throttle by `self.action`. Required because the ViewSet
        is exposed via direct `as_view({"post": "identity"})` in urls.py
        (not via DefaultRouter or `@action` auto-routing). DRF only reads
        the `@action` `throttle_classes` argument from auto-routing.
        Override `get_throttles()` to restore the behavior.
        """
        if getattr(self, "action", None) == "identity":
            return [IdentityPostRateThrottle()]
        return super().get_throttles()

    @action(detail=False, methods=["GET", "POST"], url_path="identity")
    def identity(self, request):
        """
        GET  `/onboard/identity/` -> rend le formulaire d'identite.
        POST `/onboard/identity/` -> valide, cree le brouillon, declenche
        l'envoi de l'OTP, et redirige vers la step suivante :
          - `onboard-venue` si l'utilisateur est deja authentifie + email
            verifie (skip OTP),
          - `onboard-verify` sinon.

        Code d'invitation optionnel via `?invite=<code>` :
          - Si valide -> attache l'invitation au WC.
          - Si invalide -> ignore silencieusement (l'utilisateur continue
            sans invitation, pas d'erreur visible).

        / GET `/onboard/identity/` -> renders the identity form.
        POST `/onboard/identity/` -> validates, creates the draft, sends
        the OTP, and redirects to the next step:
          - `onboard-venue` if user already authenticated + email verified
            (skip OTP),
          - `onboard-verify` otherwise.

        Optional invitation code via `?invite=<code>`:
          - Valid -> attach the invitation to the WC.
          - Invalid -> silently ignored.
        """
        wc = _get_or_none_wc(request)

        # Lecture eventuelle d'un code d'invitation en query string.
        # / Optionally read invitation code from query string.
        invite_code = request.GET.get("invite", "").strip()
        invitation = None
        if invite_code:
            # Import local : evite de charger onboard.models au top du
            # module si l'utilisateur n'utilise pas d'invitation.
            # / Local import: avoid loading onboard.models at module-top
            # if no invitation is used.
            from onboard.models import OnboardInvitation
            invitation = OnboardInvitation.objects.filter(
                code=invite_code,
            ).first()
            if invitation and not invitation.is_valid():
                # Invitation expiree ou deja utilisee : on ignore silencieusement.
                # / Expired or already-used invitation: silently ignored.
                invitation = None

        if request.method == "GET":
            initial = {}
            # Priorite 1 : pre-remplit depuis le brouillon en session (cas
            # resume / retour en arriere). / Priority 1: pre-fill from
            # the in-session draft (resume / back nav).
            if wc:
                initial = {
                    "email": wc.email,
                    "first_name": wc.first_name,
                    "last_name": wc.last_name,
                }
            # Priorite 2 : si l'utilisateur est deja authentifie (cas user
            # qui reviennt sur le wizard apres avoir deja un compte TiBillet),
            # on pre-remplit email/first_name/last_name depuis son profil
            # SANS ecraser un eventuel brouillon (priorite 1 garde le focus).
            # Si email_valid + email matchant, le `skip_otp` du POST
            # bypassera la verification — l'utilisateur ne re-tape pas l'OTP.
            # / Priority 2: if the user is already authenticated, pre-fill
            # email/first_name/last_name from their profile WITHOUT
            # overwriting an existing draft. If email_valid + matching email,
            # the POST `skip_otp` branch will bypass verification.
            if request.user.is_authenticated and not wc:
                initial.setdefault("email", request.user.email)
                initial.setdefault(
                    "first_name", getattr(request.user, "first_name", "") or "",
                )
                initial.setdefault(
                    "last_name", getattr(request.user, "last_name", "") or "",
                )
            return render(request, "onboard/steps/01_identity.html", {
                "step": "identity",
                "initial": initial,
                "invitation": invitation,
            })

        # === POST ===
        # Imports locaux pour eviter une dependance circulaire au chargement
        # de l'app onboard. / Local imports to avoid circular import.
        from onboard.serializers import OnboardIdentitySerializer

        serializer = OnboardIdentitySerializer(data=request.data)
        if not serializer.is_valid():
            # 422 + re-rendu du formulaire avec les erreurs et les valeurs saisies.
            # / 422 + re-render the form with errors and submitted values.
            # `request.data` est un QueryDict immuable ; on en fait un dict
            # mutable pour pouvoir le passer comme `initial`.
            # / `request.data` is an immutable QueryDict; convert to a
            # mutable dict to pass as `initial`.
            initial_from_post = {
                key: request.data.get(key, "")
                for key in (
                    "email", "first_name", "last_name",
                )
            }
            return render(request, "onboard/steps/01_identity.html", {
                "step": "identity",
                "errors": serializer.errors,
                "initial": initial_from_post,
                "invitation": invitation,
            }, status=422)

        data = serializer.validated_data

        # Cas user authentifie + email_valid + memes emails : on saute l'OTP.
        # / Authenticated user + verified email + matching addresses -> skip OTP.
        skip_otp = (
            request.user.is_authenticated
            and getattr(request.user, "email_valid", False)
            and request.user.email.lower() == data["email"].lower()
        )

        # Capture la langue UI au POST pour la reutiliser dans les mailers
        # Celery (qui n'ont pas de `request` pour deduire la langue). Sans
        # ce snapshot, le sujet du mail OTP / ready est rendu dans la langue
        # par defaut du worker (LANGUAGE_CODE='en' par defaut dans
        # settings.py) meme si l'utilisateur a fait tout le wizard en FR.
        # / Capture UI language at POST so Celery mailers can re-activate it
        # later — workers have no `request` to infer language. Without this,
        # OTP/ready email subjects fall back to the worker's default locale.
        from django.utils.translation import get_language
        ui_language = get_language() or "fr"

        # `timezone` sert au cooldown OTP plus bas. Import local : coherent
        # avec le reste du module (cf. _generate_and_send_otp_for_wc).
        # / `timezone` is used by the OTP cooldown below. Local import.
        from django.utils import timezone

        # Persistance du brouillon dans le schema `meta`.
        # / Persist the draft in the `meta` schema.
        #
        # DEDUP PAR EMAIL : avant de creer un nouveau brouillon, on cherche
        # un brouillon NON confirme deja ouvert pour ce meme email. Sans
        # cette etape, chaque re-soumission du formulaire (double-clic,
        # refresh-and-resubmit, page lente, bot) creait un nouveau
        # WaitingConfiguration ET declenchait un nouvel OTP : on a observe
        # des cascades de ~12 mails en quelques secondes pour le meme email.
        # On ne reutilise QUE les brouillons non confirmes ; la branche
        # `skip_otp` (user authentifie + email valide) repart toujours sur
        # un brouillon neuf (pas d'OTP, redirection directe vers Venue).
        # / EMAIL DEDUP: before creating a draft, reuse an existing
        # UNCONFIRMED draft for the same email. Without this, every re-submit
        # created a new WaitingConfiguration + a new OTP -> bursts of ~12
        # mails in seconds. Only unconfirmed drafts are reused.
        with schema_context("meta"):
            brouillon_existant = None
            if not skip_otp:
                brouillon_existant = (
                    WaitingConfiguration.objects
                    .filter(email__iexact=data["email"], email_confirmed=False)
                    .order_by("-datetime")
                    .first()
                )

            if brouillon_existant is not None:
                # Reutilisation : on rafraichit prenom/nom/langue/invitation
                # sans creer de doublon. L'etape repasse a Verify.
                # / Reuse: refresh first/last name, language, invitation; no
                # duplicate row. Step goes back to Verify.
                wc = brouillon_existant
                WaitingConfiguration.objects.filter(uuid=wc.uuid).update(
                    first_name=data["first_name"],
                    last_name=data["last_name"],
                    language=ui_language,
                    invitation=invitation,
                    current_step=WaitingConfiguration.STEP_VERIFY,
                )
            else:
                wc = WaitingConfiguration.objects.create(
                    # Le nom et le domaine sont saisis à l'étape « Votre lieu »
                    # (STEP_VENUE), après la vérification email. On crée donc le
                    # brouillon avec un nom vide, complété à cette étape.
                    # / Name and domain are entered at the "Your venue" step
                    # (STEP_VENUE), after email verification. The draft starts
                    # with an empty name, completed there.
                    organisation="",
                    email=data["email"],
                    dns_choice=None,
                    first_name=data["first_name"],
                    last_name=data["last_name"],
                    # `phone` est obligatoire dans le modele historique. On le
                    # laisse vide ici (sera saisi plus tard) — le champ accepte
                    # max_length=20 mais pas blank=True. En l'absence de
                    # contrainte DB stricte (CharField), une chaine vide passe.
                    # / `phone` is required by the legacy model; we leave it
                    # empty (filled later). CharField without NOT NULL
                    # constraint accepts an empty string.
                    phone="",
                    language=ui_language,
                    email_confirmed=skip_otp,
                    current_step=(
                        WaitingConfiguration.STEP_VENUE if skip_otp
                        else WaitingConfiguration.STEP_VERIFY
                    ),
                    invitation=invitation,
                )

        # Envoi de l'OTP avec COOLDOWN 60s (refacto 2026-05-15 + dedup
        # 2026-06-15). On n'envoie un mail QUE si aucun OTP n'a ete expedie
        # a ce brouillon dans les 60 dernieres secondes : l'OTP en cours
        # reste valide, inutile d'en empiler un nouveau a chaque clic. Sur
        # un brouillon neuf, `otp_sent_at` vaut None -> on envoie. Sur un
        # brouillon reutilise recent -> on saute l'envoi. Le bouton
        # "Renvoyer" (resend_otp) reste disponible une fois le cooldown
        # ecoule. Branche `skip_otp` : pas d'OTP du tout.
        # / OTP send with 60s COOLDOWN. Only send if no OTP was sent to this
        # draft in the last 60s — the current OTP stays valid. New draft:
        # `otp_sent_at` is None -> send. Recently-reused draft -> skip.
        if not skip_otp:
            otp_envoye_recemment = False
            if wc.otp_sent_at is not None:
                secondes_depuis_dernier_envoi = (
                    timezone.now() - wc.otp_sent_at
                ).total_seconds()
                otp_envoye_recemment = (
                    secondes_depuis_dernier_envoi < OTP_RESEND_COOLDOWN_SECONDS
                )
            if not otp_envoye_recemment:
                _generate_and_send_otp_for_wc(wc, is_resend=False)

        _set_session_wc(request, wc)
        return redirect(
            "onboard-venue" if skip_otp else "onboard-verify",
        )

    # ------------------------------------------------------------------
    # Placeholders pour les steps 11-15 (a remplacer dans leurs tasks).
    # / Placeholders for steps 11-15 (to be replaced in their tasks).
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Step 2 — Verify OTP (Task 11).
    # ------------------------------------------------------------------

    @action(detail=False, methods=["GET", "POST"], url_path="verify")
    def verify(self, request):
        """
        GET  `/onboard/verify/` -> rend le formulaire de saisie OTP.
        POST `/onboard/verify/` -> verifie le code, met a jour le brouillon,
        et redirige vers `onboard-venue`.

        Securite :
          - Apres 5 tentatives ratees -> compte verrouille (status 422).
          - OTP expire (otp_expires_at < now) -> 422 + message "code expire".
          - OTP errone -> incremente `otp_attempts` + 422.
          - OTP correct -> `email_confirmed=True`, purge `otp_hash`, et
            cree le `TibilletUser` si absent (`get_or_create_user`).

        / GET `/onboard/verify/` -> renders OTP entry form.
        POST `/onboard/verify/` -> verifies the code, updates the draft,
        redirects to `onboard-venue`.

        Security:
          - After 5 failed attempts -> account locked (status 422).
          - Expired OTP -> 422 + "expired" message.
          - Wrong OTP -> increments `otp_attempts` + 422.
          - Correct OTP -> `email_confirmed=True`, purges `otp_hash`, and
            creates the `TibilletUser` if absent.
        """
        wc = _get_or_none_wc(request)
        if wc is None:
            # Pas de brouillon en session : on renvoie vers la step 1.
            # / No draft in session: redirect to step 1.
            return redirect("onboard-identity")

        if request.method == "GET":
            return render(request, "onboard/steps/02_verify.html", {
                "step": "verify",
                "email": wc.email,
                # `has_pending_otp` permet au template d'adapter le label :
                # "Recevoir le code" si pas encore envoye, "Renvoyer" sinon.
                # / Lets the template adapt the label: "Receive the code"
                # before any send, "Resend" afterwards.
                "has_pending_otp": bool(wc.otp_hash),
            })

        # === POST ===
        # Imports locaux pour eviter une dependance circulaire au chargement
        # de l'app onboard. / Local imports to avoid circular import.
        from django.conf import settings
        from django.utils import timezone

        from onboard.serializers import OnboardVerifySerializer
        from onboard.services import verify_otp

        # Bypass DEBUG (feedback mainteneur 2026-05-15) : en mode dev local
        # on n'a pas toujours de worker Celery actif pour envoyer l'OTP par
        # email. On accepte donc tout code 6 chiffres saisi sans verifier.
        # Le user peut donc avancer dans le wizard sans dependance Celery.
        # En prod (DEBUG=False), le check OTP normal s'applique.
        # / DEBUG bypass (maintainer feedback 2026-05-15): local dev may
        # not have a running Celery worker to send OTP emails. We accept
        # any 6-digit code without verifying. The user can thus progress
        # in the wizard without a Celery dependency. In prod (DEBUG=False)
        # the regular OTP check applies.
        if settings.DEBUG:
            serializer = OnboardVerifySerializer(data=request.data)
            if not serializer.is_valid():
                return render(request, "onboard/steps/02_verify.html", {
                    "step": "verify",
                    "email": wc.email,
                    "has_pending_otp": bool(wc.otp_hash),
                    "errors": serializer.errors,
                }, status=422)
            logger.warning(
                "DEBUG: OTP check bypassed for WC %s (settings.DEBUG=True)",
                wc.uuid,
            )
            # Meme finalisation que la branche prod (helper partage) : update
            # WC + creation/activation user + login Django. Sans login() ici,
            # `place` GET redirigeait vers identity car le garde
            # `_get_confirmed_wc_or_redirect` exige `request.user.is_authenticated`.
            # / Same post-success finalisation as the prod branch (shared
            # helper): update WC + create/activate user + Django login.
            # Without login() here, `place` GET would redirect to identity
            # because `_get_confirmed_wc_or_redirect` requires authentication.
            user = _finalize_otp_success(request, wc)
            if user is None:
                return render(request, "onboard/steps/02_verify.html", {
                    "step": "verify",
                    "email": wc.email,
                    "has_pending_otp": bool(wc.otp_hash),
                    "errors": {"otp": [_("Email error on user account.")]},
                }, status=422)
            return redirect("onboard-venue")

        serializer = OnboardVerifySerializer(data=request.data)
        if not serializer.is_valid():
            # Format invalide (pas 6 chiffres) -> 422 + re-rendu avec erreurs.
            # / Invalid format (not 6 digits) -> 422 + re-render with errors.
            return render(request, "onboard/steps/02_verify.html", {
                "step": "verify",
                "email": wc.email,
                "has_pending_otp": bool(wc.otp_hash),
                "errors": serializer.errors,
            }, status=422)

        # Verrou apres 5 tentatives ratees (anti brute-force).
        # / Lock after 5 failed attempts (anti brute-force).
        if wc.otp_attempts >= 5:
            return render(request, "onboard/steps/02_verify.html", {
                "step": "verify",
                "email": wc.email,
                "has_pending_otp": bool(wc.otp_hash),
                "errors": {"otp": [_(
                    "Account locked: too many wrong attempts."
                )]},
                "locked": True,
            }, status=422)

        # Pas encore de code genere : l'user a saisi un code sans avoir
        # clique "Recevoir le code" (Mod 1 — OTP envoye seulement sur clic).
        # / No code generated yet: the user submitted before clicking
        # "Receive the code" (Mod 1 — OTP sent only on explicit click).
        if not wc.otp_hash:
            return render(request, "onboard/steps/02_verify.html", {
                "step": "verify",
                "email": wc.email,
                "has_pending_otp": bool(wc.otp_hash),
                "errors": {"otp": [_(
                    "No code requested yet. Click \"Receive the code\" first."
                )]},
            }, status=422)

        # OTP expire : sortie immediate, pas d'incrementation d'attempts.
        # / Expired OTP: immediate exit, no attempt increment.
        if wc.otp_expires_at is None or wc.otp_expires_at < timezone.now():
            return render(request, "onboard/steps/02_verify.html", {
                "step": "verify",
                "email": wc.email,
                "has_pending_otp": bool(wc.otp_hash),
                "errors": {"otp": [_("OTP expired. Please request a new code.")]},
            }, status=422)

        # Verification du code : on hash le saisi et on compare au hash stocke.
        # / Verify the code: hash the input and compare to the stored hash.
        if not verify_otp(serializer.validated_data["otp"], wc.otp_hash):
            # Code incorrect : incrementation atomique via .update() pour
            # eviter les race conditions (deux requetes simultanees).
            # / Wrong code: atomic increment via .update() to avoid races.
            with schema_context("meta"):
                WaitingConfiguration.objects.filter(uuid=wc.uuid).update(
                    otp_attempts=wc.otp_attempts + 1,
                )
            return render(request, "onboard/steps/02_verify.html", {
                "step": "verify",
                "email": wc.email,
                "has_pending_otp": bool(wc.otp_hash),
                "errors": {"otp": [_("Wrong code.")]},
            }, status=422)

        # === Succes ===
        # Finalisation : update WC + creation/activation user + login Django.
        # Helper partage avec la branche DEBUG pour garantir un comportement
        # identique (sinon le garde `_get_confirmed_wc_or_redirect` de la
        # step suivante echoue et l'utilisateur est renvoye sur identity).
        # / Post-success finalisation: update WC + create/activate user +
        # Django login. Shared helper with the DEBUG branch to guarantee
        # identical behaviour (otherwise `_get_confirmed_wc_or_redirect`
        # of the next step fails and the user is sent back to identity).
        user = _finalize_otp_success(request, wc)
        if user is None:
            # Cas extreme : email_error sur un user existant (cf. utils.py).
            # On bloque ici plutot qu'au step suivant. / Edge case: email_error
            # on existing user — block here rather than next step.
            return render(request, "onboard/steps/02_verify.html", {
                "step": "verify",
                "email": wc.email,
                "has_pending_otp": bool(wc.otp_hash),
                "errors": {"otp": [_("Email error on user account.")]},
            }, status=422)

        return redirect("onboard-venue")

    # ------------------------------------------------------------------
    # Step 2bis — Resend OTP (Task 11).
    # ------------------------------------------------------------------

    @action(detail=False, methods=["POST"], url_path="resend-otp")
    def resend_otp(self, request):
        """
        POST `/onboard/resend-otp/` — regenere un OTP et le renvoie par mail.

        Rate-limit Redis : max 3 envois par heure par IP. Au dela, on
        renvoie un partial HTMX 429 ("trop d'envois, reessayer plus tard").

        Cote brouillon : on regenere `otp_hash` + `otp_expires_at`, on
        remet `otp_attempts=0` (l'utilisateur a un nouveau quota) et on
        incremente `otp_resend_count` (audit).

        / POST `/onboard/resend-otp/` — regenerates an OTP and re-sends it.

        Redis rate-limit: max 3 sends per hour per IP. Beyond that, we
        return a 429 HTMX partial ("too many sends, try later").

        Draft-side: regenerate `otp_hash` + `otp_expires_at`, reset
        `otp_attempts=0` (fresh quota for the user), and bump
        `otp_resend_count` (audit).
        """
        wc = _get_or_none_wc(request)
        if wc is None:
            # Pas de brouillon en session : 404 (l'utilisateur doit recommencer).
            # / No draft in session: 404 (user must restart).
            return HttpResponse(status=404)

        # Imports locaux : evite la dependance circulaire et le cout au
        # chargement du module. / Local imports: avoid circular dep + load cost.
        from django.core.cache import cache
        from django.utils import timezone

        from AuthBillet.utils import get_client_ip

        # Garde 1 — Cooldown WC : empeche un user de spammer "Renvoyer"
        # sur le meme brouillon (ex. double-clic accidentel ou refresh).
        # 60s entre 2 envois pour le meme WC. Independant du rate-limit IP.
        # / Guard 1 — WC cooldown: prevents the user from spamming "Resend"
        # on the same draft. 60s between two sends for the same WC.
        if wc.otp_sent_at is not None:
            seconds_since_last_send = (
                timezone.now() - wc.otp_sent_at
            ).total_seconds()
            if seconds_since_last_send < OTP_RESEND_COOLDOWN_SECONDS:
                seconds_remaining = int(
                    OTP_RESEND_COOLDOWN_SECONDS - seconds_since_last_send,
                )
                return render(
                    request,
                    "onboard/partials/resend_cooldown.html",
                    {"seconds_remaining": seconds_remaining},
                    status=429,
                )

        # Garde 2 — Rate-limit Redis par vraie IP client. On utilise
        # `get_client_ip` qui lit `HTTP_X_FORWARDED_FOR` derriere le proxy
        # (Traefik/nginx). Sans ca, `REMOTE_ADDR` brut serait l'IP du proxy
        # et tous les utilisateurs partageraient le meme bucket — un seul
        # attaquant pourrait bloquer les renvois OTP de toute la plateforme.
        # TTL 1h, compteur incremente a chaque demande.
        # / Guard 2 — Per-real-IP Redis rate-limit. Uses `get_client_ip`
        # (X-Forwarded-For aware) so all users don't share the proxy IP
        # bucket. 1h TTL.
        ip = get_client_ip(request) or "unknown"
        cache_key = f"onboard:resend:{ip}"
        count = cache.get(cache_key, 0)
        if count >= 3:
            return render(
                request, "onboard/partials/resend_blocked.html", status=429,
            )
        # cache.set avec TTL 3600s : la fenetre se renouvelle automatiquement.
        # / cache.set with 3600s TTL: window auto-renews.
        cache.set(cache_key, count + 1, 3600)

        # Generation + envoi via le helper partage avec `identity` POST.
        # `is_resend=True` -> incremente `otp_resend_count` pour l'audit.
        # / Generate + send via the helper shared with `identity` POST.
        # `is_resend=True` -> increments `otp_resend_count` for audit.
        _generate_and_send_otp_for_wc(wc, is_resend=True)
        return render(request, "onboard/partials/resend_sent.html")

    # ------------------------------------------------------------------
    # Étape 3 — Votre lieu : nom, adresse web, adresse facultative.
    # / Step 3 — Your venue: name, web address, optional address.
    # ------------------------------------------------------------------

    @action(detail=False, methods=["GET", "POST"], url_path="venue")
    def venue(self, request):
        """
        GET  `/onboard/venue/` -> formulaire « Votre lieu ».
        POST `/onboard/venue/` -> enregistre le brouillon et lance la création du lieu.
        / GET renders the "Your venue" form. POST saves the draft and starts the creation.

        LOCALISATION : onboard/views.py

        Pré-requis : e-mail confirmé et personne connectée
        (`_get_confirmed_wc_or_redirect`).

        FLUX du POST :
        1. `OnboardVenueSerializer` valide le nom, l'adresse web et l'adresse ;
        2. le brouillon (schéma `meta`) est mis à jour et passe à « launch » ;
        3. `create_tenant_from_draft` (Celery) crée le lieu ;
        4. redirection vers `onboard-launch`, la page d'attente.
        """
        wc, redirect_response = _get_confirmed_wc_or_redirect(request)
        if redirect_response is not None:
            return redirect_response

        # Imports locaux pour eviter une dependance circulaire au chargement
        # de l'app onboard. / Local imports to avoid circular import.
        from onboard.serializers import DNS_CHOICES, OnboardVenueSerializer
        from onboard.tasks import create_tenant_from_draft

        # Suffixes DNS proposes : la meme liste que celle validee par le serializer.
        # / Offered DNS suffixes: same list as the serializer validates.
        dns_choices = list(DNS_CHOICES)

        if request.method == "GET":
            # Un brouillon peut porter un ancien suffixe qui n'est plus propose :
            # on retombe alors sur le 1er suffixe disponible.
            # / A draft may hold a suffix no longer offered: fall back to the 1st.
            dns_choice_initial = wc.dns_choice
            if dns_choice_initial not in dns_choices:
                dns_choice_initial = dns_choices[0]

            return render(request, "onboard/steps/03_venue.html", {
                "step": "venue", "wc": wc,
                "dns_choices": dns_choices,
                "initial": {
                    "name": wc.organisation,
                    "slug": wc.slug,
                    "dns_choice": dns_choice_initial,
                    "street_address": wc.street_address,
                    "postal_code": wc.postal_code,
                    "address_locality": wc.address_locality,
                    "place_latitude": wc.latitude,
                    "place_longitude": wc.longitude,
                },
            })

        # === POST ===
        serializer = OnboardVenueSerializer(data=request.data)
        if not serializer.is_valid():
            # 422 : on rend la saisie telle quelle, pour que rien ne soit perdu.
            # / 422: echo the input back so nothing is lost.
            saisie_rendue = {
                champ: request.data.get(champ, "")
                for champ in (
                    "name", "slug", "dns_choice",
                    "street_address", "postal_code", "address_locality",
                    "place_latitude", "place_longitude",
                )
            }
            return render(request, "onboard/steps/03_venue.html", {
                "step": "venue", "wc": wc,
                "dns_choices": dns_choices,
                "errors": serializer.errors, "initial": saisie_rendue,
            }, status=422)

        data = serializer.validated_data
        with schema_context("meta"):
            WaitingConfiguration.objects.filter(uuid=wc.uuid).update(
                organisation=data["name"],
                slug=data["slug"],
                dns_choice=data["dns_choice"],
                street_address=data["street_address"],
                postal_code=data["postal_code"],
                address_locality=data["address_locality"],
                address_country=data["address_country"],
                latitude=data["place_latitude"],
                longitude=data["place_longitude"],
                current_step=WaitingConfiguration.STEP_LAUNCH,
            )

        # `wc_uuid` en str : Celery serialise mal les UUID en JSON. Un double envoi est
        # sans risque : la tache pose un verrou et verifie que le lieu n'existe pas deja.
        # / `wc_uuid` as str for Celery JSON. Double sends are safe: the task is idempotent.
        create_tenant_from_draft.delay(wc_uuid=str(wc.uuid))
        return redirect("onboard-launch")

    # ------------------------------------------------------------------
    # Étape 4 — Launch + status polling + retry (Task 15).
    # ------------------------------------------------------------------

    @action(detail=False, methods=["GET", "POST"], url_path="launch")
    def launch(self, request):
        """
        GET `/onboard/launch/` -> rend la page de lancement.

        La page contient :
          - le recapitulatif des choix de l'utilisateur,
          - une mention du carrousel d'inspirations (Task 19 finalisera),
          - un container `#status` qui poll `/onboard/launch/status/`
            toutes les 2 secondes via HTMX.

        Pre-requis : brouillon en session ET `email_confirmed=True`. Sinon
        -> redirection silencieuse vers `onboard-identity` (l'utilisateur
        ne doit pas pouvoir contourner la verification OTP).

        Cette vue NE declenche PAS la task `create_tenant_from_draft` :
        l'etape « Votre lieu » (POST `/onboard/venue/`) l'a deja
        enqueuee. `launch` est purement un ecran d'attente / suivi.

        / GET `/onboard/launch/` -> renders the launch page.

        The page contains:
          - recap of user choices,
          - mention of the inspiration carousel (Task 19),
          - `#status` container polling `/onboard/launch/status/` every
            2 seconds via HTMX.

        Prerequisite: draft in session AND `email_confirmed=True`.
        Otherwise -> silent redirect to `onboard-identity`.

        This view does NOT enqueue `create_tenant_from_draft`: the venue
        step (POST `/onboard/venue/`) already did. `launch`
        is purely a status / waiting screen.
        """
        wc, redirect_response = _get_confirmed_wc_or_redirect(request)
        if redirect_response is not None:
            return redirect_response

        # Mod 4 (feedback mainteneur 2026-05-15) : chaque chargement de la
        # page launch (re-)enqueue la task de creation tenant tant qu'elle
        # n'a pas reussi. La task est idempotente via un claim Redis
        # (`onboard:create_tenant_claim:<uuid>`, TTL 5min), donc un double
        # appel est safe. Cela rend le wizard plus robuste : si Celery
        # avait perdu le message ou si l'utilisateur recharge apres avoir
        # vu une erreur, on relance proprement.
        # On stocke le timestamp de demarrage du polling dans la session
        # pour que `launch_status` puisse calculer le timeout 5min (Mod 5).
        # / Mod 4 (maintainer feedback): every load of launch (re-)enqueues
        # the creation task until success. The task is idempotent via a
        # Redis claim, so double-calls are safe. Also store the polling
        # start time in session for the 5-min timeout (Mod 5).
        if wc.tenant_id is None and not wc.error_message:
            from django.utils import timezone
            from onboard.tasks import create_tenant_from_draft
            create_tenant_from_draft.delay(wc_uuid=str(wc.uuid))
            # On (re)initialise le timestamp de polling seulement si
            # absent : un refresh ne reset pas la fenetre des 5 min.
            # / Init polling timestamp only if missing: a refresh does
            # not reset the 5-min window.
            if "onboard_polling_started_at" not in request.session:
                request.session["onboard_polling_started_at"] = timezone.now().isoformat()
                request.session.modified = True

        return render(request, "onboard/steps/06_launch.html", {
            "step": "launch",
            "wc": wc,
        })

    @action(detail=False, methods=["GET"], url_path="launch/status")
    def launch_status(self, request):
        """
        GET `/onboard/launch/status/` -> partial HTMX d'etat (polled 2s).

        Lit le brouillon en session, le re-charge depuis le schema `meta`
        (refresh_from_db) pour avoir les derniers champs ecrits par la
        task Celery `create_tenant_from_draft`, puis selectionne un des
        trois partiels selon l'etat :

          - `wc.error_message` non vide -> `status_error.html` (polling
            s'arrete, bouton "Réessayer" propose).
          - `wc.tenant_id` non null -> `status_done.html` (polling
            s'arrete, lien vers l'admin du nouveau tenant).
          - Sinon -> `status_progress.html` (polling continue).

        Pre-requis : brouillon en session. Sans WC en session, on renvoie
        404 (la page parente fera reapparaitre le wizard a l'identity).

        / GET `/onboard/launch/status/` -> HTMX status partial (polled 2s).

        Reads the session draft, refreshes from the `meta` schema (to see
        the latest fields written by the Celery task
        `create_tenant_from_draft`), then picks one of three partials:

          - non-empty `wc.error_message` -> `status_error.html` (polling
            stops, retry button shown).
          - non-null `wc.tenant_id` -> `status_done.html` (polling stops,
            admin link shown).
          - Otherwise -> `status_progress.html` (polling continues).

        Prerequisite: draft in session. Without WC, returns 404.
        """
        wc = _get_or_none_wc(request)
        if wc is None:
            # Pas de brouillon : 404 (HTMX recevra une erreur, la page
            # parente affichera son etat initial).
            # / No draft: 404 (HTMX will show an error; parent page falls
            # back to its initial state).
            return HttpResponse(status=404)

        # Refresh from DB : la task Celery a pu ecrire `tenant`,
        # `error_message`, etc. depuis le dernier render. On force le
        # schema `meta` (WaitingConfiguration y vit).
        # / Refresh from DB: the Celery task may have written `tenant` or
        # `error_message` since the last render. Force `meta` schema
        # (WaitingConfiguration lives there).
        with schema_context("meta"):
            wc.refresh_from_db()

        # === Cas 1 : erreur ===
        # Priorite sur `tenant_id` car la task peut, dans de rares cas,
        # ecrire les deux (erreur post-creation). On preferera afficher
        # l'erreur pour que l'utilisateur en soit informe.
        # / Case 1: error. Priority over `tenant_id` since the task may
        # rarely write both (post-creation error). Show the error so the
        # user knows.
        if wc.error_message:
            return render(request, "onboard/partials/status_error.html", {
                "wc": wc,
            })

        # === Cas 2 : tenant cree ===
        if wc.tenant_id is not None:
            # `get_primary_domain()` peut renvoyer None si aucun Domain
            # primaire n'est positionne — on tombe alors sur une string
            # vide pour eviter un AttributeError.
            # / `get_primary_domain()` may return None if no primary
            # Domain is set — fall back to empty string to avoid an
            # AttributeError.
            primary = wc.tenant.get_primary_domain()
            domain = primary.domain if primary else ""
            # Magic-link admin : on logue l'utilisateur sur le nouveau
            # tenant SANS qu'il ait a re-taper email/OTP. Sans ce mecanisme,
            # le bouton pointait sur `https://<tenant>/admin/` direct,
            # mais le cookie de session vit sur ROOT (domaine different) :
            # l'utilisateur atterrissait sur la page de login admin.
            # `forge_admin_magic_link` reutilise `user.get_connect_token()`
            # (TimestampSigner 72h, pattern existant du projet) + un
            # `?next=` signed vers `/admin/`. Cf. onboard/views.py.
            #
            # On fallback sur le lien direct si la generation echoue
            # (utilisateur supprime ou tenant sans domain) — l'utilisateur
            # arrivera juste sur la page de login.
            # / Admin magic-link: log the user in on the new tenant without
            # re-typing email/OTP. Without this, the button pointed to
            # `https://<tenant>/admin/` direct, but the session cookie is
            # on ROOT (different domain) → user landed on the admin login.
            # `forge_admin_magic_link` reuses `user.get_connect_token()`
            # (TimestampSigner 72h) + signed `?next=` to `/admin/`.
            admin_url = f"https://{domain}/admin/" if domain else "/admin/"
            if domain and request.user.is_authenticated:
                try:
                    admin_url = forge_admin_magic_link(
                        request.user, wc.tenant, next_path="/admin/",
                    )
                except Exception as forge_exc:
                    logger.error(
                        "launch_status: forge_admin_magic_link failed for "
                        "WC %s, falling back to direct admin URL: %s",
                        wc.uuid, forge_exc,
                    )
            return render(request, "onboard/partials/status_done.html", {
                "wc": wc,
                "domain": domain,
                "admin_url": admin_url,
            })

        # === Cas 3 : timeout polling (5 min) ===
        # Mod 5 (feedback mainteneur 2026-05-15) : le polling ne doit JAMAIS
        # tourner indefiniment. On limite a 5 minutes a partir du premier
        # chargement de `/onboard/launch/`. Au-dela, on affiche un partial
        # "timeout" avec un bouton "Réessayer" (qui re-enqueue + reset le
        # timer via launch_retry). Cela evite qu'un onglet oublie n'envoie
        # des requetes pendant des heures.
        # / Mod 5 (maintainer feedback): polling must NEVER run forever.
        # Cap at 5 minutes from the first load of `/onboard/launch/`.
        # Past that, show a "timeout" partial with a retry button.
        from datetime import timedelta
        from django.utils import timezone
        from datetime import datetime as _datetime
        started_iso = request.session.get("onboard_polling_started_at")
        if started_iso:
            try:
                started_at = _datetime.fromisoformat(started_iso)
            except (TypeError, ValueError):
                # Session corrompue : on reset.
                # / Session corrupted: reset.
                started_at = timezone.now()
                request.session["onboard_polling_started_at"] = started_at.isoformat()
                request.session.modified = True
            if timezone.now() - started_at > timedelta(minutes=5):
                return render(
                    request, "onboard/partials/status_timeout.html", {"wc": wc},
                )

        # === Cas 4 : creation en cours (polling continue) ===
        return render(request, "onboard/partials/status_progress.html")

    @action(detail=False, methods=["POST"], url_path="launch/retry")
    def launch_retry(self, request):
        """
        POST `/onboard/launch/retry/` -> reset l'erreur + re-enqueue.

        Comportement :
          0. Si une tentative tient deja le claim d'idempotence : on ne
             touche a RIEN et on rend `status_busy.html` (cf. ci-dessous).
          1. Reset `wc.error_message=""` dans le schema `meta`.
          2. Re-enqueue `create_tenant_from_draft.delay(wc_uuid=str(uuid))`.
          3. Retourne le partial `status_progress.html` pour relancer le
             polling cote HTMX.

        L'etape 0 n'est pas cosmetique : sans elle, un retry lance pendant
        qu'une tentative tient le claim effacait l'erreur et affichait « en
        cours » alors que la task re-enqueuee sortait aussitot sans rien
        ecrire. L'ecran pollait alors dans le vide jusqu'au timeout.

        Si pas de WC en session : 404.

        / POST `/onboard/launch/retry/` -> reset error + re-enqueue.

        Behavior:
          0. If an attempt already holds the idempotency claim: touch
             NOTHING and render `status_busy.html`.
          1. Reset `wc.error_message=""` in the `meta` schema.
          2. Re-enqueue `create_tenant_from_draft.delay(...)`.
          3. Return the `status_progress.html` partial to restart HTMX
             polling.

        Step 0 is not cosmetic: without it, a retry fired while the claim
        was held cleared the error and claimed "in progress" while the
        re-enqueued task bailed out writing nothing — the screen polled
        into the void until timeout.

        Without WC in session: 404.
        """
        wc = _get_or_none_wc(request)
        if wc is None:
            return HttpResponse(status=404)

        # Import local : evite de charger les tasks Celery au top du
        # module (qui tirent BaseBillet.models, donc plus de monde).
        # / Local import: avoid loading Celery tasks at module top
        # (they pull BaseBillet.models, hence more code).
        from django.core.cache import cache
        from django.utils import timezone

        from onboard.tasks import create_tenant_from_draft

        # UNE TENTATIVE TIENT-ELLE DEJA LE VERROU ? On le demande AVANT
        # d'effacer quoi que ce soit.
        #
        # `create_tenant_from_draft` commence par un claim d'idempotence
        # (`cache.add(claim_key, ...)`, cf. onboard/tasks.py). Si ce claim
        # est deja pris, la task re-enqueuee sort AUSSITOT sans rien
        # ecrire — ni erreur, ni tenant. Effacer `error_message` et rendre
        # `status_progress` dans ce cas serait un mensonge : plus personne
        # n'ecrirait jamais rien, et l'ecran pollerait dans le vide
        # jusqu'au timeout de 5 min. C'etait le bug : « le retry affiche le
        # polling mais rien ne se passe ».
        #
        # Le claim peut etre tenu par une tentative reellement en cours, ou
        # rester orphelin jusqu'a l'expiration de son TTL (5 min) si un
        # worker a ete tue entre `cache.add` et `cache.delete`. Dans les
        # deux cas la reponse est la meme : on ne relance pas, on garde
        # l'erreur en base, et on laisse le polling afficher le verdict
        # reel.
        #
        # `cache.get` et non `cache.add` : on ne veut PAS poser de verrou
        # depuis la vue (si le process mourait juste apres, on laisserait un
        # claim orphelin de plus). On se contente de lire.
        #
        # PIEGE MULTI-TENANT : les cles de cache sont prefixees par le
        # schema courant (`KEY_FUNCTION: django_tenants.cache.make_key`).
        # Un claim pose depuis un autre schema serait invisible ici. La
        # task s'execute dans le schema d'ou elle a ete enqueuee — donc
        # celui de cette requete : les cles coincident.
        # / Is an attempt already holding the lock? Ask BEFORE clearing
        # anything. The task bails out immediately when the claim is taken,
        # so clearing the error here would leave the UI polling forever.
        # Read-only check (`cache.get`), and beware: cache keys are
        # schema-prefixed.
        claim_key = f"onboard:create_tenant_claim:{wc.uuid}"
        if cache.get(claim_key) is not None:
            return render(request, "onboard/partials/status_busy.html")

        # Reset atomique via `.update()` (pas de re-fetch necessaire).
        # / Atomic reset via `.update()` (no re-fetch needed).
        with schema_context("meta"):
            WaitingConfiguration.objects.filter(uuid=wc.uuid).update(
                error_message="",
            )

        # Mod 5 : reset le timer de polling pour qu'on n'expire pas
        # immediatement apres un retry (sinon le user verrait
        # status_timeout des le clic).
        # / Mod 5: reset polling timer so a retry doesn't immediately
        # show status_timeout.
        request.session["onboard_polling_started_at"] = timezone.now().isoformat()
        request.session.modified = True

        create_tenant_from_draft.delay(wc_uuid=str(wc.uuid))
        return render(request, "onboard/partials/status_progress.html")

    # ------------------------------------------------------------------
    # Magic link de reprise du wizard (Task 15).
    # / Wizard resume magic link (Task 15).
    # ------------------------------------------------------------------

    @action(
        detail=False, methods=["GET"],
        url_path=r"resume/(?P<signed>[^/]+)",
    )
    def resume(self, request, signed=None):
        """
        GET `/onboard/resume/<signed>/` -> magic link de reprise du wizard.

        `<signed>` est une chaine produite par `TimestampSigner().sign(uuid)`
        (cf. Task 6 / mail "OTP" + Task 19 final). Si la signature est
        valide ET datant de moins de 7 jours, on remet l'UUID en session
        et on redirige vers la step courante du brouillon.

        Si la signature est invalide ou expiree, on rend
        `resume_invalid.html` avec un statut 400 (lien casse).

        / GET `/onboard/resume/<signed>/` -> wizard resume magic link.

        `<signed>` is a string produced by `TimestampSigner().sign(uuid)`.
        If the signature is valid AND less than 7 days old, we re-set the
        UUID in session and redirect to the draft's current step.

        If invalid or expired, render `resume_invalid.html` with status
        400 (broken link).
        """
        # Import local : `signing` n'est pas utilise ailleurs dans ce
        # module. / Local import: `signing` isn't used elsewhere here.
        from django.core import signing

        signer = signing.TimestampSigner()
        try:
            # max_age en secondes : 7 jours = 7 * 24 * 3600.
            # / max_age in seconds: 7 days = 7 * 24 * 3600.
            wc_uuid_str = signer.unsign(signed, max_age=7 * 24 * 3600)
        except (signing.BadSignature, signing.SignatureExpired):
            # Signature cassee ou trop vieille : on rend le partial
            # d'erreur dedie avec status 400.
            # / Broken or too-old signature: render the dedicated error
            # partial with status 400.
            return render(
                request, "onboard/partials/resume_invalid.html",
                status=400,
            )

        # Verifie que le brouillon existe encore (purge cron peut l'avoir
        # supprime). / Check the draft still exists (cron purge may have
        # removed it).
        with schema_context("meta"):
            try:
                wc = WaitingConfiguration.objects.get(uuid=wc_uuid_str)
            except WaitingConfiguration.DoesNotExist:
                return render(
                    request, "onboard/partials/resume_invalid.html",
                    status=400,
                )

            # Revocation du magic link : si le brouillon est deja finalise
            # (tenant cree), on N'expose PAS le wizard en mode "reprise".
            # L'utilisateur va plutot vers le status / l'admin du tenant.
            # Cela evite qu'un ancien email "tu as un brouillon en cours"
            # ne reactive un draft deja finalise (apparence trompeuse).
            # / Magic link revocation: if the draft is already finalised
            # (tenant created), do NOT expose the wizard in "resume" mode.
            # Sends the user to the launch/status page instead. Prevents
            # stale "you have a draft in progress" emails from reactivating
            # an already-finalised draft (misleading UX).
            if wc.tenant_id is not None:
                _set_session_wc(request, wc)
                return redirect("onboard-launch")

        # Remet l'UUID en session et redirige vers la step courante.
        # / Re-set UUID in session and redirect to current step.
        _set_session_wc(request, wc)
        return _redirect_to_current_step(request, wc)
