# Release : annonce Discord illustrée et `make check-release` / Release: illustrated Discord announcement and `make check-release`

**Date :** 2026-12-15
**Migration :** Non
**Documentation :** aucune page publique (outil du mainteneur) ; référence : `TECH_DOC/SESSIONS/DEPLOIEMENT/SPEC.md`, geste 1, étapes 6 et 7

## Resume / Summary
**Quoi / What :** `make release` annonce la release sur Discord avec un vrai message : une phrase
d'accueil, puis un cadre par changement (titre, résumé « Quoi », lien vers la doc, capture). Les
notes de la release GitHub montrent aussi le lien vers la doc, ce qui y a changé et la capture
de chaque changement. `make check-release` affiche les notes et le message dans le terminal, en
couleurs, avec les captures dessinées, sans rien publier.
/ `make release` posts an illustrated Discord announcement (one embed per change, with doc link
and screenshot). GitHub notes get the doc link and screenshot too. `make check-release` previews
both without publishing anything.

**Pourquoi / Why :** le webhook GitHub → Discord (adresse finissant par `/github`) impose le format
de GitHub : « New release published », sans texte, sans lien vers la doc, sans image.
/ The GitHub → Discord webhook (`/github` suffix) forces GitHub's format: no text, no doc link,
no image.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `scripts/notes_de_release.py` | Nouveau : lit les CHANGELOG ajoutés, écrit les notes GitHub et le message Discord (JSON) |
| `scripts/release.sh` | Option `--verification`, contrôle du webhook avant le build, appel du script Python (remplace la boucle bash des notes), envoi Discord en étape 6 |
| `Makefile` | Cible `check-release`, ligne d'aide |
| `env_example` | Variable `DISCORD_WEBHOOK_RELEASE` |
| `tests/pytest/test_notes_de_release.py` | 12 tests des fonctions du script |
| `TECH_DOC/SKILLS/djc/SKILL.md`, `GUIDELINES.md` | Un CHANGELOG a une section `### Documentation` : son premier paragraphe dit ce qui a changé dans la doc |
| `TECH_DOC/SESSIONS/DEPLOIEMENT/SPEC.md` | Étape 7 (Discord) et `make check-release` |

Règles :
- Le webhook est lu dans `DISCORD_WEBHOOK_RELEASE` (environnement, sinon `.env` à la racine).
  Il est contrôlé **avant** le build : absent, mal formé ou finissant par `/github` → arrêt.
- Au plus 10 cadres Discord (limite de Discord) : les changements avec capture ou doc d'abord,
  les autres en lignes dans le texte. Aucune mention (`@everyone` désactivé).
- Ce qui a changé dans la doc vient du premier paragraphe de la section `### Documentation` du
  CHANGELOG (ligne « 📖 » dans Discord et dans les notes GitHub).
- Les cadres se partagent les 6000 caractères permis par Discord : le résumé et le changement de
  doc sont coupés si besoin, jamais les liens. Une coupure ne laisse jamais un `**` de gras ouvert.
- La capture vient de la première image `images/...` du CHANGELOG, seulement si elle est dans le
  commit de la release. Les anciens CHANGELOG n'ont ni capture ni doc : ils sortent sans image.
- Si l'envoi Discord échoue, l'image et la release sont déjà publiées : le script affiche la
  commande `curl` pour renvoyer le message.

Aperçu dans le terminal (`make check-release`) : couleurs 24 bits (barre de couleur de chaque
cadre, liens en bleu Discord, gras) et captures dessinées en demi-blocs « ▀ » grâce à ImageMagick
(`convert`). Sans terminal (sortie redirigée) ou avec `NO_COLOR`, texte simple et adresse des
captures. Les captures sont lues dans le commit, pas dans le dossier local.

---

## Comment tester (a la main) / Manual test

### Préparer, une fois
1. Discord → Paramètres du salon → Intégrations → Webhooks → **Nouveau webhook** → copier l'URL.
2. Dans le `.env` de ta machine : `DISCORD_WEBHOOK_RELEASE=<l'URL>` (sans `/github`).
3. GitHub → TiBillet/Lespass → Settings → Webhooks : sur le webhook Discord actuel (adresse en
   `/github`, événement « Releases »), décocher « Releases » ou le supprimer. Sinon Discord
   reçoit deux messages.

### Test 1 — aperçu
1. `make check-release` : les avertissements s'affichent (version déjà publiée si `VERSION`
   n'a pas bougé), puis les notes GitHub et le message Discord, en couleurs. Rien n'est publié.
   Un changement avec capture montre l'image dessinée dans le terminal (barre de couleur à
   gauche). Dans byobu/tmux, il faut les couleurs 24 bits (`COLORTERM=truecolor`).
2. `make check-release DEPUIS=v2.5.4` : un aperçu avec de vrais changements.
3. Sans `DISCORD_WEBHOOK_RELEASE` : un avertissement le dit.

### Test 2 — vraie release
1. Incrémenter `VERSION` sur `main`, pousser.
2. `make check-release` : relire le message.
3. `make release` : à la fin, « Annonce Discord envoyée. ». Vérifier dans Discord : une phrase
   d'accueil, un cadre par changement, les captures des CHANGELOG qui en ont.
4. Sur GitHub, la release : lien « Documentation » et capture sous chaque changement illustré.

### Verifs DB / Playwright
- `make test ARGS="tests/pytest/test_notes_de_release.py"`
