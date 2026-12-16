# Coquilles et libellés de l'admin / Admin typos and labels

**Date :** 2026-12-16
**Migration :** Oui — `BaseBillet/migrations/0259_libelles_reservation_mail_et_aide_tarif_adherent.py` (libellés et texte d'aide seulement, aucun SQL : `sqlmigrate` affiche `(no-op)`). `manage.py migrate_schemas BaseBillet`
**Documentation :** https://doc.tibillet.coop/docs/creer-un-billet-de-a-a-z

## Resume / Summary
**Quoi / What :** Coquilles corrigées (« Utilisateur·ice·s sans adhésion », « Dans le futur »). Libellés en français pour le compte Stripe de la configuration et pour les trois cases e-mail d'une réservation. L'aide du champ « Abonnements requis » d'un tarif dit enfin la vérité : le tarif est affiché pour tout le monde, mais seul·e un·e adhérent·e connecté·e peut le choisir. Le bouton et le QR code « Télécharger l'application de scan » pointent à nouveau vers le partage Nextcloud de Code Commun, qui reçoit chaque nouvel APK.
/ Typos fixed, French labels for the Stripe account field and the three e-mail flags of a booking, a correct help text for the "required memberships" field of a rate, and the Scan app download link back to the Code Commun Nextcloud share.

**Pourquoi / Why :** Ces libellés étaient faux, en anglais, ou mal écrits. L'aide des abonnements requis disait le tarif invisible, alors qu'il est affiché et bloqué. Le lien de téléchargement visait l'APK 1.1.2, figé sur une release GitHub.
/ These labels were wrong, untranslated or misspelled.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin_tenant.py` | « Dans le futer » → « Dans le futur » (filtre de date des évènements) |
| `locale/fr/LC_MESSAGES/django.po` | msgstr « Ulisateur·ice·s sans adhésions » → « Utilisateur·ice·s sans adhésion » |
| `BaseBillet/models.py` | `Configuration.onboard_stripe.short_description` = « Compte Stripe » ; `verbose_name` sur `Reservation.to_mail`, `mail_send`, `mail_error` ; nouveau `help_text` de `Price.adhesions_obligatoires` |
| `BaseBillet/migrations/0259_...py` | Migration sans SQL (libellés et aide) |
| `Administration/templates/admin/scanapp/list_before.html` | Lien APK → `https://nuage.codecommun.coop/s/zaG9wqHBfjaqj38` |
| `scan-app/README.md` | Étape 10 de la release : déposer l'APK sur le partage Nextcloud, sans changer le lien |

### Captures / Screenshots
Pas de capture : la session Chrome n'était pas connectée à l'admin. Libellés vérifiés par `label_for_field` et `_meta.get_field(...).verbose_name` en français.

### Documentation

Dans « Créer un billet de A à Z », la puce **Abonnements requis** dit maintenant que le tarif reste affiché pour tout le monde, et qu'il ne peut être choisi que par une personne connectée qui a l'adhésion ou l'a mise dans son panier. L'introduction de « Créer une adhésion obligatoire » dit la même chose.
/ The "Abonnements requis" bullet and the intro of the mandatory membership page now say the rate stays visible to everyone, but only members can pick it.

Pages touchées : https://doc.tibillet.coop/docs/creer-un-billet-de-a-a-z et https://doc.tibillet.coop/docs/creer-une-adhesion-obligatoire

---

## Comment tester (a la main) / Manual test

Avant : `compilemessages` (mainteneur), puis relancer le serveur.

1. **Adhésions** : en haut de la liste des adhésions, l'encart affiche « Utilisateur·ice·s sans adhésion ».
2. **Évènements** : dans le filtre « Date de l'évènement », le premier choix est « Dans le futur ».
3. **Paramètres > Stripe** : le champ en lecture seule s'appelle « Compte Stripe » (plus « Onboard stripe »).
4. **Une réservation existante** : les cases s'appellent « Envoi des billets par e-mail », « E-mail envoyé », « E-mail en erreur ».
5. **Un produit de billetterie > un tarif** : sous « Abonnements requis », l'aide dit que le tarif reste affiché pour tout le monde.
6. **Scan App** : le bouton et le QR code ouvrent `https://nuage.codecommun.coop/s/zaG9wqHBfjaqj38`.

### Verifs DB / Playwright
```bash
docker exec lespass_django poetry run python manage.py sqlmigrate BaseBillet 0259   # doit afficher (no-op)
```
