<p align="center"><img src="custom_components/borne_huawei/brand/icon.png" alt="Icône Borne Huawei" width="128"></p>

# Borne Huawei pour Home Assistant

Pilote une borne de recharge Huawei SCharger depuis Home Assistant, à travers le cloud FusionSolar : mode de charge, démarrage et arrêt, verrouillage du câble, et modification des plannings en heure locale. Une carte de tableau de bord est fournie.

Projet non officiel, sans lien avec Huawei. Les accès cloud utilisés ne sont pas documentés et peuvent changer.

## Installation

1. **Paramètres > Marketplace > Ajouter depuis un lien**, puis l'adresse de ce dépôt.
2. Redémarrer Home Assistant si c'est demandé.
3. **Paramètres > Appareils et services > Ajouter une intégration > Borne Huawei**. Le serveur se lit au début de l'adresse du portail FusionSolar une fois connecté (par exemple `uni002eu5`).
4. Ajouter la carte « Borne de recharge » au tableau de bord (`type: custom:borne-huawei-card`).

Pour que la carte montre la phase la plus chargée quand la charge patiente, ajoute les capteurs de puissance de ton compteur :

    type: custom:borne-huawei-card
    phases:
      - sensor.puissance_phase_a
      - sensor.puissance_phase_b
      - sensor.puissance_phase_c

## Ce qu'il faut savoir

- **Plannings.** Le cloud remplace toute la liste à chaque écriture. L'intégration lit deux fois, garde une copie, écrit, relit, et remet l'ancienne liste si le résultat diffère. Les 20 dernières copies sont conservées.
- **Changement d'heure.** Huawei stocke les heures en UTC. Quand l'heure change, la carte signale le décalage et propose de le corriger. Rien n'est modifié tout seul.
- **Créneaux limités à certains jours.** Ils sont conservés, mais le choix des jours se fait dans l'app FusionSolar.
- **Puissance maximale.** Elle est en lecture seule : sur une borne, la baisser a effacé les plannings.
- **Captcha.** Si FusionSolar en demande un, Home Assistant affiche l'image et attend la saisie. Elle n'est envoyée à aucun service tiers.

## Développement

`custom_components/borne_huawei/` : `api.py` (cloud), `plans.py` (conversion et contrôle des plannings), `coordinator.py` (lecture et écritures), `www/carte.js` (carte).

Les tests utilisent un faux cloud, sans aucun compte réel :

    pip install pytest-homeassistant-custom-component home-assistant-frontend
    pytest

## Origine et licence

Dérivé de [FusionSolarPlus](https://github.com/JortvanSchijndel/FusionSolarPlus) de Jort van Schijndel, de [son fork](https://github.com/Matthias2703/FusionSolarPlus) par Matthias2703 pour le pilotage de la borne, et de FusionSolarPy de Johannes Griss. Licence GPL v3.
