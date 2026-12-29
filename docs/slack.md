# Dibou dans Slack

Dibou envoie dans un canal privé les brouillons qu'il n'a pas comptabilisés. L'équipe décide avec les boutons **Valider**, **Refuser** et **Pourquoi ?**. Écrire « liste » envoie la suite (10 pièces à la fois). On peut aussi lui parler : dans le fil d'une pièce il répond sur cette pièce, ailleurs dans le canal il répond en général. La discussion ne peut rien exécuter. Sans compte de validation (étape 6), il discute mais les boutons ne décident rien.

![Question posée dans le fil d'une pièce](captures/slack_question_sur_une_piece.png)

## Ce qui protège

- Seuls les comptes de `SLACK_UTILISATEURS_AUTORISES`, dans le canal `SLACK_CANAL`, peuvent décider ou questionner.
- La décision passe par le compte Odoo `valideur_slack`, jamais par celui de Dibou. Le code l'empêche de payer et de modifier un IBAN ou un bon de commande.
- Chez Slack partent : fournisseur, numéro, montant, raison du blocage et, avec « Pourquoi ? » ou une question, l'explication et les preuves des critères. Jamais de PDF ; toute ligne qui ressemble à un IBAN est masquée.
- Une question envoie à OpenAI le verdict de la pièce ; hors du fil d'une pièce, la liste à valider et les 8 derniers messages échangés avec Dibou. Les IBAN y sont masqués aussi. Le coût est compté à part, sous `slack`, dans `runs/depenses.json`.
- `DIBOU_KILL_SWITCH=1` bloque aussi les boutons.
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

6. `python odoo/scripts/seed_valideur.py` crée le compte Odoo de validation et enregistre sa clé dans `odoo/.env` (clé valable 89 jours : relancer le script une fois qu'elle a expiré). À relancer aussi après une restauration d'instantané ou un `docker compose down -v` : le compte est effacé avec la base.
7. `python -m dibou.slack.app --publier`. Le programme doit rester ouvert pour que les boutons répondent.
