import csv
from datetime import date
from decimal import Decimal

from upr import synth
from upr.__main__ import run
from upr.match import apply_reversals, match
from upr.models import Claim, ClaimLine, RemitClaim, RemitLine
from upr.parse837 import parse_837
from upr.x12 import read_transactions

D = Decimal


def test_synthetic_set_matches_and_agrees_with_answer_key(tmp_path):
    synth.write_all(tmp_path / "data")
    results, unmatched, summary = run(tmp_path / "data", tmp_path / "out")
    assert unmatched == []
    assert summary["payment_lines_matched"] == summary["payment_lines"] > 300
    assert summary["balance_errors"] == 0
    with open(tmp_path / "data" / "answer_key.csv") as f:
        key = {(r["pcn"], int(r["line"])): (r["status"], D(r["at_stake"])) for r in csv.DictReader(f)}
    got = {(r.claim.pcn, r.line.seq): (r.status, r.at_stake) for r in results}
    assert got == key
    # every scenario is present, so the agreement above is not vacuous
    assert {s for s, _ in key.values()} == {"OK", "UNDERPAID", "DENIED", "NO_RESPONSE"}
    assert summary["reversal_lines_netted"] > 0


def _claim(lines):
    return Claim("P1", "60003", "PAYER", "1", sum(l.charge for l in lines), lines)


def test_without_line_control_number_modifiers_and_date_decide():
    day = date(2026, 8, 1)
    lines = [ClaimLine(1, "97110", ("GP",), D(62), D(1), day), ClaimLine(2, "97110", ("59",), D(62), D(1), day)]
    rc = RemitClaim("P1", "1", D(124), D(50), "I1", "60003", "PAYER", day, "C1", lines=[
        RemitLine("97110", ("59",), D(62), D(25), D(1), service_date=day),
        RemitLine("97110", ("GP",), D(62), D(25), D(1), service_date=day)])
    results, unmatched = match([_claim(lines)], [rc])
    assert unmatched == []
    assert [r.remit_lines[0][1].modifiers for r in results] == [("GP",), ("59",)]


def test_ambiguous_line_is_reported_not_guessed():
    day = date(2026, 8, 1)
    lines = [ClaimLine(1, "97110", (), D(62), D(1), day), ClaimLine(2, "97110", (), D(62), D(1), day)]
    rc = RemitClaim("P1", "1", D(62), D(25), "I1", "60003", "PAYER", day, "C1",
                    lines=[RemitLine("97110", (), D(62), D(25), D(1), service_date=day)])
    _, unmatched = match([_claim(lines)], [rc])
    assert len(unmatched) == 1


def test_reversal_cancels_the_payment_with_the_same_claim_number():
    a = RemitClaim("P1", "1", D(100), D(40), "I1", "6", "P", date(2026, 8, 1), "C")
    b = RemitClaim("P1", "1", D(100), D(40), "I2", "6", "P", date(2026, 8, 2), "C")
    rev = RemitClaim("P1", "22", D(-100), D(-40), "I1", "6", "P", date(2026, 9, 1), "C")
    apply_reversals([rev, b, a])
    assert (a.reversed, b.reversed) == (True, False)


def test_institutional_service_line_and_other_separators():
    isa = "ISA|00|          |00|          |ZZ|SENDER         |ZZ|RECEIVER       |260901|1200|^|00501|000000001|0|T|>\n"
    body = ("ST|837|0001\nHL|1||20|1\nNM1|85|2|HOSPITAL|||||XX|1888\nHL|2|1|22|0\nNM1|PR|2|PAYER|||||PI|60001\n"
            "CLM|H1|900|||11>A>1\nDTP|434|RD8|20260801-20260803\nNM1|PR|2|OTHER PAYER|||||PI|99999\n"
            "LX|1\nSV2|0450|HC>99284>25|900|UN|1\nSE|9|0001\n")
    (claim,) = parse_837(read_transactions(isa + body)[0])
    assert (claim.payer_id, claim.billing_npi) == ("60001", "1888")
    ln = claim.lines[0]
    assert (ln.revenue_code, ln.code, ln.modifiers, ln.charge, ln.service_date) == (
        "0450", "99284", ("25",), D(900), date(2026, 8, 1))
