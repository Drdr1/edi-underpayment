"""Match 835 payment lines back to 837 claim lines, then flag underpayments and denials."""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .models import Claim, ClaimLine, RemitClaim, RemitLine

CENT = Decimal("0.01")


def cents(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class Payer:
    payer_id: str
    name: str
    appeal_days: int
    payment_reduction_pct: Decimal = Decimal("0")   # e.g. a contract-wide 2% reduction


@dataclass
class LineResult:
    claim: Claim
    line: ClaimLine
    remit_lines: list[tuple[RemitClaim, RemitLine]] = field(default_factory=list)
    status: str = "NO_RESPONSE"      # OK, UNDERPAID, DENIED, NO_RESPONSE
    expected_paid: Decimal = Decimal("0")
    paid: Decimal = Decimal("0")
    patient_resp: Decimal = Decimal("0")
    at_stake: Decimal = Decimal("0")
    reasons: list[str] = field(default_factory=list)
    deadline: date | None = None
    note: str = ""


def load_payers(path: Path) -> dict[str, Payer]:
    with open(path, newline="") as f:
        return {r["payer_id"]: Payer(r["payer_id"], r["name"], int(r["appeal_days"]),
                                     Decimal(r["payment_reduction_pct"] or "0"))
                for r in csv.DictReader(f)}


def load_fees(path: Path) -> dict[tuple[str, str, str], Decimal]:
    with open(path, newline="") as f:
        return {(r["payer_id"], r["code"], r["modifier"]): Decimal(r["rate"]) for r in csv.DictReader(f)}


def fee_for(fees: dict, payer_id: str, line: ClaimLine) -> Decimal | None:
    for mod in (*line.modifiers, ""):
        rate = fees.get((payer_id, line.code, mod))
        if rate is not None:
            return rate
    return None


def apply_reversals(remits: list[RemitClaim]) -> None:
    """A status-22 claim cancels an earlier payment of the same claim. Mark that payment reversed."""
    by_pcn: dict[str, list[RemitClaim]] = {}
    for r in sorted(remits, key=lambda r: (r.pay_date or date.min)):
        by_pcn.setdefault(r.pcn, []).append(r)
    for events in by_pcn.values():
        for i, rev in enumerate(events):
            if rev.status != "22":
                continue
            earlier = [e for e in events[:i] if e.status != "22" and not e.reversed]
            same_icn = [e for e in earlier if e.icn and e.icn == rev.icn]
            same_amount = [e for e in earlier if e.paid == -rev.paid and e.charge == -rev.charge]
            target = (same_icn or same_amount or [None])[-1]
            if target is not None:
                target.reversed = True


def _match_line(svc: RemitLine, lines: list[ClaimLine]) -> ClaimLine | None:
    """Line control number first; then what was billed (SVC06 when the payer paid another code)."""
    if svc.line_id:
        for ln in lines:
            if ln.line_id == svc.line_id:
                return ln
    code = svc.orig_code or svc.code
    mods = set(svc.orig_modifiers if svc.orig_code else svc.modifiers)
    same_code = [ln for ln in lines if ln.code == code]
    tiers = (
        [ln for ln in same_code if set(ln.modifiers) == mods and ln.service_date == svc.service_date
         and abs(ln.charge) == abs(svc.charge)],
        [ln for ln in same_code if set(ln.modifiers) == mods and ln.service_date == svc.service_date],
        [ln for ln in same_code if ln.service_date == svc.service_date],
        same_code,
    )
    for tier in tiers:
        if len(tier) == 1:
            return tier[0]
    return None


def match(claims: list[Claim], remits: list[RemitClaim]) -> tuple[list[LineResult], list[tuple[RemitClaim, RemitLine]]]:
    """Returns one result per 837 line, plus the 835 lines that matched nothing."""
    apply_reversals(remits)
    by_pcn = {c.pcn: c for c in claims}
    results = {(c.pcn, ln.seq): LineResult(c, ln) for c in claims for ln in c.lines}
    unmatched = []
    for rc in remits:
        if rc.status == "22" or rc.reversed:
            continue                      # a reversal and the payment it cancels net to nothing
        claim = by_pcn.get(rc.pcn)
        for svc in rc.lines:
            ln = _match_line(svc, claim.lines) if claim else None
            if ln is None:
                unmatched.append((rc, svc))
            else:
                results[(claim.pcn, ln.seq)].remit_lines.append((rc, svc))
    return list(results.values()), unmatched


def flag(results: list[LineResult], fees: dict, payers: dict[str, Payer]) -> None:
    for r in results:
        payer = payers.get(r.claim.payer_id)
        rate = fee_for(fees, r.claim.payer_id, r.line)
        if rate is None:
            r.note = "no fee schedule rate for this code"
            expected_allowed = Decimal("0")
        else:
            expected_allowed = min(cents(rate * r.line.units), r.line.charge)   # lesser of rate and charge
        reduction = (payer.payment_reduction_pct if payer else Decimal("0")) / 100
        if not r.remit_lines:
            r.status, r.at_stake = "NO_RESPONSE", cents(expected_allowed * (1 - reduction))
            r.expected_paid = r.at_stake
            continue
        r.paid = sum((s.paid for _, s in r.remit_lines), Decimal("0"))
        r.patient_resp = sum((s.patient_resp for _, s in r.remit_lines), Decimal("0"))
        r.reasons = sorted({f"{a.group}-{a.reason}" for _, s in r.remit_lines for a in s.adjustments}
                           | {x for _, s in r.remit_lines for x in s.remarks})
        r.expected_paid = cents(max(expected_allowed - r.patient_resp, Decimal("0")) * (1 - reduction))
        last = max((rc.pay_date for rc, _ in r.remit_lines if rc.pay_date), default=None)
        if last and payer:
            r.deadline = last + timedelta(days=payer.appeal_days)
        paid_codes = {s.code for _, s in r.remit_lines if s.orig_code and s.orig_code != s.code}
        if paid_codes:
            r.note = f"billed {r.line.code}, paid as {', '.join(sorted(paid_codes))}"
        shortfall = r.expected_paid - r.paid
        if rate is None or shortfall <= CENT:
            r.status, r.at_stake = "OK", Decimal("0")
        elif r.paid == 0 and r.patient_resp == 0:
            r.status, r.at_stake = "DENIED", shortfall
        else:
            r.status, r.at_stake = "UNDERPAID", shortfall


def worklist(results: list[LineResult]) -> list[LineResult]:
    """Everything that needs action, largest dollars first, then nearest deadline."""
    todo = [r for r in results if r.status != "OK"]
    return sorted(todo, key=lambda r: (-r.at_stake, r.deadline or date.max, r.claim.pcn, r.line.seq))
