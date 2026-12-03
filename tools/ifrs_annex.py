"""Read an officially recognized MHXS annex linked from LexUZ."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from io import BytesIO
import json
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import urlparse
from urllib.request import urlopen
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from soliq import editions, normalize, version_on  # noqa: E402
from tools.import_lexuz import DATA  # noqa: E402

CACHE = DATA.parent / ".annex-cache"
MAX_SIZE = 12_000_000
WORD = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
ANNEX_PATH = re.compile(r"/(?:uz/)?files/(\d+)\.zip")


def download_annex(url):
    uri = urlparse(url)
    match = ANNEX_PATH.fullmatch(uri.path)
    if uri.scheme != "https" or uri.netloc not in {"lex.uz", "www.lex.uz"} or not match:
        raise ValueError("LexUZ reyestridagi rasmiy ZIP havolasi talab qilinadi.")
    CACHE.mkdir(exist_ok=True)
    cached = CACHE / f"{match[1]}.zip"
    if cached.exists():
        payload = cached.read_bytes()
    else:
        with urlopen(url, timeout=35) as response:
            final = urlparse(response.url)
            if final.scheme != "https" or final.netloc not in {"lex.uz", "www.lex.uz"}:
                raise ValueError("Ilova rasmiy LexUZ domenidan yuklanmadi.")
            payload = response.read(MAX_SIZE + 1)
    if len(payload) > MAX_SIZE:
        raise ValueError("Ilova hajmi belgilangan chegaradan oshdi.")
    with ZipFile(BytesIO(payload)) as archive:
        names = [entry.filename for entry in archive.infolist() if not entry.is_dir()]
    if not cached.exists():
        with NamedTemporaryFile(dir=CACHE, delete=False) as temporary:
            temporary.write(payload)
        Path(temporary.name).replace(cached)
    return payload, names


def read_member(archive, name):
    entry = archive.getinfo(name)
    if entry.file_size > MAX_SIZE:
        raise ValueError("Ilova ichidagi fayl juda katta.")
    return archive.read(name)


def docx_paragraphs(payload):
    with ZipFile(BytesIO(payload)) as archive:
        root = ElementTree.fromstring(read_member(archive, "word/document.xml"))
    lines = []
    for block in root.findall(".//w:p", WORD):
        runs = [node.text or "" for node in block.findall(".//w:t", WORD)]
        if len(runs) > 1 and re.fullmatch(r"\d+[A-ZА-Я]?", runs[0].strip()):
            runs[0] = f"{runs[0].strip()} "
        text = "".join(runs).strip()
        if text:
            lines.append(text)
    return lines


def registry_on(day):
    document = version_on(editions("ifrs_registry"), day)
    if document is None:
        raise ValueError("So‘ralgan sanadagi MHXS reyestri tahriri mavjud emas.")
    return document


def cache_registry(day):
    document = registry_on(day)
    urls = sorted({link for unit in document["sections"] for link in unit["links"]})
    files, failures = {}, {}
    with ThreadPoolExecutor(max_workers=5) as executor:
        pending = {url: executor.submit(download_annex, url) for url in urls}
        for url, task in pending.items():
            try:
                _, files[url] = task.result()
            except (ValueError, OSError, BadZipFile) as error:
                failures[url] = str(error)
    return {"edition": document["edition"], "files": files, "failed": failures}


def normalized_annex(text):
    mapping = dict(zip(
        "абвгдеёжзийклмнопрстуфхцчшщъыьэюяўқғҳ",
        ("a","b","v","g","d","e","yo","j","z","i","y","k","l","m","n","o","p","r","s",
         "t","u","f","x","ts","ch","sh","sh","'","i","'","e","yu","ya","o‘","q","g‘","h"),
    ))
    return normalize("".join(mapping.get(char, char) for char in text.lower()))


def annex(section, day, passage=None, take=12, keyword=None):
    document = registry_on(day)
    unit = next((row for row in document["sections"] if row["id"] == section), None)
    if unit is None:
        raise ValueError("Reyestrdagi section_id topilmadi.")
    result = {"title": unit["title"], "edition": document["edition"],
              "registry_url": f"{document['url']}#{unit['anchor']}", "files": []}
    for url in unit["links"]:
        payload, names = download_annex(url)
        for name in names:
            item = {"name": name, "url": url}
            if name.lower().endswith(".docx"):
                with ZipFile(BytesIO(payload)) as archive:
                    lines = docx_paragraphs(read_member(archive, name))
                item["paragraph_count"] = len(lines)
                if passage:
                    explicit_number = re.compile(r"^" + re.escape(passage) + r"(?:[. )\s]|$)")
                    indices = [index for index, line in enumerate(lines) if explicit_number.match(line)]
                    item["passages"] = [
                        {"document_paragraph": index + 1, "text": lines[index]}
                        for index in indices[:take]
                    ]
                elif keyword:
                    terms = normalized_annex(keyword).split()
                    matches = [
                        (index, line) for index, line in enumerate(lines, 1)
                        if terms and all(term in normalized_annex(line) for term in terms)
                    ]
                    item["passages"] = [{"document_paragraph": index, "text": line} for index, line in matches[:take]]
                else:
                    item["passages"] = [
                        {"document_paragraph": index, "text": line}
                        for index, line in enumerate(lines[:take], 1)
                    ]
            else:
                item["status"] = "Rasmiy fayl mavjud. Bu format matnga ajratilmadi."
            result["files"].append(item)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("section", nargs="?", help="ifrs_registry natijasidagi section_id")
    parser.add_argument("--all", action="store_true", help="Rasmiy ilovalarni mahalliy keshga yuklash")
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    selector = parser.add_mutually_exclusive_group()
    selector.add_argument("--paragraph", help="Standart matnida raqam bilan boshlangan band")
    selector.add_argument("--keyword", help="Ilovaning matnida qidirish")
    parser.add_argument("--limit", type=int, choices=range(1, 101), default=12)
    args = parser.parse_args()
    if args.all == bool(args.section):
        parser.error("Bitta section yoki --all tanlang.")
    try:
        result = (cache_registry(args.date) if args.all else
                  annex(args.section, args.date, args.paragraph, args.limit, args.keyword))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result.get("failed"):
            raise SystemExit(1)
    except (ValueError, OSError, BadZipFile, ElementTree.ParseError) as error:
        parser.exit(1, f"MHXS ilovasini o‘qib bo‘lmadi: {error}\n")


if __name__ == "__main__":
    main()
