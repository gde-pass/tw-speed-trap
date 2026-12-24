"""Last good download of every source (pipeline/data/raw), committed with the
data so an unreachable host costs a rider nothing.

The previous database is a poor fallback on its own: it holds a source's rows
after dedupe, so a pole that had been merged into another agency's row is not
there, and it vanished from every phone the week that other agency dropped it
(大中一路/鼎中路口, 2026-11: 7320 dropped it, 高雄's own list still has it, its host
only answers from Taiwan). Re-parsing the source's own file loses nothing, and
a parser fix reaches the sources a runner cannot fetch.

Files are the decoded text, UTF-8, one per resource; index.json remembers when
each was fetched, which becomes `last_seen` for rows restored from it."""

import json
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DIR = Path("pipeline/data/raw")
_INDEX = "index.json"


@dataclass(frozen=True)
class Stored:
    texts: list[str]
    fetched: str


def _file(directory: Path, key: str, position: int) -> Path:
    stem = key.replace(":", "-")
    return directory / (f"{stem}.csv" if position == 0 else f"{stem}.{position}.csv")


def _read_index(directory: Path) -> dict[str, dict]:
    path = directory / _INDEX
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def load(directory: Path | None, key: str) -> Stored | None:
    if directory is None:
        return None
    entry = _read_index(directory).get(key)
    if entry is None:
        return None
    files = [_file(directory, key, position) for position in range(entry["files"])]
    if not all(path.exists() for path in files):
        return None
    # newline="" keeps the CRLF inside quoted cells exactly as published.
    texts = []
    for path in files:
        with open(path, encoding="utf-8", newline="") as f:
            texts.append(f.read())
    return Stored(texts, entry["fetched"])


def save(directory: Path | None, key: str, texts: list[str], fetched: str) -> None:
    if directory is None:
        return
    directory.mkdir(parents=True, exist_ok=True)
    index = _read_index(directory)
    for position, text in enumerate(texts):
        with open(_file(directory, key, position), "w", encoding="utf-8", newline="") as f:
            f.write(text)
    for position in range(len(texts), index.get(key, {}).get("files", 0)):
        _file(directory, key, position).unlink(missing_ok=True)
    index[key] = {"fetched": fetched, "files": len(texts)}
    payload = json.dumps(dict(sorted(index.items())), ensure_ascii=False, indent=1)
    (directory / _INDEX).write_text(payload + "\n", encoding="utf-8")
