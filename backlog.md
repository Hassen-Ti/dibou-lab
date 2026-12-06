# Backlog — dibou-lab

*Mis à jour le 6 décembre 2026 — recadrage après l'audit produit*

**Objectif** : dibou-lab est un **labo / portfolio** qui **mesure le travail réel d'un agent** de comptabilité fournisseurs : justesse, coût, temps, appels d'outils, stabilité.
**Règle** : l'architecture ne grandit pas plus vite que la preuve. Tout ajout répond à un besoin de mesure.
**Choix** : OpenAI seul, modèle `gpt-6-luna` · 2 agents (1 : workflow fixe, 3 : agent à outils) · gateway mince (outils + journal) · canal PDF d'abord, Factur-X ensuite.

| Statut | Signification | Nombre |
|---|---|---|
| ✅ Fait | Terminé et vérifié | 34 |
| 🔄 En cours | Quelqu'un travaille dessus | 1 |
| ⬜ Pas encore fait | Pas démarré | 25 |
| ❌ Erreur | Cassé, à corriger | 0 |
| ➖ Écarté | Retiré ou fusionné dans un autre ticket | 7 |

**Qui** : Toi · Claude (conception, revue) · Antigravity (environnement, Odoo, goals A et B de la phase 1) · Grok Build (données) — répartition proposée.
**Lecture** : les tickets sont classés par ordre de priorité, le plus urgent en haut. Le numéro est un identifiant, pas un rang.
**Feature flags** (prévus plus tard) : [feature_flags.md](feature_flags.md)
**Détails, décisions et risques** : [docs/backlog_v0.1_archive.md](docs/backlog_v0.1_archive.md)

---

## 1. À traiter tout de suite (en cours et erreurs)

| # | Statut | Ticket | Terminé quand… | Qui |
|---|---|---|---|---|
| 56 | 🔄 En cours | Schéma d'architecture recadré | `docs/architecture_globale.svg` montre : écosystème, gateway mince (outils + journal), agents 1 et 3, OpenAI, banc de mesure ; validé par toi | Claude + Toi |

---

## 2. Phase 1 — Benchmark 1 : agent 1 contre agent 3 sur le jeu actuel (330 mails PDF)

*Les deux agents traitent les 330 factures dans l'ordre des dates et posent un verdict. Rien n'est écrit dans Odoo. Le jeu de test n'est pas enrichi avant la fin de cette phase.*

*Découpage : **goal A** (21, 28) puis **goal B** (61, 62, 64), envoyés à Antigravity ; le contrat (19) est écrit pendant le goal A et doit être validé avant le goal B. Prompts : [docs/prompts/antigravity/](docs/prompts/antigravity/).*

| # | Statut | Ticket | Terminé quand… | Qui |
|---|---|---|---|---|
| 21 | ⬜ Pas encore fait | Compte Odoo en lecture seule pour la gateway | La gateway lit Odoo avec ce compte ; une tentative d'écriture est refusée (test automatique) | Antigravity (goal A) |
| 28 | ⬜ Pas encore fait | Relève des mails par la gateway | Les 330 mails sont lus dans Mailpit, mis au format commun et remis à l'agent dans l'ordre des dates ; chaque mail une seule fois (`Message-ID`) | Antigravity (goal A) |
| 19 | ⬜ Pas encore fait | Contrat commun des agents | Écrit et validé par toi : format d'entrée (expéditeur, date de réception, PDF) ; chaque outil avec ses paramètres et sa réponse ; verdict (couleur, C1–C11 avec statut et preuve, confiance) dans une liste fermée ; ordre de traitement par date | Claude (pendant le goal A) |
| 61 | ⬜ Pas encore fait | Gateway mince : outils et journal | Les outils du contrat répondent (fournisseur, bons de commande, factures déjà traitées, verdict, appel du modèle) ; chaque appel est écrit dans un journal JSONL : agent, outil, entrée, sortie, durée, tokens, coût ; la clé OpenAI reste dans la gateway | Antigravity (goal B) |
| 62 | ⬜ Pas encore fait | Agent 1 : workflow fixe | Graphe séquentiel de nœuds ; à chaque nœud, l'IA appelle l'outil imposé ; un verdict au format du contrat pour chaque facture | Antigravity (goal B) |
| 64 | ⬜ Pas encore fait | Essai à blanc et budget | Les deux agents sur 5 factures ; coût et temps mesurés ; projection écrite pour 330 × 2 agents (+ rejeux du lot 3), sous 5 $ ; tarif de `gpt-6-luna` relevé sur la page officielle d'OpenAI, avec sa date ; arrêt automatique au-delà d'un plafond de dépense | Antigravity (goal B) + Claude |
| 63 | ⬜ Pas encore fait | Agent 3 : agent à outils (ReAct) | L'IA choisit elle-même l'outil suivant ; mêmes outils et même contrat que l'agent 1 ; plafond d'appels par facture | Grok Build |
| 24 | ⬜ Pas encore fait | Banc de mesure | Compare le journal à la vérité (`factures.db`, `lot3_verite.json`) : rappel sur les rouges, faux verts, résultat par critère C1–C11, précision des champs extraits par layout, coût, temps et appels d'outils par facture ; stabilité (lot 3 rejoué 3 fois) ; score final sur le jeu test du lot 3 et les lots 1–2, le jeu dev servant à la mise au point | Grok Build |
| 65 | ⬜ Pas encore fait | Rapport du benchmark 1 | Tableau agent 1 contre agent 3 et conclusions écrites : ce que coûte et ce qu'apporte l'autonomie ; limites du jeu actuel notées | Claude + Toi |

---

## 3. Phase 2 — Enrichir le jeu de test, puis benchmark 2

*Seulement après le rapport du benchmark 1.*

| # | Statut | Ticket | Terminé quand… | Qui |
|---|---|---|---|---|
| 66 | ⬜ Pas encore fait | Factures sans bon de commande | Abonnements, énergie, SaaS, télécom : un lot avec sa vérité ; chargé dans Mailpit ; lots existants inchangés | Grok Build |
| 67 | ⬜ Pas encore fait | Vraies factures anonymisées | 10 à 20 factures réelles, anonymisées, avec leur vérité écrite à la main | Toi + Claude |
| 68 | ⬜ Pas encore fait | 50 pièges écrits à l'aveugle | Écrits sans voir les agents ni leurs prompts ; vérité écrite ; jeux dev et test séparés | Grok Build |
| 59 | ⬜ Pas encore fait | Canal PA : les factures au format Factur-X (EN 16931) | Une Factur-X par facture, XML valide (XSD), identique à la base au centime ; vérité du canal PA écrite ; lus depuis un dossier ; lots et PDF existants inchangés. Prompt : [docs/prompts/grok/grok_canal_pa_facturx.md](docs/prompts/grok/grok_canal_pa_facturx.md) | Grok Build |
| 69 | ⬜ Pas encore fait | Benchmark 2 | Agents 1 et 3 rejoués sur le jeu enrichi, puis sur le canal Factur-X ; rapport écrit : effet du jeu enrichi et travail retiré à l'agent par Factur-X | Claude + Grok Build |
| 20 | ⬜ Pas encore fait | Finaliser le persona | Fournisseurs incohérents (Alimenta, ChimiePro, HydroTech) tranchés ; chaque manager rattaché à une BU | Claude + Toi |

---

## 4. Plus tard — seulement si une mesure le justifie

| # | Statut | Ticket | Terminé quand… | Qui |
|---|---|---|---|---|
| 70 | ⬜ Pas encore fait | Agents 2 (un appel LLM) et 4 (multi-agents) | Mêmes outils et même contrat ; comparés aux agents 1 et 3 sur le même jeu | Grok Build |
| 31 | ⬜ Pas encore fait | Compte Odoo `dibou_green` : brouillons seulement | Il crée et modifie des brouillons et joint le PDF ; toute validation est refusée (test automatique) | Antigravity + Grok Build |
| 32 | ⬜ Pas encore fait | Saisir les factures en brouillon dans Odoo | Dans l'ordre des dates, PDF joint, bon de commande lié ; relancer ne crée aucun doublon ; verdict et explication visibles sur la facture | Grok Build |
| 48 | ⬜ Pas encore fait | Socle des feature flags (`DIBOU_MODE`, `DIBOU_WRITE_LEVEL`, `DIBOU_KILL_SWITCH`) | Lus depuis l'environnement ; valeur absente ou invalide = valeur sûre (testé) ; chaque décision enregistre leurs valeurs | Grok Build |
| 60 | ⬜ Pas encore fait | Plateforme agréée simulée (Docker) | Un service local met les Factur-X à disposition et reçoit les statuts du cycle de vie ; seulement si la lecture depuis un dossier ne suffit plus | Antigravity |
| 55 | ⬜ Pas encore fait | Interface des feature flags | Commande `dibou flags list/set` ; mode blue et coupe-circuit avec confirmation et trace au journal ; Dibou ne peut pas les modifier | Grok Build |
| 49 | ⬜ Pas encore fait | Déclencheur d'événements (`DIBOU_TRIGGER`) | Dibou se réveille à l'arrivée d'un nouveau mail ; chaque mail traité une seule fois ; plafond par heure ; rattrapage au démarrage | Grok Build |
| 33 | ⬜ Pas encore fait | Comptabilisation automatique (mode blue) | Compte `dibou_blue` avec le droit de valider ; seules les factures vertes sont comptabilisées ; coupe-circuit vers green | Antigravity + Grok Build |
| 34 | ⬜ Pas encore fait | Comparer blue et green | Même lot rejoué deux fois ; écarts mesurés par champ | Claude + Grok Build |
| 35 | ⬜ Pas encore fait | Dibou dans Docker, mode ombre, contrôle par sondage | Une commande lance tout ; 1 facture sur 20 revérifiée ; seuil d'alerte actif | Antigravity + Grok Build |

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

---

## 6. Fait

| # | Statut | Ticket |
|---|---|---|
| 71 | ✅ Fait | Décision (6 décembre 2026) : labo / portfolio qui mesure le travail réel d'un agent ; OpenAI seul, modèle `gpt-6-luna` ; agents 1 et 3 ; gateway mince ; PDF puis Factur-X ; benchmark 1 sur le jeu actuel avant tout enrichissement |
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
