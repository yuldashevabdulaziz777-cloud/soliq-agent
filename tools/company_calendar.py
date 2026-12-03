"""Show published changes relevant to the saved company profile."""
import argparse
from datetime import date, timedelta
import json
from pathlib import Path

from soliq import outlook, portal_scenarios, upcoming
from tools.calculate import CASES, read_object
from tools.import_lexuz import today


def company_calendar(profile, as_of, through):
    if through < as_of:
        raise ValueError("Kalendar yakuni kuzatuv sanasidan oldin bo‘lmasligi kerak.")
    cases = []
    if profile.get("legal_entity") is True:
        cases.append("property")
    if profile.get("vat_registered") is True:
        cases.append("vat")
    if profile.get("tax_regime") in {"turnover", "profit"}:
        cases.append(profile["tax_regime"])
    if profile.get("reporting_standard") == "BHMS":
        cases.append("depreciation")
    # Explicit subscriptions also let the company plan changes to its tax regime.
    if profile.get("has_employees") is True:
        cases.extend(("income", "social", "leave"))
    extra = profile.get("watch", [])
    if not isinstance(extra, list) or any(not isinstance(entry, str) or entry not in CASES for entry in extra):
        raise ValueError("watch maydonida faqat tanilgan hisob turlari ro‘yxati bo‘lishi mumkin.")
    cases = list(dict.fromkeys([*cases, *extra]))
    if not cases and profile.get("reporting_standard") not in {"BHMS", "MHXS", "MHMS"}:
        raise ValueError("Korxona profili yoki watch ro‘yxatida kamida bitta yo‘nalishni belgilang.")
    events, projects, sources = {}, {}, {}
    for kind in cases:
        source, sections, _, question = CASES[kind]
        report = upcoming(source, as_of, set(sections), horizon=through)
        sources[kind] = {key: report[key] for key in ("checked_on", "editions_missing")}
        for event in report["changes"]:
            keep_event(events, event, kind, source)
        for draft in portal_scenarios(question, as_of, "all")["matches"]:
            projects[draft["url"]] = draft
    queries = []
    if profile.get("reporting_standard") in {"BHMS", "MHMS", "MHXS"}:
        queries.append(("reporting", "moliyaviy hisobot va hisob siyosati"))
    region = profile.get("region")
    if isinstance(region, str) and region.strip():
        queries.append(("region", f"{region} mol-mulk solig‘i"))
    for group, question in queries:
        report = outlook(question, as_of, as_of, through)
        sources[group] = report["source_coverage"]
        for event in report["published_changes"]:
            keep_event(events, event, group, event["source_id"])
        for draft in report["portal_projects"]["matches"]:
            projects[draft["url"]] = draft
    return {"as_of": as_of.isoformat(), "through": through.isoformat(), "watched_cases": cases,
            "published_events": sorted(events.values(), key=lambda row: row["effective_on"]),
            "draft_candidates": list(projects.values()), "source_coverage": sources,
            "regional_scope": "Hudud bo‘yicha portaldagi nomzodlar qidiriladi. Katalogdan tashqaridagi mahalliy hujjatlar alohida tekshiriladi."}


def keep_event(events, event, group, source):
    key = (source, event["effective_on"], event.get("reference"), event["status"])
    row = events.setdefault(key, {**event, "source_id": source, "watch_reasons": []})
    if group not in row["watch_reasons"]:
        row["watch_reasons"].append(group)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, default=Path("private/company.json"))
    parser.add_argument("--as-of", type=date.fromisoformat, default=today())
    parser.add_argument("--through", type=date.fromisoformat)
    args = parser.parse_args()
    try:
        report = company_calendar(read_object(args.profile), args.as_of, args.through or args.as_of + timedelta(days=90))
    except (ValueError, OSError) as error:
        parser.exit(1, f"Kalendar olinmadi: {error}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
