# Lot 5 — le jeu de test jamais regardé

*26 décembre 2026. 20 mails, 18 PDF, 15 bons de commande, tous en jeu `test`.*

## Pourquoi

Un jeu de test mesure la **généralisation** : ce que Dibou sait faire sur des cas qu'il n'a pas servi à corriger. Les jeux `test` des lots 3 et 4 ont été lus dans les rapports, puis utilisés pour corriger les quatre yeux. Ils ne mesurent plus cela. Le lot 5 prend le relais.

## Règles

1. **Ne pas lire** `facture_pdf/src/pieges_lot5.py`, `facture_pdf/data/lot5_verite.json`, ni les PDF et mails du lot 5, avant le run final. Même consigne pour un assistant qui code dans ce dépôt.
2. Régler Dibou sur `dev` et sur les lots 1 à 4, **sans** charger le lot 5.
3. Charger le lot 5 une fois le prompt, les gardes et les quatre yeux figés (commit), puis lancer **un** run.
4. Un cas raté lu dans le rapport est « brûlé » : le corriger est utile, mais la mesure suivante demande un nouveau lot.

## Utilisation

```powershell
# Génération (après generate_lot4.py) : n'affiche que des comptes
python facture_pdf/generate_lot5.py

# Chargement, juste avant le run final
python odoo/scripts/seed_bons_commande.py --lot 5
python odoo/scripts/seed_managers.py
python odoo/scripts/send_factures_mail.py --lot 5
python odoo/scripts/check_env.py
```

Sans `--lot 5`, rien n'est chargé : ni `setup_env.py`, ni `send_factures_mail.py --all`, ni l'import des BC par défaut.

Dans le rapport, le lot 5 a sa propre ligne, `lot_5_test`. Il est noté seulement s'il est dans le run, et masqué par `--masquer-test`. Les hypothèses H2 et H5 restent mesurées sur les lots 3 et 4, comme fixé avant les runs.

## Limites

- 20 mails : un seul cas vaut 5 points. Lire le score comme un ordre de grandeur.
- Mêmes fournisseurs et mêmes 20 mises en page que les lots 1 à 4 : le lot 5 teste de nouveaux scénarios, pas de nouveaux formats de PDF.
- Le lot a été écrit après les corrections des quatre yeux et de la référence, par le même assistant. Aucun score de l'agent, de la référence ou des quatre yeux n'a été mesuré dessus ; seule la cohérence de la vérité a été contrôlée.
