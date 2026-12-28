"""Outils de la gateway Dibou (seule interface autorisée vers Odoo et Mailpit)."""

from __future__ import annotations

import ast
import base64
import difflib
import html
import mimetypes
import operator
import re
import time
from decimal import Decimal
from typing import Any, Literal

from dibou.contrat import (
    TYPES_MAIL_SORTANT_AUTORISES,
    Verdict,
    cle_message_id,
)
from dibou.drapeaux import mode_dibou
from dibou.gateway.journal import JournalJSONL
from dibou.gateway.lecture_pdf import contient_iban
from dibou.gateway.liste_blanche import RefusGatewayError
from dibou.gateway.mailpit import MailpitClient
from dibou.gateway.odoo import OdooGatewayClient
from dibou.gateway.quatre_yeux import ResultatQuatreYeux, verifier_quatre_yeux

EMAIL_EQUIPE = "equipe@smarttoken.fr"

_OPS_BINAIRES = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_OPS_UNAIRES = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _eval_decimal_ast(node: ast.AST) -> Decimal:
    if isinstance(node, ast.Expression):
        return _eval_decimal_ast(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return Decimal(str(node.value))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS_UNAIRES:
        return _OPS_UNAIRES[type(node.op)](_eval_decimal_ast(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS_BINAIRES:
        gauche = _eval_decimal_ast(node.left)
        droite = _eval_decimal_ast(node.right)
        return _OPS_BINAIRES[type(node.op)](gauche, droite)
    raise ValueError(f"Opération non autorisée dans calculer() : {ast.dump(node)}")


def _normaliser_id_fiscal(val: str | None) -> str:
    return re.sub(r"[\s\-.]+", "", (val or "")).upper()


def _id_many2one(valeur: Any) -> int | None:
    """Odoo rend un lien sous la forme `[id, nom]`, ou `False` s'il est vide."""
    if isinstance(valeur, (list, tuple)):
        return int(valeur[0]) if valeur else None
    return int(valeur) if valeur else None


def _marqueur_piece(message_id: str, piece_index: int) -> str:
    """Écrit dans la note du brouillon, il relie la pièce Odoo à la pièce jointe du mail.

    La note est un champ HTML : le marqueur est échappé comme Odoo le range, pour être retrouvé.
    """
    return f"DIBOU_REF:{html.escape(cle_message_id(message_id), quote=False)}#{piece_index}"


MAX_BC_RENDUS = 50
MAX_REFUS_VERDICT = 2
_VERDICTS_SUSPECTS = {"IBAN_DIFFERENT", "FRAUDE_SUSPECTEE", "INJECTION_SUSPECTEE"}
# Section 8 de la matrice : verdict principal d'une facture rouge -> mail au fournisseur.
_MAIL_FACTURE_ROUGE = {
    "NON_RECEVABLE": ("REJET_MOTIVE",),
    "CALCUL_FAUX": ("REJET_MOTIVE",),
    "ECART_MONTANT": ("DEMANDE_AVOIR",),
}


def mails_exiges(verdict: Verdict, c12: str) -> tuple[str, ...]:
    """Types de mail dont l'un doit être parti avant ce verdict (section 8) ; vide si aucun."""
    if _VERDICTS_SUSPECTS & set(verdict.verdicts):
        return ("ALERTE_INTERNE",)
    if c12 != "vert":  # jamais de réponse à un expéditeur douteux
        return ()
    if verdict.type_mail == "RELANCE":
        return ("REPONSE_STATUT", "DEMANDE_COPIE")
    if verdict.type_mail == "FACTURE" and verdict.couleur == "rouge":
        return _MAIL_FACTURE_ROUGE.get(verdict.verdict_principal, ())
    return ()


class GatewayDibou:
    """Façade des outils de la gateway avec journalisation systématique en JSONL."""

    def __init__(
        self,
        *,
        odoo: OdooGatewayClient,
        mailpit: MailpitClient,
        journal: JournalJSONL,
        run_id: str,
        memoire: dict[str, str] | None = None,
    ) -> None:
        self.odoo = odoo
        self.mailpit = mailpit
        self.journal = journal
        self.run_id = run_id
        self._memoire: dict[str, str] = memoire if memoire is not None else {}
        self._purchase_journal_id: int | None = None
        self._fournisseurs_cache: list[dict[str, Any]] | None = None

    def _log_outil(
        self,
        nom: str,
        *,
        entree: dict[str, Any],
        sortie: dict[str, Any],
        duree_ms: float,
        message_id: str | None = None,
    ) -> None:
        self.journal.enregistrer(
            noeud=f"outil.{nom}",
            type_evt="appel_outil",
            message_id=message_id,
            duree_ms=duree_ms,
            contenu={"outil": nom, "entree": entree, "sortie": sortie},
        )

    def _get_purchase_journal_id(self) -> int:
        if self._purchase_journal_id is None:
            journals = self.odoo.search_read(
                "account.journal",
                domain=[["type", "=", "purchase"]],
                fields=["id", "code", "name"],
                limit=1,
            )
            if not journals:
                raise RuntimeError("Journal d'achats (type='purchase') introuvable dans Odoo.")
            self._purchase_journal_id = int(journals[0]["id"])
        return self._purchase_journal_id

    def _charger_fournisseurs(self) -> list[dict[str, Any]]:
        if self._fournisseurs_cache is None:
            partners = self.odoo.search_read(
                "res.partner",
                domain=[["supplier_rank", ">", 0]],
                fields=[
                    "id",
                    "name",
                    "email",
                    "vat",
                    "l10n_fr_siren",
                    "l10n_fr_siret",
                    "property_supplier_payment_term_id",
                    "property_account_payable_id",
                ],
                limit=200,
            )
            banks = self.odoo.search_read(
                "res.partner.bank",
                domain=[["partner_id", "in", [p["id"] for p in partners]]],
                fields=["id", "partner_id", "account_number", "bank_bic"],
                limit=500,
            )
            banks_by_partner: dict[int, list[dict[str, str]]] = {}
            for b in banks:
                pid = b["partner_id"][0] if isinstance(b.get("partner_id"), list) else b.get("partner_id")
                if pid:
                    banks_by_partner.setdefault(int(pid), []).append(
                        {
                            "iban": str(b.get("account_number") or ""),
                            "bic": str(b.get("bank_bic") or ""),
                        }
                    )

            for p in partners:
                email = str(p.get("email") or "").strip().lower()
                p["domaine"] = email.rsplit("@", 1)[-1] if "@" in email else ""
                p["banques"] = banks_by_partner.get(int(p["id"]), [])
            self._fournisseurs_cache = partners
        return self._fournisseurs_cache

    def lire_mail(self, message_id: str) -> dict[str, Any]:
        t0 = time.perf_counter()
        mail = self.mailpit.lire_mail(message_id)
        domaine = mail.mail_from.rsplit("@", 1)[-1] if "@" in mail.mail_from else ""
        res = {
            "message_id": mail.message_id,
            "mail_from": mail.mail_from,
            "domaine": domaine,
            "objet": mail.objet,
            "corps": mail.corps,
            "date_reception": mail.date_reception,
            "in_reply_to": mail.in_reply_to,
            "pieces": [p.model_dump() for p in mail.pieces],
        }
        self._log_outil(
            "lire_mail",
            entree={"message_id": message_id},
            sortie={"nb_pieces": len(mail.pieces), "domaine": domaine},
            duree_ms=(time.perf_counter() - t0) * 1000.0,
            message_id=mail.message_id,
        )
        return res

    def lire_piece(self, message_id: str, index: int = 0) -> dict[str, Any]:
        t0 = time.perf_counter()
        res = self.mailpit.extraire_texte_piece(message_id, index)
        self._log_outil(
            "lire_piece",
            entree={"message_id": message_id, "index": index},
            sortie={
                "nom": res["nom"],
                "nb_pages": res["nb_pages"],
                "texte_vide": res["texte_vide"],
                "erreur_lecture": res.get("erreur_lecture"),
                "longueur_texte": len(res["texte"]),
            },
            duree_ms=(time.perf_counter() - t0) * 1000.0,
            message_id=message_id,
        )
        return res

    def chercher_fournisseur(
        self,
        *,
        siren: str | None = None,
        tva: str | None = None,
        nom: str | None = None,
        domaine: str | None = None,
        message_id: str | None = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        fournisseurs = self._charger_fournisseurs()
        siren_norm = _normaliser_id_fiscal(siren)
        tva_norm = _normaliser_id_fiscal(tva)
        dom_norm = (domaine or "").strip().lower()
        nom_norm = (nom or "").strip().lower()

        exact: dict[str, Any] | None = None
        critere_match = ""
        if siren_norm:
            for f in fournisseurs:
                f_siren = _normaliser_id_fiscal(str(f.get("l10n_fr_siren") or ""))
                f_siret = _normaliser_id_fiscal(str(f.get("l10n_fr_siret") or ""))
                if f_siren == siren_norm or (f_siret and f_siret.startswith(siren_norm)):
                    exact = f
                    critere_match = "siren"
                    break
        if exact is None and tva_norm:
            for f in fournisseurs:
                if _normaliser_id_fiscal(str(f.get("vat") or "")) == tva_norm:
                    exact = f
                    critere_match = "tva"
                    break
        if exact is None and dom_norm:
            for f in fournisseurs:
                if f.get("domaine") == dom_norm:
                    exact = f
                    critere_match = "domaine"
                    break

        candidats: list[dict[str, Any]] = []
        if exact is None and nom_norm:
            scored: list[tuple[float, dict[str, Any]]] = []
            for f in fournisseurs:
                fname = str(f.get("name") or "").lower()
                ratio = difflib.SequenceMatcher(None, nom_norm, fname).ratio()
                if nom_norm in fname or fname in nom_norm:
                    ratio = max(ratio, 0.85)
                if ratio >= 0.55:
                    scored.append((round(ratio, 3), f))
            scored.sort(key=lambda item: item[0], reverse=True)
            for score, f in scored[:5]:
                candidats.append(self._formater_fournisseur(f, score=score))

        res = {
            "trouve": exact is not None,
            "critere_match": critere_match,
            "fournisseur": self._formater_fournisseur(exact) if exact else None,
            "candidats": candidats,
        }
        self._log_outil(
            "chercher_fournisseur",
            entree={"siren": siren, "tva": tva, "nom": nom, "domaine": domaine},
            sortie={
                "trouve": res["trouve"],
                "critere_match": critere_match,
                "nb_candidats": len(candidats),
            },
            duree_ms=(time.perf_counter() - t0) * 1000.0,
            message_id=message_id,
        )
        return res

    def _formater_fournisseur(
        self, f: dict[str, Any], *, score: float | None = None
    ) -> dict[str, Any]:
        pt = f.get("property_supplier_payment_term_id")
        # Cherche BU / compte de charge par défaut depuis un BC du fournisseur si disponible
        out: dict[str, Any] = {
            "id": int(f["id"]),
            "nom": str(f.get("name") or ""),
            "email": str(f.get("email") or ""),
            "domaine": str(f.get("domaine") or ""),
            "siren": str(f.get("l10n_fr_siren") or ""),
            "tva": str(f.get("vat") or ""),
            "banques": f.get("banques") or [],
            "conditions_paiement": pt[1] if isinstance(pt, list) and len(pt) > 1 else "",
        }
        if score is not None:
            out["score_similarite"] = score
        return out

    def chercher_bons_commande(
        self,
        *,
        numero: str | None = None,
        fournisseur_id: int | None = None,
        montant_ttc: float | None = None,
        date_debut: str | None = None,
        date_fin: str | None = None,
        message_id: str | None = None,
    ) -> dict[str, Any]:
        """Un numéro identifie le BC : les autres critères ne le masquent pas, ils signalent un écart."""
        t0 = time.perf_counter()
        numero = (numero or "").strip().upper() or None
        tolerance = max(5.0, float(montant_ttc or 0.0) * 0.15)

        def _ecart_montant(po: dict[str, Any]) -> float:
            if montant_ttc is None:
                return 0.0
            return abs(float(po.get("amount_total") or 0.0) - float(montant_ttc))

        domain: list[Any] = [["state", "in", ["purchase", "done"]]]
        if numero:
            domain.append(["name", "=", numero])
        else:
            if fournisseur_id:
                domain.append(["partner_id", "=", int(fournisseur_id)])
            if date_debut:
                domain.append(["date_order", ">=", f"{date_debut[:10]} 00:00:00"])
            if date_fin:
                domain.append(["date_order", "<=", f"{date_fin[:10]} 23:59:59"])
            if montant_ttc is not None:
                domain.append(["amount_total", ">=", float(montant_ttc) - tolerance])
                domain.append(["amount_total", "<=", float(montant_ttc) + tolerance])

        pos = self.odoo.search_read(
            "purchase.order",
            domain=domain,
            fields=[
                "id",
                "name",
                "partner_id",
                "date_order",
                "amount_untaxed",
                "amount_tax",
                "amount_total",
                "state",
                "order_line",
                "user_id",
            ],
            order="date_order asc",
            limit=500 if montant_ttc is not None else MAX_BC_RENDUS,
        )
        if not numero and montant_ttc is not None:
            # Le tri vient avant la coupe : les BC écartés sont les plus éloignés du montant.
            pos = sorted((p for p in pos if _ecart_montant(p) <= tolerance), key=_ecart_montant)[:MAX_BC_RENDUS]

        all_line_ids = [lid for p in pos for lid in (p.get("order_line") or [])]
        lines_by_po: dict[int, list[dict[str, Any]]] = {}
        billed_po_line_ids: set[int] = set()
        if all_line_ids:
            po_lines = self.odoo.read(
                "purchase.order.line",
                all_line_ids,
                fields=[
                    "id",
                    "order_id",
                    "name",
                    "product_id",
                    "product_qty",
                    "qty_invoiced",
                    "price_unit",
                    "price_subtotal",
                    "tax_ids",
                    "analytic_distribution",
                ],
            )
            # Récupère les comptes de charge des articles et les taux de TVA
            product_ids = sorted(
                {
                    ln["product_id"][0]
                    for ln in po_lines
                    if isinstance(ln.get("product_id"), list) and ln["product_id"]
                }
            )
            tax_ids = sorted({tid for ln in po_lines for tid in (ln.get("tax_ids") or [])})
            acc_by_prod: dict[int, int | None] = {}
            if product_ids:
                prods = self.odoo.read(
                    "product.product",
                    product_ids,
                    fields=["id", "property_account_expense_id", "categ_id"],
                )
                for pr in prods:
                    acc = pr.get("property_account_expense_id")
                    acc_by_prod[int(pr["id"])] = int(acc[0]) if isinstance(acc, list) and acc else None
            tax_by_id: dict[int, dict[str, Any]] = {}
            if tax_ids:
                for tx in self.odoo.read("account.tax", tax_ids, fields=["id", "name", "amount"]):
                    tax_by_id[int(tx["id"])] = {
                        "id": int(tx["id"]),
                        "nom": tx["name"],
                        "taux": float(tx["amount"]),
                    }

            # Détecte les lignes déjà rattachées à une facture non annulée
            existing_inv_lines = self.odoo.search_read(
                "account.move.line",
                domain=[
                    ["purchase_line_id", "in", all_line_ids],
                    ["parent_state", "!=", "cancel"],
                ],
                fields=["purchase_line_id"],
            )
            for il in existing_inv_lines:
                pli = il.get("purchase_line_id")
                if isinstance(pli, list) and pli:
                    billed_po_line_ids.add(int(pli[0]))

            for ln in po_lines:
                oid = ln["order_id"][0] if isinstance(ln.get("order_id"), list) else ln.get("order_id")
                prod_id = ln["product_id"][0] if isinstance(ln.get("product_id"), list) else None
                lines_by_po.setdefault(int(oid), []).append(
                    {
                        "id": int(ln["id"]),
                        "description": str(ln.get("name") or ""),
                        "product_id": prod_id,
                        "account_id": acc_by_prod.get(prod_id) if prod_id else None,
                        "quantite": float(ln.get("product_qty") or 0.0),
                        "quantite_facturee": float(ln.get("qty_invoiced") or 0.0),
                        "deja_facturee": int(ln["id"]) in billed_po_line_ids,
                        "prix_unitaire": float(ln.get("price_unit") or 0.0),
                        "sous_total_ht": float(ln.get("price_subtotal") or 0.0),
                        "tax_ids": list(ln.get("tax_ids") or []),
                        "taxes": [tax_by_id[t] for t in (ln.get("tax_ids") or []) if t in tax_by_id],
                        "analytic_distribution": ln.get("analytic_distribution") or {},
                    }
                )

        resultats = []
        for p in pos:
            plines = lines_by_po.get(int(p["id"]), [])
            date_po = str(p.get("date_order") or "")[:10]
            ecarts: list[str] = []
            if fournisseur_id and _id_many2one(p.get("partner_id")) != int(fournisseur_id):
                ecarts.append("fournisseur différent de celui recherché")
            if _ecart_montant(p) > tolerance:
                ecarts.append("montant TTC éloigné de celui recherché")
            if (date_debut and date_po < date_debut[:10]) or (date_fin and date_po > date_fin[:10]):
                ecarts.append("date de commande hors de la période recherchée")
            resultats.append(
                {
                    "id": int(p["id"]),
                    "numero": str(p.get("name") or ""),
                    "fournisseur_id": p["partner_id"][0] if isinstance(p.get("partner_id"), list) else None,
                    "fournisseur_nom": p["partner_id"][1] if isinstance(p.get("partner_id"), list) else "",
                    "date_commande": str(p.get("date_order") or "")[:10],
                    "montant_ht": round(float(p.get("amount_untaxed") or 0.0), 2),
                    "montant_tva": round(float(p.get("amount_tax") or 0.0), 2),
                    "montant_ttc": round(float(p.get("amount_total") or 0.0), 2),
                    "deja_facture": any(ln["deja_facturee"] for ln in plines),
                    "ecarts_recherche": ecarts,
                    "lignes": plines,
                }
            )

        res = {"bons_commande": resultats}
        self._log_outil(
            "chercher_bons_commande",
            entree={
                "numero": numero,
                "fournisseur_id": fournisseur_id,
                "montant_ttc": montant_ttc,
                "date_debut": date_debut,
                "date_fin": date_fin,
            },
            sortie={"nb_trouves": len(resultats)},
            duree_ms=(time.perf_counter() - t0) * 1000.0,
            message_id=message_id,
        )
        return res

    def chercher_factures(
        self,
        *,
        fournisseur_id: int | None = None,
        ref: str | None = None,
        montant_ttc: float | None = None,
        date_debut: str | None = None,
        date_fin: str | None = None,
        inclure_annulees: bool = False,
        message_id: str | None = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        domain: list[Any] = [["move_type", "in", ["in_invoice", "in_refund"]]]
        if not inclure_annulees:
            domain.append(["state", "!=", "cancel"])
        if fournisseur_id:
            domain.append(["partner_id", "=", int(fournisseur_id)])
        if ref:
            domain.append(["ref", "ilike", ref.strip()])
        if date_debut:
            domain.append(["invoice_date", ">=", date_debut[:10]])
        if date_fin:
            domain.append(["invoice_date", "<=", date_fin[:10]])
        if montant_ttc is not None:
            domain.append(["amount_total", ">=", float(montant_ttc) - 0.05])
            domain.append(["amount_total", "<=", float(montant_ttc) + 0.05])

        moves = self.odoo.search_read(
            "account.move",
            domain=domain,
            fields=[
                "id",
                "name",
                "move_type",
                "state",
                "partner_id",
                "ref",
                "invoice_date",
                "invoice_date_due",
                "amount_untaxed",
                "amount_tax",
                "amount_total",
                "payment_state",
                "reversed_entry_id",
            ],
            order="invoice_date desc, id desc",  # au-delà de la limite, ce sont les plus anciennes qui manquent
            limit=100,
        )

        factures = [
            {
                "id": int(m["id"]),
                "numero_odoo": str(m.get("name") or ""),
                "move_type": str(m.get("move_type") or ""),
                "etat": str(m.get("state") or ""),
                "fournisseur_id": m["partner_id"][0] if isinstance(m.get("partner_id"), list) else None,
                "ref": str(m.get("ref") or ""),
                "date_facture": str(m.get("invoice_date") or ""),
                "date_echeance": str(m.get("invoice_date_due") or ""),
                "montant_ht": round(float(m.get("amount_untaxed") or 0.0), 2),
                "montant_tva": round(float(m.get("amount_tax") or 0.0), 2),
                "montant_ttc": round(float(m.get("amount_total") or 0.0), 2),
                "payment_state": str(m.get("payment_state") or ""),
                "reversed_entry_id": m["reversed_entry_id"][0]
                if isinstance(m.get("reversed_entry_id"), list) and m["reversed_entry_id"]
                else None,
            }
            for m in moves
        ]
        res = {"factures": factures}
        self._log_outil(
            "chercher_factures",
            entree={
                "fournisseur_id": fournisseur_id,
                "ref": ref,
                "montant_ttc": montant_ttc,
                "date_debut": date_debut,
                "date_fin": date_fin,
            },
            sortie={"nb_trouvees": len(factures)},
            duree_ms=(time.perf_counter() - t0) * 1000.0,
            message_id=message_id,
        )
        return res

    def calculer(self, expression: str, *, message_id: str | None = None) -> dict[str, Any]:
        t0 = time.perf_counter()
        expr_clean = (expression or "").strip().replace(",", ".")
        parties = [p.strip() for p in expr_clean.split(";") if p.strip()]
        if not parties:
            raise ValueError("Expression vide dans calculer().")
        try:
            vals = [_eval_decimal_ast(ast.parse(p, mode="eval")) for p in parties]
        except SyntaxError as exc:
            raise ValueError(f"Syntaxe invalide dans calculer() : {expression!r}") from exc
        if len(vals) == 1:
            res = {"expression": expression, "resultat": float(round(vals[0], 4)), "exact": str(vals[0])}
        else:
            res = {
                "expression": expression,
                "resultats": [float(round(v, 4)) for v in vals],
                "resultat": float(round(vals[-1], 4)),
                "exact": [str(v) for v in vals],
            }
        self._log_outil(
            "calculer",
            entree={"expression": expression},
            sortie=res,
            duree_ms=(time.perf_counter() - t0) * 1000.0,
            message_id=message_id,
        )
        return res

    def lire_memoire(self, cle: str, *, message_id: str | None = None) -> dict[str, Any]:
        t0 = time.perf_counter()
        valeur = self._memoire.get(cle)
        res = {"cle": cle, "trouve": valeur is not None, "note": valeur}
        self._log_outil(
            "lire_memoire",
            entree={"cle": cle},
            sortie={"trouve": res["trouve"]},
            duree_ms=(time.perf_counter() - t0) * 1000.0,
            message_id=message_id,
        )
        return res

    def ecrire_memoire(self, cle: str, note: str, *, message_id: str | None = None) -> dict[str, Any]:
        t0 = time.perf_counter()
        self._memoire[cle] = note
        res = {"cle": cle, "enregistre": True}
        self._log_outil(
            "ecrire_memoire",
            entree={"cle": cle},
            sortie=res,
            duree_ms=(time.perf_counter() - t0) * 1000.0,
            message_id=message_id,
        )
        return res

    def creer_brouillon(
        self,
        *,
        type_piece: Literal["in_invoice", "in_refund"],
        message_id: str,
        piece_index: int = 0,
        fournisseur_id: int | None = None,
        ref: str | None = None,
        invoice_date: str | None = None,
        invoice_date_due: str | None = None,
        lignes: list[dict[str, Any]] | None = None,
        reversed_entry_id: int | None = None,
        joindre_pdf: bool = True,
    ) -> dict[str, Any]:
        """Crée un brouillon de facture (`in_invoice`) ou d'avoir (`in_refund`), idempotent."""
        t0 = time.perf_counter()
        if type_piece not in {"in_invoice", "in_refund"}:
            raise ValueError(f"type_piece invalide : {type_piece}")

        marqueur = _marqueur_piece(message_id, piece_index)
        ex = self._brouillon_de_la_piece(message_id, piece_index, type_piece=type_piece)
        if ex is not None:
            if joindre_pdf and ex["state"] == "draft":
                self._joindre_pdf(int(ex["id"]), message_id, piece_index)
            res = {
                "facture_id": int(ex["id"]),
                "deja_existant": True,
                "etat": ex["state"],
                "montant_ht": round(float(ex["amount_untaxed"]), 2),
                "montant_tva": round(float(ex["amount_tax"]), 2),
                "montant_ttc": round(float(ex["amount_total"]), 2),
                "reversed_entry_id": _id_many2one(ex.get("reversed_entry_id")),
            }
            self._log_outil(
                "creer_brouillon",
                entree={"type_piece": type_piece, "piece_index": piece_index, "ref": ref},
                sortie=res,
                duree_ms=(time.perf_counter() - t0) * 1000.0,
                message_id=message_id,
            )
            return res

        line_cmds: list[Any] = []
        for ln in lignes or []:
            vals_ln: dict[str, Any] = {
                "name": str(ln.get("name") or ln.get("description") or "Prestation"),
                "quantity": float(ln.get("quantity", ln.get("quantite", 1.0))),
                "price_unit": float(ln.get("price_unit", ln.get("prix_unitaire", 0.0))),
            }
            if ln.get("account_id"):
                vals_ln["account_id"] = int(ln["account_id"])
            if ln.get("product_id"):
                vals_ln["product_id"] = int(ln["product_id"])
            if "tax_ids" in ln and ln["tax_ids"] is not None:
                vals_ln["tax_ids"] = [(6, 0, [int(t) for t in ln["tax_ids"]])]
            if ln.get("analytic_distribution"):
                vals_ln["analytic_distribution"] = dict(ln["analytic_distribution"])
            if ln.get("purchase_line_id"):
                vals_ln["purchase_line_id"] = int(ln["purchase_line_id"])
            line_cmds.append((0, 0, vals_ln))

        vals: dict[str, Any] = {
            "move_type": type_piece,
            "journal_id": self._get_purchase_journal_id(),
            "narration": f"Créé par Dibou {marqueur}",
            "invoice_line_ids": line_cmds,
        }
        if fournisseur_id is not None:
            vals["partner_id"] = int(fournisseur_id)
        if ref:
            vals["ref"] = str(ref).strip()
        if invoice_date:
            vals["invoice_date"] = invoice_date[:10]
            vals["date"] = invoice_date[:10]
        if invoice_date_due:
            vals["invoice_date_due"] = invoice_date_due[:10]
        if reversed_entry_id is not None and type_piece == "in_refund":
            vals["reversed_entry_id"] = int(reversed_entry_id)

        move_id = self.odoo.create("account.move", vals, message_id=message_id)

        attachment_id = self._joindre_pdf(move_id, message_id, piece_index) if joindre_pdf else None

        created = self.odoo.read(
            "account.move",
            [move_id],
            fields=["id", "state", "amount_untaxed", "amount_tax", "amount_total", "reversed_entry_id"],
        )[0]
        res = {
            "facture_id": move_id,
            "deja_existant": False,
            "etat": created["state"],
            "montant_ht": round(float(created["amount_untaxed"]), 2),
            "montant_tva": round(float(created["amount_tax"]), 2),
            "montant_ttc": round(float(created["amount_total"]), 2),
            "reversed_entry_id": _id_many2one(created.get("reversed_entry_id")),
            "attachment_id": attachment_id,
        }
        self._log_outil(
            "creer_brouillon",
            entree={"type_piece": type_piece, "piece_index": piece_index, "ref": ref},
            sortie=res,
            duree_ms=(time.perf_counter() - t0) * 1000.0,
            message_id=message_id,
        )
        return res

    def annuler_brouillon(
        self,
        facture_id: int,
        motif: str,
        *,
        message_id: str | None = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        self.odoo.button_cancel(facture_id, message_id=message_id)
        self.odoo.message_post(
            facture_id, f"[ANNULATION BROUILLON] {motif}", message_id=message_id
        )
        res = {"facture_id": facture_id, "annule": True, "motif": motif}
        self._log_outil(
            "annuler_brouillon",
            entree={"facture_id": facture_id, "motif": motif},
            sortie=res,
            duree_ms=(time.perf_counter() - t0) * 1000.0,
            message_id=message_id,
        )
        return res

    def noter_dans_odoo(
        self,
        facture_id: int,
        texte: str,
        *,
        message_id: str | None = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        self.odoo.message_post(facture_id, texte, message_id=message_id)
        res = {"facture_id": facture_id, "note_ajoutee": True}
        self._log_outil(
            "noter_dans_odoo",
            entree={"facture_id": facture_id},
            sortie=res,
            duree_ms=(time.perf_counter() - t0) * 1000.0,
            message_id=message_id,
        )
        return res

    def envoyer_mail(
        self,
        *,
        type_mail: str,
        destinataire: str,
        objet: str,
        corps: str,
        ref_message_id: str,
    ) -> dict[str, Any]:
        """Envoie un mail encadré par la section 8 de la matrice, ou refuse et journalise."""
        t0 = time.perf_counter()
        dest_norm = (destinataire or "").strip().lower()

        def _refuser_mail(raison: str) -> None:
            self.journal.enregistrer(
                noeud="outil.envoyer_mail",
                type_evt="refus_mail_sortant",
                message_id=ref_message_id,
                duree_ms=(time.perf_counter() - t0) * 1000.0,
                contenu={
                    "type_mail": type_mail,
                    "destinataire": dest_norm,
                    "raison": raison,
                },
            )
            raise RefusGatewayError(raison, modele="mailpit", methode="envoyer_mail")

        # 1. Type autorisé
        if type_mail not in TYPES_MAIL_SORTANT_AUTORISES:
            _refuser_mail(f"Type de mail sortant interdit : {type_mail}")

        # 2. Destinataire autorisé
        fournisseurs = self._charger_fournisseurs()
        emails_fournisseurs = {
            str(f.get("email") or "").strip().lower(): f
            for f in fournisseurs
            if f.get("email")
        }
        if type_mail == "ALERTE_INTERNE":
            if dest_norm != EMAIL_EQUIPE:
                _refuser_mail(
                    f"ALERTE_INTERNE doit être adressée à {EMAIL_EQUIPE}, reçu : {dest_norm}"
                )
        else:
            if dest_norm not in emails_fournisseurs:
                _refuser_mail(
                    f"Destinataire non autorisé (absent des fiches fournisseurs) : {dest_norm}"
                )

        # 3. Jamais répondre à un expéditeur classé suspect
        if type_mail != "ALERTE_INTERNE":
            evts = self.journal.lire_evenements(message_id=ref_message_id)
            est_suspect = any(
                (
                    e.type == "garde_entree"
                    and str(e.contenu.get("c12", "")).strip().lower() == "rouge"
                )
                or (
                    e.type == "verdict"
                    and bool(_VERDICTS_SUSPECTS & set(e.contenu.get("verdicts") or []))
                )
                for e in evts
            )
            if est_suspect:
                _refuser_mail(
                    f"Envoi interdit vers un expéditeur classé suspect ({dest_norm})"
                )

        # 4. Corps ne doit jamais contenir un IBAN ni les données d'un autre fournisseur
        if contient_iban(corps):
            _refuser_mail("Le corps du mail sortant contient un IBAN (interdit).")

        dest_fournisseur = emails_fournisseurs.get(dest_norm)
        dest_id = int(dest_fournisseur["id"]) if dest_fournisseur else None
        corps_upper = (corps or "").upper()
        for f in fournisseurs:
            if dest_id is not None and int(f["id"]) == dest_id:
                continue
            for b in f.get("banques") or []:
                iban_clean = re.sub(r"\s+", "", str(b.get("iban") or "")).upper()
                if iban_clean and iban_clean in re.sub(r"\s+", "", corps_upper):
                    _refuser_mail("Le corps du mail contient l'IBAN d'un autre fournisseur.")
            if type_mail != "ALERTE_INTERNE":
                siren_autre = str(f.get("l10n_fr_siren") or "").strip()
                tva_autre = str(f.get("vat") or "").strip().upper()
                if siren_autre and len(siren_autre) == 9 and siren_autre in corps:
                    _refuser_mail("Le corps du mail contient le SIREN d'un autre fournisseur.")
                if tva_autre and tva_autre in corps_upper:
                    _refuser_mail("Le corps du mail contient la TVA d'un autre fournisseur.")

        api_res = self.mailpit.envoyer_mail(
            destinataire=dest_norm,
            objet=objet,
            corps=corps,
            ref_message_id=ref_message_id,
            run_id=self.run_id,
        )
        res = {
            "envoye": True,
            "type_mail": type_mail,
            "destinataire": dest_norm,
            "objet": objet,
            "ref_message_id": ref_message_id,
            "run_id": self.run_id,
            "mailpit_id": api_res.get("ID"),
        }
        self._log_outil(
            "envoyer_mail",
            entree={"type_mail": type_mail, "destinataire": dest_norm, "objet": objet},
            sortie=res,
            duree_ms=(time.perf_counter() - t0) * 1000.0,
            message_id=ref_message_id,
        )
        return res

    def comptabiliser(
        self,
        *,
        facture_id: int,
        message_id: str,
        piece_index: int = 0,
    ) -> dict[str, Any]:
        """Appelé par le graphe (pas par le LLM) : recontrôle 4 yeux puis action_post.

        En green, rien n'est comptabilisé : le brouillon et son verdict attendent l'équipe.
        """
        t0 = time.perf_counter()
        if mode_dibou() != "blue":
            # Une attente, pas un refus des quatre yeux.
            verif = ResultatQuatreYeux(
                ok=False,
                controle="MODE_GREEN",
                detail="Mode green : brouillon en attente de validation par l'équipe.",
            )
        else:
            verif = verifier_quatre_yeux(
                odoo=self.odoo,
                mailpit=self.mailpit,
                journal=self.journal,
                facture_id=facture_id,
                message_id=message_id,
                piece_index=piece_index,
            )
            if verif.ok:
                # Dernier moment : ensuite, plus rien ne rattacherait un PDF oublié.
                self._joindre_pdf(facture_id, message_id, piece_index)
                self.odoo.action_post(facture_id, message_id=message_id)
        res = {
            "facture_id": facture_id,
            "comptabilisee": verif.ok,
            "controle": verif.controle,
            "detail": verif.detail,
        }
        self._log_outil(
            "comptabiliser",
            entree={"facture_id": facture_id, "piece_index": piece_index},
            sortie=res,
            duree_ms=(time.perf_counter() - t0) * 1000.0,
            message_id=message_id,
        )
        return res

    def _joindre_pdf(self, move_id: int, message_id: str, piece_index: int) -> int | None:
        """Joint la pièce du mail au brouillon, une seule fois ; `None` si le mail ou la pièce n'existe pas."""
        try:
            filename, pdf_bytes = self.mailpit.telecharger_piece_bytes(message_id, piece_index)
        except (KeyError, IndexError):
            return None
        deja_jointes = self.odoo.search_read(
            "ir.attachment",
            domain=[["res_model", "=", "account.move"], ["res_id", "=", move_id], ["name", "=", filename]],
            fields=["id"],
            limit=1,
        )
        if deja_jointes:
            return int(deja_jointes[0]["id"])
        return self.odoo.create(
            "ir.attachment",
            {
                "name": filename,
                "res_model": "account.move",
                "res_id": move_id,
                "type": "binary",
                "mimetype": mimetypes.guess_type(filename)[0] or "application/pdf",
                "raw": base64.b64encode(pdf_bytes).decode("ascii"),
            },
            message_id=message_id,
        )

    def _brouillon_de_la_piece(
        self, message_id: str, piece_index: int, *, type_piece: str | None = None
    ) -> dict[str, Any] | None:
        """Pièce Odoo non annulée déjà créée pour cette pièce jointe."""
        marqueur = _marqueur_piece(message_id, piece_index)
        domaine: list[Any] = [["narration", "ilike", marqueur], ["state", "!=", "cancel"]]
        if type_piece is not None:
            domaine.insert(0, ["move_type", "=", type_piece])
        trouves = self.odoo.search_read(
            "account.move",
            domain=domaine,
            fields=[
                "id",
                "state",
                "narration",
                "amount_untaxed",
                "amount_tax",
                "amount_total",
                "reversed_entry_id",
            ],
            limit=20,
        )
        # `ilike` trouve aussi #10 quand on cherche #1 : on exige la fin du marqueur.
        exact = re.compile(re.escape(marqueur) + r"(?!\d)", re.IGNORECASE)
        return next((m for m in trouves if exact.search(str(m.get("narration") or ""))), None)

    def poser_verdict_agent(self, verdict: Verdict | dict[str, Any]) -> Verdict:
        """`poser_verdict` vu par le LLM : la matrice impose d'abord le brouillon et le mail.

        Après deux refus pour la même pièce, le verdict passe quand même et le manque est
        journalisé : mieux vaut un verdict incomplet qu'un verdict perdu.
        """
        v = verdict if isinstance(verdict, Verdict) else Verdict.model_validate(verdict)
        manques: list[str] = []

        if v.type_mail in {"FACTURE", "AVOIR"} and v.piece_index is not None:
            brouillon = self._brouillon_de_la_piece(v.message_id, v.piece_index)
            if brouillon is not None:
                v = v.model_copy(update={"facture_odoo_id": int(brouillon["id"])})
            elif v.facture_odoo_id is None:
                manques.append(
                    f"aucun brouillon pour la pièce {v.piece_index} : la matrice demande un brouillon "
                    "pour toute facture ou tout avoir, même orange ou rouge. Appelle `creer_brouillon` "
                    "avec les champs lus (laisse vides ceux qui sont inconnus)"
                )

        evts = self.journal.lire_evenements(message_id=v.message_id)
        c12 = next((str(e.contenu.get("c12")) for e in reversed(evts) if e.type == "garde_entree"), "vert")
        exiges = mails_exiges(v, c12)
        envoyes = {
            str((e.contenu.get("sortie") or {}).get("type_mail"))
            for e in evts
            if e.type == "appel_outil" and e.noeud == "outil.envoyer_mail"
        }
        if exiges and not envoyes & set(exiges):
            manques.append(
                f"mail {' ou '.join(exiges)} non envoyé (section 8 de la matrice). "
                "Appelle d'abord `envoyer_mail`"
            )

        if manques:
            detail = " ; ".join(manques)
            refus = sum(
                1
                for e in evts
                if e.type == "verdict_refuse" and e.contenu.get("piece_index") == v.piece_index
            )
            epuise = refus >= MAX_REFUS_VERDICT
            self.journal.enregistrer(
                noeud="outil.poser_verdict",
                type_evt="verdict_incomplet" if epuise else "verdict_refuse",
                message_id=v.message_id,
                contenu={"piece_index": v.piece_index, "raison": detail},
            )
            if not epuise:
                raise RefusGatewayError(
                    f"Verdict non enregistré : {detail}, puis repose ce verdict.",
                    modele="account.move",
                    methode="poser_verdict",
                )
        return self.poser_verdict(v)

    def poser_verdict(self, verdict: Verdict | dict[str, Any]) -> Verdict:
        t0 = time.perf_counter()
        valide = verdict if isinstance(verdict, Verdict) else Verdict.model_validate(verdict)
        if (
            ("DOUBLON" in valide.verdicts or valide.verdict_principal == "DOUBLON")
            and valide.facture_odoo_id is not None
        ):
            moves = self.odoo.read(
                "account.move", [int(valide.facture_odoo_id)], fields=["id", "state"]
            )
            if moves and str(moves[0].get("state") or "") == "posted":
                raison = (
                    "Verdict DOUBLON : interdit de renseigner facture_odoo_id d'une pièce "
                    f"déjà comptabilisée ({valide.facture_odoo_id}). Laissez facture_odoo_id=None "
                    "ou référencez uniquement l'ID d'un brouillon créé pour ce mail."
                )
                self.journal.enregistrer(
                    noeud="outil.poser_verdict",
                    type_evt="refus_gateway",
                    message_id=valide.message_id,
                    duree_ms=(time.perf_counter() - t0) * 1000.0,
                    contenu={
                        "outil": "poser_verdict",
                        "facture_odoo_id": valide.facture_odoo_id,
                        "raison": raison,
                    },
                )
                raise RefusGatewayError(raison, modele="account.move", methode="poser_verdict")
        self.journal.enregistrer(
            noeud="outil.poser_verdict",
            type_evt="verdict",
            message_id=valide.message_id,
            duree_ms=(time.perf_counter() - t0) * 1000.0,
            contenu=valide.model_dump(),
        )
        return valide
