# dibou-lab

Environnement local complet et reproductible de l'entreprise fictive **What is a Smart Token SAS** pour développer et mesurer **Dibou**, l'agent IA de comptabilité fournisseurs.

**Objectif** : un labo / portfolio qui mesure le travail réel d'un agent (justesse, coût, temps, appels d'outils, stabilité) par rapport à une vérité terrain. Modèle d'IA : OpenAI `gpt-6-luna`.

---

## Prérequis

- **Docker Desktop** (avec Docker Compose) démarré
- **Python 3.11+**

Les scripts d'initialisation Odoo/Mailpit (`odoo/scripts/*.py`) n'utilisent **aucune dépendance externe** (bibliothèque standard Python uniquement). Seule la génération/vérification des PDF dans `facture_pdf/` utilise `facture_pdf/requirements.txt`.

---

## Installation de zéro (ordre exact)

### 1. Cloner le dépôt et installer les dépendances PDF
```powershell
git clone <url-du-depot>
cd dibou-lab
python -m pip install -r facture_pdf/requirements.txt
```

### 2. Générer la base SQLite et les PDF (lots 1 à 5)
*(À faire si `facture_pdf/data/factures.db` et `facture_pdf/output/` ne sont pas encore présents — ces fichiers sont ignorés par Git.)*
```powershell
python facture_pdf/main.py
python facture_pdf/generate_lot2.py
python facture_pdf/generate_lot3.py
python facture_pdf/generate_lot4.py
python facture_pdf/generate_lot5.py
python facture_pdf/verify.py
```
Le lot 5 est un jeu de test **à ne pas regarder** : lire [docs/jeu_test_lot5.md](docs/jeu_test_lot5.md) avant de s'en servir.

### 3. Préparer les fichiers de configuration locaux (secrets non versionnés)
```powershell
Copy-Item odoo/.env.example odoo/.env
```
Édite `odoo/.env` pour définir `ODOO_PASSWORD` (par ex. `admin` en local). Les mots de passe ne se règlent que là : `setup_env.py` crée `odoo.conf` à partir de `.env` s'il manque, et signale tout écart entre les deux.

### 4. Reconstruire toute l'entreprise en une commande
```powershell
python odoo/scripts/setup_env.py
```

Cette commande unique est **idempotente** (deux exécutions consécutives donnent exactement le même état) et effectue dans l'ordre :
1. `docker compose up -d` dans `odoo/` (PostgreSQL `16.16`, Odoo `20.0-20261123`, Mailpit `v1.34.1`, ports limités à `127.0.0.1`)
2. Initialisation de la base Odoo `smart_token` si absente (FR, EUR, PCG français, Facturation, Achats, Analytique, société *What is a Smart Token SAS*, SIREN `104332184`, TVA `FR68104332184`)
3. `odoo/scripts/seed_referentiels.py` — plan analytique `Business Units` + 5 BU + 40 fournisseurs + 40 IBAN/BIC
4. `odoo/scripts/seed_bons_commande.py` — 12 comptes de charge PCG + 13 catégories/articles + 336 bons de commande confirmés (lots 1 à 4, totaux vérifiés au centime)
5. `odoo/scripts/seed_managers.py` — 10 managers acheteurs (droits Achats uniquement, aucun droit Facturation) rattachés aux 336 BC
6. `odoo/scripts/send_factures_mail.py --all` — envoi des 350 mails vers `factures@smarttoken.fr`, dont les pièges des lots 3 et 4 (dates d'émission respectées, envoi sans doublon)
7. `odoo/scripts/check_env.py` — contrôle complet de l'environnement, code de sortie `0` si tout est conforme

---

## Accès locaux (127.0.0.1 uniquement)

| Service | URL | Usage |
|---|---|---|
| **Odoo 20 CE** | http://127.0.0.1:8069 | ERP (`smart_token`, Achats & Facturation) |
| **Mailpit (Webmail)** | http://127.0.0.1:8025 | Boîte de réception `factures@smarttoken.fr` |
| **Mailpit (API REST)** | `http://127.0.0.1:8025/api/v1/messages` | Lecture des mails et des PDF par la gateway de Dibou |
| **Mailpit (SMTP)** | `127.0.0.1:1025` | Envoi local simulé (aucun mail ne sort sur Internet) |

---

## Commandes courantes

```powershell
# Démarrer / arrêter les conteneurs (les données restent persistantes)
cd odoo
docker compose up -d
docker compose down          # Ne pas passer -v si tu veux conserver les volumes

# Contrôler l'intégrité complète de l'environnement à tout moment
python odoo/scripts/check_env.py

# Vérifier les données générées (PDF, IBAN, BC contre factures) ; code de sortie 1 si erreur
python facture_pdf/verify.py

# Tests rapides, sans Docker (environ 40 s)
python -m pytest dibou/tests facture_pdf/tests odoo/tests -m "not integration"

# Tests d'intégration (PowerShell, conteneurs démarrés, environ 1 min 30, sans LLM)
# Ils créent puis suppriment leur propre base Odoo ; quelques mails de test restent dans Mailpit
$env:DIBOU_TESTS_INTEGRATION = "1"
python -m pytest dibou/tests/test_gateway_integration.py
Remove-Item Env:DIBOU_TESTS_INTEGRATION

# Comparer deux runs (sans exposer les jeux test) et vérifier le gate ADLC green -> blue
python -m dibou.evaluation --diff runs/<run_a> runs/<run_b> --masquer-test
python -m dibou.evaluation --gate runs/<run>
```

### Lancer un run de mesure

Par défaut, Dibou est en mode `green` : il propose, l'équipe comptabilise. Un run de mesure se fait en `blue` : mettre `DIBOU_MODE=blue` dans `odoo/.env`, sinon aucune facture n'est comptabilisée. `DIBOU_KILL_SWITCH=1` arrête toute écriture dans Odoo, même en cours de run.

### Recharger après une régénération des données

Les PDF et les IBAN changent : Odoo et Mailpit doivent repartir de zéro. **Ceci efface la base Odoo, tous les mails et les factures saisies.** Les anciens instantanés contiennent les anciens IBAN : refaire `reference`.
```powershell
cd odoo; docker compose down -v; cd ..
python odoo/scripts/setup_env.py
python odoo/scripts/seed_dibou_agent.py
python odoo/scripts/snapshot_odoo.py save --nom reference
```

---

## Documentation du projet

- [backlog.md](backlog.md) — tickets par phase (phase 1 : benchmark agent 1 contre agent 3)
- [what_we_have_done.md](what_we_have_done.md) — journal détaillé de ce qui est en place
- [docs/adlc.md](docs/adlc.md) — cycle de vie ADLC, gates offline/online et protocole de promotion `green → blue`
- [docs/matrice_jugement.md](docs/matrice_jugement.md) — matrice de jugement v0.4 (critères C1–C12, avoirs, réponses aux fournisseurs, clôture)
- [docs/pieges_lot4.md](docs/pieges_lot4.md) — les 20 mails pièges du lot 4
- [docs/jeu_test_lot5.md](docs/jeu_test_lot5.md) — mode d'emploi du lot 5, le jeu de test jamais regardé
- [docs/circuit_achats.md](docs/circuit_achats.md) — circuit achats → facture → paiement
- [docs/prompts/](docs/prompts/) — prompts et `/goal` envoyés à Grok Build et Antigravity
- [feature_flags.md](feature_flags.md) — feature flags de Dibou (`DIBOU_MODE` et `DIBOU_KILL_SWITCH` branchés)
- [facture_pdf/data/persona_entreprise.md](facture_pdf/data/persona_entreprise.md) — persona de l'entreprise et périmètre métier
