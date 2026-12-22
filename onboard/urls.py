"""
URLs du wizard d'onboarding.
/ URLs for the onboarding wizard.

LOCALISATION: onboard/urls.py

Choix d'implementation (cf. djc / FALC) : on utilise `path(...)` direct
plutot que `DefaultRouter`. Le wizard n'expose pas de ressource REST
classique (pas de list/retrieve/create CRUD), il sert juste des partials
HTMX. Un router DRF generait des URLs deroutantes du type
`/onboard/onboard/` et ajouterait du bruit pour zero benefice.
/ Implementation choice (per djc/FALC): we use plain `path(...)` instead
of `DefaultRouter`. The wizard isn't a REST resource (no list/retrieve
CRUD), it just serves HTMX partials. A DRF router would generate
confusing URLs like `/onboard/onboard/` for no benefit.

Routes :
  - `/onboard/`                 -> redirige vers l'étape courante
  - `/onboard/identity/`        -> étape 1 : identité
  - `/onboard/verify/`          -> étape 2 : code reçu par e-mail
  - `/onboard/resend-otp/`      -> renvoi du code (HTMX)
  - `/onboard/venue/`           -> étape 3 : nom, adresse web, adresse
  - `/onboard/launch/`          -> étape 4 : attente de la création
  - `/onboard/launch/status/`   -> état de la création (HTMX)
  - `/onboard/launch/retry/`    -> relance après une erreur (HTMX)
  - `/onboard/resume/<signed>/` -> lien de reprise
/ Routes: 4 steps (identity, verify, venue, launch) plus HTMX helpers and resume link.
"""

from django.urls import path

from onboard.views import OnboardViewSet


# Vues bindees explicitement : chaque path point sur une methode du ViewSet.
# Avantage : URLs nommees stables (`onboard-identity`, ...) qui resolvent
# depuis n'importe ou via `reverse()`. / Explicit view bindings: each path
# points to a ViewSet method. Stable named URLs reachable via `reverse()`.
onboard_root = OnboardViewSet.as_view({"get": "root"})
onboard_identity = OnboardViewSet.as_view({
    "get": "identity", "post": "identity",
})
onboard_verify = OnboardViewSet.as_view({
    "get": "verify", "post": "verify",
})
# Action de re-envoi de l'OTP — POST only (Task 11). URL distincte de
# `/onboard/verify/` pour rester explicite et permettre un binding HTMX
# direct. / OTP resend action — POST only (Task 11). Distinct URL from
# `/onboard/verify/` for clarity and easy HTMX binding.
onboard_resend_otp = OnboardViewSet.as_view({
    "post": "resend_otp",
})
# Étape « Votre lieu » : dernière saisie, lance la création.
# / "Your venue" step: last input, starts the creation.
onboard_venue = OnboardViewSet.as_view({
    "get": "venue", "post": "venue",
})
onboard_launch = OnboardViewSet.as_view({
    "get": "launch", "post": "launch",
})
# Sous-actions HTMX de l'étape 4. `launch_status` est GET only
# (polled 2s), `launch_retry` est POST only (reset erreur + re-enqueue).
# / Step 4 HTMX sub-actions. `launch_status` is GET only
# (polled 2s), `launch_retry` is POST only (reset error + re-enqueue).
onboard_launch_status = OnboardViewSet.as_view({
    "get": "launch_status",
})
onboard_launch_retry = OnboardViewSet.as_view({
    "post": "launch_retry",
})
# Magic link de reprise. GET only, prend une signature URL-safe
# en parametre (TimestampSigner).
# / Resume magic link. GET only, takes a URL-safe signature
# (TimestampSigner) as parameter.
onboard_resume = OnboardViewSet.as_view({
    "get": "resume",
})


urlpatterns = [
    path("onboard/", onboard_root, name="onboard-root"),
    path("onboard/identity/", onboard_identity, name="onboard-identity"),
    path("onboard/verify/", onboard_verify, name="onboard-verify"),
    # Resend OTP : POST only, partial HTMX. URL plate (pas sous /verify/)
    # car le ViewSet binde via `as_view({"post": "resend_otp"})` et le plan
    # impose ce chemin. / Resend OTP: POST only, HTMX partial. Flat URL
    # (not under /verify/) per plan spec + ViewSet binding.
    path("onboard/resend-otp/", onboard_resend_otp, name="onboard-resend-otp"),
    path("onboard/venue/", onboard_venue, name="onboard-venue"),
    path("onboard/launch/", onboard_launch, name="onboard-launch"),
    # Sous-routes HTMX de l'étape 4. Endpoint polled toutes les
    # 2s par le container `#status`, et endpoint retry pour relancer la
    # task `create_tenant_from_draft` apres une erreur.
    # / HTMX sub-routes for step 4. Status endpoint polled every
    # 2s by the `#status` container, and retry endpoint to re-enqueue
    # `create_tenant_from_draft` after an error.
    path(
        "onboard/launch/status/",
        onboard_launch_status,
        name="onboard-launch-status",
    ),
    path(
        "onboard/launch/retry/",
        onboard_launch_retry,
        name="onboard-launch-retry",
    ),
    # Magic link de reprise. Le segment `<signed>` capture la
    # signature URL-safe — pas de slash dans la signature
    # `TimestampSigner` (caracteres base64 + `:` + timestamp), donc
    # `<str:signed>` suffit. / Resume magic link. The `<signed>`
    # segment captures the URL-safe signature. `TimestampSigner` produces
    # base64 + `:` + timestamp (no slash), so `<str:signed>` is enough.
    path(
        "onboard/resume/<str:signed>/",
        onboard_resume,
        name="onboard-resume",
    ),
]
