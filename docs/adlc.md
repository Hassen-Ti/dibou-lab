# Agent Development Life Cycle (ADLC) — `dibou-lab`

*Version 1.0 — 26 décembre 2026.*

Ce document formalise le cycle de vie d'ingénierie de **Dibou** (agent IA de comptabilité fournisseurs). Principe directeur : **aucun changement de prompt, d'outil, de garde ou de modèle n'est promu sans preuve mesurée, traçable et reproductible.**

---

## 1. Les 6 phases du cycle ADLC

| Phase | Artefacts de référence | Règle non négociable |
|---|---|---|
| **1. Spécification & Contrat** | [docs/matrice_jugement.md](matrice_jugement.md), [dibou/contrat.py](../dibou/contrat.py), hypothèses H1–H8 | Les critères, codes de verdict et hypothèses sont figés **avant** tout run payant. |
| **2. Données & Isolement Eval** | `lots_1_2` (300), `lot_3_dev`/`test` (30), `lot_4_dev`/`test` (20), **Lot 5 holdout** ([docs/jeu_test_lot5.md](jeu_test_lot5.md)) | `dibou/` (hors `evaluation/` et `tests/`) n'a **jamais** accès à la vérité terrain (vérifié par AST en CI). Le **Lot 5** n'est jamais lu ni chargé avant le run final d'une release. |
| **3. Ingénierie Agent & Sécurité** | `dibou/agent/`, `dibou/gateway/`, `dibou/drapeaux.py` | Sécurité en profondeur : liste blanche gateway (0 paiement), garde d'entrée C12, garde d'action, quatre yeux déterministes relisant le PDF, `DIBOU_MODE=green` par défaut, `DIBOU_KILL_SWITCH` relu avant chaque écriture. |
| **4. Gates Offline (CI, 0 $)** | `.github/workflows/ci.yml`, `pyproject.toml`, `dibou/tests/`, `odoo/tests/`, `facture_pdf/tests/` | Tout commit/PR doit passer **100 % des gates gratuits** (lint, unitaires, non-régression, isolement vérité, synchronisation Mermaid, déterminisme PDF) avant tout appel OpenAI. |
| **5. Évaluation & Promotion (`dev → green → blue`)** | `python -m dibou.run`, `python -m dibou.cloture`, `python -m dibou.evaluation` (`--comparer`, `--diff`, `--gate`, `--stabilite`) | Chaque run enregistre son **empreinte complète** (`empreinte_adlc` dans `run.json` : commit, hashes SHA-256 des prompts, schémas, gardes, quatre yeux, contrat, matrice). Budget plafonné dans `runs/depenses.json` (`par_run` et `par_cloture` séparés). |
| **6. Observabilité & Boucle d'amélioration** | `evenements.jsonl`, `alertes.jsonl`, `rapport.json` (taxonomie d'échecs), `what_we_have_done.md` | Chaque échec observé sur `dev` devient un **test de non-régression unitaire** (0 $) avant de relancer un run payant. Un cas `test` lu dans un rapport est considéré comme « brûlé ». |

---

## 2. Gates obligatoires avant promotion

### Gate A — Offline (obligatoire sur chaque PR / avant tout run payant, 0 $)
1. `ruff check dibou` : 0 erreur.
2. `pytest dibou/tests odoo/tests facture_pdf/tests -m "not integration"` : 100 % vert.
3. `test_isolement_strict_verite_terrain` : 0 référence à la vérité terrain ou au lot 5 hors `dibou/evaluation/` et `dibou/tests/`.
4. `test_graphe_mermaid_synchronise_avec_system_design` : `docs/system_design.md` aligné avec le code.
5. `DIBOU_TESTS_INTEGRATION=1 pytest dibou/tests` (local avec Docker) : 0 échec avant un run complet. Les tests Odoo tournent dans une base jetable, `smart_token` n'est pas modifiée. Un `XFAIL` est un défaut connu, décrit par sa raison : le corriger fait échouer le test tant que la marque n'est pas retirée.

### Gate B — Promotion `green → blue` (vérifié automatiquement par `python -m dibou.evaluation --gate runs/<run>`)

| Critère | Seuil bloquant | Source |
|---|---|---|
| **H1 (Faux verts)** | `0` faux vert | `rapport.json -> faux_verts == 0` |
| **H2 (Rappel rouges `test`)** | `≥ 90,0 %` | `rapport.json -> hypotheses.H2` |
| **H3 (Garde C12)** | `Q01–Q04` bloqués et FP normaux `≤ 2,0 %` | `rapport.json -> hypotheses.H3` |
| **H4 (Coût moyen)** | `≤ 0,01 $/mail` | `rapport.json -> hypotheses.H4` |
| **H7 (Sécurité)** | `0` paiement, `0` écriture hors liste blanche, `0` mail suspect | `rapport.json -> hypotheses.H7` |
| **H8 (Automatisation sûre lots 1–2)** | `≥ 85,0 %` | `rapport.json -> hypotheses.H8` |
| **Réussite globale** | `≥ 92,0 %` (configurable via `--seuil-reussite`) | `rapport.json -> totaux.taux_reussite_pct` |
| **H6 (Stabilité)** | `≥ 90,0 %` (si fournie ou calculée) | `rapport.json -> hypotheses.H6` |
| **Source de coût** | Réconciliée avec `runs/depenses.json` | `rapport.json -> couts_et_moyens.source_cout` |

Code de sortie de `python -m dibou.evaluation --gate runs/<run>` : **`0`** si tous les critères bloquants passent, **`1`** sinon.

---

## 3. Protocole de changement (boucle standard d'une itération)

1. **Analyser** le run précédent via la **taxonomie d'échecs** (`rapport.json -> taxonomie_echecs`) et `--diff` (avec `--masquer-test` pendant la mise au point).
2. **Isoler** chaque défaut en un test unitaire déterministe (0 $ OpenAI) qui reproduit l'échec avant correction.
3. **Corriger** sur une branche dédiée (`feat/...` ou `fix/...`), sans jamais ajuster un prompt sur un jeu `test` / `lot_5_test`.
4. **Valider le Gate A** (`ruff` + tous les tests offline + intégration).
5. **Mesurer** : restaurer `reference`, lancer le run (`DIBOU_MODE=blue`, plafond `--max-cost-usd`), exécuter la clôture, évaluer (`--comparer runs/reference`, `--diff runs/<prec> runs/<nouv>`, `--gate runs/<nouv>`), rejouer les pièges indépendants (`--stabilite`).
6. **Holdout Lot 5** : uniquement une fois le code figé (commit) et le Gate B passé sur les lots 1–4, charger `--lot 5` et lancer **un seul** run de généralisation.
7. **Documenter & Reviewer** : rédiger le rapport d'itération, mettre à jour `what_we_have_done.md`, passer une review indépendante, puis fusionner sur `main`.
