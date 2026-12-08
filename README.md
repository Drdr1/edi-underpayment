# edi-underpayment

Parses 837 claim files and 835 remittance files, matches every payment line back to the claim line it pays, and flags underpayments and denials against each payer's fee schedule.

It runs on a synthetic data set that it generates itself, with an answer key. No real patient or payer data is used anywhere.

## What it does

1. **Parses 837P claims and 835 remittances.** Separators are read from the ISA header, so files with other delimiters work.
2. **Matches payments to claims.** Claims match on the patient control number (CLP01 to CLM01). Lines match on the line control number (REF*6R) when the payer returns it, and otherwise on what was billed.
3. **Handles the awkward cases:**
   - a claim paid across several remittances;
   - a reversal (claim status 22) followed by a corrected payment;
   - a line paid under a different procedure code than the one billed (SVC06);
   - a line paid for fewer units than billed;
   - one billed line returned as several payment lines;
   - a payer that sends no line control numbers.
4. **Checks expected payment.** Expected = fee schedule rate x billed units (capped at the charge), less patient responsibility, less any contract-wide reduction in the payer profile.
5. **Builds one ranked worklist** of underpayments, denials and claims with no response, by dollars at stake and then appeal deadline, with CARC and RARC codes.

## Run it

```bash
python -m upr generate data        # writes synthetic 837s, 835s, fee schedule, payer profiles, answer key
python -m upr run data --out output  # prints the summary, writes output/worklist.csv and output/report.html
pytest -q
```

Python 3.11 or later. No dependencies beyond pytest for the tests.

## Result on the synthetic set

| Measure | Value |
| --- | --- |
| Claims | 168 |
| Claim lines | 342 |
| Payment lines (after reversals are netted) | 340 |
| Payment lines matched | 340 (100%) |
| Lines flagged underpaid | 55 |
| Lines flagged denied | 33 |
| Lines with no response | 6 |
| Status and dollars at stake agree with the answer key | all 342 lines |

The tests fail if any payment line is unmatched or any line's status or amount differs from the answer key.

## How a payment line is matched

1. Line control number (REF*6R), when present.
2. Otherwise the billed procedure code (SVC06 if the payer paid another code), with modifiers, service date and charge.
3. Then the same without the charge, then without the modifiers, then the code alone.

A tier is used only when it leaves exactly one candidate. A line that is still ambiguous is reported as unmatched and never guessed.

## Limits

- The synthetic set is 837P (professional). 837I service lines are parsed and covered by one unit test, but there is no institutional scenario set.
- Provider-level adjustments (PLB) are read past, not allocated.
- Secondary payers and coordination of benefits are not modelled.
- Expected payment uses a flat fee schedule per payer. Contract terms such as multiple-procedure reductions or carve-outs are not modelled.
- This is a parsing and matching engine with a static report, not a web application.
