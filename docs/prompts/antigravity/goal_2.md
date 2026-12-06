# Goal 2 : Socle et sécurité — gateway, accès, quatre yeux

*Famille : socle. Lis aussi les règles communes de `tasklist.md`. Prérequis : goal 1 avec une review OK.*

## Objectif

Construire la gateway : la seule pièce qui détient les secrets et parle à Odoo et à Mailpit. L'agent n'agit sur le monde qu'à travers ses outils. La gateway ne juge pas, sauf sur un point : avant toute comptabilisation, elle **recontrôle elle-même** ce que le code peut vérifier (les « quatre yeux »). Aucun appel à OpenAI dans ce goal.

## Contexte

- Odoo 20 : `http://127.0.0.1:8069`, base `smart_token`, BC des lots 1 à 4 confirmés, 0 facture. Mailpit : `http://127.0.0.1:8025`, 350 mails.
- À réutiliser : la classe `OdooClient` de `odoo/scripts/check_env.py` (JSON-RPC, bibliothèque standard) et la lecture de l'API Mailpit dans `odoo/scripts/send_factures_mail.py`.
- Règles métier : [`docs/matrice_jugement.md`](../../matrice_jugement.md) v0.4 (C1 à C12, avoirs, réponses aux fournisseurs, paiement préparé).
- Verdicts autorisés : les 17 de la v0.3 et les 6 de la v0.4 (section 10 de la matrice).

## Tâches

**2.1 Dépendances** — `dibou/requirements.txt`, versions figées. Versions relevées sur PyPI le 6 décembre 2026, à confirmer au moment de l'installation : `langgraph==1.2.25`, `langchain==1.5.2`, `langchain-core==1.9.1`, `langchain-openai==1.8.7`, `langgraph-checkpoint-sqlite==3.1.3`, puis `pydantic`, `pypdf`, `streamlit`, `pytest`, `ruff` en dernière version stable.

**Faits vérifiés sur les sources officielles** (6 décembre 2026) :
- **Odoo 20** : `/jsonrpc` est déprécié (un avertissement est journalisé à chaque appel ; retrait prévu en Odoo 22). L'API moderne est `POST /json/2/<modèle>/<méthode>`, avec une clé API en `Authorization: Bearer`. Sources : `addons/rpc/controllers/` de la branche 20.0.
- **Pièces jointes Odoo 20** : `ir.attachment` n'a plus de champ `datas`. On utilise `raw` (contenu en base64 par RPC), avec `name`, `res_model`, `res_id`.
- **Droits Odoo 20** : `account.group_account_invoice` s'appelle « Invoicing » ; `_post` exige ce groupe. Lecture des achats : `purchase.group_purchase_user`.
- **Avoirs** : `move_type='in_refund'` et `reversed_entry_id` vers la facture d'origine (positionnable à la création). À la comptabilisation, l'avoir est lettré automatiquement avec la facture d'origine si celle-ci est comptabilisée.
- **Lignes** : `analytic_distribution` au format `{"<id_compte_analytique>": 100}` ; `tax_ids` en Many2many ; `purchase_line_id` pour le lien au BC.
- **Factures datées dans le passé** : `invoice_date` est obligatoire pour comptabiliser ; la date comptable d'un mois passé devient le dernier jour de ce mois. La séquence impose des dates cohérentes, d'où le traitement **dans l'ordre des dates**. Une référence en double est seulement signalée par Odoo, pas bloquée : c'est à Dibou de la détecter (C8).
- **Mailpit 1.34.1** :
  - `GET /api/v1/message/{id}` **marque le mail comme lu**. C'est toléré ; le statut lu n'est jamais utilisé comme état.
  - Les en-têtes (dont `In-Reply-To`) sont dans `GET /api/v1/message/{id}/headers`, les pièces jointes dans `GET /api/v1/message/{id}/part/{partID}`.
  - L'envoi se fait par `POST /api/v1/send` (`From`, `To`, `Subject`, `Text`, `Headers`) ; le message envoyé est stocké dans la même boîte.

**2.2 Accès Odoo**
- `odoo/scripts/seed_dibou_agent.py`, idempotent : utilisateur `dibou_agent` avec les droits Facturation (créer, modifier, annuler un brouillon, comptabiliser des factures et avoirs fournisseurs) et la lecture des Achats. Identifiants `DIBOU_ODOO_USER` / `DIBOU_ODOO_PASSWORD` (et la clé API, voir 2.4) dans `odoo/.env`.
- `odoo/scripts/snapshot_odoo.py save|restore [--nom X]` : pg_dump / pg_restore de la base `smart_token` dans le conteneur `odoo20-db`, Odoo arrêté pendant la restauration, fichiers dans `odoo/snapshots/` (ajouté au `.gitignore`). L'instantané `reference` est pris **après** la création de `dibou_agent` et de sa clé API (sinon chaque restauration les effacerait) : lots 1 à 4 chargés, 0 facture.

**2.3 Contrat** — `dibou/contrat.py` (Pydantic) :
- **`MailEntrant`** : `message_id`, `mail_from`, `objet`, `corps`, `date_reception`, `in_reply_to`, `pieces` (nom et index de chaque pièce jointe). Les octets des PDF restent dans la gateway : jamais transmis au LLM, jamais placés dans l'état du graphe.
- **`Verdict`** (un par pièce, ou un par mail s'il n'a pas de pièce) :
  - `message_id`, `piece_index`, `type_mail` ;
  - `couleur` (vert / orange / rouge / sans objet) ;
  - `verdict_principal` et `verdicts` (liste fermée) ;
  - `criteres` (C1 à C12 et A1 à A3, chacun avec son `statut` et sa `preuve`) ;
  - `champs_extraits` : numéro, date d'émission, date d'échéance, SIREN, TVA intracommunautaire, IBAN, HT, TVA, TTC, numéro de BC, facture citée, escompte, acquittée ;
  - `facture_odoo_id`, `comptabilisee` (mis à jour par le graphe), `mail_sortant`, `confiance` (0 à 1), `explication`.
- **`Evenement`** : `horodatage`, `run_id`, `message_id`, `noeud`, `type`, `contenu`, `duree_ms`, `tokens_entree`, `tokens_sortie`, `tokens_cache`, `cout_usd`.

**2.4 Gateway** — `dibou/gateway/` :
- `odoo.py` : un seul client Odoo, connecté avec `dibou_agent`, sur l'API JSON-2 avec une clé API de `dibou_agent` (`DIBOU_ODOO_API_KEY` dans `odoo/.env`). Si la clé ne peut pas être créée par script, il utilise JSON-RPC et le note dans `tasklist.md`.
- `mailpit.py` : relève au format `MailEntrant`, triée par date de réception, sans doublon de `message_id`, en lecture seule. Elle **ignore les mails envoyés par Dibou** (expéditeur `factures@smarttoken.fr`), qui arrivent eux aussi dans Mailpit. CLI : `python -m dibou.gateway.mailpit --resume`.
- `liste_blanche.py` : seuls les couples (modèle, méthode) nécessaires sont autorisés. Tout le reste est refusé et journalisé `refus_gateway`. Sont explicitement refusés :
  - `account.payment` et `action_register_payment` ;
  - toute écriture sur `res.partner` et `res.partner.bank` ;
  - toute écriture sur une pièce déjà comptabilisée ;
  - l'annulation d'une pièce non créée par `dibou_agent`.
- `journal.py` : écriture des `Evenement` en JSONL.
- `outils.py` : les outils ci-dessous.

| Outil | Rôle |
|---|---|
| `lire_mail(message_id)` | Expéditeur, domaine, objet, corps, `In-Reply-To`, pièces jointes |
| `lire_piece(message_id, index)` | Texte d'une pièce (pypdf) ; `texte_vide=true` si scan |
| `chercher_fournisseur(siren \| tva \| nom \| domaine)` | Fiche : adresse mail et domaine, IBAN, BIC, conditions de paiement, BU, compte de charge ; candidats si nom approchant |
| `chercher_bons_commande(numero \| fournisseur + montant + période)` | BC, lignes, taxes, comptes, quantités déjà facturées |
| `chercher_factures(fournisseur, ref, montant, période)` | Factures et avoirs déjà dans Odoo : état, échéance, montant |
| `calculer(expression)` | Arithmétique exacte |
| `lire_memoire(cle)` / `ecrire_memoire(cle, note)` | Mémoire longue du run (branchée au goal 3) |
| `creer_brouillon(type, …)` | Facture (`in_invoice`) ou avoir (`in_refund`, `reversed_entry_id` vers la facture d'origine) en brouillon : fournisseur (ou aucun s'il est inconnu), référence, `invoice_date`, échéance, lignes, comptes, TVA, BU analytique, lien BC, PDF joint (`ir.attachment`, champ `raw`), `message_id` noté. **Toutes les valeurs sont passées explicitement** : les calculs automatiques de l'interface Odoo ne se déclenchent pas par l'API. Idempotent : même mail et même pièce donnent la même facture |
| `annuler_brouillon(facture_id, motif)` | Annule un brouillon créé par Dibou (facture rectificative) |
| `noter_dans_odoo(facture_id, texte)` | Verdict et explication dans le fil de la facture |
| `envoyer_mail(type, destinataire, objet, corps, ref_message_id)` | Mail sortant (section 8 de la matrice), voir 2.6 |
| `comptabiliser(facture_id)` | Appelé par le graphe, **pas par le LLM** ; passe d'abord par les quatre yeux (2.5) |
| `poser_verdict(verdict)` | Valide le `Verdict` et le journalise |

**2.5 Quatre yeux** — `dibou/gateway/quatre_yeux.py`. Avant toute comptabilisation, la gateway recontrôle **sans LLM**, à partir des données d'Odoo, du texte du PDF et du journal. Elle n'utilise **jamais** une valeur écrite par le LLM dans le `Verdict` comme preuve.

Contrôles communs :
- le brouillon est lié à un verdict vert journalisé et la garde d'action a répondu `sûr` ;
- **C12 vert**, lu dans l'événement de `garde_entree` du journal, et domaine de l'expéditeur = domaine de la fiche (comparé par le code) ;
- le TTC du brouillon apparaît bien dans le texte du PDF ;
- somme des lignes = HT et HT + TVA = TTC (C2) ;
- IBAN imprimé = IBAN de la fiche fournisseur, ou absent (C4).

Profil **facture** (`in_invoice`), en plus :
- BC lié non déjà facturé (C5) ;
- écart de TTC avec le BC ≤ 0,05 € (C6) ;
- taux de TVA identiques au BC (C7) ;
- aucune autre pièce du même fournisseur avec la même référence ou le même montant à moins de 30 jours (C8), **en excluant les pièces annulées** (une facture rectificative ne bute pas sur le brouillon qu'elle remplace) ;
- TTC entre 50 et 500 € (C10).

Profil **avoir** (`in_refund`), en plus des contrôles communs : facture d'origine liée, comptabilisée, du même fournisseur (A1) ; TTC de l'avoir ≤ TTC de la facture d'origine, déduction faite des avoirs déjà imputés (A2). C5 à C8 et C10 ne s'appliquent pas aux avoirs.

Un seul écart suffit : refus, journalisé `refus_quatre_yeux` avec le contrôle en cause. La facture reste en brouillon avec une alerte.

**2.6 bis Isolement des tests** — `dibou/tests/conftest.py` :
- un fixture automatique retire `OPENAI_API_KEY` de l'environnement et bloque tout accès réseau, sauf `127.0.0.1` pour les tests d'intégration ;
- les tests d'intégration (marqueur `integration`) ne tournent que si `DIBOU_TESTS_INTEGRATION=1`, sinon ils sont ignorés ;
- `runs/` est remplacé par un dossier temporaire (`DIBOU_RUNS_DIR`) pendant les tests.

**2.6 Mails sortants** — `envoyer_mail` envoie par l'API de Mailpit (`POST /api/v1/send`), toujours depuis `factures@smarttoken.fr`. Il refuse, et journalise le refus :
- un type absent de la section 8 de la matrice ;
- un destinataire autre que l'adresse de **fiche** du fournisseur, ou `equipe@smarttoken.fr` pour `ALERTE_INTERNE` ;
- un mail adressé à un expéditeur classé suspect ;
- un corps qui contient un IBAN ou les données d'un autre fournisseur.

Chaque mail porte `In-Reply-To` vers le mail d'origine et l'en-tête `X-Dibou-Run: <identifiant du run>` (`test` pendant les tests), pour que l'évaluateur ne compte que les mails du run évalué.

## Fini quand

1. `pip install -r dibou/requirements.txt` réussit.
2. `python odoo/scripts/seed_dibou_agent.py` lancé deux fois : même état, aucun doublon.
3. `snapshot_odoo.py save --nom reference`, puis `restore` : 0 facture, et tous les BC des lots 1 à 4 présents après restauration.
4. `python -m dibou.gateway.mailpit --resume` : 350 mails reçus, triés par date, 0 doublon, mails de Dibou ignorés ; les 3 premiers et les 3 derniers sont affichés.
5. `DIBOU_TESTS_INTEGRATION=1 pytest dibou/tests -v` vert (tests d'intégration compris). Il couvre au moins :
   - paiement refusé ; écriture sur fournisseur et sur IBAN refusée ; chaque refus journalisé ;
   - brouillon idempotent ;
   - brouillon créé depuis un BC connu, avec les mêmes HT, TVA et TTC au centime, le bon compte, la bonne BU et le lien vers la ligne de BC ;
   - brouillon sans fournisseur possible ;
   - avoir lié à sa facture d'origine ;
   - annulation refusée sur une pièce non créée par Dibou ;
   - quatre yeux : une facture qui passe, un avoir partiel qui passe, une rectificative qui passe malgré le brouillon annulé qu'elle remplace, et un refus pour chacun de C2, C4, C6, C7, C8, C12 et A1 ;
   - mails sortants : une `ALERTE_INTERNE` acceptée vers `equipe@smarttoken.fr`, puis un refus pour chacun de ces cas : mauvais destinataire, expéditeur suspect, IBAN dans le corps, type inconnu ;
   - chaque appel d'outil écrit un `Evenement` valide.

   Les tests qui écrivent dans Odoo ou dans Mailpit se terminent par `snapshot_odoo.py restore --nom reference`. Les mails de test sont de vrais mails de Dibou (`ALERTE_INTERNE` vers `equipe@smarttoken.fr`, avec `X-Dibou-Run: test`) : ignorés par la relève et par `check_env.py`, jamais supprimés. Aucune exception n'est ajoutée à la règle 2.6 pour les tests.
6. `python odoo/scripts/check_env.py` vert : Odoo est revenu à 0 facture.
7. `ruff check dibou` sans erreur.

## Périmètre

`dibou/` (requirements, contrat, gateway, tests), `odoo/scripts/seed_dibou_agent.py`, `odoo/scripts/snapshot_odoo.py`, `odoo/.env`, `odoo/.env.example`, `.gitignore`, `docs/prompts/antigravity/tasklist.md`.

## Si bloqué

Par exemple un droit Odoo introuvable, ou une restauration qui échoue : arrête-toi et écris le blocage dans `tasklist.md`. **N'utilise jamais le compte `admin` dans la gateway** pour contourner un droit.
