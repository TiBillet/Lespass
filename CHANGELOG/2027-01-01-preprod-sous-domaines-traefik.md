# Préprod : tous les sous-domaines passent par Traefik / Pre-prod: every subdomain goes through Traefik

**Date :** 2027-01-01
**Migration :** Non
**Documentation :** Aucune page : réglage du serveur de préprod

## Resume / Summary
**Quoi / What :** en préprod, Traefik envoie tous les sous-domaines de `DOMAIN` à Lespass, avec le certificat `*.DOMAIN` du résolveur `le-ovh`. / In pre-prod, Traefik routes every subdomain of `DOMAIN` to Lespass, using the `le-ovh` wildcard certificate.
**Pourquoi / Why :** le guichet de connexion `auth.DOMAIN` répondait 404, car la règle citait seulement la racine, `lespass.` et `festival.`. / The `auth.DOMAIN` login desk returned 404: the rule only listed the root, `lespass.` and `festival.`.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `docker-compose.pre-prod.yml` | Router `lespass-ovh` avec regex, priorité 1 ; router `lespass-simple` retiré |

---

## Comment tester (a la main) / Manual test
1. Vérifier que le `.env` du serveur contient `DOMAIN_REGEX`.
2. Lancer `docker compose up -d --no-deps lespass_nginx`.
3. Ouvrir `https://lespass.<DOMAIN>/` et cliquer sur « Se connecter » : la page du guichet `auth.<DOMAIN>` s'affiche.
4. Ouvrir un autre service du serveur (`fedow.<DOMAIN>`, `dolibarr.<DOMAIN>`) : il répond toujours lui-même.
