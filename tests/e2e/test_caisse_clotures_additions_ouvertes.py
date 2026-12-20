"""
tests/e2e/test_caisse_clotures_additions_ouvertes.py — Clôtures et additions ouvertes,
dans la vraie caisse.
/ Closures and open bills, in the real POS.

LOCALISATION : tests/e2e/test_caisse_clotures_additions_ouvertes.py
SPEC : TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-10-clotures-et-additions-ouvertes.md

CE QUI EST TESTE (chaque test passe par les vrais écrans, puis lit les ventes et les
rapports : l'écran Ventes, l'écran du Z, la fiche de clôture de l'admin, la base) :
a. Une table, une part payée en espèces, « Clôturer en gardant les additions
   ouvertes » : la J marque la part, la compte dans « reçu sur des additions
   ouvertes », l'addition reste ouverte, l'écran du Z montre le bloc « Additions
   ouvertes ». La fiche de l'admin titre la 1re colonne « Addition ».
b. Le lendemain (J suivante) : « Offrir le reste » solde l'addition ; la J suivante
   retire la part (« reçu les jours précédents ») ; l'écran Ventes dit « dont offert
   en partie ».
c. Une addition partagée du comptoir (sans table) est listée dans l'alerte de
   clôture avec « reste · déjà reçu ».
d. « Clôturer et abandonner » : une table sans part est annulée (table libre, stock en
   perte) ; une table qui a une part est épargnée.
e. La confirmation de clôture n'annonce plus que les tables seront fermées.
f. « Ajouter et envoyer » rejoué avec la même clé (réponse perdue) n'écrit rien deux
   fois et répond « Déjà ajouté à la table ».
g. La clé `cle_idempotence_envoi` est renouvelée après un envoi réussi.
h. Sans aucune vente réglée depuis la dernière J, une table ouverte : l'écran Ventes
   propose quand même la clôture ; « Clôturer et abandonner » libère la table, annule
   sa vente, et ne crée aucune J.

ISOLATION / ISOLATION :
La base de dev est partagée et contient déjà des ventes et des clôtures. Une clôture
J couvre TOUT le lieu : ces tests créent de vraies J (accepté en dev). Chaque test
crée ses propres tables (noms uniques), lit les règlements et la J qu'il a produits,
et compare des ÉCARTS (avant / après) pour les chiffres de l'écran Ventes.
« Clôturer et abandonner » (tests d et h) annule toutes les additions de table du lieu
qui n'ont pas de part payée : c'est l'effet voulu du bouton. Le test h fait aussi une J
« en gardant » si un service est en cours au moment où il démarre.
/ Shared dev database: each test creates its own tables, reads its own payments and
J, and compares deltas. Real J closures are created (accepted in dev).

LANCEMENT / RUN :
    make e2e ARGS="tests/e2e/test_caisse_clotures_additions_ouvertes.py"
"""

import json
import re
import uuid as uuid_module
from decimal import Decimal

import pytest
from playwright.sync_api import expect


# Familles de tests : `make e2e-visible <famille>` (liste : make help, ou pytest.ini).
# / Test families: `make e2e-visible <family>` (list: make help, or pytest.ini).
pytestmark = [pytest.mark.caisse]

NOM_DU_POINT_DE_VENTE_A_TABLES = "Restaurant"
NOM_DU_POINT_DE_VENTE_DU_COMPTOIR = "Bar"


# ------------------------------------------------------------------ #
#  Outils de lecture / Reading helpers
# ------------------------------------------------------------------ #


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


def _centimes_du_texte(texte_en_euros):
    """« 1 234,50 € » -> 123450. Le signe moins typographique est accepte.
    / "1 234,50 €" -> 123450 cents."""
    texte_nettoye = texte_en_euros.replace("−", "-")
    texte_nettoye = re.sub(r"[^\d,\-]", "", texte_nettoye).replace(",", ".")
    return int(Decimal(texte_nettoye) * 100)


# ------------------------------------------------------------------ #
#  Donnees de la demo / Demo data
# ------------------------------------------------------------------ #


@pytest.fixture(scope="module")
def donnees_de_la_demo(django_shell, ensure_pos_data):
    """Les points de vente et les articles de `create_test_pos_data` utilises ici.
    / The POS and items from create_test_pos_data used here."""
    sortie = django_shell(
        "import json\n"
        "from BaseBillet.models import Price, Product\n"
        "from laboutik.models import PointDeVente\n"
        f"restaurant = PointDeVente.objects.get(name='{NOM_DU_POINT_DE_VENTE_A_TABLES}')\n"
        f"bar = PointDeVente.objects.get(name='{NOM_DU_POINT_DE_VENTE_DU_COMPTOIR}')\n"
        "def produit(nom):\n"
        "    return Product.objects.get(name=nom)\n"
        "blonde = produit('Blonde Pression')\n"
        "pinte = Price.objects.get(product=blonde, name='Pinte')\n"
        "print('DEMO_JSON=' + json.dumps({\n"
        "    'restaurant': str(restaurant.uuid),\n"
        "    'bar': str(bar.uuid),\n"
        "    'burger': str(produit('Burger').uuid),\n"
        "    'pizza': str(produit('Pizza').uuid),\n"
        "    'coca': str(produit('Coca').uuid),\n"
        "    'chips': str(produit('Chips').uuid),\n"
        "    'pastis': str(produit('Pastis').uuid),\n"
        "    'blonde': str(blonde.uuid),\n"
        "    'pinte': str(pinte.uuid),\n"
        "    'contenance_de_la_pinte': pinte.contenance,\n"
        "    'stock_de_la_blonde': str(blonde.stock_inventaire.uuid),\n"
        "}))"
    )
    return _lire_json_marque(sortie, "DEMO_JSON=")


@pytest.fixture
def tables_du_test(django_shell):
    """
    Fabrique de tables au nom unique, dans la categorie « Salle » de la demo.
    Au teardown : une addition restee ouverte SANS part payee est annulee, puis la
    table est archivee (elle sort de la grille). Une addition avec une part payee
    n'est jamais annulee (elle a de l'argent) : le test la solde lui-meme.
    / Factory of uniquely named tables. Teardown cancels a still-open bill without a
    paid part, then archives the table.
    """
    uuids_des_tables_creees = []

    def _creer(prefixe):
        nom_de_la_table = f"{prefixe} {uuid_module.uuid4().hex[:6]}"
        sortie = django_shell(
            "import json\n"
            "from laboutik.models import CategorieTable, Table\n"
            "categorie = CategorieTable.objects.filter(name='Salle').first()\n"
            f"table = Table.objects.create(name='{nom_de_la_table}',"
            " categorie=categorie, statut=Table.LIBRE)\n"
            "print('TABLE_JSON=' + json.dumps({\n"
            "    'uuid': str(table.uuid), 'nom': table.name,\n"
            "    'categorie': str(categorie.pk) if categorie else '',\n"
            "}))"
        )
        table = _lire_json_marque(sortie, "TABLE_JSON=")
        uuids_des_tables_creees.append(table["uuid"])
        return table

    yield _creer

    for uuid_de_la_table in uuids_des_tables_creees:
        django_shell(
            "from BaseBillet.models import Reglement, Vente\n"
            "from BaseBillet.services_vente import annuler_vente\n"
            "from laboutik.models import Table\n"
            f"table = Table.objects.get(uuid='{uuid_de_la_table}')\n"
            "ventes_ouvertes = Vente.objects.filter(\n"
            "    table=table, statut=Vente.Statut.EN_ATTENTE)\n"
            "for vente in ventes_ouvertes:\n"
            "    if not Reglement.objects.filter(vente=vente).exists():\n"
            "        annuler_vente(vente)\n"
            "table.archive = True\n"
            "if not Vente.objects.filter(\n"
            "        table=table, statut=Vente.Statut.EN_ATTENTE).exists():\n"
            "    table.statut = Table.LIBRE\n"
            "table.save(update_fields=['archive', 'statut'])\n"
        )


@pytest.fixture
def erreurs_de_la_page(page):
    """Note les erreurs JavaScript de la caisse ; le test echoue s'il y en a eu une.
    / Records JavaScript errors; the test fails if any occurred."""
    erreurs = []
    page.on("pageerror", lambda erreur: erreurs.append(str(erreur)))
    yield erreurs
    assert erreurs == [], f"Erreurs JavaScript : {erreurs}"


# ------------------------------------------------------------------ #
#  Lectures en base / Database reads
# ------------------------------------------------------------------ #


def _etat_de_la_table(django_shell, uuid_de_la_table):
    """Statut de la table et de sa derniere vente, et les reglements de cette vente.
    / Table status, its last sale and that sale's payments."""
    sortie = django_shell(
        "import json\n"
        "from BaseBillet.models import Reglement, Vente\n"
        "from laboutik.models import Table\n"
        f"table = Table.objects.get(uuid='{uuid_de_la_table}')\n"
        "vente = Vente.objects.filter(table=table).order_by('-datetime_creation').first()\n"
        "reglements = []\n"
        "if vente is not None:\n"
        "    for reglement in Reglement.objects.filter(vente=vente).order_by('datetime'):\n"
        "        reglements.append({\n"
        "            'uuid': str(reglement.uuid), 'moyen': reglement.moyen,\n"
        "            'montant': reglement.montant,\n"
        "            'cloture_de_l_avance': str(reglement.cloture_de_l_avance_id or ''),\n"
        "        })\n"
        "print('ETAT_JSON=' + json.dumps({\n"
        "    'statut_de_la_table': table.statut,\n"
        "    'vente': str(vente.uuid) if vente else '',\n"
        "    'statut_de_la_vente': vente.statut if vente else '',\n"
        "    'reglements': reglements,\n"
        "}))"
    )
    return _lire_json_marque(sortie, "ETAT_JSON=")


def _chiffres_du_service_en_cours(django_shell):
    """
    Ce que l'ecran Ventes affiche maintenant, lu dans la meme source que lui : le
    rapport unique en mode service, depuis la fin de la derniere J. Sans service en
    cours, la periode est vide (le tiroir vaut le fond, plus les parts non marquees).
    / What the Sales screen shows now, from the same source (service mode report).
    """
    sortie = django_shell(
        "import json\n"
        "from django.utils import timezone\n"
        "from comptabilite.rapport import MODE_SERVICE, RapportDesVentes\n"
        "from laboutik.views import _calculer_datetime_ouverture_service\n"
        "fin = timezone.now()\n"
        "debut = _calculer_datetime_ouverture_service() or fin\n"
        "rapport = RapportDesVentes(debut, fin, mode=MODE_SERVICE)\n"
        "tiroir = rapport.section_caisse_especes()\n"
        "offerts = rapport.section_offerts()\n"
        "print('SERVICE_JSON=' + json.dumps({\n"
        "    'chiffre_affaires': rapport.section_chiffre_affaires()['total_ttc_en_centimes'],\n"
        "    'solde_du_tiroir': tiroir['solde_theorique_en_centimes'],\n"
        "    'offert_en_partie': offerts['dont_offert_en_partie']['valeur_catalogue_en_centimes'],\n"
        "}))"
    )
    return _lire_json_marque(sortie, "SERVICE_JSON=")


def _la_cloture(django_shell, uuid_de_la_cloture):
    """
    Une J : ses bornes, la reconciliation et les additions ouvertes de son rapport,
    les reglements qu'elle a marques, et la somme des parts marquees des ventes
    soldees dans sa periode (le R3 attendu, recalcule par le marqueur).
    / A J: bounds, reconciliation, open bills, the payments it flagged, and the
    expected R3 recomputed from the markers.
    """
    sortie = django_shell(
        "import json\n"
        "from django.db.models import Sum\n"
        "from BaseBillet.models import Reglement, Vente\n"
        "from comptabilite.models import ClotureCaisse\n"
        f"cloture = ClotureCaisse.objects.get(uuid='{uuid_de_la_cloture}')\n"
        "reconciliation = cloture.rapport_json['reconciliation']\n"
        "parts_marquees_des_ventes_soldees = Reglement.objects.filter(\n"
        "    cloture_de_l_avance__isnull=False,\n"
        "    vente__statut=Vente.Statut.REGLEE,\n"
        "    vente__datetime_encaissement__gte=cloture.datetime_debut,\n"
        "    vente__datetime_encaissement__lt=cloture.datetime_fin,\n"
        ").aggregate(total=Sum('montant'))['total'] or 0\n"
        "print('CLOTURE_JSON=' + json.dumps({\n"
        "    'niveau': cloture.niveau,\n"
        "    'debut': cloture.datetime_debut.isoformat(),\n"
        "    'fin': cloture.datetime_fin.isoformat(),\n"
        "    'reconciliation': reconciliation,\n"
        "    'additions_ouvertes': cloture.rapport_json.get('additions_ouvertes', {}),\n"
        "    'offert_en_partie': cloture.rapport_json['offerts']\n"
        "        .get('dont_offert_en_partie', {}).get('valeur_catalogue_en_centimes', 0),\n"
        "    'reglements_marques': sorted(\n"
        "        str(u) for u in Reglement.objects.filter(cloture_de_l_avance=cloture)\n"
        "        .values_list('uuid', flat=True)),\n"
        "    'parts_marquees_des_ventes_soldees': parts_marquees_des_ventes_soldees,\n"
        "}, default=str))"
    )
    return _lire_json_marque(sortie, "CLOTURE_JSON=")


def _date_d_encaissement_de_la_vente(django_shell, uuid_de_la_vente):
    sortie = django_shell(
        "from BaseBillet.models import Vente\n"
        f"vente = Vente.objects.get(uuid='{uuid_de_la_vente}')\n"
        "print('ENCAISSEMENT=' + vente.datetime_encaissement.isoformat())"
    )
    return sortie.split("ENCAISSEMENT=")[-1].strip()


# ------------------------------------------------------------------ #
#  Gestes de la caisse / POS gestures
# ------------------------------------------------------------------ #


def _ouvrir_la_table(page, pos_page, table):
    """Ouvre la caisse « Restaurant », puis touche la tuile de la table dans la grille.
    / Opens the "Restaurant" POS, then taps the table's tile in the grid."""
    page.set_viewport_size({"width": 1280, "height": 800})
    pos_page(page, NOM_DU_POINT_DE_VENTE_A_TABLES)
    page.locator('[data-testid="resto-tables-screen"]').wait_for(state="visible")
    onglet_de_la_categorie = page.locator(
        f'[data-testid="resto-tables-onglet-{table["categorie"]}"]'
    )
    if onglet_de_la_categorie.count() > 0:
        onglet_de_la_categorie.click()
    page.locator(f'[data-testid="resto-table-tile-{table["uuid"]}"]').click()
    page.wait_for_url(f"**id_table={table['uuid']}**")
    page.locator("#products").wait_for(state="visible", timeout=10_000)
    expect(page.locator('[data-testid="resto-addition-table-nom"]')).to_have_text(
        table["nom"]
    )


def _toucher(page, uuid_du_produit, nombre_de_fois=1):
    tuile = page.locator(f'[data-testid="article-{uuid_du_produit}"]')
    for _numero in range(nombre_de_fois):
        tuile.click()


def _toucher_un_tarif(page, uuid_du_produit, uuid_du_tarif):
    """Article a plusieurs tarifs : la popup des tarifs, le tarif, puis Retour.
    / Multi-rate item: the rate popup, the rate, then Back."""
    page.locator(f'[data-testid="article-{uuid_du_produit}"]').click()
    expect(page.locator("#tarif-overlay")).to_be_visible()
    page.wait_for_function(
        """() => document.querySelector('.tarif-overlay-content')
            .getAnimations().every(animation => animation.playState === 'finished')"""
    )
    page.locator(f'[data-testid="tarif-btn-{uuid_du_tarif}"]').click()
    page.locator('[data-testid="tarif-btn-retour"]').click()
    expect(page.locator("#tarif-overlay")).to_be_hidden()


def _ajouter_et_envoyer(page, table):
    """« Ajouter et envoyer », puis Retour sur le message (le panier se vide).
    / "Add and send", then Back on the message (the cart empties)."""
    bouton = page.locator('[data-testid="addition-ajouter-a-la-table"]')
    expect(bouton).to_be_enabled()
    bouton.click()
    expect(page.locator('[data-testid="alerte-messages-texte"]')).to_contain_text(
        table["nom"]
    )
    page.locator('[data-testid="alerte-messages-retour"]').click()
    expect(page.locator('[data-testid="alerte-messages"]')).to_have_count(0)


def _ouvrir_le_partage_de_la_table(page):
    """Partage d'une table : « Encaisser », puis « Partager » ; ou « Reste … » si une
    part est deja payee.
    / Table sharing: "Pay" then "Share"; or "Remaining …" once a part is paid."""
    continuer_le_partage = page.locator(
        '[data-testid="resto-addition-table-continuer-partage"]'
    )
    if continuer_le_partage.count() > 0:
        continuer_le_partage.click()
    else:
        page.locator('[data-testid="resto-addition-table-encaisser"]').click()
        page.locator('[data-testid="paiement-btn-partager"]').click()
    expect(page.locator('[data-testid="partage-addition"]')).to_be_visible()


def _payer_une_part_au_montant(page, montant_en_euros_entiers, code_du_moyen="espece"):
    """Ecran de partage : facon « Montant », le montant au pave, puis « Payer en … ».
    / Sharing screen: "Amount" mode, the amount on the keypad, then "Pay by …"."""
    page.locator('[data-testid="partage-facon-montant"]').click()
    for chiffre in str(montant_en_euros_entiers):
        page.locator(
            f'[data-testid="partage-addition"] .numpad-touch[data-key="{chiffre}"]'
        ).click()
    page.locator(f'[data-testid="partage-payer-{code_du_moyen}"]').click()
    expect(page.locator('[data-testid="partage-message-succes"]')).to_be_visible()


def _quitter_le_partage(page):
    page.locator('[data-testid="partage-quitter"]').click()
    expect(page.locator('[data-testid="partage-addition"]')).to_have_count(0)


def _commander_et_payer_une_part(
    page, pos_page, donnees_de_la_demo, table, montant_de_la_part_en_euros
):
    """Table : un Burger (11 €) et une Pizza (12 €) envoyes, puis une part payee en
    especes. Le reste du : 23 € moins la part.
    / Table: Burger + Pizza (23 €) sent, then a cash part."""
    _ouvrir_la_table(page, pos_page, table)
    _toucher(page, donnees_de_la_demo["burger"])
    _toucher(page, donnees_de_la_demo["pizza"])
    _ajouter_et_envoyer(page, table)
    _ouvrir_le_partage_de_la_table(page)
    _payer_une_part_au_montant(page, montant_de_la_part_en_euros)
    _quitter_le_partage(page)


def _ouvrir_l_ecran_ventes(page, uuid_du_point_de_vente):
    page.goto(f"/laboutik/caisse/recap-en-cours/?uuid_pv={uuid_du_point_de_vente}")
    page.wait_for_load_state("networkidle")
    page.locator('[data-testid="ventes-recap"]').wait_for(state="visible")


def _demander_la_cloture(page):
    """« Clôturer toutes les caisses », puis « Confirmer la clôture ».
    / "Close all registers", then "Confirm the closure"."""
    page.locator('[data-testid="btn-cloture-caisse"]').click()
    expect(page.locator('[data-testid="cloture-confirmation"]')).to_be_visible()
    page.locator('[data-testid="btn-confirmer-cloture"]').click()


def _attendre_l_alerte_ou_le_z(page):
    """Apres la confirmation : l'alerte des ventes non terminees, ou l'ecran du Z.
    / After confirming: the unfinished-sales alert, or the Z screen."""
    page.locator(
        '[data-testid="cloture-tables-ouvertes"], [data-testid="cloture-rapport"]'
    ).first.wait_for(state="visible")


def _choisir_dans_l_alerte(page, testid_du_choix):
    """Clique un choix de l'alerte et attend l'ecran du Z. Rend l'uuid de la J, lu
    dans l'adresse du bouton « Imprimer un duplicata ».
    / Clicks an alert choice, waits for the Z screen, returns the J's uuid."""
    page.locator(f'[data-testid="{testid_du_choix}"]').click()
    return _uuid_de_la_cloture_affichee(page)


def _uuid_de_la_cloture_affichee(page):
    ecran_du_z = page.locator('[data-testid="cloture-rapport"]')
    expect(ecran_du_z).to_be_visible()
    adresse_du_duplicata = page.locator(
        '[data-testid="cloture-btn-duplicata"]'
    ).get_attribute("hx-post")
    correspondance = re.search(r"/caisse/([0-9a-f-]{36})/", adresse_du_duplicata)
    assert correspondance, f"uuid de la J introuvable dans {adresse_du_duplicata}"
    return correspondance.group(1)


def _cloturer_en_gardant(page, uuid_du_point_de_vente):
    """Ecran Ventes, cloture ; s'il reste des ventes non terminees, « Clôturer en
    gardant les additions ouvertes ». Rend l'uuid de la J.
    / Sales screen, closure, keeping open bills if asked. Returns the J's uuid."""
    _ouvrir_l_ecran_ventes(page, uuid_du_point_de_vente)
    _demander_la_cloture(page)
    _attendre_l_alerte_ou_le_z(page)
    if page.locator('[data-testid="cloture-tables-ouvertes"]').count() > 0:
        return _choisir_dans_l_alerte(page, "cloture-garder")
    return _uuid_de_la_cloture_affichee(page)


def _ligne_de_l_alerte(page, texte_de_la_ligne):
    return page.locator(
        '[data-testid="cloture-tables-ouvertes"] .card-confirm-row'
    ).filter(has_text=texte_de_la_ligne)


# ------------------------------------------------------------------ #
#  a. Garder une addition ouverte avec une part payee
#     / Keep an open bill with a paid part
# ------------------------------------------------------------------ #


def test_a_cloturer_en_gardant_marque_la_part_et_garde_l_addition_ouverte(
    page, pos_page, donnees_de_la_demo, tables_du_test, django_shell, erreurs_de_la_page
):
    """
    Table (Burger + Pizza = 23 €), « Ajouter et envoyer » : la table est occupee. Une
    part de 10 € en especes : l'ecran Ventes la compte dans le tiroir, pas dans le
    chiffre d'affaires. « Clôturer en gardant » : la J marque la part, la compte dans
    « reçu sur des additions ouvertes », l'addition reste ouverte (table occupee,
    vente en attente). L'ecran du Z et la fiche de l'admin listent l'addition.
    / Part paid on a table, closure keeping it open: the J flags the part, counts it
    as received on open bills, the bill stays open, the Z screens list it.
    """
    table = tables_du_test("E2E garder")

    # --- Commande et envoi / Order and send ---
    _ouvrir_la_table(page, pos_page, table)
    _toucher(page, donnees_de_la_demo["burger"])
    _toucher(page, donnees_de_la_demo["pizza"])
    _ajouter_et_envoyer(page, table)
    expect(page.locator('[data-testid="resto-addition-table-total"]')).to_contain_text(
        "23,00"
    )
    etat_apres_l_envoi = _etat_de_la_table(django_shell, table["uuid"])
    assert etat_apres_l_envoi["statut_de_la_table"] == "O"
    assert etat_apres_l_envoi["statut_de_la_vente"] == "EN_ATTENTE"

    # --- Une part de 10 € en especes / A 10 € cash part ---
    chiffres_avant_la_part = _chiffres_du_service_en_cours(django_shell)
    _ouvrir_le_partage_de_la_table(page)
    _payer_une_part_au_montant(page, 10)
    expect(page.locator('[data-testid="partage-deja-paye"]')).to_contain_text("10,00")
    expect(page.locator('[data-testid="partage-reste"]')).to_contain_text("13,00")
    _quitter_le_partage(page)

    etat_apres_la_part = _etat_de_la_table(django_shell, table["uuid"])
    assert len(etat_apres_la_part["reglements"]) == 1
    part_payee = etat_apres_la_part["reglements"][0]
    assert part_payee["moyen"] == "CA"
    assert part_payee["montant"] == 1000
    assert part_payee["cloture_de_l_avance"] == ""

    # --- Ecran Ventes : la part est dans le tiroir, pas dans le chiffre d'affaires ---
    # --- Sales screen: the part is in the drawer, not in the revenue ---
    _ouvrir_l_ecran_ventes(page, donnees_de_la_demo["restaurant"])
    solde_du_tiroir_affiche = _centimes_du_texte(
        page.locator('[data-testid="recap-solde-du-tiroir"]').inner_text()
    )
    total_affiche = _centimes_du_texte(
        page.locator('[data-testid="recap-total"]').inner_text()
    )
    assert solde_du_tiroir_affiche == chiffres_avant_la_part["solde_du_tiroir"] + 1000
    assert total_affiche == chiffres_avant_la_part["chiffre_affaires"]

    # --- Cloture en gardant / Closure keeping the bills ---
    _demander_la_cloture(page)
    expect(page.locator('[data-testid="cloture-tables-ouvertes"]')).to_be_visible()
    ligne_de_la_table = _ligne_de_l_alerte(page, table["nom"])
    expect(ligne_de_la_table).to_contain_text("reste 13,00")
    expect(ligne_de_la_table).to_contain_text("déjà reçu 10,00")
    uuid_de_la_j = _choisir_dans_l_alerte(page, "cloture-garder")

    # --- Ecran du Z : le bloc « Additions ouvertes » et la phrase ---
    # --- Z screen: the "Open bills" block and the sentence ---
    bloc_des_additions_ouvertes = page.locator(
        '[data-testid="cloture-additions-ouvertes"]'
    )
    expect(bloc_des_additions_ouvertes).to_be_visible()
    expect(bloc_des_additions_ouvertes).to_contain_text(table["nom"])
    expect(
        page.locator('[data-testid="cloture-phrase-reconciliation"]')
    ).to_contain_text("reçu sur des additions ouvertes")

    # --- La J en base / The J in the database ---
    cloture = _la_cloture(django_shell, uuid_de_la_j)
    assert cloture["niveau"] == "J"
    reconciliation = cloture["reconciliation"]
    uuids_du_detail_des_avances = sorted(
        avance["uuid"] for avance in reconciliation["detail_des_avances"]
    )
    assert part_payee["uuid"] in uuids_du_detail_des_avances
    assert reconciliation["recu_sur_additions_ouvertes_en_centimes"] == sum(
        avance["montant_en_centimes"] for avance in reconciliation["detail_des_avances"]
    )
    # Le marqueur est pose sur EXACTEMENT les reglements du detail.
    # / The marker is set on EXACTLY the detail's payments.
    assert cloture["reglements_marques"] == uuids_du_detail_des_avances

    addition_dans_le_z = [
        addition
        for addition in cloture["additions_ouvertes"]["additions"]
        if addition["vente"] == etat_apres_la_part["vente"]
    ]
    assert len(addition_dans_le_z) == 1
    assert addition_dans_le_z[0]["table"] == table["nom"]
    assert addition_dans_le_z[0]["total_en_centimes"] == 2300
    assert addition_dans_le_z[0]["deja_recu_en_centimes"] == 1000
    assert addition_dans_le_z[0]["reste_en_centimes"] == 1300

    # --- L'addition reste ouverte / The bill stays open ---
    etat_apres_la_cloture = _etat_de_la_table(django_shell, table["uuid"])
    assert etat_apres_la_cloture["statut_de_la_table"] == "O"
    assert etat_apres_la_cloture["statut_de_la_vente"] == "EN_ATTENTE"
    assert etat_apres_la_cloture["reglements"][0]["cloture_de_l_avance"] == uuid_de_la_j

    # --- Fiche de la cloture dans l'admin : 1re colonne « Addition » ---
    # --- Admin closure page: first column "Addition" ---
    page.goto(f"/admin/comptabilite/cloturecaisse/{uuid_de_la_j}/change/")
    tableau_par_addition = page.locator(
        '[data-testid="comptabilite-additions-ouvertes-par-addition"]'
    )
    expect(tableau_par_addition).to_have_count(1)
    entete_de_la_premiere_colonne = tableau_par_addition.locator("thead th").first
    assert entete_de_la_premiere_colonne.text_content().strip() == "Addition"
    assert table["nom"] in tableau_par_addition.text_content()

    # --- Solder l'addition (pas de reste ouvert dans la base de dev) ---
    # --- Settle the bill (no open leftover in the dev database) ---
    _ouvrir_la_table(page, pos_page, table)
    _ouvrir_le_partage_de_la_table(page)
    page.locator('[data-testid="partage-facon-reste"]').click()
    page.locator('[data-testid="partage-payer-carte_bancaire"]').click()
    expect(page.locator('[data-testid="paiement-succes"]')).to_be_visible()
    assert (
        _etat_de_la_table(django_shell, table["uuid"])["statut_de_la_vente"] == "REGLEE"
    )


# ------------------------------------------------------------------ #
#  b. Le lendemain : offrir le reste, puis la J suivante
#     / Next day: offer the rest, then the next J
# ------------------------------------------------------------------ #


def test_b_offrir_le_reste_solde_l_addition_et_la_j_suivante_retire_la_part(
    page, pos_page, donnees_de_la_demo, tables_du_test, django_shell, erreurs_de_la_page
):
    """
    Une part de 10 € est comptee par une J (« garder »). Le service suivant, en mode
    gerant, « Offrir le reste » (13 €) solde l'addition : vente reglee, reglement
    offert de 13 €, table libre. L'ecran Ventes : chiffre d'affaires +10 € (la part),
    tiroir inchange (la part est deja comptee la veille), « dont offert en partie ».
    La J suivante : « reçu les jours précédents » retire la part, son marqueur ne
    change pas.
    / Next service: offering the rest settles the bill; the next J subtracts the part
    received the day before.
    """
    table = tables_du_test("E2E offrir")
    _commander_et_payer_une_part(page, pos_page, donnees_de_la_demo, table, 10)
    uuid_de_la_j_de_la_part = _cloturer_en_gardant(
        page, donnees_de_la_demo["restaurant"]
    )
    part_payee = _etat_de_la_table(django_shell, table["uuid"])["reglements"][0]
    assert part_payee["cloture_de_l_avance"] == uuid_de_la_j_de_la_part

    # --- Le service suivant : offrir le reste / Next service: offer the rest ---
    chiffres_avant_l_offre = _chiffres_du_service_en_cours(django_shell)
    _ouvrir_la_table(page, pos_page, table)
    _ouvrir_le_partage_de_la_table(page)
    bouton_offrir_le_reste = page.locator('[data-testid="partage-offrir-le-reste"]')
    expect(bouton_offrir_le_reste).to_contain_text("13,00")
    bouton_offrir_le_reste.click()
    expect(page.locator('[data-testid="paiement-succes"]')).to_be_visible()

    etat_apres_l_offre = _etat_de_la_table(django_shell, table["uuid"])
    assert etat_apres_l_offre["statut_de_la_vente"] == "REGLEE"
    assert etat_apres_l_offre["statut_de_la_table"] == "L"
    reglements_offerts = [
        reglement
        for reglement in etat_apres_l_offre["reglements"]
        if reglement["moyen"] == "NA"
    ]
    assert len(reglements_offerts) == 1
    assert reglements_offerts[0]["montant"] == 1300
    assert reglements_offerts[0]["cloture_de_l_avance"] == ""

    # --- Ecran Ventes / Sales screen ---
    _ouvrir_l_ecran_ventes(page, donnees_de_la_demo["restaurant"])
    total_affiche = _centimes_du_texte(
        page.locator('[data-testid="recap-total"]').inner_text()
    )
    solde_du_tiroir_affiche = _centimes_du_texte(
        page.locator('[data-testid="recap-solde-du-tiroir"]').inner_text()
    )
    assert total_affiche == chiffres_avant_l_offre["chiffre_affaires"] + 1000
    assert solde_du_tiroir_affiche == chiffres_avant_l_offre["solde_du_tiroir"]
    ligne_offert_en_partie = page.locator('[data-testid="recap-offerts-en-partie"]')
    expect(ligne_offert_en_partie).to_contain_text("dont offert en partie")
    # Burger (11 €) offert en entier, Pizza offerte pour 2 € sur 12 € : 2 € en partie.
    # / Burger fully offered, Pizza offered for 2 € out of 12 €.
    valeur_offerte_en_partie = _centimes_du_texte(
        ligne_offert_en_partie.locator("td").nth(2).inner_text()
    )
    assert valeur_offerte_en_partie == chiffres_avant_l_offre["offert_en_partie"] + 200

    # --- La J suivante / The next J ---
    uuid_de_la_j_du_solde = _cloturer_en_gardant(page, donnees_de_la_demo["restaurant"])
    expect(
        page.locator('[data-testid="cloture-phrase-reconciliation"]')
    ).to_contain_text("reçu les jours précédents")
    cloture_du_solde = _la_cloture(django_shell, uuid_de_la_j_du_solde)
    date_d_encaissement = _date_d_encaissement_de_la_vente(
        django_shell, etat_apres_l_offre["vente"]
    )
    assert cloture_du_solde["debut"] <= date_d_encaissement < cloture_du_solde["fin"]
    recu_les_jours_precedents = cloture_du_solde["reconciliation"][
        "recu_les_jours_precedents_en_centimes"
    ]
    assert recu_les_jours_precedents <= -1000
    assert (
        recu_les_jours_precedents
        == -cloture_du_solde["parts_marquees_des_ventes_soldees"]
    )
    assert cloture_du_solde["offert_en_partie"] >= 200
    # Le marqueur de la part ne bouge pas : elle reste comptee par sa J.
    # / The part's marker does not move.
    part_apres_le_solde = _etat_de_la_table(django_shell, table["uuid"])["reglements"][
        0
    ]
    assert part_apres_le_solde["cloture_de_l_avance"] == uuid_de_la_j_de_la_part
    assert part_payee["uuid"] not in cloture_du_solde["reglements_marques"]


# ------------------------------------------------------------------ #
#  c. Addition partagee du comptoir dans l'alerte
#     / Counter shared bill in the alert
# ------------------------------------------------------------------ #


def test_c_une_addition_partagee_du_comptoir_est_listee_dans_l_alerte(
    page, pos_page, donnees_de_la_demo, django_shell, erreurs_de_la_page
):
    """
    Comptoir (« Bar », sans table) : Coca + Chips + Pastis = 9 €, « Partager », une
    part de 4 € en especes. L'alerte de cloture liste cette addition avec « reste
    5,00 € · déjà reçu 4,00 € ». « Retour » ne cloture rien. Puis l'addition est
    reprise depuis l'ecran Ventes et le reste paye par carte : vente reglee.
    / Counter shared bill listed in the closure alert with "remaining · received".
    """
    page.set_viewport_size({"width": 1280, "height": 800})
    pos_page(page, NOM_DU_POINT_DE_VENTE_DU_COMPTOIR)
    _toucher(page, donnees_de_la_demo["coca"])
    _toucher(page, donnees_de_la_demo["chips"])
    _toucher(page, donnees_de_la_demo["pastis"])
    bouton_valider = page.locator('[data-testid="addition-valider"]')
    expect(bouton_valider).to_be_enabled()
    bouton_valider.click()
    page.locator('[data-testid="paiement-btn-partager"]').click()
    expect(page.locator('[data-testid="partage-addition"]')).to_be_visible()
    _payer_une_part_au_montant(page, 4)
    uuid_de_l_addition = page.locator(
        '#partage-form input[name="uuid_addition"]'
    ).input_value()
    assert uuid_de_l_addition
    _quitter_le_partage(page)

    # --- L'alerte de cloture / The closure alert ---
    _ouvrir_l_ecran_ventes(page, donnees_de_la_demo["bar"])
    _demander_la_cloture(page)
    bloc_du_comptoir = page.locator('[data-testid="cloture-additions-du-comptoir"]')
    expect(bloc_du_comptoir).to_be_visible()
    ligne_de_l_addition = (
        bloc_du_comptoir.locator(".card-confirm-row")
        .filter(has_text="reste 5,00")
        .filter(has_text="déjà reçu 4,00")
    )
    expect(ligne_de_l_addition.first).to_contain_text(NOM_DU_POINT_DE_VENTE_DU_COMPTOIR)
    page.locator('[data-testid="cloture-retour"]').click()
    expect(page.locator('[data-testid="cloture-tables-ouvertes"]')).to_have_count(0)

    # --- Reprendre depuis l'ecran Ventes et payer le reste par carte ---
    # --- Resume from the Sales screen and pay the rest by card ---
    _ouvrir_l_ecran_ventes(page, donnees_de_la_demo["bar"])
    page.locator('[data-testid="ventes-en-pause-titre"]').click()
    page.locator(f'a.pause-bt-reprendre[href*="partage={uuid_de_l_addition}"]').click()
    expect(page.locator('[data-testid="partage-addition"]')).to_be_visible()
    expect(page.locator('[data-testid="partage-reste"]')).to_contain_text("5,00")
    page.locator('[data-testid="partage-facon-reste"]').click()
    page.locator('[data-testid="partage-payer-carte_bancaire"]').click()
    expect(page.locator('[data-testid="paiement-succes"]')).to_be_visible()

    sortie = django_shell(
        "from BaseBillet.models import Vente\n"
        f"print('STATUT=' + Vente.objects.get(uuid='{uuid_de_l_addition}').statut)"
    )
    assert sortie.split("STATUT=")[-1].strip() == "REGLEE"


# ------------------------------------------------------------------ #
#  d. Clôturer et abandonner / Close and give up
# ------------------------------------------------------------------ #


def test_d_cloturer_et_abandonner_annule_la_table_sans_part_et_epargne_l_autre(
    page, pos_page, donnees_de_la_demo, tables_du_test, django_shell, erreurs_de_la_page
):
    """
    Deux tables : l'une sans part (une pinte de Blonde Pression, au stock suivi, et un
    Coca), l'autre avec une part de 10 € payee. « Clôturer et abandonner » : la table
    sans part a sa vente annulee, redevient libre, et sa pinte sort du stock en perte
    (mouvement « Perte/casse », motif = la table). La table avec une part est
    epargnee : vente en attente, table occupee, part marquee par la J.
    / Abandon: the table without a part is cancelled (free table, stock loss); the
    table with a paid part is spared.
    """
    table_sans_part = tables_du_test("E2E abandon")
    table_avec_part = tables_du_test("E2E epargnee")

    _commander_et_payer_une_part(
        page, pos_page, donnees_de_la_demo, table_avec_part, 10
    )

    _ouvrir_la_table(page, pos_page, table_sans_part)
    _toucher_un_tarif(page, donnees_de_la_demo["blonde"], donnees_de_la_demo["pinte"])
    _toucher(page, donnees_de_la_demo["coca"])
    _ajouter_et_envoyer(page, table_sans_part)
    vente_sans_part = _etat_de_la_table(django_shell, table_sans_part["uuid"])["vente"]

    # --- L'alerte liste les deux tables / The alert lists both tables ---
    _ouvrir_l_ecran_ventes(page, donnees_de_la_demo["restaurant"])
    _demander_la_cloture(page)
    expect(page.locator('[data-testid="cloture-tables-ouvertes"]')).to_be_visible()
    expect(_ligne_de_l_alerte(page, table_sans_part["nom"])).to_contain_text(
        "reste 10,00"
    )
    expect(_ligne_de_l_alerte(page, table_avec_part["nom"])).to_contain_text(
        "déjà reçu 10,00"
    )
    uuid_de_la_j = _choisir_dans_l_alerte(page, "cloture-abandonner")

    # --- La table sans part : vente annulee, table libre, stock en perte ---
    # --- Table without a part: sale cancelled, table free, stock loss ---
    etat_sans_part = _etat_de_la_table(django_shell, table_sans_part["uuid"])
    assert etat_sans_part["vente"] == vente_sans_part
    assert etat_sans_part["statut_de_la_vente"] == "ANNULEE"
    assert etat_sans_part["statut_de_la_table"] == "L"
    sortie_des_pertes = django_shell(
        "import json\n"
        "from inventaire.models import MouvementStock, TypeMouvement\n"
        "pertes = MouvementStock.objects.filter(\n"
        f"    stock__uuid='{donnees_de_la_demo['stock_de_la_blonde']}',\n"
        "    type_mouvement=TypeMouvement.PE,\n"
        f"    motif__contains='{table_sans_part['nom']}',\n"
        ")\n"
        "print('PERTES_JSON=' + json.dumps(list(pertes.values_list('quantite', flat=True))))"
    )
    quantites_perdues = _lire_json_marque(sortie_des_pertes, "PERTES_JSON=")
    assert quantites_perdues == [-donnees_de_la_demo["contenance_de_la_pinte"]]

    # --- La table avec une part : epargnee / Table with a part: spared ---
    etat_avec_part = _etat_de_la_table(django_shell, table_avec_part["uuid"])
    assert etat_avec_part["statut_de_la_vente"] == "EN_ATTENTE"
    assert etat_avec_part["statut_de_la_table"] == "O"
    assert etat_avec_part["reglements"][0]["cloture_de_l_avance"] == uuid_de_la_j

    # --- Solder la table epargnee / Settle the spared table ---
    _ouvrir_la_table(page, pos_page, table_avec_part)
    _ouvrir_le_partage_de_la_table(page)
    page.locator('[data-testid="partage-facon-reste"]').click()
    page.locator('[data-testid="partage-payer-carte_bancaire"]').click()
    expect(page.locator('[data-testid="paiement-succes"]')).to_be_visible()


# ------------------------------------------------------------------ #
#  e. Le texte de la confirmation / The confirmation text
# ------------------------------------------------------------------ #


def test_e_la_confirmation_de_cloture_n_annonce_plus_la_fermeture_des_tables(
    page, pos_page, donnees_de_la_demo, erreurs_de_la_page
):
    """
    Une vente en especes au comptoir (le service est en cours), puis l'ecran Ventes :
    la confirmation de cloture annonce le choix garder / abandonner, plus la
    fermeture des tables. « Annuler » ne cloture rien.
    / The closure confirmation announces the keep / give up choice.
    """
    page.set_viewport_size({"width": 1280, "height": 800})
    pos_page(page, NOM_DU_POINT_DE_VENTE_DU_COMPTOIR)
    _toucher(page, donnees_de_la_demo["coca"])
    page.locator('[data-testid="addition-valider"]').click()
    page.locator('[data-testid="paiement-btn-especes"]').click()
    page.locator('[data-testid="paiement-btn-valider"]').click()
    expect(page.locator('[data-testid="paiement-succes"]')).to_be_visible()

    _ouvrir_l_ecran_ventes(page, donnees_de_la_demo["bar"])
    page.locator('[data-testid="btn-cloture-caisse"]').click()
    confirmation = page.locator('[data-testid="cloture-confirmation"]')
    expect(confirmation).to_be_visible()
    expect(confirmation).to_contain_text(
        "vous choisirez ensuite de les garder ou de les abandonner"
    )
    expect(confirmation).not_to_contain_text("seront fermées")
    page.locator('[data-testid="btn-annuler-cloture"]').click()
    expect(confirmation).to_be_hidden()


# ------------------------------------------------------------------ #
#  f, g. La cle d'idempotence de « Ajouter et envoyer »
#        / The "Add and send" idempotency key
# ------------------------------------------------------------------ #


def _lignes_de_la_vente(django_shell, uuid_de_la_vente):
    sortie = django_shell(
        "import json\n"
        "from BaseBillet.models import LigneArticle\n"
        f"lignes = LigneArticle.objects.filter(vente__uuid='{uuid_de_la_vente}')\n"
        "print('LIGNES_JSON=' + json.dumps([\n"
        "    {'uuid_transaction': str(ligne.uuid_transaction), 'qty': str(ligne.qty)}\n"
        "    for ligne in lignes]))"
    )
    return _lire_json_marque(sortie, "LIGNES_JSON=")


def _cle_d_envoi_de_la_page(page):
    return page.locator("#addition-cle-envoi").input_value()


def test_f_un_envoi_rejoue_avec_la_meme_cle_n_ecrit_rien_deux_fois(
    page, pos_page, donnees_de_la_demo, tables_du_test, django_shell
):
    """
    La reponse du 1er « Ajouter et envoyer » se perd : le serveur l'a traitee, mais
    le navigateur recoit un 504 (delai depasse du proxy, wifi faible). Le panier
    reste plein, la cle ne change pas. Le 2e appui repart avec la meme cle : le
    serveur repond « Déjà ajouté à la table » et n'ecrit aucune ligne de plus.
    / The first response is lost (the browser gets a proxy 504); the second tap with
    the same key writes nothing and says "Already added to the table".

    Le 504 est simule par Playwright, pas une coupure reseau : apres une erreur
    reseau (htmx:sendError), l'extension loading-states ne retire jamais
    `data-loading-disable` (elle attend htmx:beforeOnLoad), le bouton reste grise.
    / A 504, not a network error: after a network error the button stays disabled.
    """
    table = tables_du_test("E2E rejeu")
    _ouvrir_la_table(page, pos_page, table)
    _toucher(page, donnees_de_la_demo["coca"], nombre_de_fois=2)
    cle_avant_l_envoi = _cle_d_envoi_de_la_page(page)

    # Le 1er envoi part au serveur, mais le navigateur recoit un 504 a la place de
    # la reponse.
    # / The first send reaches the server, the browser gets a 504 instead.
    envois_interceptes = []

    def perdre_la_premiere_reponse(route):
        envois_interceptes.append(route.request.post_data)
        route.fetch()
        route.fulfill(status=504, body="Gateway Timeout")

    page.route("**/laboutik/commande/ajouter_a_la_table/", perdre_la_premiere_reponse)
    with page.expect_response(lambda reponse: reponse.status == 504):
        page.locator('[data-testid="addition-ajouter-a-la-table"]').click()
    page.unroute("**/laboutik/commande/ajouter_a_la_table/")
    assert len(envois_interceptes) == 1
    assert f"cle_idempotence_envoi={cle_avant_l_envoi}" in envois_interceptes[0]

    vente = _etat_de_la_table(django_shell, table["uuid"])["vente"]
    lignes_apres_le_premier_envoi = _lignes_de_la_vente(django_shell, vente)
    assert len(lignes_apres_le_premier_envoi) >= 1
    assert _cle_d_envoi_de_la_page(page) == cle_avant_l_envoi

    # --- 2e appui, meme cle / Second tap, same key ---
    bouton = page.locator('[data-testid="addition-ajouter-a-la-table"]')
    expect(bouton).to_be_enabled()
    bouton.click()
    expect(page.locator('[data-testid="alerte-messages-texte"]')).to_contain_text(
        f"Déjà ajouté à la table {table['nom']}"
    )
    page.locator('[data-testid="alerte-messages-retour"]').click()

    lignes_apres_le_second_envoi = _lignes_de_la_vente(django_shell, vente)
    assert lignes_apres_le_second_envoi == lignes_apres_le_premier_envoi
    for ligne in lignes_apres_le_second_envoi:
        assert ligne["uuid_transaction"] == cle_avant_l_envoi
    expect(page.locator('[data-testid="resto-addition-table-total"]')).to_contain_text(
        "6,00"
    )


def test_g_la_cle_d_envoi_est_renouvelee_apres_un_envoi_reussi(
    page, pos_page, donnees_de_la_demo, tables_du_test, django_shell, erreurs_de_la_page
):
    """
    Apres un « Ajouter et envoyer » reussi, le champ cache `cle_idempotence_envoi`
    porte une nouvelle cle (un uuid) : le panier suivant n'est pas pris pour un 2e
    appui. Les lignes du 1er envoi portent l'ancienne cle ; un 2e panier est ecrit.
    / After a successful send the hidden key changes; a second cart is written.
    """
    table = tables_du_test("E2E cle")
    _ouvrir_la_table(page, pos_page, table)
    cle_du_premier_envoi = _cle_d_envoi_de_la_page(page)
    assert re.fullmatch(r"[0-9a-f-]{36}", cle_du_premier_envoi)

    _toucher(page, donnees_de_la_demo["coca"])
    _ajouter_et_envoyer(page, table)
    cle_du_second_envoi = _cle_d_envoi_de_la_page(page)
    assert re.fullmatch(r"[0-9a-f-]{36}", cle_du_second_envoi)
    assert cle_du_second_envoi != cle_du_premier_envoi

    _toucher(page, donnees_de_la_demo["coca"])
    _ajouter_et_envoyer(page, table)
    assert _cle_d_envoi_de_la_page(page) not in (
        cle_du_premier_envoi,
        cle_du_second_envoi,
    )

    vente = _etat_de_la_table(django_shell, table["uuid"])["vente"]
    cles_des_lignes = sorted(
        {
            ligne["uuid_transaction"]
            for ligne in _lignes_de_la_vente(django_shell, vente)
        }
    )
    assert cles_des_lignes == sorted([cle_du_premier_envoi, cle_du_second_envoi])


# ------------------------------------------------------------------ #
#  h. Abandonner une table sans aucune vente reglee
#     / Give up a table with no settled sale
# ------------------------------------------------------------------ #


def _nombre_de_clotures_journalieres(django_shell):
    sortie = django_shell(
        "from comptabilite.models import ClotureCaisse\n"
        "print('NOMBRE_DE_J=' + str(ClotureCaisse.objects.filter(niveau='J').count()))"
    )
    return int(sortie.split("NOMBRE_DE_J=")[-1].strip())


def _clore_le_service_en_cours_s_il_y_en_a_un(
    page, django_shell, uuid_du_point_de_vente
):
    """Le service est en cours (une vente reglee, ou une part pas encore comptee par
    une J) : une J « en gardant », par la vraie caisse. Sinon, rien.
    / If a service is in progress, close it keeping open bills; otherwise nothing."""
    sortie = django_shell(
        "from laboutik.views import _calculer_datetime_ouverture_service\n"
        "service_en_cours = _calculer_datetime_ouverture_service() is not None\n"
        "print('SERVICE_EN_COURS=' + str(service_en_cours))"
    )
    if "SERVICE_EN_COURS=True" in sortie:
        _cloturer_en_gardant(page, uuid_du_point_de_vente)


def test_h_une_table_sans_aucune_vente_reglee_peut_etre_abandonnee(
    page, pos_page, donnees_de_la_demo, tables_du_test, django_shell, erreurs_de_la_page
):
    """
    Une table recoit un Burger (11 €), « Ajouter et envoyer ». Puis le service est
    clos en gardant : plus aucune vente reglee depuis la derniere J. L'ecran Ventes dit « Aucune
    vente depuis la dernière clôture » mais propose « Clôturer toutes les caisses ».
    L'alerte liste la table. « Clôturer en gardant » : « Aucune vente à clôturer »,
    la table reste occupee. « Clôturer et abandonner » : la vente est annulee, la
    table libre, et aucune J n'est creee (il n'y avait rien a clore). Les deux
    messages remplacent l'alerte, l'ecran Ventes reste dessous.
    / With no settled sale since the last J, an open table can still be given up:
    sale cancelled, table free, no new J.
    """
    table = tables_du_test("E2E sans vente")

    _ouvrir_la_table(page, pos_page, table)
    _toucher(page, donnees_de_la_demo["burger"])
    _ajouter_et_envoyer(page, table)
    etat_apres_l_envoi = _etat_de_la_table(django_shell, table["uuid"])
    assert etat_apres_l_envoi["statut_de_la_table"] == "O"
    assert etat_apres_l_envoi["statut_de_la_vente"] == "EN_ATTENTE"

    # « Garder » laisse l'addition de la table ouverte : apres cette J, il ne reste
    # aucune vente reglee, seulement des additions ouvertes.
    # / "Keep" leaves the table bill open: after this J, no settled sale remains.
    _clore_le_service_en_cours_s_il_y_en_a_un(
        page, django_shell, donnees_de_la_demo["restaurant"]
    )
    nombre_de_j_avant = _nombre_de_clotures_journalieres(django_shell)

    # --- Ecran Ventes : aucune vente, mais la cloture est proposee ---
    # --- Sales screen: no sale, but the closure is offered ---
    _ouvrir_l_ecran_ventes(page, donnees_de_la_demo["restaurant"])
    expect(page.locator('[data-testid="recap-aucune-vente"]')).to_be_visible()
    expect(
        page.locator('[data-testid="recap-ventes-ouvertes-sans-vente"]')
    ).to_be_visible()
    expect(page.locator('[data-testid="btn-cloture-caisse"]')).to_be_visible()

    # --- « Garder » : rien a clore, l'ecran le dit ---
    # --- "Keep": nothing to close, the screen says so ---
    _demander_la_cloture(page)
    expect(page.locator('[data-testid="cloture-tables-ouvertes"]')).to_be_visible()
    expect(_ligne_de_l_alerte(page, table["nom"])).to_contain_text("reste 11,00")
    page.locator('[data-testid="cloture-garder"]').click()
    expect(page.locator('[data-testid="alerte-messages-texte"]')).to_contain_text(
        "Aucune vente à clôturer"
    )
    expect(page.locator('[data-testid="cloture-tables-ouvertes"]')).to_have_count(0)
    expect(page.locator('[data-testid="ventes-recap"]')).to_be_visible()
    page.locator('[data-testid="alerte-messages-retour"]').click()
    assert _etat_de_la_table(django_shell, table["uuid"])["statut_de_la_table"] == "O"

    # La confirmation s'est fermee des l'envoi : rien ne reste sous le message.
    # / The confirmation closed on send: nothing stays under the message.
    expect(page.locator('[data-testid="cloture-confirmation"]')).to_be_hidden()

    # --- Cloturer et abandonner / Close and give up ---
    _demander_la_cloture(page)
    expect(page.locator('[data-testid="cloture-tables-ouvertes"]')).to_be_visible()
    page.locator('[data-testid="cloture-abandonner"]').click()
    expect(page.locator('[data-testid="alerte-messages-texte"]')).to_contain_text(
        "ont été abandonnées"
    )
    expect(page.locator('[data-testid="cloture-tables-ouvertes"]')).to_have_count(0)

    # --- En base : vente annulee, table libre, aucune J ---
    # --- Database: sale cancelled, table free, no J ---
    etat_apres_l_abandon = _etat_de_la_table(django_shell, table["uuid"])
    assert etat_apres_l_abandon["vente"] == etat_apres_l_envoi["vente"]
    assert etat_apres_l_abandon["statut_de_la_vente"] == "ANNULEE"
    assert etat_apres_l_abandon["statut_de_la_table"] == "L"
    assert _nombre_de_clotures_journalieres(django_shell) == nombre_de_j_avant
