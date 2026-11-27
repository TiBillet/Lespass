# La newsletter passe dans la section « Réseau » du menu / Newsletter moves to the "Réseau" menu section

**Date :** 2026-11-27
**Migration :** Non

## Résumé / Summary
**Quoi / What :** Le module Newsletter est rangé dans le domaine « Réseau » (`lerezo`) de la barre latérale et du tableau de bord, et non plus dans « Espace en ligne » (`lespass`). Les deux sous-titres de domaine sont mis à jour.
/ The Newsletter module is grouped under the "Réseau" domain of the sidebar and dashboard instead of "Espace en ligne". Both domain subtitles are updated.

**Pourquoi / Why :** La newsletter est de la communication qui sort du lieu. Elle rejoint les futurs réseaux sociaux dans le domaine Réseau.
/ The newsletter is outgoing communication. It sits with the upcoming social networks in the Network domain.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/dashboard.py` | `MODULE_FIELDS["module_newsletter"]["domaine"]` passe à `lerezo` ; sous-titres de `lespass` et `lerezo` ; commentaire de `dashboard_callback` |
| `tests/pytest/test_module_newsletter_activation.py` | Le test de rangement affirme maintenant le domaine « Réseau » ; docstrings corrigées |

Textes traduisibles modifiés : les deux sous-titres de domaine (`DOMAINES["lespass"]` et `DOMAINES["lerezo"]`). Le workflow i18n est à lancer.

---

## Comment tester (à la main) / Manual test
### Test 1 — la sidebar
1. Se connecter à l'admin d'un lieu, module Newsletter actif.
2. Ouvrir la barre latérale.
3. Le lien « Newsletter » est dans la section « Réseau », plus dans « Espace en ligne ».

### Test 2 — le tableau de bord
1. Ouvrir le tableau de bord de l'admin.
2. La carte « Newsletter » est dans le bloc « Réseau ».
3. Le sous-titre de « Espace en ligne » ne cite plus la newsletter ; celui de « Réseau » parle d'annoncer les événements.
