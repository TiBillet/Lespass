"""
tests/e2e/test_caisse_identification_clavier_newsletter.py
Le formulaire « Identifier le client » de la caisse, dans la VRAIE caisse.
/ The POS "Identify the client" form, in the REAL POS page.

LOCALISATION : tests/e2e/test_caisse_identification_clavier_newsletter.py

CE QUI EST TESTE :
Quatre comportements portes par le CSS et le JavaScript du formulaire
(laboutik/templates/laboutik/partial/hx_formulaire_identification_client.html).
Les tests pytest ne les voient pas : ils n'ont pas de navigateur.
1. La popup est calee EN HAUT de l'ecran. Le clavier tactile du Sunmi V3 Mix occupe la
   moitie basse : les trois champs doivent tenir dans la moitie haute.
2. La touche Entree passe au champ suivant, puis valide sur le dernier champ.
3. La case newsletter cochee pour un client ne passe pas au client suivant
   (addition.js:additionOublierLeClient retire le champ cache newsletter_adhesion).
4. Un double appui sur Entree n'envoie qu'une requete : VALIDER est grise pendant la
   requete (hx-disabled-elt), et soumettreIdentificationEmail() ne repart pas tant qu'il l'est.
La partie serveur (affichage de la case, inscription de l'adhesion) est testee dans
tests/pytest/test_caisse_adhesion_newsletter.py.
/ Four CSS/JS behaviours: top position, Enter key, no newsletter leak, one submit.

DONNEES :
Le test cree ses propres objets (idempotent) : le point de vente « Caisse identification
E2E » et l'adhesion « Adhesion clavier E2E » a un seul tarif. Il s'appuie sur la carte
primaire seedee par `create_test_pos_data`.
La case newsletter n'apparait que si Ghost ou Brevo est branche. Si le lieu n'a aucune
cle Brevo, la fixture `newsletter_branchee` en pose une factice, puis la retire.
Aucun paiement n'est valide : Brevo n'est jamais appele.
/ The test creates its own objects. A fake Brevo key is set only if none exists, then
  removed. No payment is completed, so Brevo is never called.

LANCEMENT / RUN :
    make e2e ARGS="tests/e2e/test_caisse_identification_clavier_newsletter.py"
"""

import json
import os

import pytest
from playwright.sync_api import expect


# Familles de tests : `make e2e-visible <famille>` (liste : make help, ou pytest.ini).
# / Test families: `make e2e-visible <family>` (list: make help, or pytest.ini).
pytestmark = [pytest.mark.caisse, pytest.mark.adhesion]

NOM_DU_POINT_DE_VENTE = "Caisse identification E2E"
NOM_DE_L_ADHESION = "Adhesion clavier E2E"

# La carte primaire du caissier, seedee par `create_test_pos_data`. Son tag vient du
# .env (DEMO_TAGID_CM), comme dans tests/e2e/conftest.py:pos_page. Il change d'un poste
# de dev a l'autre : ne pas l'ecrire en dur.
# / The cashier's primary card. Its tag comes from the .env, like pos_page does.
TAG_DE_LA_CARTE_PRIMAIRE = os.environ.get("DEMO_TAGID_CM", "A49E8E2A").strip().upper()

# Cle Brevo posee seulement si le lieu n'en a pas. Elle n'est jamais utilisee :
# aucun paiement n'est valide dans ce fichier.
# / Brevo key set only if the venue has none. Never used: no payment is completed.
CLE_BREVO_FACTICE = "cle-brevo-factice-e2e"

# Sunmi V3 Mix, en portrait : le clavier tactile prend la moitie basse de l'ecran.
# / Sunmi V3 Mix, portrait: the on-screen keyboard takes the bottom half.
LARGEUR_DU_SUNMI = 720
HAUTEUR_DU_SUNMI = 1280


def _lire_json_marque(sortie, marqueur):
    """Extrait le JSON imprime par le shell Django derriere un marqueur.
    / Extracts the JSON printed by the Django shell behind a marker."""
    for ligne in sortie.splitlines():
        if ligne.startswith(marqueur):
            return json.loads(ligne[len(marqueur) :])
    pytest.fail(
        f"Le shell Django n'a rien imprime derriere '{marqueur}'. "
        f"Sortie : {sortie[-800:]}"
    )


@pytest.fixture(scope="module")
def caisse_d_identification(django_shell, ensure_pos_data):
    """Cree (ou retrouve) le point de vente et l'adhesion a un seul tarif.
    / Creates (or finds) the POS and the single-rate membership."""
    sortie = django_shell(
        "import json\n"
        "from decimal import Decimal\n"
        "from BaseBillet.models import Price, Product\n"
        "from laboutik.models import ResponsableCaisse, PointDeVente\n"
        f"pv, _c = PointDeVente.objects.get_or_create(name='{NOM_DU_POINT_DE_VENTE}',"
        " defaults={'comportement': PointDeVente.DIRECT, 'service_direct': True,"
        " 'afficher_les_prix': True, 'accepte_especes': True,"
        " 'accepte_carte_bancaire': True})\n"
        # Un seul tarif : la tuile met l'adhesion au panier sans popup des tarifs.
        # / A single rate: the tile adds the membership without the rate popup.
        f"adhesion, _c = Product.objects.get_or_create(name='{NOM_DE_L_ADHESION}',"
        " defaults={'categorie_article': Product.ADHESION, 'publish': True})\n"
        "Price.objects.get_or_create(product=adhesion, name='Annuelle E2E',"
        " defaults={'prix': Decimal('20.00'), 'subscription_type': Price.YEAR})\n"
        "pv.products.add(adhesion)\n"
        f"primaire = ResponsableCaisse.objects.filter(user__cartecashless__tag_id='{TAG_DE_LA_CARTE_PRIMAIRE}').first()\n"
        "if primaire is not None:\n"
        "    primaire.points_de_vente.add(pv)\n"
        "print('CAISSE_IDENTIFICATION_JSON=' + json.dumps({\n"
        "    'primaire': primaire is not None,\n"
        "    'adhesion': str(adhesion.uuid),\n"
        "}))"
    )
    donnees = _lire_json_marque(sortie, "CAISSE_IDENTIFICATION_JSON=")
    if not donnees["primaire"]:
        pytest.fail(f"Carte primaire {TAG_DE_LA_CARTE_PRIMAIRE} introuvable (seed).")
    return donnees


@pytest.fixture
def newsletter_branchee(django_shell):
    """
    Branche Brevo pour que la case newsletter s'affiche.
    Si le lieu a deja une cle (Ghost ou Brevo), on n'y touche pas.
    Sinon, on pose une cle factice et on la retire a la fin du test.
    / Connects Brevo so the newsletter box shows. An existing key is left untouched;
      otherwise a fake key is set and removed after the test.
    """
    sortie = django_shell(
        "from BaseBillet.models import BrevoConfig, GhostConfig\n"
        "config_brevo = BrevoConfig.get_solo()\n"
        "deja_branchee = bool(config_brevo.api_key) or bool(GhostConfig.get_solo().ghost_key)\n"
        "if not deja_branchee:\n"
        f"    config_brevo.api_key = '{CLE_BREVO_FACTICE}'\n"
        "    config_brevo.save()\n"
        "print('CLE_POSEE=' + str(not deja_branchee))"
    )
    cle_posee_par_le_test = "CLE_POSEE=True" in sortie
    yield
    if cle_posee_par_le_test:
        django_shell(
            "from BaseBillet.models import BrevoConfig\n"
            "config_brevo = BrevoConfig.get_solo()\n"
            f"if config_brevo.api_key == '{CLE_BREVO_FACTICE}':\n"
            "    config_brevo.api_key = ''\n"
            "    config_brevo.save()\n"
        )


@pytest.fixture
def erreurs_de_la_page(page):
    """Note les erreurs JavaScript de la vraie caisse. Le test echoue s'il y en a eu une.
    / Records JavaScript errors; the test fails if any occurred."""
    erreurs_javascript = []
    page.on("pageerror", lambda erreur: erreurs_javascript.append(str(erreur)))
    yield erreurs_javascript
    assert erreurs_javascript == [], f"Erreurs JavaScript : {erreurs_javascript}"


def _boite(page, selecteur):
    """Rectangle d'un element a l'ecran. / On-screen rectangle of an element."""
    return page.eval_on_selector(
        selecteur,
        """element => {
            const rectangle = element.getBoundingClientRect()
            return {haut: rectangle.top, bas: rectangle.bottom}
        }""",
    )


def _attendre_la_fin_de_l_animation(page, selecteur):
    """
    Attend que l'animation de l'element soit finie.
    La popup s'ouvre avec l'animation `pop` (overlay.css) : elle part de 90 % de sa
    taille. Mesuree pendant l'animation, la boite parait plus basse qu'elle ne l'est.
    On ne regarde que cet element : d'autres animations de la page tournent sans fin.
    / Waits for the element's animation to end: the popup opens scaled down (pop).
    """
    page.wait_for_function(
        """(selecteur) => document.querySelector(selecteur).getAnimations().every(
            animation => animation.playState !== 'running'
        )""",
        arg=selecteur,
    )


def _ouvrir_le_formulaire_d_identification(page, uuid_de_l_adhesion):
    """
    Adhesion au panier, VALIDER, puis « Saisir email / nom ».
    Attend que le formulaire soit affiche.
    / Membership in the cart, VALIDER, then "Enter email / name".
    """
    page.locator(f'[data-testid="article-{uuid_de_l_adhesion}"]').click()
    bouton_valider = page.locator('[data-testid="addition-valider"]')
    expect(bouton_valider).to_be_enabled()
    bouton_valider.click()
    # htmx pose le focus du champ `autofocus` (l'e-mail) pendant le « settle », ~20 ms
    # apres l'affichage, puis emet htmx:afterSettle. Un appui sur Entree fait avant
    # serait annule : htmx ramenerait le curseur sur l'e-mail. On attend donc cet
    # evenement. / htmx focuses the autofocus field during settle: wait for afterSettle.
    page.evaluate(
        """() => {
            window.formulaireDIdentificationPose = false
            document.body.addEventListener('htmx:afterSettle', function quandPose() {
                if (document.querySelector('[data-testid="client-form"]')) {
                    window.formulaireDIdentificationPose = true
                    document.body.removeEventListener('htmx:afterSettle', quandPose)
                }
            })
        }"""
    )
    page.locator('[data-testid="client-choose-email"]').click()
    expect(page.locator('[data-testid="client-form"]')).to_be_visible()
    page.wait_for_function("() => window.formulaireDIdentificationPose === true")


def _valeur_du_champ_cache_newsletter(page):
    """Valeur de newsletter_adhesion dans #addition-form, ou None s'il est absent.
    / Value of newsletter_adhesion in #addition-form, or None if missing."""
    return page.evaluate(
        """() => {
            const champ = document.querySelector('#addition-form [name="newsletter_adhesion"]')
            return champ ? champ.value : null
        }"""
    )


# ------------------------------------------------------------------ #
#  1. Popup calee en haut / Popup pinned to the top
# ------------------------------------------------------------------ #


def test_les_champs_tiennent_dans_la_moitie_haute_de_l_ecran(
    page, pos_page, caisse_d_identification, newsletter_branchee, erreurs_de_la_page
):
    """
    Ecran du Sunmi V3 Mix en portrait. Le formulaire s'ouvre en haut. L'e-mail, le
    prenom, le nom et la case newsletter tiennent dans la moitie haute : le clavier
    tactile, qui monte du bas, ne les couvre pas.
    / Sunmi V3 Mix portrait screen: the fields and the box fit in the top half.
    """
    page.set_viewport_size({"width": LARGEUR_DU_SUNMI, "height": HAUTEUR_DU_SUNMI})
    pos_page(page, NOM_DU_POINT_DE_VENTE)
    _ouvrir_le_formulaire_d_identification(page, caisse_d_identification["adhesion"])

    moitie_de_l_ecran = HAUTEUR_DU_SUNMI / 2
    _attendre_la_fin_de_l_animation(page, '[data-testid="client-form"] .card-modal-box')
    boite_du_formulaire = _boite(page, '[data-testid="client-form"] .card-modal-box')
    assert boite_du_formulaire["haut"] <= 32, boite_du_formulaire

    for selecteur_du_champ in [
        '[data-testid="client-input-email"]',
        '[data-testid="client-input-prenom"]',
        '[data-testid="client-input-nom"]',
        '[data-testid="client-newsletter-label"]',
    ]:
        boite_du_champ = _boite(page, selecteur_du_champ)
        assert boite_du_champ["bas"] <= moitie_de_l_ecran, (
            selecteur_du_champ,
            boite_du_champ,
        )


# ------------------------------------------------------------------ #
#  2. Touche Entree / Enter key
# ------------------------------------------------------------------ #


def test_la_touche_entree_passe_au_champ_suivant_puis_valide(
    page, pos_page, caisse_d_identification, erreurs_de_la_page
):
    """
    Le caissier tape l'e-mail puis Entree : le curseur passe au prenom. Puis au nom.
    Entree sur le nom envoie le formulaire : le recapitulatif du client s'affiche.
    / Enter moves email -> first name -> last name, then submits: the recap shows.
    """
    page.set_viewport_size({"width": 1280, "height": 800})
    pos_page(page, NOM_DU_POINT_DE_VENTE)
    _ouvrir_le_formulaire_d_identification(page, caisse_d_identification["adhesion"])

    champ_email = page.locator('[data-testid="client-input-email"]')
    champ_prenom = page.locator('[data-testid="client-input-prenom"]')
    champ_nom = page.locator('[data-testid="client-input-nom"]')

    champ_email.fill("e2e-clavier-ada@tibillet.localhost")
    champ_email.press("Enter")
    expect(champ_prenom).to_be_focused()

    champ_prenom.fill("Ada")
    champ_prenom.press("Enter")
    expect(champ_nom).to_be_focused()

    champ_nom.fill("Lovelace")
    with page.expect_request("**/laboutik/paiement/identifier_client/**"):
        champ_nom.press("Enter")
    expect(page.locator('[data-testid="client-recapitulatif-user"]')).to_contain_text(
        "e2e-clavier-ada@tibillet.localhost"
    )


# ------------------------------------------------------------------ #
#  3. Pas de fuite de la case newsletter / No newsletter leak
# ------------------------------------------------------------------ #


def test_la_case_cochee_ne_passe_pas_au_client_suivant(
    page, pos_page, caisse_d_identification, newsletter_branchee, erreurs_de_la_page
):
    """
    Client 1 : le caissier coche la case et valide. Le choix part avec le panier
    (champ cache newsletter_adhesion = "true").
    Le caissier ferme le recapitulatif sans payer, puis identifie un autre client.
    Le champ cache a disparu et la case est decochee.
    / Client 1 ticks the box and submits. The cashier closes the recap and identifies
      another client: the hidden field is gone, the box is unticked.
    """
    page.set_viewport_size({"width": 1280, "height": 800})
    pos_page(page, NOM_DU_POINT_DE_VENTE)
    _ouvrir_le_formulaire_d_identification(page, caisse_d_identification["adhesion"])

    # --- Client 1 : case cochee / Client 1: box ticked ---
    page.locator('[data-testid="client-input-email"]').fill(
        "e2e-clavier-client1@tibillet.localhost"
    )
    page.locator('[data-testid="client-input-prenom"]').fill("Client")
    page.locator('[data-testid="client-input-nom"]').fill("Un")
    case_newsletter = page.locator('[data-testid="client-input-newsletter"]')
    case_newsletter.check()
    page.locator('[data-testid="client-btn-valider"]').click()
    expect(page.locator('[data-testid="client-recapitulatif-user"]')).to_contain_text(
        "e2e-clavier-client1@tibillet.localhost"
    )
    assert _valeur_du_champ_cache_newsletter(page) == "true"

    # --- Le caissier ferme sans payer / The cashier closes without paying ---
    page.locator('[data-testid="paiement-btn-fermer"]').click()
    expect(page.locator('[data-testid="client-recapitulatif"]')).to_have_count(0)

    # --- Client 2 : nouvelle identification / Client 2: new identification ---
    bouton_valider = page.locator('[data-testid="addition-valider"]')
    expect(bouton_valider).to_be_enabled()
    bouton_valider.click()
    page.locator('[data-testid="client-choose-email"]').click()
    expect(page.locator('[data-testid="client-form"]')).to_be_visible()

    assert _valeur_du_champ_cache_newsletter(page) is None
    expect(page.locator('[data-testid="client-input-newsletter"]')).not_to_be_checked()


# ------------------------------------------------------------------ #
#  4. Un seul envoi a la fois / One submission at a time
# ------------------------------------------------------------------ #


def test_un_double_appui_sur_entree_n_envoie_qu_une_requete(
    page, pos_page, caisse_d_identification, erreurs_de_la_page
):
    """
    Le caissier appuie deux fois sur Entree sur le dernier champ, avant la reponse du
    serveur. Une seule requete identifier_client part. Pendant la requete,
    hx-disabled-elt de #addition-form (cotton/addition.html) grise le bouton VALIDER de
    la popup (#client-btn-valider), et soumettreIdentificationEmail() ne repart pas
    tant qu'il est grise. hx-sync="this:drop" ne suffit pas ici : voir le commentaire
    de soumettreIdentificationEmail().
    / Double Enter before the server answers: a single identifier_client request.
    """
    page.set_viewport_size({"width": 1280, "height": 800})
    pos_page(page, NOM_DU_POINT_DE_VENTE)
    _ouvrir_le_formulaire_d_identification(page, caisse_d_identification["adhesion"])

    page.locator('[data-testid="client-input-email"]').fill(
        "e2e-clavier-double@tibillet.localhost"
    )
    page.locator('[data-testid="client-input-prenom"]').fill("Double")
    champ_nom = page.locator('[data-testid="client-input-nom"]')
    champ_nom.fill("Appui")

    # Playwright retient la requete : le serveur ne peut pas repondre entre les deux
    # appuis. / Playwright holds the request: no answer between the two presses.
    requetes_retenues = []
    page.route(
        "**/laboutik/paiement/identifier_client/**",
        lambda route: requetes_retenues.append(route),
    )
    champ_nom.press("Enter")
    champ_nom.press("Enter")
    expect(page.locator('[data-testid="client-btn-valider"]')).to_be_disabled()
    page.wait_for_timeout(500)
    assert len(requetes_retenues) == 1

    requetes_retenues[0].continue_()
    page.unroute("**/laboutik/paiement/identifier_client/**")
    expect(page.locator('[data-testid="client-recapitulatif-user"]')).to_contain_text(
        "e2e-clavier-double@tibillet.localhost"
    )
