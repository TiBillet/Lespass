/**
 * VÉRIFICATION LOCALE DE LA SIGNATURE D'UN BILLET (mode hors ligne)
 * / Local check of a ticket signature (offline mode)
 *
 * LOCALISATION : scan-app/scan-app/www/js/rsa.js
 *
 * Le serveur signe chaque QR avec la clé privée de l'événement
 * (fedow_connect/utils.py, sign_message) :
 * - algorithme RSA-PSS, empreinte SHA-256, MGF1 avec SHA-256 ;
 * - sel de longueur maximale (salt_length=MAX_LENGTH) ;
 * - signature encodée en base64 « urlsafe ».
 * Ici, on vérifie avec la clé publique de l'événement (format PEM, SPKI),
 * enregistrée par db.js quand la liste des événements est chargée.
 * / The server signs with RSA-PSS, SHA-256, max salt length, urlsafe base64.
 *
 * DÉPENDANCES : decisions.js (urlsafeVersBase64Standard), chargé avant ce fichier.
 * Utilisé par : scanner.js (verifierLeBilletHorsLigne).
 */

/**
 * Transforme du base64 standard en octets.
 * / Turns standard base64 into bytes.
 *
 * @param {string} texteEnBase64
 * @returns {Uint8Array}
 */
function base64StandardVersOctets(texteEnBase64) {
  const texteBinaire = atob(texteEnBase64);
  const octets = new Uint8Array(texteBinaire.length);
  for (let position = 0; position < texteBinaire.length; position++) {
    octets[position] = texteBinaire.charCodeAt(position);
  }
  return octets;
}

/**
 * Importe une clé publique PEM pour vérifier en RSA-PSS / SHA-256.
 * / Imports a PEM public key for RSA-PSS / SHA-256 verification.
 *
 * @param {string} clePubliquePem - "-----BEGIN PUBLIC KEY-----\n…\n-----END PUBLIC KEY-----"
 * @returns {Promise<CryptoKey>}
 */
function importerLaClePubliquePem(clePubliquePem) {
  // On garde seulement le base64 entre les lignes BEGIN et END.
  // / Keep only the base64 between the BEGIN and END lines.
  const base64DeLaCle = clePubliquePem
    .replace(/-----BEGIN PUBLIC KEY-----/, "")
    .replace(/-----END PUBLIC KEY-----/, "")
    .replace(/\s/g, "");
  const octetsDeLaCle = base64StandardVersOctets(base64DeLaCle);

  return crypto.subtle.importKey(
    "spki",
    octetsDeLaCle,
    { name: "RSA-PSS", hash: "SHA-256" },
    false,
    ["verify"]
  );
}

/**
 * Calcule la longueur du sel utilisée par le serveur (salt_length=MAX_LENGTH).
 * / Computes the salt length used by the server (salt_length=MAX_LENGTH).
 *
 * Longueur maximale = taille de la clé en octets - taille de l'empreinte SHA-256
 * (32 octets) - 2. Pour une clé de 2048 bits : 256 - 32 - 2 = 222.
 * WebCrypto ne devine pas le sel : une autre valeur ferait échouer tous les billets.
 * / Max salt = key bytes - 32 - 2 (222 for 2048 bits). WebCrypto needs the exact value.
 *
 * @param {number} tailleDeLaCleEnBits - ex. 2048
 * @returns {number}
 */
function longueurDuSelPss(tailleDeLaCleEnBits) {
  const tailleDeLaCleEnOctets = Math.ceil((tailleDeLaCleEnBits - 1) / 8);
  const tailleDeLEmpreinteSha256 = 32;
  return tailleDeLaCleEnOctets - tailleDeLEmpreinteSha256 - 2;
}

/**
 * Vérifie la signature d'un billet avec la clé publique de l'événement.
 * / Checks a ticket signature with the event's public key.
 *
 * Ne lève jamais d'erreur : une clé ou une signature illisible donne false.
 * / Never throws: unreadable key or signature gives false.
 *
 * @param {string} partieJsonEnBase64 - partie avant ":" du QR (le message signé)
 * @param {string} signatureEnBase64Urlsafe - partie après ":" du QR
 * @param {string} clePubliquePem - clé publique de l'événement choisi
 * @returns {Promise<boolean>}
 */
async function verifierLaSignatureDuBillet(partieJsonEnBase64, signatureEnBase64Urlsafe, clePubliquePem) {
  if (!clePubliquePem || !partieJsonEnBase64 || !signatureEnBase64Urlsafe) {
    return false;
  }
  try {
    const clePublique = await importerLaClePubliquePem(clePubliquePem);
    const longueurDuSel = longueurDuSelPss(clePublique.algorithm.modulusLength);

    // Le message signé est le texte base64 de la partie JSON, en octets.
    // / The signed message is the base64 text of the JSON part, as bytes.
    const octetsDuMessage = new TextEncoder().encode(partieJsonEnBase64);
    const octetsDeLaSignature = base64StandardVersOctets(
      urlsafeVersBase64Standard(signatureEnBase64Urlsafe)
    );

    return await crypto.subtle.verify(
      { name: "RSA-PSS", saltLength: longueurDuSel },
      clePublique,
      octetsDeLaSignature,
      octetsDuMessage
    );
  } catch (erreurDeVerification) {
    console.error("Vérification de signature impossible :", erreurDeVerification);
    return false;
  }
}

// Export pour les bancs de test Node.
// / Export for Node test benches.
if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    base64StandardVersOctets,
    importerLaClePubliquePem,
    longueurDuSelPss,
    verifierLaSignatureDuBillet,
  };
}
