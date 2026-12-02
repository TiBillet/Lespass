/**
 * Ne propose que les tarifs de la ressource choisie (ajout d'une réservation par l'admin)
 * / Only offer the rates of the chosen resource (admin booking add form)
 *
 * LOCALISATION : Administration/static/admin/js/booking_price_by_resource.js
 *
 * Chargé par BookingAddForm (class Media) sur /admin/booking/booking/add/.
 *
 * Données (posées par le serveur) :
 * - <select id="id_resource"> porte data-product-of-resource : { "id ressource": "id produit" }
 * - <select id="id_price"> porte data-product-of-price : { "id tarif": "id produit" }
 */
(function () {
    "use strict";

    function lireLeJson(element, nomAttribut) {
        try {
            return JSON.parse(element.getAttribute(nomAttribut) || "{}");
        } catch (erreur) {
            return {};
        }
    }

    function init() {
        var selectRessource = document.getElementById("id_resource");
        var selectTarif = document.getElementById("id_price");
        if (!selectRessource || !selectTarif) {
            return;
        }
        var produitParRessource = lireLeJson(selectRessource, "data-product-of-resource");
        var produitParTarif = lireLeJson(selectTarif, "data-product-of-price");

        function filtrerLesTarifs() {
            var produitChoisi = produitParRessource[selectRessource.value];
            for (var i = 0; i < selectTarif.options.length; i++) {
                var option = selectTarif.options[i];
                if (option.value === "") {
                    continue; // « Choisir un tarif » reste toujours là
                }
                var tarifAutorise = produitParTarif[option.value] === produitChoisi;
                option.hidden = !tarifAutorise;
                option.disabled = !tarifAutorise;
            }
            // Si le tarif choisi n'est plus autorisé, on revient à « Choisir un tarif ».
            // / If the chosen rate is no longer allowed, go back to the empty choice.
            var optionChoisie = selectTarif.options[selectTarif.selectedIndex];
            if (optionChoisie && optionChoisie.disabled) {
                selectTarif.value = "";
            }
        }

        selectRessource.addEventListener("change", filtrerLesTarifs);
        filtrerLesTarifs();
    }

    document.addEventListener("DOMContentLoaded", init);
})();
