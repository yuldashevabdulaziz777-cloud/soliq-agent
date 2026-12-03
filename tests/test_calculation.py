from datetime import date
from decimal import Decimal
import unittest

from tools.calculate import CaseUnavailable, amount, calculate, rate_from_text
from tools.company_calendar import company_calendar

TODAY = date(2026, 12, 3)
COMPANY = {
    "legal_entity": True,
    "vat_registered": True,
    "reporting_standard": "BHMS",
    "tax_regime": "profit",
    "region": "Toshkent",
    "has_employees": True,
}


def run_case(kind, data, day=TODAY, target=None, profile=None, observation=TODAY):
    return calculate(kind, profile if profile is not None else COMPANY,
                     {"standard_case_confirmed": True, **data},
                     day, observation, target)


class CalculationTests(unittest.TestCase):
    def test_standard_cases_with_source_anchors(self):
        cases = [
            ("property", {"month_end_values": ["10000000"] * 12, "area_m2": "10",
                          "verified_minimum_per_m2": "3530000"}, "529500.00", "415-modda"),
            ("property", {"month_end_values": ["100000000"] * 12, "area_m2": "10",
                          "verified_minimum_per_m2": "3530000"}, "1500000.00", "413-modda"),
            ("vat", {"price": "1120000", "vat_included": True}, "120000.00", "258-modda"),
            ("vat", {"price": "1000000", "vat_included": False}, "120000.00", "258-modda"),
            ("profit", {"taxable_base": "1000000"}, "150000.00", "337-modda"),
            ("income", {"taxable_base": "1000000", "resident_employee_confirmed": True}, "120000.00", "381-modda"),
            ("social", {"taxable_base": "1000000"}, "120000.00", "405-modda"),
            ("leave", {"verified_average_daily_pay": "200000", "verified_paid_days": 18}, "3600000.00", "257-modda"),
            ("depreciation", {"cost": "20000000", "residual_value": "2000000", "life_years": 5}, "3600000.00", "39-band"),
        ]
        for kind, inputs, expected, reference in cases:
            with self.subTest(kind=kind, expected=expected):
                result = run_case(kind, inputs)
                self.assertEqual(result["amount"], expected)
                source = next(row for row in result["sources"] if row["reference"] == reference)
                self.assertRegex(source["url"], r"^https://lex\.uz/docs/-\d+.*#-\d+$")

    def test_turnover_uses_general_rate_for_the_matching_regime(self):
        result = run_case("turnover", {"taxable_base": "1000000"}, profile={**COMPANY, "tax_regime": "turnover"})
        self.assertEqual(result["amount"], "40000.00")
        self.assertEqual(result["rate_percent"], "4")

    def test_vat_rate_is_read_from_relevant_edition(self):
        data = {"price": "1000000", "vat_included": False}
        self.assertEqual(run_case("vat", data, day=date(2022, 12, 31))["amount"], "150000.00")
        self.assertEqual(run_case("vat", data, day=date(2023, 1, 1))["amount"], "120000.00")

    def test_property_uses_each_month_end_and_a_twelve_month_divisor(self):
        facts = {"month_end_values": [0] * 6 + [100000000] * 6,
                 "area_m2": 1, "verified_minimum_per_m2": 1000000}
        self.assertEqual(run_case("property", facts)["steps"]["average_annual_book_value"], "50000000.00")

    def test_zero_base_and_monetary_rounding(self):
        self.assertEqual(run_case("profit", {"taxable_base": "0"})["amount"], "0.00")
        self.assertEqual(run_case("profit", {"taxable_base": "0.10"})["amount"], "0.02")

    def test_invalid_decimals_fail_cleanly(self):
        for value in (True, None, "NaN", "Infinity", "-1", "0.000000001"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                amount(value, "taxable_base")

    def test_missing_company_and_scenario_conditions_are_rejected(self):
        cases = [
            ("vat", {"price": 100, "vat_included": True}, {**COMPANY, "vat_registered": False}),
            ("turnover", {"taxable_base": 100}, COMPANY),
            ("profit", {"taxable_base": 100, "standard_case_confirmed": False}, COMPANY),
            ("income", {"taxable_base": 100}, COMPANY),
            ("depreciation", {"cost": 100, "residual_value": 0, "life_years": 1}, {**COMPANY, "reporting_standard": "MHXS"}),
        ]
        for kind, facts, profile in cases:
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                run_case(kind, facts, profile=profile)

    def test_missing_and_invalid_operating_data_are_rejected(self):
        cases = [
            ("vat", {"price": 100}),
            ("property", {"month_end_values": [1] * 11, "area_m2": 1, "verified_minimum_per_m2": 1}),
            ("property", {"month_end_values": [1] * 12, "area_m2": 1}),
            ("depreciation", {"cost": 100, "residual_value": 101, "life_years": 1}),
            ("depreciation", {"cost": 100, "residual_value": 0, "life_years": 0}),
            ("leave", {"verified_average_daily_pay": 100, "verified_paid_days": "3.5"}),
        ]
        for kind, facts in cases:
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                run_case(kind, facts)

    def test_comparison_uses_known_future_edition_without_assuming_draft_is_law(self):
        result = run_case("profit", {"taxable_base": 1000000, "compare_same_inputs": True},
                          target=date(2026, 12, 12))
        self.assertEqual(result["comparison"]["delta"], "0.00")
        self.assertTrue(any(row["edition"] == "12.12.2026 01" for row in result["comparison"]["sources"]))

    def test_taxable_scope_change_blocks_automatic_vat_difference(self):
        result = run_case("vat", {"price": 1000000, "vat_included": False, "compare_same_inputs": True},
                          target=date(2026, 12, 12))
        self.assertNotIn("delta", result["comparison"])
        self.assertTrue(any(row.get("reference") == "239-modda" for row in result["published_changes"]))

    def test_comparison_requires_explicit_same_input_scenario(self):
        result = run_case("profit", {"taxable_base": 1000000}, target=date(2026, 12, 12))
        self.assertNotIn("delta", result["comparison"])
        self.assertIn("compare_same_inputs", result["comparison"]["reason"])

    def test_unavailable_observation_cannot_produce_a_projected_number(self):
        result = run_case("profit", {"taxable_base": 1000000, "compare_same_inputs": True},
                          observation=date(2026, 12, 4), target=date(2026, 12, 12))
        self.assertNotIn("delta", result["comparison"])

    def test_rate_parser_rejects_unrecognized_rules(self):
        with self.assertRaises(CaseUnavailable):
            rate_from_text("vat", {"paragraphs": [{"text": "10 foiz soliq"}]})
        self.assertEqual(amount("12.34", "input"), Decimal("12.34"))

    def test_company_calendar_preserves_enacted_date_and_scope(self):
        result = company_calendar(COMPANY, TODAY, date(2027, 1, 1))
        self.assertIn("leave", result["watched_cases"])
        vat = next(event for event in result["published_events"] if event.get("reference") == "239-modda")
        self.assertEqual(vat["effective_on"], "2026-12-12")
        self.assertIn("vat", vat["watch_reasons"])
        self.assertTrue(any(event["source_id"] == "mhms1" for event in result["published_events"]))


if __name__ == "__main__":
    unittest.main()
