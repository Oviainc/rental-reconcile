"""CLI: rentals, charges, documents and a rate card in, one dated
register per operator out.

    python -m rental_reconcile rentals.csv charges.csv \
        --rates rate-card.json --documents documents.csv \
        --out ./out --today 2026-12-13

--documents is optional; without it the register carries no
document currency section. --today fixes the date stamped on the
register and used for the currency countdown (default: the real
current date). Local only: nothing is sent anywhere.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from .analyze import analyze_operator
from .model import (load_charges, load_documents, load_rate_card,
                    load_rentals)
from .report import write_outputs


def _group(records) -> dict[str, list]:
    grouped: dict[str, list] = {}
    for record in records:
        grouped.setdefault(record.operator, []).append(record)
    return grouped


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="rental_reconcile")
    ap.add_argument("rentals_csv",
                    help="CSV of rentals (see README for format)")
    ap.add_argument("charges_csv",
                    help="CSV of post-return charges (see README)")
    ap.add_argument("--rates", required=True,
                    help="rate card file, JSON or key,value CSV")
    ap.add_argument("--documents", default=None,
                    help="CSV of per-car document expiries "
                         "(optional)")
    ap.add_argument("--out", default="rental-reconcile-out",
                    help="output directory for registers")
    ap.add_argument("--today", default=None,
                    help="register date YYYY-MM-DD (default: today)")
    args = ap.parse_args(argv)

    if args.today:
        try:
            today = date.fromisoformat(args.today)
        except ValueError:
            print(f"invalid --today date: {args.today}",
                  file=sys.stderr)
            return 2
    else:
        today = date.today()

    try:
        rentals = load_rentals(Path(args.rentals_csv))
        charges = load_charges(Path(args.charges_csv))
        rate_card = load_rate_card(Path(args.rates))
        documents = (load_documents(Path(args.documents))
                     if args.documents else [])
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"cannot read inputs: {exc}", file=sys.stderr)
        return 2
    if not rentals:
        print("no rentals in input", file=sys.stderr)
        return 2

    rentals_by = _group(rentals)
    charges_by = _group(charges)
    documents_by = _group(documents)
    out_dir = Path(args.out)
    for operator in sorted(rentals_by):
        report = analyze_operator(
            operator, rentals_by[operator],
            charges_by.get(operator, []),
            documents_by.get(operator, []), rate_card, today)
        write_outputs(report, out_dir, today)
        total, _, _ = report.close_dollars()
        print(f"{operator}: {len(report.rentals)} rental(s) read, "
              f"{len(report.closed_clean())} closed clean, "
              f"{len(report.damage_files)} damage file(s), "
              f"{len(report.matched())} charge(s) matched, "
              f"{len(report.unmatched())} unmatched, "
              f"${total:,.2f} billed at close, "
              f"{report.total_idle_days()} idle day(s) "
              f"-> {out_dir}")
    return 0
