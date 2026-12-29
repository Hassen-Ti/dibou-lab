# What We Have Done — `dibou-lab`

*Dernière mise à jour : 29 décembre 2026*

Environnement local d'une entreprise fictive (*What is a Smart Token SAS*) sur **Odoo 20 Community**, dans lequel on mesure le travail réel de **Dibou**, agent IA de comptabilité fournisseurs.

**État** : itération 3 corrigée mais **pas encore mesurée**, validation humaine dans Slack en service, tout est sur `main`. Lots 1 à 4 chargés : **336 bons de commande** dans Odoo, **350 mails entrants** (**351 pièces**) dans Mailpit, instantanés PostgreSQL `reference` (0 facture), `apres_run1` (post-Itération 1) et `apres_run2` (post-Itération 2). Le contrôle `check_env.py --allow-bills` vérifie désormais le lien BC effectif via `purchase_line_id` sur les factures comptabilisées attendues avec BC.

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
- **336 bons de commande** (lots 1 à 4) confirmés, acheteur renseigné, totaux identiques à SQLite au centime.
- **Instantanés PostgreSQL** (`odoo/snapshots/`, ignorés par Git) : `reference.dump` (0 facture fournisseur), `apres_run1.dump` (état post-run Itération 1) et `apres_run2.dump` (état post-run Itération 2).
- **Utilisateur dédié `dibou_agent`** : authentifié sur `/json/2/` via une clé API Odoo 20 (`scope='rpc'`, `DIBOU_ODOO_API_KEY` dans `odoo/.env`). **Attention** : cette clé expire au bout de **90 jours** (générée à 89 j par `odoo/scripts/seed_dibou_agent.py`) ; relancer `python odoo/scripts/seed_dibou_agent.py` après expiration (avant, il garde la clé).
- **Correctif de prompt C12 (Goal 7)** : pendant l'essai réel 7.2 du Goal 7, les définitions exactes de C12 (`vert`/`orange`/`rouge`, sans re-vérifier la clé de Luhn sur les SIREN/SIRET synthétiques) et de la garde d'action ont été précisées dans `dibou/agent/garde.py` (commit `c5d2537`) pour éliminer les faux positifs de la garde.

---

## 4. Données générées (`facture_pdf/`)

| Lot | Factures + BC | Émission des factures | Particularités |
|---|---|---|---|
| 1 | 200 + 200 | 19/01/2024 → 19/02/2025 | délai BC → facture constant (7 jours) ; aucune anomalie |
| 2 | 100 + 100 | 10/03/2025 → 30/04/2025 | délai BC → facture variable (1 à 21 jours) ; aucune anomalie |
| 3 | 30 + 25 | reçues du 17/03/2025 au 30/04/2025 | factures pièges conçues contre la matrice : 15 rouges, 10 oranges, 5 vertes ; jeux dev / test 15 / 15 ; vérité dans `lot3_verite.json` |
| 4 | 20 mails (17 pièces) + 11 BC | reçus en mars–avril 2025 | pièges métier et sécurité (fraude RIB, injection, avoirs, relances, non-factures, multi-pièces) ; vérité dans `lot4_verite.json` |

- 20 layouts de PDF ; PDF ignorés par Git.
- Lot 3 : script `generate_lot3.py`, prompt [docs/prompts/grok/grok_lot3_pieges.md](docs/prompts/grok/grok_lot3_pieges.md).

---

## 5. Boîte mail (Mailpit)

- Adresse fictive : `factures@smarttoken.fr`.
- **350 mails entrants** (**351 pièces**, lots 1 à 4), datés à la date de réception ; le doublon exact du piège P09 est volontaire.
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
| `odoo/scripts/seed_bons_commande.py` | Comptes de charge, articles, 336 BC |
| `odoo/scripts/seed_dibou_agent.py` | Compte Odoo `dibou_agent` et clé API `/json/2/` (expiration 90 j, générée à 89 j) |
| `odoo/scripts/snapshot_odoo.py` | Sauvegarde et restauration PostgreSQL (`reference`, `apres_run1`, ...) |
| `odoo/scripts/seed_managers.py` | 10 managers et rattachement aux BC |
| `odoo/scripts/send_factures_mail.py` | Envoi des factures dans Mailpit |
| `odoo/scripts/check_env.py` | Contrôle complet de l'environnement (code de sortie 0 = tout est conforme) |

---

## 7. Git

- Dépôt public : `https://github.com/Hassen-Ti/dibou-lab.git`, branche `main`, tag `env-v0.1` sur `8b2899e`.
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

### Itération 2 (22 décembre 2026)

- **Runs** : `runs/20261222-172134` (350/350 mails, snapshot `apres_run2.dump`), rejeu stabilité `runs/20261222-201100` (39/39 pièges indépendants, 40 pièces, 0 disjoncteur).
- **Modèle** : `gpt-6-luna` (`reasoning=low`, Responses API).
- **Coût (`runs/depenses.json`, source unique vérifiée à `0,000000 $` d'écart)** : `0,7434 $` (`par_run`) + `0,000539 $` (`par_cloture`) + `0,082715 $` (`rejeu2`) = **`0,8267 $` additionnels** / `1,20 $` (**`1,6550 $` cumulés** / `2,03 $`).
- **Correctifs validés** : contrôle **C1** quatre yeux (bloque réellement `P01`), typage strict `type_piece: Literal["in_invoice", "in_refund"]` (0 disjoncteur en `rejeu2`), garde `DOUBLON` (`P09` = 0 faux vert, `lot_3_dev` = 0 faux vert), séparation `par_run`/`par_cloture`, `check_env.py --allow-bills` vérifiant réellement `purchase_line_id` (`305/305`), `.venv` fonctionnel (`orjson==3.11.9` ajouté à `dibou/requirements.txt`), **45/45 tests verts** (unitaires + intégration).
- **Résultats** : **293/351 réussites (83,5 %)**, automatisation sûre lots 1–2 **90,3 % (271/300)**, **4 hypothèses confirmées** (H3, H4, H7, H8) et **4 infirmées** (H1 : 2 nouveaux faux verts en `test` `P15`/`Q16` ; H2 : 81,8 % `9/11` ; H5 : égalité 68,0 % vs 68,0 % ; H6 : **70,0 % `28/40`** sur 39/39 pièges).
- **Clôture** : 281 factures comptabilisées, proposition 63 977,86 € (263 incluses / 42 exclues, 0 paiement), 32 FNP (6 702,85 € HT), **0 chiffre inventé**.
- **3 causes racines identifiées pour l'Itération 3** :
  1. `garde_action` sur `envoyer_mail` a bloqué les envois légitimes vers fournisseurs (18 reboucles, 3 escalades) faute de définition complète de la section 8 dans son prompt.
  2. `chercher_bons_commande` a retourné `0` résultat sur 17 factures `lots_1_2` dont le BC existe dans Odoo (filtre de date non journalisé).
  3. Validation stricte des clés `Verdict.criteres` (`'TVA'` sur `Q06`, `'FACTURE'` sur `Q08`) + 2 faux verts `test` non couverts par les quatre yeux (`P15` `BC_SANS_NUMERO`, `Q16` `NON_RECEVABLE`).
- **Rapport complet** : [docs/rapport_iter2.md](docs/rapport_iter2.md)

### Corrections après revue de code (26 décembre 2026)

Aucun run de l'agent n'a été relancé. Les chiffres ci-dessous sont mesurés sans LLM, avec le vrai code sur les PDF des lots 1 à 4 ; Odoo et Mailpit y sont remplacés par la base SQLite.

- **Référence sans LLM** : elle ne lisait que la première ligne de TVA. Corrigée, elle passe de **134 à 341 jugements justes sur 351** (lots 1–2 : 31,7 % → 100 % ; `test` lots 3–4 : 68 % → **76 %**, 19/25). **La conclusion « l'agent domine la référence » ne tient plus** : l'agent était à 68 % sur ces mêmes jeux `test`. À remesurer.
- **Quatre yeux** : ils relisent maintenant le PDF (mentions, montants, TVA, dates, numéro de BC). Avec un LLM simulé qui répond toujours « vert » : 8 faux verts avant, 2 après (`Q03`, `Q04`, des injections que la garde d'entrée doit arrêter). Les 313 pièces vertes restent acceptées.
- **Drapeaux** : `DIBOU_MODE` (green par défaut) et `DIBOU_KILL_SWITCH` sont branchés. Un run de mesure demande `DIBOU_MODE=blue`.
- **Évaluateur** : `P03`, `Q05` et `Q06` étaient notés faux à tort. H7 se calcule sur les écritures réellement exécutées ; pour les runs plus anciens, non tracés, elle devient `non_evaluable`.
- **Données** : IBAN valides, `verify.py` contrôle tous les PDF et sort en erreur, générateurs relançables sans perte, mot de passe maître lu dans `.env` seulement.
- **Lot 5** : 20 mails de test jamais regardés ([docs/jeu_test_lot5.md](docs/jeu_test_lot5.md)). Les jeux `test` des lots 3 et 4 ont servi à corriger Dibou, ils ne mesurent plus la généralisation.
- **Conséquence** : données régénérées et évaluateur corrigé, donc les runs des itérations 1 et 2 ne sont **plus comparables** aux prochains.

### Rigorisation ADLC & correctifs pré-Itération 3 (26 décembre 2026 — 0 $ OpenAI)

- **Gouvernance & CI offline** : charte [docs/adlc.md](docs/adlc.md), `pyproject.toml`, workflow CI [.github/workflows/ci.yml](.github/workflows/ci.yml) (`ruff` + `dibou/tests` + `odoo/tests` + `facture_pdf/tests`), protection AST renforcée contre toute référence `lot5`/`lot_5` hors `dibou/evaluation/` et `dibou/tests/`.
- **Traçabilité & pilotage des runs** : empreinte SHA-256 automatique `empreinte_adlc` dans `run.json` (`dibou/runs.py`), taxonomie automatique des causes d'échec dans `rapport.json`, commandes CLI `python -m dibou.evaluation --diff` (compatible `--masquer-test`) et `--gate` (contrôle de promotion `green → blue`, code retour 0/1).
- **Correctifs des 3 défauts de l'Itération 2** (sans toucher aux jeux `test` ni au Lot 5) :
  1. `dibou/agent/garde.py` : règles complètes de la section 8 dans le prompt de `garde_action` + invariants déterministes (type de mail autorisé, destinataire `ALERTE_INTERNE`, zéro IBAN).
  2. `dibou/gateway/outils.py` : recherche par `numero` exact de BC non masquée par `date_debut`/`date_fin`/`montant_ttc`, et journalisation complète des filtres de date.
  3. `dibou/contrat.py` : normalisation des alias de critères (`TVA` → `C7`, `FACTURE` → `C1`, etc.) sans écraser les clés canoniques, tout en rejetant les clés inconnues.
- **Tests de non-régression** : [dibou/tests/test_adlc_unit.py](dibou/tests/test_adlc_unit.py) couvrant l'ensemble (0 $ OpenAI).

### Itération 3, tests d'intégration et Slack (27 au 29 décembre 2026)

- **Itération 3** : six causes d'échec corrigées sans LLM ([docs/journal_iterations.md](docs/journal_iterations.md)). Score non mesuré.
- **Tests d'intégration** : chaque session crée puis supprime sa propre base Odoo ; `smart_token` n'est plus touchée. Les défauts connus sont marqués `XFAIL`.
- **Règle A4** : un avoir déjà saisi pour le même fournisseur et le même numéro est laissé à l'équipe.
- **Expérience** : agent restreint contre agent libre, sur bases jetables ([experiences/restreint_vs_libre.py](experiences/restreint_vs_libre.py)).
- **Slack** : Dibou envoie les brouillons dans un canal privé, l'équipe valide ou refuse, et peut lui parler ([docs/slack.md](docs/slack.md)). Le compte Odoo qui décide (`valideur_slack`) n'est pas celui de Dibou.
- **Essai réel** (`runs/20261228-224114`, 5 mails, 0,0127 $) : 5 brouillons, puis dans Slack 2 factures validées et 3 refusées. États relus dans Odoo : 2 `posted`, 3 `cancel`, aucun paiement.

---

## 9. Commandes utiles (PowerShell, depuis `dibou-lab`)

```powershell
# Créer et activer l'environnement virtuel Python (.venv, ignoré par Git)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r dibou/requirements.txt

# Lancer ruff et les tests (avec intégration Odoo/Mailpit)
ruff check .
$env:DIBOU_TESTS_INTEGRATION = "1"
.\.venv\Scripts\python -m pytest dibou/tests -v

# Tout reconstruire ou vérifier en une commande
python odoo/scripts/setup_env.py

# Contrôler l'environnement (avec --allow-bills : vérifie purchase_line_id et 0 paiement)
.\.venv\Scripts\python odoo/scripts/check_env.py --allow-bills

# Recréer la clé API Odoo de dibou_agent (une fois expirée)
.\.venv\Scripts\python odoo/scripts/seed_dibou_agent.py

# Régénérer les données (dans cet ordre : main.py efface la base)
python facture_pdf/main.py
python facture_pdf/generate_lot2.py
python facture_pdf/generate_lot3.py
python facture_pdf/generate_lot4.py
python facture_pdf/generate_lot5.py   # jeu à ne pas regarder : docs/jeu_test_lot5.md

# Démarrer / arrêter les conteneurs (données conservées)
cd odoo; docker compose up -d
docker compose down
```
