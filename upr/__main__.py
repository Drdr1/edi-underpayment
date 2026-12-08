"""Command line: python -m upr generate DIR | python -m upr run DIR"""
from __future__ import annotations

import argparse
import csv
import html
import sys
from decimal import Decimal
from pathlib import Path

from . import synth
from .match import flag, load_fees, load_payers, match, worklist
from .parse835 import balance_errors, parse_835
from .parse837 import parse_837
from .x12 import read_transactions


def load(data: Path):
    claims, remits = [], []
    for path in sorted((data / "837").glob("*.edi")):
        for tx in read_transactions(path.read_text()):
            if tx.kind == "837":
                claims += parse_837(tx, path.name)
    for path in sorted((data / "835").glob("*.edi")):
        for tx in read_transactions(path.read_text()):
            if tx.kind == "835":
                remits += parse_835(tx, path.name)
    return claims, remits


def run(data: Path, out: Path):
    claims, remits = load(data)
    payers, fees = load_payers(data / "payers.csv"), load_fees(data / "fee_schedule.csv")
    results, unmatched = match(claims, remits)
    flag(results, fees, payers)
    active = [(rc, s) for rc in remits if rc.status != "22" and not rc.reversed for s in rc.lines]
    reversed_lines = sum(len(rc.lines) for rc in remits if rc.status == "22" or rc.reversed)
    todo = worklist(results)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "worklist.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["pcn", "line", "payer", "code", "status", "expected_paid", "paid", "patient_resp",
                    "at_stake", "reasons", "appeal_deadline", "note"])
        for r in todo:
            w.writerow([r.claim.pcn, r.line.seq, r.claim.payer_name, r.line.code, r.status, r.expected_paid, r.paid,
                        r.patient_resp, r.at_stake, " ".join(r.reasons), r.deadline or "", r.note])
    summary = {
        "claims": len(claims), "claim_lines": len(results), "payment_lines": len(active),
        "payment_lines_matched": len(active) - len(unmatched),
        "reversal_lines_netted": reversed_lines,
        "balance_errors": len(balance_errors(remits)),
        "underpaid": sum(r.status == "UNDERPAID" for r in results),
        "denied": sum(r.status == "DENIED" for r in results),
        "no_response": sum(r.status == "NO_RESPONSE" for r in results),
        "dollars_at_stake": sum((r.at_stake for r in results), Decimal("0")),
    }
    rows = "".join(
        f"<tr><td>{html.escape(r.claim.pcn)}-{r.line.seq}</td><td>{html.escape(r.claim.payer_name.title())}</td>"
        f"<td>{r.line.code}</td><td>{r.status.replace('_', ' ').title()}</td><td class=n>{r.expected_paid}</td>"
        f"<td class=n>{r.paid}</td><td class=n><b>{r.at_stake}</b></td><td>{html.escape(' '.join(r.reasons))}</td>"
        f"<td>{r.deadline or ''}</td><td>{html.escape(r.note)}</td></tr>" for r in todo)
    cards = "".join(f"<div class=card><div class=v>{v}</div><div class=k>{k.replace('_', ' ')}</div></div>"
                    for k, v in summary.items())
    (out / "report.html").write_text(f"""<!doctype html><meta charset=utf-8><title>Underpayment worklist (synthetic data)</title>
<style>body{{font:14px system-ui,sans-serif;margin:24px;color:#1b1f24}}h1{{font-size:20px}}
.cards{{display:flex;flex-wrap:wrap;gap:10px;margin:16px 0}}.card{{border:1px solid #d5dae0;border-radius:8px;padding:10px 14px}}
.v{{font-size:20px;font-weight:600}}.k{{color:#57606a;font-size:12px}}table{{border-collapse:collapse;width:100%}}
th,td{{border-bottom:1px solid #e3e6ea;padding:6px 8px;text-align:left}}th{{background:#f4f6f8}}.n{{text-align:right}}</style>
<h1>Underpayment and denial worklist</h1><p>Synthetic data only. Ranked by dollars at stake, then appeal deadline.</p>
<div class=cards>{cards}</div>
<table><tr><th>Claim line</th><th>Payer</th><th>Code</th><th>Status</th><th class=n>Expected</th><th class=n>Paid</th>
<th class=n>At stake</th><th>Codes</th><th>Appeal by</th><th>Note</th></tr>{rows}</table>""")
    return results, unmatched, summary


def main(argv=None):
    p = argparse.ArgumentParser(prog="upr")
    p.add_argument("command", choices=["generate", "run"])
    p.add_argument("data", type=Path)
    p.add_argument("--out", type=Path, default=Path("output"))
    a = p.parse_args(argv)
    if a.command == "generate":
        synth.write_all(a.data)
        print(f"synthetic files written to {a.data}")
        return 0
    _, unmatched, summary = run(a.data, a.out)
    for k, v in summary.items():
        print(f"{k:24} {v}")
    rate = 100 * summary["payment_lines_matched"] / max(summary["payment_lines"], 1)
    print(f"{'match_rate':24} {rate:.1f}%")
    return 0 if not unmatched else 1


if __name__ == "__main__":
    sys.exit(main())
