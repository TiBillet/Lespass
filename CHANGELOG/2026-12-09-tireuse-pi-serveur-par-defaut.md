# Installation du Pi : serveur TiBillet par défaut / Pi install: default TiBillet server

**Date :** 2026-12-09
**Migration :** Non

## Resume / Summary
**Quoi / What :** dans `install_pi.sh`, la question « URL publique TiBillet » propose `https://tibillet.coop/` par défaut. Une réponse vide prend cette adresse. L'exemple affiché cite aussi `https://tibillet.coop/`.
/ In `install_pi.sh`, the "TiBillet public URL" prompt defaults to `https://tibillet.coop/`. An empty answer uses it. The example also shows `https://tibillet.coop/`.

**Pourquoi / Why :** la plupart des tireuses se connectent au serveur de la coopérative. Il fallait taper l'adresse à chaque installation.
/ Most taps connect to the cooperative's server. The address had to be typed at every install.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `controlvanne/Pi/install_pi.sh` | `DEFAULT_SERVER="https://tibillet.coop/"` ; réponse vide = valeur par défaut |

---

## Comment tester (a la main) / Manual test
### Test 1 — réponse vide
1. Lancer `install_pi.sh` sur un Pi.
2. À la question « URL publique TiBillet », appuyer sur Entrée sans rien taper.
3. Vérifier dans le `.env` : `CLAIM_SERVER_URL=https://tibillet.coop` (sans `/` final).

### Test 2 — autre serveur
1. Répondre `https://tibillet.mondomaine.tld/`.
2. Vérifier dans le `.env` : `CLAIM_SERVER_URL=https://tibillet.mondomaine.tld`.
