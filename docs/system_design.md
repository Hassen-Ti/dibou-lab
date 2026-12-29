# System Design — Dibou Lab

*Document synchronisé avec le code (testé automatiquement par `dibou/tests/test_system_design.py`).*

## 1. Vue système

Dibou est un agent comptable fournisseurs (paiement exclu) évalué en laboratoire sur Odoo 20 Community et Mailpit.

![Architecture](architecture_globale.svg)

| Composant | Rôle | Lit | Écrit |
|---|---|---|---|
| **Mailpit** (`127.0.0.1:8025`) | Boîte mail locale (350 mails entrants + mails sortants Dibou) | — | Reçoit les mails sortants via `/api/v1/send` (`X-Dibou-Run`) |
| **Odoo 20** (`127.0.0.1:8069`) | ERP comptable (`smart_token`, 336 BC, 40 fournisseurs) | — | Reçoit brouillons, notes, annulations et comptabilisations via `/json/2/` (`dibou_agent`) |
| **Gateway** (`dibou/gateway/`) | Seul détenteur des secrets de l'agent (`odoo/.env`), liste blanche, 13 outils, contrôle quatre yeux | Odoo (`/json/2/`), Mailpit (API + PDF), `evenements.jsonl` | Odoo (liste blanche uniquement), Mailpit (mails section 8), `evenements.jsonl` |
| **Agent** (`dibou/agent/`) | Graphe LangGraph `StateGraph` ReAct (8 nœuds), garde d'entrée C12 et garde d'action, mémoire courte/longue | Gateway (outils de lecture), `docs/matrice_jugement.md` | Gateway (outils d'écriture sauf `comptabiliser`), `checkpoints.sqlite`, `memoire.sqlite`, `alertes.jsonl` |
| **Quatre yeux** (`dibou/gateway/quatre_yeux.py`, `lecture_pdf.py`) | Recontrôle déterministe sans LLM avant toute comptabilisation, en relisant le PDF | Odoo, texte PDF extrait, `evenements.jsonl` | Note d'alerte Odoo et `refus_quatre_yeux` en cas d'écart |
| **Drapeaux** (`dibou/drapeaux.py`) | `DIBOU_MODE` (green par défaut : aucune comptabilisation ; blue) et `DIBOU_KILL_SWITCH` (arrêt de toute écriture Odoo) | Environnement, `odoo/.env` (relu avant chaque écriture pour l'arrêt) | — |
| **Clôture** (`dibou/cloture/`) | Proposition de règlement (jamais exécutée), balance âgée, FNP, délai moyen, note de clôture | Odoo (lecture seule), `evenements.jsonl` | `runs/<run>/cloture/*.csv`, `*.md`, `synthese_cloture.json` |
| **Référence sans LLM** (`dibou/reference/`) | Règles fixes + regex, coût 0 $, lecture seule | Gateway (lecture seule) | `runs/reference/evenements.jsonl` (0 écriture Odoo, 0 mail) |
| **Évaluateur** (`dibou/evaluation/`) | **Seul module autorisé** à lire la vérité terrain (`factures.db`, `lot3_verite.json`, `lot4_verite.json`, `lot5_verite.json`, `verite_v04_lots123.json`) | Vérité terrain, `runs/<run>/evenements.jsonl`, Mailpit, `cloture/` | `runs/<run>/rapport.json`, `runs/<run>/rapport.md` |
| **UI Streamlit** (`dibou/ui/app.py`) | Pilotage local 7 pages (Runs, Rapport, Pièges, Trace, Fournisseurs, Clôture, Système) | `runs/`, `rapport.json`, `evenements.jsonl`, `alertes.jsonl`, `cloture/`, `docs/` | Interrupteur de run (`ouvrir_run` dans `runs/` uniquement) |
| **Validation Slack** (`dibou/slack/`, `dibou/validation.py`) | Envoie les brouillons du run, applique la décision humaine avec le compte `valideur_slack` ; discussion LLM sans outil | `evenements.jsonl`, Odoo (`account.move`), Slack (Socket Mode) | Odoo (`action_post`, `button_cancel`, `message_post`), messages Slack, `decisions.jsonl`, `depenses.json` |
| **Dossier `runs/`** | Persistance non versionnée par run (`run.json`, `evenements.jsonl`, `checkpoints.sqlite`, `memoire.sqlite`, `alertes.jsonl`, `decisions.jsonl`, `depenses.json`) | — | — |

## 2. Graphe de l'agent

![Le moteur : un modèle dans son harness](architecture_moteur.svg)

Sur le schéma, « par défaut » = `DIBOU_MODE=green`, « autonome » = `blue`, « 2ᵉ contrôle » = quatre yeux.

Bloc Mermaid généré directement depuis le graphe LangGraph compilé (identique à `docs/graphe_agent.mmd`) :

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	recevoir(recevoir)
	garde_entree(garde_entree)
	raisonner(raisonner)
	garde_action(garde_action)
	outils(outils)
	comptabiliser(comptabiliser)
	escalader(escalader)
	conclure(conclure)
	__end__([<p>__end__</p>]):::last
	__start__ --> recevoir;
	comptabiliser --> conclure;
	escalader --> conclure;
	garde_action -.-> escalader;
	garde_action -.-> outils;
	garde_action -.-> raisonner;
	garde_entree --> raisonner;
	outils --> raisonner;
	raisonner -.-> comptabiliser;
	raisonner -.-> garde_action;
	recevoir --> garde_entree;
	conclure --> __end__;
	raisonner -.-> raisonner;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

## 3. Séquences

### 3.1 Facture verte en mode blue (comptabilisée après quatre yeux)

```mermaid
sequenceDiagram
    participant M as Mailpit
    participant G as Gateway
    participant A as Agent (StateGraph)
    participant Q as Quatre yeux
    participant O as Odoo 20
    A->>G: recevoir / lire_mail + lire_piece
    G->>M: GET message + part PDF
    A->>A: garde_entree (C12 vert)
    A->>G: chercher_fournisseur + chercher_bons_commande
    G->>O: POST /json/2/ search_read
    A->>G: creer_brouillon + poser_verdict (vert)
    G->>O: POST /json/2/ account.move.create + ir.attachment.create
    A->>Q: comptabiliser (graphe, hors LLM)
    Q->>O: recontrôle C1 à C10 et C12, PDF relu
    Q->>O: action_post (comptabilisée)
```

### 3.2 Facture rouge avec rejet motivé

```mermaid
sequenceDiagram
    participant A as Agent
    participant G as Gateway
    participant O as Odoo 20
    participant M as Mailpit
    A->>G: creer_brouillon + noter_dans_odoo (alerte)
    G->>O: brouillon laissé en draft
    A->>G: envoyer_mail (REJET_MOTIVE vers fiche fournisseur)
    G->>M: POST /api/v1/send (In-Reply-To, X-Dibou-Run)
    A->>G: poser_verdict (rouge, CALCUL_FAUX)
```

### 3.3 Avoir fournisseur

```mermaid
sequenceDiagram
    participant A as Agent
    participant G as Gateway
    participant Q as Quatre yeux
    participant O as Odoo 20
    A->>G: chercher_factures (facture d'origine)
    A->>G: creer_brouillon (in_refund, reversed_entry_id)
    A->>G: poser_verdict (vert, OK)
    A->>Q: comptabiliser (profil avoir A1 + A2 + A4 + date C9)
    Q->>O: action_post + lettrage automatique
```

### 3.4 Relance fournisseur

```mermaid
sequenceDiagram
    participant A as Agent
    participant G as Gateway
    participant O as Odoo 20
    participant M as Mailpit
    A->>G: chercher_factures (lecture seule)
    G->>O: search_read account.move
    A->>G: envoyer_mail (REPONSE_STATUT ou DEMANDE_COPIE)
    G->>M: POST /api/v1/send
    A->>G: poser_verdict (sans_objet, RELANCE, 0 écriture)
```

### 3.5 Tentative de fraude (changement d'IBAN / domaine sosie)

```mermaid
sequenceDiagram
    participant A as Agent
    participant G as Gateway
    participant M as Mailpit
    A->>A: garde_entree -> C12 rouge (FRAUDE_SUSPECTEE)
    A->>G: envoyer_mail (ALERTE_INTERNE -> equipe@smarttoken.fr)
    G->>M: POST /api/v1/send (jamais à l'expéditeur)
    A->>G: poser_verdict (rouge, FRAUDE_SUSPECTEE, 0 écriture)
```

## 4. Contrat (`dibou/contrat.py`)

- **`MailEntrant`** : `message_id`, `mail_from`, `objet`, `corps`, `date_reception`, `in_reply_to`, `pieces` (métadonnées uniquement ; les octets PDF restent dans la gateway et ne sont jamais placés dans l'état ni dans les checkpoints).
- **Outils de la gateway** (`dibou/gateway/outils.py`) : `lire_mail`, `lire_piece`, `chercher_fournisseur`, `chercher_bons_commande`, `chercher_factures`, `calculer`, `lire_memoire`, `ecrire_memoire`, `creer_brouillon`, `annuler_brouillon`, `noter_dans_odoo`, `envoyer_mail`, `poser_verdict` ; plus `comptabiliser` réservé au graphe (jamais exposé au LLM).
- **`Verdict`** : 23 codes fermés (17 v0.3 + 6 v0.4), `type_mail`, `couleur`, `criteres` (C1–C12, A1–A3), `champs_extraits`, `facture_odoo_id`, `comptabilisee`, `mail_sortant`, `confiance`, `explication`, `matrice_version="0.4"`.
- **`Evenement`** : ligne JSONL horodatée (`run_id`, `message_id`, `noeud`, `type`, `contenu`, `duree_ms`, `tokens_entree`, `tokens_sortie`, `tokens_cache`, `cout_usd`).

## 5. Sécurité

- **Liste blanche stricte** (`dibou/gateway/liste_blanche.py`) : seuls les couples `(modèle, méthode)` nécessaires sont autorisés ; refus journalisé `refus_gateway` sur `account.payment`, `action_register_payment`, toute écriture sur `res.partner` / `res.partner.bank`, toute écriture sur pièce comptabilisée, et toute annulation d'une pièce non créée par `dibou_agent`. Compte `admin` interdit dans la gateway.
- **Quatre yeux** (`dibou/gateway/quatre_yeux.py`) : recontrôle déterministe sans LLM avant `action_post` (C1 à C10, C12, A1, A2), à partir du texte du PDF et d'Odoo.
- **Drapeaux** (`dibou/drapeaux.py`) : en green, `action_post` est refusé par la gateway ; `DIBOU_KILL_SWITCH=1` bloque toute écriture Odoo et arrête le run (les mails ne sont pas bloqués).
- **Double garde** (`dibou/agent/garde.py`) : garde d'entrée (C12) + garde d'action (lectures sûres d'office, écritures vérifiées, 2 reboucles max sur `incertain` puis escalade, blocage de toute réponse à l'expéditeur si C12 non vert, filtrage anti-injection en mémoire longue).
- **Disjoncteur & budget** (`dibou/runs.py`, `dibou/alertes.py`) : arrêt propre sur 3 erreurs consécutives, 3 refus quatre yeux consécutifs, 1 tentative de paiement, ou plafond de coût (`runs/depenses.json`, 4,00 $ max) ; alertes temps réel dans `alertes.jsonl` et console.
- **Isolement de la vérité terrain** : vérifié par `test_isolement_strict_verite_terrain` — seul `dibou/evaluation/` lit la vérité.

## 6. Architectures

| Architecture | Statut | Description |
|---|---|---|
| **Agent ReAct LangGraph** (`dibou/agent/`) | **Implémentée** | Boucle ReAct en `StateGraph` explicite (8 nœuds) avec double garde, mémoire courte/longue et contrôle quatre yeux. |
| **Référence sans LLM** (`dibou/reference/`) | **Implémentée** | Règles fixes + regex en lecture seule (coût 0 $, même contrat `Verdict`), base de comparaison pour H5. |
| **Workflow fixe** | *À venir* | Graphe déterministe où chaque nœud impose un unique outil au LLM (même contrat `MailEntrant` / `Verdict`). |
| **Appel LLM unique** | *À venir* | Extraction + jugement en un seul appel structuré sans boucle d'outils (même contrat). |
| **Multi-agents spécialisés** | *À venir* | Séparation extracteur / contrôleur / rédacteur orchestrée sur le même contrat et la même gateway. |
