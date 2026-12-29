# Backlog — dibou-lab

*Mis à jour le 29 décembre 2026 — Phase 1 terminée (Itérations 1 & 2), itération 3 corrigée mais non mesurée, validation dans Slack en service.*

**Objectif** : dibou-lab est un **labo / portfolio** qui **mesure le travail réel d'un agent** de comptabilité fournisseurs : justesse, coût, temps, appels d'outils, stabilité.
**Règle** : l'architecture ne grandit pas plus vite que la preuve. Tout ajout répond à un besoin de mesure.
**Finalité** : Dibou remplace la comptabilité fournisseurs, paiement exclu (il le prépare, l'humain paie).
**Choix** : OpenAI seul, modèle `gpt-6-luna` · un agent ReAct LangGraph · référence sans LLM pour comparer · gateway (outils, liste blanche, journal) · agent 1 (workflow fixe) plus tard · canal PDF d'abord, Factur-X ensuite.

| Statut | Signification | Nombre |
|---|---|---|
| ✅ Fait | Terminé et vérifié | 46 |
| 🔄 En cours | Quelqu'un travaille dessus | 0 |
| ⬜ Pas encore fait | Pas démarré | 14 |
| ❌ Erreur | Cassé, à corriger | 0 |
| ➖ Écarté | Retiré ou fusionné dans un autre ticket | 18 |

**Qui** : Toi · Claude (conception, revue) · Antigravity (les 7 goals de la phase 1) · Grok Build (données) — répartition proposée.
**Lecture** : les tickets sont classés par ordre de priorité, le plus urgent en haut. Le numéro est un identifiant, pas un rang.
**Feature flags** : [feature_flags.md](feature_flags.md)
**Détails, décisions et risques** : [docs/backlog_v0.1_archive.md](docs/backlog_v0.1_archive.md)

---

## 1. À traiter tout de suite (en cours et erreurs)

*Aucun ticket en cours ni en erreur.*

---

## 2. Phase 1 — Dibou remplace la comptabilité fournisseurs (paiement exclu)

*Un seul `/goal` envoyé à Antigravity, qui suit [docs/prompts/antigravity/tasklist.md](docs/prompts/antigravity/tasklist.md) : 7 goals par famille, chacun détaillé dans `goal_N.md`, relu par un subagent de review puis commité en local. Hypothèses H1 à H8 fixées avant tout run.*

| # | Statut | Ticket | Terminé quand… | Qui |
|---|---|---|---|---|
| 72 | ✅ Fait | Goal 1 — Données : lot 4 (20 mails pièges) et matrice v0.4 | Avoirs, relances, non-factures, fraude, injections, rectificative, escompte, acquittée, anglais ; vérité `lot4_verite.json` ; chargés dans Odoo et Mailpit ; lots 1 à 3 inchangés. [goal_1.md](docs/prompts/antigravity/goal_1.md), [pieges_lot4.md](docs/pieges_lot4.md) | Antigravity |
| 73 | ✅ Fait | Goal 2 — Socle et sécurité : gateway, accès, quatre yeux | Compte `dibou_agent`, instantané Odoo, contrat, outils, liste blanche (paiement refusé), quatre yeux avant comptabilisation, mails sortants encadrés, journal. [goal_2.md](docs/prompts/antigravity/goal_2.md) | Antigravity |
| 74 | ✅ Fait | Goal 3 — Agent comptable : LangGraph ReAct, garde, mémoire, traces | `StateGraph` pour tous les types de mails, garde d'entrée (C12) et d'action, mémoire, interrupteur, disjoncteur, événements ; tests avec LLM simulé. [goal_3.md](docs/prompts/antigravity/goal_3.md) | Antigravity |
| 75 | ✅ Fait | Goal 4 — Fin de chaîne : paiement préparé et clôture | Proposition de règlement (jamais exécutée), balance âgée, factures non parvenues, note de clôture. [goal_4.md](docs/prompts/antigravity/goal_4.md) | Antigravity |
| 76 | ✅ Fait | Goal 5 — Mesure : référence sans LLM et évaluateur | Référence à règles fixes ; évaluateur (jugement, saisie, action, faux verts, coût, tokens par tâche réussie, H1 à H8, stabilité). [goal_5.md](docs/prompts/antigravity/goal_5.md) | Antigravity |
| 78 | ✅ Fait | Goal 6 — Pilotage : UI, system design, alertes | UI Streamlit en 7 pages avec interrupteur ; `docs/system_design.md` synchronisé avec le code ; alertes du run. [goal_6.md](docs/prompts/antigravity/goal_6.md) | Antigravity |
| 79 | ✅ Fait | Goal 7 — Runs réels et rapport final | Essai et projection, run complet des 350 mails sous 3,00 $, clôture, évaluation, stabilité, `docs/rapport_final.md` (+ Itération 2 `docs/rapport_iter2.md`). [goal_7.md](docs/prompts/antigravity/goal_7.md) | Antigravity |

---

## 3. Phase 2 — Enrichir le jeu de test, puis benchmark 2

*Seulement après le rapport du benchmark 1.*

| # | Statut | Ticket | Terminé quand… | Qui |
|---|---|---|---|---|
| 82 | ⬜ Pas encore fait | Mesurer l'itération 3 | Run complet des 350 mails en `blue`, évalué et comparé à la référence sans LLM corrigée ; score écrit dans [docs/journal_iterations.md](docs/journal_iterations.md) | Claude + Toi |
| 66 | ⬜ Pas encore fait | Factures sans bon de commande | Abonnements, énergie, SaaS, télécom : un lot avec sa vérité ; chargé dans Mailpit ; lots existants inchangés | Grok Build |
| 67 | ⬜ Pas encore fait | Vraies factures anonymisées | 10 à 20 factures réelles, anonymisées, avec leur vérité écrite à la main | Toi + Claude |
| 68 | ⬜ Pas encore fait | 50 pièges écrits à l'aveugle | Écrits sans voir les agents ni leurs prompts ; vérité écrite ; jeux dev et test séparés | Grok Build |
| 59 | ⬜ Pas encore fait | Canal PA : les factures au format Factur-X (EN 16931) | Une Factur-X par facture, XML valide (XSD), identique à la base au centime ; vérité du canal PA écrite ; lus depuis un dossier ; lots et PDF existants inchangés. Prompt : [docs/prompts/grok/grok_canal_pa_facturx.md](docs/prompts/grok/grok_canal_pa_facturx.md) | Grok Build |
| 69 | ⬜ Pas encore fait | Benchmark 2 | Agent rejoué sur le jeu enrichi, puis sur le canal Factur-X ; rapport écrit : effet du jeu enrichi et travail retiré à l'agent par Factur-X | Claude + Grok Build |
| 20 | ⬜ Pas encore fait | Finaliser le persona | Fournisseurs incohérents (Alimenta, ChimiePro, HydroTech) tranchés ; chaque manager rattaché à une BU | Claude + Toi |

---

## 4. Plus tard — seulement si une mesure le justifie

| # | Statut | Ticket | Terminé quand… | Qui |
|---|---|---|---|---|
| 70 | ⬜ Pas encore fait | Agents 2 (un appel LLM) et 4 (multi-agents) | Mêmes outils et même contrat ; comparés à l'agent ReAct et à l'agent 1 sur le même jeu | Grok Build |
| 48 | ✅ Fait | Socle des feature flags (`DIBOU_MODE`, `DIBOU_KILL_SWITCH`) | Lus depuis l'environnement / `odoo/.env` ; valeur absente ou invalide = valeur sûre (testé dans `test_drapeaux_unit.py`). *Reste : `DIBOU_WRITE_LEVEL` et identifiants Odoo distincts.* | Claude |
| 60 | ⬜ Pas encore fait | Plateforme agréée simulée (Docker) | Un service local met les Factur-X à disposition et reçoit les statuts du cycle de vie ; seulement si la lecture depuis un dossier ne suffit plus | Antigravity |
| 55 | ⬜ Pas encore fait | Interface des feature flags | Commande `dibou flags list/set` ; mode blue et coupe-circuit avec confirmation et trace au journal ; Dibou ne peut pas les modifier | Grok Build |
| 49 | ⬜ Pas encore fait | Déclencheur d'événements (`DIBOU_TRIGGER`) | Dibou se réveille à l'arrivée d'un nouveau mail ; chaque mail traité une seule fois ; plafond par heure ; rattrapage au démarrage | Grok Build |
| 34 | ⬜ Pas encore fait | Comparer blue et green | Même lot rejoué deux fois ; écarts mesurés par champ | Claude + Grok Build |
| 35 | ⬜ Pas encore fait | Dibou dans Docker, mode ombre, contrôle par sondage | Une commande lance tout ; 1 facture sur 20 revérifiée ; seuil d'alerte actif | Antigravity + Grok Build |
| 62 | ⬜ Pas encore fait | Agent 1 : workflow fixe | L'IA appelle l'outil imposé à chaque nœud d'un graphe séquentiel ; mêmes outils et même contrat que l'agent ReAct ; comparé à lui sur le même jeu | Antigravity |

---

## 5. Écartés

| # | Statut | Ticket | Raison |
|---|---|---|---|
| 23 | ➖ Écarté | Rapprochement et verdict à règles fixes | L'agent 1 est un workflow fixe où l'IA appelle les outils, pas un jeu de règles |
| 25 | ➖ Écarté | Journal des décisions | Fusionné dans le journal de la gateway (61) |
| 26 | ➖ Écarté | Ajouter l'IA sur les cas flous | Sans objet : les deux agents utilisent l'IA |
| 27 | ➖ Écarté | Comparer règles fixes et IA | Remplacé par les rapports des benchmarks 1 et 2 (65, 69) |
| 29 | ➖ Écarté | Mesurer la qualité de la saisie | Fusionné dans le banc de mesure (24) |
| 52 | ➖ Écarté | Tableau de suivi de Dibou | Fusionné dans le banc de mesure (24) et le rapport (65) |
| 58 | ➖ Écarté | Comparer Gemini, Mistral et OpenAI | OpenAI seul (décision 71) |
| 56 | ➖ Écarté | Schéma d'architecture recadré | Fusionné dans le goal 4 (`docs/system_design.md`, graphe généré depuis le code) |
| 21 | ➖ Écarté | Compte Odoo en lecture seule pour la gateway | Remplacé par le compte `dibou_agent` et la liste blanche de la gateway (goal 1) |
| 28 | ➖ Écarté | Relève des mails par la gateway | Fusionné dans le goal 1 |
| 61 | ➖ Écarté | Gateway mince : outils et journal | Fusionné dans le goal 1 |
| 63 | ➖ Écarté | Agent 3 : agent à outils (ReAct) | Fusionné dans le goal 2 (l'agent ReAct LangGraph) |
| 64 | ➖ Écarté | Essai à blanc et budget | Fusionné dans le goal 3 |
| 24 | ➖ Écarté | Banc de mesure | Fusionné dans le goal 3 (évaluateur) |
| 65 | ➖ Écarté | Rapport du benchmark 1 | Fusionné dans le goal 5 (rapport final) |
| 31 | ➖ Écarté | Compte Odoo `dibou_green` : brouillons seulement | Fusionné dans le goal 1 (compte `dibou_agent`) |
| 32 | ➖ Écarté | Saisir les factures en brouillon dans Odoo | Fusionné dans les goals 2 et 5 (l'agent saisit les factures) |
| 33 | ➖ Écarté | Comptabilisation automatique (mode blue) | Fusionné dans les goals 2 et 5 (l'agent comptabilise les factures vertes) |

---

## 6. Fait

| # | Statut | Ticket |
|---|---|---|
| 81 | ✅ Fait | Validation humaine dans Slack : boutons, discussion, compte Odoo à part ; essai réel du 28 décembre 2026 sur 5 factures ([docs/slack.md](docs/slack.md)) |
| 80 | ✅ Fait | Décision (7 décembre 2026) : finalité = **remplacer la comptabilité fournisseurs, paiement exclu** ; goals regroupés par famille (7) ; matrice v0.4 (C12, avoirs, réponses aux fournisseurs, paiement préparé, clôture) ; lot 4 de 20 pièges ; quatre yeux avant comptabilisation ; référence sans LLM ; hypothèses H1 à H8 fixées avant les runs |
| 77 | ✅ Fait | Décision (6 décembre 2026) : la phase 1 construit un agent ReAct LangGraph (boucle, outils, classificateur d'intention, mémoire, traces) qui fait tout le workflow sauf le paiement ; un `/goal` + task list + un fichier par goal, review par subagent ; agent 1 plus tard |
| 19 | ✅ Fait | Contrat commun des agents : écrit dans [goal_1.md](docs/prompts/antigravity/goal_1.md) (`MailEntrant`, outils, `Verdict`, `Evenement`) |
| 71 | ✅ Fait | Décision (6 décembre 2026) : labo / portfolio qui mesure le travail réel d'un agent ; OpenAI seul, modèle `gpt-6-luna` ; agents 1 et 3 ; gateway mince ; PDF puis Factur-X ; benchmark 1 sur le jeu actuel avant tout enrichissement *(agents précisés par la décision 77)* |
| 36 | ✅ Fait | Générateur de données : 200 factures PDF, 200 bons de commande PDF, base SQLite, 20 layouts |
| 37 | ✅ Fait | Docker : PostgreSQL 16 et Odoo 20 CE, volumes persistants |
| 38 | ✅ Fait | Mots de passe sortis du code (`.env` et `.env.example`) |
| 39 | ✅ Fait | Société paramétrée (SIREN, TVA, adresse, euro, français) |
| 40 | ✅ Fait | Modules Facturation, Achats, Localisation France ; plan comptable de 649 comptes ; comptabilité analytique |
| 41 | ✅ Fait | Plan analytique et les 5 BU |
| 42 | ✅ Fait | 40 fournisseurs et leurs IBAN dans Odoo |
| 43 | ✅ Fait | Boîte mail Mailpit (`factures@smarttoken.fr`) |
| 44 | ✅ Fait | Script d'envoi des mails, testé sur 5 factures |
| 45 | ✅ Fait | Dépôt GitHub créé, cloné, `.gitignore` en place, dossiers rangés dans `dibou-lab/` |
| 46 | ✅ Fait | Persona : Dibou défini (agent IA, jamais de paiement, flag blue/green) |
| 47 | ✅ Fait | Décisions d'architecture prises (blue/green, matrice de jugement) |
| 4 | ✅ Fait | Décision : date du jour fictive de l'entreprise = **30 avril 2025** (variable `DIBOU_TODAY`) |
| 5 | ✅ Fait | Décision : Odoo démarre sans aucune facture ; Dibou saisit lui-même les 300 factures (lot 1 puis lot 2) reçues par mail, dans l'ordre des dates |
| 1 | ✅ Fait | Premier commit et push sur GitHub |
| 50 | ✅ Fait | Lot 2 généré : 100 FA + 100 BC (10/03–30/04/2025), délai BC→FA variable 1–21 j, checksum lot 1 inchangé, `generate_lot2.py` + colonne `lot` |
| 10 | ✅ Fait | 12 comptes de charge PCG (6 chiffres) et 13 catégories/articles de dépense créés dans Odoo (`seed_bons_commande.py`) |
| 11 | ✅ Fait | 10 managers créés comme utilisateurs Odoo (droits Achats uniquement, 0 droit Facturation) et rattachés aux 300 BC (`seed_managers.py`) |
| 12 | ✅ Fait | 300 bons de commande (lots 1 et 2) importés et confirmés dans Odoo, 0 écart de totaux vs SQLite au centime, aucune facture dans Odoo (`seed_bons_commande.py`) |
| 9 | ✅ Fait | `send_factures_mail.py` rendu idempotent via l'API Mailpit (`MessageID`) : 2 exécutions consécutives donnent 300 mails, pas 600 |
| 14 | ✅ Fait | 300 factures PDF (lots 1 et 2) envoyées dans Mailpit (`factures@smarttoken.fr`), classées par date d'émission (19/01/2024 → 30/04/2025) |
| 2 | ✅ Fait | `seed_referentiels.py` vérifié : SIRET & BIC confirmés sur F-001/F-002/F-003, second lancement sans doublon (5 BU, 40 fournisseurs, 40 IBAN) |
| 3 | ✅ Fait | `pypdf>=4.0` ajouté à `facture_pdf/requirements.txt` ; `facture_pdf/verify.py` passe 5/5 (300 PDF, 0 écart BC≠FA) |
| 7 | ✅ Fait | Versions Docker figées dans `odoo/docker-compose.yml` (`postgres:16.16`, `odoo:20.0-20261123`, `axllent/mailpit:v1.34.1`) |
| 8 | ✅ Fait | Ports Docker restreints à `127.0.0.1` uniquement (`8069`, `8025`, `1025`) et `ODOO_URL=http://127.0.0.1:8069` |
| 15 | ✅ Fait | Script de contrôle global `odoo/scripts/check_env.py` : 26/26 contrôles au vert (Odoo, BU, fournisseurs, managers, 300 BC au centime, compta équilibrée, 300 mails Mailpit) |
| 16 | ✅ Fait | Commande unique idempotente `odoo/scripts/setup_env.py` testée et validée de bout en bout |
| 6 | ✅ Fait | `README.md` d'installation de zéro rédigé à la racine du dépôt |
| 17 | ✅ Fait | Circuit achats → facture → paiement, acteurs et séparation des tâches : [docs/circuit_achats.md](docs/circuit_achats.md) |
| 18 | ✅ Fait | Matrice de jugement v0.2 approuvée (11 critères, montant entre 50 et 500 €) : [docs/matrice_jugement.md](docs/matrice_jugement.md) |
| 53 | ✅ Fait | Lot 3 généré : 30 factures pièges (15 rouges, 10 oranges, 5 verts ; dev / test 15 / 15), 25 BC, fichier de vérité `lot3_verite.json`, lots 1 et 2 inchangés, relançable (`generate_lot3.py`) |
| 54 | ✅ Fait | Lot 3 chargé dans Odoo (25 BC → 325/325 confirmés, rattachés aux managers, 0 écart) et Mailpit (30 mails pièges → 330/330, doublon exact P09 inclus, idempotent) ; `check_env.py` mis à jour (26/26 OK) |
| 57 | ✅ Fait | Décision : modèles d'IA testés = Gemini, Mistral et OpenAI *(remplacée par la décision 71 : OpenAI seul)* |
