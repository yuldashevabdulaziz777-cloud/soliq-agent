"""Import dated LexUZ editions and preserve the source anchors."""
import argparse
from datetime import date, datetime
import gzip
import hashlib
from html import unescape
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode, urljoin
from urllib.request import urlopen
from zoneinfo import ZoneInfo

DATA = Path(__file__).resolve().parents[1] / "data"
CATALOG = json.loads((DATA / "catalog.json").read_text(encoding="utf-8"))
SOURCES = {key: row["id"] for key, row in CATALOG.items()}
BLOCK = re.compile(
    r'<div class="(?P<kind>CLAUSE_DEFAULT|ACT_TEXT|TEXT_HEADER_DEFAULT|CHANGES_ORIGINS|BY_DEFAULT|ACT_FORM)(?: [^"]*)?"[^>]*>'
    r'(?:(?!<div class="(?:CLAUSE_DEFAULT|ACT_TEXT|TEXT_HEADER_DEFAULT|CHANGES_ORIGINS|BY_DEFAULT|ACT_FORM)\b).)*?'
    r'<div name="(?P<anchor>-?\d+)" id="(?P=anchor)"[^>]*>(?P<body>.*?)</div>',
    re.DOTALL,
)
ARTICLE = re.compile(r"^(\d+(?:[\^−–-]\d+)?)[-–]modda\.?\s*(.*)$")
BHMS_BAND = re.compile(r"^(\d+)\.\s+")
REVISION = re.compile(r'lx_date_(?:selected|link)[^>]*>(\d{2}\.\d{2}\.\d{4}(?: \d{2})?)</div>')
ENTRY_DATE = re.compile(
    r'Кучга кириш санаси</div>\s*<div[^>]*>\s*(\d{2}\.\d{2}\.\d{4})'
)
REPEAL_DATE = re.compile(
    r'(?:Амал қилиш муддати|Кучини йўқотиш санаси)</div>\s*<div[^>]*>\s*(\d{2}\.\d{2}\.\d{4})'
)
SELECTED = re.compile(r'lx_date_selected[^>]*>(\d{2}\.\d{2}\.\d{4}(?: \d{2})?)</div>')


def today():
    return datetime.now(ZoneInfo("Asia/Tashkent")).date()


def effective(revision):
    return datetime.strptime(revision.split()[0], "%d.%m.%Y").date()


def source_url(source, revision=None):
    base = f"https://lex.uz/docs/{SOURCES[source]}"
    return base if revision is None else f"{base}?{urlencode({'ONDATE': revision})}"


def read_source(url, local=None):
    if local:
        html = Path(local).read_text(encoding="utf-8-sig")
    else:
        with urlopen(url, timeout=90) as page:
            html = page.read(16_000_001).decode("utf-8-sig")
    if len(html) > 16_000_000 or "</html>" not in html.lower():
        raise ValueError("LexUZ sahifasi to‘liq yuklanmadi.")
    return html


def selected_edition(html):
    selected = set(SELECTED.findall(html))
    if len(selected) == 1:
        return selected.pop()
    if not selected and 'id="lx_var_t"' not in html:
        match = ENTRY_DATE.search(html)
        if match:
            return match[1]
    raise ValueError("LexUZ tahrir sanasi topilmadi.")


def history(html):
    selected = selected_edition(html)
    versions = set(REVISION.findall(html)) | {selected}
    return sorted(versions, key=lambda item: (effective(item), item[10:]))


def plain(html):
    html = re.sub(r"<sup[^>]*>\s*(\d+)\s*</sup>", r"^\1", html)
    html = re.sub(r"<br\s*/?>|</(?:p|td|tr)>", " ", html, flags=re.I)
    return " ".join(unescape(re.sub(r"<[^>]+>", "", html)).split())


def legal_text(body):
    if not re.search(r"<table\b", body, flags=re.I):
        return plain(body)
    # Keep row and column boundaries in rate tables.
    rows = re.findall(r"<tr\b[^>]*>(.*?)</tr>", body, flags=re.I | re.S)
    if not rows:
        return plain(body)
    return "\n".join(
        " | ".join(plain(cell) for cell in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", row, flags=re.I | re.S))
        for row in rows
    )


def official_links(body):
    links = []
    for href in re.findall(r'href="([^"]+)"', body):
        url = urljoin("https://lex.uz", unescape(href)).replace(" ", "+")
        if re.match(r"https://(?:www\.)?lex\.uz/(?:uz/)?(?:docs|acts|files|mact|pdfs)/", url):
            links.append(url)
    return list(dict.fromkeys(links))


def block_sections(source, html):
    entries = []
    heading = CATALOG[source]["name"]
    annex = ""
    for match in BLOCK.finditer(html):
        kind, anchor, body = match.group("kind", "anchor", "body")
        content = legal_text(body)
        if kind == "CHANGES_ORIGINS":
            if entries:
                entries[-1]["amendments"].extend(official_links(body))
            continue
        if not content:
            continue
        if kind in {"CLAUSE_DEFAULT", "TEXT_HEADER_DEFAULT"}:
            heading = content
            if re.search(r"\d+[-–]ILOVA", content, re.I):
                annex = content
            continue
        links = official_links(body)
        if source == "ifrs_registry" and not any(re.search(r"/files/[^/?]+\.zip$", link) for link in links):
            continue
        band = BHMS_BAND.match(content)
        title = " — ".join(dict.fromkeys(filter(None, (annex, heading))))
        if source == "ifrs_registry":
            title = content
        entries.append({
            "id": anchor, "title": title, "anchor": anchor,
            "reference": f"{band[1]}-band" if band else f"§ {anchor.lstrip('-')}",
            "paragraphs": [{"anchor": anchor, "text": content}],
            "amendments": [], "links": links,
        })
    if not entries:
        raise ValueError(f"{source}: hujjat matni topilmadi.")
    return entries


def sections(source, html, revision):
    if selected_edition(html) != revision:
        raise ValueError(f"LexUZ {revision} tahririni tasdiqlamadi.")
    kind_of_document = CATALOG[source]["kind"]
    if kind_of_document in {"block", "registry"}:
        return block_sections(source, html)
    entries = {}
    entry = None
    in_bhms = False
    heading = ""
    for match in BLOCK.finditer(html):
        kind, anchor, body = match.group("kind", "anchor", "body")
        content = legal_text(body)
        if kind == "TEXT_HEADER_DEFAULT":
            heading = content
            if source == "bhms5" and re.match(r"\d+-bob\.", content):
                in_bhms = True
                entry = None
        if kind_of_document == "article" and kind == "CLAUSE_DEFAULT":
            article = ARTICLE.match(content)
            if not article:
                entry = None
                continue
            number, title = article.groups()
        elif source == "bhms5" and in_bhms and kind == "ACT_TEXT" and BHMS_BAND.match(content):
            number = BHMS_BAND.match(content)[1]
            if number in entries:
                break  # The separate list of repealed orders restarts at 1.
            title = heading
        else:
            if entry is not None and content and kind in {"ACT_TEXT", "BY_DEFAULT", "ACT_FORM"}:
                entry["paragraphs"].append({"anchor": anchor, "text": content})
            if entry is not None and kind == "CHANGES_ORIGINS":
                entry["amendments"].extend(official_links(body))
            continue
        entry = {"id": number, "title": title, "anchor": anchor, "paragraphs": [], "amendments": []}
        entries[number] = entry
        if source == "bhms5":
            entry["paragraphs"].append({"anchor": anchor, "text": content})
    required = {
        "soliq": {"1", "237", "306", "411", "415", "483"},
        "bhms5": {"1", "32", "33", "39", "46"},
        "labor": {"1", "217", "253"},
        "accounting": {"1", "6", "22"},
        "civil2": {"386", "535"},
    }.get(source, {"1"})
    if not required <= entries.keys() or any(not entries[key]["paragraphs"] for key in required):
        raise ValueError(f"{source} bo‘limlari to‘liq ajratilmadi ({len(entries)} ta).")
    return list(entries.values())


def repeal_details(html):
    banner = re.search(r"Hujjat kuchini yo[‘ʻ’']qotgan(?:\s|&nbsp;)+(\d{2}\.\d{2}\.\d{4})", html)
    notice = re.search(
        r'<div class="COMMENTLEXUZ"[^>]*>[^<]*(?:<img[^>]*>)?[^<]*</div>'
        r'<div name="-?\d+" id="-?\d+">(<em>Mazkur (?:buyruq|qaror|hujjat) .*?o[ʻ‘’]z kuchini yo[ʻ‘’]qot(?:adi|gan)\..*?)</div>',
        html, re.DOTALL,
    )
    if notice:
        months = "yanvar fevral mart aprel may iyun iyul avgust sentabr oktabr noyabr dekabr".split()
        when = re.search(r"(\d{4})-yil\s+(\d{1,2})-([a-z]+)dan", plain(notice[1]))
        if when and when[3] in months:
            return date(int(when[1]), months.index(when[3]) + 1, int(when[2])).isoformat(), official_links(notice[1])
    match = banner or REPEAL_DATE.search(html)
    return (effective(match[1]).isoformat(), []) if match else (None, [])


def import_version(source, revision, versions, html, checked_on):
    repeal_date, repeal_links = repeal_details(html)
    document = {
        "source": source,
        "edition": revision,
        "start": effective(revision).isoformat(),
        "checked_on": checked_on.isoformat(),
        "history": versions,
        "url": source_url(source, revision) if REVISION.search(html) else source_url(source),
        "entry_on": effective(ENTRY_DATE.search(html)[1]).isoformat() if ENTRY_DATE.search(html) else None,
        "repealed_on": repeal_date,
        "repeal_links": repeal_links,
        "sha256_html": hashlib.sha256(html.encode()).hexdigest(),
        "sections": sections(source, html, revision),
    }
    return store_version(document)


def store_version(document):
    edition = document["edition"].replace(" ", "-")
    path = DATA / f"{document['source']}-{edition}.json.gz"
    with NamedTemporaryFile(dir=DATA, delete=False) as output:
        output.write(gzip.compress(json.dumps(document, ensure_ascii=False).encode(), mtime=0))
    Path(output.name).replace(path)
    return path


def sync_source(source, day, upcoming=False, history_html=None, snapshot_html=None, since=None):
    base = read_source(source_url(source), history_html)
    versions = history(base)
    current = [item for item in versions if effective(item) <= day]
    targets = current[-1:] if since is None else [item for item in current if effective(item) >= since]
    if since is not None:
        baseline = [item for item in current if effective(item) < since]
        if baseline:
            targets = list(dict.fromkeys([baseline[-1], *targets]))
    if upcoming:
        targets.extend(item for item in versions if effective(item) > day)
    if not targets:
        raise ValueError("Bu sana uchun tahrir topilmadi.")
    verified = today()
    written = []
    # On a partial fetch, preserve the previous observation date and report the failure.
    pages = [(target, read_source(source_url(source, target), snapshot_html)
              if snapshot_html or selected_edition(base) != target else base)
             for target in targets]
    for target, html in pages:
        sections(source, html, target)
    for target, html in pages:
        written.append(import_version(source, target, versions, html, verified))
    return written


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=SOURCES)
    parser.add_argument("--date", type=date.fromisoformat, default=today())
    parser.add_argument("--upcoming", action="store_true", help="Import all published future editions")
    parser.add_argument("--since", type=date.fromisoformat, help="Import all editions in a historical date range")
    parser.add_argument("--history-html", type=Path)
    parser.add_argument("--snapshot-html", type=Path)
    args = parser.parse_args()
    if (args.upcoming or args.since) and args.snapshot_html:
        parser.error("--snapshot-html is only valid for a single edition")
    if args.since and args.since > args.date:
        parser.error("--since must be on or before --date")
    try:
        for path in sync_source(args.source, args.date, args.upcoming, args.history_html, args.snapshot_html, args.since):
            print(path.name)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
