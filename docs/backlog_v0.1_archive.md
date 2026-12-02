# Backlog — `dibou-lab`

*Version 0.1 — 2 décembre 2026 — à maintenir à chaque fin de ticket (avec `what_we_have_done.md`).*

**Produit** : Dibou, agent IA de comptabilité fournisseurs, testé dans une entreprise fictive (*What is a Smart Token SAS*) simulée sur Odoo 20 Community, en local.
**Périmètre du circuit facture** : réception → saisie en brouillon → rapprochement → verdict/alerte → comptabilisation. **Jamais le paiement.**

---

## 0. Comment lire ce document

### Rôles

| Rôle | Qui | Responsabilité |
|---|---|---|
| Product owner / validateur | Toi | Priorités, décisions, fusion dans `main`, validation finale (mode green) |
| Architecte / relecteur | Claude | Specs, prompts, revue de diffs, critères d'acceptation, prévalidation (mode green) |
| Dev A | Antigravity | Proposé : environnement, Odoo, scripts de chargement, Docker |
| Dev B | Grok Build | Proposé : code de l'agent Dibou |

> Règle : un seul dev par ensemble de fichiers à la fois. Chaque dev travaille dans son propre worktree.

### Légende

| Champ | Valeurs |
|---|---|
| **Statut** | `DONE` · `VERIFY` (fait mais à contrôler) · `TODO` · `BLOCKED` · `LATER` (hors périmètre actuel) |
| **Priorité** | `P0` bloquant · `P1` nécessaire au jalon · `P2` utile · `P3` confort |
| **Taille** | `S` ≤ ½ jour · `M` 1–2 jours · `L` ≥ 3 jours |
| **Type** | `feat` · `fix` · `chore` · `doc` · `decision` · `spike` |

### Definition of Ready (un ticket peut démarrer si…)
- ses critères d'acceptation sont écrits et testables ;
- ses dépendances sont `DONE` ;
- un owner est assigné ;
- aucun autre ticket en cours ne touche les mêmes fichiers.

### Definition of Done (un ticket est terminé si…)
- travail fait sur une branche `feat/DL-xxx-slug` (ou `fix/`, `chore/`, `docs/`), jamais directement sur `main` ;
- chaque critère d'acceptation est vérifié, avec la **preuve** (sortie de commande, capture) jointe à la demande de fusion ;
- diff relu par Claude, fusion par toi ;
- aucun secret versionné (`.env`, `odoo.conf`, clés API) ;
- reproductible depuis un clone frais ;
- tout script de chargement est **idempotent** (rejouable sans doublon) ;
- `what_we_have_done.md` et la doc concernée sont à jour.

---

## 1. Décisions prises (ADR résumés)

| ID | Décision | Conséquence |
|---|---|---|
| D-01 | Dibou ne paie **jamais**. | Aucun droit de paiement, aucun ticket de paiement. |
| D-02 | Interrupteur `DIBOU_MODE=blue\|green`, un seul mode actif, **`green` par défaut**. | Absence ou erreur de la variable = mode green. Le mode est écrit dans chaque décision journalisée. |
| D-03 | `green` = Dibou propose, l'équipe projet valide. `blue` = Dibou agit seul. | Étapes concernées : 2 (saisie) et 5 (comptabilisation). |
| D-04 | Le mode choisit les **identifiants Odoo** : `dibou_green` (brouillons) / `dibou_blue` (brouillons + validation). | En green, Dibou est techniquement incapable de comptabiliser. |
| D-05 | Montée en puissance : **V1** contrôleur lecture seule → **V2** saisie simulée (JSON, aucune écriture) → **V3** saisie réelle en brouillon puis comptabilisation. | Chaque version a son critère de sortie. |
| D-06 | La comptabilisation automatique suit une **matrice de jugement** (vert / orange / rouge), un critère rouge suffit à rendre la facture rouge. | La matrice est écrite et versionnée par des humains ; Dibou ne peut pas la modifier. |
| D-07 | SQLite (`factures.db`) = vérité du générateur. Dibou ne lit **jamais** SQLite : uniquement Odoo, la boîte mail et les PDF. | SQLite sert de vérité terrain pour les évaluations. |
| D-08 | Dibou ne modifie jamais les fiches fournisseurs. Un IBAN différent de la fiche = alerte, jamais une mise à jour. | |
| D-09 | En mode green, la validation est faite par l'équipe projet : prévalidation par Claude, décision finale humaine. | Le journal note **qui** a validé (toi ou Claude). |
| D-10 | Dépôt : `https://github.com/Hassen-Ti/dibou-lab.git`. `main` = validé uniquement. | Worktree par outil, tags de jalon (`env-vX`, `dibou-vX`). |

### Décisions ouvertes (à trancher — bloquent des tickets)

| ID | Question | Bloque |
|---|---|---|
| Q-01 | Quelle est la **date du jour fictive** de l'entreprise ? (les factures sont datées de 2024, on est en 2026) | DL-105, DL-106, DL-603 |
| Q-02 | **Répartition** des 200 factures : combien en historique (déjà comptabilisées dans Odoo), combien dans la boîte mail (pile à traiter) ? | DL-106, DL-202 |
| Q-03 | Seuil de montant « X » de la matrice (au-dessus duquel une facture n'est jamais verte) et **tolérance d'écart** sur un montant. | DL-304 |
| Q-04 | Persona : on **corrige** les fournisseurs incohérents (Alimenta, ChimiePro, HydroTech) ou on **assume** ? | DL-301 |
| Q-05 | Quel modèle d'IA pour Dibou ? (extraction, rapprochement de noms, explications) | DL-605, DL-702 |
| Q-06 | Faut-il une **réception de marchandise** (rapprochement à 3 voies) ? | Icebox IB-01 |

---

## 2. Jalons

| Jalon | Tag | Contenu | Critère de sortie |
|---|---|---|---|
| **M0** | `env-v0.1` | Environnement d'entreprise reconstruisible | Une commande reconstruit l'entreprise ; le script de contrôle d'intégrité passe au vert |
| **M1** | `dibou-v0.1` | Dibou V1 : contrôleur lecture seule + golden set | Score chiffré (matrice de confusion) et liste des cas ratés ; écriture refusée prouvée |
| **M2** | `dibou-v0.2` | Dibou V2 : extraction et saisie simulée | Précision d'extraction mesurée par champ et par layout |
| **M3** | `dibou-v0.3` | Dibou V3 : saisie réelle + blue/green | Même lot rejoué en blue puis en green ; écarts mesurés |
| **M4** | `dibou-v0.4` | Packaging, journal, mode ombre | Une commande lance Odoo + Mailpit + Dibou ; seuil d'alerte opérationnel |

```text
E0 hygiène ──► E1 environnement ──► E2 boîte mail ──► M0
                      │
E3 cadrage ───────────┤
                      ▼
E4 accès Odoo ──► E5 golden set ──► E6 Dibou V1 ──► M1
                                         │
                                         ▼
                              E7 V2 ──► M2 ──► E8 V3 ──► M3 ──► E9 ──► M4
```

---

## 3. Epics et tickets

---

### E0 — Hygiène du dépôt et reproductibilité *(M0)*

#### DL-001 — Premier commit et push de `main`
`chore` · **P0** · S · Toi · `TODO`
**Contexte** : seul le commit initial (licence) existe. Tout le travail (`facture_pdf/`, `odoo/`, `.gitignore`, docs) est non suivi.
**Critères d'acceptation**
- [ ] `git status` montre aucun fichier sensible : ni `odoo/.env`, ni `odoo/config/odoo.conf`, ni `factures.db`, ni `output/`.
- [ ] `odoo/.env.example` et `odoo/config/odoo.conf.example` sont versionnés, avec des valeurs `CHANGE_ME`.
- [ ] `git push` réussit ; le dépôt GitHub affiche le code.
- [ ] Un clone frais + copie de `.env.example` en `.env` + `docker compose up -d` démarre Odoo.

#### DL-002 — README racine avec l'ordre de reconstruction
`doc` · **P0** · S · Dev A · `TODO` · dépend de : DL-001
**Contexte** : `factures.db` est ignoré par Git. Sur un clone frais, `seed_referentiels.py` répond « Base SQLite introuvable » tant que `facture_pdf/main.py` n'a pas été lancé.
**Critères d'acceptation**
- [ ] Le README liste les prérequis (Docker Desktop, Python, version).
- [ ] L'ordre exact est documenté : générer les données → démarrer Docker → créer la base Odoo → installer les modules → seed → envoi des mails.
- [ ] Chaque commande est copiable sous PowerShell.
- [ ] Un relecteur qui n'a rien d'autre que ce README reconstruit l'environnement.

#### DL-003 — Fixer les versions des images Docker
`chore` · P1 · S · Dev A · `TODO`
**Contexte** : `axllent/mailpit:latest` peut changer d'un jour à l'autre ; `odoo:20.0` évolue aussi.
**Critères d'acceptation**
- [ ] Mailpit est fixé sur une version précise.
- [ ] Odoo est fixé sur un digest ou une date de build, avec la raison notée en commentaire.
- [ ] `docker compose up -d` fonctionne toujours avec les volumes existants.

#### DL-004 — Restreindre les ports à la machine locale
`chore` · P1 · S · Dev A · `TODO`
**Contexte** : `8069`, `8025` et `1025` sont publiés sur toutes les interfaces ; Mailpit accepte n'importe quel login SMTP.
**Critères d'acceptation**
- [ ] Les ports sont publiés en `127.0.0.1:<port>:<port>`.
- [ ] Odoo et Mailpit restent accessibles depuis le PC ; un autre appareil du réseau n'y accède plus.

#### DL-005 — Conventions de contribution
`doc` · P1 · S · Claude · `TODO`
**Livrable** : `docs/CONTRIBUTING.md`
**Critères d'acceptation**
- [ ] Nommage des branches (`feat/DL-xxx-slug`), des worktrees (`dibou-lab-grok`, `dibou-lab-antigravity`) et des tags.
- [ ] Format des commits (`feat:`, `fix:`, `chore:`, `docs:`) ; un commit = un changement.
- [ ] Rôles : les devs ne fusionnent jamais dans `main`.
- [ ] Modèle de description de demande de fusion : ticket, preuves, points à relire.

#### DL-006 — Commande unique de reconstruction
`feat` · P1 · M · Dev A · `TODO` · dépend de : DL-002, DL-106
**Contexte** : la phase 7 du plan exige « une commande unique ». Elle conditionne aussi les comparaisons blue/green (même lot rejoué deux fois).
**Critères d'acceptation**
- [ ] Un script (`rebuild.ps1` ou équivalent) remet l'entreprise à l'état de référence : données générées, Odoo rempli, boîte mail remplie.
- [ ] Il est idempotent et n'efface jamais des volumes sans option explicite.
- [ ] Deux exécutions successives donnent un état identique (mêmes comptes, mêmes totaux).
- [ ] Tag `env-v0.1` posé une fois le jalon M0 atteint.

---

### E1 — Environnement d'entreprise dans Odoo *(M0)*

#### Déjà fait (pour traçabilité)

| ID | Livrable | Statut |
|---|---|---|
| DL-101 | Docker : PostgreSQL 16, Odoo 20 CE, Mailpit ; volumes persistants ; secrets externalisés dans `odoo/.env` | `DONE` |
| DL-102 | Société *What is a Smart Token SAS* (SIREN, TVA, adresse, EUR, fr_FR) ; base `smart_token` | `DONE` |
| DL-103 | Modules `account`, `purchase`, `l10n_fr` ; plan comptable français (649 comptes) ; comptabilité analytique activée | `DONE` |
| DL-104 | Plan analytique « Business Units » + 5 BU ; 40 fournisseurs avec IBAN/BIC (`seed_referentiels.py`) | `DONE` — voir DL-107 |

#### DL-107 — Durcir `seed_referentiels.py`
`fix` · **P1** · S · Dev A · `VERIFY`
**Contexte** : relecture de la version initiale du script.
**Points à vérifier**
- Aucun mot de passe par défaut dans le code (identifiants lus depuis `odoo/.env` ; arrêt si absents).
- **BIC** : dans Odoo, `bank_bic` est un champ lié à une banque (`res.bank`). Le script n'en crée pas : le BIC peut être perdu en silence.
- `l10n_fr_siret` n'existe que si la localisation française est installée ; le nom du champ dépend de la version.
**Critères d'acceptation**
- [ ] Ouvrir 3 fournisseurs au hasard dans Odoo : IBAN **et BIC** présents.
- [ ] `--dry-run` signale proprement un champ ou un prérequis absent (message clair, pas de trace brute).
- [ ] Deux exécutions de suite : 0 création, 0 doublon.

#### DL-105 — Définir la date du jour fictive
`decision` · **P1** · S · Toi + Claude · `TODO` · dépend de : Q-01
**Contexte** : les factures sont datées de 2024 ; les contrôles de dates n'ont aucun repère sans « aujourd'hui » fictif.
**Critères d'acceptation**
- [ ] Une date de référence est choisie et écrite dans `docs/adr/`.
- [ ] Elle est lue depuis une variable (`DIBOU_TODAY`) et jamais depuis l'horloge de la machine, dans Dibou et dans les scripts.
- [ ] Elle respecte l'exercice fiscal et les périodes ouvertes d'Odoo.

#### DL-106 — Répartir les factures : historique vs flux entrant
`decision` · **P1** · S · Toi + Claude · `TODO` · dépend de : Q-02
**Critères d'acceptation**
- [ ] Une règle déterministe (seed fixe) désigne les factures « historiques » et celles de la « pile à traiter ».
- [ ] La règle est documentée et exportée dans un fichier (`data/repartition.json`).
- [ ] Le choix permet les doublons détectables plus tard : l'historique contient assez de factures.

#### DL-108 — Catégories de dépense et comptes de charge
`feat` · P1 · M · Dev A · `TODO`
**Contexte** : `mapping_comptes_categories.json` contient 12 comptes PCG et 13 catégories de dépense, à aligner avec le plan comptable d'Odoo.
**Critères d'acceptation**
- [ ] Les 12 comptes existent dans Odoo (ou sont mappés vers un compte existant, avec table de correspondance écrite).
- [ ] Les 13 catégories sont créées comme produits/articles de dépense, chacun rattaché à son compte de charge.
- [ ] Idempotent ; sortie du script avec compteurs créés / mis à jour.

#### DL-109 — Conditions de paiement des fournisseurs
`feat` · P2 · S · Dev A · `TODO`
**Contexte** : les factures portent des conditions de paiement ; Dibou en aura besoin pour contrôler l'échéance.
**Critères d'acceptation**
- [ ] Les conditions utilisées par le générateur existent dans Odoo.
- [ ] Chaque fournisseur a sa condition par défaut.

#### DL-110 — Managers et acheteurs dans Odoo
`feat` · P1 · M · Dev A · `TODO`
**Contexte** : 10 managers (Camille Durand, Milo Chevalier…) passent les bons de commande ; ils n'existent pas dans Odoo.
**Critères d'acceptation**
- [ ] 10 utilisateurs (ou employés) créés avec leur rôle.
- [ ] Rattachement à une BU, validé par toi (le persona ne le précise pas).
- [ ] Ils n'ont **pas** accès à la validation des factures.

#### DL-111 — Importer les 200 bons de commande
`feat` · **P1** · L · Dev A · `TODO` · dépend de : DL-108, DL-110
**Contexte** : sans bons de commande dans Odoo, aucun rapprochement n'est possible.
**Critères d'acceptation**
- [ ] 200 bons de commande dans le module Achats, avec lignes, taxes, fournisseur, acheteur, BU (distribution analytique).
- [ ] Totaux HT, TVA et TTC identiques à SQLite (écart = 0,00 €).
- [ ] État « confirmé ».
- [ ] Idempotent : référence externe = numéro de BC de SQLite.

#### DL-112 — Saisir les factures historiques
`feat` · **P1** · L · Dev A · `TODO` · dépend de : DL-111, DL-105, DL-106
**Critères d'acceptation**
- [ ] Les factures « historiques » (selon DL-106) sont saisies, rattachées à leur bon de commande, comptabilisées, avec le PDF en pièce jointe.
- [ ] Les écritures sont équilibrées ; le total des charges par BU est cohérent avec SQLite.
- [ ] Les factures de la « pile à traiter » **ne sont pas** dans Odoo.
- [ ] Idempotent.

#### DL-113 — Script de contrôle d'intégrité de l'environnement
`feat` · **P1** · M · Dev A · `TODO` · dépend de : DL-112
**Critères d'acceptation**
- [ ] Un script `verify_env.py` rend un verdict clair (OK / liste d'écarts).
- [ ] Contrôles : chaque facture historique → un BC → un fournisseur connu ; totaux identiques à SQLite ; journaux équilibrés ; aucune facture orpheline ; nombre de fournisseurs, BU, BC, factures conforme.
- [ ] Code de sortie ≠ 0 en cas d'écart (utilisable dans un script de reconstruction).

---

### E2 — Boîte mail : flux entrant *(M0)*

Déjà fait : Mailpit en place, adresse `factures@smarttoken.fr`, `send_factures_mail.py` testé sur 5 factures, dates des mails alignées sur les dates de facture (`DONE`).

#### DL-201 — Rendre l'envoi idempotent
`fix` · **P1** · S · Dev A · `TODO`
**Contexte** : le script génère un `Message-ID` stable mais ne vérifie pas si la facture a déjà été envoyée. Relancer `--all` deux fois produit 200 doublons accidentels — alors que le doublon est une anomalie que Dibou doit apprendre à détecter.
**Critères d'acceptation**
- [ ] Si un mail de même `Message-ID` est déjà dans Mailpit, le script l'ignore et le dit.
- [ ] Option `--reset` pour vider la boîte avant un envoi complet, avec confirmation explicite.
- [ ] Deux exécutions de `--all` → 200 mails, pas 400.

#### DL-202 — Envoyer uniquement la pile à traiter
`feat` · P1 · S · Dev A · `TODO` · dépend de : DL-106, DL-201
**Critères d'acceptation**
- [ ] Le script lit `data/repartition.json` et n'envoie que les factures du flux entrant.
- [ ] Les factures historiques (déjà dans Odoo) ne sont pas dans la boîte.

#### DL-203 — Documenter l'API Mailpit utilisée par Dibou
`doc` · P2 · S · Dev B · `TODO`
**Critères d'acceptation**
- [ ] Les endpoints utilisés (liste, lecture d'un mail, téléchargement d'une pièce jointe) sont décrits avec un exemple de réponse réel de l'instance.
- [ ] Le comportement attendu pour un mail sans pièce jointe ou avec une pièce jointe non-PDF est défini.

---

### E3 — Cadrage et documentation *(M0 / M1)*

#### DL-301 — Finaliser le persona
`doc` · P1 · S · Claude + Toi · `TODO` · dépend de : Q-04
**Critères d'acceptation**
- [ ] Section Dibou : à jour (`DONE` — agent IA, jamais de paiement, `DIBOU_MODE`).
- [ ] Fournisseurs incohérents (Alimenta, ChimiePro, HydroTech) : décision appliquée (changer ou justifier).
- [ ] Rattachement managers → BU écrit.

#### DL-302 — Tableau des acteurs du circuit achats
`doc` · P1 · S · Claude · `TODO`
**Contexte** : on remplace l'organigramme complet (décor) par ce qui sert aux contrôles.
**Critères d'acceptation**
- [ ] Une ligne par acteur : rôle, personne, BU, ce qu'il fait dans Odoo, plafond de validation.
- [ ] Lignes pour : demandeur/acheteur, valideur de bon de commande, valideur de facture, payeur (hors périmètre), Dibou green, Dibou blue.
- [ ] Séparation des tâches explicite : qui commande ≠ qui valide ≠ qui paie.

#### DL-303 — Cartographie du processus achat-à-paiement
`doc` · P1 · S · Claude · `TODO`
**Critères d'acceptation**
- [ ] Schéma du circuit : demande → bon de commande → (réception) → facture → rapprochement → comptabilisation → paiement.
- [ ] Les étapes automatisées par Dibou et le périmètre exclu (paiement) sont marqués.

#### DL-304 — Matrice de jugement v0
`decision` · **P1** · M · Claude + Toi · `TODO` · dépend de : Q-03
**Critères d'acceptation**
- [ ] Critères : fournisseur (connu/historique, nouveau, IBAN modifié), bon de commande (exact, écart toléré, absent), doublon, TVA, confiance d'extraction, montant.
- [ ] Trois voies : **vert** (comptabilisation autorisée en blue), **orange** (validation humaine), **rouge** (alerte bloquante).
- [ ] Règle : un seul critère rouge ⇒ facture rouge ; tous verts ⇒ verte.
- [ ] Seuils numériques fixés (Q-03), versionnée (`matrice_vX.Y.json`), approuvée par toi.

#### DL-305 — Contrat de verdicts
`decision` · **P1** · S · Claude · `TODO`
**Critères d'acceptation**
- [ ] Liste fermée de verdicts (`OK`, `DOUBLON`, `ECART_MONTANT`, `FOURNISSEUR_INCONNU`, `TVA_INCORRECTE`, `SANS_BC`, `IBAN_DIFFERENT`, `A_REVOIR`…).
- [ ] Schéma JSON du résultat : facture, verdict(s), explication, couleur de la matrice, confiance, version de Dibou, version de la matrice, mode.
- [ ] Même format pour la baseline, l'agent IA et le fichier de vérité.

#### DL-306 — Contrat de saisie (JSON)
`decision` · P1 · S · Claude · `TODO`
**Critères d'acceptation**
- [ ] Liste des champs d'en-tête et de ligne d'une facture fournisseur brouillon (fournisseur, référence, dates, bon de commande d'origine, IBAN, devise ; désignation, quantité, prix unitaire, taxes, compte de charge, distribution analytique, ligne du BC).
- [ ] Noms techniques **confirmés** par `fields_get` sur l'instance Odoo 20.
- [ ] Ce JSON est la sortie de la V2 et l'entrée de l'écriture en V3.

#### DL-307 — Vérifications du comptable (phase 0 du plan)
`doc` · P2 · S · Toi + Claude · `TODO`
**Critères d'acceptation**
- [ ] Une page listant les vérifications manuelles : fournisseur connu, cohérence avec le BC, doublon, TVA, date, IBAN.
- [ ] Chaque vérification est reliée à une règle de la baseline (DL-602) ou à une étape de l'IA.

#### DL-308 — Journal des décisions d'architecture
`doc` · P2 · S · Claude · `TODO`
**Livrable** : `docs/adr/` — un fichier par décision D-01 à D-10 et suivantes.

---

### E4 — Accès Odoo pour Dibou *(M1 → M3)*

#### DL-401 — Utilisateur technique lecture seule (V1)
`feat` · **P0** · M · Dev A · `TODO` · dépend de : DL-112
**Critères d'acceptation**
- [ ] Un groupe de droits dédié donne la **lecture** sur factures, bons de commande, fournisseurs, comptes analytiques.
- [ ] Clé API générée, stockée dans `.env`, jamais dans le code.
- [ ] **Test automatique** : une tentative d'écriture (`write`, `create`, `unlink`) est refusée, et le test échoue si elle réussit.

#### DL-402 — Client Odoo partagé en lecture
`feat` · P1 · S · Dev B · `TODO`
**Contexte** : le client JSON-RPC est aujourd'hui dans `seed_referentiels.py`.
**Critères d'acceptation**
- [ ] Un module réutilisable `odoo_client` (lecture) avec gestion d'erreurs claire.
- [ ] Le script d'écriture reste séparé : le client de Dibou en V1 n'expose aucune méthode d'écriture.

#### DL-403 — Utilisateurs `dibou_green` et `dibou_blue`
`feat` · P1 · M · Dev A · `TODO` · dépend de : DL-401 · requis pour M3
**Critères d'acceptation**
- [ ] `dibou_green` : créer et modifier des factures fournisseurs **en brouillon**, joindre un document, poster une note. **Ne peut pas** valider.
- [ ] `dibou_blue` : les droits de `dibou_green` + validation (comptabilisation) des factures.
- [ ] Ni l'un ni l'autre : paiement, modification des fournisseurs, création de bons de commande, droits administrateur.
- [ ] Tests automatiques de ces limites (chaque interdit a un test).

#### DL-404 — Sélection des identifiants selon `DIBOU_MODE`
`feat` · P1 · S · Dev B · `TODO` · dépend de : DL-403
**Critères d'acceptation**
- [ ] `DIBOU_MODE` absent ou invalide ⇒ `green`.
- [ ] En green, les identifiants de `dibou_blue` ne sont jamais chargés.
- [ ] Le mode utilisé est affiché au démarrage et écrit dans chaque entrée du journal.

---

### E5 — Golden set *(M1 — ne pas démarrer avant M0)*

> Le jeu actuel est volontairement « propre » : 200 factures cohérentes, un BC par facture. Les pièges viennent ensuite, par-dessus cet environnement.

#### DL-501 — Injecteur d'anomalies
`feat` · **P1** · L · Dev A · `LATER`
**Critères d'acceptation**
- [ ] Anomalies : doublon, petit écart de montant, nom de fournisseur écrit différemment, TVA fausse, facture sans bon de commande, IBAN différent.
- [ ] Un fichier de vérité pour chaque facture : verdict attendu, type d'anomalie, facture liée (pour un doublon : l'originale).
- [ ] Génération déterministe (seed fixe) et versionnée.
- [ ] 100 factures environ, dont 20 à 30 % de cas difficiles.

#### DL-502 — Séparation dev / test
`decision` · P1 · S · Claude · `LATER` · dépend de : DL-501
**Critères d'acceptation**
- [ ] Un lot de mise au point (règles, prompts) et un lot de test **jamais utilisé** pour ajuster quoi que ce soit.
- [ ] Les deux lots ont la même proportion de cas difficiles.

#### DL-503 — Chargement du golden set dans Odoo et la boîte mail
`feat` · P1 · M · Dev A · `LATER` · dépend de : DL-501
**Critères d'acceptation**
- [ ] Les cas difficiles sont chargés (Odoo pour ceux qui y sont saisis, Mailpit pour le flux entrant).
- [ ] Le script de reconstruction (DL-006) régénère le golden set à l'identique.

---

### E6 — Dibou V1 : contrôleur lecture seule *(M1)*

#### DL-601 — Squelette du projet Dibou
`chore` · P1 · S · Dev B · `LATER` · dépend de : DL-402
**Critères d'acceptation**
- [ ] Dossier `dibou/` avec configuration, journalisation, point d'entrée, tests.
- [ ] Dépendances épinglées ; lancement documenté.

#### DL-602 — Baseline à règles fixes (sans IA)
`feat` · **P1** · L · Dev B · `LATER` · dépend de : DL-305, DL-401
**Critères d'acceptation**
- [ ] Règles : doublon, écart de montant (avec tolérance), fournisseur inconnu, BC absent, TVA incohérente, IBAN différent de la fiche, date incohérente.
- [ ] Rapprochement approximatif des noms **inclus dans la baseline** (bibliothèque de distance de chaînes, par exemple `rapidfuzz`), pour que la comparaison avec l'IA soit équitable.
- [ ] Sortie au format du contrat de verdicts.

#### DL-603 — Banc de mesure
`feat` · **P1** · M · Dev B · `LATER` · dépend de : DL-501, DL-602
**Critères d'acceptation**
- [ ] Matrice de confusion **par type d'anomalie**, pas un seul chiffre.
- [ ] Faux négatifs (anomalies laissées passer) mis en évidence ; leur coût est traité comme supérieur aux fausses alertes.
- [ ] Taux de traitement automatique et taux d'erreur parmi les cas traités automatiquement.
- [ ] Rapport reproductible : lot, version du code, version de la matrice.

#### DL-604 — Journal des décisions
`feat` · **P1** · M · Dev B · `LATER` · dépend de : DL-305
**Critères d'acceptation**
- [ ] Une ligne par décision : facture, verdict, explication, couleur, confiance, date fictive, version de Dibou, hash Git, version de la matrice, mode (blue/green), **validateur** (toi, Claude ou aucun).
- [ ] Journal en lecture seule pour Dibou après écriture (pas de modification a posteriori).

#### DL-605 — Couche IA sur les cas flous
`feat` · **P1** · L · Dev B · `LATER` · dépend de : DL-603, Q-05
**Critères d'acceptation**
- [ ] Le workflow reste fixe : lire, extraire, rapprocher, signaler. L'IA n'intervient que sur les étapes floues (rapprochement de noms, explication de l'anomalie).
- [ ] Bornes : nombre d'essais limité, sortie vers l'humain (`A_REVOIR`) en cas de doute.
- [ ] Factures fictives uniquement ; la clé du modèle vient de l'environnement.

#### DL-606 — Évaluation baseline contre IA
`spike` · **P1** · M · Claude + Dev B · `LATER` · dépend de : DL-605
**Critères d'acceptation**
- [ ] Tableau comparatif sur le **lot de test** uniquement.
- [ ] Analyse de chaque erreur : pourquoi l'agent s'est trompé.
- [ ] Décision écrite : l'IA apporte-t-elle quelque chose par rapport aux règles seules ?

---

### E7 — Dibou V2 : extraction et saisie simulée *(M2)*

#### DL-701 — Lecteur de la boîte mail
`feat` · P1 · M · Dev B · `LATER` · dépend de : DL-203
**Critères d'acceptation**
- [ ] Liste les mails reçus, télécharge les pièces jointes PDF, ignore les mails sans PDF (avec journalisation).
- [ ] Marque ou mémorise les mails déjà traités (pas de double traitement).

#### DL-702 — Extraction du PDF
`feat` · P1 · L · Dev B · `LATER` · dépend de : DL-701, Q-05
**Critères d'acceptation**
- [ ] Texte brut extrait (`pdfplumber` ou PyMuPDF) puis structuré par l'IA avec un schéma JSON strict.
- [ ] **Garde-fous sans IA** : somme des lignes = HT ; HT + TVA = TTC ; taux de TVA dans la liste connue. Un échec abaisse la confiance.
- [ ] Un schéma strict garantit le format, pas l'exactitude : cette limite est documentée.

#### DL-703 — Évaluation de l'extraction
`feat` · P1 · M · Dev B · `LATER` · dépend de : DL-702
**Contexte** : SQLite contient la bonne réponse pour chaque PDF — évaluation sans annotation manuelle.
**Critères d'acceptation**
- [ ] Précision **champ par champ** et **layout par layout** (20 layouts).
- [ ] Liste des champs et des layouts les plus fragiles.

#### DL-704 — Sortie « saisie simulée »
`feat` · P1 · S · Dev B · `LATER` · dépend de : DL-306, DL-702
**Critères d'acceptation**
- [ ] Dibou produit, pour chaque facture, le JSON du contrat de saisie, **sans écrire dans Odoo**.
- [ ] Comparaison automatique avec la vérité (SQLite) : écart par champ.

---

### E8 — Dibou V3 : saisie réelle et blue/green *(M3)*

#### DL-801 — Création du brouillon dans Odoo
`feat` · P1 · L · Dev B · `LATER` · dépend de : DL-404, DL-704
**Critères d'acceptation**
- [ ] Brouillon créé avec `dibou_green`, PDF d'origine en pièce jointe, bon de commande lié.
- [ ] Le brouillon n'est **jamais** validé par `dibou_green` (test automatique).
- [ ] Idempotence : relancer ne crée pas une seconde facture pour le même mail.

#### DL-802 — File de validation (mode green)
`feat` · P1 · M · Dev B + Claude · `LATER` · dépend de : DL-801
**Critères d'acceptation**
- [ ] Liste des propositions de Dibou avec : facture, PDF, saisie proposée, verdict, couleur.
- [ ] Chaque validation est enregistrée avec son auteur (toi ou Claude) et sa décision (accepter / corriger / rejeter).
- [ ] Les corrections sont conservées champ par champ (matière de mesure pour blue contre green).

#### DL-803 — Comptabilisation automatique (mode blue)
`feat` · **P1** · L · Dev B · `LATER` · dépend de : DL-304, DL-403, DL-802
**Critères d'acceptation**
- [ ] Seules les factures **vertes** sont comptabilisées ; orange et rouge restent en brouillon avec alerte.
- [ ] Jamais d'action sur le paiement ; jamais de modification de fiche fournisseur.
- [ ] **Coupe-circuit** : un fichier ou une variable bascule immédiatement en green.
- [ ] Chaque comptabilisation est journalisée avec la version de la matrice.

#### DL-804 — Protocole de comparaison blue / green
`spike` · **P1** · M · Claude + Dev B · `LATER` · dépend de : DL-006, DL-802, DL-803
**Critères d'acceptation**
- [ ] Même lot rejoué deux fois après remise à zéro : une fois en blue, une fois en green.
- [ ] Mesure : écart par champ corrigé (fournisseur, montant, TVA, compte, BU) et par couleur de la matrice.
- [ ] Mesure aussi green contre vérité terrain : la validation humaine n'est pas infaillible.
- [ ] Les résultats distinguent validations faites par toi et par Claude.
- [ ] Décision par catégorie : peut-elle passer en autonomie ?

---

### E9 — Packaging et exploitation *(M4)*

#### DL-901 — Dibou dans Docker Compose
`feat` · P1 · M · Dev A · `LATER` · dépend de : DL-803
**Critères d'acceptation**
- [ ] Service `dibou` dans le même `docker-compose.yml`.
- [ ] Secrets uniquement en variables d'environnement.
- [ ] Une commande lance Odoo, Mailpit et Dibou ensemble.

#### DL-902 — Mode ombre
`feat` · P2 · M · Dev B · `LATER` · dépend de : DL-901
**Critères d'acceptation**
- [ ] Dibou traite de nouvelles factures sans rien décider ; ses verdicts sont comparés aux tiens.

#### DL-903 — Contrôle par sondage et seuil d'alerte
`feat` · P2 · M · Dev B · `LATER` · dépend de : DL-902
**Critères d'acceptation**
- [ ] Une facture sur vingt tirée au sort est revérifiée à la main, même en blue.
- [ ] Un seuil d'alerte sur le taux d'erreur est défini et déclenche le retour en green.
- [ ] Un tableau de suivi détecte une dégradation (test avec une dégradation simulée).

#### DL-904 — Intégration continue minimale
`chore` · P3 · M · Dev A · `LATER`
**Critères d'acceptation**
- [ ] À chaque demande de fusion : vérification de style, tests, contrôle qu'aucun secret n'est versionné.

---

## 4. Icebox et hors périmètre

| ID | Idée | Statut |
|---|---|---|
| IB-01 | Réception de marchandise (rapprochement à 3 voies) | `LATER` — dépend de Q-06 |
| IB-02 | Factures scannées ou photographiées (OCR : Docling, Mistral OCR) | `LATER` — niveau de difficulté supplémentaire du golden set |
| IB-03 | Avoirs, multi-devises, factures multi-BC | `LATER` |
| IB-04 | Interface de suivi (tableau de bord des verdicts) | `LATER` |
| — | **Paiement des factures** | **Hors périmètre définitif (D-01)** |
| — | Mise en production sur de vraies données | Hors périmètre : projet de laboratoire |

---

## 5. Risques

| ID | Risque | Probabilité | Impact | Parade |
|---|---|---|---|---|
| R-01 | Travail non commité perdu | Moyenne | Élevé | DL-001 en premier |
| R-02 | Les devs ajustent les règles sur le lot de test, score trompeur | Élevée | Élevé | DL-502 : lot de test intouchable |
| R-03 | Golden set trop facile | Moyenne | Élevé | DL-501 : 20 à 30 % de cas difficiles, doublons inclus |
| R-04 | Deux versions de Dibou écrivent en même temps, doublons dans Odoo | Moyenne | Élevé | D-02 : un seul mode actif |
| R-05 | Comptabilisation automatique d'une facture erronée | Moyenne | Élevé | Matrice (D-06), coupe-circuit, sondage 1/20 |
| R-06 | Validation par Claude prise pour une validation humaine | Moyenne | Moyen | D-09 : le validateur est journalisé |
| R-07 | Dates de 2024 faussent les contrôles de date | Élevée | Moyen | DL-105 |
| R-08 | Dérive des versions d'images Docker | Moyenne | Moyen | DL-003 |
| R-09 | Conflits de fichiers entre Antigravity et Grok Build | Moyenne | Moyen | Worktrees séparés, un ensemble de fichiers par dev |
| R-10 | Noms de champs Odoo 20 différents des attentes | Moyenne | Moyen | DL-306 : `fields_get` avant tout code d'écriture |

---

## 6. Ordre de démarrage recommandé

1. **DL-001** (commit + push), puis **DL-002**, **DL-003**, **DL-004**.
2. **DL-107** (durcir le seed) en parallèle des décisions **Q-01** et **Q-02** (donc DL-105 et DL-106).
3. **DL-108 → DL-110 → DL-111 → DL-112 → DL-113** : l'entreprise prend vie (catégories, managers, bons de commande, historique, contrôle d'intégrité).
4. **DL-201 → DL-202** : la boîte mail contient la pile à traiter.
5. **DL-006** : la commande unique de reconstruction. **Tag `env-v0.1`** : jalon M0.
6. Cadrage en parallèle (DL-301 à DL-306) : matrice, verdicts et contrat de saisie sont prêts avant le code de Dibou.
