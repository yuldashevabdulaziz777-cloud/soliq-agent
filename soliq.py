"""Search dated Uzbek tax and accounting sources."""
import argparse
from datetime import date
from difflib import SequenceMatcher
from functools import lru_cache
import gzip
import json
import re
import sqlite3
from urllib.parse import urlparse

from tools.import_lexuz import CATALOG, DATA, effective, source_url, today

NAMES = {key: record["name"] for key, record in CATALOG.items()}
NAMES["bhms5"] = "5-son BHMS"
NAMES["ias16"] = "IAS 16 (16-son BHXS)"
UNITS = {key: "modda" if record["kind"] == "article" else "band" for key, record in CATALOG.items()}
UNITS["ias16"] = "band"
ALLOWED_DRAFT_HOSTS = {"regulation.gov.uz", "loyiha.adliya.uz", "regulation.adliya.uz", "gov.uz"}
STOP = set("""
    va ham yoki uchun bilan boyicha nima qanday qaysi qachon qancha haqida kerak
    hisoblanadi hisoblash tushuntir haqida bor ber ozbekiston qonun soliq
    soligi soligini soliqqa bormi yilda yildagi yil hisob kodeksi asosida
    hisoblanadigan chiqarish tolashi holatda tartibi boladi bolishi bolsa
""".split())
ALIASES = {
    "amartizatsiya": "amortizatsiya", "amortizatsiyasi": "amortizatsiya",
    "amartizatsiyasi": "amortizatsiya", "bxms": "bhms", "mxms": "mhxs",
    "nds": "qqs", "mulkiga": "mulk", "stavkasi": "stavka",
    "stavkalari": "stavka", "hisoboti": "hisobot", "muddati": "muddat",
    "muddatlari": "muddat", "imtiyozlari": "imtiyoz", "tolovchisi": "tolovchi",
    "tolovchilar": "tolovchi", "royxatdan": "royxat", "obekti": "obyekt",
    "tatili": "tatil", "tatilini": "tatil", "soligi": "soliq",
    "obekt": "obyekt", "korxona": "yuridikshaxs", "mchj": "yuridikshaxs",
}
PROPERTY = tuple(str(n) for n in range(410, 418))
VAT = tuple(str(n) for n in range(237, 283)) + ("461", "462")


def normalize(value):
    value = re.sub(r"['’‘ʻʼ`]", "", value.lower())
    value = re.sub(r"\byuridik\s+shaxs(?:ning|lar(?:ning)?|ga|dan)?\b", "yuridikshaxs", value)
    value = re.sub(r"\bmol[-\s]+mulk", "molmulk", value)
    value = re.sub(r"\baylanmadan olinadigan soliq\b", "aylanmasoliq", value)
    return " ".join(ALIASES.get(word, word) for word in re.findall(r"[^\W_]+", value))


@lru_cache(maxsize=None)
def editions(source, data_dir=DATA):
    records = []
    for path in sorted(data_dir.glob(f"{source}-*.json.gz")):
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            records.append(json.load(stream))
    if source == "ias16":
        records.append(json.loads((data_dir / "ias16.json").read_text()))
    return records


def known_history(records):
    if not records:
        return None
    return max(records, key=lambda doc: (doc["checked_on"], len(doc["history"])))


def version_on(records, day):
    latest = known_history(records)
    if latest is None or day.isoformat() > latest["checked_on"]:
        return None
    period = CATALOG.get(latest["source"], {}).get("reporting_year")
    if period and day.year != period:
        return None
    if latest.get("repealed_on") and day.isoformat() >= latest["repealed_on"]:
        return None
    known = [version for version in latest["history"] if effective(version) <= day]
    if not known:
        return None
    return next((doc for doc in records if doc["edition"] == known[-1]), None)


def item(document, unit, paragraphs):
    anchor = unit.get("anchor")
    result = {
        "source_id": document["source"],
        "source": NAMES[document["source"]],
        "section_id": unit["id"],
        "reference": unit.get("reference", f"{unit['id']}-{UNITS[document['source']]}"),
        "title": unit["title"],
        "edition": document["edition"],
        "checked_on": document["checked_on"],
        "url": f"{document['url']}#{anchor}" if anchor else document["url"],
        "text_type": document.get("text_type", "hujjat matni"),
        "passages": [],
    }
    if unit.get("links"):
        result["official_links"] = unit["links"]
    if document["source"] == "ifrs_registry":
        result["text_type"] = "MHXS reyestri yozuvi"
    if "standard_file" in document:
        result["standard_file"] = document["standard_file"]
    for part in paragraphs:
        part_anchor = part.get("anchor")
        result["passages"].append({
            "text": part["text"],
            "url": f"{document['url']}#{part_anchor}" if part_anchor else result["url"],
        })
    return result


def topic_matches(topic, question):
    return bool(re.search(r"(?<!\w)" + re.escape(normalize(topic)) + r"\w*", question))


def topic_sources(question):
    normalized = normalize(question)
    ignored = {"soliq", "hisob", "bhms", "mhms", "mhxs", "aktiv", "hisobot"}
    return [
        key for key, document in CATALOG.items()
        if any(topic_matches(topic, normalized) for topic in document["topics"] if topic not in ignored)
    ]


def route(question, requested):
    words = set(normalize(question).split())
    amortization = any(word.startswith(("amortizatsiya", "eskirish")) for word in words)
    if requested == "corpus":
        sources = list(NAMES)
    elif requested != "all":
        sources = [requested]
    elif amortization:
        sources = ["soliq", "bhms5", "ias16"]
        if topic_matches("nomoddiy", normalize(question)):
            sources.append("bhms7")
    elif words & {"mhxs", "ifrs", "ias", "bhxs"}:
        sources = ["ifrs_registry", "reform"]
    else:
        sources = ["soliq"]
        for source in topic_sources(question):
            if source.startswith("mhms") and "mhms" not in words:
                continue
            if source not in sources:
                sources.append(source)
        if re.search(r"\bmchj\b", question.lower()) and words & {"dividend", "ustav", "hissa", "ulush"}:
            if "llc" not in sources:
                sources.append("llc")
        if "bhms" in words:
            sources = [source for source in sources if source.startswith("bhms")] or [
                source for source in CATALOG if source.startswith("bhms")
            ]
    if amortization:
        priorities = {"soliq": ("306", "307"), "bhms5": tuple(map(str, range(32, 47))),
                      "ias16": ("43", "50", "51", "53", "55", "60", "62")}
    elif "molmulk" in words and "soliq" in sources:
        priorities = {"soliq": PROPERTY}
    elif "qqs" in words:
        if words & {"tolovchi", "royxat", "aylanmasoliq"}:
            priorities = {"soliq": ("237", "461", "462")}
        else:
            priorities = {"soliq": VAT}
    else:
        priorities = {}
    return sources, priorities


def search_sections(document, question, priorities, limit):
    sections = document["sections"]
    explicit = re.search(r"\b(\d+(?:[\^-]\d+)?)\s*[-–]?\s*(?:modda|band)\b", question.lower())
    if explicit:
        matches = [unit for unit in sections
                   if unit["id"] == explicit[1] or unit.get("reference") == f"{explicit[1]}-band"]
        return [item(document, unit, unit["paragraphs"][:4]) for unit in matches[:limit]]
    words = list(dict.fromkeys(normalize(question).split()))
    words = [word for word in words if word not in STOP and len(word) >= 3 and not word.isdigit()]
    lookup = [word for word in words if word not in {"qqs", "bhms", "mhxs", "ias", "bhxs", "ifrs"}]
    if document["source"] == "ifrs_registry":
        standard = re.search(r"\b(ias|ifrs|bhxs|mhxs)\s*[- ]?\s*(\d+)\b", question.lower())
        if standard:
            family = "buxgalteriya hisobining xalqaro standarti" if standard[1] in {"ias", "bhxs"} else "moliyaviy hisobotning xalqaro standarti"
            matches = [unit for unit in sections
                       if re.search(rf"^{standard[2]}-son\b", unit["title"]) and family in unit["title"].lower()]
            if matches:
                return [item(document, unit, unit["paragraphs"]) for unit in matches[:limit]]
    selected = [unit for unit in sections if unit["id"] in priorities] if priorities else sections
    if not lookup and not priorities:
        return []
    if not lookup:
        return [item(document, unit, unit["paragraphs"][:2]) for unit in selected[:limit]]
    if priorities == PROPERTY and set(lookup) <= {"molmulk", "yuridikshaxs"}:
        by_id = {unit["id"]: unit for unit in selected}
        ordered = [by_id[key] for key in ("411", "412", "413", "415", "417", "410", "414", "416") if key in by_id]
        return [item(document, unit, unit["paragraphs"][:2]) for unit in ordered[:limit]]
    query = " OR ".join(f'"{word}"*' for word in lookup[:20])
    index = {}
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE VIRTUAL TABLE lex USING fts5(title, passage, tokenize='unicode61')")
        for unit in selected:
            for passage in unit["paragraphs"]:
                row_id = len(index) + 1
                index[row_id] = (unit, passage)
                db.execute("INSERT INTO lex(rowid, title, passage) VALUES (?, ?, ?)",
                           (row_id, normalize(unit["title"]), normalize(passage["text"])))
        hits = db.execute(
            "SELECT rowid FROM lex WHERE lex MATCH ? ORDER BY bm25(lex, 5.0, 1.0), rowid",
            (query,),
        ).fetchall()
    ranked = {}
    for (row_id,) in hits:
        unit, passage = index[row_id]
        entry = ranked.setdefault(unit["id"], (unit, []))
        if len(entry[1]) < 3:
            entry[1].append(passage)
    if priorities:
        for unit in selected:
            ranked.setdefault(unit["id"], (unit, unit["paragraphs"][:2]))
    return [item(document, unit, passages) for unit, passages in list(ranked.values())[:limit]]


def search(question, day, requested, limit=5):
    sources, priority = route(question, requested)
    results, missing = [], []
    for source in sources:
        if CATALOG.get(source, {}).get("reporting_year", day.year) != day.year and requested != source:
            continue
        document = version_on(editions(source), day)
        if document is None:
            missing.append(NAMES[source])
            continue
        results.extend(search_sections(document, question, priority.get(source, ()), limit))
    return {"date": day.isoformat(), "results": results, "searched_sources": sources,
            "unavailable_editions": missing}


def signature(unit):
    if unit is None:
        return None
    return (unit["title"], [row["text"] for row in unit["paragraphs"]])


def upcoming(source, day, only=None, question=None, horizon=None):
    records = editions(source)
    by_edition = {doc["edition"]: doc for doc in records}
    latest = known_history(records)
    current = version_on(records, day)
    report = {"checked_on": latest["checked_on"] if latest else None, "editions_missing": [], "changes": []}
    if latest is None or day.isoformat() != latest["checked_on"]:
        report["editions_missing"].append(day.isoformat())
        return report
    if latest.get("repealed_on"):
        repeal = date.fromisoformat(latest["repealed_on"])
        if day < repeal and (horizon is None or repeal <= horizon):
            report["changes"].append({
                "status": "kuchi yo‘qotilishi e’lon qilingan",
                "effective_on": repeal.isoformat(),
                "source": NAMES[source],
                "url": latest["url"],
                "amendment_links": latest.get("repeal_links", []),
            })
    if current is None and effective(latest["history"][0]) <= day:
        if not latest.get("repealed_on") or day.isoformat() < latest["repealed_on"]:
            report["editions_missing"].append(day.isoformat())
        return report
    missed_version = False
    future = {}
    for revision in latest["history"]:
        when = effective(revision)
        if day < when and (horizon is None or when <= horizon):
            if not latest.get("repealed_on") or when.isoformat() < latest["repealed_on"]:
                future[when] = revision
    for when, revision in future.items():
        next_doc = by_edition.get(revision)
        if next_doc is None:
            report["editions_missing"].append(revision)
            current = None
            missed_version = True
            continue
        if current is None:
            if not missed_version:
                relevant = search_sections(next_doc, question, (), 3) if question else []
                report["changes"].append({
                    "status": "yangi hujjatning kuchga kirishi e’lon qilingan",
                    "effective_on": when.isoformat(),
                    "source": NAMES[source],
                    "url": next_doc["url"],
                    "relevant_provisions": relevant,
                })
            current = next_doc
            missed_version = False
            continue
        old = {unit["id"]: unit for unit in current["sections"]}
        new = {unit["id"]: unit for unit in next_doc["sections"]}
        relevant_ids = set(only or ())
        if question and not only:
            for document in (current, next_doc):
                _, priorities = route(question, source)
                relevant_ids.update(
                    unit["section_id"] for unit in search_sections(document, question, priorities.get(source, ()), 12)
                )
        for key in dict.fromkeys([*new, *old]):
            if ((only or question) and key not in relevant_ids) or signature(old.get(key)) == signature(new.get(key)):
                continue
            before, after = old.get(key), new.get(key)
            prior_links = set(before.get("amendments", [])) if before else set()
            legal_links = list(dict.fromkeys(
                url for url in (after or {}).get("amendments", []) if url not in prior_links
            ))
            old_parts = before["paragraphs"] if before else []
            new_parts = after["paragraphs"] if after else []
            comparison = SequenceMatcher(
                a=[part["text"] for part in old_parts],
                b=[part["text"] for part in new_parts],
                autojunk=False,
            )
            old_diff, new_diff = [], []
            for operation, old_start, old_end, new_start, new_end in comparison.get_opcodes():
                if operation != "equal":
                    old_diff.extend(old_parts[old_start:old_end])
                    new_diff.extend(new_parts[new_start:new_end])
            report["changes"].append({
                "status": "LexUZda e’lon qilingan kelgusi tahrir",
                "effective_on": when.isoformat(),
                "reference": (after or before).get("reference", f"{key}-{UNITS[source]}"),
                "before": item(current, before, old_diff) if before else None,
                "after": item(next_doc, after, new_diff) if after else None,
                "amendment_links": legal_links,
            })
        current = next_doc
    return report


def drafts(source, numbers):
    records = json.loads((DATA / "drafts.json").read_text())
    return [
        {**record, "status": "qonun loyihasi"}
        for record in records
        if record["source"] == source
        and (not numbers or numbers.intersection(record["sections"]))
        and urlparse(record["url"]).scheme == "https"
        and urlparse(record["url"]).hostname in ALLOWED_DRAFT_HOSTS
        and (urlparse(record["url"]).hostname != "gov.uz" or record.get("evidence") == "vazirlik e’loni")
    ]


def portal_scenarios(question, as_of, requested):
    path = DATA / "portal-projects.json"
    if not path.exists():
        return {"matches": [], "query_coverage": {}, "matching_count": 0}
    snapshot = json.loads(path.read_text(encoding="utf-8"))["queries"]
    word_set = {word for word in normalize(question).split()
                if len(word) >= 4 and word not in STOP and word not in {"mhms", "bhms", "mhxs"}}
    topic_set = set(word_set)
    if any(word.startswith(("amortizatsiya", "eskirish")) for word in word_set):
        topic_set.update({"asosiy vosita", "nomoddiy aktiv"})
    if requested in CATALOG:
        topic_set.update(word for word in CATALOG[requested]["topics"] if word not in STOP)
    matches, query_coverage = {}, {}
    for term, record in snapshot.items():
        if record["checked_on"] > as_of.isoformat():
            continue
        query_coverage[term] = {key: record[key] for key in ("checked_on", "total", "truncated")}
        for project in record["projects"]:
            title = normalize(project["title"])
            if not project["discussion_start"] or project["discussion_start"] > as_of.isoformat():
                continue
            if not any(topic_matches(topic, title) for topic in topic_set):
                continue
            matches[project["url"]] = {
                **project, "checked_on": record["checked_on"],
                "status": (
                    "muhokamadagi loyiha" if project["portal_status"] == "IN_DISCUSSION"
                    else "muhokamasi yakunlangan loyiha; qabul qilingani LexUZ orqali tekshiriladi"
                ),
                "effective_on": None,
            }
    ranked = sorted(matches.values(), key=lambda row: (
        row["portal_status"] == "IN_DISCUSSION",
        sum(topic_matches(topic, normalize(row["title"])) for topic in topic_set),
        row["discussion_start"],
    ), reverse=True)
    return {"matches": ranked[:8], "query_coverage": query_coverage, "matching_count": len(matches)}


def projected_rules(question, as_of, horizon, sources):
    result = {}
    for key in sources:
        documents = editions(key)
        latest = known_history(documents)
        if latest is None or latest["checked_on"] != as_of.isoformat():
            result[key] = {"status": "kuzatuv sanasidagi tahrirlar tarixi mavjud emas"}
            continue
        if latest.get("repealed_on") and horizon.isoformat() >= latest["repealed_on"]:
            result[key] = {"status": "kuchini yo‘qotadi", "effective_on": latest["repealed_on"],
                           "url": latest["url"], "amendment_links": latest.get("repeal_links", [])}
            continue
        applicable = [rev for rev in latest["history"] if effective(rev) <= horizon]
        if not applicable:
            result[key] = {"status": "bu sanada kuchga kirmagan"}
            continue
        expected = applicable[-1]
        target = next((document for document in documents if document["edition"] == expected), None)
        if target is None:
            result[key] = {"status": "e’lon qilingan tahrir yuklanmagan", "edition": expected}
            continue
        _, priorities = route(question, key)
        result[key] = {
            "status": "kuzatuv sanasida e’lon qilingan hujjat bo‘yicha",
            "edition": expected, "url": target["url"],
            "results": search_sections(target, question, priorities.get(key, ()), 3),
        }
    return result


def outlook(question, operation_date, as_of, horizon, requested="all", sections=()):
    if operation_date > as_of:
        raise ValueError("Kelgusi operatsiya uchun bazaviy sanani --date, muddatni --through bilan bering.")
    if horizon is not None and horizon < as_of:
        raise ValueError("--through sanasi --as-of sanasidan oldin bo‘lishi mumkin emas.")
    baseline = search(question, operation_date, requested)
    normalized = normalize(question)
    candidates = (list(dict.fromkeys([*baseline["searched_sources"], *topic_sources(question)]))
                  if requested in {"all", "corpus"} else [requested])
    report = {
        key: upcoming(key, as_of, set(sections), question, horizon) for key in candidates
        if CATALOG.get(key, {}).get("reporting_year", as_of.year) >= as_of.year
    }
    matching_drafts = [
        record for key in NAMES for record in drafts(key, set(sections))
        if record.get("published_on", record["checked_on"]) <= as_of.isoformat()
        and record["checked_on"] <= as_of.isoformat()
        and (requested in {"all", "corpus"} or key == requested)
        and any(topic_matches(topic, normalized) for topic in record.get("topics", []))
    ]
    return {
        "baseline": baseline,
        "as_of": as_of.isoformat(),
        "through": horizon.isoformat() if horizon else None,
        "rules_at_target": projected_rules(question, as_of, horizon, report) if horizon else {},
        "published_changes": sorted(
            ({**change, "source_id": key} for key, check in report.items() for change in check["changes"]),
            key=lambda change: change["effective_on"],
        ),
        "draft_scenarios": matching_drafts,
        "portal_projects": portal_scenarios(question, as_of, requested),
        "source_coverage": {key: {"checked_on": check["checked_on"], "editions_missing": check["editions_missing"]}
                            for key, check in report.items()},
    }


def coverage():
    rows = []
    for key, entry in CATALOG.items():
        docs = editions(key)
        newest = known_history(docs)
        rows.append({
            "source_id": key, "name": entry["name"], "url": source_url(key),
            "checked_on": newest["checked_on"] if newest else None,
            "indexed_editions": [doc["edition"] for doc in docs],
            "available_editions": newest["history"] if newest else [],
            "coverage": "rasmiy ilovalar reyestri" if entry["kind"] == "registry" else "indekslangan LexUZ matni",
            "repealed_on": newest.get("repealed_on") if newest else None,
        })
    return rows



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    find = commands.add_parser("search")
    find.add_argument("question")
    find.add_argument("--date", required=True, type=date.fromisoformat)
    find.add_argument("--source", choices=[*NAMES, "all", "corpus"], default="all")
    find.add_argument("--limit", type=int, choices=range(1, 11), default=5)
    show = commands.add_parser("show")
    show.add_argument("source", choices=NAMES)
    show.add_argument("section", nargs="+")
    show.add_argument("--date", required=True, type=date.fromisoformat)
    changes = commands.add_parser("changes")
    changes.add_argument("--source", choices=NAMES, default="soliq")
    changes.add_argument("--section", action="append", default=[])
    changes.add_argument("--as-of", type=date.fromisoformat, default=today())
    forward = commands.add_parser("outlook")
    forward.add_argument("question")
    forward.add_argument("--date", type=date.fromisoformat, required=True)
    forward.add_argument("--as-of", type=date.fromisoformat, default=today())
    forward.add_argument("--through", type=date.fromisoformat)
    forward.add_argument("--source", choices=[*NAMES, "all", "corpus"], default="all")
    forward.add_argument("--section", action="append", default=[])
    commands.add_parser("coverage")
    args = parser.parse_args()
    if args.command == "search":
        result = search(args.question, args.date, args.source, args.limit)
    elif args.command == "show":
        document = version_on(editions(args.source), args.date)
        available = {unit["id"]: unit for unit in document["sections"]} if document else {}
        result = {
            "date": args.date.isoformat(),
            "results": [item(document, available[key], available[key]["paragraphs"])
                        for key in args.section if key in available],
            "unavailable_sections": [key for key in args.section if key not in available],
            "unavailable_editions": [] if document else [NAMES[args.source]],
        }
    elif args.command == "outlook":
        try:
            result = outlook(args.question, args.date, args.as_of, args.through, args.source, args.section)
        except ValueError as error:
            parser.error(str(error))
    elif args.command == "coverage":
        result = coverage()
    else:
        numbers = set(args.section)
        result = upcoming(args.source, args.as_of, numbers)
        result["drafts_in_registry"] = drafts(args.source, numbers)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
