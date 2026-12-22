# « Ouvrir la caisse » dans le menu du lieu / "Open the POS" in the venue menu

**Date :** 2026-12-22
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/ouvrir-la-caisse

## Résumé / Summary

**Quoi / What :** Dans l'admin, le menu sous le nom du lieu (en haut à gauche) propose « Ouvrir la caisse », juste sous « Voir mon site ». La caisse s'ouvre dans un nouvel onglet. / In the admin, the menu under the venue name (top left) now offers "Open the POS", right below "View my site". It opens in a new tab.

**Pourquoi / Why :** Ouvrir la caisse depuis n'importe quelle page de l'admin, sans passer par la page du module. / Open the POS from any admin page, without going through the module page.

L'entrée apparaît seulement si le module « Caisse & Restaurant » est actif et si le lieu n'utilise pas l'ancien moteur de monnaie. / The entry only shows when the POS module is on and the venue is not on the old currency engine.

### Fichiers modifiés / Modified files

| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/dashboard.py` | Nouvelle fonction `menu_du_lieu()` : construit les entrées du menu |
| `Administration/admin_tenant.py` | Import de `menu_du_lieu` |
| `TiBillet/settings.py` | `SITE_DROPDOWN` pointe vers `menu_du_lieu()` au lieu d'une liste fixe |
| `tests/pytest/test_admin_menu_du_lieu.py` | Nouveau : module actif, module éteint, lieu legacy, nouvel onglet |
| `tests/pytest/test_admin_tableau_de_bord.py` | Le test d'ordre du menu accepte la nouvelle entrée |

### Captures / Screenshots

![Le menu du lieu avec « Ouvrir la caisse »](images/2026-12-22-ouvrir-la-caisse-menu-du-lieu/01-menu-du-lieu.jpg)

### Documentation

La page explique un nouveau raccourci : cliquer sur le nom du lieu, en haut à gauche de l'administration, puis sur « Ouvrir la caisse ».
/ The page explains a new shortcut: click the venue name, top left of the admin, then "Open the POS".

---

## Comment tester (à la main) / Manual test

### Test 1 — module actif
1. Aller sur `/admin/`, cliquer sur le nom du lieu en haut à gauche.
2. « Ouvrir la caisse » est juste sous « Voir mon site ».
3. Cliquer : la caisse s'ouvre dans un nouvel onglet, l'admin reste ouverte.

### Test 2 — module éteint
1. Dans « Modules », désactiver « Caisse & Restaurant ».
2. Rouvrir le menu du lieu : l'entrée a disparu.

### Tests automatiques
`make test ARGS="tests/pytest/test_admin_menu_du_lieu.py"`
