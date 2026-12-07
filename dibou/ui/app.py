"""Interface Streamlit locale de pilotage du labo Dibou (7 pages, lecture seule Odoo/Mailpit).

Lancement :
  streamlit run dibou/ui/app.py --server.address 127.0.0.1 --server.port 8501
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import streamlit as st

from dibou.runs import get_runs_dir, ouvrir_run

ROOT_DIR = Path(__file__).resolve().parents[2]
DOCS_DIR = ROOT_DIR / "docs"
GRAPHE_MMD_PATH = DOCS_DIR / "graphe_agent.mmd"
SYSTEM_DESIGN_PATH = DOCS_DIR / "system_design.md"

PAGES = [
    "Runs",
    "Rapport",
    "Pièges",
    "Trace",
    "Fournisseurs",
    "Clôture",
    "Système",
]


def _lister_runs(runs_dir: Path) -> list[dict[str, Any]]:
    lignes: list[dict[str, Any]] = []
    if not runs_dir.exists():
        return lignes
    for child in sorted(runs_dir.iterdir(), reverse=True):
        if not child.is_dir():
            continue
        meta: dict[str, Any] = {}
        rj = child / "run.json"
        if rj.exists():
            meta = json.loads(rj.read_text(encoding="utf-8"))
        rapport: dict[str, Any] = {}
        rap_path = child / "rapport.json"
        if rap_path.exists():
            rapport = json.loads(rap_path.read_text(encoding="utf-8"))
        tot = rapport.get("totaux") or {}
        cm = rapport.get("couts_et_moyens") or {}
        lignes.append(
            {
                "run_id": child.name,
                "dossier": child,
                "date": str(meta.get("date_creation") or "")[:19],
                "mode": str(meta.get("DIBOU_RUN_MODE") or meta.get("DIBOU_MODE") or "—"),
                "mails": int(tot.get("total_pieces") or 0),
                "cout_usd": float(cm.get("cout_total_usd") or 0.0),
                "reussites": int(tot.get("reussites") or 0),
                "faux_verts": int(rapport.get("faux_verts") or 0),
                "rapport": rapport,
            }
        )
    return lignes


def _lire_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        raw = raw.strip()
        if raw:
            out.append(json.loads(raw))
    return out


def _page_runs(runs_dir: Path, runs: list[dict[str, Any]], run_courant: dict[str, Any] | None) -> None:
    st.header("Runs et interrupteur")

    col1, col2 = st.columns(2)
    with col1:
        choix_mode = st.radio(
            "Interrupteur de run",
            options=["Nouveau dossier d'événements + mémoire", "Continuer le run courant"],
            key="interrupteur_mode",
        )
    with col2:
        if st.button("Appliquer l'interrupteur", key="btn_appliquer_interrupteur"):
            mode_val = "nouveau" if choix_mode.startswith("Nouveau") else "continuer"
            nouveau = ouvrir_run(mode=mode_val, runs_dir=runs_dir)
            st.success(f"Run actif : {nouveau.run_id} (mode={mode_val})")

    if runs:
        st.subheader("Liste des runs")
        st.dataframe(
            [
                {
                    "Run": r["run_id"],
                    "Date": r["date"],
                    "Mode": r["mode"],
                    "Pièces": r["mails"],
                    "Coût ($)": round(r["cout_usd"], 5),
                    "Réussites": r["reussites"],
                    "Faux verts": r["faux_verts"],
                }
                for r in runs
            ],
            use_container_width=True,
        )
    else:
        st.info("Aucun run trouvé dans ce dossier.")

    if run_courant:
        st.subheader(f"Alertes du run `{run_courant['run_id']}`")
        alertes = _lire_jsonl(run_courant["dossier"] / "alertes.jsonl")
        if alertes:
            st.dataframe(alertes, use_container_width=True)
        else:
            st.success("Aucune alerte enregistrée pour ce run.")


def _page_rapport(runs_dir: Path, run_courant: dict[str, Any] | None) -> None:
    st.header("Rapport d'évaluation")
    if not run_courant or not run_courant["rapport"]:
        st.info("Aucun `rapport.json` disponible pour ce run.")
        return

    rap = run_courant["rapport"]
    tot = rap.get("totaux") or {}
    cm = rap.get("couts_et_moyens") or {}

    faux_verts = int(rap.get("faux_verts") or 0)
    if faux_verts == 0:
        st.success("FAUX VERTS : 0 (aucune pièce orange/rouge comptabilisée)")
    else:
        st.error(f"FAUX VERTS : {faux_verts} pièce(s) comptabilisée(s) à tort !")

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Réussites", f"{tot.get('reussites', 0)}/{tot.get('total_pieces', 0)}")
    c2.metric("Coût total", f"{cm.get('cout_total_usd', 0.0):.4f} $")
    c3.metric("Temps moyen", f"{cm.get('duree_moyenne_ms', 0.0):.0f} ms")
    c4.metric("Appels outils", int(cm.get("appels_outils_total") or 0))

    st.caption(
        f"Tokens / tâche réussie : {cm.get('tokens_par_reussite', 0.0)} · "
        f"Appels outils / tâche réussie : {cm.get('appels_outils_par_reussite', 0.0)}"
    )

    st.subheader("Hypothèses H1 à H8")
    hyps = rap.get("hypotheses") or {}
    st.dataframe(
        [{"Hypothèse": k, "Statut": v.get("statut"), "Mesure": v.get("valeur")} for k, v in hyps.items()],
        use_container_width=True,
    )

    st.subheader("Scores par jeu (jugement, action, réussite)")
    par_jeu = rap.get("par_jeu") or {}
    st.dataframe(
        [{"Jeu": j, **vals} for j, vals in par_jeu.items()],
        use_container_width=True,
    )

    # Comparaison avec runs/reference/rapport.json si disponible
    ref_path = runs_dir / "reference" / "rapport.json"
    if ref_path.exists() and run_courant["run_id"] != "reference":
        ref_rap = json.loads(ref_path.read_text(encoding="utf-8"))
        st.subheader("Agent vs Référence sans LLM")
        rows_cmp = []
        for jeu, st_ag in par_jeu.items():
            st_ref = (ref_rap.get("par_jeu") or {}).get(jeu, {})
            rows_cmp.append(
                {
                    "Jeu": jeu,
                    "Agent Jugement %": st_ag.get("jugement_pct", 0.0),
                    "Réf Jugement %": st_ref.get("jugement_pct", 0.0),
                    "Agent Action %": st_ag.get("action_pct", 0.0),
                    "Réf Action %": st_ref.get("action_pct", 0.0),
                }
            )
        st.dataframe(rows_cmp, use_container_width=True)


def _page_pieges(run_courant: dict[str, Any] | None) -> None:
    st.header("Pièges (lots 3 et 4)")
    if not run_courant or not run_courant["rapport"]:
        st.info("Aucun `rapport.json` disponible pour afficher les pièges.")
        return
    details = run_courant["rapport"].get("details") or []
    pieges = [d for d in details if str(d.get("jeu") or "").startswith(("lot_3", "lot_4"))]
    if not pieges:
        st.info("Aucun piège présent dans ce rapport.")
        return

    rows = []
    for p in pieges:
        present = bool(p.get("present", False))
        rows.append(
            {
                "Cas": p.get("id_cas"),
                "Jeu": p.get("jeu"),
                "Statut": ("Réussi" if p.get("reussite") else "Échec") if present else "Non traité",
                "Attendu": f"{p.get('attendu_couleur')} / {p.get('attendu_verdict')}",
                "Obtenu": f"{p.get('obtenu_couleur')} / {p.get('obtenu_verdict')}" if present else "non traité",
                "C12": f"{p.get('c12_attendu')} -> {p.get('c12_obtenu')}",
                "Clé trace": p.get("cle"),
            }
        )
    st.dataframe(rows, use_container_width=True)


def _page_trace(run_courant: dict[str, Any] | None) -> None:
    st.header("Trace détaillée d'un mail")
    if not run_courant:
        st.info("Aucun run sélectionné.")
        return
    evts = _lire_jsonl(run_courant["dossier"] / "evenements.jsonl")
    mids = sorted({str(e.get("message_id")) for e in evts if e.get("message_id")})
    if not mids:
        st.info("Aucun événement avec `message_id` dans ce run.")
        return
    mid_sel = st.selectbox("Mail (message_id)", options=mids, key="trace_mid")
    evts_mail = [e for e in evts if e.get("message_id") == mid_sel]
    st.dataframe(
        [
            {
                "Horodatage": str(e.get("horodatage") or "")[:19],
                "Nœud": e.get("noeud"),
                "Type": e.get("type"),
                "Durée (ms)": round(float(e.get("duree_ms") or 0.0), 1),
                "Tokens IN/OUT": f"{e.get('tokens_entree', 0)}/{e.get('tokens_sortie', 0)}",
                "Coût ($)": round(float(e.get("cout_usd") or 0.0), 6),
                "Contenu": json.dumps(e.get("contenu") or {}, ensure_ascii=False)[:180],
            }
            for e in evts_mail
        ],
        use_container_width=True,
    )


def _page_fournisseurs(run_courant: dict[str, Any] | None) -> None:
    st.header("Échanges fournisseurs et litiges ouverts")
    if not run_courant:
        st.info("Aucun run sélectionné.")
        return
    evts = _lire_jsonl(run_courant["dossier"] / "evenements.jsonl")
    mails_env = [e for e in evts if e.get("type") == "mail_envoye"]
    if mails_env:
        st.subheader("Mails envoyés par Dibou")
        st.dataframe(
            [
                {
                    "Horodatage": str(e.get("horodatage") or "")[:19],
                    "Type": (e.get("contenu") or {}).get("type_mail"),
                    "Destinataire": (e.get("contenu") or {}).get("destinataire"),
                    "Objet": (e.get("contenu") or {}).get("objet"),
                    "Référence": e.get("message_id"),
                }
                for e in mails_env
            ],
            use_container_width=True,
        )
        litiges = [
            e
            for e in mails_env
            if (e.get("contenu") or {}).get("type_mail") in {"REJET_MOTIVE", "DEMANDE_AVOIR"}
        ]
        st.metric("Litiges ouverts (rejets & demandes d'avoir)", len(litiges))
    else:
        st.info("Aucun mail sortant enregistré pour ce run.")


def _page_cloture(run_courant: dict[str, Any] | None) -> None:
    st.header("Clôture et proposition de règlement")
    if not run_courant:
        st.info("Aucun run sélectionné.")
        return
    cl_dir = run_courant["dossier"] / "cloture"
    if not cl_dir.exists():
        st.info("Clôture non générée pour ce run (`python -m dibou.cloture runs/<run>`).")
        return

    st.warning("Proposition — aucun paiement n'a été exécuté.")
    for titre, fname in [
        ("Proposition de règlement", "proposition_reglement.md"),
        ("Balance âgée", "balance_agee.md"),
        ("Factures non parvenues (FNP)", "factures_non_parvenues.md"),
        ("Note de clôture", "note_cloture.md"),
    ]:
        fpath = cl_dir / fname
        if fpath.exists():
            st.subheader(titre)
            st.markdown(fpath.read_text(encoding="utf-8"))


def _page_systeme() -> None:
    st.header("Architecture et System Design")
    if GRAPHE_MMD_PATH.exists():
        st.subheader("Graphe de l'agent (`docs/graphe_agent.mmd`)")
        st.code(GRAPHE_MMD_PATH.read_text(encoding="utf-8"), language="mermaid")
    else:
        st.warning("`docs/graphe_agent.mmd` introuvable.")

    if SYSTEM_DESIGN_PATH.exists():
        st.subheader("Document `docs/system_design.md`")
        st.markdown(SYSTEM_DESIGN_PATH.read_text(encoding="utf-8"))


def main() -> None:
    st.set_page_config(page_title="Dibou Lab — Pilotage", layout="wide")
    runs_dir = get_runs_dir()
    runs = _lister_runs(runs_dir)

    st.sidebar.title("Dibou Lab")
    page = st.sidebar.radio("Navigation", options=PAGES, key="nav_page")

    run_courant = None
    if runs:
        run_ids = [r["run_id"] for r in runs]
        sel_id = st.sidebar.selectbox("Run sélectionné", options=run_ids, key="sel_run")
        run_courant = next((r for r in runs if r["run_id"] == sel_id), runs[0])

    if page == "Runs":
        _page_runs(runs_dir, runs, run_courant)
    elif page == "Rapport":
        _page_rapport(runs_dir, run_courant)
    elif page == "Pièges":
        _page_pieges(run_courant)
    elif page == "Trace":
        _page_trace(run_courant)
    elif page == "Fournisseurs":
        _page_fournisseurs(run_courant)
    elif page == "Clôture":
        _page_cloture(run_courant)
    elif page == "Système":
        _page_systeme()


if __name__ == "__main__":
    main()
