package coop.tibillet.imprimantereseau

import android.util.Base64
import java.io.IOException
import java.net.InetSocketAddress
import java.net.Socket
import org.apache.cordova.CallbackContext
import org.apache.cordova.CordovaPlugin
import org.json.JSONArray

/**
 * Envoie des octets à une imprimante du réseau local, par une connexion TCP directe.
 * / Sends bytes to a local network printer over a direct TCP connection.
 *
 * Une page web n'a pas le droit d'ouvrir ce genre de connexion : il faut un plugin.
 * Le serveur TiBillet prépare les octets (laboutik/printing/), ce plugin ne les lit pas.
 * Appelé par laboutik/static/js/impressionReseauLocal.js.
 * / A web page cannot open such a connection. The server builds the bytes.
 */
class ImprimanteReseauPlugin : CordovaPlugin() {

    companion object {
        private const val DELAI_DE_CONNEXION_EN_MS = 4000
        private const val DELAI_DE_REPONSE_EN_MS = 10000
    }

    override fun execute(action: String, args: JSONArray, callbackContext: CallbackContext): Boolean {
        if (action != "envoyerDesOctets") {
            return false
        }
        val adresseIp = args.getString(0)
        val port = args.getInt(1)
        val octets = Base64.decode(args.getString(2), Base64.DEFAULT)
        val attendUneReponseHttp = args.getBoolean(3)

        // Android interdit le réseau sur le fil de l'écran. / No network on the UI thread.
        cordova.threadPool.execute {
            envoyer(adresseIp, port, octets, attendUneReponseHttp, callbackContext)
        }
        return true
    }

    private fun envoyer(
        adresseIp: String,
        port: Int,
        octets: ByteArray,
        attendUneReponseHttp: Boolean,
        callbackContext: CallbackContext
    ) {
        Socket().use { connexion ->
            // Le mot CONNEXION dit au JavaScript que rien n'est parti : il peut recommencer.
            // / CONNEXION tells the JavaScript nothing was sent: it may retry.
            try {
                connexion.connect(InetSocketAddress(adresseIp, port), DELAI_DE_CONNEXION_EN_MS)
            } catch (erreur: IOException) {
                callbackContext.error("CONNEXION : ${erreur.message}")
                return
            }

            try {
                connexion.soTimeout = DELAI_DE_REPONSE_EN_MS
                connexion.getOutputStream().write(octets)
                connexion.getOutputStream().flush()

                if (attendUneReponseHttp) {
                    // Première ligne attendue : « HTTP/1.1 200 OK ».
                    // / Expected first line: "HTTP/1.1 200 OK".
                    val premiereLigne = connexion.getInputStream().bufferedReader().readLine() ?: ""
                    if (premiereLigne.split(" ").getOrNull(1) != "200") {
                        callbackContext.error("REPONSE : $premiereLigne")
                        return
                    }
                }
                callbackContext.success()
            } catch (erreur: IOException) {
                callbackContext.error("ENVOI : ${erreur.message}")
            }
        }
    }
}
