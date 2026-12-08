"""835 remittance advice -> RemitClaim objects."""
from __future__ import annotations

from decimal import Decimal

from .models import Adjustment, RemitClaim, RemitLine
from .parse837 import _d, _proc
from .x12 import Transaction, el


def _cas(seg: list[str]) -> list[Adjustment]:
    out = []
    for i in range(2, len(seg), 3):          # reason, amount, quantity repeat up to six times
        if el(seg, i):
            out.append(Adjustment(el(seg, 1), el(seg, i), Decimal(el(seg, i + 1) or "0")))
    return out


def parse_835(tx: Transaction, source: str = "") -> list[RemitClaim]:
    out: list[RemitClaim] = []
    payer_id = payer_name = check_no = ""
    pay_date = None
    claim: RemitClaim | None = None
    line: RemitLine | None = None
    for seg in tx.segments:
        tag = seg[0]
        if tag == "BPR":
            pay_date = _d(el(seg, 16))
        elif tag == "TRN":
            check_no = el(seg, 2)
        elif tag == "DTM" and el(seg, 1) == "405" and pay_date is None:
            pay_date = _d(el(seg, 2))
        elif tag == "N1" and el(seg, 1) == "PR":
            payer_name, payer_id = el(seg, 2), el(seg, 4)
        elif tag == "REF" and el(seg, 1) == "2U" and claim is None and not payer_id:
            payer_id = el(seg, 2)
        elif tag == "CLP":
            claim = RemitClaim(el(seg, 1), el(seg, 2), Decimal(el(seg, 3) or "0"), Decimal(el(seg, 4) or "0"),
                               el(seg, 7), payer_id, payer_name, pay_date, check_no, source=source)
            out.append(claim)
            line = None
        elif tag == "PLB":
            claim = line = None
        elif claim is None:
            continue
        elif tag == "SVC":
            code, mods = _proc(el(seg, 1), tx.component_sep)
            ocode, omods = _proc(el(seg, 6), tx.component_sep) if el(seg, 6) else ("", ())
            line = RemitLine(code, mods, Decimal(el(seg, 2) or "0"), Decimal(el(seg, 3) or "0"),
                             Decimal(el(seg, 5) or "1"), ocode, omods,
                             Decimal(el(seg, 7)) if el(seg, 7) else None)
            claim.lines.append(line)
        elif tag == "CAS":
            (line.adjustments if line is not None else claim.adjustments).extend(_cas(seg))
        elif line is None:
            continue
        elif tag == "DTM" and el(seg, 1) in ("472", "150"):
            line.service_date = _d(el(seg, 2))
        elif tag == "REF" and el(seg, 1) == "6R":
            line.line_id = el(seg, 2)
        elif tag == "AMT" and el(seg, 1) == "B6":
            line.allowed = Decimal(el(seg, 2) or "0")
        elif tag == "LQ" and el(seg, 1) == "HE":
            line.remarks.append(el(seg, 2))
    return out


def balance_errors(claims: list[RemitClaim]) -> list[str]:
    """Each service line must balance: charge = paid + all adjustments."""
    bad = []
    for c in claims:
        for i, ln in enumerate(c.lines, 1):
            if ln.charge - sum((a.amount for a in ln.adjustments), Decimal("0")) != ln.paid:
                bad.append(f"{c.source}: claim {c.pcn} line {i} does not balance")
    return bad
