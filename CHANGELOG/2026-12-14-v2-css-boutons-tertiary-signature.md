# V2.css : deux règles de bouton cassées / V2.css: two broken button rules

**Date :** 2026-12-14
**Migration :** Non

## Resume / Summary
**Quoi / What :** Dans `pages/static/V2/css/V2.css`, la règle `.btn--tertiary` reprend sa couleur de texte (un commentaire non fermé la désactivait), et le sélecteur orphelin `.btn--signature:active:not(:disabled),` est retiré (il se collait à la règle `.icon-btn`). / In `V2.css`, `.btn--tertiary` gets its text colour back (an unclosed comment disabled it), and the dangling `.btn--signature:active` selector, which was glued to `.icon-btn`, is removed.
**Pourquoi / Why :** Deux erreurs de syntaxe CSS silencieuses. Aucun changement visible attendu : le texte des boutons tertiaires était déjà encre par héritage, et aucun gabarit n'utilise `.btn--signature`. / Two silent CSS syntax errors; no visible change expected.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `pages/static/V2/css/V2.css` | `.btn--tertiary` : commentaire fermé, `color: var(--color-text)` ; suppression du sélecteur orphelin `.btn--signature:active` et de son commentaire périmé (« liseré dégradé ») |
| `TECH_DOC/SKILLS/tibillet-ui/references/ecarts-da-code.md`, `composants.md` | Les deux bugs retirés de la liste des écarts |

---

## Comment tester (a la main) / Manual test

### Test 1 — boutons tertiaires inchangés
1. Ouvrir `https://lespass.tibillet.localhost/event/` en admin.
2. « Ajouter un événement » et les « En savoir plus » des cartes : texte encre sur ambre clair, survol ambre plus pâle.
3. `https://lespass.tibillet.localhost/my_account/` → « Mes responsabilités » → « Initier un paiement » : même rendu.

Vérifié le 2026-12-14 dans Chrome (styles calculés avant / après) : 69 boutons tertiaires sur l'agenda, `rgb(23,20,26)` sur `rgb(251,217,156)`, survol sur `rgb(253,236,206)`, identiques avant et après.

### Test 2 — boutons icônes inchangés
1. Sur l'agenda, les boutons icônes de la barre utilisateur et des cartes : même taille, même bordure.

Vérifié : 64 `.icon-btn`, styles calculés identiques avant et après.
