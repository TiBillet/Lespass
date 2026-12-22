# Objets archivés cachés dans les listes de l'admin / Archived objects hidden in admin lists

**Date :** 2026-12-22
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/creer-des-articles

## Résumé / Summary

**Quoi / What :** Dans l'admin, les listes des articles de caisse, fûts, tables, terminaux, bornes, applications de scan et financements participatifs n'affichent plus les objets archivés. Pour les voir, on choisit « Archivés » ou « Tous » dans le filtre « Archivé ». / In the admin, the lists of POS products, kegs, tables, terminals, kiosks, scan apps and crowdfunding projects no longer show archived objects. Pick "Archived" or "All" in the filter to see them.

**Pourquoi / Why :** Les listes des billets, adhésions et ressources fonctionnent déjà ainsi. / The ticket, membership and resource lists already work this way.

### Fichiers modifiés / Modified files

| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/filtres.py` | `ArchiveFilter` (champ `archive`, remplace `ProductArchiveFilter`, garde son libellé « Non archivés ») et `ArchivedFilter` (champ `archived`) |
| `Administration/admin/products.py` | Filtre ajouté aux fûts ; celui des articles de caisse vient du commit `b9a08b7f4` |
| `Administration/admin/laboutik.py` | Filtre sur les terminaux et les tables |
| `Administration/admin_tenant.py` | Filtre sur les applications de scan et les financements participatifs |
| `kiosk/admin.py` | Filtre sur les bornes |
| `TECH_DOC/SKILLS/unfold/SKILL.md` | Nouveau nom du filtre dans les exemples |
| `tests/pytest/test_admin_objets_archives_caches.py` | Nouveau : les 7 listes, le libellé par défaut, plus un contrôle de toutes les vues admin |

### Captures / Screenshots

![Le filtre « Archivé » de la liste des articles de caisse](images/2026-12-22-articles-de-caisse-archives-caches/01-filtre-archive.jpg)

---

## Comment tester (à la main) / Manual test

Pour chaque liste (articles de caisse, fûts, tables, terminaux, bornes, applications de scan, financements participatifs) :

1. Archiver un objet : il disparaît de la liste.
2. Ouvrir les filtres, choisir « Archivés », puis « Appliquer les filtres » : seuls les objets archivés sont affichés.
3. Choisir « Tous » : les objets actifs et archivés sont affichés.
