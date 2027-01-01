# Page proposée : « Choisir un appareil compatible avec Laboutik »

> **Publié le 2027-01-01, dans une version réécrite plus simplement : les pages en ligne font foi.**
> Le texte ci-dessous est la proposition d'origine.

> **Non publié, non envoyé.** Ce texte met à jour la page existante
> `choisir-un-appareil-compatible-avec-laboutik` (doc.tibillet.coop). Le slug et le titre ne
> changent pas. Preuves de chaque case : `DOC-07-inventaire-et-corrections.md`.
>
> **À publier avec la mise en production du chantier 07**, pas avant : le partage d'une
> imprimante intégrée et le réseau local n'existent pas encore en ligne.
>
> Le brouillon n'a pas pu être enregistré dans EmDash : doc.tibillet.coop répondait 403 à ce
> poste le 2027-01-01.
>
> Trois changements dans la page en ligne :
> 1. remplacer le troisième paragraphe (« Sans NFC… ») par le bloc A, qui contient le tableau ;
> 2. remplacer la phrase sous les photos Sunmi (« Ces terminaux sont faits pour… ») par le bloc B ;
> 3. ajouter le bloc C juste avant « Coût et achat du matériel ».
>
> Tout le reste (photos, prix, achat) reste tel quel.

---

## Bloc A — après « Il n'y a pas d'application pour iPhone. »

Sans NFC, l'application se lance quand même (**Lancer quand même**) : la caisse fonctionne, mais sans paiement par carte TiBillet ni check carte.

## Ce que chaque appareil sait faire

| Fonction | Navigateur | Téléphone ou tablette Android | Terminal Sunmi | Raspberry Pi (à fabriquer) |
|---|---|---|---|---|
| Ouvrir la caisse | Oui, pour un ou une admin du lieu | Oui, avec l'application LaBoutik | Oui, avec l'application LaBoutik | Oui, après une installation technique |
| Relier l'appareil avec un code PIN | Non, on se connecte à l'administration | Oui | Oui | Oui |
| Lire les cartes NFC | Non | Oui, si l'appareil a le NFC | Oui : V2S, D3 Mini et V3 Mix | Oui, avec un lecteur RC522 |
| Ticket de vente sur une imprimante Sunmi Cloud | Non | Oui | Oui | Oui |
| Ticket de vente sur l'imprimante intégrée d'un terminal Sunmi | Non | Oui, sur celle d'un terminal Sunmi du lieu | Oui, sur la sienne ou sur celle d'un autre | Oui, sur celle d'un terminal Sunmi du lieu |
| Ticket de vente sur une imprimante du réseau local | Non | Oui, avec la prochaine version de l'application | Oui, avec la prochaine version de l'application | Non |
| Envoyer les commandes des tables à l'imprimante de la cuisine ou du bar | Oui, sauf sur une imprimante du réseau local | Oui | Oui | Oui, sauf sur une imprimante du réseau local |
| Borne de recharge avec un TPE Stripe | Non | À confirmer avec l'équipe | À confirmer avec l'équipe | À confirmer avec l'équipe |
| Scanner les billets | Oui, sans caméra, depuis l'administration | Oui, avec l'application de Scan | Oui, avec l'application de Scan | Non |
| Tireuse connectée | Non | Non | Non | Oui |

**Imprimante du réseau local** : une imprimante Epson ou compatible (ESC/POS), ou une imprimante Sunmi, branchée sur le réseau du lieu. Elle demande la **prochaine version de l'application Android LaBoutik**. L'appareil doit être sur le même réseau que l'imprimante.

**Navigateur** : un ticket de vente sort sur l'imprimante de l'appareil appairé. Un navigateur n'est pas un appareil appairé : il n'imprime donc pas de ticket de vente. Les commandes des tables, elles, sortent sur l'imprimante réglée pour la cuisine ou le bar.

**Carte bancaire à la caisse** : sur tous les appareils, le paiement se fait sur votre propre TPE. La caisse note seulement le moyen de paiement. Seule la borne de recharge envoie le montant à un TPE Stripe.

**Afficheur client et tiroir-caisse** : TiBillet n'affiche rien sur l'écran client des terminaux Sunmi et n'ouvre pas le tiroir-caisse.

## Comment choisir

- **Pour essayer** : un navigateur suffit, ou un téléphone Android que vous avez déjà.
- **Pour encaisser avec des cartes TiBillet** : un appareil Android avec le NFC.
- **Pour encaisser et imprimer sans rien brancher** : un terminal Sunmi, avec son imprimante intégrée.
- **Pour une cuisine ou un bar** : ajoutez une imprimante Sunmi Cloud. Elle marche avec tous les appareils.
- **Pour fabriquer votre caisse, ou équiper une tireuse** : un Raspberry Pi. Il faut savoir bricoler et taper quelques commandes.

Pour régler une imprimante, voir [Imprimer un ticket](/docs/imprimer-un-ticket). Pour une borne, voir [Le mode Kiosk](/docs/le-mode-kiosk-un-tpe-stripe-pour-les-recharges-federee). Pour les billets, voir [Application de Scan](/docs/application-de-scan-telecharger-appairer-scanner) et [Scanner les billets dans l'administration](/docs/scanner-les-billets-dans-l-administration).

## Bloc B — sous la photo du V3 Mix

Ces terminaux sont faits pour un usage intensif. Ils ont le NFC et une imprimante thermique. Pour l'imprimante, voir [Imprimer un ticket](/docs/imprimer-un-ticket).

## Bloc C — avant « Coût et achat du matériel »

## Fabriquer sa caisse avec un Raspberry Pi

Les plans sont publics. La caisse se compose d'un Raspberry Pi (testé sur un Pi 3B+), d'un écran tactile de 7 ou 10 pouces, d'un lecteur NFC RC522 et d'un boîtier en contreplaqué de 5 mm découpé au laser.

- **Boîtier** : [plans de découpe pour l'écran 7 pouces](https://github.com/TiBillet/DIY-point-of-sale-hardware/tree/main/7Pouces/7PoucesFixationArriere) et [pour l'écran 10 pouces](https://github.com/TiBillet/DIY-point-of-sale-hardware/tree/main/10Pouces).
- **Pièces à imprimer en 3D** : [support du Raspberry Pi et entretoises](https://github.com/TiBillet/DIY-point-of-sale-hardware/tree/main/3D-print-accessories).
- **Liste du matériel et montage** : [le guide pas à pas](https://tibillet.github.io/documentation_v2/docs/install/Raspberry%20Box/Hardware/Goal), en anglais.
- **Branchement du lecteur NFC** : [le tableau et les photos](https://tibillet.github.io/documentation_v2/docs/install/Raspberry%20Box/Hardware/wiring), en anglais. Débranchez le Raspberry Pi avant de câbler.
- **Installation du logiciel** : [le guide technique](https://github.com/TiBillet/Lespass/blob/main/kiosk/README.md#5-installation-sur-un-raspberry-pi). La caisse et la borne s'installent de la même façon. N'utilisez pas la partie logiciel du guide en anglais : elle concerne l'ancienne caisse. Pour le lecteur NFC, suivez le tableau de branchement ci-dessus, pas celui du guide technique.

**Pour une tireuse connectée** : [le guide d'installation](https://github.com/TiBillet/Lespass/blob/main/controlvanne/Pi/README.md) donne le matériel et les broches. Il n'existe pas encore de plan de boîtier pour la tireuse.
