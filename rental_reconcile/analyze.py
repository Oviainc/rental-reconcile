"""Reconciliation engine: rentals, charges, documents and a rate
card in, closes, damage files, charge matches, fleet use and
currency flags out.

Close computation (closed rentals only):
  kilometres driven = odo_in - odo_out, when both readings are
      present and the return reading is not below the departure
      reading. Excess kilometres = driven - km_included, floored
      at zero, priced at the rate card's per_km_rate. When the
      agreement states no included kilometres, or a reading is
      missing, or the rate is missing, the kilometre line is not
      computed and the register says so; it is never read as zero
      dollars owed or zero kilometres driven.
  fuel difference = fuel_out - fuel_in, floored at zero (a car
      returned fuller than it left is never credited), priced at
      the rate card's fuel_unit_price. Missing readings or a
      missing rate leave the line uncomputed.
  close total = the computed lines added. These are the dollars a
      manual counter workflow bills late or never: the readings
      sit on the agreement either way; the register does the
      arithmetic on every close.

Damage files: a closed or open rental whose return marks contain
a mark the departure record does not hold opens one damage file
listing exactly those new marks, in the return record's own
wording. Marks recorded at departure and absent on return open
nothing. A human inspects every damage file; the engine assembles
the file from the two records and decides nothing about liability
or cost.

Charge matching: a charge matches a rental when the car is the
same and the incurred date falls inside the rental period, start
and end dates both counted. The received date never takes part:
a toll that arrives six weeks late still belongs to the rental
that incurred it. When two rentals of the same car both cover the
date (overlapping records in the input), the earlier-starting
rental takes the charge and the register notes the overlap; a
charge is matched to at most one rental. A charge no rental
covers is listed unmatched, never force-matched to the nearest
rental, because a wrong attribution bills the wrong renter.

Fleet use: the observation window runs from the earliest rental
start to the latest rental end (or start, for cars still out) in
the operator's book. Every car seen in the rentals or the
documents is available for the whole window: available days are
the window length, rented days are the summed lengths of that
car's dated rentals, idle days are the difference, floored at
zero when overlapping rentals overfill the window. A car's idle
days are counted at the location where it last returned, or,
for a car that has never returned, at the location of its
earliest departure.

Document currency: each document item is compared with the
register date. An expiry before the register date is expired;
an expiry on the register date or within CURRENCY_WINDOW_DAYS
after it is expiring. Anything further out is current and is
not flagged.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .model import Charge, DocumentItem, RateCard, Rental

CURRENCY_WINDOW_DAYS = 30  # expiring means inside this many days


@dataclass
class Close:
    rental: Rental
    km_driven: float | None = None
    excess_km: float | None = None
    km_dollars: float | None = None
    fuel_short: float | None = None  # units returned below departure
    fuel_dollars: float | None = None
    not_computed: list[str] = field(default_factory=list)

    @property
    def total_dollars(self) -> float:
        parts = [d for d in (self.km_dollars, self.fuel_dollars)
                 if d is not None]
        return round(sum(parts), 2)


@dataclass
class DamageFile:
    rental: Rental
    new_marks: list[str]  # display wording from the return record


@dataclass
class ChargeMatch:
    charge: Charge
    rental: Rental | None  # None means unmatched, listed as such
    overlap: bool = False  # more than one rental covered the date


@dataclass
class CarUse:
    car_id: str
    location: str  # where the car's idle days are counted
    rented_days: int = 0
    available_days: int = 0

    @property
    def idle_days(self) -> int:
        return max(0, self.available_days - self.rented_days)


@dataclass
class CurrencyFlag:
    document: DocumentItem
    state: str  # "expired" or "expiring"
    days_left: int  # negative once expired


@dataclass
class OperatorReport:
    operator: str
    rentals: list[Rental]
    charges: list[Charge]
    documents: list[DocumentItem]
    rate_card: RateCard
    closes: list[Close] = field(default_factory=list)
    damage_files: list[DamageFile] = field(default_factory=list)
    matches: list[ChargeMatch] = field(default_factory=list)
    car_use: list[CarUse] = field(default_factory=list)
    currency_flags: list[CurrencyFlag] = field(default_factory=list)
    window: tuple[date, date] | None = None

    def closed_rentals(self) -> list[Rental]:
        return [r for r in self.rentals if r.is_closed]

    def open_rentals(self) -> list[Rental]:
        return [r for r in self.rentals if not r.is_closed]

    def damaged_rental_ids(self) -> set[int]:
        return {id(f.rental) for f in self.damage_files}

    def closed_clean(self) -> list[Close]:
        """Closed rentals with no damage file and nothing billed
        at close: the return matched the agreement exactly."""
        damaged = self.damaged_rental_ids()
        return [c for c in self.closes
                if id(c.rental) not in damaged
                and c.total_dollars == 0]

    def close_dollars(self) -> tuple[float, float, float]:
        """(total, kilometre part, fuel part) billed at close."""
        km = round(sum(c.km_dollars for c in self.closes
                       if c.km_dollars is not None), 2)
        fuel = round(sum(c.fuel_dollars for c in self.closes
                         if c.fuel_dollars is not None), 2)
        return round(km + fuel, 2), km, fuel

    def matched(self) -> list[ChargeMatch]:
        return [m for m in self.matches if m.rental is not None]

    def unmatched(self) -> list[ChargeMatch]:
        return [m for m in self.matches if m.rental is None]

    @staticmethod
    def _dollars(matches: list[ChargeMatch]) -> float:
        return round(sum(m.charge.amount for m in matches
                         if m.charge.amount is not None), 2)

    def matched_dollars(self) -> float:
        return self._dollars(self.matched())

    def unmatched_dollars(self) -> float:
        return self._dollars(self.unmatched())

    def idle_by_location(self) -> list[tuple[str, int]]:
        totals: dict[str, int] = {}
        for use in self.car_use:
            totals[use.location] = totals.get(use.location, 0) \
                + use.idle_days
        return sorted(totals.items())

    def total_idle_days(self) -> int:
        return sum(use.idle_days for use in self.car_use)


def compute_close(rental: Rental, rate_card: RateCard) -> Close:
    close = Close(rental=rental)
    if rental.odo_out is not None and rental.odo_in is not None \
            and rental.odo_in >= rental.odo_out:
        close.km_driven = rental.odo_in - rental.odo_out
        if rental.km_included is None:
            close.not_computed.append(
                "kilometres: the agreement states no included "
                "kilometres in the input")
        elif rate_card.per_km_rate is None:
            close.not_computed.append(
                "kilometres: the rate card states no per-kilometre "
                "rate")
        else:
            close.excess_km = max(
                0.0, close.km_driven - rental.km_included)
            close.km_dollars = round(
                close.excess_km * rate_card.per_km_rate, 2)
    else:
        close.not_computed.append(
            "kilometres: an odometer reading is missing or the "
            "return reading is below the departure reading")
    if rental.fuel_out is not None and rental.fuel_in is not None:
        if rate_card.fuel_unit_price is None:
            close.not_computed.append(
                "fuel: the rate card states no fuel unit price")
        else:
            close.fuel_short = max(
                0.0, rental.fuel_out - rental.fuel_in)
            close.fuel_dollars = round(
                close.fuel_short * rate_card.fuel_unit_price, 2)
    else:
        close.not_computed.append(
            "fuel: a fuel or charge-level reading is missing")
    return close


def match_charges(rentals: list[Rental],
                  charges: list[Charge]) -> list[ChargeMatch]:
    by_car: dict[str, list[Rental]] = {}
    for rental in rentals:
        by_car.setdefault(rental.car_id, []).append(rental)
    matches = []
    for charge in charges:
        covering = []
        if charge.incurred_date is not None:
            for rental in by_car.get(charge.car_id, []):
                if rental.start_date is None:
                    continue
                last = rental.end_date or rental.start_date
                if rental.start_date <= charge.incurred_date <= last:
                    covering.append(rental)
        covering.sort(key=lambda r: (r.start_date or date.min,
                                     r.source_row))
        if covering:
            matches.append(ChargeMatch(charge=charge,
                                       rental=covering[0],
                                       overlap=len(covering) > 1))
        else:
            matches.append(ChargeMatch(charge=charge, rental=None))
    return matches


def fleet_use(rentals: list[Rental],
              documents: list[DocumentItem]
              ) -> tuple[list[CarUse], tuple[date, date] | None]:
    starts = [r.start_date for r in rentals if r.start_date]
    ends = [r.end_date or r.start_date for r in rentals
            if r.start_date]
    if not starts:
        return [], None
    window = (min(starts), max(ends))
    available = (window[1] - window[0]).days + 1

    car_ids = sorted({r.car_id for r in rentals}
                     | {d.car_id for d in documents})
    uses = []
    for car_id in car_ids:
        own = [r for r in rentals if r.car_id == car_id]
        rented = sum(r.days for r in own if r.days is not None)
        returned = [r for r in own if r.location_in
                    and r.end_date is not None]
        if returned:
            latest = max(returned,
                         key=lambda r: (r.end_date, r.source_row))
            location = latest.location_in
        elif own:
            earliest = min(own, key=lambda r: (r.start_date or date.max,
                                               r.source_row))
            location = earliest.location_out
        else:
            location = ""
        uses.append(CarUse(car_id=car_id, location=location,
                           rented_days=rented,
                           available_days=available))
    return uses, window


def currency_flags(documents: list[DocumentItem],
                   today: date) -> list[CurrencyFlag]:
    flags = []
    for document in documents:
        if document.expiry_date is None:
            continue
        days_left = (document.expiry_date - today).days
        if days_left < 0:
            flags.append(CurrencyFlag(document, "expired", days_left))
        elif days_left <= CURRENCY_WINDOW_DAYS:
            flags.append(CurrencyFlag(document, "expiring", days_left))
    flags.sort(key=lambda f: (f.days_left, f.document.car_id,
                              f.document.item))
    return flags


def analyze_operator(operator: str, rentals: list[Rental],
                     charges: list[Charge],
                     documents: list[DocumentItem],
                     rate_card: RateCard,
                     today: date) -> OperatorReport:
    report = OperatorReport(operator=operator, rentals=list(rentals),
                            charges=list(charges),
                            documents=list(documents),
                            rate_card=rate_card)
    report.closes = [compute_close(r, rate_card)
                     for r in report.closed_rentals()]
    for rental in report.rentals:
        marks = rental.new_damage()
        if marks:
            report.damage_files.append(
                DamageFile(rental=rental, new_marks=marks))
    report.matches = match_charges(report.rentals, report.charges)
    report.car_use, report.window = fleet_use(report.rentals,
                                              report.documents)
    report.currency_flags = currency_flags(report.documents, today)
    return report
