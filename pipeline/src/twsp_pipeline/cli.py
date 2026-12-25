"""Pipeline entry point: fetch → decode → parse → dedupe → emit + report."""

import argparse
import shutil
import sqlite3
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import raw_store
from .curated import load_curated_points
from .decode import DecodeError, decode_bytes
from .dedupe import collapse_id_duplicates, dedupe
from .emit import write_geojson, write_manifest, write_sqlite, write_unresolved
from .districts import Districts, check_districts
from .fetch import DirectDataset, FetchError, download, extract_csv_payloads, resolve_csv_urls
from .freeway_check import check_freeway_markers
from .freeway_posts import FreewayPosts, move_to_posts
from .model import Camera, Unresolved
from .overrides import apply_overrides, load_overrides, outdated_limits
from .parse import (
    SchemaError,
    SOURCE_130111,
    SOURCE_156415,
    SOURCE_172905,
    SOURCE_172940,
    SOURCE_178358,
    SOURCE_178357,
    SOURCE_178159,
    SOURCE_13940,
    SOURCE_135957,
    SOURCE_170673,
    SOURCE_176549,
    SOURCE_176555,
    SOURCE_176558,
    SOURCE_176560,
    SOURCE_176561,
    SOURCE_177827,
    SOURCE_25935,
    SOURCE_7320,
    SOURCE_100856,
    SOURCE_178168,
    SOURCE_172174,
    SOURCE_178144,
    SOURCE_159972,
    SOURCE_178121,
    SOURCE_83881,
    SOURCE_27969,
    SOURCE_109336,
    SOURCE_173211,
    SOURCE_178734,
    SOURCE_38357,
    SOURCE_100855,
    SOURCE_164507,
    SOURCE_53645,
    SOURCE_139129,
    SOURCE_ELAND_FIXED,
    SOURCE_ELAND_TECH,
    parse_130111,
    parse_13940,
    parse_156415,
    parse_172905,
    parse_172940,
    parse_178358,
    parse_178357,
    parse_178159,
    parse_135957,
    parse_170673,
    parse_176549,
    parse_176555,
    parse_176558,
    parse_176560,
    parse_176561,
    parse_177827,
    parse_25935,
    parse_7320,
    parse_100856,
    parse_178168,
    parse_172174,
    parse_178144,
    parse_159972,
    parse_178121,
    parse_83881,
    parse_27969,
    parse_109336,
    parse_173211,
    parse_178734,
    parse_38357,
    parse_100855,
    parse_164507,
    parse_53645,
    parse_139129,
    parse_eland_fixed,
    parse_eland_tech,
)
from .road_bearing import apply_road_bearings, load_corrections
from .sections import load_sections, suppress_section_hint_points

# Order = dedupe priority: national sets first (13940's stable equipment ids
# and 7320's coverage win ties; 100856's ramp red-lights overlap neither), then
# municipal sets richest-metadata first — 130111 before 135957 so Taipei
# red-light twins keep bearing and speed limit, 25935 before 178168 so Taoyuan
# speed twins keep their equipment ids, 176549 before the other Kaohsiung sets
# for the same reason, 83881 (bearing + limit) before Taichung's bearingless
# tech list 170673, 27969 (speed + red-light) before 彰化's tech list 172905,
# 173211 (speed) before 新竹縣's junction list 109336. County-portal
# DirectDatasets (宜蘭) sit last: they overlap nothing but 7320.
ELAND_FIXED = DirectDataset(
    "e-land:fixed",
    "opendata.e-land.gov.tw",
    (
        "https://opendata.e-land.gov.tw/dataset/f96c8f5c-b518-40b7-9569-a32684667f74/resource/"
        "dac80758-f548-4f2e-aaa4-8ba5a503a5cb/download/119017-2026-07-22-1784701530.csv",
    ),
)
ELAND_TECH = DirectDataset(
    "e-land:tech",
    "opendata.e-land.gov.tw",
    (
        "https://opendata.e-land.gov.tw/dataset/50161349-5feb-4629-8bb7-ff20ea4cd9a9/resource/"
        "02db4726-bdf0-4c34-86fd-f6814fcc8cf9/download/119017-2026-07-22-1784701769.csv",
    ),
)
DATASETS = (
    (13940, parse_13940, SOURCE_13940),
    (7320, parse_7320, SOURCE_7320),
    (100856, parse_100856, SOURCE_100856),
    (100855, parse_100855, SOURCE_100855),
    (130111, parse_130111, SOURCE_130111),
    (25935, parse_25935, SOURCE_25935),
    (178168, parse_178168, SOURCE_178168),
    (135957, parse_135957, SOURCE_135957),
    (164507, parse_164507, SOURCE_164507),
    (83881, parse_83881, SOURCE_83881),
    (170673, parse_170673, SOURCE_170673),
    (53645, parse_53645, SOURCE_53645),
    (139129, parse_139129, SOURCE_139129),
    (176549, parse_176549, SOURCE_176549),
    (176558, parse_176558, SOURCE_176558),
    (176560, parse_176560, SOURCE_176560),
    (176561, parse_176561, SOURCE_176561),
    (176555, parse_176555, SOURCE_176555),
    (177827, parse_177827, SOURCE_177827),
    (27969, parse_27969, SOURCE_27969),
    (172905, parse_172905, SOURCE_172905),
    (178358, parse_178358, SOURCE_178358),
    (178357, parse_178357, SOURCE_178357),
    (178159, parse_178159, SOURCE_178159),
    (156415, parse_156415, SOURCE_156415),
    (172940, parse_172940, SOURCE_172940),
    (172174, parse_172174, SOURCE_172174),
    (159972, parse_159972, SOURCE_159972),
    (178144, parse_178144, SOURCE_178144),
    (173211, parse_173211, SOURCE_173211),
    (109336, parse_109336, SOURCE_109336),
    (178121, parse_178121, SOURCE_178121),
    (178734, parse_178734, SOURCE_178734),
    (38357, parse_38357, SOURCE_38357),
    (ELAND_FIXED, parse_eland_fixed, SOURCE_ELAND_FIXED),
    (ELAND_TECH, parse_eland_tech, SOURCE_ELAND_TECH),
)


def load_previous_snapshot(db_path: Path, source: str) -> list[Camera] | None:
    """Rows for one source from the last committed database. Used when a
    dataset's host rejects the CI runner (tgos.tw 403s GitHub IPs): better to
    keep yesterday's freeway cameras than to drop them or fail the week's
    update. last_seen is preserved so staleness stays visible.

    None means there is no previous database to lean on (the caller fails);
    an empty list means the database exists and simply holds no row of this
    source — every row of 澎湖 172940 dedupes onto a twin — so an unreachable
    host leaves nothing to keep and nothing to lose."""
    if not db_path.exists():
        return None
    conn = sqlite3.connect(db_path)
    try:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(cameras)")}
        # The source's own tag, not the corrected bearing: these rows are
        # compared with other agencies' tags again before being corrected.
        bearing = "COALESCE(tag_bearing, bearing)" if "tag_bearing" in columns else "bearing"
        rows = conn.execute(
            f"""
            SELECT id, lat, lon, type, speed_limit, {bearing}, city, description,
                   source, last_seen, section_id, section_role
            FROM cameras WHERE source = ?
            """,
            (source,),
        ).fetchall()
    finally:
        conn.close()
    return [Camera(*row) for row in rows]


def dataset_key(dataset: int | DirectDataset) -> str:
    return str(dataset) if isinstance(dataset, int) else dataset.key


# Dead hosts cost up to HOST_BUDGET_S each and a dozen of them are dead from a
# GitHub runner; side by side they cost it once.
FETCH_WORKERS = 12

# A source that suddenly publishes less than half of what the last build kept
# of it is an upstream accident (an emptied sheet, a truncated upload), and
# without this check its cameras vanished from every phone without a word.
COLLAPSE_RATIO = 0.7
COLLAPSE_MIN_ROWS = 10
# The same check on the whole database: losing a tenth of it in a week is an
# accident too, whichever sources it is spread over.
TOTAL_RATIO = 0.9
ACCEPT_ANY_SHRINK = "all"


@dataclass
class Fetched:
    """What one dataset's download produced: decoded texts or the error."""

    texts: list[str] = field(default_factory=list)
    from_cache: bool = False
    error: Exception | None = None
    log: list[str] = field(default_factory=list)


def _fetch_texts(dataset: int | DirectDataset, cache_dir: Path | None) -> Fetched:
    """Decoded CSV texts of every resource file the dataset publishes. Cached
    as one ZIP-free blob per URL (<id>.bin, <id>.1.bin, …). Runs on a worker
    thread: it logs into the result so the report keeps the dataset order."""
    result = Fetched()
    dataset_id = dataset_key(dataset)
    cache_file = cache_dir / f"{dataset_id}.bin" if cache_dir else None
    try:
        if cache_file and cache_file.exists():
            raws = [cache_file.read_bytes()]
            extra = 1
            while (more := cache_file.with_name(f"{dataset_id}.{extra}.bin")).exists():
                raws.append(more.read_bytes())
                extra += 1
            result.from_cache = True
            result.log.append(f"using cached download: {cache_file} (+{len(raws) - 1})")
        else:
            raws = []
            for index, url in enumerate(resolve_csv_urls(dataset)):
                result.log.append(f"resolved URL: {url}")
                raw = download(url)
                raws.append(raw)
                if cache_file:
                    cache_file.parent.mkdir(parents=True, exist_ok=True)
                    target = cache_file if index == 0 else cache_file.with_name(f"{dataset_id}.{index}.bin")
                    target.write_bytes(raw)
        result.texts = [decode_bytes(payload) for raw in raws for payload in extract_csv_payloads(raw)]
    except (FetchError, DecodeError) as e:
        result.error = e
    return result


class SourceCollapsed(RuntimeError):
    pass


def _refuse_collapse(source: str, parsed: int, previous: list[Camera] | None) -> None:
    if previous is not None and len(previous) >= COLLAPSE_MIN_ROWS and parsed < len(previous) * COLLAPSE_RATIO:
        raise SourceCollapsed(f"{source}: {parsed} rows now against {len(previous)} kept last time")


Parsed = tuple[list[Camera], list[Unresolved], Counter]


@dataclass
class Collected:
    cameras: list[Camera] = field(default_factory=list)
    unresolved: list[Unresolved] = field(default_factory=list)
    stats: Counter = field(default_factory=Counter)
    stale: list[tuple[str, str]] = field(default_factory=list)  # source, last refreshed
    problems: list[str] = field(default_factory=list)  # for a maintainer, not just a dead host
    zones_without_section: list[str] = field(default_factory=list)  # still announced as one camera


def _last_good_rows(
    raw_dir: Path | None, parse_fn, source: str, previous: list[Camera] | None
) -> tuple[list[Parsed], str] | None:
    """What to use for a source that cannot be read today, and since when: its
    own last good file, else its rows in the previous database."""
    stored = raw_store.load(raw_dir, source)
    if stored is not None:
        try:
            parsed = [parse_fn(text, stored.fetched) for text in stored.texts]
        except SchemaError as e:
            print(f"  the stored file no longer parses: {e}")
        else:
            rows = sum(len(cameras) for cameras, _, _ in parsed)
            print(f"  RE-READING ITS LAST GOOD FILE: {rows} cameras (fetched {stored.fetched})")
            return parsed, stored.fetched
    if previous is None:
        return None
    if not previous:
        print("  NOTHING TO KEEP: the previous snapshot holds no row of this source")
        return [], "never (no rows in the previous snapshot)"
    print(f"  KEEPING PREVIOUS SNAPSHOT: {len(previous)} cameras (last seen {previous[0].last_seen})")
    return [(previous, [], Counter())], previous[0].last_seen


def _collect(args: argparse.Namespace, today: str) -> Collected:
    """Every source's rows, live or its last good ones. One bad source never
    freezes the others: a renamed column in 臺南's list cost every rider four
    weekly updates in 2026-11. Anything but an unreachable host is also handed
    to a maintainer (the workflow opens an issue and goes red after publishing)."""
    result = Collected()
    with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
        fetched = list(pool.map(lambda entry: _fetch_texts(entry[0], args.cache), DATASETS))
    for (dataset, parse_fn, source), download_result in zip(DATASETS, fetched, strict=True):
        print(f"dataset {dataset_key(dataset)}:")
        for line in download_result.log:
            print(f"  {line}")
        previous = load_previous_snapshot(args.fallback_db, source)
        try:
            if download_result.error is not None:
                raise download_result.error
            parsed = [parse_fn(text, today) for text in download_result.texts]
            if source not in args.accept_shrink and ACCEPT_ANY_SHRINK not in args.accept_shrink:
                _refuse_collapse(source, sum(len(cameras) for cameras, _, _ in parsed), previous)
        except (FetchError, DecodeError, SchemaError, SourceCollapsed) as e:
            unreachable = isinstance(e, FetchError)
            print(f"  {'FETCH FAILED' if unreachable else 'UNUSABLE'}: {e}")
            if not unreachable:
                result.problems.append(f"{source}: {e}")
            fallback = _last_good_rows(args.raw_store, parse_fn, source, previous)
            if fallback is None:
                raise
            parsed, last_refreshed = fallback
            result.stale.append((source, last_refreshed))
        else:
            if not download_result.from_cache or raw_store.load(args.raw_store, source) is None:
                raw_store.save(args.raw_store, source, download_result.texts, today)
        for cameras, unresolved, source_stats in parsed:
            print(f"  parsed {len(cameras)} cameras, {len(unresolved)} unresolved")
            result.cameras.extend(cameras)
            result.unresolved.extend(unresolved)
            result.stats.update(source_stats)
    return result


def _clean(args: argparse.Namespace, collected: Collected, section_cameras: list[Camera]) -> list[Camera]:
    """Overrides, plausibility checks, dedupe and road directions, each step
    reported. The order matters:

    - overrides match raw descriptions, so they precede the same-device
      collapse (7320 lists 台3線111.8K and 113.5K at one coordinate: after it
      only one description survives);
    - zone rows go before anything can merge a real camera into one;
    - freeway rows move to their post before the marker check, which would
      drop them, and before dedupe, so that they meet their twins there;
    - road bearings come after dedupe, which compares the sources' own tags.
    """
    cameras = collected.cameras
    overrides = load_overrides(args.overrides)
    for line in outdated_limits(cameras, overrides):
        print(f"  WARNING: speed limit changed upstream: {line}")
    cameras, dropped, unmatched = apply_overrides(cameras, overrides)
    if dropped:
        print(f"curated overrides: dropped {sum(dropped.values())} rows ({dict(dropped)})")
    from_snapshot = {cam.source for cam in cameras} & {source for source, _ in collected.stale}
    for entry in unmatched:
        # A database snapshot never holds the rows its overrides dropped.
        if entry["source"] not in from_snapshot:
            print(f"  WARNING: override matched no row — upstream changed? {entry['source']} {entry['description']!r}")

    cameras, hints = suppress_section_hint_points(cameras, section_cameras, SOURCE_7320)
    zones = sorted(key.split(":", 1) for key in hints)
    if zones:
        suppressed = [name for kind, name in zones if kind == "section_hint_suppressed"]
        print(f"zone rows replaced by curated sections: {len(suppressed)}")
        for name in suppressed:
            print(f"  {name}")
        collected.zones_without_section = [name for kind, name in zones if kind == "section_missing"]
        for name in collected.zones_without_section:
            print(f"  WARNING: average-speed zone without a section, announced as one camera: {name}")
        for name in (name for kind, name in zones if kind == "section_curated_one_way_only"):
            print(f"  WARNING: enforced both ways but curated one way only: {name}")

    cameras, same_device = collapse_id_duplicates(cameras)
    if same_device:
        print(f"same-device rows collapsed: {sum(same_device.values())} ({dict(same_device)})")

    cameras, moved = move_to_posts(cameras, FreewayPosts.load(args.freeway_posts))
    if moved:
        print("freeway rows against their kilometre post:")
        for line in moved:
            print(f"  {line}")

    cameras, dropped, report = check_freeway_markers(cameras)
    if dropped or report:
        print(f"freeway marker check: dropped {sum(dropped.values())} ({dict(dropped)})")
        for line in report:
            print(f"  {line}")

    cameras, unresolved, dropped, report = check_districts(cameras, Districts.load(args.districts))
    collected.unresolved.extend(unresolved)
    if dropped:
        print(f"district check: dropped {sum(dropped.values())} mislocated rows ({dict(dropped)})")
        for line in report:
            print(f"  {line}")

    cameras, dropped = dedupe(cameras)
    print(f"dedupe: kept {len(cameras)} ({dict(dropped)})")

    corrections, examined = load_corrections(args.road_bearings)
    if corrections:
        directed = sum(1 for cam in cameras if cam.bearing is not None)
        cameras, corrected, unmatched_corrections = apply_road_bearings(cameras, corrections)
        print(f"road bearings: {dict(corrected)} ({directed} directed cameras, {examined} examined for the table)")
        for entry in unmatched_corrections:
            print(f"  WARNING: road bearing matched no camera — moved upstream? {entry.place!r} tag {entry.tag:.0f}")
    return cameras


def _too_few(args: argparse.Namespace, count: int) -> str | None:
    """Why this build must not reach the phones, or None."""
    if count < args.min_count:
        return f"below --min-count {args.min_count}"
    if ACCEPT_ANY_SHRINK in args.accept_shrink or not args.fallback_db.exists():
        return None
    conn = sqlite3.connect(args.fallback_db)
    try:
        (previous,) = conn.execute("SELECT count(*) FROM cameras").fetchone()
    finally:
        conn.close()
    if count < previous * TOTAL_RATIO:
        return f"less than {TOTAL_RATIO:.0%} of the {previous} in the previous database"
    return None


def _age(last_refreshed: str) -> str:
    try:
        then = datetime.strptime(last_refreshed, "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc)
    except ValueError:
        return "age unknown"
    return f"{(datetime.now(timezone.utc) - then).days} days old"


def _write_summary(path: Path, cameras: list[Camera], collected: Collected) -> None:
    """The part of the report a maintainer reads in the GitHub run page."""
    lines = [f"**{len(cameras)} cameras**, {len(collected.unresolved)} unresolved rows", ""]
    if collected.problems:
        lines += ["### Needs a maintainer", "", *(f"- {line}" for line in collected.problems), ""]
    if collected.zones_without_section:
        lines += ["### Average-speed zones announced as one camera (no entry in sections.yaml)", ""]
        lines += [*(f"- {name}" for name in collected.zones_without_section), ""]
    if collected.stale:
        lines += ["### Sources on their last good copy", "", "| source | last refreshed | |", "|---|---|---|"]
        lines += [f"| {source} | {when} | {_age(when)} |" for source, when in collected.stale]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build the TW SpeedTrap camera database")
    parser.add_argument("--out", type=Path, default=Path("pipeline/out"), help="artifact output directory")
    parser.add_argument("--geojson", type=Path, default=Path("data/cameras.geojson"))
    parser.add_argument("--assets-db", type=Path, default=None, help="also copy cameras.db here (app assets)")
    parser.add_argument("--cache", type=Path, default=None, help="cache downloads in this directory")
    parser.add_argument(
        "--sections",
        type=Path,
        default=Path("pipeline/data/sections.yaml"),
        help="curated average-speed sections YAML",
    )
    parser.add_argument(
        "--fallback-db",
        type=Path,
        default=Path("app/src/main/assets/cameras.db"),
        help="previous database used to keep a source's rows when nothing better is stored for it",
    )
    parser.add_argument(
        "--raw-store",
        type=Path,
        default=raw_store.DEFAULT_DIR,
        help="last good download of every source, re-read when its host is unreachable",
    )
    parser.add_argument(
        "--districts",
        type=Path,
        default=Path("pipeline/data/districts.json"),
        help="township boundaries for the district sanity check (tools/build_districts.py)",
    )
    parser.add_argument(
        "--freeway-posts",
        type=Path,
        default=Path("pipeline/data/freeway_posts.json"),
        help="official freeway kilometre posts that misplaced rows move to (tools/build_freeway_posts.py)",
    )
    parser.add_argument(
        "--curated-points",
        type=Path,
        default=Path("pipeline/data/curated_points.yaml"),
        help="cameras transcribed from non-machine-readable lists (see the file's header)",
    )
    parser.add_argument(
        "--overrides",
        type=Path,
        default=Path("pipeline/data/overrides.yaml"),
        help="curated per-row drops (see the file's header)",
    )
    parser.add_argument(
        "--road-bearings",
        type=Path,
        default=Path("pipeline/data/road_bearings.yaml"),
        help="enforced directions corrected against the road (tools/build_road_bearings.py)",
    )
    parser.add_argument(
        "--min-count",
        type=int,
        default=2000,
        help="refuse to emit fewer cameras than this (a truncated upstream day must not reach installs)",
    )
    parser.add_argument(
        "--accept-shrink",
        action="append",
        default=[],
        metavar="SOURCE",
        # %% because argparse formats help texts; Python 3.14 checks them on start.
        help=f"accept that this source lost more than {1 - COLLAPSE_RATIO:.0%}% of its rows "
        f"(repeatable; '{ACCEPT_ANY_SHRINK}' also waives the check on the total)",
    )
    parser.add_argument(
        "--problems",
        type=Path,
        default=None,
        help="write the sources that need a maintainer here (no file when there are none)",
    )
    parser.add_argument("--summary", type=Path, default=None, help="write a Markdown summary of the run here")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    # Minute precision so a same-day data fix still reads as newer to
    # installed apps (comparison is lexicographic; content_hash, which gates
    # publishing, excludes last_seen so this never causes spurious releases).
    today = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")

    collected = _collect(args, today)
    curated_points = load_curated_points(args.curated_points, today)
    if curated_points:
        print(f"curated points: {len(curated_points)} cameras from {args.curated_points}")
        collected.cameras.extend(curated_points)
    sections, section_cameras = load_sections(args.sections, today)
    print(f"sections: {len(sections)} curated average-speed sections")
    cameras = _clean(args, collected, section_cameras) + section_cameras

    if args.summary:
        _write_summary(args.summary, cameras, collected)
    if args.problems:
        args.problems.unlink(missing_ok=True)
        if collected.problems:
            args.problems.parent.mkdir(parents=True, exist_ok=True)
            args.problems.write_text("".join(f"- {line}\n" for line in collected.problems), encoding="utf-8")

    reason = _too_few(args, len(cameras))
    if reason:
        print(
            f"\nERROR: only {len(cameras)} cameras built, {reason}; "
            "refusing to emit — a truncated upstream day must not auto-update every install."
        )
        return 1

    db_path = args.out / "cameras.db"
    write_sqlite(cameras, db_path, today, sections)
    manifest = write_manifest(cameras, db_path, args.out / "manifest.json", today, sections)
    write_geojson(cameras, args.geojson)
    write_unresolved(collected.unresolved, args.out / "unresolved.csv")
    if args.assets_db:
        args.assets_db.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(db_path, args.assets_db)

    print("\n--- report ---")
    print(f"total cameras: {len(cameras)}")
    print(f"by type: {dict(Counter(cam.type for cam in cameras))}")
    with_bearing = sum(1 for cam in cameras if cam.bearing is not None)
    with_limit = sum(1 for cam in cameras if cam.speed_limit is not None)
    print(f"with bearing: {with_bearing}, with speed limit: {with_limit}")
    print(f"top cities: {Counter(cam.city for cam in cameras).most_common(10)}")
    print(f"unresolved rows: {len(collected.unresolved)} (see {args.out / 'unresolved.csv'})")
    if collected.stale:
        print("STALE SOURCES (last good copy kept):")
        for source, last_refreshed in collected.stale:
            print(f"  {source}: last refreshed {last_refreshed} ({_age(last_refreshed)})")
    if collected.problems:
        print("NEEDS A MAINTAINER (last good rows kept, everything else updated):")
        for line in collected.problems:
            print(f"  {line}")
    notable = {k: v for k, v in collected.stats.items() if not k.startswith("bearing_both")}
    print(f"source stats: {notable}")
    print(f"data_version: {manifest['data_version']}, content_hash: {manifest['content_hash'][:12]}…")
    print(f"db: {db_path} sha256={manifest['sha256'][:12]}…")
    return 0


if __name__ == "__main__":
    sys.exit(main())
