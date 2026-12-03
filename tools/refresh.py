"""Refresh published LexUZ editions and snapshot official project search results."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

try:
    from .import_lexuz import DATA, SOURCES, sync_source, today
    from .project_portal import TERMS, discover
except ImportError:
    from import_lexuz import DATA, SOURCES, sync_source, today
    from project_portal import TERMS, discover


def write_json(path, contents):
    with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as output:
        json.dump(contents, output, ensure_ascii=False, indent=2)
        output.write("\n")
    Path(output.name).replace(path)


def collect(executor, function, keys):
    tasks = {key: executor.submit(function, key) for key in keys}
    successes, failures = {}, {}
    for key, task in tasks.items():
        try:
            successes[key] = task.result()
        except (OSError, ValueError, KeyError) as error:
            failures[key] = str(error)
    return successes, failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", action="append", choices=SOURCES)
    parser.add_argument("--drafts-only", action="store_true")
    parser.add_argument("--skip-drafts", action="store_true")
    args = parser.parse_args()
    if args.drafts_only and args.skip_drafts:
        parser.error("--drafts-only and --skip-drafts are incompatible")
    day = today()
    results, legal_failures = {}, {}
    project_failures = {}
    with ThreadPoolExecutor(max_workers=4) as executor:
        if not args.drafts_only:
            results, legal_failures = collect(
                executor, lambda source: sync_source(source, day, upcoming=True), args.source or SOURCES,
            )
        if not args.skip_drafts:
            queries, project_failures = collect(executor, discover, TERMS)
            path = DATA / "portal-projects.json"
            if queries or not path.exists():
                previous = json.loads(path.read_text())["queries"] if path.exists() else {}
                for term, report in queries.items():
                    previous[term] = {**report, "checked_on": day.isoformat()}
                write_json(path, {"queries": previous})
    print(json.dumps({
        "checked_on": day.isoformat(),
        "updated": {key: [path.name for path in paths] for key, paths in results.items()},
        "lexuz_errors": legal_failures, "portal_errors": project_failures,
    }, ensure_ascii=False, indent=2))
    return int(bool(legal_failures or project_failures))


if __name__ == "__main__":
    raise SystemExit(main())
