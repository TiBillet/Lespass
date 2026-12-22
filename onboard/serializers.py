"""
Serializers DRF du wizard d'onboarding.
/ DRF serializers for the onboarding wizard.

LOCALISATION: onboard/serializers.py

1 serializer par etape du wizard. On utilise `serializers.Serializer`
explicite (PAS `ModelSerializer`) pour deux raisons :
  - Le brouillon (MetaBillet.WaitingConfiguration) vit dans le schema `meta`,
    pas dans le schema courant : ModelSerializer.save() planterait.
  - La regle djc / FALC du projet : validation explicite, pas de magie.

/ One serializer per wizard step. We use plain `serializers.Serializer`
(NOT `ModelSerializer`) for two reasons:
  - The draft (MetaBillet.WaitingConfiguration) lives in the `meta` schema,
    not the current one: ModelSerializer.save() would crash.
  - djc / FALC project rule: explicit validation, no magic.

NOTE : `postal_code` est aligne en CharField cote modele depuis la
migration `MetaBillet.0016_alter_waitingconfiguration_postal_code`
(Task 12). Plus de cast a faire.
/ NOTE: `postal_code` is now a CharField on the model side since
migration `MetaBillet.0016_alter_waitingconfiguration_postal_code`
(Task 12). No more casting needed.
"""

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers


# Choix des suffixes DNS proposes a l'utilisateur, derives de l'environnement
# (`DOMAIN` + `ADDITIONAL_DOMAINS`) via l'unique source de verite
# `dns_suffixes_disponibles()`. Plus aucun domaine n'est code en dur ici : un
# deploiement change sa liste de suffixes en editant son `.env`, sans toucher au
# code. Le 1er suffixe est le choix par defaut du formulaire.
# / DNS suffix choices, derived from the environment (DOMAIN +
# ADDITIONAL_DOMAINS) through the single source of truth
# `dns_suffixes_disponibles()`. No domain is hardcoded anymore. The 1st suffix
# is the form's default choice.
#
# Pour l'instant, le formulaire ne propose QUE le 1er suffixe (tibillet.coop en
# prod). Les autres domaines d'ADDITIONAL_DOMAINS servent aux tenants existants,
# pas aux nouveaux. Pour rouvrir le choix : DNS_CHOICES = tuple(dns_suffixes_disponibles()).
# / For now the form offers ONLY the 1st suffix (tibillet.coop in prod).
from onboard.services import dns_suffixes_disponibles

DNS_DEFAUT = dns_suffixes_disponibles()[0]
DNS_CHOICES = (DNS_DEFAUT,)


class OnboardIdentitySerializer(serializers.Serializer):
    """
    Step 1 — Identite : email + confirmation + identite + nom du lieu + DNS + CGU.
    / Step 1 — Identity: email + confirmation + name + dns + terms.
    """

    email = serializers.EmailField(required=True)
    first_name = serializers.CharField(
        max_length=60, required=True, allow_blank=False,
    )
    last_name = serializers.CharField(
        max_length=60, required=True, allow_blank=False,
    )
    # Le nom du lieu et le choix du domaine ne sont PLUS saisis ici : ils sont
    # demandés à l'étape « Votre lieu » (STEP_VENUE), après la vérification
    # email (cf. OnboardVenueSerializer).
    # / Venue name and domain choice are NO LONGER asked here: they move to the
    # "Your venue" step (STEP_VENUE), after email verification.
    cgu = serializers.BooleanField(required=True)

    # Captcha anti-spam arithmetique (x + y == answer). Meme mecanisme que
    # le formulaire de contact (cf. BaseBillet.validators.ContactValidator) :
    # x/y sont generes cote client (JS) et envoyes en hidden, la somme est
    # saisie par l'utilisateur. Bloque les bots simples qui POSTent
    # directement /onboard/identity/ (endpoint public AllowAny, cible
    # d'email-bombing : un attaquant inonde la boite d'une victime via le
    # formulaire d'inscription public).
    # / Arithmetic anti-spam captcha (x + y == answer), same as the contact
    # form. x/y generated client-side (JS) and sent hidden; user types the
    # sum. Blocks simple bots POSTing directly to the public endpoint.
    #
    # `min_value=1` (et non 0) : les hidden x/y valent 0 par defaut dans le
    # HTML ; le JS les remplace par des nombres 1-9 au chargement. Exiger >= 1
    # ferme le contournement trivial `x=0, y=0, answer=0` (0+0==0) d'un bot qui
    # POSTe les valeurs par defaut sans executer le JS.
    # / `min_value=1`: hidden x/y default to 0 in the HTML; the JS replaces
    # them with 1-9. Requiring >= 1 closes the trivial `x=0,y=0,answer=0`
    # bypass of a bot POSTing the defaults without running the JS.
    x = serializers.IntegerField(required=True, min_value=1)
    y = serializers.IntegerField(required=True, min_value=1)
    answer = serializers.IntegerField(required=True)

    def validate_cgu(self, value):
        """
        Validation explicite : l'utilisateur DOIT accepter les CGU.
        / Explicit validation: user MUST accept the terms.
        """
        if not value:
            raise serializers.ValidationError(_("You must accept the terms."))
        return value

    def validate(self, attrs):
        """
        Verifie le captcha anti-spam (x + y == answer).
        / Check the anti-spam captcha (x + y == answer).
        """
        if attrs["x"] + attrs["y"] != attrs["answer"]:
            raise serializers.ValidationError(
                {"answer": _("Mauvaise réponse à la question anti-spam.")},
            )
        return attrs


class OnboardVerifySerializer(serializers.Serializer):
    """
    Step 2 — Verification OTP : code a 6 chiffres exactement.
    / Step 2 — OTP verify: exactly 6 digits.
    """

    otp = serializers.RegexField(regex=r"^\d{6}$", required=True)


class OnboardVenueSerializer(serializers.Serializer):
    """
    Étape « Votre lieu » : nom, adresse web (slug + suffixe), adresse facultative.
    / "Your venue" step: name, web address (slug + suffix), optional address.

    LOCALISATION : onboard/serializers.py

    Les champs d'adresse viennent du widget `templates/widgets/widget_carte_adresse.html`
    (préfixe `identifiant_widget="place"`).
    / Address fields come from the map widget.
    """

    # `max_length=50` aligné sur WaitingConfiguration.organisation (CharField 50).
    # / `max_length=50` aligned on WaitingConfiguration.organisation.
    name = serializers.CharField(max_length=50, required=True, allow_blank=False)
    # Le slug du sous-domaine (pré-rempli depuis le nom, modifiable).
    # SlugField valide le format (minuscules, chiffres, tirets).
    # / The sub-domain slug (pre-filled from the name, editable).
    slug = serializers.SlugField(max_length=50, required=True, allow_blank=False)
    dns_choice = serializers.ChoiceField(choices=DNS_CHOICES, default=DNS_DEFAUT)

    # Adresse facultative : la règle « tout ou rien » est dans `validate()`.
    # / Optional address: the "all or nothing" rule lives in `validate()`.
    street_address = serializers.CharField(
        max_length=255, required=False, allow_blank=True, default="",
    )
    postal_code = serializers.CharField(
        max_length=20, required=False, allow_blank=True, default="",
    )
    address_locality = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default="",
    )
    address_country = serializers.CharField(
        max_length=80, required=False, allow_blank=True, default="",
    )
    # `allow_null` : le widget poste une chaîne vide quand aucun point n'est placé,
    # et DRF la lit alors comme None.
    # / The widget posts an empty string when there is no marker; DRF reads it as None.
    place_latitude = serializers.FloatField(
        min_value=-90, max_value=90, required=False, allow_null=True, default=None,
    )
    place_longitude = serializers.FloatField(
        min_value=-180, max_value=180, required=False, allow_null=True, default=None,
    )

    def validate_name(self, value):
        """
        Le nom du lieu doit avoir au moins 3 caracteres significatifs et ne pas
        etre deja pris par un tenant existant (check case-insensitive). Sans ce
        check, l'utilisateur ne decouvrirait le conflit qu'a la step Launch.
        / Venue name: >= 3 meaningful chars and not already taken (case-insensitive).
        """
        valeur_nettoyee = value.strip()
        if len(valeur_nettoyee) < 3:
            raise serializers.ValidationError(
                _("Name must be at least 3 characters."),
            )

        # `Client` (= tenant) vit dans le schema `public`. On force le contexte.
        # / `Client` lives in the `public` schema; force context.
        from django_tenants.utils import schema_context

        from Customers.models import Client

        with schema_context("public"):
            nom_deja_pris = Client.objects.filter(
                name__iexact=valeur_nettoyee,
            ).exists()
        if nom_deja_pris:
            raise serializers.ValidationError(
                _("This venue name is already taken. Please choose another."),
            )

        return valeur_nettoyee

    def validate(self, attrs):
        """
        Vérifie que l'adresse web choisie (slug + suffixe) n'est pas déjà prise
        par un tenant existant. On reproduit la construction du domaine faite au
        Lancement (`TenantCreateValidator.create_tenant`) : suffixe = dns_choice,
        avec repli sur le 1er suffixe disponible (dérivé de l'env). Sans ce check,
        le conflit de domaine ne serait découvert qu'au Lancement.
        / Check the chosen web address (slug + suffix) isn't already taken. We
        mirror the domain build done at Launch (dns_choice, fallback on the 1st
        env-derived suffix). Without this, the conflict would only surface at
        Launch.
        """
        from django_tenants.utils import schema_context

        from Customers.models import Domain

        slug = attrs.get("slug", "")
        dns = attrs.get("dns_choice") or DNS_DEFAUT
        domaine = f"{slug}.{dns}"
        with schema_context("public"):
            domaine_deja_pris = Domain.objects.filter(domain=domaine).exists()
        if domaine_deja_pris:
            raise serializers.ValidationError({
                "slug": _("This web address is already taken. Please choose another."),
            })

        # L'adresse est facultative, mais jamais à moitié remplie. Le pays ne compte pas :
        # le widget le pré-remplit toujours.
        # / The address is optional but never half-filled. Country is always pre-filled.
        parties_de_l_adresse = [
            attrs["street_address"], attrs["postal_code"], attrs["address_locality"],
        ]
        adresse_vide = not any(parties_de_l_adresse)
        adresse_complete = all(parties_de_l_adresse)

        if adresse_vide:
            # Vider les trois champs est la façon de retirer un point posé par erreur.
            # / Emptying the three fields is how to remove a misplaced marker.
            attrs["address_country"] = ""
            attrs["place_latitude"] = None
            attrs["place_longitude"] = None
        elif not adresse_complete:
            raise serializers.ValidationError({
                "adresse": _(
                    "Adresse incomplète : indiquez la rue, le code postal et la ville, "
                    "ou videz ces trois champs."
                ),
            })
        return attrs
