# Dibou dans Slack

Dibou envoie ses brouillons dans un canal privé, 10 à la fois ; « liste » envoie la suite. L'équipe clique sur **Valider** (comptabilise), **Refuser** (annule) ou **Pourquoi ?**. Une question dans le fil d'une pièce porte sur cette pièce ; ailleurs, elle est générale. La discussion ne peut rien exécuter. Sans compte de validation (étape 6), Valider et Refuser ne font rien.

![Question posée dans le fil d'une pièce](captures/slack_question_sur_une_piece.png)

## Protections

- Seuls les comptes de `SLACK_UTILISATEURS_AUTORISES`, dans le canal `SLACK_CANAL`, peuvent décider ou questionner.
- La décision passe par le compte Odoo `valideur_slack`, jamais par celui de Dibou. Le code l'empêche de payer et de modifier un IBAN ou un bon de commande.
- Slack reçoit : type, fournisseur, numéro, montant, raison, proposition de Dibou, lien Odoo (valable sur ce poste seulement), auteur et date de la décision, réponses de Dibou et, avec « Pourquoi ? », les preuves des critères. Jamais de PDF ; toute ligne qui ressemble à un IBAN est masquée.
- OpenAI reçoit la question et, dans le fil d'une pièce, son verdict ; ailleurs, les 30 premières pièces à valider, le résumé du dernier run et jusqu'à 8 messages récents (Dibou et personnes autorisées). IBAN masqués. Coût compté à part, sous `slack`, dans `runs/depenses.json`.
- `DIBOU_KILL_SWITCH=1` bloque aussi Valider et Refuser.
- Chaque décision est notée dans `runs/<run>/decisions.jsonl` et dans le fil de la pièce Odoo.
- Une décision change la base : évaluer un run de mesure **avant** de valider ses pièces.

## Installation

1. Sur <https://api.slack.com/apps>, **Create New App → From a manifest** :

```yaml
display_information:
  name: Dibou
features:
  bot_user:
    display_name: Dibou
    always_online: false
oauth_config:
  scopes:
    bot: [chat:write, groups:history]
settings:
  event_subscriptions:
    bot_events: [message.groups]
  interactivity:
    is_enabled: true
  socket_mode_enabled: true
```

2. **Basic Information → App-Level Tokens** : jeton avec `connections:write` (`xapp-…`).
3. **Install App** : installer, puis copier le Bot Token (`xoxb-…`).
4. Créer le canal privé `#dibou` et y écrire `/invite @Dibou`.
5. Dans `odoo/.env` :

| Variable | Valeur |
|---|---|
| `SLACK_APP_TOKEN` | jeton `xapp-…` |
| `SLACK_BOT_TOKEN` | jeton `xoxb-…` |
| `SLACK_CANAL` | identifiant du canal (`C…`, en bas de « Détails du canal ») |
| `SLACK_UTILISATEURS_AUTORISES` | identifiants des membres autorisés (`U…`), séparés par des virgules |

6. `python odoo/scripts/seed_valideur.py` crée le compte Odoo de validation et sa clé (89 jours). À relancer quand la clé a expiré, après un `docker compose down -v`, ou après la restauration d'un instantané pris avant sa création.
7. `python -m dibou.slack.app --publier`. Le programme doit rester ouvert pour que les boutons répondent.
