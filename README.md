# dibou-lab

Environnement local complet et reproductible de l'entreprise fictive **What is a Smart Token SAS** pour développer, mesurer et gouverner **Dibou**, l'agent IA de comptabilité fournisseurs.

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

### 2. Générer la base SQLite et les 300 PDF (Lots 1 & 2)
*(À faire si `facture_pdf/data/factures.db` et `facture_pdf/output/` ne sont pas encore présents — ces fichiers sont ignorés par Git.)*
```powershell
python facture_pdf/main.py
python facture_pdf/generate_lot2.py
python facture_pdf/verify.py
```

### 3. Préparer les fichiers de configuration locaux (secrets non versionnés)
```powershell
Copy-Item odoo/.env.example odoo/.env
Copy-Item odoo/config/odoo.conf.example odoo/config/odoo.conf
```
Édite `odoo/.env` pour définir `ODOO_PASSWORD` (par ex. `admin` en local) et assure-toi qu'il correspond à `odoo/config/odoo.conf` si tu modifies les identifiants PostgreSQL.

### 4. Reconstruire toute l'entreprise en une commande
```powershell
python odoo/scripts/setup_env.py
```

Cette commande unique est **idempotente** (deux exécutions consécutives donnent exactement le même état) et effectue dans l'ordre :
1. `docker compose up -d` dans `odoo/` (PostgreSQL `16.16`, Odoo `20.0-20261123`, Mailpit `v1.34.1`, ports limités à `127.0.0.1`)
2. Initialisation de la base Odoo `smart_token` si absente (FR, EUR, PCG français, Facturation, Achats, Analytique, société *What is a Smart Token SAS*, SIREN `104332184`, TVA `FR68104332184`)
3. `odoo/scripts/seed_referentiels.py` — plan analytique `Business Units` + 5 BU + 40 fournisseurs + 40 IBAN/BIC
4. `odoo/scripts/seed_bons_commande.py` — 12 comptes de charge PCG + 13 catégories/articles + 300 bons de commande confirmés (lots 1 et 2, totaux vérifiés au centime)
5. `odoo/scripts/seed_managers.py` — 10 managers acheteurs (droits Achats uniquement, aucun droit Facturation) rattachés aux 300 BC
6. `odoo/scripts/send_factures_mail.py --all` — envoi des 300 factures PDF vers `factures@smarttoken.fr` (dates d'émission respectées, sans doublons)
7. `odoo/scripts/check_env.py` — contrôle complet de l'environnement (code de sortie `0` si tout est conforme)

---

## Accès locaux (127.0.0.1 uniquement)

| Service | URL | Usage |
|---|---|---|
| **Odoo 20 CE** | http://127.0.0.1:8069 | ERP (`smart_token`, Achats & Facturation) |
| **Mailpit (Webmail)** | http://127.0.0.1:8025 | Boîte de réception `factures@smarttoken.fr` |
| **Mailpit (API REST)** | `http://127.0.0.1:8025/api/v1/messages` | Lecture des mails et téléchargement des PDF par Dibou |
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

# Vérifier les PDF générés
python facture_pdf/verify.py
```

---

## Documentation du projet

- [backlog.md](backlog.md) — suivi des tickets et jalons (`env-v0.1`, V1 → V3)
- [what_we_have_done.md](what_we_have_done.md) — journal détaillé de ce qui est en place
- [interrupteurs.md](interrupteurs.md) — spécification des garde-fous et modes de Dibou (`green` / `blue`)
- [facture_pdf/data/persona_entreprise.md](facture_pdf/data/persona_entreprise.md) — persona de l'entreprise et périmètre métier
