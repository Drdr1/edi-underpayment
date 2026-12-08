from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass
class ClaimLine:
    seq: int
    code: str
    modifiers: tuple[str, ...]
    charge: Decimal
    units: Decimal
    service_date: date | None
    line_id: str = ""          # REF*6R line item control number
    revenue_code: str = ""     # 837I only


@dataclass
class Claim:
    pcn: str                   # CLM01 patient control number
    payer_id: str
    payer_name: str
    billing_npi: str
    total_charge: Decimal
    lines: list[ClaimLine] = field(default_factory=list)
    source: str = ""


@dataclass
class Adjustment:
    group: str                 # CO, PR, OA, PI
    reason: str                # CARC
    amount: Decimal


@dataclass
class RemitLine:
    code: str
    modifiers: tuple[str, ...]
    charge: Decimal
    paid: Decimal
    units_paid: Decimal
    orig_code: str = ""        # SVC06: what was billed, when the payer paid a different code
    orig_modifiers: tuple[str, ...] = ()
    orig_units: Decimal | None = None
    service_date: date | None = None
    line_id: str = ""
    adjustments: list[Adjustment] = field(default_factory=list)
    remarks: list[str] = field(default_factory=list)   # RARC
    allowed: Decimal | None = None                      # AMT*B6

    @property
    def patient_resp(self) -> Decimal:
        return sum((a.amount for a in self.adjustments if a.group == "PR"), Decimal("0"))


@dataclass
class RemitClaim:
    pcn: str                   # CLP01
    status: str                # CLP02: 1 primary, 4 denied, 22 reversal ...
    charge: Decimal
    paid: Decimal
    icn: str                   # CLP07 payer claim control number
    payer_id: str
    payer_name: str
    pay_date: date | None
    check_no: str
    lines: list[RemitLine] = field(default_factory=list)
    adjustments: list[Adjustment] = field(default_factory=list)
    source: str = ""
    reversed: bool = False
