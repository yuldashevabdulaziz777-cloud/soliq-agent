"""Register a reviewed LexUZ document and index its published editions."""
import argparse
import re

try:
    from .import_lexuz import CATALOG, DATA, SOURCES, plain, read_source, sync_source, today
    from .refresh import write_json
except ImportError:
    from import_lexuz import CATALOG, DATA, SOURCES, plain, read_source, sync_source, today
    from refresh import write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="Katalogdagi yangi identifikator")
    parser.add_argument("document_id", help="LexUZ docs manzilidagi raqam")
    parser.add_argument("--kind", choices=["article", "block"], default="block")
    parser.add_argument("--topic", action="append", default=[], help="Savollarni yo‘naltirish uchun mavzu")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,40}", args.source):
        parser.error("Manba identifikatorida kichik lotin harfi, raqam yoki pastki chiziq ishlating.")
    if not re.fullmatch(r"-?\d{3,12}", args.document_id):
        parser.error("LexUZ hujjat raqami noto‘g‘ri.")
    if args.source in CATALOG or args.document_id in SOURCES.values():
        parser.error("Hujjat yoki identifikator katalogda bor.")
    try:
        url = f"https://lex.uz/docs/{args.document_id}"
        html = read_source(url)
        match = re.search(r"<title\b[^>]*>(.*?)</title>", html, flags=re.S | re.I)
        if not match:
            raise ValueError("LexUZ hujjati nomi topilmadi.")
        CATALOG[args.source] = {
            "id": args.document_id, "name": plain(match[1]),
            "kind": args.kind, "topics": args.topic,
        }
        SOURCES[args.source] = args.document_id
        paths = sync_source(args.source, today(), upcoming=True)
        write_json(DATA / "catalog.json", CATALOG)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Hujjat qo‘shilmadi: {error}\n")
    for path in paths:
        print(path.name)


if __name__ == "__main__":
    main()
