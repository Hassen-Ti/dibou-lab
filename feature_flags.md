# Feature flags de Dibou

*Mis à jour le 4 décembre 2026 — aucun flag n'est encore implémenté.*

Un **feature flag** est un réglage que l'équipe change **sans modifier le code** de Dibou. Chacun est une variable d'environnement, dans `.env`. L'équipe les règle, Dibou les lit.

Deux familles :
- **Gates** : ouvrent ou ferment une capacité (`on`/`off`, `0`/`1`).
- **Flags à valeurs** : choisissent une option parmi plusieurs.

**Statuts** : ✅ Fait · 🔄 En cours · ⬜ Pas encore fait · ❌ Erreur

---

## 1. Gates

| Statut | Gate | Valeurs (la première est la valeur par défaut) | Ce qu'il fait |
|---|---|---|---|
| ⬜ | `DIBOU_KILL_SWITCH` | `0` · `1` | À `1`, Dibou n'écrit plus rien dans Odoo et repasse en green immédiatement. L'arrêt d'urgence. |
| ⬜ | `DIBOU_AI` | `off` · `on` | Règles fixes seules, ou règles + IA sur les cas flous. Permet de comparer les deux et de continuer sans IA si le modèle est indisponible. |
| ⬜ | `DIBOU_SHADOW` | `off` · `on` | Mode ombre : Dibou traite les nouvelles factures sans rien décider ; ses verdicts sont comparés à ceux de l'équipe. |

## 2. Flags à valeurs

| Statut | Flag | Valeurs (la première est la valeur par défaut) | Ce qu'il fait |
|---|---|---|---|
| ⬜ | `DIBOU_MODE` | `green` · `blue` | Dibou propose et attend la validation de l'équipe (green), ou agit seul (blue). Choisit aussi les identifiants Odoo utilisés. |
| ⬜ | `DIBOU_WRITE_LEVEL` | `none` · `simulate` · `draft` | Ce que Dibou a le droit d'écrire : rien (V1), un fichier JSON de saisie (V2), des brouillons dans Odoo (V3). |
| ⬜ | `DIBOU_TRIGGER` | `manual` · `poll` · `event` | **Quand** Dibou se met au travail : à la commande, en relevant la boîte à intervalle régulier, ou dès qu'un nouveau mail arrive. Détail au paragraphe 4. |
| ⬜ | `DIBOU_AI_PROVIDER` | `gemini` · `mistral` · `openai` | Quel modèle d'IA Dibou utilise. Les trois sont comparés sur les mêmes factures. Une clé API par fournisseur, dans `.env`. |
| ⬜ | `DIBOU_SAMPLING` | `0.05` · `0` · autre valeur entre 0 et 1 | Part des factures revérifiée à la main, même en blue. `0.05` = 1 facture sur 20 ; `0` = désactivé. |
| ⬜ | `DIBOU_NOTIFY` | `log` · `mail` | Où partent les alertes : dans le journal seulement, ou aussi par mail (vers une boîte de l'équipe dans Mailpit). *Idée à valider.* |

## 3. Paramètres (pas des feature flags)

| Variable | Rôle |
|---|---|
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

| Situation | `MODE` | `TRIGGER` | `WRITE_LEVEL` | `AI` | `SHADOW` |
|---|---|---|---|---|---|
| Mesure de la baseline (V1) | green | manual | none | off | off |
| Mesure avec IA (V1) | green | manual | none | on | off |
| Saisie simulée (V2) | green | manual | simulate | on | off |
| Saisie réelle, validée par l'équipe (V3) | green | manual ou poll | draft | on | off |
| Dibou autonome (V3) | blue | poll ou event | draft | on | off |
| Mode ombre | green | event | none | on | on |
