"""Generates a synthetic, linked set of 837P and 835 files with a known answer key.

Every name, identifier and amount is invented. No real patient or payer data is involved.
"""
from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from .match import cents

BASE = {"99213": 92, "99214": 131, "99203": 115, "93000": 18, "36415": 9, "85025": 11,
        "80053": 14, "97110": 31, "96372": 16, "90471": 25}
EM = ["99213", "99214", "99203"]
PAYERS = [  # id, name, rate factor, appeal days, contract-wide reduction %, sends line control numbers
    ("60001", "PRAIRIE HEALTH PLAN", Decimal("1.00"), 180, Decimal("0"), True),
    ("60002", "MIDLANDS MUTUAL", Decimal("0.92"), 90, Decimal("0"), True),
    ("60003", "HEARTLAND SENIOR ADVANTAGE", Decimal("0.85"), 60, Decimal("2"), False),
]
CLINICS = [("1999900011", "RIVERBEND FAMILY CLINIC"), ("1999900022", "NORTHGATE THERAPY GROUP")]
SCENARIOS = (["clean"] * 22 + ["under"] * 5 + ["denied"] * 3 + ["partial_denial"] * 2 + ["reduced_units"] * 2
             + ["downcode"] * 2 + ["split"] * 2 + ["reversal"] * 1 + ["line_split"] * 1 + ["deductible"] * 1
             + ["no_response"] * 1)
DENIALS = [("197", "N54"), ("16", "N290"), ("29", "N211"), ("50", "N115")]


def rate(payer, code):
    return cents(Decimal(BASE[code]) * payer[2])


def isa(sender, receiver, d, ctrl):
    return (f"ISA*00*{'':10}*00*{'':10}*ZZ*{sender:<15}*ZZ*{receiver:<15}*{d:%y%m%d}*1200*^*00501*"
            f"{ctrl:09d}*0*T*:~")


def _pr(allowed, rng, allow_deductible=False):
    roll = rng.random()
    if roll < 0.5:
        return None
    if roll < 0.8:
        return ("2", cents(allowed * Decimal("0.2")))
    return ("3", Decimal("20.00")) if allowed > 40 else None


def adjudicate(payer, line, mode, rng):
    """Returns (list of SVC dicts, expected status, dollars at stake) for one billed line."""
    red = payer[4] / 100
    r = rate(payer, line["code"])
    unit_charge = line["charge"] / line["units"]
    allowed_full = min(cents(r * line["units"]), line["charge"])

    def svc(code, charge, allowed, pr, units_paid, cas_extra=(), orig=None, orig_units=None, remarks=()):
        pr_amt = pr[1] if pr else Decimal("0")
        payable = allowed - pr_amt
        paid = cents(payable * (1 - red))
        cas = [("CO", "45", charge - allowed - sum(a for _, _, a in cas_extra))] if charge - allowed - sum(
            a for _, _, a in cas_extra) != 0 else []
        cas += list(cas_extra)
        if pr:
            cas.append(("PR", pr[0], pr_amt))
        if payable - paid != 0:
            cas.append(("CO", "253", payable - paid))
        return dict(code=code, mods=line["mods"], charge=charge, paid=paid, units_paid=units_paid, cas=cas,
                    orig=orig, orig_units=orig_units, remarks=list(remarks), pr=pr_amt, allowed=allowed)

    def outcome(svcs):
        paid = sum(s["paid"] for s in svcs)
        pr_amt = sum(s["pr"] for s in svcs)
        expected = cents(max(allowed_full - pr_amt, Decimal("0")) * (1 - red))
        short = expected - paid
        if short <= Decimal("0.01"):
            return svcs, "OK", Decimal("0")
        return svcs, ("DENIED" if paid == 0 and pr_amt == 0 else "UNDERPAID"), short

    if mode == "clean":
        return outcome([svc(line["code"], line["charge"], allowed_full, _pr(allowed_full, rng), line["units"])])
    if mode == "under":
        low = cents(allowed_full * Decimal("0.8"))
        return outcome([svc(line["code"], line["charge"], low, _pr(low, rng), line["units"])])
    if mode == "denied":
        carc, rarc = rng.choice(DENIALS)
        s = svc(line["code"], line["charge"], Decimal("0"), None, line["units"],
                cas_extra=[("CO", carc, line["charge"])], remarks=[rarc])
        return outcome([s])
    if mode == "reduced_units":
        paid_units = line["units"] - 1
        allowed = cents(r * paid_units)
        s = svc(line["code"], line["charge"], allowed, _pr(allowed, rng), paid_units,
                cas_extra=[("CO", "151", unit_charge)], orig=line["code"], orig_units=line["units"])
        return outcome([s])
    if mode == "downcode":
        allowed = rate(payer, "99213")
        return outcome([svc("99213", line["charge"], allowed, _pr(allowed, rng), line["units"], orig=line["code"])])
    if mode == "deductible":
        return outcome([svc(line["code"], line["charge"], allowed_full, ("1", allowed_full), line["units"])])
    if mode == "line_split":
        return outcome([svc(line["code"], unit_charge, r, None, Decimal("1")) for _ in range(int(line["units"]))])
    raise ValueError(mode)


def build(seed=7, n_claims=168):
    rng = random.Random(seed)
    claims, key = [], []
    order = (SCENARIOS * (n_claims // len(SCENARIOS) + 1))[:n_claims]
    rng.shuffle(order)
    for i in range(n_claims):
        scenario = order[i]
        payer = PAYERS[i % 3] if scenario != "no_response" else PAYERS[rng.randrange(3)]
        clinic = CLINICS[rng.randrange(2)]
        dos = date(2026, 7, 1) + timedelta(days=rng.randrange(92))
        codes = [rng.choice(EM)] + rng.sample([c for c in BASE if c not in EM and c != "97110"], rng.randrange(3))
        if scenario == "downcode":
            codes[0] = "99214"
        if scenario in ("reduced_units", "line_split"):
            codes.append("97110")
        if scenario in ("split", "partial_denial") and len(codes) < 2:
            codes.append("36415")
        lines = []
        for seq, code in enumerate(codes, 1):
            units = Decimal(1)
            if code == "97110":
                units = Decimal(3) if scenario == "reduced_units" else Decimal(2)
            mods = ("25",) if code in EM and len(codes) > 1 and rng.random() < 0.4 else ()
            lines.append(dict(seq=seq, code=code, mods=mods, units=units, charge=Decimal(BASE[code] * 2) * units))
        pcn = f"PCN{100000 + i}"
        claim = dict(pcn=pcn, payer=payer, clinic=clinic, dos=dos, lines=lines, events=[], n=i)
        claims.append(claim)

        def modes_for(first_mode):
            out = []
            for ln in lines:
                special = {"reduced_units": "97110", "line_split": "97110", "downcode": "99214"}.get(first_mode)
                if special:
                    out.append(first_mode if ln["code"] == special else "clean")
                elif first_mode == "partial_denial":
                    out.append("denied" if ln["seq"] == len(lines) else "clean")
                else:
                    out.append(first_mode)
            return out

        pay = dos + timedelta(days=rng.randrange(18, 36))
        icn = f"ICN{payer[0][-1]}{700000 + i}"
        if scenario == "no_response":
            red = payer[4] / 100
            for ln in lines:
                allowed = min(cents(rate(payer, ln["code"]) * ln["units"]), ln["charge"])
                key.append((pcn, ln["seq"], "NO_RESPONSE", cents(allowed * (1 - red))))
            continue
        if scenario == "reversal":
            first = [adjudicate(payer, ln, "under", rng) for ln in lines]
            final = [adjudicate(payer, ln, "clean", rng) for ln in lines]
            claim["events"] += [
                dict(date=pay, status="1", icn=icn, svcs=[(ln, s) for ln, (ss, _, _) in zip(lines, first) for s in ss]),
                dict(date=pay + timedelta(days=30), status="22", icn=icn, negate=True,
                     svcs=[(ln, s) for ln, (ss, _, _) in zip(lines, first) for s in ss]),
                dict(date=pay + timedelta(days=30), status="1", icn=icn + "A",
                     svcs=[(ln, s) for ln, (ss, _, _) in zip(lines, final) for s in ss]),
            ]
            results = final
        else:
            mode = {"split": "clean"}.get(scenario, scenario)
            results = [adjudicate(payer, ln, m, rng) for ln, m in zip(lines, modes_for(mode))]
            pairs = [(ln, s) for ln, (ss, _, _) in zip(lines, results) for s in ss]
            if scenario == "split":
                cut = [p for p in pairs if p[0]["seq"] < len(lines)], [p for p in pairs if p[0]["seq"] == len(lines)]
                claim["events"] += [dict(date=pay, status="1", icn=icn, svcs=cut[0]),
                                    dict(date=pay + timedelta(days=14), status="1", icn=icn + "B", svcs=cut[1])]
            else:
                status = "4" if all(st == "DENIED" for _, st, _ in results) else "1"
                claim["events"].append(dict(date=pay, status=status, icn=icn, svcs=pairs))
        for ln, (_, status, short) in zip(lines, results):
            key.append((pcn, ln["seq"], status, short))
    return claims, key


def _proc(code, mods):
    return ":".join(["HC", code, *mods])


def write_837(claims, out: Path):
    groups = {}
    for c in claims:
        groups.setdefault((c["clinic"], c["dos"].strftime("%Y%m")), []).append(c)
    for n, ((clinic, month), cs) in enumerate(sorted(groups.items()), 1):
        d = max(c["dos"] for c in cs) + timedelta(days=2)
        seg = [isa("RIVERBENDBILL", "CLEARINGHOUSE", d, n)[:-1], f"GS*HC*RIVERBENDBILL*CLEARINGHOUSE*{d:%Y%m%d}*1200*{n}*X*005010X222A1",
               f"ST*837*{n:04d}*005010X222A1", f"BHT*0019*00*B{month}{n}*{d:%Y%m%d}*1200*CH",
               f"NM1*41*2*{clinic[1]}*****46*SUBMITTER{n}", "PER*IC*BILLING OFFICE*TE*4025550100",
               "NM1*40*2*CLEARINGHOUSE*****46*RECEIVER1", "HL*1**20*1", f"NM1*85*2*{clinic[1]}*****XX*{clinic[0]}",
               "N3*100 EXAMPLE STREET", "N4*OMAHA*NE*68102", "REF*EI*990000001"]
        for h, c in enumerate(cs, 2):
            seg += [f"HL*{h}*1*22*0", "SBR*P*18*******CI", f"NM1*IL*1*SAMPLE*PATIENT{c['n']}****MI*MBR{c['n']:06d}",
                    "N3*1 TEST LANE", "N4*OMAHA*NE*68102", "DMG*D8*19700101*U",
                    f"NM1*PR*2*{c['payer'][1]}*****PI*{c['payer'][0]}",
                    f"CLM*{c['pcn']}*{sum(l['charge'] for l in c['lines'])}***11:B:1*Y*A*Y*Y", "HI*ABK:Z0000"]
            for ln in c["lines"]:
                seg += [f"LX*{ln['seq']}", f"SV1*{_proc(ln['code'], ln['mods'])}*{ln['charge']}*UN*{ln['units']}***1",
                        f"DTP*472*D8*{c['dos']:%Y%m%d}", f"REF*6R*{c['pcn']}-{ln['seq']}"]
        seg += [f"SE*{len(seg) - 1}*{n:04d}", f"GE*1*{n}", f"IEA*1*{n:09d}"]
        (out / f"837_{clinic[0]}_{month}.edi").write_text("~\n".join(seg) + "~\n")


def write_835(claims, out: Path):
    groups = {}
    for c in claims:
        for ev in c["events"]:
            groups.setdefault((c["payer"], ev["date"].strftime("%Y%m")), []).append((c, ev))
    for n, ((payer, month), evs) in enumerate(sorted(groups.items(), key=lambda kv: (kv[0][0][0], kv[0][1])), 1):
        d = max(ev["date"] for _, ev in evs)
        body = []
        total = Decimal("0")
        for c, ev in sorted(evs, key=lambda x: (x[1]["date"], x[0]["pcn"], x[1]["status"] != "22")):
            sign = -1 if ev.get("negate") else 1
            charge = sum(s["charge"] for _, s in ev["svcs"]) * sign
            paid = sum(s["paid"] for _, s in ev["svcs"]) * sign
            pr = sum(s["pr"] for _, s in ev["svcs"]) * sign
            pr = pr + Decimal("0")   # avoids a negative zero on reversals
            total += paid
            body += [f"CLP*{c['pcn']}*{ev['status']}*{charge}*{paid}*{pr}*12*{ev['icn']}*11*1",
                     f"NM1*QC*1*SAMPLE*PATIENT{c['n']}****MI*MBR{c['n']:06d}", f"DTM*050*{c['dos'] + timedelta(days=3):%Y%m%d}"]
            for ln, s in ev["svcs"]:
                orig = f"*{_proc(s['orig'], ln['mods'])}" if s["orig"] else ("*" if s["orig_units"] else "")
                orig_units = f"*{s['orig_units']}" if s["orig_units"] else ""
                body.append(f"SVC*{_proc(s['code'], s['mods'])}*{s['charge'] * sign}*{s['paid'] * sign}**{s['units_paid']}{orig}{orig_units}")
                body.append(f"DTM*472*{c['dos']:%Y%m%d}")
                by_group = {}
                for g, reason, amt in s["cas"]:
                    by_group.setdefault(g, []).append(f"{reason}*{amt * sign}*")
                body += [f"CAS*{g}*" + "*".join(parts).rstrip("*") for g, parts in by_group.items()]
                if payer[5]:
                    body.append(f"REF*6R*{c['pcn']}-{ln['seq']}")
                body.append(f"AMT*B6*{s['allowed'] * sign}")
                body += [f"LQ*HE*{r}" for r in s["remarks"]]
        seg = [isa(payer[0], "RIVERBENDBILL", d, n)[:-1], f"GS*HP*{payer[0]}*RIVERBENDBILL*{d:%Y%m%d}*1200*{n}*X*005010X221A1",
               f"ST*835*{n:04d}", f"BPR*I*{total}*C*ACH*CCP*01*999999992*DA*000111*1{payer[0]}0000**01*999999989*DA*000222*{d:%Y%m%d}",
               f"TRN*1*EFT{payer[0]}{month}*1{payer[0]}0000", f"DTM*405*{d:%Y%m%d}",
               f"N1*PR*{payer[1]}*XV*{payer[0]}", "N3*1 PAYER PLAZA", "N4*LINCOLN*NE*68508",
               "N1*PE*RIVERBEND BILLING*XX*1999900011", "LX*1", *body]
        seg += [f"SE*{len(seg) - 1}*{n:04d}", f"GE*1*{n}", f"IEA*1*{n:09d}"]
        (out / f"835_{payer[0]}_{month}.edi").write_text("~\n".join(seg) + "~\n")


def write_all(out: Path, seed=7):
    for sub in ("837", "835"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    claims, key = build(seed)
    write_837(claims, out / "837")
    write_835(claims, out / "835")
    with open(out / "payers.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["payer_id", "name", "appeal_days", "payment_reduction_pct"])
        w.writerows([p[0], p[1], p[3], p[4]] for p in PAYERS)
    with open(out / "fee_schedule.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["payer_id", "code", "modifier", "rate"])
        w.writerows([p[0], code, "", rate(p, code)] for p in PAYERS for code in BASE)
    with open(out / "answer_key.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["pcn", "line", "status", "at_stake"])
        w.writerows(key)
    return claims, key
