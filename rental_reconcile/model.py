"""Input records: CSV rows and a rate-card file in, typed objects
out. Pure stdlib.

Rentals CSV columns (header row required):

    operator, rental_id, car_id, location_out, location_in,
    renter_ref, start_date, end_date, status, km_included,
    odo_out, odo_in, fuel_out, fuel_in, damage_out, damage_in

    operator     the rental firm whose book this is; rows are
                 grouped by it
    rental_id    the agreement number as written
    car_id       the car's own identifier in the operator's fleet
    location_out / location_in
                 where the car left and where it came back
    renter_ref   the operator's own reference for the renter
    start_date / end_date
                 YYYY-MM-DD; end_date blank while the car is out
    status       "closed" once the car is back and the agreement
                 is settled, anything else reads as still open
    km_included  total kilometres the agreement includes; blank
                 means the input states no cap, so no excess is
                 computed (never treated as zero, never as
                 unlimited: the close simply has no kilometre line)
    odo_out / odo_in
                 odometer readings in kilometres
    fuel_out / fuel_in
                 fuel or charge level in the car's own unit
                 (litres, percent, eighths of a tank), as recorded
                 at the counter; the rate card prices one unit
    damage_out / damage_in
                 condition marks as recorded, separated by ";",
                 for example "scratch: rear bumper; dent: left
                 front door". Blank means no marks recorded.

Charges CSV columns (header row required):

    operator, charge_id, car_id, charge_type, amount,
    incurred_date, received_date

    charge_type  toll / ticket / parking (any other value is kept
                 as written and still matched the same way)
    incurred_date
                 the date the charge was incurred; matching uses
                 this date and no other
    received_date
                 the date the charge reached the operator; kept
                 on the record, never used for matching

Documents CSV columns (header row required):

    operator, car_id, item, expiry_date

    item         inspection / registration / tyres / insurance,
                 or any per-car dated item the operator tracks
    expiry_date  YYYY-MM-DD

Rate card, JSON or CSV:

    JSON: {"per_km_rate": 0.30, "fuel_unit_price": 2.00}
    CSV:  two columns, key,value, one row per rate

    per_km_rate      dollars per excess kilometre
    fuel_unit_price  dollars per unit of fuel or charge level

Damage-mark normalisation (deterministic, documented): marks are
split on ";", lowercased, accents stripped, whitespace collapsed.
Two marks that differ only in case, spacing or accents are the
same mark. Marks are never merged beyond that: "scratch: rear
bumper" and "scratch: rear door" stay different marks, because
merging them would invent condition the records do not prove.

No-invention rule, same discipline as the seat sentinel and the
AP sentinel: a field the input leaves blank stays None or empty
on the record. Analysis never fills a gap with an assumed value:
a missing odometer reading means the kilometre line is not
computed, never that the car drove zero kilometres.
"""

from __future__ import annotations

import csv
import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

RENTAL_COLUMNS = [
    "operator", "rental_id", "car_id", "location_out",
    "location_in", "renter_ref", "start_date", "end_date",
    "status", "km_included", "odo_out", "odo_in", "fuel_out",
    "fuel_in", "damage_out", "damage_in",
]

CHARGE_COLUMNS = [
    "operator", "charge_id", "car_id", "charge_type", "amount",
    "incurred_date", "received_date",
]

DOCUMENT_COLUMNS = ["operator", "car_id", "item", "expiry_date"]


def _clean(value: str | None) -> str:
    return (value or "").strip()


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _number_or_none(value: str | None) -> float | None:
    raw = _clean(value).replace("$", "").replace(",", "")
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _money_or_none(value: str | None) -> float | None:
    number = _number_or_none(value)
    return round(number, 2) if number is not None else None


def _date_or_none(value: str | None) -> date | None:
    raw = _clean(value)
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def normalize_mark(mark: str) -> str:
    """Canonical damage-mark key: case, accents and spacing
    removed, so the same mark written two ways at the counter
    still matches itself."""
    text = _strip_accents(_clean(mark).lower())
    return re.sub(r"\s+", " ", text)


def parse_marks(raw: str | None) -> list[tuple[str, str]]:
    """Split a damage cell into (display, key) pairs, in the order
    written, duplicates removed. Display keeps the counter's own
    wording; the key is what comparison uses."""
    marks: list[tuple[str, str]] = []
    seen: set[str] = set()
    for part in (_clean(raw) or "").split(";"):
        display = part.strip()
        if not display:
            continue
        key = normalize_mark(display)
        if key in seen:
            continue
        seen.add(key)
        marks.append((display, key))
    return marks


@dataclass
class Rental:
    operator: str
    rental_id: str
    car_id: str
    source_row: int  # 1-based data row in the source file
    location_out: str = ""
    location_in: str = ""
    renter_ref: str = ""
    start_date: date | None = None
    end_date: date | None = None
    status: str = ""  # "closed" once settled; anything else is open
    km_included: float | None = None
    odo_out: float | None = None
    odo_in: float | None = None
    fuel_out: float | None = None
    fuel_in: float | None = None
    damage_out: list[tuple[str, str]] = field(default_factory=list)
    damage_in: list[tuple[str, str]] = field(default_factory=list)

    @property
    def is_closed(self) -> bool:
        return self.status == "closed"

    @property
    def days(self) -> int | None:
        """Rental length in days, both dates counted. None when
        either date is missing from the input."""
        if self.start_date is None or self.end_date is None:
            return None
        span = (self.end_date - self.start_date).days + 1
        return span if span > 0 else None

    def new_damage(self) -> list[str]:
        """Display forms of the marks present on return that were
        not recorded at departure, in return-record order."""
        out_keys = {key for _, key in self.damage_out}
        return [display for display, key in self.damage_in
                if key not in out_keys]


@dataclass
class Charge:
    operator: str
    charge_id: str
    car_id: str
    source_row: int
    charge_type: str = ""
    amount: float | None = None
    incurred_date: date | None = None
    received_date: date | None = None


@dataclass
class DocumentItem:
    operator: str
    car_id: str
    item: str
    source_row: int
    expiry_date: date | None = None


@dataclass
class RateCard:
    per_km_rate: float | None = None  # dollars per excess kilometre
    fuel_unit_price: float | None = None  # dollars per fuel unit


def rental_from_row(row: dict, source_row: int) -> Rental:
    return Rental(
        operator=_clean(row.get("operator")),
        rental_id=_clean(row.get("rental_id")),
        car_id=_clean(row.get("car_id")),
        source_row=source_row,
        location_out=_clean(row.get("location_out")),
        location_in=_clean(row.get("location_in")),
        renter_ref=_clean(row.get("renter_ref")),
        start_date=_date_or_none(row.get("start_date")),
        end_date=_date_or_none(row.get("end_date")),
        status=_clean(row.get("status")).lower(),
        km_included=_number_or_none(row.get("km_included")),
        odo_out=_number_or_none(row.get("odo_out")),
        odo_in=_number_or_none(row.get("odo_in")),
        fuel_out=_number_or_none(row.get("fuel_out")),
        fuel_in=_number_or_none(row.get("fuel_in")),
        damage_out=parse_marks(row.get("damage_out")),
        damage_in=parse_marks(row.get("damage_in")),
    )


def charge_from_row(row: dict, source_row: int) -> Charge:
    return Charge(
        operator=_clean(row.get("operator")),
        charge_id=_clean(row.get("charge_id")),
        car_id=_clean(row.get("car_id")),
        source_row=source_row,
        charge_type=_clean(row.get("charge_type")).lower(),
        amount=_money_or_none(row.get("amount")),
        incurred_date=_date_or_none(row.get("incurred_date")),
        received_date=_date_or_none(row.get("received_date")),
    )


def document_from_row(row: dict, source_row: int) -> DocumentItem:
    return DocumentItem(
        operator=_clean(row.get("operator")),
        car_id=_clean(row.get("car_id")),
        item=_clean(row.get("item")).lower(),
        source_row=source_row,
        expiry_date=_date_or_none(row.get("expiry_date")),
    )


def _load_csv(path: Path, required: list[str], factory):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in required
                   if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(
                f"{path.name}: missing required column(s): "
                f"{', '.join(missing)}")
        return [factory(row, i + 1)
                for i, row in enumerate(reader) if any(row.values())]


def load_rentals(path: Path) -> list[Rental]:
    return _load_csv(path, RENTAL_COLUMNS, rental_from_row)


def load_charges(path: Path) -> list[Charge]:
    return _load_csv(path, CHARGE_COLUMNS, charge_from_row)


def load_documents(path: Path) -> list[DocumentItem]:
    return _load_csv(path, DOCUMENT_COLUMNS, document_from_row)


def load_rate_card(path: Path) -> RateCard:
    """Rate card from a JSON object or a key,value CSV. A rate the
    file does not state stays None, and the matching close line is
    then not computed rather than priced at an assumed rate."""
    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return RateCard(
            per_km_rate=_number_or_none(str(data.get("per_km_rate", ""))),
            fuel_unit_price=_number_or_none(
                str(data.get("fuel_unit_price", ""))),
        )
    rates: dict[str, float | None] = {}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.reader(fh):
            if len(row) >= 2 and _clean(row[0]):
                rates[_clean(row[0]).lower()] = _number_or_none(row[1])
    return RateCard(per_km_rate=rates.get("per_km_rate"),
                    fuel_unit_price=rates.get("fuel_unit_price"))
