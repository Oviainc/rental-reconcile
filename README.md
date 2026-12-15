# Rental Reconcile: Location Relue

![Rental Reconcile](docs/banner.svg)

A damage, charge and fleet-use reconciliation register for
independent car-rental operators (pool idea 490 in the OVIA
income-ideas programme). An operator's margin leaks in the gap
between the car that went out, the car that came back and the
charges that were actually collected: damage argued from memory,
toll and ticket charges arriving weeks after the renter has gone,
fuel and kilometre differences never billed, and cars sitting
idle at the wrong location. Rental Reconcile reads the operator's
own records and closes every rental against its own agreement.
It produces one artifact: a **dated register** (Markdown and
JSON) holding rentals closed clean, damage files opened, charges
matched and unmatched, idle days by location, document currency
flags, and the dollars billed at close that a manual counter
workflow bills late or never.

Pure Python standard library. Local only: files in, files out,
nothing is sent anywhere and no rental system is called.

## What it computes

| Area | Rule |
|---|---|
| Excess kilometres | Kilometres driven (return odometer minus departure odometer) minus the kilometres the agreement includes, floored at zero, priced at the rate card's per-kilometre rate |
| Fuel or charge level | Departure level minus return level, floored at zero (a car returned fuller is never credited), priced at the rate card's fuel unit price |
| Damage files | A return record holding a mark the departure record does not hold opens one damage file listing exactly those new marks, in the return record's own wording |
| Charge matching | A toll, ticket or parking charge matches the rental of the same car whose period (start and end dates both counted) covers the incurred date; the received date never takes part |
| Fleet use | In the observation window (earliest rental start to latest rental end), rented days are summed per car; idle days are the rest, counted at the location where the car last returned |
| Document currency | Per-car items (inspection, registration, tyres, insurance) are compared with the register date: expired, or expiring when the expiry falls on the register date or within 30 days after it |

Damage-mark comparison is deterministic and documented in
`rental_reconcile/model.py`: marks are split on ";", lowercased,
stripped of accents, and whitespace-collapsed, so the same mark
written two ways at the counter still matches itself. Marks are
never merged beyond that: "scratch: rear bumper" and "scratch:
rear door" stay different marks, because merging them would
invent condition the records do not prove.

No-invention rule: a field the input leaves blank stays blank on
the record. A missing odometer reading means the kilometre line
is **not computed** and the register says so; it never reads as
zero kilometres driven or zero dollars owed. A charge no rental
covers is listed unmatched and is never force-matched to the
nearest rental, because a wrong attribution bills the wrong
renter. When two rentals of one car both cover a charge's date,
the earlier-starting rental takes it and the register notes the
overlap; a charge is matched to at most one rental, so no dollar
is counted twice.

## Input formats

Four files, all formats documented field by field in
`rental_reconcile/model.py`.

**Rentals CSV** (header row required):

```
operator, rental_id, car_id, location_out, location_in,
renter_ref, start_date, end_date, status, km_included,
odo_out, odo_in, fuel_out, fuel_in, damage_out, damage_in
```

- `status`: `closed` once the car is back and the agreement is
  settled; anything else reads as still open, and open rentals
  get no close computation.
- `km_included`: total kilometres the agreement includes. Blank
  means the input states no cap, so no excess is computed.
- `fuel_out` / `fuel_in`: fuel or charge level in the car's own
  unit (litres, percent, eighths of a tank), as recorded at the
  counter; the rate card prices one unit.
- `damage_out` / `damage_in`: condition marks separated by ";",
  for example `scratch: rear bumper; dent: left front door`.
  Blank means no marks recorded.

**Charges CSV**:

```
operator, charge_id, car_id, charge_type, amount,
incurred_date, received_date
```

**Documents CSV** (optional):

```
operator, car_id, item, expiry_date
```

**Rate card**, JSON or key,value CSV:

```json
{"per_km_rate": 0.30, "fuel_unit_price": 2.00}
```

The rates are the operator's own, read from the operator's own
file. A rate the file does not state leaves the matching close
line uncomputed rather than priced at an assumed rate.

## Run

```
python -m rental_reconcile rentals.csv charges.csv \
    --rates rate-card.json --documents documents.csv \
    --out ./out --today 2026-12-13
```

`--documents` is optional; without it the register carries no
document currency section. `--today` fixes the register date and
the currency countdown (default: the real current date). Rows are
grouped by `operator`, and one register pair (`.md` and `.json`)
is written per operator.

Demo, on the fictional sample book in `samples/` (operator
"Location Boreale", rate card at $0.30 per excess kilometre and
$2.00 per fuel unit, register date 2026-12-13):

```
python -m rental_reconcile samples/rentals-sample.csv \
    samples/charges-sample.csv --rates samples/rate-card.json \
    --documents samples/documents-sample.csv \
    --out out --today 2026-12-13
```

Result: 6 rentals read, 5 closed, **4 closed clean**, 1 still
open, **1 damage file** opened, **3 charges matched ($103.75)**,
**2 unmatched ($33.75)**, **$66.00 billed at close** ($30.00
kilometres, $36.00 fuel), **41 idle days** in the 15-day window
(19 at Montreal Airport, 22 at Quebec City), and 2 document
flags (one registration expired, one tyre item expiring).

Tests: `python -m unittest discover -s tests` from this
directory. 40 tests cover close math, damage detection, charge
matching and non-matching, idle-day totals per car and per
location, currency flags at the window edges, loader validation,
a clean fleet producing zero findings, and the demo figures
above, so the README and the register can never drift apart.

## Honest limits

- **CSV input only.** Nothing connects to a rental platform, a
  reservation system or a payment processor. A live feed from an
  operator's own system is a later layer.
- **No photo comparison.** The spec's CUDA layer, comparing out
  and in photo sets across a fleet's returns to pre-flag
  condition differences, is not included. Damage detection here
  works on the written condition marks only, exactly as recorded.
- **A human inspects every damage file.** The register assembles
  the file from the two records; it decides nothing about
  liability, repair cost or what a renter owes for damage.
- **Matching is only as good as the records.** A charge incurred
  during a rental the input does not contain, or against a car
  id written differently in the two files, lands in the unmatched
  list for a human to place. That is deliberate: the register
  would rather list a charge unattributed than bill it to the
  wrong renter.
- **Fleet use is window arithmetic, not availability truth.**
  Days a car spent in cleaning, repair or a damage hold count as
  idle unless the rentals file says otherwise; the register
  totals what the records show and labels the window it used.
- Rental, pricing and fleet decisions stay with the operator,
  never with the machine.
