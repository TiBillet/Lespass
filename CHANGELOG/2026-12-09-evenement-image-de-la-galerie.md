# Événement sans image principale : la 1re image de la galerie la remplace / Event without main image: the first gallery image stands in

**Date :** 2026-12-09
**Migration :** Oui — `BaseBillet/migrations/0252_carrousel_variations_comme_event.py` (AlterField, aucun SQL).
Après `migrate_schemas`, créer les fichiers des nouvelles variations pour les images de galerie déjà en base :
`poetry run python manage.py all_tenants_command --no-public rendervariations BaseBillet.Carrousel.img -i`
(`--no-public` est obligatoire et doit venir en premier : le schéma public n’a pas de table Carrousel. `-i` ignore une image dont le fichier source manque ; sans `--replace`, les fichiers existants ne sont pas réécrits.)

## Resume / Summary
**Quoi / What :** un événement sans image principale prend la première image de sa galerie (`Event.carrousel`, plus petit poids `order`) partout : page de l'événement, cartes de l'agenda, carte de partage (og:image, twitter:image), JSON-LD, publications Mastodon / Instagram / Mobilizon, newsletter, API v2, e-mail de réservation, panier, produit Stripe, bloc LISTE du skin classic, carte du réseau (SEO). Ordre de repli : image de l'événement → 1re image de la galerie → image du lieu → image de la configuration. Les images de galerie reçoivent les mêmes variations que l'image d'un événement (`thumbnail`, `crop_hdr`, `crop`, `social_card`).
/ An event without a main image uses its first gallery image everywhere. Fallback order: event image → first gallery image → venue image → config image. Gallery images get the same variations as event images.

**Pourquoi / Why :** beaucoup d'organisateurs remplissent la galerie mais pas l'image principale. L'événement s'affichait alors avec l'image du lieu ou de la configuration, et se partageait sans son visuel.
/ Many organisers fill the gallery but not the main image; the event then showed a generic image.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py` | `Carrousel.img` : 4 variations en plus · `Event.image_de_l_evenement_ou_de_sa_galerie()` · `get_img()` et `get_social_card()` passent par elle · `LigneArticle.img()` aussi · `vider_le_cache_des_images_des_evenements()` + signaux `m2m_changed` (galerie) et `post_save`/`pre_delete` (Carrousel) |
| `BaseBillet/migrations/0252_carrousel_variations_comme_event.py` | AlterField des variations (no-op SQL) |
| `BaseBillet/tasks.py` | E-mail de réservation : image de l'événement ou de sa galerie |
| `BaseBillet/templates/htmx/components/panier_item.html` | Vignette du panier : image de l'événement ou de sa galerie |
| `pages/templates/pages/classic/partials/bloc_liste.html` | Bloc LISTE (événements) : image de l'événement ou de sa galerie |
| `seo/services.py` | `get_events_for_tenants` : `COALESCE` sur la 1re image de la galerie (carte du réseau) |
| `newsletter/collecte.py` | Commentaire mis à jour (Carrousel a `crop_hdr`) |
| `tests/pytest/test_evenement_image_de_la_galerie.py` | 5 tests (ordre, priorité de l'image principale, social card, cache, carte du réseau) |

---

## Comment tester (a la main) / Manual test

### Test 1 — page de l'événement et partage
1. Admin → un événement **sans** image principale → onglet galerie : ajouter deux images, donner un poids (`order`) plus petit à la seconde.
2. Ouvrir la page publique de l'événement : l'en-tête affiche l'image de plus petit poids.
3. Code source : `og:image` et `twitter:image` pointent vers `…/<image>.social_card.<ext>` ; l'URL répond 200 (1200×630).
4. Agenda : la carte de l'événement affiche la même image.

### Test 2 — l'image principale reste prioritaire
1. Ajouter une image principale à l'événement du test 1.
2. Page, agenda et og:image affichent l'image principale, plus la galerie.

### Test 3 — réseaux sociaux
1. Événement du test 1 (sans image principale), compte Mastodon ou Instagram connecté, sans image de remplacement.
2. Aperçu dans l'onglet réseaux sociaux : la 1re image de la galerie. À la publication, elle n'apparaît qu'une fois (dédoublonnage par empreinte).

### Test 4 — images de galerie déjà en base (déploiement)
1. Avant `rendervariations`, une ancienne image de galerie n'a pas de fichier `.social_card.*` : og:image renverrait un 404.
2. Lancer `all_tenants_command --no-public rendervariations BaseBillet.Carrousel.img -i`, puis vérifier que `…/<image>.social_card.<ext>` répond 200.

### Verifs DB / Playwright
- `docker exec lespass_django poetry run pytest tests/pytest/test_evenement_image_de_la_galerie.py -q`
- Shell : `Event.objects.get(slug=...).get_img().name` → chemin de l'image de galerie.
