# What We Have Done — `dibou-lab`

*Dernière mise à jour : 6 décembre 2026*

Environnement local d'une entreprise fictive (*What is a Smart Token SAS*) sur **Odoo 20 Community**, dans lequel on mesure le travail réel de **Dibou**, agent IA de comptabilité fournisseurs.

**État** : jalon **`env-v0.1` atteint** (tag posé). L'entreprise fictive est complète et vérifiée — `check_env.py` : **26 contrôles au vert**. Lots 1 à 3 chargés : **325 bons de commande** dans Odoo, **330 mails** dans Mailpit, **aucune facture** dans Odoo. Le projet a été recadré le 6 décembre 2026 (voir ci-dessous) ; la phase 1 démarre : benchmark agent 1 contre agent 3.

---

## 1. Décisions structurantes

| Sujet | Décision |
|---|---|
| Objectif | Labo / portfolio qui **mesure le travail réel d'un agent** : justesse, coût, temps, appels d'outils, stabilité |
| Règle | L'architecture ne grandit pas plus vite que la preuve ; tout ajout répond à un besoin de mesure |
| Modèle d'IA | OpenAI seul, **`gpt-6-luna`** (paramètre `OPENAI_MODEL`) ; budget de 5 $ |
| Agents | Phase 1 : **agent 1** (workflow fixe : graphe séquentiel, l'IA appelle l'outil imposé à chaque nœud) contre **agent 3** (l'IA choisit ses outils). Agents 2 et 4 plus tard |
| Gateway | Mince : outils + journal JSONL ; elle garde les secrets ; les agents n'accèdent ni à Odoo ni à Mailpit |
| Canal | PDF par mail d'abord ; Factur-X ensuite, comme variable de mesure |
| Méthode | Itérations courtes : mesurer, corriger, re-mesurer ; chaque essai noté dans un carnet d'expériences. On met au point sur le jeu dev, le jeu test reste fermé jusqu'au benchmark |
| Scénario | Odoo démarre sans facture ; les factures arrivent par mail et sont traitées dans l'ordre des dates |
| Date du jour fictive | **30 avril 2025** (variable `DIBOU_TODAY`) |
| Paiement | Jamais fait par Dibou |
| Vérité terrain | `factures.db` (SQLite) et `lot3_verite.json` : servent aux mesures, jamais lus par les agents ni la gateway |
| Matrice de jugement | v0.3 : 11 critères vert / orange / rouge, montant entre 50 et 500 €, écart toléré 1 % |

Détails : [backlog.md](backlog.md), [feature_flags.md](feature_flags.md), [docs/circuit_achats.md](docs/circuit_achats.md), [docs/matrice_jugement.md](docs/matrice_jugement.md), [docs/backlog_v0.1_archive.md](docs/backlog_v0.1_archive.md).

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
- **325 bons de commande** (lots 1 à 3) confirmés, acheteur renseigné, totaux identiques à SQLite au centime.
- **0 facture fournisseur.**

---

## 4. Données générées (`facture_pdf/`)

| Lot | Factures + BC | Émission des factures | Particularités |
|---|---|---|---|
| 1 | 200 + 200 | 19/01/2024 → 19/02/2025 | délai BC → facture constant (7 jours) ; aucune anomalie |
| 2 | 100 + 100 | 10/03/2025 → 30/04/2025 | délai BC → facture variable (1 à 21 jours) ; aucune anomalie |
| 3 | 30 + 25 | reçues du 17/03/2025 au 30/04/2025 | factures pièges conçues contre la matrice : 15 rouges, 10 oranges, 5 vertes ; jeux dev / test 15 / 15 ; vérité dans `lot3_verite.json` |

- 20 layouts de PDF ; PDF ignorés par Git.
- Lot 3 : script `generate_lot3.py`, prompt [docs/prompts/grok/grok_lot3_pieges.md](docs/prompts/grok/grok_lot3_pieges.md).

---

## 5. Boîte mail (Mailpit)

- Adresse fictive : `factures@smarttoken.fr`.
- **330 mails**, un par facture, PDF joint, daté à la date de réception ; le doublon exact du piège P09 est volontaire.
- `Message-ID` du lot 3 lus dans la base (`pieges_factures.message_id`), source unique.
- Envoi rejouable : un mail déjà présent (même `Message-ID`) n'est pas renvoyé ; options `--lot 1|2|3`, `--all` et `--force`.

---

## 6. Scripts

| Script | Rôle |
|---|---|
| `facture_pdf/main.py` | Génère le lot 1 (**efface et recrée toute la base SQLite**) |
| `facture_pdf/generate_lot2.py` | Ajoute ou régénère le lot 2 sans toucher au lot 1 |
| `facture_pdf/generate_lot3.py` | Ajoute ou régénère le lot 3 (pièges) sans toucher aux lots 1 et 2 |
| `odoo/scripts/setup_env.py` | **Commande unique** : Docker, base Odoo, tous les seeds, envoi des mails, puis contrôle |
| `odoo/scripts/seed_referentiels.py` | BU, fournisseurs, IBAN/BIC |
| `odoo/scripts/seed_bons_commande.py` | Comptes de charge, articles, 325 BC |
| `odoo/scripts/seed_managers.py` | 10 managers et rattachement aux BC |
| `odoo/scripts/send_factures_mail.py` | Envoi des factures dans Mailpit |
| `odoo/scripts/check_env.py` | Contrôle complet de l'environnement (code de sortie 0 = tout est conforme) |

---

## 7. Git

- Dépôt privé : `https://github.com/Hassen-Ti/dibou-lab.git`, branche `main`, tag `env-v0.1` sur `8b2899e`.
- Règles : `main` = validé uniquement ; une branche par tâche ; aucun secret, PDF ni base versionné.

---

## 8. Prochaines étapes (phase 1 du [backlog](backlog.md))

- [ ] Goal A (Antigravity) : compte Odoo en lecture seule `dibou_ro` (ticket 21) et relève des mails au format commun (ticket 28).
- [ ] Contrat commun des agents (ticket 19), en parallèle.
- [ ] Goal B : gateway mince (61), agent 1 (62), essai à blanc sur 5 factures et budget (64).
- [ ] Agent 3 (63), banc de mesure (24), rapport du benchmark 1 (65).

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
python facture_pdf/generate_lot3.py

# Démarrer / arrêter les conteneurs (données conservées)
cd odoo; docker compose up -d
docker compose down
```
