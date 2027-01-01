var exec = require('cordova/exec');

module.exports = {
  /**
   * Envoie des octets à une imprimante du réseau local.
   * / Sends bytes to a local network printer.
   *
   * @param {string} adresseIp
   * @param {number} port
   * @param {string} octetsEnBase64
   * @param {boolean} attendUneReponseHttp - true si l'imprimante répond « HTTP 200 »
   * @returns {Promise} rejetée avec « CONNEXION : ... » si rien n'est parti,
   *   « ENVOI : ... » ou « REPONSE : ... » si des octets sont peut-être déjà partis
   */
  envoyerDesOctets(adresseIp, port, octetsEnBase64, attendUneReponseHttp) {
    return new Promise((resolve, reject) => {
      exec(resolve, reject, 'ImprimanteReseauPlugin', 'envoyerDesOctets',
        [adresseIp, port, octetsEnBase64, attendUneReponseHttp]);
    });
  }
};
