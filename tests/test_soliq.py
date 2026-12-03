from datetime import date
import unittest

from soliq import drafts, editions, search, upcoming, version_on
from tools.import_lexuz import legal_text

CHECK_DATE = date(2026, 12, 3)


class SearchTest(unittest.TestCase):
    def test_vat_rate_uses_date_specific_edition(self):
        def article_on(day):
            result = search("258-modda", day, "soliq")["results"][0]
            return result["edition"], result["passages"][0]["text"]

        old = article_on(date(2022, 12, 31))
        new = article_on(date(2023, 1, 1))
        self.assertEqual(old[0], "27.07.2022")
        self.assertIn("15 foiz", old[1])
        self.assertEqual(new[0], "01.01.2023")
        self.assertIn("12 foiz", new[1])

    def test_unavailable_edition_does_not_fall_back(self):
        result = search("QQS stavkasi", date(2021, 11, 1), "soliq")
        self.assertEqual(result["unavailable_editions"], ["Soliq kodeksi"])
        self.assertEqual(result["results"], [])

    def test_future_edition_not_used_for_an_answer(self):
        records = editions("soliq")
        self.assertEqual(version_on(records, CHECK_DATE)["edition"], "21.10.2026")
        self.assertIsNone(version_on(records, date(2026, 12, 12)))

    def test_property_calculation_retrieves_base_and_rate(self):
        results = search("Yuridik shaxsning mol-mulk solig‘i qanday hisoblanadi?", CHECK_DATE, "all")["results"]
        references = {row["reference"] for row in results}
        self.assertTrue({"412-modda", "413-modda", "415-modda"} <= references)
        self.assertTrue(all("?ONDATE=21.10.2026#-" in row["url"] for row in results))

    def test_depreciation_retrieves_all_three_sources(self):
        results = search("Amortizatsiyasi qanday hisoblanadi?", CHECK_DATE, "all")["results"]
        self.assertEqual({row["source_id"] for row in results}, {"soliq", "bhms5", "ias16"})
        ias = next(row for row in results if row["source_id"] == "ias16")
        self.assertEqual(ias["text_type"], "mazmuni")
        self.assertTrue(ias["standard_file"].endswith(".zip"))

    def test_depreciation_rates_preserve_table_rows(self):
        current = version_on(editions("soliq"), CHECK_DATE)
        article = next(unit for unit in current["sections"] if unit["id"] == "306")
        table = next(row for row in article["paragraphs"] if "Guruhlar tartib raqami | " in row["text"])
        self.assertIn("\n", table["text"])
        self.assertIn("amortizatsiya", table["text"].lower())
        self.assertEqual(legal_text("<table><tr><th>A</th><td>1</td></tr><tr><td>B</td><td>2</td></tr></table>"),
                         "A | 1\nB | 2")

    def test_published_change_includes_amending_law_and_changed_text(self):
        report = upcoming("soliq", CHECK_DATE, {"239"})
        self.assertEqual(report["editions_missing"], [])
        row = report["changes"][0]
        self.assertEqual(row["effective_on"], "2026-12-12")
        self.assertEqual(row["reference"], "239-modda")
        self.assertTrue(row["after"]["passages"])
        self.assertTrue(any("8261557" in url for url in row["amendment_links"]))
        self.assertEqual(drafts("soliq", {"239"}), [])


if __name__ == "__main__":
    unittest.main()
