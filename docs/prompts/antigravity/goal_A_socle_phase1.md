# Goal A — Socle de la phase 1 (tickets 21 et 28)

*6 décembre 2026 — à coller tel quel dans Antigravity. Prérequis : branche `feat/phase1-socle` créée.*

```text
/goal
OBJECTIF : Poser le socle de la phase 1 de Dibou : un compte Odoo strictement en lecture seule (ticket 21) et la relève des mails Mailpit au format commun (ticket 28), chacun prouvé par un test automatique.

CONTEXTE :
- Lire d'abord : backlog.md (phase 1), README.md, odoo/scripts/check_env.py (style des scripts : bibliothèque standard, JSON-RPC, lecture de odoo/.env).
- Environnement prêt : Odoo 20 (http://127.0.0.1:8069, base smart_token, 325 BC, 0 facture), Mailpit (http://127.0.0.1:8025, 330 mails).
- Travail sur la branche feat/phase1-socle (déjà créée).

FINI QUAND, sortie brute de chaque commande affichée dans la conversation :
1. `python odoo/scripts/seed_dibou_ro.py` crée l'utilisateur `dibou_ro` avec un groupe dédié en lecture seule (droits de lecture uniquement, aucun groupe Achats ni Facturation). Lancé deux fois : même état, aucun doublon.
2. `python odoo/scripts/test_dibou_ro.py` affiche une ligne OK/KO par contrôle et sort avec le code 0 :
   - lecture OK : fournisseurs, comptes bancaires (IBAN), bons de commande et leurs lignes, comptes de charge, BU, factures ;
   - écriture refusée par Odoo (create, write, unlink) sur : facture, bon de commande, fournisseur, compte bancaire ;
   - après le test, 0 facture dans Odoo et 325 BC inchangés.
3. Identifiants de `dibou_ro` dans odoo/.env (non versionné) ; noms des variables, sans valeur, dans odoo/.env.example.
4. `python -m dibou.gateway.releve --resume` lit les mails via l'API Mailpit, sans en modifier aucun, et affiche :
   - 330 mails normalisés au format : message_id, mail_from, date_reception, nom_piece_jointe, pdf_bytes ;
   - tri par date de réception croissante ; aucun message_id en double ;
   - les 3 premiers et les 3 derniers (message_id, date, nom de pièce jointe) ;
   - le nombre de mails sans PDF (attendu : 0, sinon la liste).
5. `python odoo/scripts/check_env.py` : 26/26 au vert.
6. what_we_have_done.md : une section « Carnet d'expériences » créée, avec une entrée « Itération 0 — socle » (date, ce qui a été ajouté, résultats des tests).

PÉRIMÈTRE (seuls fichiers modifiables) :
- odoo/scripts/seed_dibou_ro.py, odoo/scripts/test_dibou_ro.py (nouveaux)
- dibou/__init__.py, dibou/gateway/__init__.py, dibou/gateway/releve.py (nouveaux)
- odoo/.env, odoo/.env.example, what_we_have_done.md

INTERDITS :
- Ne jamais lire facture_pdf/data/factures.db ni facture_pdf/data/lot3_verite.json.
- Aucune écriture métier dans Odoo (seuls l'utilisateur dibou_ro et son groupe sont créés) ; aucun envoi, modification ou suppression de mail dans Mailpit ; rien dans facture_pdf/.
- Pas d'appel à OpenAI, pas d'agent, pas de verdict : hors de ce goal.
- Aucun secret en dur dans le code ; aucun commit ni push.

SI BLOQUÉ : s'arrêter, rapporter la cause exacte, ce qui est fait, et l'action attendue de ma part. Ne pas contourner (par exemple, ne pas utiliser le compte admin pour faire passer un test).

BORNE : au plus 20 tours, puis rapport d'avancement.
```
