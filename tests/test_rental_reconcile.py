import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rental_reconcile.analyze import (analyze_operator, compute_close,
                                      currency_flags, fleet_use,
                                      match_charges)
from rental_reconcile.model import (Charge, DocumentItem, RateCard,
                                    Rental, load_rate_card,
                                    load_rentals, normalize_mark,
                                    parse_marks)
from rental_reconcile.report import register_dict

TODAY = date(2026, 12, 13)
SAMPLES = Path(__file__).resolve().parent.parent / "samples"
CARD = RateCard(per_km_rate=0.30, fuel_unit_price=2.00)

_row = [0]


def rental(**overrides) -> Rental:
    _row[0] += 1
    base = dict(operator="Op", rental_id=f"R-{_row[0]}", car_id="C-1",
                source_row=_row[0], location_out="Depot",
                location_in="Depot", renter_ref="REN-1",
                start_date=date(2026, 12, 1),
                end_date=date(2026, 12, 3), status="closed",
                km_included=600.0, odo_out=10000.0, odo_in=10500.0,
                fuel_out=50.0, fuel_in=50.0, damage_out=[],
                damage_in=[])
    base.update(overrides)
    return Rental(**base)


def charge(**overrides) -> Charge:
    _row[0] += 1
    base = dict(operator="Op", charge_id=f"CH-{_row[0]}",
                car_id="C-1", source_row=_row[0],
                charge_type="toll", amount=10.00,
                incurred_date=date(2026, 12, 2),
                received_date=date(2026, 12, 20))
    base.update(overrides)
    return Charge(**base)


def document(**overrides) -> DocumentItem:
    _row[0] += 1
    base = dict(operator="Op", car_id="C-1", item="inspection",
                source_row=_row[0], expiry_date=date(2027, 6, 30))
    base.update(overrides)
    return DocumentItem(**base)


def marks(text):
    return parse_marks(text)


class TestCloseMath(unittest.TestCase):

    def test_excess_kilometres_priced_on_rate_card(self):
        close = compute_close(rental(odo_in=10700.0), CARD)
        self.assertEqual(close.km_driven, 700.0)
        self.assertEqual(close.excess_km, 100.0)
        self.assertEqual(close.km_dollars, 30.00)

    def test_under_included_kilometres_bills_zero(self):
        close = compute_close(rental(), CARD)  # 500 of 600 included
        self.assertEqual(close.excess_km, 0.0)
        self.assertEqual(close.km_dollars, 0.00)
        self.assertEqual(close.total_dollars, 0.00)

    def test_exactly_included_kilometres_bills_zero(self):
        close = compute_close(rental(odo_in=10600.0), CARD)
        self.assertEqual(close.excess_km, 0.0)
        self.assertEqual(close.km_dollars, 0.00)

    def test_fuel_shortfall_priced_on_rate_card(self):
        close = compute_close(rental(fuel_in=32.0), CARD)
        self.assertEqual(close.fuel_short, 18.0)
        self.assertEqual(close.fuel_dollars, 36.00)

    def test_returned_fuller_bills_zero_never_a_credit(self):
        close = compute_close(rental(fuel_in=58.0), CARD)
        self.assertEqual(close.fuel_short, 0.0)
        self.assertEqual(close.fuel_dollars, 0.00)

    def test_close_total_combines_both_lines(self):
        close = compute_close(
            rental(odo_in=10700.0, fuel_in=32.0), CARD)
        self.assertEqual(close.total_dollars, 66.00)

    def test_missing_odometer_leaves_kilometres_uncomputed(self):
        close = compute_close(rental(odo_in=None), CARD)
        self.assertIsNone(close.km_driven)
        self.assertIsNone(close.km_dollars)
        self.assertTrue(any("kilometres" in n
                            for n in close.not_computed))
        # the fuel line still computes on its own readings
        self.assertEqual(close.fuel_dollars, 0.00)

    def test_no_included_kilometres_leaves_line_uncomputed(self):
        close = compute_close(rental(km_included=None), CARD)
        self.assertEqual(close.km_driven, 500.0)
        self.assertIsNone(close.km_dollars)

    def test_missing_rate_leaves_lines_uncomputed(self):
        close = compute_close(rental(fuel_in=30.0),
                              RateCard(per_km_rate=None,
                                       fuel_unit_price=None))
        self.assertIsNone(close.km_dollars)
        self.assertIsNone(close.fuel_dollars)
        self.assertEqual(close.total_dollars, 0.00)
        self.assertEqual(len(close.not_computed), 2)

    def test_return_reading_below_departure_is_not_computed(self):
        close = compute_close(rental(odo_in=9000.0), CARD)
        self.assertIsNone(close.km_driven)
        self.assertIsNone(close.km_dollars)

    def test_open_rental_gets_no_close(self):
        report = analyze_operator(
            "Op", [rental(status="open", end_date=None)], [], [],
            CARD, TODAY)
        self.assertEqual(report.closes, [])
        self.assertEqual(len(report.open_rentals()), 1)


class TestDamageFiles(unittest.TestCase):

    def test_new_mark_on_return_opens_a_file(self):
        report = analyze_operator(
            "Op", [rental(damage_in=marks("scratch: rear bumper"))],
            [], [], CARD, TODAY)
        self.assertEqual(len(report.damage_files), 1)
        self.assertEqual(report.damage_files[0].new_marks,
                         ["scratch: rear bumper"])

    def test_same_marks_open_nothing(self):
        both = marks("chip: windshield")
        report = analyze_operator(
            "Op", [rental(damage_out=both, damage_in=both)], [], [],
            CARD, TODAY)
        self.assertEqual(report.damage_files, [])

    def test_mark_gone_on_return_opens_nothing(self):
        report = analyze_operator(
            "Op", [rental(damage_out=marks("dent: left door"),
                          damage_in=[])], [], [], CARD, TODAY)
        self.assertEqual(report.damage_files, [])

    def test_case_and_spacing_variants_are_the_same_mark(self):
        report = analyze_operator(
            "Op", [rental(damage_out=marks("Scratch:  Rear Bumper"),
                          damage_in=marks("scratch: rear bumper"))],
            [], [], CARD, TODAY)
        self.assertEqual(report.damage_files, [])

    def test_only_the_new_marks_are_listed(self):
        report = analyze_operator(
            "Op", [rental(
                damage_out=marks("chip: windshield"),
                damage_in=marks("chip: windshield; dent: rear door; "
                                "scratch: mirror"))],
            [], [], CARD, TODAY)
        self.assertEqual(len(report.damage_files), 1)
        self.assertEqual(report.damage_files[0].new_marks,
                         ["dent: rear door", "scratch: mirror"])

    def test_damaged_rental_is_not_closed_clean(self):
        report = analyze_operator(
            "Op", [rental(damage_in=marks("dent: rear door"))],
            [], [], CARD, TODAY)
        self.assertEqual(report.closed_clean(), [])


class TestChargeMatching(unittest.TestCase):

    def test_charge_inside_the_period_matches(self):
        car_rental = rental()
        result = match_charges([car_rental], [charge()])
        self.assertIs(result[0].rental, car_rental)
        self.assertFalse(result[0].overlap)

    def test_boundary_dates_match(self):
        car_rental = rental()
        first = match_charges(
            [car_rental], [charge(incurred_date=date(2026, 12, 1))])
        last = match_charges(
            [car_rental], [charge(incurred_date=date(2026, 12, 3))])
        self.assertIsNotNone(first[0].rental)
        self.assertIsNotNone(last[0].rental)

    def test_charge_before_the_period_is_unmatched(self):
        result = match_charges(
            [rental()], [charge(incurred_date=date(2026, 11, 30))])
        self.assertIsNone(result[0].rental)

    def test_charge_after_the_period_is_unmatched(self):
        result = match_charges(
            [rental()], [charge(incurred_date=date(2026, 12, 4))])
        self.assertIsNone(result[0].rental)

    def test_charge_for_another_car_is_unmatched(self):
        result = match_charges([rental()], [charge(car_id="C-2")])
        self.assertIsNone(result[0].rental)

    def test_received_date_never_takes_part(self):
        # incurred inside the period, received long after: matched
        late = charge(received_date=date(2027, 3, 1))
        result = match_charges([rental()], [late])
        self.assertIsNotNone(result[0].rental)
        # received inside the period, incurred outside: unmatched
        early = charge(incurred_date=date(2026, 11, 20),
                       received_date=date(2026, 12, 2))
        result = match_charges([rental()], [early])
        self.assertIsNone(result[0].rental)

    def test_charge_without_incurred_date_is_unmatched(self):
        result = match_charges([rental()],
                               [charge(incurred_date=None)])
        self.assertIsNone(result[0].rental)

    def test_overlap_goes_to_the_earlier_rental_and_is_noted(self):
        early = rental(start_date=date(2026, 12, 1),
                       end_date=date(2026, 12, 5))
        later = rental(start_date=date(2026, 12, 3),
                       end_date=date(2026, 12, 8))
        result = match_charges([later, early],
                               [charge(incurred_date=date(2026, 12, 4))])
        self.assertIs(result[0].rental, early)
        self.assertTrue(result[0].overlap)


class TestFleetUse(unittest.TestCase):

    def test_rented_and_idle_days_per_car(self):
        rentals = [
            rental(start_date=date(2026, 12, 1),
                   end_date=date(2026, 12, 3)),      # 3 days
            rental(start_date=date(2026, 12, 5),
                   end_date=date(2026, 12, 6)),      # 2 days
            rental(car_id="C-2", start_date=date(2026, 12, 2),
                   end_date=date(2026, 12, 9),
                   location_out="Depot B", location_in="Depot B"),
        ]
        uses, window = fleet_use(rentals, [])
        self.assertEqual(window, (date(2026, 12, 1),
                                  date(2026, 12, 9)))
        by_car = {u.car_id: u for u in uses}
        self.assertEqual(by_car["C-1"].rented_days, 5)
        self.assertEqual(by_car["C-1"].available_days, 9)
        self.assertEqual(by_car["C-1"].idle_days, 4)
        self.assertEqual(by_car["C-2"].rented_days, 8)
        self.assertEqual(by_car["C-2"].idle_days, 1)

    def test_idle_days_group_by_last_return_location(self):
        rentals = [
            rental(location_out="North", location_in="South",
                   start_date=date(2026, 12, 1),
                   end_date=date(2026, 12, 2)),
            rental(car_id="C-2", location_out="South",
                   location_in="South",
                   start_date=date(2026, 12, 1),
                   end_date=date(2026, 12, 9)),
        ]
        report = analyze_operator("Op", rentals, [], [], CARD, TODAY)
        self.assertEqual(dict(report.idle_by_location()),
                         {"South": 7 + 0})

    def test_car_known_only_from_documents_is_counted(self):
        uses, _ = fleet_use([rental()], [document(car_id="C-9")])
        by_car = {u.car_id: u for u in uses}
        self.assertEqual(by_car["C-9"].rented_days, 0)
        self.assertEqual(by_car["C-9"].idle_days,
                         by_car["C-9"].available_days)


class TestCurrencyFlags(unittest.TestCase):

    def test_expired_document_is_flagged_expired(self):
        flags = currency_flags(
            [document(expiry_date=date(2026, 12, 1))], TODAY)
        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0].state, "expired")
        self.assertEqual(flags[0].days_left, -12)

    def test_expiry_today_is_expiring_not_expired(self):
        flags = currency_flags([document(expiry_date=TODAY)], TODAY)
        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0].state, "expiring")
        self.assertEqual(flags[0].days_left, 0)

    def test_expiry_at_the_window_edge_is_flagged(self):
        flags = currency_flags(
            [document(expiry_date=date(2027, 1, 12))], TODAY)
        self.assertEqual(len(flags), 1)  # exactly 30 days left
        self.assertEqual(flags[0].state, "expiring")

    def test_expiry_beyond_the_window_is_not_flagged(self):
        flags = currency_flags(
            [document(expiry_date=date(2027, 1, 13))], TODAY)
        self.assertEqual(flags, [])  # 31 days left

    def test_document_without_expiry_is_not_flagged(self):
        flags = currency_flags([document(expiry_date=None)], TODAY)
        self.assertEqual(flags, [])


class TestCleanFleet(unittest.TestCase):

    def test_clean_fleet_produces_zero_findings(self):
        rentals = [
            rental(damage_out=marks("chip: windshield"),
                   damage_in=marks("chip: windshield")),
            rental(car_id="C-2", start_date=date(2026, 12, 5),
                   end_date=date(2026, 12, 6),
                   odo_out=20000.0, odo_in=20300.0),
        ]
        charges = [charge(incurred_date=date(2026, 12, 2)),
                   charge(car_id="C-2",
                          incurred_date=date(2026, 12, 5))]
        documents = [document(),
                     document(car_id="C-2", item="registration")]
        report = analyze_operator("Op", rentals, charges, documents,
                                  CARD, TODAY)
        self.assertEqual(report.damage_files, [])
        self.assertEqual(report.unmatched(), [])
        self.assertEqual(len(report.matched()), 2)
        self.assertEqual(report.close_dollars(), (0.00, 0.00, 0.00))
        self.assertEqual(report.currency_flags, [])
        self.assertEqual(len(report.closed_clean()), 2)


class TestLoaders(unittest.TestCase):

    def test_missing_column_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.csv"
            bad.write_text("operator,rental_id\nOp,R-1\n",
                           encoding="utf-8")
            with self.assertRaises(ValueError):
                load_rentals(bad)

    def test_rate_card_json(self):
        card = load_rate_card(SAMPLES / "rate-card.json")
        self.assertEqual(card.per_km_rate, 0.30)
        self.assertEqual(card.fuel_unit_price, 2.00)

    def test_rate_card_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rates.csv"
            path.write_text("per_km_rate,0.25\nfuel_unit_price,1.90\n",
                            encoding="utf-8")
            card = load_rate_card(path)
            self.assertEqual(card.per_km_rate, 0.25)
            self.assertEqual(card.fuel_unit_price, 1.90)

    def test_mark_normalisation_and_parsing(self):
        self.assertEqual(normalize_mark("  Scratch:  Réar "),
                         "scratch: rear")
        parsed = parse_marks("dent: door; dent: door; ; scratch: mirror")
        self.assertEqual([d for d, _ in parsed],
                         ["dent: door", "scratch: mirror"])
        self.assertEqual(parse_marks(""), [])
        self.assertEqual(parse_marks(None), [])


class TestSampleDemo(unittest.TestCase):
    """The shipped fictional demo, checked end to end so the
    README figures and the register can never drift apart."""

    def _report(self):
        from rental_reconcile.model import (load_charges,
                                            load_documents,
                                            load_rentals)
        rentals = load_rentals(SAMPLES / "rentals-sample.csv")
        charges = load_charges(SAMPLES / "charges-sample.csv")
        documents = load_documents(SAMPLES / "documents-sample.csv")
        card = load_rate_card(SAMPLES / "rate-card.json")
        return analyze_operator("Location Boreale", rentals, charges,
                                documents, card, TODAY)

    def test_demo_headline_numbers(self):
        report = self._report()
        self.assertEqual(len(report.rentals), 6)
        self.assertEqual(len(report.closed_rentals()), 5)
        self.assertEqual(len(report.closed_clean()), 4)
        self.assertEqual(len(report.damage_files), 1)
        self.assertEqual(len(report.matched()), 3)
        self.assertEqual(report.matched_dollars(), 103.75)
        self.assertEqual(len(report.unmatched()), 2)
        self.assertEqual(report.unmatched_dollars(), 33.75)
        self.assertEqual(report.close_dollars(), (66.00, 30.00, 36.00))
        self.assertEqual(report.total_idle_days(), 41)
        self.assertEqual(dict(report.idle_by_location()),
                         {"Montreal Airport": 19, "Quebec City": 22})
        states = sorted(f.state for f in report.currency_flags)
        self.assertEqual(states, ["expired", "expiring"])

    def test_demo_register_json_carries_the_same_numbers(self):
        data = register_dict(self._report(), TODAY)
        self.assertEqual(data["rentals_closed_clean"], 4)
        self.assertEqual(data["close_dollars"]["total"], 66.00)
        self.assertEqual(data["charges_matched"]["dollars"], 103.75)
        self.assertEqual(data["idle_days_total"], 41)


if __name__ == "__main__":
    unittest.main()
