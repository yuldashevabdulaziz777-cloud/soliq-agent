"""Read publicly posted legislative projects from the Adliya portal."""
import argparse
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen

try:
    from .import_lexuz import today
except ImportError:
    from import_lexuz import today

PORTAL = "https://regulation.adliya.uz"
API = f"{PORTAL}/api/api/aux-jk/v1"
TERMS = (
    "soliq", "buxgalteriya", "moliyaviy hisobot", "MHMS", "mehnat kodeksi",
    "hisobvaraq", "bojxona", "auditorlik", "valyuta", "davlat budjeti",
)


def get_json(path, query=None):
    url = f"{API}/{path}"
    if query:
        url += f"?{urlencode(query)}"
    request = Request(url, headers={"Accept": "application/json", "Accept-Language": "uz"})
    with urlopen(request, timeout=20) as response:
        payload = json.loads(response.read(8_000_000))
    if payload.get("code") != 2000 or not isinstance(payload.get("data"), dict):
        raise ValueError("Adliya portali kutilgan ma’lumotni qaytarmadi.")
    return payload["data"]


def project(row):
    published_id, project_id = row["id"], row["projectId"]
    if not isinstance(published_id, int) or not isinstance(project_id, int):
        raise ValueError("Loyiha raqami noto‘g‘ri.")
    return {
        "title": row["projectNameUz"],
        "url": f"{PORTAL}/project/{project_id}/{published_id}",
        "portal_status": row["status"],
        "discussion_start": row.get("startDate"),
        "discussion_end": row.get("endDate"),
        "organization": row.get("projectOrganizationNameUz"),
    }


def discover(term, max_pages=3):
    projects = []
    for page in range(max_pages):
        data = get_json("open/project", {
            "search": term, "statuses": "IN_DISCUSSION,DONE", "orderBy": "createdDate",
            "sortOrder": "desc", "page": page, "size": 25,
        })
        projects.extend(project(row) for row in data["content"])
        if data["last"]:
            break
    return {"term": term, "total": data["totalElements"],
            "truncated": not data["last"], "projects": projects}


def detail(project_id, published_id):
    envelope = get_json(f"published/api/project/v1/{project_id}/{published_id}")
    document = envelope["data"]["data"]
    return {
        "url": f"{PORTAL}/project/{project_id}/{published_id}",
        "processing_status": document.get("status", {}).get("name"),
        "processing_status_code": document.get("status", {}).get("code"),
        "details_fetched_on": today().isoformat(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("terms", nargs="*")
    parser.add_argument("--detail", nargs=2, type=int, metavar=("PROJECT_ID", "PUBLISHED_ID"))
    args = parser.parse_args()
    try:
        if args.detail:
            if any(value <= 0 for value in args.detail):
                parser.error("Loyiha raqamlari musbat bo‘lishi lozim.")
            result = detail(*args.detail)
        else:
            result = {"checked_on": today().isoformat(), "queries": [discover(term) for term in args.terms or TERMS]}
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Portal tekshiruvi bajarilmadi: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
