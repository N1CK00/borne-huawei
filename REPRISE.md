# Notes de reprise

État au 23 décembre 2026, version 1.1.1.

## Vérifié sur une vraie borne

SCharger-22KT-S0, firmware V100R023C10SPC231, avec SDongle et sans EMMA, Home Assistant 2026.12.3 :

- connexion, lecture de l'état et de l'historique des charges ;
- modification d'un créneau et restauration (environ 6 s chacune), relues directement chez Huawei ;
- carte affichée sur le tableau de bord.

Les changements de mode « programmé / surplus solaire » ont été vérifiés sur cette borne avec le fork d'origine, qui envoie les mêmes requêtes. Ils ne l'ont pas encore été séparément avec cette version.

## À éclaircir

- **« Immédiat » puis « Programmé ».** Réactiver le planning n'arrête pas une charge déjà lancée (constaté : 8 kW sur le réseau dans le créneau solaire). « Arrêter » la coupe aussitôt et la borne passe en attente de soleil. Depuis la 1.1.1, « Programmé » envoie cet arrêt dans un créneau solaire ; à vérifier sur la borne.
- « Démarrer » pendant un planning force la charge à pleine puissance, sans désactiver le planning. À signaler dans la carte.
- « Surplus solaire » choisi pendant une charge immédiate : comportement non vérifié.
- « Attendre le planning » : jamais essayé sur la borne.
- Verrouillage du câble et puissance dynamique : lecture vérifiée, écriture jamais essayée.
- Captcha et changement d'heure : testés seulement sur le faux cloud. Changement d'heure réel à surveiller le 28 mars 2027.

## Idées

- Choisir les jours d'un créneau : l'ordre des bits de `repeatPeriod` est inconnu (127 = tous les jours). Le relever en créant un créneau d'un seul jour dans l'app.
- Publier des versions GitHub, pour que la Marketplace affiche un numéro plutôt qu'un identifiant de commit.
- Ajouter une icône.

## Rappels techniques

- Le cloud remplace toute la liste des plannings à chaque écriture, heures en UTC.
- `chargeMode` : 0 = normale, 1 = solaire. Signal 20002 : 0 = normale, 1 = solaire.
- Ne pas écrire le signal 20001 (puissance maximale) : cela peut effacer les plannings.
- Mise à jour : pousser sur `main`, actualiser le dépôt dans la Marketplace, installer, redémarrer.
- Les tests demandent Python 3.14.
