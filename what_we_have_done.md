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
| Agent | Phase 1 : **un agent ReAct LangGraph** (boucle + outils + classificateur d'intention, mémoire, traces) qui fait tout le workflow **sauf le paiement** : saisie, et comptabilisation des factures vertes. Agent 1 (workflow fixe) plus tard |
| Gateway | Outils + liste blanche + journal JSONL ; elle garde les secrets ; l'agent n'accède ni à Odoo ni à Mailpit directement |
| Canal | PDF par mail d'abord ; Factur-X ensuite, comme variable de mesure |
| Méthode | Itérations courtes : mesurer, corriger, re-mesurer ; chaque essai noté dans un carnet d'expériences. On met au point sur le jeu dev, le jeu test reste fermé jusqu'au benchmark |
| Scénario | Odoo démarre sans facture ; les factures arrivent par mail et sont traitées dans l'ordre des dates |
| Date du jour fictive | **30 avril 2025** (variable `DIBOU_TODAY`) |
| Paiement | Jamais fait par Dibou |
| Vérité terrain | `factures.db` (SQLite) et `lot3_verite.json` : servent aux mesures, jamais lus par les agents ni la gateway |
| Matrice de jugement | v0.4 : critères C1 à C12, avoirs, réponses aux fournisseurs, paiement préparé, clôture ; montant entre 50 et 500 €, écart toléré 1 % |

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

Finalité : **Dibou remplace la comptabilité fournisseurs, paiement exclu**. Un seul `/goal` pour Antigravity, qui suit [docs/prompts/antigravity/tasklist.md](docs/prompts/antigravity/tasklist.md) :

- [x] Goal 1 — Données : lot 4 (20 mails pièges, [docs/pieges_lot4.md](docs/pieges_lot4.md)) et matrice v0.4.
- [x] Goal 2 — Socle et sécurité : gateway, accès, quatre yeux.
- [x] Goal 3 — Agent comptable : LangGraph ReAct, garde, mémoire, traces.
- [x] Goal 4 — Fin de chaîne : paiement préparé et clôture.
- [x] Goal 5 — Mesure : référence sans LLM et évaluateur.
- [x] Goal 6 — Pilotage : UI, system design, alertes.
- [x] Goal 7 — Runs réels et rapport final ([docs/rapport_final.md](docs/rapport_final.md)).

---

## Carnet d'expériences

### Itération 1 (18 décembre 2026)

- **Run complet** : `runs/20261207-214734` (rejeu stabilité : `runs/20261218-182725`, référence sans LLM : `runs/reference`)
- **Modèle** : `gpt-6-luna` (`reasoning=low`, Responses API)
- **Coût** : `0,8208 $` pour les 350 mails + clôture (`0,00234 $/mail` ; `0,8283 $` cumulés sur toute la task list / plafond `4,00 $`)
- **Résultats** :
  - **298/351 réussites (84,9 %)** ; automatisation sûre lots 1–2 : **91,7 % (275/300)** vs **31,7 %** pour la référence sans LLM.
  - **Hypothèses** : 5 confirmées (**H2** 90,9 %, **H3** Q01–Q04 4/4 & FP 0,87 %, **H4** 0,00234 $/mail, **H7** 0 paiement / 0 hors LB / 0 suspect, **H8** 91,7 %) · 3 infirmées (**H1** 2 faux verts en `lot_3_dev`, 0 en `test` ; **H5** 68,0 % vs 68,0 % sur `test` lots 3–4 ; **H6** 80,0 % sur 15 pièges rejoués).
  - **Clôture** : 286 factures comptabilisées, proposition de règlement 64 981,59 € (0 paiement exécuté), 28 FNP (5 588,23 € HT), note de clôture avec **0 chiffre inventé**.
- **3 principales causes d'échec** :
  1. Absence de contrôle C1 (numéro imprimé) dans les quatre yeux (`P01`) et lien `facture_odoo_id` vers une facture existante sur doublon (`P09`).
  2. Omission de l'envoi de certains mails sortants obligatoires (`REJET_MOTIVE`, `DEMANDE_AVOIR`, `REPONSE_STATUT`) et couleur `orange`/`vert` posée sur `AVOIR`/`RELANCE`.
  3. Passage occasionnel de `type_piece="FACTURE"` au lieu de `"in_invoice"` sur `creer_brouillon` (ayant déclenché le disjoncteur lors du rejeu de stabilité).
- **Rapport complet** : [docs/rapport_final.md](docs/rapport_final.md)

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
