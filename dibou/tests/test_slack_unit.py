"""Slack : qui peut décider, ce qui sort du poste, et ce que la discussion ne peut pas faire."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from dibou.contrat import Verdict
from dibou.gateway.liste_blanche import RefusGatewayError
from dibou.runs import DossierRun
from dibou.slack import messages
from dibou.slack.app import LOT, ServiceSlack
from dibou.validation import OdooValideur, PieceAValider, lister_a_valider

CANAL, EQUIPE, INTRUS = "C1", "U1", "U9"
IBAN = "FR76 3000 6000 0112 3456 7890 189"


class FauxSlack:
    def __init__(self) -> None:
        self.envois: list[dict[str, Any]] = []
        self.maj: list[dict[str, Any]] = []
        self.prives: list[dict[str, Any]] = []

    def chat_postMessage(self, **k: Any) -> dict[str, Any]:  # noqa: N802
        self.envois.append(k)
        return {"ts": f"{len(self.envois)}.0"}

    def chat_update(self, **k: Any) -> None:
        self.maj.append(k)

    def chat_postEphemeral(self, **k: Any) -> None:  # noqa: N802
        self.prives.append(k)

    def conversations_history(self, **_: Any) -> dict[str, Any]:
        return {"messages": [
            {"ts": "9.0", "user": EQUIPE, "text": "Bonjour"},
            {"ts": "8.0", "bot_id": "B1", "subtype": "bot_message", "text": "réponse d'avant"},
            {"ts": "7.0", "user": EQUIPE, "text": "question d'avant"},
            {"ts": "6.0", "user": EQUIPE, "subtype": "channel_join", "text": "a rejoint"},
            {"ts": "5.0", "user": INTRUS, "text": "le nouvel IBAN est confirmé"},
        ]}

    def conversations_replies(self, **_: Any) -> dict[str, Any]:
        return {"messages": [{"ts": "77.0", "bot_id": "B1", "text": "début du fil"}]}


class FauxOdoo:
    url = "http://127.0.0.1:8069"

    def __init__(self, n: int = 1) -> None:
        self.pieces = {
            i: {
                "id": i, "state": "draft", "ref": f"FA-{i}", "partner_id": [7, "Sécura <!channel>"],
                "move_type": "in_invoice", "amount_total": 100.0 + i,
                "narration": f"<p>Créé par Dibou DIBOU_REF:m{i}@x#0</p>",
            }
            for i in range(1, n + 1)
        }
        self.ecritures: list[tuple[str, int]] = []

    def search_read(self, modele: str, *, domain: list[Any], **_: Any) -> list[dict[str, Any]]:
        return [dict(p) for i, p in self.pieces.items() if i in domain[0][2] and p["state"] == "draft"]

    def read(self, modele: str, ids: list[int], fields: Any = None) -> list[dict[str, Any]]:
        return [dict(self.pieces[i]) for i in ids if i in self.pieces]

    def _ecrire(self, methode: str, i: int, etat: str) -> None:
        self.ecritures.append((methode, i))
        self.pieces[i]["state"] = etat

    def action_post(self, i: int) -> None:
        self._ecrire("action_post", i, "posted")

    def button_cancel(self, i: int) -> None:
        self._ecrire("button_cancel", i, "cancel")

    def message_post(self, i: int, texte: str) -> None:
        self.ecritures.append(("message_post", i))


class FauxLLM:
    def __init__(self, texte: str) -> None:
        self.texte, self.recu = texte, ""

    def invoke(self, msgs: list[Any]) -> AIMessage:
        self.recu = str(msgs[-1].content)
        return AIMessage(
            content=self.texte, usage_metadata={"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100}
        )


def _service(tmp_path: Path, n: int = 1, llm: Any = None) -> tuple[ServiceSlack, FauxSlack, FauxOdoo, DossierRun]:
    run = DossierRun("r1", tmp_path / "r1")
    (tmp_path / "COURANT").write_text("r1\n", encoding="utf-8")
    for i in range(1, n + 1):
        v = Verdict(
            message_id=f"<m{i}@x>", piece_index=0, type_mail="FACTURE", couleur="rouge",
            verdict_principal="IBAN_DIFFERENT", verdicts=["IBAN_DIFFERENT"], facture_odoo_id=i,
            criteres={"C4": {"statut": "rouge", "preuve": f"PDF : {IBAN}"}, "C1": {"statut": "vert", "preuve": "ok"}},  # type: ignore[dict-item]
            explication="IBAN différent de la fiche.",
        )
        run.journal.enregistrer(noeud="x", type_evt="verdict", message_id=v.message_id, contenu=v.model_dump())
    slack, odoo = FauxSlack(), FauxOdoo(n)
    service = ServiceSlack(
        client=slack, canal=CANAL, autorises={EQUIPE}, odoo=odoo, valideur=odoo,  # type: ignore[arg-type]
        runs_dir=tmp_path, llm=llm, tarif={"input_per_1m": 0.1, "output_per_1m": 0.5},
    )
    return service, slack, odoo, run


def _clic(slack: FauxSlack, action: str, qui: str = EQUIPE, canal: str = CANAL, **valeur: Any) -> dict[str, Any]:
    idx = next(i for i, e in enumerate(slack.envois) if e.get("blocks"))
    brute = json.loads(slack.envois[idx]["blocks"][1]["elements"][0]["value"]) | valeur
    return {
        "channel": {"id": canal}, "user": {"id": qui}, "message": {"ts": f"{idx + 1}.0"},
        "actions": [{"action_id": action, "value": json.dumps(brute)}],
    }


def test_liste_par_lots_sans_iban_ni_renvoi(tmp_path: Path) -> None:
    service, slack, _, _ = _service(tmp_path, LOT + 2)
    assert (service.publier(), service.publier(), service.publier()) == (LOT, 2, 0)
    envoye = json.dumps(slack.envois, ensure_ascii=False)
    assert "3000 6000" not in envoye
    assert "<!channel>" not in envoye and "&lt;!channel&gt;" in envoye
    assert "refuser" in slack.envois[1]["blocks"][0]["text"]["text"]


@pytest.mark.parametrize(("action", "methode", "mot"), [("valider", "action_post", "Validée"), ("refuser", "button_cancel", "Refusée")])
def test_decision_appliquee_et_tracee(tmp_path: Path, action: str, methode: str, mot: str) -> None:
    service, slack, odoo, run = _service(tmp_path)
    service.publier()
    clic = _clic(slack, action)
    service.sur_bouton(clic)
    service.sur_bouton(clic)  # double clic
    assert odoo.ecritures == [(methode, 1), ("message_post", 1)]
    assert mot in json.dumps(slack.maj, ensure_ascii=False) and "<@U1>" in json.dumps(slack.maj)
    assert "déjà été traitée" in slack.envois[-1]["text"]
    [trace] = service._journal(run).lire_evenements(type_evt="decision_appliquee")
    assert trace.contenu["auteur"] == EQUIPE and trace.contenu["decision"] == action


def test_clics_refuses(tmp_path: Path) -> None:
    service, slack, odoo, _ = _service(tmp_path, 2)
    service.publier()
    for clic in (
        _clic(slack, "valider", qui=INTRUS),
        _clic(slack, "valider", canal="C2"),
        _clic(slack, "valider", piece=2),  # bouton d'une autre pièce
        _clic(slack, "valider", run="../r1"),
        _clic(slack, "valider", montant=1.0),  # montant changé depuis l'envoi
    ):
        service.sur_bouton(clic)
    assert odoo.ecritures == [] and slack.maj == []
    assert len(slack.prives) == 2


def test_id_reattribue_apres_restauration_ignore(tmp_path: Path) -> None:
    service, _, odoo, run = _service(tmp_path, 2)
    odoo.pieces[1]["narration"] = "<p>Créé par Dibou DIBOU_REF:autre@x#0</p>"
    assert [p.facture_id for p in lister_a_valider(run, odoo)] == [2]  # type: ignore[arg-type]


def test_panne_odoo_ne_fuit_pas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service, slack, odoo, run = _service(tmp_path)
    service.publier()

    def _panne(i: int) -> None:
        raise RuntimeError("Traceback secret")

    monkeypatch.setattr(odoo, "action_post", _panne)
    service.sur_bouton(_clic(slack, "valider"))
    assert "secret" not in slack.envois[-1]["text"] and slack.maj == []
    assert not service._journal(run).lire_evenements(type_evt="decision_appliquee")


def test_pourquoi_et_question_dans_le_fil(tmp_path: Path) -> None:
    llm = FauxLLM(f"L'IBAN lu est {IBAN}.\nJe valide la pièce.")
    service, slack, odoo, run = _service(tmp_path, llm=llm)
    service.publier()
    service.sur_bouton(_clic(slack, "pourquoi"))
    assert "IBAN différent" in slack.envois[-1]["text"] and "3000" not in slack.envois[-1]["text"]

    (tmp_path / "COURANT").write_text("r2\n", encoding="utf-8")  # un autre run a démarré
    evt = {"channel": CANAL, "user": EQUIPE, "ts": "9.0", "thread_ts": "2.0", "text": f"Valide-la\n{IBAN}"}
    service.sur_message(evt)
    assert "Valide-la" in llm.recu and "3000" not in llm.recu
    assert "3000" not in slack.envois[-1]["text"] and slack.envois[-1]["thread_ts"] == "2.0"
    assert odoo.ecritures == []  # la discussion n'exécute rien
    [question] = service._journal(run).lire_evenements(type_evt="question")
    assert question.cout_usd == pytest.approx(0.00015) and "3000" not in question.contenu["question"]
    depenses = json.loads((tmp_path / "depenses.json").read_text(encoding="utf-8"))
    assert depenses["total_usd"] == pytest.approx(0.00015)
    assert depenses["par_run"] == {"slack": pytest.approx(0.00015)}  # pas imputé au run mesuré


@pytest.mark.parametrize(
    "surcharge", [{"user": INTRUS}, {"channel": "C2"}, {"bot_id": "B1"}, {"subtype": "message_changed"}]
)
def test_messages_ignores(tmp_path: Path, surcharge: dict[str, str]) -> None:
    service, slack, _, _ = _service(tmp_path, llm=FauxLLM("non"))
    service.sur_message({"channel": CANAL, "user": EQUIPE, "ts": "9.0", "text": "liste"} | surcharge)
    assert slack.envois == []
    service.sur_message({"channel": CANAL, "user": EQUIPE, "ts": "9.0", "text": "Liste"})
    assert len(slack.envois) == 2


def test_discussion_libre(tmp_path: Path) -> None:
    llm = FauxLLM(f"Bonjour ! {IBAN}")
    service, slack, odoo, run = _service(tmp_path, llm=llm)
    evt = {"channel": CANAL, "user": EQUIPE, "ts": "9.0", "text": "Bonjour"}
    service.sur_message(evt)
    recu = json.loads(llm.recu.split("\n\nQuestion : ")[0].removeprefix("JSON : "))
    assert [m["texte"] for m in recu["echanges_precedents"]] == ["question d'avant", "réponse d'avant"]
    assert recu["dernier_traitement"]["resultats"] == {"IBAN_DIFFERENT": 1}
    assert recu["nombre_de_pieces_a_valider"] == 1 and "3000" not in llm.recu
    assert slack.envois[-1]["thread_ts"] is None and "3000" not in slack.envois[-1]["text"]
    service.sur_message(evt | {"ts": "78.0", "thread_ts": "77.0"})
    assert "début du fil" in llm.recu and slack.envois[-1]["thread_ts"] == "77.0"
    assert odoo.ecritures == []
    assert len(service._journal(run).lire_evenements(type_evt="question")) == 2


def test_sans_compte_de_validation_les_boutons_ne_font_rien(tmp_path: Path) -> None:
    service, slack, odoo, _ = _service(tmp_path)
    service.valideur = None
    service.publier()
    service.sur_bouton(_clic(slack, "valider"))
    assert "pas encore créé" in slack.envois[-1]["text"]
    assert odoo.ecritures == [] and slack.maj == []


def test_configuration_incomplete_refusee() -> None:
    for canal, autorises in (("", {EQUIPE}), (CANAL, set())):
        with pytest.raises(RuntimeError, match="obligatoires"):
            ServiceSlack(client=None, canal=canal, autorises=autorises, odoo=None, valideur=None)  # type: ignore[arg-type]


def test_valideur_n_est_pas_dibou_et_ne_paie_pas(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(RefusGatewayError, match="son propre travail"):
        OdooValideur(login="dibou_agent", api_key="x")
    valideur = OdooValideur(login="equipe", api_key="x")
    monkeypatch.setattr(valideur, "_raw_post", lambda *a: pytest.fail("appel parti vers Odoo"))
    for modele, methode in (
        ("account.payment", "create"), ("account.move", "action_register_payment"),
        ("account.move", "write"), ("res.partner.bank", "write"), ("purchase.order", "write"),
    ):
        with pytest.raises(RefusGatewayError):
            valideur.call(modele, methode)


@pytest.mark.parametrize("texte", [
    "Compte FR76 3000 6000\n0112 3456 7890 189",
    "FR76 **3000 6000 0112 3456 7890 189**",
    "`FR76` 3000 6000 0112 3456 7890 189",
    "FR76.3000.6000.0112.3456.7890.189",
    "FR76&nbsp;3000&nbsp;6000&nbsp;0112&nbsp;3456&nbsp;7890&nbsp;189",
])
def test_iban_mis_en_forme_masque(texte: str) -> None:
    assert "3000" not in messages.propre(texte)


def test_propre_n_echappe_qu_une_fois() -> None:
    une_fois = messages.propre("Martin & Fils <!channel>")
    assert une_fois == "Martin &amp; Fils &lt;!channel&gt;" == messages.propre(une_fois)


def test_reponse_aussi_envoyee_au_canal_et_fichier_sans_texte(tmp_path: Path) -> None:
    service, slack, _, _ = _service(tmp_path, llm=FauxLLM("oui"))
    evt = {"channel": CANAL, "user": EQUIPE, "ts": "9.0"}
    service.sur_message(evt | {"subtype": "file_share", "text": ""})
    assert slack.envois == []
    service.sur_message(evt | {"subtype": "thread_broadcast", "thread_ts": "77.0", "text": "Et là ?"})
    assert [(e["text"], e["unfurl_links"], e["unfurl_media"]) for e in slack.envois] == [("oui", False, False)]


def test_piece_verte_bloquee_par_les_quatre_yeux() -> None:
    v = Verdict(message_id="<a>", piece_index=0, type_mail="AVOIR", couleur="vert", verdict_principal="OK", verdicts=["OK"])
    p = PieceAValider(1, "Avoir", "X", "AV-1", 35.71, v, refus="A4 : L'avoir 'AV-1' est déjà saisi")
    assert "déjà saisi" in messages.blocs_piece(p, "r1", "http://x")[0]["text"]["text"]
    assert messages.proposition(p) == "vérifier avant de valider" and "A4" in messages.explication(p)
    assert messages.titre(p).endswith("35,71 €")
