"""837P / 837I claims -> Claim objects."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from .models import Claim, ClaimLine
from .x12 import Transaction, el


def _d(s: str) -> date | None:
    s = s.split("-")[0]
    return datetime.strptime(s, "%Y%m%d").date() if len(s) == 8 and s.isdigit() else None


def _proc(composite: str, sep: str) -> tuple[str, tuple[str, ...]]:
    parts = composite.split(sep)
    return (parts[1] if len(parts) > 1 else "", tuple(p for p in parts[2:6] if p))


def parse_837(tx: Transaction, source: str = "") -> list[Claim]:
    claims: list[Claim] = []
    npi = payer_id = payer_name = ""
    claim: Claim | None = None
    line: ClaimLine | None = None
    claim_date: date | None = None
    for seg in tx.segments:
        tag = seg[0]
        if tag == "HL":
            claim = line = None
        elif tag == "NM1" and el(seg, 1) == "85":
            npi = el(seg, 9)
        elif tag == "NM1" and el(seg, 1) == "PR" and claim is None:
            # After CLM an NM1*PR is another payer (COB loop), not the destination payer.
            payer_name, payer_id = el(seg, 3), el(seg, 9)
        elif tag == "CLM":
            claim = Claim(el(seg, 1), payer_id, payer_name, npi, Decimal(el(seg, 2) or "0"), source=source)
            claims.append(claim)
            line, claim_date = None, None
        elif claim is None:
            continue
        elif tag == "LX":
            line = None
        elif tag in ("SV1", "SV2"):
            if tag == "SV1":
                code, mods = _proc(el(seg, 1), tx.component_sep)
                charge, units, rev = el(seg, 2), el(seg, 4), ""
            else:
                code, mods = _proc(el(seg, 2), tx.component_sep)
                charge, units, rev = el(seg, 3), el(seg, 5), el(seg, 1)
            line = ClaimLine(len(claim.lines) + 1, code, mods, Decimal(charge or "0"),
                             Decimal(units or "1"), claim_date, revenue_code=rev)
            claim.lines.append(line)
        elif tag == "DTP" and el(seg, 1) == "472":
            if line is not None:
                line.service_date = _d(el(seg, 3))
            else:
                claim_date = _d(el(seg, 3))
        elif tag == "DTP" and el(seg, 1) == "434" and line is None:
            claim_date = _d(el(seg, 3))
        elif tag == "REF" and el(seg, 1) == "6R" and line is not None:
            line.line_id = el(seg, 2)
    return claims
