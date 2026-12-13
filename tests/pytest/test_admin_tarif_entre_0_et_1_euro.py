"""
Admin : un tarif entre 0 et 1 € n'est refusé que pour un produit vendu en ligne.
/ Admin: a price between 0 and 1 € is only refused for a product sold online.

LOCALISATION : tests/pytest/test_admin_tarif_entre_0_et_1_euro.py

Le minimum de 1 € est imposé par Stripe (paiement en ligne). Un article vendu
seulement en caisse peut valoir 0,50 €.
/ The 1 € minimum is a Stripe rule; a POS-only article may cost 0.50 €.

Ce qui est vérifié :
- tarifs de caisse (POSPriceInlineFormSet) : 0,50 € accepté pour un article de
  vente, refusé pour une adhésion vendue en caisse ;
- tarif de fût (FutPriceInlineForm) : 0,50 € accepté ;
- fiche Tarif seule (PriceChangeForm) : selon le produit.

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_admin_tarif_entre_0_et_1_euro.py -v
"""

import uuid

import pytest
from django.forms import inlineformset_factory
from django_tenants.utils import tenant_context

from BaseBillet.models import Price, Product

pytestmark = pytest.mark.django_db


# Le msgid est en anglais (code ancien) ; les tests tournent en français : on
# compare au message TRADUIT. / Old English msgid: compare to the translation.
def message_du_minimum():
    from django.utils.translation import gettext

    return gettext("A rate cannot be between 0€ and 1€")


def creer_un_produit(categorie_article=Product.NONE, methode_caisse=Product.VENTE):
    return Product.objects.create(
        name=f"TEST_0_1_euro {uuid.uuid4().hex[:6]}",
        categorie_article=categorie_article,
        methode_caisse=methode_caisse,
        publish=True,
    )


def formset_des_tarifs_de_caisse(produit, prix):
    """Le formset des tarifs de la fiche « article de caisse », avec un tarif.
    / The POS article prices formset, with one price."""
    from Administration.admin.products import POSPriceInlineForm, POSPriceInlineFormSet

    classe_du_formset = inlineformset_factory(
        Product,
        Price,
        form=POSPriceInlineForm,
        formset=POSPriceInlineFormSet,
        fields=["name", "prix", "free_price", "non_fiduciaire", "asset", "order"],
        extra=0,
    )
    prefixe = classe_du_formset.get_default_prefix()
    donnees = {
        f"{prefixe}-TOTAL_FORMS": "1",
        f"{prefixe}-INITIAL_FORMS": "0",
        f"{prefixe}-MIN_NUM_FORMS": "0",
        f"{prefixe}-MAX_NUM_FORMS": "1000",
        f"{prefixe}-0-name": "Bonbon",
        f"{prefixe}-0-prix": prix,
        f"{prefixe}-0-order": "1",
    }
    return classe_du_formset(data=donnees, instance=produit)


def test_un_article_de_caisse_peut_valoir_moins_de_1_euro(tenant):
    """Article de vente (caisse seulement) : 0,50 € accepté.
    / POS-only sale article: 0.50 € accepted."""
    with tenant_context(tenant):
        formset = formset_des_tarifs_de_caisse(creer_un_produit(), "0.50")

        assert formset.is_valid(), formset.errors


def test_une_adhesion_vendue_en_caisse_garde_le_minimum(tenant):
    """Adhésion (aussi vendue en ligne, par Stripe) : 0,50 € refusé.
    / Membership (also sold online): 0.50 € refused."""
    with tenant_context(tenant):
        adhesion = creer_un_produit(
            categorie_article=Product.ADHESION, methode_caisse=Product.ADHESION_POS
        )
        formset = formset_des_tarifs_de_caisse(adhesion, "0.50")

        assert not formset.is_valid()
        assert message_du_minimum() in str(formset.errors)


def test_un_tarif_de_fut_peut_valoir_moins_de_1_euro(tenant):
    """Fût (caisse seulement) : 0,50 € le litre accepté.
    / Keg (POS only): 0.50 € per litre accepted."""
    from Administration.admin.products import FutPriceInlineForm

    with tenant_context(tenant):
        formulaire = FutPriceInlineForm(
            data={"name": "Litre", "prix": "0.50", "order": "1"},
        )
        formulaire.is_valid()

        assert "prix" not in formulaire.errors


@pytest.mark.parametrize(
    "categorie_article, refuse",
    [(Product.NONE, False), (Product.ADHESION, True), (Product.BILLET, True)],
)
def test_la_fiche_tarif_seule_juge_selon_le_produit(tenant, categorie_article, refuse):
    """Fiche « Tarif » de l'admin : 0,50 € refusé seulement si le produit est
    vendu en ligne. / Standalone price form: refused only for online products."""
    from Administration.admin.prices import PriceChangeForm

    # L'admin construit le formulaire avec les champs de ses fieldsets
    # (PriceAdmin.fieldsets), dont manual_validation, que __init__ lit.
    # / The admin builds the form with its fieldsets' fields.
    class FormulaireCommeDansLAdmin(PriceChangeForm):
        class Meta(PriceChangeForm.Meta):
            fields = PriceChangeForm.Meta.fields + (
                "manual_validation",
                "commitment",
                "reward_on_ticket_scanned",
            )

    with tenant_context(tenant):
        produit = creer_un_produit(categorie_article=categorie_article)
        tarif = Price.objects.create(product=produit, name="Tarif", prix=5)
        formulaire = FormulaireCommeDansLAdmin(
            data={
                "name": "Tarif",
                "product": str(produit.pk),
                "prix": "0.50",
                "order": "1",
                "subscription_type": Price.NA,
                "publish": "on",
            },
            instance=tarif,
        )
        formulaire.is_valid()

        assert (
            message_du_minimum() in str(formulaire.errors.get("prix", ""))
        ) is refuse
