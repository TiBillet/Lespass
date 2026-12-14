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

    // Lit le JSON posé par le serveur. Pas de try/catch : un JSON invalide est un bug
    // du serveur, l'erreur doit rester visible dans la console.
    // / Reads the JSON set by the server. No try/catch: invalid JSON is a server bug.
    function lireLeJson(element, nomAttribut) {
        return JSON.parse(element.getAttribute(nomAttribut) || "{}");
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
                    // « Choisir un tarif » reste toujours affiché.
                    // / The empty "Choose a rate" option always stays visible.
                    continue;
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
