"""Monthly upstream watch: reports new enforcement datasets on data.gov.tw,
used datasets that stopped resolving, and skipped datasets that gained
coordinate columns. The dataset-watch workflow opens a GitHub issue whenever
the report contains findings.

The catalog export omits datasets harvested from municipal platforms
(data.taipei, data.tainan.gov.tw, …) — roughly a third of the catalog — so a
second channel asks the portal's live title search (the dropdown behind the
search box, `/api/front/dataset/dropdown`) for every keyword in TITLE_TERMS.
That is how 臺中's 83881 and 宜蘭's 128438 were found in 2026-10 after a year
of being invisible to the export. Sources we already use are covered by the
per-id existence check.
"""

import argparse
import csv
import io
import re
import sqlite3
import sys
from pathlib import Path

import yaml

from .decode import decode_bytes
from .fetch import DATASET_API, FetchError, _get, _get_json, download, extract_csv_payloads, resolve_csv_url

CATALOG_EXPORT_URL = "https://data.gov.tw/datasets/export/csv?type=dataset"
TITLE_SEARCH_URL = "https://data.gov.tw/api/front/dataset/dropdown?list_type=published&qs={term}"
# Title fragments the live search is asked for; the regex in the baseline then
# filters the hits like catalog rows (the search itself is a plain substring).
TITLE_TERMS = ("測速", "科學儀器", "照相", "科技執法", "闖紅燈", "區間平均", "違規照相", "執法設備", "取締地點")
COORD_COLUMNS = re.compile(r"經度|緯度|座標|lat|lon", re.IGNORECASE)

FINDINGS_SENTINEL = "DATASET-WATCH: FINDINGS"
OK_SENTINEL = "DATASET-WATCH: OK"


def catalog_matches(catalog_csv: str, keywords: re.Pattern) -> dict[str, str]:
    """id -> title for every catalog row whose title matches the keywords."""
    reader = csv.DictReader(io.StringIO(catalog_csv.lstrip("\ufeff")))
    found = set(reader.fieldnames or [])
    if not {"資料集識別碼", "資料集名稱"} <= found:
        # Fail loudly with the actual columns: the workflow must go red, not
        # quietly report "nothing new upstream".
        raise SystemExit(f"catalog export columns changed: {sorted(found)[:12]}")
    return {
        row["資料集識別碼"]: (row["資料集名稱"] or "").strip()
        for row in reader
        if keywords.search(row["資料集名稱"] or "")
    }


def title_search_matches(keywords: re.Pattern) -> dict[str, str]:
    """id -> title from the portal's live title search, one query per term in
    TITLE_TERMS. A term whose request fails is skipped (the export still
    covers most of the catalog); a shape change raises so the workflow goes
    red instead of reporting "nothing new upstream"."""
    found: dict[str, str] = {}
    for term in TITLE_TERMS:
        try:
            payload = _get_json(TITLE_SEARCH_URL.format(term=term)).get("payload")
        except FetchError:
            continue
        if not isinstance(payload, list):
            raise SystemExit(f"title search response shape changed for {term!r}: {str(payload)[:120]}")
        for item in payload:
            title = str(item.get("title") or "").strip()
            nid = str(item.get("nid") or "")
            if nid.isdigit() and keywords.search(title):
                found[nid] = title
    return found


def new_datasets(matches: dict[str, str], baseline: dict) -> dict[str, str]:
    known = (
        {str(i) for i in baseline.get("used", [])}
        | {str(i) for i in baseline.get("seen", {})}
        | {str(i) for i in baseline.get("waiting_for_coordinates", {})}
    )
    def sort_key(kv: tuple[str, str]) -> int:
        return int(kv[0]) if kv[0].isdigit() else 10**12  # non-numeric ids sort last, never crash

    return {i: title for i, title in sorted(matches.items(), key=sort_key) if i not in known}


def dataset_info(dataset_id: int) -> dict | None:
    """The catalog entry, or None when the dataset is gone."""
    try:
        payload = _get_json(DATASET_API.format(dataset_id=dataset_id))
    except FetchError:
        return None
    return (payload.get("result") or {}) if payload.get("success") else None


def direct_resource_moved(url: str) -> bool:
    """County-portal CSVs we fetch by URL (baseline `direct`): True when the
    portal answers that the file is no longer there. A portal that cannot be
    reached at all says nothing — 宜蘭's drops every GitHub runner, and was
    reported as gone month after month."""
    try:
        return not _get(url)
    except FetchError as e:
        return e.status in (404, 410)


def publishes_coordinates(dataset_id: int) -> bool | None:
    """True if the dataset's CSV now holds coordinates — values, not just the
    column names (臺中 170672 has had empty 經度/緯度 columns for years); None
    when it could not be fetched."""
    try:
        payloads = extract_csv_payloads(download(resolve_csv_url(dataset_id)))
        reader = csv.DictReader(io.StringIO(decode_bytes(payloads[0]).lstrip("\ufeff")))
    except (FetchError, IndexError):
        return None
    columns = [name for name in reader.fieldnames or [] if name and COORD_COLUMNS.search(name)]
    return any(re.search(r"\d{2}", row.get(name) or "") for row in reader for name in columns)


def last_refreshed(db_path: Path) -> dict[str, str]:
    """dataset id → when our copy of it was last downloaded."""
    if not db_path.exists():
        return {}
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute("SELECT source, max(last_seen) FROM cameras WHERE source LIKE 'gov.tw:%' GROUP BY source")
        return {source.split(":", 1)[1]: seen for source, seen in rows}
    finally:
        conn.close()


def outdated_copies(modified: dict[str, str], refreshed: dict[str, str]) -> dict[str, str]:
    """dataset id → note, for sources whose publisher changed the list after
    our last download. Both are ISO, so the dates compare as text; the same
    day counts as fresh (the catalog's clock is Taiwan's, ours is UTC)."""
    return {
        i: f"changed {when[:10]}, our copy is from {refreshed[i][:10]}"
        for i, when in modified.items()
        if i in refreshed and when[:10] > refreshed[i][:10]
    }


def build_report(
    fresh: dict[str, str],
    delisted: dict[int | str, str],
    gained_coords: dict[int, str],
    outdated: dict[str, str] | None = None,
) -> tuple[str, bool]:
    lines = ["# Dataset watch report", ""]
    if fresh:
        lines += ["## New keyword-matching datasets (evaluate, then add to the baseline)", ""]
        lines += [f"- [{i}](https://data.gov.tw/dataset/{i}) {title}" for i, title in fresh.items()]
        lines.append("")
    if delisted:
        lines += ["## Used datasets that no longer resolve (weekly build is riding its snapshot fallback)", ""]
        lines += [f"- {i} {title}" for i, title in delisted.items()]
        lines.append("")
    if gained_coords:
        lines += ["## Skipped datasets that now publish coordinates (re-evaluate for import)", ""]
        lines += [f"- [{i}](https://data.gov.tw/dataset/{i}) {title}" for i, title in gained_coords.items()]
        lines.append("")
    if outdated:
        lines += [
            "## Our copy is older than the published list",
            "",
            "These hosts do not answer GitHub runners. Run `build-db` from a Taiwanese network and commit the result.",
            "",
        ]
        lines += [f"- [{i}](https://data.gov.tw/dataset/{i}) {note}" for i, note in outdated.items()]
        lines.append("")
    findings = bool(fresh or delisted or gained_coords or outdated)
    if not findings:
        lines += ["Nothing new upstream.", ""]
    lines.append(FINDINGS_SENTINEL if findings else OK_SENTINEL)
    return "\n".join(lines), findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Watch data.gov.tw for upstream dataset changes")
    parser.add_argument(
        "--baseline", type=Path, default=Path("pipeline/data/dataset_watch.yaml"), help="watch baseline YAML"
    )
    parser.add_argument(
        "--catalog", type=Path, default=None, help="local catalog export CSV (skips the ~70 MB download)"
    )
    parser.add_argument(
        "--db", type=Path, default=Path("app/src/main/assets/cameras.db"), help="shipped database, for the age of our copies"
    )
    args = parser.parse_args(argv)

    baseline = yaml.safe_load(args.baseline.read_text(encoding="utf-8"))
    keywords = re.compile(baseline["keywords"])

    if args.catalog:
        catalog_csv = args.catalog.read_text(encoding="utf-8")
    else:
        # decode_bytes, not a hardcoded utf-8-sig: an encoding change upstream
        # must not crash the monthly watch.
        catalog_csv = decode_bytes(_get(CATALOG_EXPORT_URL))
    matches = catalog_matches(catalog_csv, keywords)
    matches.update(title_search_matches(keywords))
    print(f"catalog: {len(matches)} keyword-matching datasets", file=sys.stderr)

    fresh = new_datasets(matches, baseline)
    entries = {i: dataset_info(i) for i in baseline.get("used", {})}
    delisted = {i: title for i, title in baseline.get("used", {}).items() if entries[i] is None}
    for key, url in (baseline.get("direct") or {}).items():
        if direct_resource_moved(url):
            delisted[key] = url
    gained_coords = {
        i: title
        for i, title in baseline.get("waiting_for_coordinates", {}).items()
        if publishes_coordinates(i) is True
    }
    modified = {str(i): str(entry.get("modifiedDate") or "") for i, entry in entries.items() if entry}
    outdated = outdated_copies(modified, last_refreshed(args.db))

    report, _ = build_report(fresh, delisted, gained_coords, outdated)
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
