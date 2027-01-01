# Vérification du créneau en direct — plan d'implémentation

> **Pour les agents :** SOUS-SKILL REQUIS : superpowers:subagent-driven-development ou
> superpowers:executing-plans. Les étapes ont des cases `- [ ]`.
> Le plan ne contient **aucune étape de commit** : c'est le mainteneur qui commite.

**But :** montrer, pendant la saisie des dates d'un événement dans l'admin, ce qui est déjà prévu.

**Architecture :** un module neuf calcule la fenêtre à regarder et cherche les occupations.
La vue HTMX et l'alerte à l'enregistrement utilisent la même recherche. La zone est un champ
en lecture seule de la fiche ; HTMX la recharge, sans JavaScript maison.

**Technique :** Django 4.2, django-tenants, Unfold 0.89, htmx 2.0.4 (chargé par Unfold), pytest, Playwright.

**Spec :** [CHANTIER-06-verification-creneau-en-direct.md](CHANTIER-06-verification-creneau-en-direct.md)

## Contraintes globales

- **Git :** jamais de `add`, `commit`, `push`, `merge`, `checkout --`, `restore`, `stash`, `reset`, `clean`. Aucune mention de Claude.
- Charger les skills `djc`, `unfold` et `tibillet-test` avant d'écrire. Commentaires FALC bilingues, noms longs.
- `poetry`, `ruff`, `pytest` : toujours dans le conteneur `lespass_django`.
- `ruff format` et `ruff check --fix` : fichiers neufs seulement. Jamais `makemessages`.
- Textes source en français. Styles en ligne dans l'admin. Ni liseret coloré, ni fond teinté.
- Droit d'accès : `TenantAdminPermissionWithRequest(request)`, jamais `is_staff`.
- Aides hors de la classe `EventAdmin` : Unfold enveloppe les méthodes d'un `ModelAdmin`.
- L'alerte n'empêche jamais d'enregistrer.
- Un test est vu échouer avant le code, puis sur une mutation volontaire.
- Base de dev partagée : fichiers de test ciblés seulement. Attendre la fin du flush.

Commande de test (notée `PYTEST <fichier>` ensuite) :
`docker exec lespass_django bash -c 'ulimit -v 8000000; timeout 600 poetry run pytest <fichier> -q'`

## Points à surveiller à la relecture

1. Date illisible (« 32/13/2027 ») : zone vide, réponse 200, jamais une erreur 500. → tâche 2
2. Heure saisie sans date : ignorée, sans erreur. → tâche 2
3. Fin avant le début : message clair, aucune recherche. → tâches 2 et 4
4. Jour du changement d'heure (28/03/2027 à Paris) : la journée va de minuit à minuit, soit 23 h. → tâche 2
5. Nom d'événement ou de personne contenant du HTML : échappé dans la zone. → tâche 4

## Fichiers

| Fichier | Rôle |
|---|---|
| `Administration/verification_creneau.py` (neuf) | fenêtre à regarder, ressources à vérifier, recherche des occupations, horaire lisible |
| `Administration/templates/admin/event/zone_verification_creneau.html` (neuf) | la zone et ses attributs HTMX |
| `Administration/templates/admin/event/partials/verification_creneau.html` (neuf) | le résultat affiché dans la zone |
| `Administration/admin_tenant.py` | `ConfigurationAdmin`, `EventAdmin` |
| `BaseBillet/models.py` + migration | les deux réglages |
| `tests/pytest/test_verification_creneau_en_direct.py` (neuf) | tests serveur |
| `tests/e2e/test_admin_event_verification_creneau.py` (neuf) | test navigateur |

---

### Tâche 1 : les deux réglages

**Fichiers :** `BaseBillet/models.py` (après `allow_concurrent_bookings`), migration `0267_…`,
`Administration/admin_tenant.py` (`ConfigurationAdmin`), test neuf.

**Produit :** `Configuration.verifier_creneau_en_direct` (bool, défaut `True`) et
`Configuration.ressources_a_surveiller` (M2M `"booking.Resource"`, `blank=True`, `related_name="+"`).

- [ ] **Écrire les tests**
  - `test_les_ressources_a_surveiller_suivent_le_module_reservation` : les champs rendus par `ConfigurationAdmin.get_fieldsets(requete)` contiennent `ressources_a_surveiller` avec `configuration_modifiee(module_booking=True)`, et ne le contiennent pas avec `False`. Dans les deux cas, `verifier_creneau_en_direct` est présent.
- [ ] **Les voir échouer**
- [ ] **Ajouter les champs du modèle.** Libellés : « Vérifier le créneau pendant la saisie d'un événement » et « Ressources à surveiller ». Aides : « Dans l'admin, la fiche d'un événement montre ce qui est déjà prévu dès que la date est saisie. » et « Leurs réservations sont signalées quand un événement tombe sur le même créneau. »
- [ ] **Créer la migration** avec `makemigrations BaseBillet -n verification_creneau_en_direct`. Elle ne contient que ces deux `AddField`. Dépendance vers `('booking', '0001_initial')` seulement, comme `0233` (la réduire à la main si besoin). L'appliquer avec `migrate_schemas --executor=multiprocessing`.
- [ ] **Admin :** les deux champs après `allow_concurrent_bookings`. `ressources_a_surveiller` en champ de recherche (`autocomplete_fields`, avec `search_fields` sur `ResourceAdmin`). `formfield_for_dbfield` garde sa branche `fuseau_horaire` et retire le menu « ⋮ ». Ajouter `get_fieldsets` sur le modèle de `EventAdmin.get_fieldsets` (reconstruire la liste, ne pas modifier l'attribut de classe).
- [ ] **Voir passer** `PYTEST tests/pytest/test_verification_creneau_en_direct.py`, puis `manage.py check`.

### Tâche 2 : la fenêtre à regarder

**Fichiers :** `Administration/verification_creneau.py`, même fichier de test.

**Produit :**

```python
PRECISION_JOUR = "jour"            # date de début seule
PRECISION_A_PARTIR_DE = "a_partir_de"  # + heure de début
PRECISION_PERIODE = "periode"      # + date de fin, sans heure de fin
PRECISION_CRENEAU = "creneau"      # les quatre champs

@dataclasses.dataclass(frozen=True)
class FenetreAVerifier:
    debut: datetime.datetime
    fin: datetime.datetime
    precision: str
    fin_avant_le_debut: bool = False

def lire_la_fenetre(date_debut: str, heure_debut: str, date_fin: str, heure_fin: str,
                    fuseau: zoneinfo.ZoneInfo) -> FenetreAVerifier | None
```

Règles qui ne se devinent pas :
- Lecture avec `forms.DateField().clean()` et `forms.TimeField().clean()` : ils acceptent le format de la langue active, comme la fiche. Une valeur illisible compte comme absente. Un `DateField` de DRF ne lit pas le format de la langue : le dire en commentaire.
- Sans date de début : `None`. Une heure de fin sans date de fin est ignorée.
- Date de fin et heure de fin sans heure de début : début à minuit, précision `periode`.
- « Fin de journée » = minuit du **lendemain**, construit avec `datetime.combine(jour + 1, time.min, tzinfo=fuseau)`. Jamais `debut + 24 h` : faux au changement d'heure.
- `fin_avant_le_debut` vaut vrai si `fin < debut`. Une fin égale au début est acceptée.

- [ ] **Écrire les tests** (fuseau `Europe/Paris`, `translation.override("fr")`)

| Test | Entrée (date déb., heure déb., date fin, heure fin) | Attendu |
|---|---|---|
| `test_sans_date_de_debut_rien_a_verifier` | `"", "20:00", "", ""` | `None` |
| `test_une_date_illisible_ne_plante_pas` | `"32/13/2027", "", "", ""` | `None` |
| `test_la_date_seule_regarde_toute_la_journee` | `"12/03/2027", "", "", ""` | 12/03 00:00 → 13/03 00:00, `jour` |
| `test_l_heure_de_debut_regarde_la_suite_de_la_journee` | `"12/03/2027", "20:00", "", ""` | 12/03 20:00 → 13/03 00:00, `a_partir_de` |
| `test_la_date_de_fin_seule_va_jusqu_a_la_fin_de_ce_jour` | `"12/03/2027", "20:00", "14/03/2027", ""` | 12/03 20:00 → 15/03 00:00, `periode` |
| `test_les_quatre_champs_donnent_le_creneau_exact` | `"12/03/2027", "20:00", "12/03/2027", "23:00"` | 20:00 → 23:00, `creneau` |
| `test_une_fin_avant_le_debut_est_signalee` | `"12/03/2027", "20:00", "12/03/2027", "19:00"` | `fin_avant_le_debut is True` |
| `test_le_jour_du_changement_d_heure_dure_23_heures` | `"28/03/2027", "", "", ""` | écart mesuré en UTC = 23 h |

- [ ] **Les voir échouer**, **écrire `lire_la_fenetre`**, **les voir passer**

### Tâche 3 : la recherche commune, utilisée à l'enregistrement

**Fichiers :** `Administration/verification_creneau.py`, `Administration/admin_tenant.py`
(`_avertir_si_le_creneau_est_deja_occupe`, `_lien_et_horaire_de_l_evenement`), même fichier de test.

**Produit :**

```python
@dataclasses.dataclass
class OccupationDeRessource:
    ressource: Resource
    reservations: list[Booking]   # select_related("user"), triées par début
    evenements: list[Event]       # ceux qui bloquent la ressource, triés par début

@dataclasses.dataclass
class Occupations:
    ressources: list[OccupationDeRessource]  # seulement celles qui sont occupées
    autres_evenements: list[Event]           # sans ceux déjà cités par une ressource

def ressources_a_verifier(ressource_bloquee: Resource | None) -> list[Resource]
def chercher_les_occupations(debut, fin, ressources, evenement_pk=None, parent_pk=None) -> Occupations
def nom_de_la_personne(reservation: Booking) -> str
def horaire_lisible(debut, fin=None) -> str   # « Ven 12 mars 2027 19:00 → 22:00 »
```

- `ressources_a_verifier` : la ressource bloquée d'abord, puis celles de la configuration, sans doublon. Module réservation éteint : la liste de la configuration est ignorée, la ressource bloquée reste vérifiée (comportement actuel).
- `chercher_les_occupations` reprend **à l'identique** les filtres de `_avertir_si_le_creneau_est_deja_occupe` : réservations lues par `get_existing_bookings_for_resource`, événements archivés exclus, famille exclue et `Event.ACTION` exclus des autres événements, `Coalesce('end_datetime', 'datetime')`. Les exclusions par `evenement_pk` et par `parent_pk` ne s'appliquent que si la valeur est fournie : `.exclude(parent_id=None)` retirerait tous les événements sans parent.
- `nom_de_la_personne` et `horaire_lisible` sont le code actuel de `EventAdmin`, déplacé. `BookingAdmin._horaire_lisible` ne change pas (hors sujet).
- Importer `booking` et `BaseBillet` en haut du module ; si un import circulaire apparaît, dans la fonction, avec un commentaire.
- À l'enregistrement, garder la condition actuelle : ressources vérifiées seulement si l'événement a une date de fin. Textes des messages inchangés, un message par ressource.

- [ ] **Écrire les tests** (dates en 2035, fixture `lieu` et aides sur le modèle de `test_event_admin_avertissement_creneau.py`)
  - `test_une_ressource_surveillee_est_signalee_a_l_enregistrement` : ressource surveillée et réservée, événement sans ressource bloquée → un avertissement contenant « déjà réservée » et le nom de la personne.
  - `test_une_ressource_non_surveillee_n_est_pas_signalee` : même cas, liste vide → aucun avertissement.
  - `test_la_ressource_bloquee_et_surveillee_n_est_signalee_qu_une_fois` → un seul avertissement.
  - `test_module_reservation_eteint_la_liste_est_ignoree` → aucun avertissement.
  - Remplir la liste avec `with configuration_modifiee(module_booking=True) as configuration: configuration.ressources_a_surveiller.set([ressource])`. La transaction annule cette écriture. Ne pas toucher au cache.
- [ ] **Les voir échouer**, **déplacer le code**, **brancher `EventAdmin` dessus**
- [ ] **Voir passer** le fichier neuf et `tests/pytest/test_event_admin_avertissement_creneau.py`, ce dernier **sans aucune modification**.

### Tâche 4 : la vue et la zone HTMX

**Fichiers :** `Administration/admin_tenant.py` (`EventAdmin`), les deux gabarits, même fichier de test.

**Utilise :** tout ce que produisent les tâches 1 à 3.

**Produit :**
- URL `admin/BaseBillet/event/verifier-creneau/`, nom `staff_admin:event-verifier-creneau`, placée **avant** les URL de `super().get_urls()`. Méthode `EventAdmin.verifier_le_creneau(self, request)`, GET, enveloppée par `admin_site.admin_view`, qui applique déjà `TenantAdminPermissionWithRequest` (`StaffAdminSite.has_permission`) et renvoie vers la connexion sinon.
- Paramètres : `datetime_0`, `datetime_1`, `end_datetime_0`, `end_datetime_1`, `ressource_bloquee`, `evenement` (uuid de la fiche). `ressource_bloquee` vide est le cas normal. Le parent est relu en base depuis `evenement`.
- Champ en lecture seule `display_verification_du_creneau`, libellé « Déjà prévu », après `end_datetime`. `get_fieldsets` le retire si `verifier_creneau_en_direct` est décoché.

Zone (`zone_verification_creneau.html`) — les deux déclencheurs sont **indispensables**, le dire en commentaire : `DateTimeShortcuts.js` écrit la valeur sans émettre `change`, puis appelle `focus()`.

```html
<div id="verification-creneau" data-testid="event-verification-creneau" aria-live="polite"
     hx-get="{{ url_de_verification }}"
     hx-vals='{"evenement": "{{ evenement_pk }}"}'
     hx-trigger="load, change from:(#id_datetime_0, #id_datetime_1, #id_end_datetime_0, #id_end_datetime_1, #id_ressource_bloquee) delay:300ms, focusin changed from:(#id_datetime_0, #id_datetime_1, #id_end_datetime_0, #id_end_datetime_1) delay:300ms"
     hx-include="#id_datetime_0, #id_datetime_1, #id_end_datetime_0, #id_end_datetime_1, #id_ressource_bloquee"
     hx-target="this" hx-swap="innerHTML" hx-sync="this:replace"></div>
```

Textes du partial, selon `precision` :

| Précision | Occupé | Libre |
|---|---|---|
| `jour` | Déjà prévu ce jour-là | Rien d'autre de prévu ce jour-là |
| `a_partir_de` | Déjà prévu ce jour-là à partir de 20:00 | Rien d'autre de prévu ce jour-là à partir de 20:00 |
| `periode` | Déjà prévu sur cette période | Rien d'autre de prévu sur cette période |
| `creneau` | Ce créneau est déjà occupé | Rien d'autre de prévu sur ce créneau |

Fin avant le début : « La date de fin est avant la date de début. » Sans fenêtre : réponse vide.
Listes « Événements » et « Ressources », puis « Vous pouvez quand même enregistrer. » si c'est occupé.
Liens en `target="_blank" rel="noopener"`, avec « (nouvel onglet) » en texte masqué. Icônes `aria-hidden="true"`.

- [ ] **Écrire les tests** avec `client_connecte(admin_user, langue="fr")`, un client **par test** (`admin_client` redevient anonyme après le premier test `django_db`, piège 13.10). Chaque test vérifie d'abord `status_code == 200`.
  - `test_la_date_seule_montre_les_evenements_du_jour` : contient « Déjà prévu ce jour-là » et le nom.
  - `test_l_heure_retire_ce_qui_est_deja_fini` : événement 9 h-11 h absent avec un début à 20:00 ; événement 21 h-22 h présent.
  - `test_le_creneau_exact_retire_ce_qui_commence_apres` : 20:00-21:00, l'événement de 21 h-22 h est absent.
  - `test_une_ressource_surveillee_apparait_avec_la_personne`.
  - `test_la_ressource_choisie_dans_la_fiche_apparait` : `ressource_bloquee=<pk>`, liste vide.
  - `test_l_evenement_ouvert_ne_se_signale_pas_lui_meme`.
  - `test_une_date_illisible_rend_une_zone_vide` → 200, corps vide.
  - `test_une_ressource_bloquee_par_un_autre_evenement_apparait` : « bloqué par » et le nom de l'événement.
  - `test_une_fenetre_libre_le_dit` : les quatre textes « Rien d'autre de prévu… ».
  - `test_la_periode_va_jusqu_a_la_fin_du_dernier_jour`.
  - `test_une_fin_avant_le_debut_affiche_le_message`.
  - `test_les_noms_sont_echappes` : événement `<b>x</b>` et prénom `<i>y</i>`.
  - `test_un_utilisateur_non_admin_n_a_pas_acces` : compte connecté sans droit → 302 vers la connexion. Mutation : retirer `admin_view`.
  - `test_le_reglage_decoche_retire_la_zone` : la page d'ajout (`event/add/`) contient `event-verification-creneau` avec `configuration_modifiee(verifier_creneau_en_direct=True)`, pas avec `False`.
- [ ] **Les voir échouer**, **écrire la vue et les gabarits**, **les voir passer**
- [ ] **Regarder dans Chrome** (`https://lespass.tibillet.localhost/admin/BaseBillet/event/add/`) : la zone vide ne laisse pas de cadre gênant. Si le cadre « lecture seule » d'Unfold gêne, l'annuler par un style limité à cette zone.

### Tâche 5 : navigateur, CHANGELOG, documentation

**Fichiers :** `tests/e2e/test_admin_event_verification_creneau.py`, `CHANGELOG/<date>-verification-creneau-en-direct.md`, `CHANGELOG/images/…`, statut dans `INDEX.md`.

- [ ] **Test E2E** `test_la_zone_s_affine_a_chaque_saisie` (`login_as_admin`, marqueurs `e2e` et `admin`). Créer un événement le 15 du mois suivant, 9 h-11 h, au nom unique, et le supprimer en `finally` (« demain » sortirait de la grille le dernier jour du mois). Puis :
  1. cliquer sur « mois suivant », puis sur le 15, **dans la grille du calendrier** → le nom apparaît ;
  2. choisir « Midi » **dans la liste d'heures** → le nom disparaît ;
  3. taper `10:00` au clavier et sortir du champ → le nom revient ;
  4. remplir la fin (même jour, `10:30`) → « Ce créneau est déjà occupé ».
- [ ] **Mutation :** retirer `focusin` du gabarit → l'étape 1 échoue. Le remettre.
- [ ] **Lancer** l'E2E ciblé (skill `tibillet-test`, `ulimit` sur l'hôte et non dans le conteneur).
- [ ] **CHANGELOG** au format `djc`, « Migration : Oui », capture sans donnée personnelle.
- [ ] **Documentation** sur doc.tibillet.coop : préparer le texte, demander l'accord du mainteneur avant de publier.
- [ ] **Rapport final :** message de commit proposé, nombre de chaînes i18n nouvelles, ordre de déploiement (`migrate` avant le redémarrage).
