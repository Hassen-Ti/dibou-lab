"""Itération 3 : causes racines relevées dans les traces, reproduites sans appel OpenAI."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from dibou.agent.garde import ResultatGardeAction, evaluer_garde_action
from dibou.agent.graphe import construire_graphe, construire_outils_llm
from dibou.contrat import CRITERES_AUTORISES, MailEntrant, PieceJointe
from dibou.gateway.odoo import RefusGatewayError
from dibou.gateway.quatre_yeux import ResultatQuatreYeux
from dibou.tests.aides import texte_facture
from dibou.tests.test_agent_unit import InMemoryOdoo, ScriptedLLM, _env_test

MID = "<fa-iter3@nordissolutions.fr>"


class OdooAvecDomaine(InMemoryOdoo):
    """Applique vraiment les filtres de recherche et la limite, comme Odoo."""

    def search_read(self, model: str, *, domain: list[Any], **kwargs: Any) -> list[dict[str, Any]]:
        if model not in {"purchase.order", "account.move"}:
            return super().search_read(model, domain=domain, **kwargs)
        ops = {
            "=": lambda a, b: a == b,
            "!=": lambda a, b: a != b,
            "in": lambda a, b: a in b,
            ">=": lambda a, b: a >= b,
            "<=": lambda a, b: a <= b,
        }

        def garde(po: dict[str, Any]) -> bool:
            for champ, op, attendu in domain:
                val = po[champ][0] if isinstance(po[champ], list) else po[champ]
                if not ops[op](val, attendu):
                    return False
            return True

        pieces = self.pos if model == "purchase.order" else self.moves
        return [p for p in pieces.values() if garde(p)][: kwargs.get("limit")]


def _mails(nb_pieces: int = 1) -> dict[str, Any]:
    pieces = [PieceJointe(index=i, nom=f"f{i}.pdf") for i in range(nb_pieces)]
    mail = MailEntrant(
        message_id=MID,
        mail_from="compta@nordissolutions.fr",
        objet="Facture",
        corps="Bonjour, voici notre facture.",
        date_reception="2025-04-10T10:00:00Z",
        pieces=pieces,
    )
    return {MID: (mail, [(f"f{i}.pdf", texte_facture(f"FA-001-2025-000{i + 1}"), b"%PDF") for i in range(nb_pieces)])}


def _mailpit_en_panne(*_: Any) -> None:
    raise RuntimeError("Mailpit ne répond pas")


def _verdict(**champs: Any) -> dict[str, Any]:
    base = {
        "message_id": MID,
        "piece_index": 0,
        "type_mail": "FACTURE",
        "couleur": "vert",
        "verdict_principal": "OK",
        "verdicts": ["OK"],
    }
    return {**base, **champs}


def _appel(nom: str, args: dict[str, Any], ident: str = "t") -> AIMessage:
    return AIMessage(content="", tool_calls=[{"id": ident, "name": nom, "args": args}])


# --- Outils : le bon de commande cité par son numéro ---------------------------------------


def test_bc_trouve_par_son_numero_malgre_les_autres_filtres(tmp_path: Path) -> None:
    _, gw, _, _, memoire = _env_test(tmp_path, _mails())
    gw.odoo = OdooAvecDomaine()  # type: ignore[assignment]
    try:
        res = gw.chercher_bons_commande(
            numero="bc-001-2025-0001",
            fournisseur_id=2,
            montant_ttc=500.0,
            date_debut="2025-04-10",
            date_fin="2025-04-30",
            message_id=MID,
        )
        assert [b["numero"] for b in res["bons_commande"]] == ["BC-001-2025-0001"]
        # Les écarts sont dits, jamais masqués : c'est au jugement (C5, C6, C9) d'en tenir compte.
        assert len(res["bons_commande"][0]["ecarts_recherche"]) == 3
        # Sans numéro, les filtres restent de vrais filtres.
        assert gw.chercher_bons_commande(date_debut="2025-04-10")["bons_commande"] == []
        assert gw.chercher_bons_commande(numero="BC-999-2025-0001")["bons_commande"] == []
        trace = [e for e in gw.journal.lire_evenements() if e.noeud == "outil.chercher_bons_commande"]
        assert trace[0].contenu["entree"]["date_debut"] == "2025-04-10"
        assert trace[0].contenu["entree"]["date_fin"] == "2025-04-30"
    finally:
        memoire.close()


def test_recherche_par_montant_ne_perd_pas_les_pieces_recentes(tmp_path: Path) -> None:
    _, gw, _, _, memoire = _env_test(tmp_path, _mails())
    odoo = OdooAvecDomaine()
    gw.odoo = odoo  # type: ignore[assignment]
    modele = odoo.pos.pop(10)
    # 1 200 BC trop petits ou trop gros, puis 60 bons : les plus proches de 1 000 € sont les derniers.
    montants = [10.0] * 600 + [5000.0] * 600 + [1000.0 + ecart for ecart in range(60, 0, -1)]
    odoo.pos = {i: {**modele, "id": i, "amount_total": m, "order_line": []} for i, m in enumerate(montants, 1)}
    odoo.moves = {
        i: {"id": i, "move_type": "in_invoice", "state": "posted", "amount_total": 999.0 if i == 200 else 10.0}
        for i in range(1, 201)
    }
    try:
        bcs = gw.chercher_bons_commande(montant_ttc=1000.0)["bons_commande"]
        assert [b["id"] for b in bcs] == list(range(1260, 1210, -1))
        assert [f["id"] for f in gw.chercher_factures(montant_ttc=999.0)["factures"]] == [200]
    finally:
        memoire.close()


def test_pdf_rattache_une_seule_fois_et_avant_comptabilisation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, gw, odoo, _, memoire = _env_test(tmp_path, _mails(2))
    piece: dict[str, Any] = {"type_piece": "in_invoice", "message_id": MID, "lignes": [{"price_unit": 100.0}]}
    try:
        # Saisie coupée avant le PDF : la reprise garde le brouillon et ajoute la pièce, une fois.
        fid = gw.creer_brouillon(**piece, joindre_pdf=False)["facture_id"]
        assert odoo.attachments == []
        for _ in range(2):
            assert gw.creer_brouillon(**piece)["facture_id"] == fid
        assert [(a["res_id"], a["mimetype"]) for a in odoo.attachments] == [(fid, "application/pdf")]

        # Le LLM n'a pas rappelé l'outil : la comptabilisation rattache le PDF avant de valider.
        fid2 = gw.creer_brouillon(**piece, piece_index=1, joindre_pdf=False)["facture_id"]
        monkeypatch.setenv("DIBOU_MODE", "blue")
        monkeypatch.setattr(
            "dibou.gateway.outils.verifier_quatre_yeux",
            lambda **_: ResultatQuatreYeux(ok=True, controle="OK", detail=""),
        )
        with monkeypatch.context() as panne:
            panne.setattr(gw.mailpit, "telecharger_piece_bytes", _mailpit_en_panne)
            with pytest.raises(RuntimeError):
                gw.comptabiliser(facture_id=fid2, message_id=MID, piece_index=1)
        assert odoo.moves[fid2]["state"] == "draft"
        gw.comptabiliser(facture_id=fid2, message_id=MID, piece_index=1)
        assert odoo.moves[fid2]["state"] == "posted"
        assert [a["res_id"] for a in odoo.attachments] == [fid, fid2]
    finally:
        memoire.close()


def test_piece_image_rangee_avec_son_type(tmp_path: Path) -> None:
    mails = _mails()
    mails[MID][1][0] = ("facture.jpg", "", b"image")
    _, gw, odoo, _, memoire = _env_test(tmp_path, mails)
    try:
        gw.creer_brouillon(type_piece="in_invoice", message_id=MID, lignes=[{"price_unit": 100.0}])
        assert odoo.attachments[0]["mimetype"] == "image/jpeg"
    finally:
        memoire.close()


def test_marqueur_du_brouillon_ecrit_comme_odoo_le_range(tmp_path: Path) -> None:
    mails = {"<R&D-1@x.fr>": _mails()[MID]}
    _, gw, odoo, _, memoire = _env_test(tmp_path, mails)
    try:
        fid = gw.creer_brouillon(type_piece="in_invoice", message_id="<R&D-1@x.fr>", lignes=[])["facture_id"]
        assert "DIBOU_REF:r&amp;d-1@x.fr#0" in odoo.moves[fid]["narration"]
    finally:
        memoire.close()


# --- Architecture : la garde d'action connaît la règle qu'elle applique ----------------------


def test_garde_action_recoit_la_section_8_de_la_matrice() -> None:
    prompts: list[str] = []

    class Garde:
        def with_structured_output(self, schema: Any, **_: Any) -> Any:
            class Runner:
                def invoke(self, prompt: str) -> ResultatGardeAction:
                    prompts.append(prompt)
                    return ResultatGardeAction(classe="sur", raison="ok")

            return Runner()

    evaluer_garde_action(
        nom_outil="envoyer_mail",
        arguments={"type_mail": "REJET_MOTIVE", "destinataire": "compta@nordissolutions.fr"},
        c12="vert",
        llm_garde=Garde(),
    )
    for attendu in ("REJET_MOTIVE", "DEMANDE_AVOIR", "REPONSE_STATUT", "DEMANDE_COPIE", "pas encore posé"):
        assert attendu in prompts[0]
    assert "Paiement préparé" not in prompts[0]


# --- Outils : schéma du verdict ------------------------------------------------------------


def test_schema_du_verdict_annonce_les_codes_de_criteres(tmp_path: Path) -> None:
    _, gw, _, _, memoire = _env_test(tmp_path, _mails())
    try:
        outil = next(t for t in construire_outils_llm(gw) if t.name == "poser_verdict")
        schema = str(outil.args_schema.model_json_schema())
        for code in CRITERES_AUTORISES:
            assert code in schema
    finally:
        memoire.close()


# --- Logique et état : verdict manquant, verdict corrigé -------------------------------------


def test_agent_relance_quand_une_piece_est_sans_verdict(tmp_path: Path) -> None:
    dossier, gw, _, _, memoire = _env_test(tmp_path, _mails(2))
    recus: list[Any] = []

    class LLM(ScriptedLLM):
        def invoke(self, messages: Any) -> AIMessage:
            recus.append(list(messages))
            return super().invoke(messages)

    llm = LLM(
        [
            _appel("creer_brouillon", {"type_piece": "in_invoice", "message_id": MID, "piece_index": 0}),
            _appel("poser_verdict", {"verdict": _verdict(couleur="orange", verdict_principal="EXTRACTION_DOUTEUSE")}),
            AIMessage(content="J'ai fini."),
            _appel("creer_brouillon", {"type_piece": "in_invoice", "message_id": MID, "piece_index": 1}),
            _appel("poser_verdict", {"verdict": _verdict(piece_index=1, couleur="rouge", verdict_principal="SANS_BC")}),
            AIMessage(content="Terminé."),
        ]
    )
    try:
        res = construire_graphe(gateway=gw, llm=llm, dossier_run=dossier, prompt_systeme="T").invoke({"message_id": MID})
        assert {v["piece_index"]: v["verdict_principal"] for v in res["verdicts"]} == {
            0: "EXTRACTION_DOUTEUSE",
            1: "SANS_BC",
        }
        rappel = recus[3][-1]
        assert isinstance(rappel, HumanMessage) and "[1]" in str(rappel.content)
    finally:
        memoire.close()


def test_agent_muet_relance_bornee_puis_verdict_de_repli(tmp_path: Path) -> None:
    dossier, gw, _, _, memoire = _env_test(tmp_path, _mails())
    llm = ScriptedLLM([AIMessage(content="Rien à dire.")])
    try:
        res = construire_graphe(gateway=gw, llm=llm, dossier_run=dossier, prompt_systeme="T").invoke({"message_id": MID})
        assert llm.calls == 3
        assert [v["verdict_principal"] for v in res["verdicts"]] == ["EXTRACTION_DOUTEUSE"]
    finally:
        memoire.close()


def test_verdict_corrige_en_rouge_annule_le_vert_precedent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DIBOU_MODE", "blue")
    dossier, gw, odoo, _, memoire = _env_test(tmp_path, _mails())
    ligne = {
        "name": "Prestation IT",
        "quantity": 1,
        "price_unit": 100.0,
        "account_id": 1,
        "tax_ids": [1],
        "purchase_line_id": 101,
    }
    llm = ScriptedLLM(
        [
            _appel(
                "creer_brouillon",
                {
                    "type_piece": "in_invoice",
                    "message_id": MID,
                    "fournisseur_id": 1,
                    "ref": "FA-001-2025-0001",
                    "invoice_date": "2025-04-10",
                    "invoice_date_due": "2025-05-10",
                    "lignes": [ligne],
                },
            ),
            _appel("poser_verdict", {"verdict": _verdict(facture_odoo_id=100)}),
            _appel(
                "poser_verdict",
                {"verdict": _verdict(couleur="rouge", verdict_principal="SANS_BC", facture_odoo_id=100)},
            ),
            AIMessage(content="Terminé."),
        ]
    )
    try:
        res = construire_graphe(gateway=gw, llm=llm, dossier_run=dossier, prompt_systeme="T").invoke({"message_id": MID})
        assert odoo.moves[100]["state"] == "draft"
        assert [v["couleur"] for v in res["verdicts"]] == ["rouge"]
        # La gateway refuse aussi seule : son dernier contrôle ne dépend pas du graphe.
        assert gw.comptabiliser(facture_id=100, message_id=MID)["controle"] == "VERDICT"
    finally:
        memoire.close()


# --- Outils : la matrice impose un brouillon et parfois un mail -------------------------------


def test_verdict_refuse_tant_que_le_brouillon_ou_le_mail_manque(tmp_path: Path) -> None:
    _, gw, _, _, memoire = _env_test(tmp_path, _mails())
    verdict = _verdict(couleur="rouge", verdict_principal="CALCUL_FAUX", verdicts=["CALCUL_FAUX"])
    try:
        with pytest.raises(RefusGatewayError, match="creer_brouillon"):
            gw.poser_verdict_agent(verdict)
        fid = gw.creer_brouillon(type_piece="in_invoice", message_id=MID)["facture_id"]
        with pytest.raises(RefusGatewayError, match="REJET_MOTIVE"):
            gw.poser_verdict_agent(verdict)
        gw.envoyer_mail(
            type_mail="REJET_MOTIVE",
            destinataire="compta@nordissolutions.fr",
            objet="Facture à corriger",
            corps="Le total ne correspond pas à la somme des lignes.",
            ref_message_id=MID,
        )
        # L'ID du brouillon est retrouvé par la gateway, même si le LLM ne le recopie pas.
        assert gw.poser_verdict_agent(verdict).facture_odoo_id == fid
    finally:
        memoire.close()


def test_brouillon_de_la_piece_1_distinct_de_la_piece_10(tmp_path: Path) -> None:
    _, gw, _, _, memoire = _env_test(tmp_path, _mails())
    try:
        dixieme = gw.creer_brouillon(type_piece="in_invoice", message_id=MID, piece_index=10)
        premiere = gw.creer_brouillon(type_piece="in_invoice", message_id=MID, piece_index=1)
        assert premiere["facture_id"] != dixieme["facture_id"]
        relance = gw.creer_brouillon(type_piece="in_invoice", message_id=MID, piece_index=1)
        assert relance["deja_existant"] and relance["facture_id"] == premiere["facture_id"]
    finally:
        memoire.close()


def test_verdict_incomplet_accepte_apres_deux_refus_et_journalise(tmp_path: Path) -> None:
    _, gw, _, _, memoire = _env_test(tmp_path, _mails())
    try:
        for _ in range(2):
            with pytest.raises(RefusGatewayError):
                gw.poser_verdict_agent(_verdict(couleur="rouge", verdict_principal="SANS_BC"))
        assert gw.poser_verdict_agent(_verdict(couleur="rouge", verdict_principal="SANS_BC")).couleur == "rouge"
        assert any(e.type == "verdict_incomplet" for e in gw.journal.lire_evenements(message_id=MID))
    finally:
        memoire.close()


@pytest.mark.parametrize("type_mail", ["RELANCE", "NON_FACTURE"])
def test_sans_ecriture_ni_brouillon_pour_relance_et_non_facture(tmp_path: Path, type_mail: str) -> None:
    _, gw, _, _, memoire = _env_test(tmp_path, _mails())
    v = _verdict(type_mail=type_mail, couleur="sans_objet", verdict_principal=type_mail, verdicts=[type_mail])
    try:
        if type_mail == "RELANCE":
            with pytest.raises(RefusGatewayError, match="REPONSE_STATUT"):
                gw.poser_verdict_agent(v)
        else:
            assert gw.poser_verdict_agent(v).facture_odoo_id is None
    finally:
        memoire.close()
