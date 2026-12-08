# Tireuse : adresses IP du Raspberry Pi dans l'admin / Tap: Raspberry Pi IP addresses in the admin

**Date :** 2026-12-08
**Migration :** Oui — `controlvanne/migrations/0004_adresses_du_pi.py` (3 champs vides, sans copie de données). `migrate_schemas` sur tous les lieux.

## Resume / Summary
**Quoi / What :** la fiche de la tireuse affiche, en lecture seule, l'adresse IP locale du Pi, son adresse IP publique et l'heure de son dernier démarrage (`TireuseBec.ip_locale`, `ip_publique`, `dernier_ping`). Le Pi envoie son adresse locale dans le `ping` du démarrage. Le serveur relève l'adresse publique sur la même requête, avec `AuthBillet.utils.get_client_ip`.
/ The tap admin shows the Pi's local IP, public IP and last startup time (read only). The Pi sends its local IP in the startup ping; the server reads the public IP with `get_client_ip`.

**Pourquoi / Why :** l'adresse locale sert à se connecter au Pi en SSH sur le réseau du lieu. L'adresse publique est l'adresse client du journal d'accès de Traefik : elle permet d'y retrouver les requêtes de ce Pi (enquête sur la lenteur de l'écran).
/ Local IP for SSH on the venue network; public IP to find this Pi's requests in Traefik's access log.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `controlvanne/models.py` | Champs `ip_locale`, `ip_publique`, `dernier_ping` |
| `controlvanne/migrations/0004_adresses_du_pi.py` | Nouveau |
| `controlvanne/serializers.py` | `PingSerializer.ip_locale` (facultatif : un Pi pas à jour ne l'envoie pas) |
| `controlvanne/viewsets.py` | `ping` : enregistre les adresses par `update()` (pas de `save()`, qui pousserait l'état aux écrans) |
| `controlvanne/admin.py` | Les 3 champs en lecture seule, en fin de fiche |
| `controlvanne/Pi/network/backend_client.py` | `_adresse_ip_locale()` (socket UDP « connecté », aucun paquet envoyé), ajoutée au `ping` |
| `tests/pytest/test_controlvanne_api.py` | `test_07b` (adresses enregistrées), `test_07c` (ancien Pi sans adresse locale) |

### Traductions / Translations
Nouvelles chaînes : libellés et aides des 3 champs. `makemessages` reste à lancer par le mainteneur.

---

## Comment tester (a la main) / Manual test
1. Déployer le serveur (migration comprise), puis redémarrer le service du Pi : `sudo systemctl restart tibeer` (il récupère le code au démarrage).
2. Admin → Tireuses → ouvrir la tireuse.
3. Attendu : « Adresse IP locale du Pi » = l'adresse du Pi sur le réseau du lieu (comparer avec `hostname -I` sur le Pi), « Adresse IP publique du Pi » = l'adresse de sortie de la box, « Dernier démarrage du Pi » = l'heure du redémarrage.
- En dev, l'adresse publique est celle d'un conteneur Docker (pas de nginx devant), et l'adresse locale vaut 127.0.0.1 si le serveur est en `.localhost`.
