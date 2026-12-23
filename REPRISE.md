# Notes de reprise

État au 23 décembre 2026, version 1.3.0.

## Vérifié sur une vraie borne

SCharger-22KT-S0, firmware V100R023C10SPC231, avec SDongle et sans EMMA, Home Assistant 2026.12.3 :

- connexion, lecture de l'état et de l'historique des charges ;
- modification d'un créneau et restauration (environ 6 s chacune), relues directement chez Huawei ;
- carte affichée sur le tableau de bord.

Les changements de mode « programmé / surplus solaire » ont été vérifiés sur cette borne avec le fork d'origine, qui envoie les mêmes requêtes. Ils ne l'ont pas encore été séparément avec cette version.

## Comportement de la borne (relevé le 23 décembre 2026, voiture branchée)

- « Surplus solaire » : la borne reste « en veille ». La commande démarrer la passe « en attente de soleil » sans forcer la charge.
- « Immédiat » : part seule si la borne était en attente ; sinon il faut la démarrer.
- Réactiver le planning n'arrête pas une charge immédiate ; la commande arrêter la coupe et la borne attend le soleil. Vérifié avec la 1.1.1, en une dizaine de secondes.
- Depuis la 1.2.0, choisir un mode envoie ces commandes automatiquement.

- « Démarrage » qui dure à 0 kW : la puissance dynamique bloque la charge si une phase n'a plus 6 A de libre. Constaté avec une pompe à chaleur monophasée d'environ 2 kW ; la charge est partie dès que la limite a été relevée dans l'app FusionSolar. La carte l'explique (option `phases` : la liste des capteurs de puissance par phase, en W).

- Limite par phase de la puissance dynamique : signal 20012 de la borne (« Courant nominal du disjoncteur principal »). Lue et surveillée, jamais écrite. Elle a été trouvée à 16 A au lieu de 25 A le 23 décembre 2026, cause inconnue ; passer d'« Immédiat » à « Programmé » ne la modifie pas (vérifié).

## À éclaircir

- « Attendre le planning » : jamais essayé sur la borne.
- « Démarrer » pendant un planning : effet non isolé, le bouton est donc grisé dans la carte.
- La charge solaire après un passage en « Solaire » reste à observer avec du soleil.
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

## Recharge intelligente (automatisations Home Assistant, hors intégration)

Créée le 23.12.2026, directement dans Home Assistant (pas dans ce dépôt) : `recharge_intelligente_nuit` et `recharge_intelligente_matin`.

- Les plannings Huawei ne changent pas (nuit normale, journée solaire). L'automatisation choisit seulement entre les modes `scheduled` et `pv_surplus`. Si Home Assistant est arrêté avant d'avoir changé le mode, la borne suit donc son planning.
- Nuit (21:50 à 07:55) : batterie au moins 3 % sous la cible = `scheduled` ; cible atteinte = `pv_surplus`. À 08:02, retour à `scheduled`.
- Cible : minimum du matin. Vendredi et samedi soir, de mars à octobre, si la couverture nuageuse moyenne du lendemain (10 h à 16 h, `weather`) est sous 50 % : 25 %. « Plus de batterie demain » la remplace et relève au besoin la limite de la voiture, remise à 80 % ensuite.
- Mode Immédiat : jamais touché. Batterie inconnue : `scheduled`.
- Reste à vérifier en vrai : départ à 22:01, arrêt à la cible, retour du matin.
