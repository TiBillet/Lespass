# CHANTIER 03 — Mails immédiats de l'équipe

> **Statut :** validé par le mainteneur et codé le 2026-12-23.
> Fiche : [`CHANGELOG/2026-12-23-mails-immediats.md`](../../../CHANGELOG/2026-12-23-mails-immediats.md)

## 1. But

Le récap du matin prévient le lendemain. Pour certaines choses, l'équipe veut le savoir tout
de suite. Le récap ne change pas : il montre toujours tout, le lendemain.

## 2. Les quatre cases

Singleton `comptabilite.ConfigurationDesRapports`, page admin « Envoi des rapports ».

| Champ | Défaut | Quand le mail part |
|---|---|---|
| `notifier_les_propositions_d_evenement` | coché | Le public envoie l'assistant de l'agenda, connecté ou anonyme. Un mail par envoi, même avec plusieurs évènements. |
| `notifier_les_adhesions` | décoché | Une nouvelle adhésion est payée en ligne (ou gratuite). |
| `notifier_les_reservations` | décoché | Une réservation de billets est confirmée : payée, ou gratuite avec e-mail vérifié. |
| `notifier_les_contributions` | décoché | Une contribution à un projet (`crowds`) est payée en ligne. |

## 3. Décisions

- **Destinataires (mainteneur) :** la liste de la page, et elle seule. Liste vide : aucun mail,
  aucun repli sur les admins. Écarté : écrire aux admins du lieu quand la liste est vide.
- **En ligne seulement :** ce que l'équipe saisit elle-même (caisse, admin, contribution
  « indiquée comme payée ») n'envoie rien.
- **Pas de mail pour un renouvellement automatique.** On le reconnaît à la source du paiement
  (`Paiement_stripe.INVOICE`), pas aux lignes déjà payées : une ancienne adhésion peut n'en
  avoir aucune.
- **Billets seulement :** les réservations de ressources ne sont pas concernées.
- **Mails existants inchangés :** demande d'adhésion ou de ressource à valider, participation
  à un projet, demande de badge. Ils partent toujours aux admins du lieu.

## 4. Où c'est branché

La case est lue par l'appelant, avant de demander la tâche : une case décochée ne demande
aucune tâche Celery.

| Mail | Demandé par | Garde contre les doublons |
|---|---|---|
| Proposition | `EventWizard.step2_event` (`BaseBillet/views.py`) | un appel par envoi |
| Adhésion | `trigger_A` → `demander_le_mail_immediat_d_une_nouvelle_adhesion` (`BaseBillet/triggers.py`) | la ligne ne passe « payée » qu'une fois |
| Réservation | `reservation_paid` (`BaseBillet/signals.py`) | ancien statut : créée, non payée ou e-mail à vérifier |
| Contribution | `contribution_stripe_return` (`crowds/views.py`) et webhook Stripe (`ApiBillet/views.py`) | seul le premier qui la passe « payée » |

Les tâches et l'envoi sont dans `BaseBillet/tasks.py` (`notifier_*`,
`envoyer_une_notification_aux_destinataires`). Gabarit : `emails/notification_equipe.html`.

## 5. Tests

`tests/pytest/test_mails_immediats.py`
