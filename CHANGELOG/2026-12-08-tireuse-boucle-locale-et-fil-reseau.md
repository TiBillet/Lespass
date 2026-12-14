# Tireuse : la vanne ne dépend plus du réseau / Tap: the valve no longer depends on the network

**Date :** 2026-12-08
**Migration :** Non

## Resume / Summary
**Quoi / What :** sur le Pi, la boucle qui lit la carte et pilote la vanne n'attend plus jamais l'envoi d'un événement (`pour_start`, `pour_update`, `pour_end`, `card_removed`). Elle les dépose dans un envoyeur (`network/envoyeur_d_evenements.py`) qui les envoie au serveur depuis son propre fil, un par un, dans l'ordre. Seul `authorize` est encore attendu, vanne fermée, après que l'envoyeur a vidé sa file. Un `pour_update` n'est déposé que si l'envoyeur est libre : les mises à jour ne s'empilent pas. À l'arrêt, la vanne est fermée d'abord, puis les derniers événements ont au plus 10 s pour partir.
/ The Pi loop never waits for event sending: a sender thread sends events in order. Only authorize is awaited (valve closed, queue empty first). pour_update only when the sender is free. On stop: valve first, then at most 10 s for the last events.

**Pourquoi / Why :** mesuré le 2026-12-08 : après un décrochage du Wi-Fi, un `pour_update` a bloqué la boucle 10,5 s (connexion neuve + DNS). Une carte retirée pendant ce temps n'était vue qu'à la fin : la vanne restait ouverte ~9 s après le retrait, sans surveillance du plafond, écran figé. Spec : `TECH_DOC/SESSIONS/CONTROLVANNE/CHANTIER-08-boucle-locale-et-fil-reseau.md`.
/ A Wi-Fi drop blocked the loop 10.5 s: the valve stayed open ~9 s after card removal.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `controlvanne/Pi/network/envoyeur_d_evenements.py` | Nouveau : file ordonnée + fil d'envoi (bibliothèque standard), erreurs journalisées sans arrêter le fil |
| `controlvanne/Pi/controllers/tibeer_controller.py` | Envois déposés ; attente de la file avant `authorize` (alerte toutes les 5 s) ; `pour_update` seulement si l'envoyeur est libre ; `cleanup()` : vanne d'abord, une seule fois, attente bornée |
| `controlvanne/Pi/network/backend_client.py` | Commentaires : délais, connexion partagée entre les deux fils |
| `controlvanne/README.md` | Schéma de la boucle |
| `tests/pytest/test_controlvanne_pi_controleur.py` | Faux envoyeur synchrone pour les tests existants ; tests de l'envoyeur (ordre, délai, erreur imprévue), de la vanne fermée pendant un envoi bloqué, de l'ordre `pour_end` → attente → `authorize`, des `pour_update` sautés, de l'arrêt, du plafond pendant un envoi bloqué |
| `tests/pytest/test_controlvanne_pi_lenteurs_reseau.py` | Nouveau : 13 tests de lenteurs réseau (envoi qui pend, DNS qui pend avec le vrai client `requests`, serveur muet, pages HTML, réseau coupé puis rétabli, SIGTERM, arrêt borné) |

| `controlvanne/viewsets.py` | `pour_update` : mise à jour conditionnelle (`filter(pk=…, ended_at__isnull=True).update(…)`) ; arrivé après la clôture, il est ignoré (réponse 200, aucun message à l'écran) |
| `tests/pytest/test_controlvanne_review_fixes.py` | Test de la course : session close entre sa lecture et l'écriture du `pour_update` |

Protocole inchangé. Côté serveur, seul le traitement d'un `pour_update` en retard change : le Pi l'abandonne au bout de 1 s, le serveur peut le traiter après le `pour_end`. Il ne réécrit plus les volumes d'une session close, et ne remet plus « Tirage en cours » sur l'écran de fin.

---

## Comment tester (a la main) / Manual test

Le Pi récupère le code au redémarrage du service : `sudo systemctl restart tibeer`, puis `tail -f ~/tibeer/logs/tibeer.log`.

### Test 1 — usage normal
Badger, tirer, retirer. Attendu : même journal qu'avant (`Event … HTTP 200 en N ms`, `Facture: …cts`), coupure ~0,6 s après le retrait, aucune ligne « Evenements encore en attente d'envoi ».

### Test 2 — réseau coupé pendant le service (la vraie preuve)
1. Badger, ouvrir le robinet.
2. Dans un second SSH, jeter les paquets vers le serveur et le DNS (une connexion qui PEND, comme un décrochage ; une route `blackhole` ferait échouer tout de suite, ce n'est pas le même cas) :
   `IP=$(getent hosts <domaine-du-serveur> | cut -d' ' -f1)`
   `sudo nft add table ip t && sudo nft add chain ip t o '{ type filter hook output priority 0 ; }'`
   `sudo nft add rule ip t o ip daddr $IP drop && sudo nft add rule ip t o udp dport 53 drop`
3. Retirer la carte. Attendu : « Badge … retire. » et « Vanne fermee » ~0,6 s après le retrait, malgré le réseau coupé. Les envois échouent ensuite dans le journal (`… echoue (on continue)`).
4. Reposer la carte : la boucle attend que la file se vide (alerte « Evenements encore en attente » possible), vanne fermée.
5. Rétablir : `sudo nft delete table ip t`. Le badge suivant fonctionne. Vérifier qu'aucune règle ne reste (`sudo nft list ruleset`).

### Test 3 — arrêt pendant un service
`sudo systemctl stop tibeer` carte posée : vanne fermée tout de suite, arrêt en moins de ~10 s même sans réseau.

### Verifs automatiques
`pytest tests/pytest/test_controlvanne_pi_controleur.py tests/pytest/test_controlvanne_pi_lenteurs_reseau.py` : 36 tests, ~5 s, 20 passages de suite verts. Mutations vues échouer : file inversée, envois dans la boucle, attente avant `authorize` absente ou bornée, arrêt sans borne, `last_update_ts` touché au saut, pas de pause ni de nouvel essai après un `authorize` en erreur, plafond contrôlé seulement envoyeur libre, pas de réveil après un envoi.

Pi simulés (`benchmark/pi_simule/`, 3 Pi, 90 s, 50 ms de latence, décrochage de 3 s toutes les 15 s) : plus long trou de lecture vanne ouverte 0,16 s (3,78 s avec le code d'avant), retrait → fermeture au plus 0,48 s (1,45 s avant).
