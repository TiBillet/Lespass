# Tireuses — FAQ / aide-mémoire

Une question → l'endroit où agir. Pour le détail, suivre les liens.
Chemins sur le Pi : dépôt dans `/home/sysop/tibeer/`, code dans `/home/sysop/tibeer/controlvanne/Pi/`.

## Installation

**L'affichage du kiosk est trop grand / trop petit (écran 10 pouces) — où régler ?**
→ `controlvanne/Pi/config/xinitrc.bash`, option Chromium `--force-device-scale-factor` (`1.0` pour un écran 10 pouces ; `2.0` = tout deux fois plus gros) à adapter en fonction de la taille de l'ecran.
Déployé vers `/home/sysop/.xinitrc` par `make deploy` — ne pas éditer `.xinitrc` à la main, il serait écrasé.
Vérifier la valeur en service : `ps aux | grep -o 'force-device-scale-factor=[0-9.]*'`.
Détail : issue [#448](https://github.com/TiBillet/Lespass/issues/448).

**La vanne s'ouvre au démarrage, ou reste fermée quand on badge — où régler ?**
→ `VALVE_ACTIVE_HIGH` dans `/home/sysop/tibeer/controlvanne/Pi/.env`. C'est une **description du câblage**, à **mesurer** sur chaque Pi (service arrêté, vanne sans pression) :
`sudo systemctl stop tibeer` puis `pigs w 18 1` / `pigs w 18 0` → la vanne s'ouvre à `1` = `True`, à `0` = `False`. Laisser fermée, écrire la valeur, `sudo systemctl start tibeer`.
Un ré-appairage (`make claim`) garde cette valeur. Seul un **premier** appairage pose le défaut (`True`) : la mesurer après l'installation.
Détail : [README.md](README.md) § Variables d'environnement.

**Où est la configuration du Pi ?**
→ `/home/sysop/tibeer/controlvanne/Pi/.env` (écrit par `make claim`, non versionné, jamais touché par `make update` ni par le `git pull`). Après modification : `sudo systemctl restart tibeer kiosk`.

**La tireuse ne marche pas après le démarrage : réseau du Pi ou serveur ?**
→ Lire la page d'état affichée 10 s au démarrage (ou `cat /tmp/tibeer_demarrage.txt` en SSH). IP publique introuvable = réseau du Pi. IP publique trouvée mais serveur injoignable = côté serveur. Détail : [README.md](README.md) § Page d'état au démarrage.

**J'ai mis à jour le code, mais le changement de `config/` (service, `xinitrc`, Chromium) n'est pas pris en compte ?**
→ Ces fichiers sont **copiés** ailleurs par `make deploy` : le `git pull` ne les met pas à jour. Lancer `make deploy` puis `sudo reboot`. Détail : [README.md](README.md) § Mise à jour du code.
Modèle : `config/env_example`. Détail : [README.md](README.md) § Variables d'environnement.
