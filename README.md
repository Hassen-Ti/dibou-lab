# dibou-lab

Un labo local qui mesure **Dibou**, un agent IA de comptabilité fournisseurs (OpenAI `gpt-6-luna`), sur une entreprise fictive.

1. **L'entreprise et ses données** : *What is a Smart Token SAS*, avec 40 fournisseurs et 336 bons de commande dans Odoo, 350 mails et leurs PDF dans Mailpit.
2. **Le moteur** : Dibou, un modèle d'IA et son *harness*, le code qui l'entoure ([schéma détaillé](docs/architecture_moteur.svg)). Le modèle demande un outil, le harness contrôle, exécute et lui rend le résultat, jusqu'à la saisie du brouillon et au verdict. En mode `blue`, un contrôle sans IA (« quatre yeux ») relit le PDF avant de comptabiliser. Dibou ne paie jamais.
3. **L'échange** : dans Slack, l'équipe valide, refuse ou pose une question.
4. **La mesure** : un évaluateur compare chaque pièce au résultat attendu, que l'agent ne voit jamais.

![Architecture](docs/architecture_globale.svg)

## État au 29 décembre 2026

| Sujet | État |
|---|---|
| Dernier score complet (22 décembre, itération 2, mode `blue`) | **293/351 pièces justes (83,5 %)** ; 2 factures à bloquer ont été comptabilisées |
| Stabilité | 70 % : 28 pièces pièges sur 40 jugées pareil sur deux runs |
| Version actuelle (itération 3) | **Non mesurée**. Données et évaluateur ont changé depuis : le prochain score ne sera pas comparable |
| Slack | Essai réel sur 5 factures : 2 validées, 3 refusées, états vérifiés dans Odoo |
| Lot 5 (20 mails de test) | Jamais regardé, réservé au run final |

Défaut connu : le compte Odoo `dibou_agent` a le droit de payer et de modifier un bon de commande ; seul le code de Dibou l'en empêche (tests `XFAIL`).

![Pièces à valider dans Slack](docs/captures/slack_pieces_a_valider.png)

![Décisions prises dans Slack](docs/captures/slack_decisions.png)

## Installation

Il faut Docker Desktop démarré et Python 3.11+. Une clé OpenAI sert à lancer l'agent, un espace Slack à valider les pièces.

```powershell
git clone https://github.com/Hassen-Ti/dibou-lab.git
cd dibou-lab
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r facture_pdf/requirements.txt -r dibou/requirements.txt
Copy-Item odoo/.env.example odoo/.env
```

Dans `odoo/.env`, renseigne `ODOO_PASSWORD` et `OPENAI_API_KEY`. Puis :

```powershell
# Données : base SQLite et PDF (main.py efface la base existante)
python facture_pdf/main.py
python facture_pdf/generate_lot2.py
python facture_pdf/generate_lot3.py
python facture_pdf/generate_lot4.py
python facture_pdf/generate_lot5.py   # à ne pas regarder : docs/jeu_test_lot5.md
python facture_pdf/verify.py

# Entreprise : conteneurs, base Odoo, fournisseurs, bons de commande, mails, contrôle final
python odoo/scripts/setup_env.py

# Compte de Dibou, puis instantané de départ
python odoo/scripts/seed_dibou_agent.py
python odoo/scripts/snapshot_odoo.py save --nom reference
```

- Odoo : http://127.0.0.1:8069 (`admin`, mot de passe `ODOO_PASSWORD`)
- Mailpit : http://127.0.0.1:8025 (aucun mail ne sort sur Internet)
- Slack : [docs/slack.md](docs/slack.md)

## Utilisation

```powershell
python -m dibou.run --limit 5            # traite 5 mails (environ 0,013 $)
python -m dibou.slack.app --publier      # envoie les pièces dans Slack, puis écoute
python -m streamlit run dibou/ui/app.py  # affiche les runs, n'écrit rien dans Odoo
```

Dans Slack, **Valider** comptabilise et **Refuser** annule le brouillon.

Réglages, dans `odoo/.env` :

- `DIBOU_MODE=green` (défaut) : Dibou propose, l'équipe comptabilise. `blue` : il comptabilise seul les factures sans anomalie.
- `DIBOU_KILL_SWITCH=1` : arrête toute écriture dans Odoo, même en cours de run.

### Mesurer

Un run complet coûte environ 0,75 $ et dure 2 h 45. **`--reset-odoo` remplace la base Odoo par l'instantané `reference` : les factures saisies depuis sont perdues.** Si Slack est installé, relancer ensuite `python odoo/scripts/seed_valideur.py`.

```powershell
$env:DIBOU_MODE = "blue"   # en green, rien n'est comptabilisé
python -m dibou.run --reset-odoo
Remove-Item Env:DIBOU_MODE

# Évaluer avant toute décision dans Slack, qui modifierait la base
python -m dibou.evaluation runs/<run>
python -m dibou.evaluation --diff runs/<run_a> runs/<run_b> --masquer-test
python -m dibou.evaluation --gate runs/<run>   # Dibou peut-il passer de green à blue ?
```

### Contrôler et tester

```powershell
python odoo/scripts/check_env.py                # ajouter --allow-bills si Dibou a déjà saisi des factures
python -m pytest dibou/tests facture_pdf/tests odoo/tests -m "not integration"   # sans Docker

# Intégration : conteneurs démarrés, sans LLM, dans une base Odoo jetable
$env:DIBOU_TESTS_INTEGRATION = "1"
python -m pytest dibou/tests/test_gateway_integration.py
Remove-Item Env:DIBOU_TESTS_INTEGRATION
```

### Arrêter ou repartir de zéro

```powershell
docker compose --project-directory odoo down   # garde les données
docker compose --project-directory odoo up -d
```

**`down -v` efface la base Odoo, tous les mails et les factures saisies.** À faire si les générateurs ont été modifiés ; les anciens instantanés ne sont alors plus valables.

```powershell
docker compose --project-directory odoo down -v
python odoo/scripts/setup_env.py
python odoo/scripts/seed_dibou_agent.py
python odoo/scripts/seed_valideur.py   # seulement si Slack est installé
python odoo/scripts/snapshot_odoo.py save --nom reference
```

## Documentation

- Fonctionnement : [architecture](docs/system_design.md), [règles de jugement](docs/matrice_jugement.md), [circuit achats](docs/circuit_achats.md), [Slack](docs/slack.md), [réglages](feature_flags.md)
- Données : [entreprise](facture_pdf/data/persona_entreprise.md), [pièges du lot 4](docs/pieges_lot4.md), [lot 5](docs/jeu_test_lot5.md)
- Résultats : [itération 1](docs/rapport_final.md), [itération 2](docs/rapport_iter2.md), [causes corrigées](docs/journal_iterations.md), [agent restreint contre agent libre](experiences/restreint_vs_libre.py)
- Projet : [tickets](backlog.md), [journal](what_we_have_done.md), [cycle de mesure](docs/adlc.md), [prompts](docs/prompts/)
