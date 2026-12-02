# What We Have Done — `dibou-lab`

*Dernière mise à jour : 2 décembre 2026*

Ce document résume tout ce qui a été mis en place jusqu'ici pour l'environnement local d'**Odoo 20 Community** et du labo **Dibou** (agent IA de comptabilité fournisseurs pour *What is a Smart Token SAS*).

---

## 1. Infrastructure Docker locale (persistante)

Orchestrée via `odoo/docker-compose.yml` avec variables externalisées dans `odoo/.env` (ignoré par Git, modèle dans `odoo/.env.example`) :

| Service | Conteneur | Image | Ports locaux | Volume persistant |
|---|---|---|---|---|
| **PostgreSQL** | `odoo20-db` | `postgres:16` | `5432` (interne) | `odoo_odoo-db-data` |
| **Odoo 20 CE** | `odoo20-web` | `odoo:20.0` | `http://localhost:8069` | `odoo_odoo-web-data` |
| **Mailpit** | `dibou-mailpit` | `axllent/mailpit:latest` | Web/API `http://localhost:8025`<br>SMTP `localhost:1025` | `odoo_mailpit-data` |

- `odoo/config/odoo.conf` (ignoré par Git) configuré avec `http_interface = 0.0.0.0` et `data_dir = /var/lib/odoo`.
- Persistance vérifiée après redémarrage complet des conteneurs (`docker compose restart` et `down` / `up -d`).
- Mailpit configuré avec `MP_USE_MESSAGE_DATES=1` afin d'afficher et trier les emails à la **date d'émission des factures**.

---

## 2. Configuration de l'ERP Odoo (`smart_token`)

- **URL** : `http://localhost:8069` (identifiants stockés dans `odoo/.env`)
- **Société** : `What is a Smart Token SAS`
- **Adresse** : `120 avenue Tony Garnier, 69007 Lyon, France`
- **SIREN** : `104332184` *(extrait de `facture_pdf/data/factures.db`)*
- **TVA intracommunautaire** : `FR68104332184` *(extrait de `facture_pdf/data/factures.db`)*
- **Devise / Langue** : `EUR` / Français (`fr_FR`)
- **Plan comptable** : Plan comptable français (`l10n_fr` / `l10n_fr_account`, modèle `fr_comp` — **649 comptes PCG** + taux de TVA français)
- **Modules installés** : **Facturation** (`account`), **Achats** (`purchase`), **Localisation France** (`l10n_fr`)
- **Comptabilité analytique** : activée (`analytic.group_analytic_accounting`)

---

## 3. Référentiels métier importés dans Odoo

Script créé : **`odoo/scripts/seed_referentiels.py`** *(Python standard uniquement, idempotent, lit `odoo/.env`, options `--only bu|suppliers|all` et `--dry-run`)*.

### 3.1 Plan analytique & 5 Business Units (depuis `mapping_fournisseurs_bu.json`)
- Plan analytique créé : **`Business Units`**
- 5 comptes analytiques créés :
  - `SIEGE` — **Siège**
  - `IT` — **Informatique**
  - `LOGISTIQUE` — **Logistique**
  - `SITES` — **Sites & Facilities**
  - `MARKETING` — **Marketing & Communication**

### 3.2 Référentiel des 40 fournisseurs (depuis `factures.db`)
- **40 fournisseurs** créés (`F-001` *Nordis Solutions* à `F-040` *Maintenance Indus*) avec :
  - Raison sociale, adresse, email comptable, pays France (`fr_FR`)
  - TVA intracommunautaire, SIRET/SIREN (`l10n_fr_siret`), note interne (forme juridique, capital, RCS, BU de rattachement)
- **40 comptes bancaires** créés dans `res.partner.bank` (IBAN + BIC, adapté au schéma Odoo 20).

---

## 4. Jeux de données factures / bons de commande

### Lot 1 — historique (déjà en place)
- **200 factures + 200 BC**, dates d'émission **19/01/2024 → 19/02/2025**
- Colonne SQLite `lot = 1` ; PDF dans `facture_pdf/output/factures` et `…/bons_commande`
- Régénération complète : `python facture_pdf/main.py` *(écrase la base)*

### Lot 2 — pile à traiter (Mailpit) — **fait le 2 déc. 2026**
- **100 factures + 100 BC**, émissions **10/03/2025 → 30/04/2025** (`lot = 2`)
- Délai BC → facture **variable (1–21 jours)** ; aucune anomalie (BC = FA, TTC ∈ [50, 500])
- Append idempotent **sans toucher au lot 1** (checksum avant/après) : `python facture_pdf/generate_lot2.py`
- Rapport : `facture_pdf/data/lot2_report.json`
- Totaux disque : **300** PDF factures + **300** PDF bons de commande

---

## 5. Boîte mail fictive de réception des factures (Mailpit)

- **Adresse de réception fictive** : `factures@smarttoken.fr`
- **Webmail** : `http://localhost:8025`
- **API REST** (pour lecture et téléchargement des PDF par Dibou) : `http://localhost:8025/api/v1/messages`
- Script créé : **`odoo/scripts/send_factures_mail.py`** *(Python standard uniquement, options `--facture`, `--limit`, `--offset`, `--all`, `--date-mode invoice|now`, `--date YYYY-MM-DD`, `--dry-run`)*.
- **Test validé** : envoi des 5 premières factures (`FA-001-2024-0001` à `FA-001-2024-0005`, *Nordis Solutions*) avec PDF en pièce jointe et dates de réception alignées sur les dates d'émission (`19/01/2024` au `27/01/2024`).

---

## 6. Reste à faire (prochaines étapes)

- [ ] **Catégories de dépense & comptes PCG** : aligner les 12 comptes de `mapping_comptes_categories.json` avec le PCG Odoo et créer les 13 catégories/articles de dépense.
- [ ] **Bons de commande (& managers acheteurs)** : importer les bons de commande dans le module *Achats* pour permettre le rapprochement BC ↔ Facture.
- [ ] **Accès Dibou dans Odoo** : créer un utilisateur dédié `Dibou` (droits restreints : factures fournisseurs + lecture Achats, sans création de BC ni paiement) et générer sa clé API.
- [ ] **Agent Dibou** : connecter l'agent à l'API Mailpit (lecture mails + téléchargement PDF), extraire les données des factures, rapprocher des BC dans Odoo, saisir en brouillon et lever les alertes (modes `green` / `blue`).
- [ ] **Envoyer les 100 factures du lot 2 dans Mailpit** (backlog #14) — pas le lot 1.

---

## 7. Commandes utiles (PowerShell)

```powershell
# Démarrer / arrêter l'environnement Docker (sans perdre les données)
cd "c:\Users\tilio\Desktop\Projets Dev AI\antigravity\dibou-lab\odoo"
docker compose up -d
docker compose down          # Ne jamais ajouter -v si on veut garder les données

# (Re)synchroniser les BU et fournisseurs dans Odoo (idempotent)
python scripts\seed_referentiels.py --dry-run
python scripts\seed_referentiels.py --only bu
python scripts\seed_referentiels.py --only suppliers

# Simuler l'envoi de factures PDF vers factures@smarttoken.fr (Mailpit)
python scripts\send_factures_mail.py --limit 5
python scripts\send_factures_mail.py --facture FA-001-2024-0001
python scripts\send_factures_mail.py --all

# Régénérer / append le lot 2 (sans écraser le lot 1)
cd "..\facture_pdf"
python generate_lot2.py
```
