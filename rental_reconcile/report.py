"""Outputs: the dated reconciliation register (Markdown + JSON)
for one operator.

Every number in these files comes from the input files or from
the computation in analyze.py. A value the input does not contain
is rendered as "unknown" or listed as not computed, never filled
in. The dollar figures are the operator's own rental data (close
amounts computed on the operator's own rate card, and charge
amounts as received), never a price for this tool.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from .analyze import (ChargeMatch, Close, CurrencyFlag, DamageFile,
                      OperatorReport)
from .model import Charge, Rental


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "operator"


def _money(value: float | None) -> str:
    return f"${value:,.2f}" if value is not None else "unknown"


def _day(value: date | None) -> str:
    return value.isoformat() if value else "no date"


def _rental_dict(rental: Rental) -> dict:
    return {
        "rental_id": rental.rental_id,
        "car_id": rental.car_id,
        "source_row": rental.source_row,
        "location_out": rental.location_out,
        "location_in": rental.location_in,
        "renter_ref": rental.renter_ref,
        "start_date": rental.start_date.isoformat()
        if rental.start_date else None,
        "end_date": rental.end_date.isoformat()
        if rental.end_date else None,
        "status": rental.status,
        "days": rental.days,
        "km_included": rental.km_included,
        "odo_out": rental.odo_out,
        "odo_in": rental.odo_in,
        "fuel_out": rental.fuel_out,
        "fuel_in": rental.fuel_in,
        "damage_out": [d for d, _ in rental.damage_out],
        "damage_in": [d for d, _ in rental.damage_in],
    }


def _close_dict(close: Close) -> dict:
    return {
        "rental": _rental_dict(close.rental),
        "km_driven": close.km_driven,
        "excess_km": close.excess_km,
        "km_dollars": close.km_dollars,
        "fuel_short_units": close.fuel_short,
        "fuel_dollars": close.fuel_dollars,
        "total_dollars": close.total_dollars,
        "not_computed": close.not_computed,
    }


def _charge_dict(charge: Charge) -> dict:
    return {
        "charge_id": charge.charge_id,
        "car_id": charge.car_id,
        "source_row": charge.source_row,
        "charge_type": charge.charge_type,
        "amount": charge.amount,
        "incurred_date": charge.incurred_date.isoformat()
        if charge.incurred_date else None,
        "received_date": charge.received_date.isoformat()
        if charge.received_date else None,
    }


def _match_dict(match: ChargeMatch) -> dict:
    return {
        "charge": _charge_dict(match.charge),
        "matched_rental_id": match.rental.rental_id
        if match.rental else None,
        "matched_renter_ref": match.rental.renter_ref
        if match.rental else None,
        "overlap": match.overlap,
    }


def _flag_dict(flag: CurrencyFlag) -> dict:
    document = flag.document
    return {
        "car_id": document.car_id,
        "item": document.item,
        "expiry_date": document.expiry_date.isoformat()
        if document.expiry_date else None,
        "state": flag.state,
        "days_left": flag.days_left,
    }


def register_dict(report: OperatorReport, run_date: date) -> dict:
    total, km_dollars, fuel_dollars = report.close_dollars()
    window = None
    if report.window is not None:
        window = {"start": report.window[0].isoformat(),
                  "end": report.window[1].isoformat(),
                  "days": (report.window[1]
                           - report.window[0]).days + 1}
    return {
        "operator": report.operator,
        "register_date": run_date.isoformat(),
        "observation_window": window,
        "rentals_read": len(report.rentals),
        "rentals_closed": len(report.closed_rentals()),
        "rentals_closed_clean": len(report.closed_clean()),
        "rentals_still_open": len(report.open_rentals()),
        "damage_files_open": len(report.damage_files),
        "charges_read": len(report.charges),
        "charges_matched": {"records": len(report.matched()),
                            "dollars": report.matched_dollars()},
        "charges_unmatched": {"records": len(report.unmatched()),
                              "dollars": report.unmatched_dollars()},
        "close_dollars": {"total": total, "kilometres": km_dollars,
                          "fuel": fuel_dollars},
        "idle_days_total": report.total_idle_days(),
        "idle_days_by_location": [
            {"location": loc, "idle_days": days}
            for loc, days in report.idle_by_location()],
        "closes": [_close_dict(c) for c in report.closes],
        "damage_files": [
            {"rental": _rental_dict(f.rental),
             "new_marks": f.new_marks}
            for f in report.damage_files
        ],
        "charge_matches": [_match_dict(m) for m in report.matches],
        "fleet_use": [
            {"car_id": u.car_id, "location": u.location,
             "rented_days": u.rented_days,
             "available_days": u.available_days,
             "idle_days": u.idle_days}
            for u in report.car_use
        ],
        "currency_flags": [_flag_dict(f)
                           for f in report.currency_flags],
    }


def _rental_line(rental: Rental) -> str:
    return (f"rental {rental.rental_id or 'no id'} · car "
            f"{rental.car_id or 'unknown'} · "
            f"{_day(rental.start_date)} to {_day(rental.end_date)} · "
            f"renter {rental.renter_ref or 'unknown'}")


def _close_line(close: Close) -> str:
    rental = close.rental
    parts = []
    if close.km_dollars is not None:
        parts.append(f"kilometres {_money(close.km_dollars)} "
                     f"({close.excess_km:g} excess km of "
                     f"{close.km_driven:g} driven)")
    if close.fuel_dollars is not None:
        parts.append(f"fuel {_money(close.fuel_dollars)} "
                     f"({close.fuel_short:g} units short)")
    detail = "; ".join(parts) if parts else "nothing computed"
    line = (f"- {_rental_line(rental)} · billed at close: "
            f"**{_money(close.total_dollars)}** ({detail})")
    for note in close.not_computed:
        line += f"\n  - Not computed: {note}."
    return line


def register_markdown(report: OperatorReport, run_date: date) -> str:
    data = register_dict(report, run_date)
    window = data["observation_window"]
    window_text = (f"{window['start']} to {window['end']} "
                   f"({window['days']} days)" if window
                   else "no dated rentals")
    lines = [
        f"# Rental reconciliation register · {report.operator}",
        f"Dated: {run_date.isoformat()} · Rentals read: "
        f"{data['rentals_read']} · Observation window: {window_text}",
        "",
        "## Summary",
        f"- Rentals closed: **{data['rentals_closed']}**, of which "
        f"closed clean (no damage file, nothing billed at close): "
        f"**{data['rentals_closed_clean']}**",
        f"- Rentals still open: {data['rentals_still_open']}",
        f"- Damage files opened: **{data['damage_files_open']}**",
        f"- Post-return charges matched to a rental: "
        f"**{data['charges_matched']['records']} record(s), "
        f"{_money(data['charges_matched']['dollars'])}**",
        f"- Post-return charges unmatched: "
        f"**{data['charges_unmatched']['records']} record(s), "
        f"{_money(data['charges_unmatched']['dollars'])}**",
        f"- Billed at close on the operator's own rate card: "
        f"**{_money(data['close_dollars']['total'])}** "
        f"(kilometres {_money(data['close_dollars']['kilometres'])}, "
        f"fuel {_money(data['close_dollars']['fuel'])})",
        f"- Idle days in the window: "
        f"**{data['idle_days_total']}**",
        "",
        "## Closes with amounts or uncomputed lines",
    ]
    billed = [c for c in report.closes
              if c.total_dollars > 0 or c.not_computed]
    if not billed:
        lines.append("- None: every close came to zero on the "
                     "readings given.")
    for close in billed:
        lines.append(_close_line(close))
    lines += ["", "## Damage files"]
    if not report.damage_files:
        lines.append("- None: no return record differed from its "
                     "departure record.")
    for damage_file in report.damage_files:
        rental = damage_file.rental
        lines.append(f"- **{_rental_line(rental)}** · new on "
                     f"return: {'; '.join(damage_file.new_marks)}")
    lines += ["", "## Post-return charges matched"]
    if not report.matched():
        lines.append("- None matched.")
    for match in report.matched():
        charge = match.charge
        lines.append(
            f"- {charge.charge_id or 'no id'} · car "
            f"{charge.car_id} · {charge.charge_type or 'charge'} · "
            f"{_money(charge.amount)} · incurred "
            f"{_day(charge.incurred_date)}, received "
            f"{_day(charge.received_date)} · matched to rental "
            f"{match.rental.rental_id} (renter "
            f"{match.rental.renter_ref or 'unknown'})"
            + (" · note: two rentals covered this date; the "
               "earlier-starting rental took the charge"
               if match.overlap else ""))
    lines += ["", "## Post-return charges unmatched"]
    if not report.unmatched():
        lines.append("- None: every charge matched a rental.")
    for match in report.unmatched():
        charge = match.charge
        lines.append(
            f"- {charge.charge_id or 'no id'} · car "
            f"{charge.car_id} · {charge.charge_type or 'charge'} · "
            f"{_money(charge.amount)} · incurred "
            f"{_day(charge.incurred_date)}, received "
            f"{_day(charge.received_date)} · no rental of this car "
            f"covers the incurred date; not attributed")
    lines += ["", "## Fleet use"]
    if not report.car_use:
        lines.append("- No dated rentals: no window to total "
                     "against.")
    for use in report.car_use:
        lines.append(
            f"- Car {use.car_id} · rented {use.rented_days} of "
            f"{use.available_days} days, idle {use.idle_days} · "
            f"counted at {use.location or 'no location recorded'}")
    lines += ["", "### Idle days by location"]
    if not report.idle_by_location():
        lines.append("- None.")
    for location, days in report.idle_by_location():
        lines.append(f"- {location or 'no location recorded'}: "
                     f"{days} idle day(s)")
    lines += ["", "## Document currency"]
    if not report.currency_flags:
        lines.append("- Nothing expired and nothing inside the "
                     "30-day window.")
    for flag in report.currency_flags:
        document = flag.document
        if flag.state == "expired":
            state = f"EXPIRED {-flag.days_left} day(s) ago"
        else:
            state = f"expires in {flag.days_left} day(s)"
        lines.append(
            f"- Car {document.car_id} · {document.item} · expiry "
            f"{_day(document.expiry_date)} · {state}")
    lines += ["",
              "Register rules: a charge is matched to at most one "
              "rental, by car and incurred date inside the rental "
              "period, and is never force-matched; close amounts "
              "are computed on the operator's own rate card from "
              "the readings on the agreement; a line the input "
              "cannot support is listed as not computed rather "
              "than filled in. A human inspects every damage "
              "file; rental, pricing and fleet decisions stay "
              "with the operator."]
    return "\n".join(lines) + "\n"


def write_outputs(report: OperatorReport, out_dir: Path,
                  run_date: date) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = slugify(report.operator)
    stamp = run_date.isoformat()
    paths = []
    md = out_dir / f"register-{slug}-{stamp}.md"
    md.write_text(register_markdown(report, run_date),
                  encoding="utf-8")
    paths.append(md)
    js = out_dir / f"register-{slug}-{stamp}.json"
    js.write_text(json.dumps(register_dict(report, run_date),
                             indent=2, ensure_ascii=False),
                  encoding="utf-8")
    paths.append(js)
    return paths
