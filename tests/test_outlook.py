from datetime import date
from io import BytesIO
import unittest
from zipfile import ZipFile

from soliq import coverage, editions, outlook, search, upcoming, version_on
from tools.discover_lexuz import linked_documents
from tools.ifrs_annex import docx_paragraphs
from tools.project_portal import project

CHECK = date(2026, 12, 3)
TRANSITION = date(2027, 1, 1)


class OutlookTest(unittest.TestCase):
    def test_active_accounting_and_labor_sources(self):
        for question, source, reference in [
            ("Hujjatlarni saqlash 29-modda", "accounting", "29-modda"),
            ("217-modda", "labor", "217-modda"),
            ("418-modda", "civil2", "418-modda"),
        ]:
            with self.subTest(source=source):
                record = search(question, CHECK, source)["results"][0]
                self.assertEqual(record["reference"], reference)
                self.assertRegex(record["url"], r"^https://lex\.uz/docs/-\d+")

    def test_leave_question_routes_to_labor_code(self):
        result = search("Yillik mehnat ta’tili necha kun?", CHECK, "all")
        self.assertIn("labor", result["searched_sources"])
        self.assertTrue(any(row["source_id"] == "labor" for row in result["results"]))

    def test_adopted_accounting_transition_has_both_sides(self):
        result = outlook("Moliyaviy hisobot va hisob siyosati", CHECK, CHECK, TRANSITION)
        known = result["rules_at_target"]
        self.assertEqual(known["bhms1"]["status"], "kuchini yo‘qotadi")
        self.assertTrue(known["bhms1"]["amendment_links"])
        self.assertEqual(known["mhms1"]["edition"], "01.01.2027")
        self.assertEqual(known["mhms2"]["edition"], "01.01.2027")
        self.assertNotIn("mhms1", result["baseline"]["searched_sources"])

    def test_horizon_limits_published_changes(self):
        report = upcoming("mhms77", CHECK, question="NNT hisobot", horizon=TRANSITION)
        self.assertEqual(report["changes"], [])
        report = upcoming("mhms77", CHECK, question="NNT hisobot", horizon=date(2028, 1, 1))
        self.assertEqual(report["changes"][0]["effective_on"], "2028-01-01")
        self.assertIn("8379837", report["changes"][0]["url"])

    def test_future_status_alone_never_selects_active_rule(self):
        self.assertIsNone(version_on(editions("mhms2"), CHECK))
        self.assertIsNone(version_on(editions("mhms2"), TRANSITION))
        old_report = upcoming("soliq", date(2025, 1, 1))
        self.assertEqual(old_report["changes"], [])
        self.assertEqual(old_report["editions_missing"], ["2025-01-01"])

    def test_draft_has_no_effective_date_or_active_status(self):
        result = outlook("Asosiy vositalar amortizatsiyasi", CHECK, CHECK, TRANSITION)
        draft = next(row for row in result["portal_projects"]["matches"] if row["url"].endswith("/11908/37935"))
        self.assertEqual(draft["portal_status"], "DONE")
        self.assertIsNone(draft["effective_on"])
        self.assertTrue(any("22-son MHMS" in row["title"] for row in result["draft_scenarios"]))
        self.assertTrue(all(row["source_id"] != "portal_projects" for row in result["published_changes"]))

    def test_ifrs_registry_keeps_official_attachment_provenance(self):
        for query, anchor in [("IFRS 15", "-8642639"), ("IAS 16", "-8642048")]:
            record = search(query, CHECK, "ifrs_registry")["results"][0]
            self.assertEqual(record["section_id"], anchor)
            self.assertEqual(record["text_type"], "MHXS reyestri yozuvi")
            self.assertTrue(record["official_links"][0].endswith(".zip"))
        registry = version_on(editions("ifrs_registry"), CHECK)
        self.assertEqual(len(registry["sections"]), 61)

    def test_coverage_exposes_unloaded_historical_versions(self):
        rows = {record["source_id"]: record for record in coverage()}
        self.assertEqual(rows["labor"]["checked_on"], CHECK.isoformat())
        self.assertGreater(len(rows["labor"]["available_editions"]), len(rows["labor"]["indexed_editions"]))

    def test_docx_keeps_explicit_standard_paragraph_number(self):
        buffer = BytesIO()
        with ZipFile(buffer, "w") as fixture:
            fixture.writestr("word/document.xml",
                             '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                             '<w:body><w:p><w:r><w:t>55</w:t></w:r><w:r><w:t>Актив</w:t></w:r></w:p>'
                             '</w:body></w:document>')
        self.assertEqual(docx_paragraphs(buffer.getvalue()), ["55 Актив"])

    def test_lexuz_discovery_preserves_effective_date_and_link(self):
        source = """<table><tr><td><i class="status_code_y"></i></td>
        <td><a onclick="getCorrespondentList('8405084','-2931253');">Moliyaviy hisobot MHMS</a></td>
        <td>13.08.2026</td><td>01.01.2027</td></tr></table>"""
        candidate = next(linked_documents(source))
        self.assertEqual(candidate["displayed_effective_date"], "2027-01-01")
        self.assertEqual(candidate["url"], "https://lex.uz/docs/8405084")

    def test_portal_status_does_not_become_a_legal_effective_date(self):
        record = project({"projectNameUz": "Loyiha", "id": 37935, "projectId": 11908,
                          "status": "DONE", "startDate": "2026-10-26", "endDate": "2026-11-10"})
        self.assertEqual(record["url"], "https://regulation.adliya.uz/project/11908/37935")
        self.assertNotIn("effective_on", record)


if __name__ == "__main__":
    unittest.main()
