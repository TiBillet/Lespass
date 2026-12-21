SYSUSER    := sysop
REPO_DIR   := /home/$(SYSUSER)/tibeer
TARGET_DIR := $(REPO_DIR)/controlvanne/Pi
VENV       := $(TARGET_DIR)/.venv
CONFIG     := $(TARGET_DIR)/config

# Le fichier .env (ecrit par make claim) donne deux valeurs par defaut :
# CLAIM_SERVER_URL (adresse racine du serveur, pour re-appairer) et RFID_TYPE.
# On lit ces deux lignes avec grep : le .env n'est jamais inclus en entier,
# sinon toutes ses valeurs (dont la cle d'API) deviendraient des variables make.
# La branche git suivie est celle du clone, fixee par install_pi.sh.
# / The .env file (written by make claim) gives two defaults: CLAIM_SERVER_URL
# and RFID_TYPE. Both lines are read with grep: .env is never fully included.
# The tracked git branch is the clone's one, set by install_pi.sh.
FICHIER_ENV    := $(TARGET_DIR)/.env
DEFAULT_SERVER := $(shell grep -m1 '^CLAIM_SERVER_URL=' $(FICHIER_ENV) 2>/dev/null | cut -d= -f2-)
DEFAULT_RFID   := $(or $(shell grep -m1 '^RFID_TYPE=' $(FICHIER_ENV) 2>/dev/null | cut -d= -f2-),RC522)

.PHONY: all claim install deploy start claim-borne deploy-borne start-borne logs-borne update logs status test-rfid test-hardware clean help

# Installation complète
# Usage : make all PIN=123456 SERVER=https://... [RFID=RC522]
all: claim install deploy start
	@echo "Installation terminee — redemarrez le Pi : sudo reboot"

# Appairage : recupere les credentials et ecrit le .env
# Usage : make claim PIN=123456 SERVER=https://votre-domaine.tld [RFID=RC522] [INSECURE=1]
# (SERVER optionnel si un .env existe deja : CLAIM_SERVER_URL est repris)
# Un .env existant est garde : seules les cles d'appairage changent (copie datee avant).
# INSECURE=1 : accepte un certificat TLS auto-signe. Dev seulement.
# / Pairing: fetches credentials and writes .env. An existing .env is kept,
# only the pairing keys change. INSECURE=1: accept a self-signed cert (dev only).
claim:
	@[ -n "$(PIN)" ] || { echo "Usage: make claim PIN=123456 SERVER=https://... [RFID=RC522] [INSECURE=1]"; exit 1; }
	@[ -n "$(or $(SERVER),$(DEFAULT_SERVER))" ] || { echo "SERVER manquant (aucun .env existant) : make claim PIN=$(PIN) SERVER=https://votre-domaine.tld"; exit 1; }
	bash $(CONFIG)/claim.sh \
	    "$(PIN)" \
	    "$(or $(SERVER),$(DEFAULT_SERVER))" \
	    "$(or $(RFID),$(DEFAULT_RFID))" \
	    "$(INSECURE)"

# Dependances systeme + virtualenv Python
install:
	sudo apt-get update
	sudo apt-get install -y --no-install-recommends \
	    git nano locales fontconfig curl ca-certificates \
	    python3 python3-venv python3-pip python3-dev \
	    pkg-config libsystemd-dev \
	    pigpio python3-pigpio \
	    xserver-xorg xinit openbox unclutter x11-apps \
	    chromium-browser chromium-chromedriver \
	    fonts-dejavu-core xfonts-base \
	    upower xserver-xorg-input-libinput \
	    python3-tk
	sudo sed -i 's/^# *fr_FR.UTF-8 UTF-8/fr_FR.UTF-8 UTF-8/' /etc/locale.gen
	sudo locale-gen || true
	sudo raspi-config nonint do_spi 0 || true
	sudo usermod -aG sudo,video,input,render,gpio,spi,dialout,tty $(SYSUSER)
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install --upgrade pip
	$(VENV)/bin/pip install -r $(TARGET_DIR)/requirements.txt
	@if [ "$(or $(RFID),$(DEFAULT_RFID))" = "ACR122U" ]; then \
	    sudo apt-get install -y --no-install-recommends pcscd libpcsclite-dev swig; \
	    $(VENV)/bin/pip install pyscard; \
	fi

# Deploiement des fichiers de configuration vers leurs destinations systeme
deploy:
	sudo cp $(CONFIG)/kiosk.service  /etc/systemd/system/kiosk.service
	sudo cp $(CONFIG)/tibeer.service /etc/systemd/system/tibeer.service
	cp  $(CONFIG)/xinitrc.bash /home/$(SYSUSER)/.xinitrc
	chmod +x /home/$(SYSUSER)/.xinitrc
	chown $(SYSUSER):$(SYSUSER) /home/$(SYSUSER)/.xinitrc
	sudo mkdir -p /etc/X11/xorg.conf.d
	sudo cp $(CONFIG)/dpms.conf /etc/X11/xorg.conf.d/10-dpms.conf
	sudo cp $(CONFIG)/xwrapper.conf /etc/X11/Xwrapper.config
	sudo mkdir -p /etc/systemd/system/pigpiod.service.d
	sudo cp $(CONFIG)/pigpiod-override.conf /etc/systemd/system/pigpiod.service.d/override.conf
	sudo mkdir -p /etc/chromium/policies/managed
	sudo cp $(CONFIG)/chromium-kiosk-policy.json /etc/chromium/policies/managed/tibeer-kiosk.json
	# Wi-Fi sans economie d'energie (voir config/wifi-powersave-off.conf).
	# iw coupe tout de suite ; le fichier vaut pour les connexions suivantes.
	# Un Pi sans Wi-Fi (cable seul) n'a pas de wlan0 : iw echoue, ce n'est pas une erreur.
	sudo mkdir -p /etc/NetworkManager/conf.d
	sudo cp $(CONFIG)/wifi-powersave-off.conf /etc/NetworkManager/conf.d/tibeer-wifi-powersave-off.conf
	-sudo iw dev wlan0 set power_save off
	sudo systemctl daemon-reload
	$(eval CFG := $(shell [ -d /boot/firmware ] && echo /boot/firmware/config.txt || echo /boot/config.txt))
	sudo sed -i '/^dtoverlay=vc4/d;/^hdmi_force_hotplug=/d' $(CFG)
	echo "dtoverlay=vc4-fkms-v3d" | sudo tee -a $(CFG) > /dev/null
	echo "hdmi_force_hotplug=1"   | sudo tee -a $(CFG) > /dev/null

# Activation et demarrage des services
start:
	sudo systemctl enable pigpiod
	sudo systemctl start  pigpiod
	@if [ "$(or $(RFID),$(DEFAULT_RFID))" = "ACR122U" ]; then \
	    sudo systemctl enable pcscd; sudo systemctl start pcscd; \
	fi
	sudo systemctl daemon-reload
	sudo systemctl enable kiosk tibeer
	sudo systemctl disable --now getty@tty1.service || true

# ── Borne de reprise de solde (voir reprise_solde/README.md) ──────────────────
# Une borne n'est PAS une tireuse : ni tibeer ni kiosk, un seul service
# borne-reprise (config/borne-reprise.service). Ordre : claim-borne d'abord (le
# PIN ne vit qu'une heure ; l'appairage n'utilise que le python3 du systeme), puis
# install, deploy-borne, start-borne.
# / A takeover kiosk is NOT a tap: one borne-reprise service instead of tibeer/kiosk.

# Appairage de la borne : PIN d'un Terminal LaBoutik, sur le domaine PUBLIC.
# Usage : make claim-borne PIN=123456 [SERVER=https://tibillet.coop] [INSECURE=1]
# / Kiosk pairing: PIN of a LaBoutik Terminal, on the PUBLIC domain.
claim-borne:
	@[ -n "$(PIN)" ] || { echo "Usage: make claim-borne PIN=123456 [SERVER=https://tibillet.coop] [INSECURE=1]"; exit 1; }
	cd $(TARGET_DIR) && python3 -m reprise_solde.appairage \
	    "$(PIN)" "$(or $(SERVER),https://tibillet.coop)" $(if $(INSECURE),--insecure,)

# Ecran de la borne : memes reglages X que la tireuse (Xorg sans root, ecran jamais
# en veille, HDMI force), polices de la DA, et le service de la borne.
# / Kiosk screen: same X settings as the tap, brand fonts, and the kiosk service.
deploy-borne:
	sudo cp $(CONFIG)/borne-reprise.service /etc/systemd/system/borne-reprise.service
	sudo mkdir -p /etc/X11/xorg.conf.d
	sudo cp $(CONFIG)/dpms.conf /etc/X11/xorg.conf.d/10-dpms.conf
	sudo cp $(CONFIG)/xwrapper.conf /etc/X11/Xwrapper.config
	sudo mkdir -p /etc/NetworkManager/conf.d
	sudo cp $(CONFIG)/wifi-powersave-off.conf /etc/NetworkManager/conf.d/tibeer-wifi-powersave-off.conf
	-sudo iw dev wlan0 set power_save off
	mkdir -p /home/$(SYSUSER)/.local/share/fonts
	cp $(TARGET_DIR)/reprise_solde/polices/*.ttf /home/$(SYSUSER)/.local/share/fonts/
	fc-cache -f
	sudo systemctl daemon-reload
	$(eval CFG := $(shell [ -d /boot/firmware ] && echo /boot/firmware/config.txt || echo /boot/config.txt))
	sudo sed -i '/^dtoverlay=vc4/d;/^hdmi_force_hotplug=/d' $(CFG)
	echo "dtoverlay=vc4-fkms-v3d" | sudo tee -a $(CFG) > /dev/null
	echo "hdmi_force_hotplug=1"   | sudo tee -a $(CFG) > /dev/null

# Active la borne au demarrage (et coupe la console texte de tty1, prise par l'ecran).
# / Enables the kiosk at boot (and the tty1 text console, used by the screen).
start-borne:
	sudo systemctl daemon-reload
	sudo systemctl enable borne-reprise
	sudo systemctl disable --now getty@tty1.service || true

# Les lignes de la borne sont dans la session de sysop (PAMName=login), sous
# l'etiquette xinit : journalctl -u borne-reprise ne les montre PAS.
# / Kiosk lines live in sysop's session, tagged xinit (not under -u borne-reprise).
logs-borne:
	journalctl -f -o cat SYSLOG_IDENTIFIER=xinit

# Mise a jour depuis git + redemarrage
update:
	git -C $(REPO_DIR) pull
	$(VENV)/bin/pip install -r $(TARGET_DIR)/requirements.txt
	sudo systemctl restart tibeer

# Diagnostic
logs:
	journalctl -u tibeer -f

status:
	systemctl status tibeer kiosk --no-pager

test-rfid:
	$(eval RFID := $(shell grep '^RFID_TYPE=' $(TARGET_DIR)/.env 2>/dev/null | cut -d= -f2 | tr '[:upper:]' '[:lower:]'))
	$(VENV)/bin/python $(TARGET_DIR)/tests/test_rfid_$(or $(RFID),rc522).py

test-hardware:
	$(VENV)/bin/python $(TARGET_DIR)/tests/check_hardware.py

# Nettoyage complet
clean:
	sudo systemctl disable --now tibeer kiosk || true
	sudo rm -f /etc/systemd/system/tibeer.service /etc/systemd/system/kiosk.service
	sudo systemctl daemon-reload
	rm -rf $(VENV)

help:
	@echo ""
	@echo "TiBeer Pi — commandes disponibles"
	@echo "----------------------------------"
	@echo "  Installation"
	@echo "    make all     PIN=123456 SERVER=https://... [RFID=RC522]"
	@echo "                 Installation complete (claim + install + deploy + start)"
	@echo "    make claim   PIN=123456 [SERVER=...] [RFID=RC522] [INSECURE=1]"
	@echo "                 Appairage : recupere les credentials et ecrit le .env"
	@echo "                 (.env existant garde, copie datee avant ; SERVER repris du .env)"
	@echo "                 INSECURE=1 : certificat TLS auto-signe accepte (dev seulement)"
	@echo "    make install [RFID=RC522]"
	@echo "                 Dependances systeme + virtualenv Python"
	@echo "    make deploy  Deploie les services et fichiers de config systeme"
	@echo "    make start   Active et demarre tibeer + kiosk"
	@echo ""
	@echo "  Borne de reprise de solde (reprise_solde/README.md)"
	@echo "    make claim-borne PIN=123456 [SERVER=https://tibillet.coop]  (en premier)"
	@echo "    make install       Dependances systeme + virtualenv (comme la tireuse)"
	@echo "    make deploy-borne  Service borne-reprise, reglages de l'ecran, polices"
	@echo "    make start-borne   Active la borne au demarrage"
	@echo "    make logs-borne    Journaux de la borne en direct"
	@echo ""
	@echo "  Maintenance"
	@echo "    make update  git pull + pip install + redemarrage tibeer"
	@echo "                 (ne redeploie PAS les fichiers systeme : make deploy + reboot)"
	@echo "    make clean   Desactive les services et supprime le virtualenv"
	@echo ""
	@echo "  Diagnostic"
	@echo "    make logs          Logs en direct (journalctl -u tibeer -f)"
	@echo "    make status        Etat des services tibeer et kiosk"
	@echo "    make test-rfid     Lance le test du lecteur defini dans .env (RC522/VMA405/ACR122U)"
	@echo "    make test-hardware Diagnostic global du materiel"
	@echo ""
	@echo "  Lecteurs RFID supportes : RC522 (defaut), VMA405, ACR122U"
	@echo ""
