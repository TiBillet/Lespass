# ALERTES_ADMIN — Chantier 01 : le journal des alertes et Brevo

**Date :** 2026-12-07
**Statut :** spec écrite, relue (Fable) et corrigée le 2026-12-07.
**Migration :** Oui — `alertes/migrations/0001_initial.py` (nouvelle app tenant).

---

## 1. Le problème

Certains problèmes ne peuvent être réglés que par l'admin du lieu. Exemple : Brevo
refuse la clé API du lieu. Aujourd'hui, ces problèmes n'arrivent que dans Sentry,
que lit l'équipe technique. Le lieu ne sait rien.

Cas réel : du 2026-12-03 au 2026-12-06, `send_to_brevo` a échoué 10 fois sur le lieu
`la-cabine` (Sentry BILLETTERIE-COOP-WH et WJ). Brevo répond `401`, « Key not found ».
10 adhérents ne sont pas arrivés dans la liste Brevo du lieu.

### 1.1 La cause probable : un double chiffrement de la clé

`BrevoConfigAdmin.save_model` (`Administration/admin_tenant.py`) appelle
`obj.set_api_key(obj.api_key)` à **chaque** enregistrement. Une fois la clé saisie, le
formulaire de modification n'a plus de champ `api_key` : `obj.api_key` est la valeur
**déjà chiffrée**, qui est chiffrée une seconde fois. `get_api_key()` ne déchiffre
qu'une fois : Brevo reçoit un jeton Fernet (`gAAAA…`) et répond « Key not found ».

Vérifié en dev le 2026-12-07, sans écrire en base : après deux `set_api_key`,
`get_api_key()` rend `gAAAA…`. Pour La Cabine, c'est la cause la plus probable (un
clic sur « Enregistrer » dans les réglages Brevo), **non prouvée** : la base de prod
n'a pas été lue.

Correction (§6.1) : ne chiffrer que si le formulaire contient une nouvelle clé.
La clé de La Cabine se répare sans la redemander : la déchiffrer une fois et
l'enregistrer telle quelle (§12). Opération sur la prod : **au mainteneur**.

### 1.2 Limite assumée : un lieu sans destinataire ne reçoit rien

Le récap ne part qu'aux destinataires des « réglages des envois »
(`ConfigurationDesRapports`), vide par défaut, sans repli sur les admins. Un lieu sans
destinataire ne reçoit pas les alertes : elles restent visibles dans l'admin
(`/admin/alertes/alerte/`). Tant qu'une alerte est ouverte, `envoyer_le_recap` écrit
chaque matin l'avertissement « aucun destinataire » pour ce lieu. Accepté.

Les champs texte qui existent (`BrevoConfig.last_log`, `GhostConfig.ghost_last_log`,
`Webhook.last_response`) sont **écrasés** à chaque écriture, sans date exploitable.
Le récap ne peut pas savoir s'il s'est passé quelque chose depuis le dernier envoi.

## 2. Décisions (validées par le mainteneur le 2026-12-07)

| # | Décision |
|---|---|
| D1 | Un **modèle générique**, utilisable par tous les modules. Pas un champ par service. |
| D2 | Une **nouvelle app tenant `alertes`** (option A). Sa migration `0001` ne dépend d'aucune migration non commitée (`BaseBillet 0250` d'OpenBadge, en particulier). `Administration` ne convient pas : elle est en `SHARED_APPS` (schéma `public`). |
| D3 | **Brevo** est le premier et le seul module branché dans ce chantier. Ghost, les webhooks et les jetons des réseaux sociaux restent tels quels. |
| D4 | **Pas de garde-fou** : `send_to_brevo` signale l'alerte, **puis relève l'exception**. Sentry continue de voir l'erreur. |
| D5 | Le **récap du matin** envoie les alertes, puis les marque comme envoyées. |
| D6 | Le double chiffrement de la clé Brevo (§1.1) est corrigé dans ce chantier : c'est la cause des issues Sentry qui ont lancé le chantier. |
| D7 | Seul le **401** de Brevo est signalé : c'est le seul cas que l'admin peut régler. Un `5xx`, un `429` ou une erreur réseau (`status=0`) ne sont pas signalés ; Sentry les voit toujours. |
| D8 | Pas d'entrée propre dans la sidebar. L'entrée « Envoi des rapports » de « Configuration générale » devient **« Rapports et alertes »**, et sa page porte une barre d'onglets « Envoi des rapports \| Alertes » (décision du mainteneur, 2026-12-07). La liste est ainsi atteignable par tous les lieux, même sans destinataire du récap. |
| D9 | Pas de `choices` sur le champ `code` : un nouveau code ne doit pas demander une migration sur les ~500 schémas. Les libellés vivent dans `CodeAlerte` (`TextChoices`), lus par une méthode. |

## 3. L'app `alertes`

```
alertes/
├── __init__.py
├── apps.py          # AlertesConfig, name = "alertes", verbose_name = _("Alertes")
├── models.py        # CodeAlerte, Alerte
├── services.py      # signaler_aux_admins()
└── migrations/
    ├── __init__.py
    └── 0001_initial.py
```

`TiBillet/settings.py` : ajouter `'alertes'` en fin de `TENANT_APPS`, après
`'openbadge'`, avec un commentaire FALC bilingue. **Pas** dans `SHARED_APPS`.

## 4. Le modèle `Alerte`

Le nom est `Alerte`, et non `AlerteAdmin` : la classe d'admin s'appellera
`AlerteAdmin`, comme partout dans le projet.

```python
class CodeAlerte(models.TextChoices):
    # Le libellé est le texte montré aux admins dans le récap et dans l'admin.
    # Il est écrit en français (msgid FR) et traduit dans la langue du lieu.
    # / The label is the text shown to admins. French msgid.
    BREVO_CLE_REFUSEE = "BREVO_CLE_REFUSEE", _(
        "Brevo refuse la connexion : les nouveaux adhérents ne sont plus envoyés à "
        "Brevo. Vérifiez la clé API. Pour la changer, supprimez les réglages Brevo, "
        "puis saisissez la nouvelle clé."
    )


class Alerte(models.Model):
    uuid = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    code = models.CharField(max_length=50, db_index=True, verbose_name=_("Type d'alerte"))
    detail = models.TextField(blank=True, default="", verbose_name=_("Détail technique"))
    nombre = models.PositiveIntegerField(default=1, verbose_name=_("Nombre de fois"))
    premiere_le = models.DateTimeField(default=timezone.now, verbose_name=_("Première fois le"))
    derniere_le = models.DateTimeField(default=timezone.now, verbose_name=_("Dernière fois le"))
    lien = models.CharField(max_length=300, blank=True, default="", verbose_name=_("Page à ouvrir"))
    envoyee_dans_le_recap = models.BooleanField(default=False, db_index=True,
                                                verbose_name=_("Envoyée dans le récap"))

    def libelle(self):
        """Le texte du code, traduit. Un code inconnu est rendu tel quel."""

    class Meta:
        ordering = ["-derniere_le"]
        verbose_name = _("Alerte")
        verbose_name_plural = _("Alertes")
```

Règles :
- **Pas de `choices` sur `code`** (D9). `libelle()` lit `CodeAlerte(self.code).label`.
  Un code qui n'est plus dans `CodeAlerte` (code retiré) est rendu tel quel, sans
  planter : une vieille ligne ne doit pas casser le récap.
- `signaler_aux_admins` écrit `premiere_le` et `derniere_le` lui-même, avec un seul
  `timezone.now()`. Le `default=timezone.now` du champ ne suit pas un `patch` de
  `django.utils.timezone.now` (la fonction est capturée à la définition du modèle) : il
  ne sert qu'aux créations faites ailleurs.
- **Une ligne regroupe les signalements d'un même `code` tant qu'elle n'est pas
  envoyée.** Après l'envoi du récap, le signalement suivant ouvre une nouvelle ligne.
  Le journal garde donc l'historique : une ligne par code et par récap.
- `detail` : le message technique du **dernier** signalement, coupé à 1000 caractères.
  Jamais d'adresse e-mail d'adhérent : le code appelant choisit ce qu'il y met.
- `lien` : un **chemin** (`/admin/BaseBillet/brevoconfig/`), pas une adresse complète.
  Le récap ajoute `https://<domaine du lieu>` devant. Vide = la liste des alertes.
- Pas de purge automatique dans ce chantier (§10).

## 5. La fonction `signaler_aux_admins`

`alertes/services.py` :

```python
def signaler_aux_admins(code, detail="", lien=""):
    """
    Signale un problème que l'admin du lieu doit régler.
    / Reports a problem the venue admin has to fix.
    Appelée dans le tenant du lieu (requête HTTP ou tâche Celery en tenant_context).
    """
```

Déroulé :
1. Couper `detail` à 1000 caractères.
2. `nombre_de_lignes = Alerte.objects.filter(code=code, envoyee_dans_le_recap=False)
   .update(nombre=F("nombre") + 1, derniere_le=timezone.now(), detail=detail, lien=lien)`.
   Le `F()` rend l'ajout atomique : Celery tourne avec `--concurrency=6`.
3. Si `nombre_de_lignes == 0` : `Alerte.objects.create(code=code, detail=detail, lien=lien)`.

Course connue, acceptée : deux tâches qui signalent le même code au même instant, alors
qu'aucune ligne ouverte n'existe, peuvent créer deux lignes. Le récap montre alors deux
lignes au lieu d'une. Sans gravité ; pas de verrou.

La fonction n'avale rien : si la base est en panne, elle plante, comme le reste.

## 6. Brevo

### 6.1 Le double chiffrement (D6)

`Administration/admin_tenant.py`, `BrevoConfigAdmin.save_model` : chiffrer seulement
si le formulaire envoyé contient une clé, c'est-à-dire si `"api_key"` est dans
`form.changed_data` (le formulaire d'ajout, montré quand la clé est vide). Un
enregistrement du formulaire de modification ne touche plus à la clé.

Test : enregistrer deux fois la page des réglages Brevo par l'admin ; `get_api_key()`
rend toujours la clé saisie.

Hors périmètre (§10) : `FormbricksConfigAdmin.save_model` teste la clé déjà chiffrée,
échoue et **efface** la clé (`obj.api_key = None`) à chaque nouvel enregistrement.
`GhostConfigAdmin.save_model` teste aussi la clé chiffrée, échoue, et laisse la clé
intacte avec un message d'erreur. À traiter dans un autre chantier.

### 6.2 Le signalement (D7)

`BaseBillet/tasks.py`, `send_to_brevo`, dans le `except ApiException as e` :
la branche `e.status == 404` ne change pas. La branche `else` devient :

```python
else:
    # Un 401 : Brevo refuse la clé. Seul l'admin du lieu peut régler ça : le récap
    # du matin le lui dira. Le raise reste : Sentry doit voir l'erreur.
    # / A 401: Brevo refuses the key. The raise stays for Sentry.
    if e.status == 401:
        signaler_aux_admins(
            code=CodeAlerte.BREVO_CLE_REFUSEE,
            detail=f"{e.status} {e.reason} — {e.body}",
            lien="/admin/BaseBillet/brevoconfig/",
        )
    logger.error(f"send_to_brevo ERROR : {e}")
    raise e
```

- `e.body` est le corps JSON de Brevo (`{"message":"Key not found","code":"unauthorized"}`) :
  pas d'adresse e-mail. On n'écrit **pas** `membership.user.email` dans le détail.
- Le `logger.error` reste : deux issues Sentry par échec (WH et WJ). Hors périmètre.

## 7. Le récap du matin

### 7.1 La rubrique

`Administration/recap_quotidien.py`, nouvelle fonction
`_rubrique_alertes(debut, fin, domaine)`, **en tête** de `fonctions_des_rubriques`
(avant `_rubrique_adhesions_en_attente`) : c'est ce qui demande une action en premier.

- **Elle ignore `debut` et `fin`.** Elle lit toutes les alertes
  `envoyee_dans_le_recap=False`, quel que soit leur âge (§1.2 : une alerte reste à
  envoyer tant qu'aucun récap n'est parti). C'est la seule rubrique qui n'obéit pas à
  « tout objet est né la veille ». Mettre à jour la docstring du module et celle de
  `le_recap_a_du_contenu`, qui l'affirment.
- Toujours active : pas de module à cocher.
- `cle` = `"alertes"`, `titre` = `_("Alertes à régler")`.
- `lien` de la rubrique : `https://{domaine}/admin/alertes/alerte/`.
- Construction : `_construire_la_rubrique(..., champ_de_date="derniere_le", ...)` (tri
  du plus récent au plus ancien, 5 lignes au plus, « et N autres »).
- La fonction de ligne est une fonction interne, qui voit `domaine` et le fuseau
  (modèle : `ligne_d_une_demande` dans `_rubrique_demandes_de_badge`). Le fuseau est
  lu comme dans `_rubrique_communication_programmee` :
  `Configuration.get_solo().get_tzinfo()`, puis `timezone.localtime(..., fuseau)`.
  Sans lui, la date sort en UTC sous Celery.
- Une ligne : un dict `{"texte", "lien"}`, **toujours** avec un lien (le gabarit
  affiche le dict brut si `lien` est vide).
  - `texte` : `ngettext("%(libelle)s (%(nombre)s fois, la dernière le %(date)s)",
    "%(libelle)s (%(nombre)s fois, la dernière le %(date)s)", nombre)`, avec
    `libelle = alerte.libelle()` et la date au format `%d/%m/%Y %H:%M` en heure du
    lieu. (Singulier et pluriel identiques en français ; `ngettext` sert à l'anglais.)
  - `lien` : `https://{domaine}{alerte.lien}` si `alerte.lien` est rempli, sinon la
    liste des alertes.
- Le libellé est traduit parce que les rubriques sont calculées sous
  `translation.override(configuration.language)` (`preparer_le_recap_du_lieu`).

Une alerte non envoyée suffit à faire partir le récap (`le_recap_a_du_contenu` :
une rubrique non vide suffit). C'est voulu.

### 7.2 Marquer les alertes comme envoyées

- `preparer_le_recap_du_lieu` lit la liste des `uuid` des alertes non envoyées et
  l'ajoute au dict rendu : clé `"uuids_des_alertes"`. Mettre à jour sa docstring (la
  liste des clés ; `domaine` y manque déjà).
- `envoyer_le_recap`, **seulement si le mail est parti** :
  `Alerte.objects.filter(uuid__in=recap["uuids_des_alertes"]).update(envoyee_dans_le_recap=True)`.
- Un signalement qui arrive pendant les quelques secondes du calcul et de l'envoi
  ajoute 1 à une ligne ensuite marquée : le nombre du mail a un signalement de retard,
  la ligne en base est juste. Accepté, pas de filtre de date.
- Le marquage est dans `envoyer_le_recap`, pas dans
  `envoyer_le_recap_du_lieu_si_c_est_l_heure` : la démo
  (`Administration/management/commands/_demo_data_v2_recap.py`) appelle
  `envoyer_le_recap` directement, et doit marquer aussi.
- Sans destinataire ou mail en échec : rien n'est marqué.

### 7.3 Le gabarit du mail

`BaseBillet/templates/emails/recap_quotidien.html` rend déjà les rubriques et les lignes
`{"texte", "lien"}` (ligne 36). Aucun changement.

## 8. L'admin

`Administration/admin/alertes.py`, `@admin.register(Alerte, site=staff_admin_site)`,
classe `AlerteAdmin(ModelAdmin)` où `ModelAdmin` vient de
**`Administration.admin.base`** (pas d'`unfold.admin`) :
`tests/pytest/test_admin_placeholder_recherche.py` vérifie que toutes les classes du
site en héritent.
- `list_display` : le libellé (méthode d'affichage), `nombre`, `premiere_le`,
  `derniere_le`, `envoyee_dans_le_recap`. `list_filter` : `envoyee_dans_le_recap`.
- Fiche : tous les champs en lecture seule, `lien` rendu comme un lien cliquable.
- Droits : `has_view_permission` et `has_delete_permission` =
  `TenantAdminPermissionWithRequest(request)` ; `has_add_permission` et
  `has_change_permission` = `False`.
- Import à effet de bord dans `Administration/admin_tenant.py`, dans le bloc
  `from Administration.admin import (  # noqa: F401 ...)`, après `openbadge`.
- Pas d'entrée de sidebar propre (D8). `Administration/admin/dashboard.py` :
  - l'entrée « Envoi des rapports » de « Configuration générale » s'appelle
    « Rapports et alertes » ;
  - `_onglets_hors_modules()` gagne un groupe d'onglets, comme « Paramètres » :
    `{"name": "comptabilite.configurationdesrapports", "detail": True}` (singleton : la
    barre ne s'affiche sur un formulaire qu'avec l'entrée dict), la chaîne du même
    modèle, et `"alertes.alerte"`. Onglets : « Envoi des rapports », « Alertes ».
    Ce sont des onglets de navigation, pas des inlines : aucun lien en base entre
    les deux modèles.

## 9. Tests

Fichier `tests/pytest/test_alertes.py`. Lire `tests/PIEGES.md` avant (`tenant_context`
et pas `schema_context`). Chaque test est vu **en échec** sur une mutation volontaire
avant d'être livré.

Les tests du récap figent `django.utils.timezone.now` au 13/10/2026 : les alertes de
ces tests sont créées **sous le même patch**, ou avec `derniere_le` posée à la main.

| # | Test |
|---|---|
| T1 | `signaler_aux_admins` crée une alerte avec `nombre=1`. |
| T2 | Deux signalements du même code, non envoyé : une seule ligne, `nombre=2`, `derniere_le` avancée, `detail` = le dernier. |
| T3 | Une alerte envoyée, puis un signalement du même code : une nouvelle ligne. |
| T4 | Deux codes différents : deux lignes. |
| T5 | `detail` plus long que 1000 caractères : coupé à 1000. |
| T6 | `libelle()` d'un code inconnu rend le code, sans planter. |
| T7 | `send_to_brevo` avec un `401` (`ContactsApi.get_contact_info` simulé) : une alerte `BREVO_CLE_REFUSEE` **et** l'`ApiException` est relevée. |
| T8 | `send_to_brevo` avec un `500` : aucune alerte, exception relevée. |
| T9 | Le détail de l'alerte Brevo ne contient pas l'e-mail de l'adhérent. |
| T10 | Rubrique : une alerte non envoyée vieille de 3 jours apparaît ; une alerte envoyée n'apparaît pas ; aucune alerte = pas de rubrique. |
| T11 | Rubrique : la ligne contient le libellé, le nombre, la date en heure de Paris, et un lien vers `https://<domaine>/admin/BaseBillet/brevoconfig/`. |
| T12 | `envoyer_le_recap_du_lieu_si_c_est_l_heure` avec mail parti : les alertes du récap sont marquées. |
| T13 | Sans destinataire : rien n'est marqué. |
| T14 | Admin : la liste des alertes répond 200 à un admin du lieu ; l'ajout est refusé. |
| T15 | Réglages Brevo enregistrés deux fois par l'admin : `get_api_key()` rend toujours la clé saisie. |
| T16 | Le menu s'appelle « Rapports et alertes » ; la page des réglages des envois porte un lien vers la liste des alertes ; la liste des alertes porte l'onglet « Envoi des rapports ». |

Lancer aussi `tests/pytest/test_recap_quotidien.py`,
`tests/pytest/test_demo_recap_de_la_veille.py` et
`tests/pytest/test_admin_placeholder_recherche.py`.

**Schémas de test :** la base de dev est partagée et les tests ne migrent pas. Les
schémas `test_*` doivent recevoir la migration `alertes 0001` (`migrate_schemas`),
sinon tout test du récap plante (`ProgrammingError: relation "alertes_alerte" does not
exist`). Voir le skill `tibillet-test`.

## 10. Hors périmètre (chantiers futurs possibles)

- Brancher Ghost (`ghost_last_log`), les webhooks (`last_response`), les jetons
  Instagram et Mobilizon (`*_renouvellement_echoue_le`).
- `openbadge/tasks.py` (`envoyer_le_badge_vers_brevo_et_ghost`, non commité) appelle
  aussi Brevo avec la clé du lieu et n'est pas branché.
- `FormbricksConfigAdmin` et `GhostConfigAdmin` : même famille de bug que §6.1.
- Purger les vieilles alertes envoyées.
- Une seule issue Sentry par échec Brevo (retirer le `logger.error` en double).
- Afficher les alertes ouvertes sur le tableau de bord.

## 11. Fichiers touchés

| Fichier | Changement |
|---|---|
| `alertes/` (neuf) | App, modèle, service, migration `0001` |
| `TiBillet/settings.py` | `'alertes'` dans `TENANT_APPS` |
| `BaseBillet/tasks.py` | `send_to_brevo` signale le 401 avant de relever |
| `Administration/admin_tenant.py` | `BrevoConfigAdmin.save_model` (§6.1) ; import à effet de bord |
| `Administration/admin/dashboard.py` | Menu « Rapports et alertes » ; onglets « Envoi des rapports \| Alertes » |
| `Administration/recap_quotidien.py` | `_rubrique_alertes`, uuids dans le dict du récap, marquage dans `envoyer_le_recap`, docstrings |
| `Administration/admin/alertes.py` (neuf) | `AlerteAdmin` |
| `tests/pytest/test_alertes.py` (neuf) | T1 à T15 |
| `CHANGELOG/2026-12-07-alertes-admin.md` (neuf) | Fiche du chantier |

Quelques chaînes traduisibles nouvelles : le workflow i18n est **au mainteneur**.

## 12. Déploiement

1. `migrate_schemas` crée la table `alertes_alerte` dans chaque lieu (~500 schémas).
   Migration sans données : rapide.
2. `supervisorctl restart gunicorn daphne celery`. Celery oublié = `send_to_brevo`
   sans le signalement.
3. **La Cabine (au mainteneur, sur la prod)** : lire la clé en base. Si
   `get_api_key()` commence par `gAAAA`, la clé est chiffrée deux fois : la déchiffrer
   une fois (`fernet_decrypt(api_key)`), l'écrire dans `api_key`, puis « Test Api ».
   Sinon, la clé a vraiment été révoquée chez Brevo : le lieu en saisit une nouvelle.
4. Vérifier que La Cabine a au moins un destinataire dans « Envoi des rapports »
   (§1.2).
