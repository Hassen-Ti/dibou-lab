# Feature flags de Dibou

*Mis à jour le 26 décembre 2026 — `DIBOU_MODE` et `DIBOU_KILL_SWITCH` sont implémentés (`dibou/drapeaux.py`). Les autres sont reportés après la phase 1 ([backlog.md](backlog.md), section 4) : le benchmark 1 n'écrit rien dans Odoo.*

Un **feature flag** est un réglage que l'équipe change **sans modifier le code** de Dibou. Chacun est une variable d'environnement, dans `.env`. L'équipe les règle, Dibou les lit.

Deux familles :
- **Gates** : ouvrent ou ferment une capacité (`on`/`off`, `0`/`1`).
- **Flags à valeurs** : choisissent une option parmi plusieurs.

**Statuts** : ✅ Fait · 🔄 En cours · ⬜ Pas encore fait · ❌ Erreur · ➖ Écarté

---

## 1. Gates

| Statut | Gate | Valeurs (la première est la valeur par défaut) | Ce qu'il fait |
|---|---|---|---|
| ✅ | `DIBOU_KILL_SWITCH` | `0` · `1` | À `1`, Dibou n'écrit plus rien dans Odoo et repasse en green immédiatement. L'arrêt d'urgence. Relu dans `odoo/.env` avant chaque écriture : le run en cours s'arrête et reprend plus tard avec `--mode continuer`. Exception à la règle 1 : une valeur invalide arrête aussi. |
| ➖ | `DIBOU_AI` | — | Écarté le 6 décembre 2026 : tous les agents utilisent l'IA. |
| ⬜ | `DIBOU_SHADOW` | `off` · `on` | Mode ombre : Dibou traite les nouvelles factures sans rien décider ; ses verdicts sont comparés à ceux de l'équipe. |

## 2. Flags à valeurs

| Statut | Flag | Valeurs (la première est la valeur par défaut) | Ce qu'il fait |
|---|---|---|---|
| ✅ | `DIBOU_MODE` | `green` · `blue` | Dibou propose et attend la validation de l'équipe (green), ou agit seul (blue). Les runs de mesure se font en `blue`. *Reste à faire : identifiants Odoo distincts par mode.* |
| ⬜ | `DIBOU_WRITE_LEVEL` | `none` · `simulate` · `draft` | Ce que Dibou a le droit d'écrire : rien (V1), un fichier JSON de saisie (V2), des brouillons dans Odoo (V3). |
| ⬜ | `DIBOU_TRIGGER` | `manual` · `poll` · `event` | **Quand** Dibou se met au travail : à la commande, en relevant la boîte à intervalle régulier, ou dès qu'un nouveau mail arrive. Détail au paragraphe 4. |
| ➖ | `DIBOU_AI_PROVIDER` | — | Écarté le 6 décembre 2026 : OpenAI seul. Le modèle est le paramètre `OPENAI_MODEL` (section 3). |
| ⬜ | `DIBOU_SAMPLING` | `0.05` · `0` · autre valeur entre 0 et 1 | Part des factures revérifiée à la main, même en blue. `0.05` = 1 facture sur 20 ; `0` = désactivé. |
| ⬜ | `DIBOU_NOTIFY` | `log` · `mail` | Où partent les alertes : dans le journal seulement, ou aussi par mail (vers une boîte de l'équipe dans Mailpit). *Idée à valider.* |

## 3. Paramètres (pas des feature flags)

| Variable | Rôle |
|---|---|
| `OPENAI_MODEL` | Modèle OpenAI utilisé par les agents : **`gpt-6-luna`** (décision du 6 décembre 2026). La clé `OPENAI_API_KEY` reste dans `.env`, lue par la gateway seulement |
| `DIBOU_TODAY` | Date du jour fictive de l'entreprise : **2025-04-30** (décision prise, ticket 4 du backlog) |
| `DIBOU_POLL_INTERVAL_S` | Intervalle de relève de la boîte mail en mode `poll` (défaut proposé : 60 secondes) |
| `DIBOU_MAX_PER_HOUR` | Plafond de factures traitées par heure, contre les emballements |

---

## 4. Le déclencheur : `DIBOU_TRIGGER`

| Valeur | Comportement | Quand l'utiliser |
|---|---|---|
| `manual` | Dibou traite la boîte quand on lance la commande. **Valeur par défaut.** | Évaluations, comparaisons blue/green : on rejoue un lot à l'identique. |
| `poll` | Dibou relève la boîte mail toutes les `DIBOU_POLL_INTERVAL_S` secondes. | Simple et robuste, adapté à un premier fonctionnement continu. |
| `event` | Dibou est réveillé dès qu'un nouveau mail arrive. | Simulation d'une entreprise « vivante ». |

**Mise en œuvre** : Mailpit propose un webhook et un flux temps réel pour les nouveaux messages. À confirmer dans la documentation de la version fixée (backlog, ticket 7). Si Dibou était arrêté ou si un événement est raté, il fait un rattrapage au démarrage, comme en `poll`.

**Garde-fous, quel que soit le déclencheur**
- Chaque mail n'est traité **qu'une fois** (identifié par son `Message-ID`).
- `DIBOU_MODE` et `DIBOU_KILL_SWITCH` s'appliquent toujours : un déclenchement automatique ne donne aucun droit supplémentaire.
- `DIBOU_MAX_PER_HOUR` limite le débit.
- Pendant les mesures (golden set, comparaison blue/green), le déclencheur reste `manual`.

---

## 5. Règles communes

1. **Valeur absente ou invalide = valeur sûre** (la première de la liste).
2. **Chaque changement est journalisé** : quel flag, ancienne et nouvelle valeur, quand, par qui.
3. **Dibou ne peut pas modifier ses propres flags de sécurité** (`DIBOU_MODE`, `DIBOU_KILL_SWITCH`) : ils sont lus depuis l'environnement, que seule l'équipe contrôle.
4. **Chaque décision de Dibou enregistre la valeur de tous les flags** au moment où elle a été prise.

---

## 6. Combinaisons de référence

| Situation | `MODE` | `TRIGGER` | `WRITE_LEVEL` | `SHADOW` |
|---|---|---|---|---|
| Phase 1 : agent ReAct (saisie, comptabilisation des vertes, jamais de paiement) — flags non branchés | blue | manual | draft | off |
| Saisie simulée | green | manual | simulate | off |
| Saisie réelle, validée par l'équipe | green | manual ou poll | draft | off |
| Dibou autonome | blue | poll ou event | draft | off |
| Mode ombre | green | event | none | on |
