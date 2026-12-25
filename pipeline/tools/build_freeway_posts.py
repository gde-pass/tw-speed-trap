"""One-off converter: the official 100 m freeway posts (國道百公尺里程樁,
data.gov.tw 95016) → pipeline/data/freeway_posts.json, one post every 200 m per
freeway, which twsp_pipeline/freeway_posts.py reads.

    uv run --project pipeline python pipeline/tools/build_freeway_posts.py <kml zip> [csv ...]

The dataset is one zip of KML files (resource "國道主線百公尺里程樁KML檔") plus a CSV
per later extension (國4 豐潭段, 國2甲). Every file carries the same HTML table per
post: RoadName, LR, X, Y, Z, KM (metres). Straight interpolation between posts
200 m apart stays within 12 m of the tightest freeway curve."""

import json
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

OUT = Path("pipeline/data/freeway_posts.json")
STEP_M = 200
_POST = re.compile(
    r"<TD>國([0-9]+甲?)</TD><TD>[^<]*</TD><TD>([0-9.]+)</TD><TD>([0-9.]+)</TD><TD>[^<]*</TD><TD>([0-9]+)</TD>"
)


def texts(paths: list[Path]) -> list[str]:
    out = []
    for path in paths:
        if path.suffix == ".zip":
            with zipfile.ZipFile(path) as archive:
                out += [archive.read(name).decode("utf-8") for name in archive.namelist() if name.endswith(".kml")]
        else:
            out.append(path.read_bytes().decode("utf-8-sig", "replace"))
    return out


def main(paths: list[str]) -> None:
    posts: dict[str, dict[int, tuple[float, float]]] = defaultdict(dict)
    for text in texts([Path(p) for p in paths]):
        for road, lon, lat, metres in _POST.findall(text):
            posts[road].setdefault(int(metres), (round(float(lat), 5), round(float(lon), 5)))
    table = {}
    for road, by_metre in sorted(posts.items()):
        last = max(by_metre)
        table[road] = [[m / 1000, *by_metre[m]] for m in sorted(by_metre) if m % STEP_M == 0 or m == last]
        print(f"國道{road}: {len(table[road])} of {len(by_metre)} posts, km {min(by_metre) / 1000}–{last / 1000}")
    lines = ",\n".join(f'"{road}": {json.dumps(rows, separators=(",", ":"))}' for road, rows in table.items())
    OUT.write_text("{\n" + lines + "\n}\n", encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
