# Prompt Grok Build — Correctif : Message-ID du lot 3

*À coller tel quel dans Grok Build. Rédigé le 5 décembre 2026 (architecte), à la suite de la relecture du ticket 54.*

---

## Étape préalable (faite par l'utilisateur, pas par toi)

La branche `fix/lot3-message-id` sera créée **depuis l'état actuel du dossier**, qui contient les modifications non commitées du ticket 54. Vérifie avec `git branch --show-current` que tu es dessus ; sinon arrête-toi et signale-le. Ne crée aucune branche.

## Le défaut

Les 30 mails du lot 3 sont dans Mailpit avec un Message-ID au **même format que les lots 1 et 2**. C'est voulu : un format différent aurait trahi les pièges.

Mais la vérité terrain enregistre un **autre** Message-ID, calculé par `_message_id()` dans `facture_pdf/src/pieges_lot3.py` (`<sha256("lot3|P..")[:24]@domaine>`). Il est stocké dans la colonne `pieges_factures.message_id` et dans `facture_pdf/data/lot3_verite.json`. Résultat : **aucun des 30 Message-ID de la vérité n'existe dans Mailpit**, et le futur monitoring ne pourra pas relier un mail à sa vérité.

Aujourd'hui, la formule réellement utilisée est recopiée à trois endroits :
- `lot3_message_id()` dans `odoo/scripts/send_factures_mail.py` ;
- une boucle dans `odoo/scripts/check_env.py` (contrôle Mailpit) ;
- et une troisième formule, différente, dans `pieges_lot3.py`.

## Tâche

Une seule source de vérité pour le Message-ID du lot 3 : **le générateur**. Les scripts d'envoi et de contrôle **lisent** la valeur en base au lieu de la recalculer.

1. **`facture_pdf/src/pieges_lot3.py`** : remplace la formule de `_message_id()` par celle qui a servi à l'envoi, sans rien changer d'autre :
   - cas général : `<{numero_imprime en minuscules}@{domaine de mail_from}>` ;
   - numéro absent (P01) : `<facture-{date d'émission AAAAMMJJ}@{domaine}>` ;
   - numéro déjà utilisé par une facture des lots 1-2 (P09) : `<{numero en minuscules}.2@{domaine}>`.
   Le domaine est en minuscules. Garde les contrôles existants (`_assert_names` : unicité, aucun indice de piège) et ajoute l'unicité contre les Message-ID des lots 1-2.
2. **Régénère le lot 3** avec `python facture_pdf/generate_lot3.py`. Le script vérifie déjà que les lots 1 et 2 ne changent pas.
3. **`odoo/scripts/send_factures_mail.py`** : pour le lot 3, utilise `pieges_factures.message_id` lu en base ; supprime `lot3_message_id()`. Ne change rien pour les lots 1 et 2.
4. **`odoo/scripts/check_env.py`** : pour le lot 3, lis `pieges_factures.message_id` en base ; supprime la boucle qui recalcule la formule.

## Interdits

- **Ne renvoie aucun mail** et n'utilise jamais `--force` : les 330 mails sont déjà dans Mailpit avec les bons Message-ID. Aucune action sur Odoo.
- Ne touche ni au schéma de la base, ni aux lots 1 et 2, ni aux autres colonnes du lot 3.
- Aucun autre fichier modifié que les 3 fichiers de code ci-dessus et les sorties régénérées du lot 3 (`factures.db`, `lot3_verite.json`, `lot3_report.json`, PDF du lot 3).
- Pas de commit.

## Contrôles à fournir (sortie brute dans ta réponse)

1. `generate_lot3.py` passe ; sommes de contrôle des lots 1 et 2 inchangées.
2. **Déterminisme** : sha256 des 30 PDF factures et des 25 PDF BC du lot 3 identiques avant et après la régénération. Seuls les Message-ID changent dans `lot3_verite.json` (montre le diff limité à ce champ).
3. **Correspondance** : les 30 `message_id` de `lot3_verite.json` sont tous présents dans Mailpit (API `http://127.0.0.1:8025/api/v1/messages`) — 30/30.
4. `python odoo/scripts/send_factures_mail.py --dry-run` : 0 mail à envoyer, 330 déjà présents.
5. `python odoo/scripts/check_env.py` : 26/26 au vert.
6. `grep` montrant que la formule du Message-ID du lot 3 n'existe plus qu'à un seul endroit (`pieges_lot3.py`).

Toute ambiguïté : choisis l'option la plus conservatrice et signale-la. L'architecte relit avant tout commit.
