# Table des matieres des lancements de tests. La logique vit dans scripts/lancer_tests.sh.
# / Table of contents for test runs. The logic lives in scripts/lancer_tests.sh.

# Familles E2E : lues dans pytest.ini (marqueurs dont la description commence par
# « famille E2E »), ecrites avec des tirets (caisse_composants -> caisse-composants).
# Un nom de famille tape apres la cible (make e2e-visible adhesion) est une « cible »
# pour make : on la declare sans action, et on transmet les familles demandees au script.
# / E2E families are read from pytest.ini and typed after the target; make sees them as
# goals, so they are declared as no-op targets and passed to the script.
FAMILLES_E2E := $(shell sed -n 's/^ *\([a-z_]*\): famille E2E.*/\1/p' pytest.ini | tr '_' '-')
FAMILLES_DEMANDEES := $(filter $(FAMILLES_E2E),$(MAKECMDGOALS))
# Familles pytest (make test impression) : meme principe, description « famille pytest — … ».
# / pytest families (make test impression): same principle.
FAMILLES_PYTEST := $(shell sed -n 's/^ *\([a-z_]*\): famille pytest.*/\1/p' pytest.ini | tr '_' '-')
FAMILLES_PYTEST_DEMANDEES := $(filter $(FAMILLES_PYTEST),$(MAKECMDGOALS))
CIBLES := help test e2e e2e-visible coverage release check-release env update update_nuit check secours secours-stop restore turbo-on turbo-off \
	bench bench-preparer bench-recharger bench-rendre bench-arreter

# Un mot inconnu arrete tout AVANT de lancer quoi que ce soit : sinon une faute de frappe
# (make e2e-visible adhesio) lancerait d'abord toute la suite.
# / An unknown word stops everything BEFORE running: a typo would otherwise run the whole suite.
MOTS_INCONNUS := $(filter-out $(CIBLES) $(FAMILLES_E2E) $(FAMILLES_PYTEST),$(MAKECMDGOALS))
ifneq ($(MOTS_INCONNUS),)
$(error Inconnu : $(MOTS_INCONNUS). Les familles sont listees par « make help »)
endif
ifneq ($(FAMILLES_DEMANDEES),)
ifeq ($(filter e2e e2e-visible,$(MAKECMDGOALS)),)
$(error Une famille va avec make e2e ou make e2e-visible : make e2e-visible $(FAMILLES_DEMANDEES))
endif
endif
ifneq ($(FAMILLES_PYTEST_DEMANDEES),)
ifeq ($(filter test,$(MAKECMDGOALS)),)
$(error Cette famille va avec make test : make test $(FAMILLES_PYTEST_DEMANDEES))
endif
endif

.PHONY: $(CIBLES) $(FAMILLES_E2E) $(FAMILLES_PYTEST)

LANCER := bash scripts/lancer_tests.sh

help:
	@echo "Lespass — lancer les tests"
	@echo ""
	@echo "  make test          pytest, tests Stripe reel compris (cle sk_test, reseau)"
	@echo "  make e2e           E2E navigateur, parcours Stripe compris (stripe listen dans byobu)"
	@echo "  make e2e-visible   E2E dans un Chromium visible sur l'ecran, ralenti, avec journal"
	@echo "  make coverage      pytest + couverture du code (total + htmlcov/)"
	@echo "  make release       MAINTENEUR : construit l'image d'origin/main et la pousse + release GitHub + annonce Discord (REFAIRE_LA_BASE=1 : tout reconstruire ; DEPUIS=<sha> : la 1re fois)"
	@echo "  make check-release MAINTENEUR : affiche les notes GitHub et le message Discord de la prochaine release, sans rien publier"
	@echo "  make env           PROD : cree le .env (secrets generes, A_REMPLIR), les dossiers, et controle le serveur"
	@echo "  make update        PROD : mise a jour sans coupure, a toute heure (release poussee avant s'il y a une migration ; COMPLET=1 : voie avec image ; SANS_GROSSE_MAJ=1 : sans recreer le conteneur)"
	@echo "  make update_nuit   PROD : programme make update a 02:05 avec at, cible figee maintenant, image verifiee, mail de fin (MIGRER, EXECUTEUR, COMPLET transmis)"
	@echo "  make check         PROD : la derniere sauvegarde borg est-elle restaurable ? (fraicheur, contenu, dump lu en entier)"
	@echo "  make secours       AUTRE SERVEUR : remonte une sauvegarde dans une copie jetable sans Internet et prouve qu'elle repond (ARCHIVE=<nom>)"
	@echo "  make secours-stop  arrete la copie de secours et efface ./backup/secours/"
	@echo "  make restore       PROD ou serveur neuf : remplace la base et www par une sauvegarde, l'ancien etat est garde (ARCHIVE=<nom>)"
	@echo "  make turbo-off     BANC : coupe le turbo du processeur (sudo), avant un banc de charge"
	@echo "  make turbo-on      BANC : remet le turbo du processeur (sudo), apres le banc"
	@echo "  make bench-preparer  BANC : pile neuve + fixtures + argent + instantane (ECHELLE=petite|moyenne|complete)"
	@echo "  make bench           BANC : recharge l'instantane, mesure, JSON + compte rendu HTML (ARGS=\"--duree 300\")"
	@echo "  make bench-recharger BANC : recharge le dernier instantane depuis zero (dump SQL)"
	@echo "  make bench-rendre    BANC : refait les comptes rendus HTML a partir des JSON"
	@echo "  make bench-arreter   BANC : arrete la pile du banc (garde ses volumes)"
	@echo ""
	@echo "  Familles E2E (avec make e2e ou make e2e-visible, cumulables) :"
	@sed -n 's/^ *\([a-z_]*\): famille E2E — \(.*\)/\1|\2/p' pytest.ini \
		| while IFS='|' read -r nom description; do \
			printf "    %-22s %s\n" "$$(echo "$$nom" | tr '_' '-')" "$$description"; \
		done
	@echo ""
	@echo "  Familles pytest (avec make test), journal affiche en direct :"
	@sed -n 's/^ *\([a-z_]*\): famille pytest — \(.*\)/\1|\2/p' pytest.ini \
		| while IFS='|' read -r nom description; do \
			printf "    %-22s %s\n" "$$(echo "$$nom" | tr '_' '-')" "$$description"; \
		done
	@echo ""
	@echo "  Famille : make e2e-visible adhesion"
	@echo "            make e2e-visible adhesion qrcode       (les deux familles)"
	@echo "  Cibler :  make test ARGS=\"tests/pytest/test_stripe_refund.py -k panier\""
	@echo "  Detail :  make coverage FICHIERS=\"BaseBillet/services_panier.py,BaseBillet/services_commande.py\""
	@echo "  Suivre :  make e2e-visible LENTEUR=1500 ARGS=\"tests/e2e/test_panier_flow.py\""
	@echo ""
	@echo "  Aucun test Stripe n'est ignore : si Stripe ou stripe listen manque,"
	@echo "  les tests concernes ECHOUENT."

test:
	@FAMILLES="$(FAMILLES_PYTEST_DEMANDEES)" $(LANCER) python $(ARGS)

e2e:
	@FAMILLES="$(FAMILLES_DEMANDEES)" $(LANCER) e2e $(ARGS)

e2e-visible:
	@FAMILLES="$(FAMILLES_DEMANDEES)" LENTEUR="$(LENTEUR)" $(LANCER) e2e-visible $(ARGS)

coverage:
	@FICHIERS="$(FICHIERS)" $(LANCER) couverture $(ARGS)

# Banc de charge (TECH_DOC/SESSIONS/CHARGE/SPEC.md §5.1) : le turbo fait varier la vitesse
# du processeur avec la chaleur et le nombre de coeurs occupes. Coupe, deux relances du
# banc donnent des chiffres comparables. Seul sudo est ici : le banc lui-meme n'en demande
# jamais, il lit seulement l'etat du turbo. Le fichier n'existe que sur un processeur Intel
# pilote par intel_pstate.
# / Load bench: turbo off makes runs comparable. Only these targets use sudo.
FICHIER_TURBO := /sys/devices/system/cpu/intel_pstate/no_turbo

turbo-off:
	@test -f $(FICHIER_TURBO) || { echo "Pas de $(FICHIER_TURBO) : processeur non pilote par intel_pstate."; exit 1; }
	@echo 1 | sudo tee $(FICHIER_TURBO) > /dev/null
	@echo "Turbo coupe (no_turbo = $$(cat $(FICHIER_TURBO))). Penser a make turbo-on apres le banc."

turbo-on:
	@test -f $(FICHIER_TURBO) || { echo "Pas de $(FICHIER_TURBO) : processeur non pilote par intel_pstate."; exit 1; }
	@echo 0 | sudo tee $(FICHIER_TURBO) > /dev/null
	@echo "Turbo remis (no_turbo = $$(cat $(FICHIER_TURBO)))."

# Banc de charge : la logique vit dans benchmark/scripts/ (banc.sh, mesurer.py), le
# Makefile ne fait que la nommer. Voir benchmark/README.md et TECH_DOC/SESSIONS/CHARGE/SPEC.md.
# / Load bench: logic lives in benchmark/scripts/, the Makefile only names it.
ECHELLE ?= moyenne
BANC := bash benchmark/scripts/banc.sh

bench-preparer:
	@$(BANC) preparer $(ECHELLE)

bench:
	@$(BANC) mesurer $(ARGS)

bench-recharger:
	@$(BANC) recharger

bench-rendre:
	@python3 benchmark/scripts/rendre_comptes_rendus.py

bench-arreter:
	@$(BANC) arreter

# Machine du mainteneur : construit l'image d'origin/main (quelle que soit la branche
# courante) et la pousse sur Docker Hub, tags latest et $VERSION. REFAIRE_LA_BASE=1
# reconstruit tout (systeme, venv). / Maintainer's machine: builds and pushes origin/main.
release:
	@DEPUIS="$(DEPUIS)" bash scripts/release.sh

# Machine du mainteneur : montre les notes GitHub et le message Discord de la prochaine
# release (memes calculs que make release), sans rien construire, pousser ni envoyer.
# / Maintainer's machine: shows the next release's notes and Discord message, publishes nothing.
check-release:
	@DEPUIS="$(DEPUIS)" bash scripts/release.sh --verification

# Production uniquement : prepare le serveur (.env depuis env_prod_example, dossiers,
# controles). Ne remplace jamais un .env existant ; relancable a volonte.
# / Production only: prepares the server. Never overwrites an existing .env.
env:
	@bash scripts/fabriquer_env_prod.sh

# Production uniquement : la procedure vit dans le script (TECH_DOC/SESSIONS/DEPLOIEMENT/SPEC.md).
# / Production only: the procedure lives in the script.
update:
	@bash scripts/mise_a_jour_prod.sh

# Controle de la derniere sauvegarde, dans le conteneur comme cron/saveDb.sh (borg et
# BORG_* y sont). Telecharge tout le dump : une fois par jour suffit.
# / Checks the latest backup, inside the container like cron/saveDb.sh.
check:
	@docker exec lespass_django /DjangoFiles/cron/check_backup.sh

# Secours et restauration : TECH_DOC/SESSIONS/SAUVEGARDE/SPEC.md. ARCHIVE vide = la derniere.
# / Rescue drill and restore. Empty ARCHIVE = the latest.
secours:
	@ARCHIVE="$(ARCHIVE)" bash scripts/secours_sauvegarde.sh

secours-stop:
	@bash scripts/secours_sauvegarde.sh stop

restore:
	@ARCHIVE="$(ARCHIVE)" bash scripts/restaurer_sauvegarde.sh

# Programme `make update` a 02:05 avec at, une heure creuse. Plus de fenetre horaire : le
# verrou partage avec la sauvegarde les tient a l'ecart l'une de l'autre. at garde le
# dossier et l'environnement de la personne qui programme ; le resultat se lit dans
# logs/mise_a_jour_*.journal.
# La cible est FIGEE maintenant (CIBLE=<sha>), et ses commits affiches : a 02:05, un commit
# pousse entre-temps ne part pas en prod sans avoir ete vu.
# MIGRER, EXECUTEUR et COMPLET sont transmis : vides, le script choisit seul.
# L'image est tiree tout de suite (sans effet sur la prod) : a 02:05 le pull est instantane.
# Elle doit etre la release de la cible (meme commit, meme VERSION :
# scripts/verifier_image_de_release.sh) : sinon refus, tout de suite, devant l'ecran.
# PREVENIR_PAR_MAIL=1 : a la fin, un mail a ADMIN_EMAIL (reussie, echouee, rien a faire).
# Il reste avant « COMPLET=... make update » : la detection des taches cherche cette fin.
# Voir la tache : atq — l'annuler : atrm <numero>.
# Refus si une mise a jour est deja programmee : deux taches partiraient a 02:05 ensemble.
# On lit le contenu de chaque tache (at -c) et on cherche la ligne ecrite plus bas
# (« ... COMPLET=... make update »). atq ne montre que l'heure, pas la commande.
# / Schedules `make update` at 02:05 with at; pins the target commit and pre-pulls the image now.
# Refus si le .env est illisible : docker compose config le lit avec le meme lecteur que
# make update a 02:05 (une apostrophe en trop l'arrete), sans rien demarrer.
# / Refuses if an update is already scheduled (reads each job with at -c).
# / Refuses if docker compose cannot read the .env.
update_nuit:
	@command -v at >/dev/null || { echo "at n'est pas installe : apt install at" >&2; exit 1; }
	@for numero_de_tache in $$(atq | awk '{print $$1}'); do \
		if at -c "$$numero_de_tache" | grep -q 'COMPLET=.* make update$$'; then \
			echo "Une mise a jour est deja programmee (tache at $$numero_de_tache) :" >&2; \
			atq >&2; \
			echo "Pour l'annuler : atrm $$numero_de_tache" >&2; \
			exit 1; \
		fi; \
	done
	@docker compose -f docker-compose.prod.yml config --quiet || { \
		echo "Le .env est illisible (erreur ci-dessus) : rien n'est programme." >&2; \
		exit 1; \
	}
	@git fetch --quiet
	@docker pull tibillet/lespass:latest
	@cible=$$(git rev-parse '@{u}') && \
		bash scripts/verifier_image_de_release.sh "$$cible" && \
		echo "Cible figee : $$cible. Commits qui partiront a 02:05 :" && \
		git log --oneline --no-decorate HEAD..$$cible && \
		echo "cd $(CURDIR) && CIBLE=$$cible MIGRER=$(MIGRER) EXECUTEUR=$(EXECUTEUR) PREVENIR_PAR_MAIL=1 COMPLET=$(COMPLET) make update" | at 02:05
	@atq

# Les familles n'ont pas d'action propre : elles precisent make e2e / make e2e-visible.
# / Families have no action of their own: they narrow make e2e / make e2e-visible.
$(FAMILLES_E2E):
	@:
