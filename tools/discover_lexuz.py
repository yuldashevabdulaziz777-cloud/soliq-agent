"""Find further accounting and tax documents linked from the official corpus."""
import argparse
import json
import re

try:
    from .import_lexuz import CATALOG, effective, plain, read_source, today
except ImportError:
    from import_lexuz import CATALOG, effective, plain, read_source, today

TABLE_ROW = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.DOTALL)
CANDIDATE = re.compile(r"getCorrespondentList\('(-?\d+)','-?\d+'\);\s*[\"'][^>]*>(.*?)</a>", re.DOTALL)
RELATED_TITLES = re.compile(
    r"buxgalteriya|moliyaviy hisobot|\b[BM]H[MX]S\b|soliq|hisobvaraq|davlat budjeti|bojxona|auditorlik|valyuta|ish haqi",
    re.IGNORECASE,
)


def linked_documents(html):
    if "getCorrespondentList" not in html:
        raise ValueError("LexUZ bog‘langan hujjatlar jadvali topilmadi.")
    for row in TABLE_ROW.findall(html):
        match = CANDIDATE.search(row)
        if not match:
            continue
        doc_id, title_markup = match.groups()
        title = plain(title_markup)
        if not RELATED_TITLES.search(title):
            continue
        dates = re.findall(r">\s*(\d{2}\.\d{2}\.\d{4})\s*</td>", row)
        state = re.search(r"\bstatus_code_(\w+)", row)
        yield {
            "id": doc_id, "title": title, "url": f"https://lex.uz/docs/{doc_id}",
            "registration_date": effective(dates[0]).isoformat() if dates else None,
            "displayed_effective_date": effective(dates[1]).isoformat() if len(dates) > 1 else None,
            "table_status_code": state[1] if state else None,
        }


def discover(keys):
    known = {row["id"] for row in CATALOG.values()}
    result = {}
    for key in keys:
        listing_url = f"https://lex.uz/uz/actinfo/respondents/{CATALOG[key]['id']}"
        for doc in linked_documents(read_source(listing_url)):
            if doc["id"] not in known:
                entry = result.setdefault(doc["id"], {**doc, "listings": []})
                entry["listings"].append(listing_url)
    return sorted(result.values(), key=lambda entry: entry["registration_date"] or "", reverse=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="*", choices=CATALOG)
    args = parser.parse_args()
    try:
        rows = discover(args.sources or ("accounting", "soliq", "reform"))
    except (OSError, ValueError) as error:
        parser.exit(1, f"LexUZ qidiruvi bajarilmadi: {error}\n")
    print(json.dumps({"checked_on": today().isoformat(), "review_candidates": rows}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
