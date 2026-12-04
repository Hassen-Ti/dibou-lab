# What We Have Done — `dibou-lab`

*Dernière mise à jour : 4 décembre 2026*

Environnement local d'une entreprise fictive (*What is a Smart Token SAS*) sur **Odoo 20 Community**, dans lequel **Dibou**, agent IA de comptabilité fournisseurs, saisira lui-même les factures.

**État** : jalon **`env-v0.1` atteint** (tag posé). L'entreprise fictive est complète et vérifiée — `check_env.py` : **26 contrôles au vert**. Odoo ne contient **aucune facture** : leur saisie est réservée à Dibou. Le cadrage est en cours (circuit et matrice de jugement faits).

---

## 1. Décisions structurantes

| Sujet | Décision |
|---|---|
| Scénario | Odoo démarre sans facture ; Dibou saisit les **300 factures** reçues par mail, lot 1 puis lot 2, dans l'ordre des dates |
| Date du jour fictive | **30 avril 2025** (variable `DIBOU_TODAY`) |
| Modes | `DIBOU_MODE=green` par défaut (Dibou propose, l'équipe valide) ; `blue` = Dibou agit seul |
| Paiement | Jamais fait par Dibou |
| Vérité terrain | `factures.db` (SQLite) : sert aux mesures, jamais lue par Dibou |

| Matrice de jugement | v0.3 : 11 critères vert / orange / rouge, montant entre 50 et 500 €, écart toléré 1 % |

Détails : [backlog.md](backlog.md), [interrupteurs.md](interrupteurs.md), [docs/circuit_achats.md](docs/circuit_achats.md), [docs/matrice_jugement.md](docs/matrice_jugement.md), [docs/backlog_v0.1_archive.md](docs/backlog_v0.1_archive.md).

---

## 2. Infrastructure Docker (`odoo/docker-compose.yml`)

| Service | Conteneur | Image (figée) | Accès (local uniquement) |
|---|---|---|---|
| PostgreSQL | `odoo20-db` | `postgres:16.16` | interne |
| Odoo 20 CE | `odoo20-web` | `odoo:20.0-20261123` | `http://127.0.0.1:8069` |
| Mailpit | `dibou-mailpit` | `axllent/mailpit:v1.34.1` | `http://127.0.0.1:8025` (web + API), SMTP `127.0.0.1:1025` |

- Volumes persistants : `docker compose down` conserve les données (ne jamais ajouter `-v`).
- Secrets dans `odoo/.env` et `odoo/config/odoo.conf`, ignorés par Git ; modèles versionnés : `.env.example`, `odoo.conf.example`.

---

## 3. Odoo (base `smart_token`)

- **Société** : What is a Smart Token SAS, 120 avenue Tony Garnier, 69007 Lyon — SIREN `104332184`, TVA `FR68104332184`, EUR, fr_FR.
- **Modules** : Facturation, Achats, Localisation France, Analytique ; plan comptable français (`fr_comp`, 649 comptes).
- **5 BU** (plan analytique « Business Units ») : SIEGE, IT, LOGISTIQUE, SITES, MARKETING.
- **40 fournisseurs** avec TVA, SIRET, IBAN et BIC.
- **12 comptes de charge** et **13 articles de dépense**, chacun lié à son compte.
- **10 managers** acheteurs : utilisateurs Odoo, droits Achats uniquement, aucun droit Facturation.
- **300 bons de commande** (lots 1 et 2) confirmés, acheteur renseigné, totaux identiques à SQLite au centime.
- **0 facture fournisseur.**

---

## 4. Données générées (`facture_pdf/`)

| Lot | Factures + BC | Émission des factures | Particularités |
|---|---|---|---|
| 1 | 200 + 200 | 19/01/2024 → 19/02/2025 | délai BC → facture constant (7 jours) |
| 2 | 100 + 100 | 10/03/2025 → 30/04/2025 | délai BC → facture variable (1 à 21 jours) |

- 20 layouts de PDF, 300 factures et 300 BC en PDF (ignorés par Git).
- Lots 1 et 2 sans anomalie.
- **Lot 3 généré : 30 factures pièges** (+ 25 BC, fichier de vérité `facture_pdf/data/lot3_verite.json`, script `generate_lot3.py`) conçues contre la matrice (12 rouges, 10 oranges, 5 « presque-pièges » verts, 3 cumuls ; jeux dev / test 15 / 15). Prompt prêt pour Grok Build : [docs/prompts/grok_lot3_pieges.md](docs/prompts/grok_lot3_pieges.md).

---

## 5. Boîte mail (Mailpit)

- Adresse fictive : `factures@smarttoken.fr`.
- **300 mails**, un par facture, PDF joint, daté à la date d'émission, sans doublon.
- Envoi rejouable : un mail déjà présent (même `Message-ID`) n'est pas renvoyé ; options `--lot 1|2` et `--force`.

---

## 6. Scripts

| Script | Rôle |
|---|---|
| `facture_pdf/main.py` | Génère le lot 1 (**efface et recrée toute la base SQLite**) |
| `facture_pdf/generate_lot2.py` | Ajoute ou régénère le lot 2 sans toucher au lot 1 |
| `odoo/scripts/setup_env.py` | **Commande unique** : Docker, base Odoo, tous les seeds, envoi des mails, puis contrôle |
| `odoo/scripts/seed_referentiels.py` | BU, fournisseurs, IBAN/BIC |
| `odoo/scripts/seed_bons_commande.py` | Comptes de charge, articles, 300 BC |
| `odoo/scripts/seed_managers.py` | 10 managers et rattachement aux BC |
| `odoo/scripts/send_factures_mail.py` | Envoi des factures dans Mailpit |
| `odoo/scripts/check_env.py` | Contrôle complet de l'environnement (code de sortie 0 = tout est conforme) |

---

## 7. Git

- Dépôt privé : `https://github.com/Hassen-Ti/dibou-lab.git`, branche `main`, tag `env-v0.1` sur `8b2899e`.
- Règles : `main` = validé uniquement ; une branche par tâche ; aucun secret, PDF ni base versionné.

---

## 8. Prochaines étapes

- [x] Lot 3 : 30 factures pièges générées par Grok Build, sur la branche `feat/lot3-pieges` (ticket 53).
- [ ] Charger le lot 3 dans Odoo et Mailpit, mettre à jour `check_env.py` (ticket 54).
- [ ] Contrat de verdicts et contrat de saisie (ticket 19), persona finalisé (ticket 20).
- [ ] Puis Dibou saisit toutes les factures en mode green.

---

## 9. Commandes utiles (PowerShell, depuis `dibou-lab`)

```powershell
# Tout reconstruire ou vérifier en une commande
python odoo/scripts/setup_env.py

# Contrôler l'environnement
python odoo/scripts/check_env.py

# Régénérer les données (dans cet ordre : main.py efface la base)
python facture_pdf/main.py
python facture_pdf/generate_lot2.py

# Démarrer / arrêter les conteneurs (données conservées)
cd odoo; docker compose up -d
docker compose down
```
