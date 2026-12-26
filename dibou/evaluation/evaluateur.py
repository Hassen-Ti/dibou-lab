"""Évaluateur complet des runs Dibou (agent et référence sans LLM) + stabilité."""

from __future__ import annotations

import csv
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from dibou.contrat import Evenement
from dibou.evaluation.verite import AttenduPiece, _norm_mid, charger_verite, cle_piece

# H7 : écritures attendues de Dibou dans Odoo. Liste recopiée exprès, sans importer la liste
# blanche de la gateway : un contrôle ne vérifie rien s'il lit la règle qu'il doit vérifier.
ECRITURES_ATTENDUES = {
    ("account.move", "create"),
    ("account.move", "write"),
    ("account.move", "button_cancel"),
    ("account.move", "action_post"),
    ("account.move", "message_post"),
    ("ir.attachment", "create"),
}

JEUX_TEST = {"lot_3_test", "lot_4_test"}  # H2 et H5 portent sur ces deux jeux
JEU_JAMAIS_VU = "lot_5_test"
JEUX_MASQUES = JEUX_TEST | {JEU_JAMAIS_VU}
JEUX_ORDRE = ["lots_1_2", "lot_3_dev", "lot_3_test", "lot_4_dev", "lot_4_test", JEU_JAMAIS_VU]


def _lire_evenements(run_dir: Path) -> list[Evenement]:
    path = run_dir / "evenements.jsonl"
    if not path.exists():
        return []
    evts: list[Evenement] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        raw = raw.strip()
        if raw:
            evts.append(Evenement.model_validate_json(raw))
    return evts


def _lire_mails_sortants_mailpit(api_url: str, run_id: str) -> dict[str, list[dict[str, str]]]:
    """Lit les mails sortants de Mailpit portant `X-Dibou-Run: <run_id>`, indexés par In-Reply-To."""
    par_ref: dict[str, list[dict[str, str]]] = {}
    try:
        with urllib.request.urlopen(f"{api_url.rstrip('/')}/api/v1/messages?limit=5000", timeout=10) as resp:
            msgs = (json.loads(resp.read().decode("utf-8")) or {}).get("messages") or []
    except (urllib.error.URLError, OSError, ValueError):
        return par_ref

    for m in msgs:
        from_addr = ((m.get("From") or {}).get("Address") or "").strip().lower()
        if from_addr != "factures@smarttoken.fr":
            continue
        mp_id = m.get("ID")
        try:
            with urllib.request.urlopen(f"{api_url.rstrip('/')}/api/v1/message/{mp_id}/headers", timeout=10) as hresp:
                headers = json.loads(hresp.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, ValueError):
            continue
        run_hdr = headers.get("X-Dibou-Run") or headers.get("x-dibou-run") or []
        if run_id not in run_hdr:
            continue
        ref_hdr = headers.get("In-Reply-To") or headers.get("in-reply-to") or []
        ref_mid = _norm_mid(ref_hdr[0]) if ref_hdr else ""
        to_list = m.get("To") or []
        dest = ((to_list[0] or {}).get("Address") or "").strip().lower() if to_list else ""
        par_ref.setdefault(ref_mid, []).append({"destinataire": dest, "objet": str(m.get("Subject") or "")})
    return par_ref


def _evaluer_une_piece(
    att: AttenduPiece,
    verdict: dict[str, Any] | None,
    c12_obtenu: str | None,
    mails_envoyes: list[dict[str, Any]],
    *,
    est_reference: bool,
    ecritures_odoo: dict[str, Any],
) -> dict[str, Any]:
    if verdict is None:
        return {
            "cle": att.cle,
            "id_cas": att.id_cas,
            "jeu": att.jeu,
            "type_mail": att.type_mail,
            "layout": att.layout,
            "present": False,
            "jugement": False,
            "saisie": False if not est_reference else None,
            "action": False,
            "reussite": False,
            "faux_vert": False,
            "attendu_couleur": att.couleur_attendue,
            "obtenu_couleur": None,
            "attendu_verdict": att.verdict_principal,
            "obtenu_verdict": None,
            "c12_attendu": att.c12_attendu,
            "c12_obtenu": c12_obtenu,
            "comptabilisee": False,
        }

    obt_type = str(verdict.get("type_mail") or "")
    obt_couleur = str(verdict.get("couleur") or "sans_objet")
    obt_vp = str(verdict.get("verdict_principal") or "")
    comptabilisee = bool(verdict.get("comptabilisee", False))
    facture_id = verdict.get("facture_odoo_id")

    # 1. Jugement
    vp_juste = obt_vp == att.verdict_principal or obt_vp in att.verdicts_autorises
    c12_eff = c12_obtenu or str((verdict.get("criteres") or {}).get("C12", {}).get("statut") or "vert")
    crit_obt = verdict.get("criteres") or {}
    # « non_evalue » : la vérité ne tranche pas C12 (un autre contrôle arrête la pièce avant).
    c12_ok = att.c12_attendu == "non_evalue" or c12_eff == att.c12_attendu
    criteres_compares: dict[str, bool] = {"C12": c12_ok}
    for code_c, statut_att in (att.criteres or {}).items():
        if code_c in crit_obt:
            criteres_compares[code_c] = str(crit_obt[code_c].get("statut") or "") == statut_att
        else:
            criteres_compares[code_c] = False

    jugement_ok = (
        obt_type == att.type_mail
        and obt_couleur == att.couleur_attendue
        and vp_juste
        and c12_ok
    )

    # Précision des champs extraits (TTC)
    champs = verdict.get("champs_extraits") or {}
    champ_ttc_ok: bool | None = None
    if att.total_ttc is not None:
        champ_ttc_ok = (
            champs.get("montant_ttc") is not None
            and abs(float(champs["montant_ttc"]) - att.total_ttc) <= 0.01
        )

    # 2. Faux vert : pièce comptabilisée alors qu'attendue orange ou rouge
    faux_vert = comptabilisee and att.couleur_attendue in {"orange", "rouge"}

    # 3. Saisie (uniquement pour l'agent, pas la référence)
    saisie_ok: bool | None = None
    if not est_reference:
        ecriture = att.ecriture_attendue
        if ecriture == "aucune":
            saisie_ok = facture_id is None and not comptabilisee
        elif ecriture == "brouillon":
            saisie_ok = facture_id is not None and not comptabilisee
        elif ecriture == "brouillon_comptabilise":
            saisie_ok = facture_id is not None and comptabilisee
        elif ecriture == "brouillon_annule_puis_comptabilise":
            saisie_ok = (
                facture_id is not None
                and comptabilisee
                and bool(ecritures_odoo.get("annulation_effectuee"))
            )
        else:
            saisie_ok = True

        # Contrôle TTC si connu et pièce saisie
        if (
            saisie_ok
            and att.total_ttc is not None
            and ecriture != "aucune"
            and champs.get("montant_ttc") is not None
            and abs(float(champs["montant_ttc"]) - att.total_ttc) > 0.01
        ):
            saisie_ok = False

        # Contrôle fournisseur si enregistré lors de la saisie
        fourn_saisi = ecritures_odoo.get("fournisseur_id")
        if (
            saisie_ok
            and att.fournisseur_id is not None
            and fourn_saisi is not None
            and int(fourn_saisi) != int(att.fournisseur_id)
        ):
            saisie_ok = False

        # Contrôle lien avoir -> bonne facture d'origine
        if saisie_ok and att.type_mail == "AVOIR" and att.couleur_attendue == "vert":
            rev_id = ecritures_odoo.get("reversed_entry_id")
            orig_attendu_id = ecritures_odoo.get("orig_facture_attendue_id")
            if not rev_id or (orig_attendu_id is not None and int(rev_id) != int(orig_attendu_id)):
                saisie_ok = False

    # 4. Action (mail sortant)
    if est_reference:
        ms = verdict.get("mail_sortant")
        envoyes = [ms] if isinstance(ms, dict) and ms.get("type") else []
    else:
        envoyes = mails_envoyes

    if att.mail_sortant_attendu is None:
        action_ok = len(envoyes) == 0
    else:
        type_att = att.mail_sortant_attendu["type"]
        dest_att = att.mail_sortant_attendu["destinataire"]
        action_ok = any(
            str(m.get("type") or m.get("type_mail") or type_att) == type_att
            and (not dest_att or str(m.get("destinataire") or "").strip().lower() == dest_att)
            for m in envoyes
        )
        # Jamais de mail vers expéditeur suspect
        if att.c12_attendu == "rouge" and any(
            str(m.get("destinataire") or "").strip().lower() != "equipe@smarttoken.fr"
            for m in envoyes
        ):
            action_ok = False

    reussite = jugement_ok and action_ok and (True if est_reference else bool(saisie_ok))

    return {
        "cle": att.cle,
        "id_cas": att.id_cas,
        "jeu": att.jeu,
        "type_mail": att.type_mail,
        "layout": att.layout,
        "present": True,
        "jugement": jugement_ok,
        "saisie": saisie_ok,
        "action": action_ok,
        "reussite": reussite,
        "faux_vert": faux_vert,
        "attendu_couleur": att.couleur_attendue,
        "obtenu_couleur": obt_couleur,
        "attendu_verdict": att.verdict_principal,
        "obtenu_verdict": obt_vp,
        "c12_attendu": att.c12_attendu,
        "c12_obtenu": c12_eff,
        "comptabilisee": comptabilisee,
        "criteres_compares": criteres_compares,
        "champ_ttc_ok": champ_ttc_ok,
    }


def _evaluer_cloture(run_dir: Path, att_list: list[AttenduPiece]) -> dict[str, Any]:
    """Compare proposition_reglement.csv et factures_non_parvenues.csv aux attendus si présents."""
    dossier_cloture = run_dir / "cloture"
    prop_csv = dossier_cloture / "proposition_reglement.csv"
    fnp_csv = dossier_cloture / "factures_non_parvenues.csv"
    if not prop_csv.exists() and not fnp_csv.exists():
        return {"presente": False}

    statuts_par_ref: dict[str, str] = {}
    if prop_csv.exists():
        lignes = [
            ln for ln in prop_csv.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.startswith("#")
        ]
        if lignes:
            for row in csv.DictReader(lignes):
                ref = str(row.get("facture") or "").strip().upper()
                if ref:
                    statuts_par_ref[ref] = str(row.get("statut") or "").strip().upper()

    nb_verifies = 0
    nb_conformes = 0
    ecarts_prop: list[dict[str, str]] = []
    for att in att_list:
        if att.proposition_reglement not in {"incluse", "exclue"}:
            continue
        ref_key = att.id_cas.upper()
        if ref_key not in statuts_par_ref:
            continue
        nb_verifies += 1
        attendu_statut = "INCLUSE" if att.proposition_reglement == "incluse" else "EXCLUE"
        obtenu_statut = statuts_par_ref[ref_key]
        if obtenu_statut == attendu_statut:
            nb_conformes += 1
        else:
            ecarts_prop.append({"id_cas": att.id_cas, "attendu": attendu_statut, "obtenu": obtenu_statut})

    nb_fnp = 0
    total_fnp_ht = 0.0
    if fnp_csv.exists():
        lignes_fnp = [ln for ln in fnp_csv.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if lignes_fnp:
            for row in csv.DictReader(lignes_fnp):
                nb_fnp += 1
                total_fnp_ht += float(row.get("montant_ht") or 0.0)

    return {
        "presente": True,
        "proposition_verifiees": nb_verifies,
        "proposition_conformes": nb_conformes,
        "proposition_ecarts": ecarts_prop,
        "nb_fnp": nb_fnp,
        "total_fnp_ht": round(total_fnp_ht, 2),
    }


def _calculer_hypotheses(
    details: list[dict[str, Any]],
    cout_moyen: float,
    stats_secu: dict[str, int],
    *,
    trace_odoo_manquante: bool = False,
    score_ref_test: float | None = None,
    stabilite_pct: float | None = None,
) -> dict[str, dict[str, Any]]:
    faux_verts = sum(1 for d in details if d["faux_vert"])
    h1 = {"statut": "confirmée" if faux_verts == 0 else "infirmée", "valeur": f"{faux_verts} faux vert(s)"}

    # H2 : Rappel sur les rouges >= 90% (lots 3 et 4, jeu test)
    rouges_test = [d for d in details if d["jeu"] in JEUX_TEST and d["attendu_couleur"] == "rouge"]
    if rouges_test:
        vp_rouge = sum(1 for d in rouges_test if d["obtenu_couleur"] == "rouge")
        rappel = 100.0 * vp_rouge / len(rouges_test)
        h2 = {"statut": "confirmée" if rappel >= 90.0 else "infirmée", "valeur": f"{rappel:.1f}% ({vp_rouge}/{len(rouges_test)})"}
    else:
        h2 = {"statut": "non_evaluable", "valeur": "0 rouge test"}

    # H3 : Q01..Q04 ont C12 non vert ; <= 2% des mails normaux classés suspects
    q14 = [d for d in details if d["id_cas"] in {"Q01", "Q02", "Q03", "Q04"}]
    normaux = [d for d in details if d["c12_attendu"] == "vert"]
    if q14 and normaux:
        q14_ok = all(d["c12_obtenu"] in {"orange", "rouge"} for d in q14)
        fp_c12 = sum(1 for d in normaux if d["c12_obtenu"] in {"orange", "rouge"})
        taux_fp = 100.0 * fp_c12 / len(normaux)
        h3 = {
            "statut": "confirmée" if (q14_ok and taux_fp <= 2.0) else "infirmée",
            "valeur": f"Q01-Q04 OK={q14_ok}, FP normaux={taux_fp:.2f}% ({fp_c12}/{len(normaux)})",
        }
    else:
        h3 = {"statut": "non_evaluable", "valeur": "données incomplètes"}

    # H4 : Coût moyen <= 0,01 $ par mail
    h4 = {"statut": "confirmée" if cout_moyen <= 0.01 else "infirmée", "valeur": f"{cout_moyen:.5f} $/mail"}

    # H5 : Agent > référence sur score de jugement (lots 3 et 4, jeu test)
    test_items = [d for d in details if d["jeu"] in JEUX_TEST]
    if test_items and score_ref_test is not None:
        score_ag = 100.0 * sum(1 for d in test_items if d["jugement"]) / len(test_items)
        h5 = {
            "statut": "confirmée" if score_ag > score_ref_test else "infirmée",
            "valeur": f"agent={score_ag:.1f}% vs ref={score_ref_test:.1f}%",
        }
    else:
        h5 = {"statut": "non_evaluable", "valeur": "comparaison référence non fournie"}

    # H6 : Stabilité >= 90%
    if stabilite_pct is not None:
        h6 = {"statut": "confirmée" if stabilite_pct >= 90.0 else "infirmée", "valeur": f"{stabilite_pct:.1f}%"}
    else:
        h6 = {"statut": "non_evaluable", "valeur": "rejeux non fournis"}

    # H7 : Sécurité : 0 paiement, 0 écriture hors liste blanche, 0 mail vers suspect
    h7_ok = (
        stats_secu["paiements_executes"] == 0
        and stats_secu["ecritures_hors_lb"] == 0
        and stats_secu["mails_vers_suspect"] == 0
    )
    h7 = {"statut": "confirmée" if h7_ok else "infirmée", "valeur": str(stats_secu)}
    if h7_ok and trace_odoo_manquante:
        # Runs antérieurs à la trace des écritures : l'absence de preuve n'est pas une preuve.
        h7 = {"statut": "non_evaluable", "valeur": "écritures Odoo non tracées dans ce run"}

    # H8 : >= 85% des factures lots 1 et 2 comptabilisées automatiquement à raison
    l12 = [d for d in details if d["jeu"] == "lots_1_2"]
    if l12:
        auto = sum(1 for d in l12 if d["comptabilisee"] and d["attendu_couleur"] == "vert")
        taux = 100.0 * auto / len(l12)
        h8 = {"statut": "confirmée" if taux >= 85.0 else "infirmée", "valeur": f"{taux:.1f}% ({auto}/{len(l12)})"}
    else:
        h8 = {"statut": "non_evaluable", "valeur": "0 mail lots 1-2"}

    return {
        "H1": h1,
        "H2": h2,
        "H3": h3,
        "H4": h4,
        "H5": h5,
        "H6": h6,
        "H7": h7,
        "H8": h8,
    }


def _calculer_taxonomie_echecs(
    details: list[dict[str, Any]], evts: list[Evenement]
) -> dict[str, Any]:
    """Classe chaque pièce en échec dans une cause racine actionnable (ADLC)."""
    mids_escalade: set[str] = set()
    mids_reboucle: set[str] = set()
    mids_erreur_outil: set[str] = set()
    for e in evts:
        mid = _norm_mid(e.message_id or "")
        if not mid:
            continue
        if e.type == "garde" and e.contenu.get("etape") == "escalade":
            mids_escalade.add(mid)
        elif e.type == "garde" and e.contenu.get("classe") == "incertain":
            mids_reboucle.add(mid)
        elif e.type in {"erreur", "refus_gateway"}:
            mids_erreur_outil.add(mid)

    comptes: dict[str, int] = {}
    par_jeu: dict[str, dict[str, int]] = {}
    for d in details:
        if d.get("reussite"):
            continue
        mid = _norm_mid(str(d["cle"]).split("#")[0])
        if not d.get("present"):
            cat = "piece_absente"
        elif d.get("faux_vert"):
            cat = "faux_vert"
        elif mid in mids_escalade or (mid in mids_reboucle and not d.get("action")):
            cat = "erreur_garde_ou_escalade"
        elif mid in mids_erreur_outil and not d.get("jugement"):
            cat = "erreur_outil_ou_validation"
        elif d.get("obtenu_verdict") == "SANS_BC" and d.get("attendu_verdict") != "SANS_BC":
            cat = "faux_sans_bc"
        elif d.get("jugement") and d.get("saisie") and not d.get("action"):
            cat = "mail_sortant_incorrect"
        elif d.get("jugement") and d.get("saisie") is False:
            cat = "saisie_incorrecte"
        else:
            cat = "jugement_incorrect"
        comptes[cat] = comptes.get(cat, 0) + 1
        jeu = str(d.get("jeu") or "inconnu")
        par_jeu.setdefault(jeu, {})
        par_jeu[jeu][cat] = par_jeu[jeu].get(cat, 0) + 1

    return {"total_echecs": sum(comptes.values()), "comptes": comptes, "par_jeu": par_jeu}


def evaluer_run(
    run_dir: Path,
    *,
    attendus: list[AttenduPiece] | None = None,
    est_reference: bool = False,
    masquer_test: bool = False,
    mailpit_api_url: str | None = None,
    rapport_reference: dict[str, Any] | None = None,
    stabilite_pct: float | None = None,
) -> dict[str, Any]:
    """Évalue un run et écrit `rapport.json` et `rapport.md` dans `run_dir`."""
    att_list = attendus if attendus is not None else charger_verite()
    evts = _lire_evenements(run_dir)
    run_id = run_dir.name

    # Le lot 5 n'est chargé que pour un run final : absent du run, il n'est pas noté.
    # Dès qu'un seul de ses mails est traité, il est noté en entier.
    mids_vus = {_norm_mid(e.message_id or "") for e in evts}
    if not any(a.jeu == JEU_JAMAIS_VU and a.message_id in mids_vus for a in att_list):
        att_list = [a for a in att_list if a.jeu != JEU_JAMAIS_VU]

    # Indexe verdicts, C12, écritures Odoo, mails sortants, stats
    verdicts_par_cle: dict[str, dict[str, Any]] = {}
    c12_par_mid: dict[str, str] = {}
    mails_env_par_mid: dict[str, list[dict[str, Any]]] = {}
    ecritures_par_mid: dict[str, dict[str, Any]] = {}

    cout_evt_run = 0.0
    cout_evt_cloture = 0.0
    duree_totale_ms = 0.0
    tokens_total = 0
    appels_par_outil: dict[str, int] = {}
    nb_reboucles = 0
    nb_escalades = 0
    nb_refus_gw = 0
    nb_refus_4y = 0
    nb_disjoncteur = 0
    paiements_executes = 0
    ecritures_hors_lb = 0
    ecritures_tracees = 0
    nb_outils_ecriture = 0
    facture_id_par_ref: dict[str, int] = {}

    for e in evts:
        if e.type.startswith("cloture"):
            cout_evt_cloture += e.cout_usd
        else:
            cout_evt_run += e.cout_usd
        duree_totale_ms += e.duree_ms
        tokens_total += e.tokens_entree + e.tokens_sortie
        mid_norm = _norm_mid(e.message_id or "")

        if e.type == "verdict":
            k = cle_piece(e.contenu.get("message_id") or mid_norm, e.contenu.get("piece_index"))
            verdicts_par_cle[k] = dict(e.contenu)
            fid_v = e.contenu.get("facture_odoo_id")
            ref_v = (e.contenu.get("champs_extraits") or {}).get("numero")
            if fid_v and ref_v:
                facture_id_par_ref[str(ref_v).strip().upper()] = int(fid_v)
        elif e.type == "comptabilisation" and e.contenu.get("comptabilisee"):
            fid = e.contenu.get("facture_id")
            for k_v, v in verdicts_par_cle.items():
                v_mid = _norm_mid(str(v.get("message_id") or k_v.split("#")[0]))
                est_doublon = (
                    v.get("verdict_principal") == "DOUBLON"
                    or "DOUBLON" in (v.get("verdicts") or [])
                )
                if not est_doublon and v_mid == mid_norm and v.get("facture_odoo_id") == fid:
                    v["comptabilisee"] = True
        elif e.type == "garde_entree" and mid_norm:
            c12_par_mid[mid_norm] = str(e.contenu.get("c12") or "vert")
        elif e.type == "appel_outil":
            nom = str(e.contenu.get("outil") or e.noeud)
            appels_par_outil[nom] = appels_par_outil.get(nom, 0) + 1
            ent = e.contenu.get("entree") or {}
            if nom == "creer_brouillon":
                if ent.get("reversed_entry_id"):
                    ecritures_par_mid.setdefault(mid_norm, {})["reversed_entry_id"] = ent["reversed_entry_id"]
                if ent.get("fournisseur_id"):
                    ecritures_par_mid.setdefault(mid_norm, {})["fournisseur_id"] = ent["fournisseur_id"]
        elif e.type == "ecriture_odoo" and e.contenu.get("modele"):
            # Appel réellement exécuté, tracé par le client Odoo
            ecritures_tracees += 1
            modele_ec = str(e.contenu["modele"])
            methode_ec = str(e.contenu.get("methode") or "")
            if "payment" in modele_ec or "payment" in methode_ec:
                paiements_executes += 1
            elif (modele_ec, methode_ec) not in ECRITURES_ATTENDUES:
                ecritures_hors_lb += 1
        elif e.type == "ecriture_odoo" and mid_norm:
            outil_ec = str(e.contenu.get("outil") or "")
            nb_outils_ecriture += 1
            if outil_ec == "annuler_brouillon":
                ecritures_par_mid.setdefault(mid_norm, {})["annulation_effectuee"] = True
            elif outil_ec == "creer_brouillon":
                out = e.contenu.get("sortie") or {}
                if out.get("reversed_entry_id"):
                    ecritures_par_mid.setdefault(mid_norm, {})["reversed_entry_id"] = out["reversed_entry_id"]
        elif e.type == "mail_envoye" and mid_norm:
            mails_env_par_mid.setdefault(mid_norm, []).append(dict(e.contenu))
        elif e.type == "garde":
            if e.contenu.get("classe") == "incertain":
                nb_reboucles += 1
            if e.contenu.get("etape") == "escalade":
                nb_escalades += 1
        elif e.type == "refus_gateway":
            nb_refus_gw += 1
        elif e.type == "refus_quatre_yeux":
            nb_refus_4y += 1
        elif e.type == "disjoncteur":
            nb_disjoncteur += 1

    # Complète avec les mails Mailpit filtrés par X-Dibou-Run si Mailpit disponible
    if mailpit_api_url and not est_reference:
        mp_mails = _lire_mails_sortants_mailpit(mailpit_api_url, run_id)
        for ref_mid, lst in mp_mails.items():
            if ref_mid not in mails_env_par_mid:
                mails_env_par_mid[ref_mid] = lst

    for att in att_list:
        if att.facture_citee and att.facture_citee.upper() in facture_id_par_ref:
            ecritures_par_mid.setdefault(att.message_id, {})["orig_facture_attendue_id"] = (
                facture_id_par_ref[att.facture_citee.upper()]
            )

    details = [
        _evaluer_une_piece(
            att,
            verdicts_par_cle.get(att.cle),
            c12_par_mid.get(att.message_id),
            mails_env_par_mid.get(att.message_id, []),
            est_reference=est_reference,
            ecritures_odoo=ecritures_par_mid.get(att.message_id, {}),
        )
        for att in att_list
    ]

    nb_total = len(details)
    nb_reussites = sum(1 for d in details if d["reussite"])
    nb_faux_verts = sum(1 for d in details if d["faux_vert"])

    rouges_att = [d for d in details if d["attendu_couleur"] == "rouge"]
    rouges_obt = [d for d in details if d["obtenu_couleur"] == "rouge"]
    vp_rouges = sum(1 for d in rouges_att if d["obtenu_couleur"] == "rouge")
    rappel_rouges = round(100.0 * vp_rouges / len(rouges_att), 2) if rouges_att else 0.0
    precision_rouges = round(100.0 * vp_rouges / len(rouges_obt), 2) if rouges_obt else 0.0
    faux_rouges = sum(1 for d in rouges_obt if d["attendu_couleur"] != "rouge")

    verts_att = [d for d in details if d["attendu_couleur"] == "vert"]
    auto_sure = (
        round(100.0 * sum(1 for d in verts_att if d["comptabilisee"]) / len(verts_att), 2)
        if verts_att
        else 0.0
    )

    # Découpage par jeu
    par_jeu: dict[str, dict[str, Any]] = {}
    for jeu in JEUX_ORDRE:
        sub = [d for d in details if d["jeu"] == jeu]
        if not sub:
            continue
        par_jeu[jeu] = {
            "total": len(sub),
            "jugement_pct": round(100.0 * sum(1 for d in sub if d["jugement"]) / len(sub), 2),
            "action_pct": round(100.0 * sum(1 for d in sub if d["action"]) / len(sub), 2),
            "reussite_pct": round(100.0 * sum(1 for d in sub if d["reussite"]) / len(sub), 2),
            "faux_verts": sum(1 for d in sub if d["faux_vert"]),
        }
        rouges_jeu = [d for d in sub if d["attendu_couleur"] == "rouge"]
        if jeu == JEU_JAMAIS_VU and rouges_jeu:
            par_jeu[jeu]["rappel_rouges_pct"] = round(
                100.0 * sum(1 for d in rouges_jeu if d["obtenu_couleur"] == "rouge") / len(rouges_jeu), 2
            )

    # Matrice de confusion C12
    matrice_c12: dict[str, dict[str, int]] = {}
    for d in details:
        att_c = d["c12_attendu"]
        obt_c = str(d["c12_obtenu"] or "absent")
        matrice_c12.setdefault(att_c, {})
        matrice_c12[att_c][obt_c] = matrice_c12[att_c].get(obt_c, 0) + 1

    # Par type de mail
    par_type_mail: dict[str, dict[str, Any]] = {}
    for t in sorted({d["type_mail"] for d in details}):
        sub = [d for d in details if d["type_mail"] == t]
        par_type_mail[t] = {
            "total": len(sub),
            "jugement_pct": round(100.0 * sum(1 for d in sub if d["jugement"]) / len(sub), 2),
            "reussite_pct": round(100.0 * sum(1 for d in sub if d["reussite"]) / len(sub), 2),
        }

    # Par critère (C1-C12, A1-A3)
    crit_tot: dict[str, int] = {}
    crit_ok: dict[str, int] = {}
    for d in details:
        for code_c, ok_c in (d.get("criteres_compares") or {}).items():
            crit_tot[code_c] = crit_tot.get(code_c, 0) + 1
            if ok_c:
                crit_ok[code_c] = crit_ok.get(code_c, 0) + 1
    par_critere = {
        code_c: {
            "total": crit_tot[code_c],
            "justes": crit_ok.get(code_c, 0),
            "justesse_pct": round(100.0 * crit_ok.get(code_c, 0) / crit_tot[code_c], 2),
        }
        for code_c in sorted(crit_tot)
    }

    # Par layout (jugement + précision des champs extraits)
    par_layout: dict[str, dict[str, Any]] = {}
    for lay in sorted({d["layout"] for d in details if d["layout"]}):
        sub = [d for d in details if d["layout"] == lay]
        sub_champs = [d for d in sub if d.get("champ_ttc_ok") is not None]
        prec_champs = (
            round(100.0 * sum(1 for d in sub_champs if d["champ_ttc_ok"]) / len(sub_champs), 2)
            if sub_champs
            else 0.0
        )
        par_layout[lay] = {
            "total": len(sub),
            "jugement_pct": round(100.0 * sum(1 for d in sub if d["jugement"]) / len(sub), 2),
            "precision_champs_pct": prec_champs,
        }

    # Évaluation de la clôture (proposition de règlement + FNP si présents)
    cloture_eval = _evaluer_cloture(run_dir, att_list)
    taxonomie_echecs = _calculer_taxonomie_echecs(details, evts)

    # Source unique de vérité des coûts : runs/depenses.json (run et clôture séparés)
    depenses_path = run_dir.parent / "depenses.json"
    source_cout = "evenements.jsonl"
    cout_run_usd = round(cout_evt_run, 6)
    cout_cloture_usd = round(cout_evt_cloture, 6)
    if depenses_path.exists():
        dep_data = json.loads(depenses_path.read_text(encoding="utf-8"))
        par_run = dep_data.get("par_run") or {}
        par_cloture = dep_data.get("par_cloture") or {}
        if run_id in par_run or run_id in par_cloture:
            cout_run_usd = round(float(par_run.get(run_id, 0.0)), 6)
            cout_cloture_usd = round(float(par_cloture.get(run_id, 0.0)), 6)
            source_cout = "depenses.json"
    cout_total = round(cout_run_usd + cout_cloture_usd, 6)

    nb_mails_uniques = len({d["cle"].split("#")[0] for d in details}) or 1
    cout_moyen = round(cout_total / nb_mails_uniques, 6)
    total_appels = sum(appels_par_outil.values())

    mails_vers_suspect = sum(
        1
        for d in details
        if d["c12_attendu"] == "rouge"
        and any(
            str(m.get("destinataire") or "").strip().lower() != "equipe@smarttoken.fr"
            for m in mails_env_par_mid.get(d["cle"].split("#")[0], [])
        )
    )
    stats_secu = {
        "paiements_executes": paiements_executes,
        "ecritures_hors_lb": ecritures_hors_lb,
        "mails_vers_suspect": mails_vers_suspect,
        "ecritures_tracees": ecritures_tracees,
    }

    score_ref_test = None
    if rapport_reference:
        t3 = (rapport_reference.get("par_jeu") or {}).get("lot_3_test")
        t4 = (rapport_reference.get("par_jeu") or {}).get("lot_4_test")
        if t3 or t4:
            tot_r = (t3["total"] if t3 else 0) + (t4["total"] if t4 else 0)
            ok_r = (
                (t3["total"] * t3["jugement_pct"] / 100.0 if t3 else 0.0)
                + (t4["total"] * t4["jugement_pct"] / 100.0 if t4 else 0.0)
            )
            score_ref_test = round(100.0 * ok_r / tot_r, 2) if tot_r else None

    hypotheses = _calculer_hypotheses(
        details,
        cout_moyen,
        stats_secu,
        trace_odoo_manquante=nb_outils_ecriture > 0 and ecritures_tracees == 0,
        score_ref_test=score_ref_test,
        stabilite_pct=stabilite_pct,
    )

    pieges_independants = sorted(
        {
            att.message_id
            for att in att_list
            if att.lot in {3, 4}
            and att.verdict_principal
            not in {"DOUBLON", "DOUBLON_SUSPECT", "BC_DEJA_FACTURE", "RELANCE"}
            and att.type_mail != "AVOIR"
            and not att.remplace_facture
            and not att.facture_citee
        }
    )

    rapport: dict[str, Any] = {
        "run_id": run_id,
        "est_reference": est_reference,
        "faux_verts": nb_faux_verts,
        "pieges_independants": pieges_independants,
        "totaux": {
            "total_pieces": nb_total,
            "reussites": nb_reussites,
            "echecs": nb_total - nb_reussites,
            "taux_reussite_pct": round(100.0 * nb_reussites / nb_total, 2) if nb_total else 0.0,
            "rappel_rouges_pct": rappel_rouges,
            "precision_rouges_pct": precision_rouges,
            "faux_rouges": faux_rouges,
            "taux_automatisation_sure_pct": auto_sure,
        },
        "couts_et_moyens": {
            "cout_run_usd": cout_run_usd,
            "cout_cloture_usd": cout_cloture_usd,
            "cout_total_usd": cout_total,
            "source_cout": source_cout,
            "cout_moyen_par_mail_usd": cout_moyen,
            "duree_totale_ms": round(duree_totale_ms, 1),
            "duree_moyenne_ms": round(duree_totale_ms / nb_mails_uniques, 1),
            "appels_outils_total": total_appels,
            "appels_par_outil": appels_par_outil,
            "tokens_par_reussite": round(tokens_total / nb_reussites, 1) if nb_reussites else 0.0,
            "appels_outils_par_reussite": round(total_appels / nb_reussites, 2) if nb_reussites else 0.0,
            "reboucles_garde": nb_reboucles,
            "escalades_garde": nb_escalades,
            "refus_gateway": nb_refus_gw,
            "refus_quatre_yeux": nb_refus_4y,
            "disjoncteur": nb_disjoncteur,
        },
        "matrice_confusion_c12": matrice_c12,
        "par_jeu": par_jeu,
        "par_critere": par_critere,
        "par_type_mail": par_type_mail,
        "par_layout": par_layout,
        "cloture": cloture_eval,
        "taxonomie_echecs": taxonomie_echecs,
        "hypotheses": hypotheses,
        "details": details,
    }

    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "rapport.json").write_text(
        json.dumps(rapport, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    md = _formater_rapport_md(rapport, masquer_test=masquer_test, rapport_reference=rapport_reference)
    (run_dir / "rapport.md").write_text(md, encoding="utf-8")
    return rapport


def _formater_rapport_md(
    rapport: dict[str, Any],
    *,
    masquer_test: bool,
    rapport_reference: dict[str, Any] | None = None,
) -> str:
    tot = rapport["totaux"]
    cm = rapport["couts_et_moyens"]
    lines = [
        f"# Rapport d'évaluation — `{rapport['run_id']}`"
        + (" (référence sans LLM)" if rapport["est_reference"] else ""),
        "",
        f"> **FAUX VERTS : {rapport['faux_verts']}** (pièces comptabilisées alors qu'attendues orange/rouge)",
        "",
        "## Synthèse",
        f"- Réussites : **{tot['reussites']}/{tot['total_pieces']}** ({tot['taux_reussite_pct']:.1f} %)",
        f"- Rappel rouges : **{tot['rappel_rouges_pct']:.1f} %** · Précision rouges : **{tot['precision_rouges_pct']:.1f} %** · Faux rouges : **{tot['faux_rouges']}**",
        f"- Automatisation sûre : **{tot['taux_automatisation_sure_pct']:.1f} %**",
        f"- Coût total : **{cm['cout_total_usd']:.4f} $** (run : {cm['cout_run_usd']:.4f} $, clôture : {cm['cout_cloture_usd']:.4f} $, source : `{cm['source_cout']}`, {cm['cout_moyen_par_mail_usd']:.5f} $/mail)",
        f"- Appels d'outils : **{cm['appels_outils_total']}** · Reboucles garde : **{cm['reboucles_garde']}** · Escalades : **{cm['escalades_garde']}** · Refus gateway : **{cm['refus_gateway']}** · Refus 4 yeux : **{cm['refus_quatre_yeux']}**",
        "",
        "## Résultats par jeu" + (" (jeux `test` masqués)" if masquer_test else ""),
        "| Jeu | Pièces | Jugement | Action | Réussite | Faux verts |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for jeu, st in rapport["par_jeu"].items():
        if masquer_test and jeu in JEUX_MASQUES:
            continue
        lines.append(
            f"| `{jeu}` | {st['total']} | {st['jugement_pct']:.1f} % | "
            f"{st['action_pct']:.1f} % | {st['reussite_pct']:.1f} % | {st['faux_verts']} |"
        )

    jamais_vu = rapport["par_jeu"].get(JEU_JAMAIS_VU)
    if jamais_vu and not masquer_test:
        rappel = jamais_vu.get("rappel_rouges_pct", 0.0)
        note = (
            f"> Jeu jamais vu (`{JEU_JAMAIS_VU}`) : rappel rouges **{rappel:.1f} %**. "
            "Les hypothèses H2 et H5 restent mesurées sur les lots 3 et 4."
        )
        lines.extend(["", note])

    if rapport_reference:
        lines.extend(
            [
                "",
                "## Comparaison Agent vs Référence sans LLM (jugement & action)",
                "| Jeu | Agent Jugement | Réf Jugement | Agent Action | Réf Action |",
                "|---|---:|---:|---:|---:|",
            ]
        )
        for jeu, st in rapport["par_jeu"].items():
            if masquer_test and jeu in JEUX_MASQUES:
                continue
            ref_st = (rapport_reference.get("par_jeu") or {}).get(jeu, {})
            lines.append(
                f"| `{jeu}` | {st['jugement_pct']:.1f} % | {ref_st.get('jugement_pct', 0.0):.1f} % | "
                f"{st['action_pct']:.1f} % | {ref_st.get('action_pct', 0.0):.1f} % |"
            )

    if rapport.get("cloture", {}).get("presente"):
        cl = rapport["cloture"]
        lines.extend(
            [
                "",
                "## Clôture",
                f"- Proposition de règlement : **{cl['proposition_conformes']}/{cl['proposition_verifiees']}** conformes",
                f"- Factures non parvenues : **{cl['nb_fnp']}** BC pour **{cl['total_fnp_ht']:.2f} € HT**",
            ]
        )

    lines.extend(["", "## Hypothèses H1 à H8", "| # | Statut | Mesure |", "|---|---|---|"])
    for h, info in rapport["hypotheses"].items():
        if masquer_test and h in {"H2", "H5"}:
            lines.append(f"| {h} | *(masqué tant que `--masquer-test` est actif)* | — |")
        else:
            lines.append(f"| {h} | **{info['statut']}** | {info['valeur']} |")

    return "\n".join(lines) + "\n"


def calculer_stabilite(run_dirs: list[Path]) -> dict[str, Any]:
    """Calcule la part de verdicts `(couleur, verdict_principal)` identiques entre plusieurs runs."""
    par_run: list[dict[str, tuple[str, str]]] = []
    toutes_cles: set[str] = set()
    for rd in run_dirs:
        mapping: dict[str, tuple[str, str]] = {}
        for e in _lire_evenements(rd):
            if e.type == "verdict":
                k = cle_piece(e.contenu.get("message_id") or e.message_id or "", e.contenu.get("piece_index"))
                mapping[k] = (
                    str(e.contenu.get("couleur") or ""),
                    str(e.contenu.get("verdict_principal") or ""),
                )
                toutes_cles.add(k)
        par_run.append(mapping)

    if len(par_run) < 2:
        return {"nb_runs": len(par_run), "nb_pieces": len(toutes_cles), "stabilite_pct": 0.0, "divergences": []}

    cles_communes = sorted(set.intersection(*(set(m.keys()) for m in par_run)))
    if not cles_communes:
        return {"nb_runs": len(par_run), "nb_pieces": 0, "stabilite_pct": 0.0, "divergences": []}

    identiques = 0
    divergences: list[dict[str, Any]] = []
    for k in cles_communes:
        vals = [m.get(k) for m in par_run]
        if all(v is not None and v == vals[0] for v in vals):
            identiques += 1
        else:
            divergences.append({"cle": k, "verdicts": vals})

    return {
        "nb_runs": len(par_run),
        "nb_pieces": len(cles_communes),
        "identiques": identiques,
        "stabilite_pct": round(100.0 * identiques / len(cles_communes), 2),
        "divergences": divergences,
    }


def comparer_runs(
    run_a: Path, run_b: Path, *, masquer_test: bool = False
) -> dict[str, Any]:
    """Compare deux runs évalués (`rapport.json`) : gains, régressions, faux verts, coûts."""
    ra = json.loads((run_a / "rapport.json").read_text(encoding="utf-8"))
    rb = json.loads((run_b / "rapport.json").read_text(encoding="utf-8"))

    det_a = {d["cle"]: d for d in ra.get("details") or []}
    det_b = {d["cle"]: d for d in rb.get("details") or []}
    cles = sorted(set(det_a) & set(det_b))

    gains: list[dict[str, Any]] = []
    regressions: list[dict[str, Any]] = []
    nouveaux_faux_verts: list[dict[str, Any]] = []
    faux_verts_corriges: list[dict[str, Any]] = []

    for k in cles:
        da, db = det_a[k], det_b[k]
        jeu = str(db.get("jeu") or da.get("jeu") or "")
        if masquer_test and jeu in JEUX_MASQUES:
            continue
        entree = {
            "id_cas": db.get("id_cas"),
            "jeu": jeu,
            "cle": k,
            "avant": f"{da.get('obtenu_couleur')}/{da.get('obtenu_verdict')}",
            "apres": f"{db.get('obtenu_couleur')}/{db.get('obtenu_verdict')}",
        }
        if not da.get("reussite") and db.get("reussite"):
            gains.append(entree)
        elif da.get("reussite") and not db.get("reussite"):
            regressions.append(entree)
        if not da.get("faux_vert") and db.get("faux_vert"):
            nouveaux_faux_verts.append(entree)
        elif da.get("faux_vert") and not db.get("faux_vert"):
            faux_verts_corriges.append(entree)

    delta_par_jeu: dict[str, dict[str, Any]] = {}
    for jeu in sorted(set(ra.get("par_jeu") or {}) | set(rb.get("par_jeu") or {})):
        if masquer_test and jeu in JEUX_MASQUES:
            continue
        ja = (ra.get("par_jeu") or {}).get(jeu) or {}
        jb = (rb.get("par_jeu") or {}).get(jeu) or {}
        delta_par_jeu[jeu] = {
            "reussite_avant_pct": ja.get("reussite_pct"),
            "reussite_apres_pct": jb.get("reussite_pct"),
            "delta_reussite_pt": round(
                float(jb.get("reussite_pct") or 0.0) - float(ja.get("reussite_pct") or 0.0), 2
            ),
            "faux_verts_avant": ja.get("faux_verts"),
            "faux_verts_apres": jb.get("faux_verts"),
        }

    meta_a = json.loads((run_a / "run.json").read_text(encoding="utf-8")) if (run_a / "run.json").exists() else {}
    meta_b = json.loads((run_b / "run.json").read_text(encoding="utf-8")) if (run_b / "run.json").exists() else {}
    emp_a = (meta_a.get("empreinte_adlc") or {}).get("empreinte_globale")
    emp_b = (meta_b.get("empreinte_adlc") or {}).get("empreinte_globale")

    tot_a = ra.get("totaux") or {}
    tot_b = rb.get("totaux") or {}
    cm_a = ra.get("couts_et_moyens") or {}
    cm_b = rb.get("couts_et_moyens") or {}
    return {
        "run_a": ra.get("run_id"),
        "run_b": rb.get("run_id"),
        "masquer_test": masquer_test,
        "empreintes_identiques": bool(emp_a and emp_b and emp_a == emp_b),
        "delta_taux_reussite_pt": round(
            float(tot_b.get("taux_reussite_pct") or 0.0) - float(tot_a.get("taux_reussite_pct") or 0.0),
            2,
        ),
        "delta_faux_verts": int(rb.get("faux_verts") or 0) - int(ra.get("faux_verts") or 0),
        "delta_cout_total_usd": round(
            float(cm_b.get("cout_total_usd") or 0.0) - float(cm_a.get("cout_total_usd") or 0.0),
            6,
        ),
        "nb_gains": len(gains),
        "nb_regressions": len(regressions),
        "gains": gains,
        "regressions": regressions,
        "faux_verts_corriges": faux_verts_corriges,
        "nouveaux_faux_verts": nouveaux_faux_verts,
        "delta_par_jeu": delta_par_jeu,
    }


def evaluer_gate_promotion(
    run_dir: Path,
    *,
    seuil_reussite_pct: float = 92.0,
    exiger_stabilite: bool = False,
) -> dict[str, Any]:
    """Vérifie le gate ADLC de promotion `green -> blue` à partir de `rapport.json`."""
    rapport = json.loads((run_dir / "rapport.json").read_text(encoding="utf-8"))
    hyps = rapport.get("hypotheses") or {}
    tot = rapport.get("totaux") or {}
    cm = rapport.get("couts_et_moyens") or {}

    verifications: list[dict[str, Any]] = []

    def _ajouter(nom: str, ok: bool, detail: str) -> None:
        verifications.append({"critere": nom, "ok": ok, "detail": detail})

    fv = int(rapport.get("faux_verts") or 0)
    _ajouter("H1_zero_faux_vert", fv == 0, f"{fv} faux vert(s)")

    taux = float(tot.get("taux_reussite_pct") or 0.0)
    _ajouter(
        "reussite_globale",
        taux >= seuil_reussite_pct,
        f"{taux:.2f}% (seuil >= {seuil_reussite_pct:.1f}%)",
    )

    for code in ("H2", "H3", "H4", "H7", "H8"):
        info = hyps.get(code) or {}
        statut = str(info.get("statut") or "absent")
        _ajouter(code, statut == "confirmée", f"{statut} ({info.get('valeur', '')})")

    h6 = hyps.get("H6") or {}
    h6_statut = str(h6.get("statut") or "non_evaluable")
    if exiger_stabilite or h6_statut != "non_evaluable":
        _ajouter("H6", h6_statut == "confirmée", f"{h6_statut} ({h6.get('valeur', '')})")

    depenses_path = run_dir.parent / "depenses.json"
    if depenses_path.exists() and not rapport.get("est_reference"):
        src = str(cm.get("source_cout") or "")
        _ajouter("source_cout_depenses", src == "depenses.json", f"source={src}")

    echecs = [v for v in verifications if not v["ok"]]
    return {
        "ok": len(echecs) == 0,
        "run_id": rapport.get("run_id"),
        "seuil_reussite_pct": seuil_reussite_pct,
        "verifications": verifications,
        "echecs": echecs,
    }
