"""Resolve and download dataset resources from data.gov.tw.

Resource URLs churn (dataset 7320 moved to opdadm.moi.gov.tw at some point),
so we never hardcode them: each run asks the dataset API where the CSV
currently lives.
"""

import io
import json
import re
import ssl
import threading
import time
import urllib.parse
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import certifi
import requests
import requests.adapters

DATASET_API = "https://data.gov.tw/api/v2/rest/dataset/{dataset_id}"
USER_AGENT = "tw-speed-trap-pipeline/0.1 (+https://github.com/gde-pass/tw-speed-trap)"
TIMEOUT_S = 60
# A host in Taiwan answers a SYN in 0.3 s from anywhere; one that has not after
# this long drops the traffic (most county hosts do that to foreign addresses).
CONNECT_TIMEOUT_S = 20
# Wall clock per request. TIMEOUT_S only bounds the gap between bytes, so a
# host that drip-feeds a byte a minute never trips it (2026-09: odws.hccg.gov.tw
# and ws.yunlin.gov.tw each held one request open for about an hour). Sized
# for the ~70 MB catalog export the monthly watch downloads (6 s on a runner).
DEADLINE_S = 120
_CHUNK_BYTES = 64 * 1024
RETRIES = 3
# Time one host may waste on failed attempts before the rest of the run skips
# it. Hosts die in more ways than a connect timeout: newdatacenter.taichung
# accepts and never answers (read timeout), and a dual-stack host whose IPv4
# times out surfaces as "network unreachable" from its IPv6 address. Each was
# retried 6 x 60 s per dataset, which took the weekly job from 13 to 28 of its
# 30 allowed minutes in 2026-12.
HOST_BUDGET_S = 90
MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024
MAX_ZIP_MEMBER_BYTES = 100 * 1024 * 1024


class FetchError(RuntimeError):
    """`status` is the HTTP status when the host did answer: 404 means the
    resource moved, no status that the host cannot be reached from here."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class _DeadlineExceeded(Exception):
    pass


# Intermediates some .gov.tw hosts leave out of their handshake.
# ws.kinmen.gov.tw sends only its leaf (issued by TWCA Secure SSL CA); curl
# fetches the missing link through the AIA URL but OpenSSL does not, so the
# chain to certifi's TWCA Global Root CA never builds. Loading the
# intermediate into the store lets OpenSSL complete the chain. Trust still
# rests on the certifi root: the file was chain-verified against it when
# bundled and expires 2030-10-16.
# Every *.pem in certs/ is an intermediate some .gov.tw host omits (the header
# of each file names the host and the chain verification); the leaf's AIA
# CA-Issuers URL is where a new one comes from when a host renews under a
# different sub-CA (odws.hccg.gov.tw did in 2026-10, ws.kinmen.gov.tw in
# 2026-12). Those URLs are plain http: what makes a file trustworthy is that it
# chains to a certifi root, so OpenSSL must insist on that — Python 3.13 turns
# on partial chains, which would accept any bundled file as a root of its own.
_EXTRA_CA_DIR = Path(__file__).with_name("certs")


def _ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    ctx.verify_flags &= ~(ssl.VERIFY_X509_STRICT | ssl.VERIFY_X509_PARTIAL_CHAIN)
    for bundle in sorted(_EXTRA_CA_DIR.glob("*.pem")):
        ctx.load_verify_locations(cafile=str(bundle))
    return ctx


class _RelaxedStrictnessAdapter(requests.adapters.HTTPAdapter):
    """Taiwanese government certificates (GRCA-issued, e.g. tgos.tw) often
    lack the Subject Key Identifier extension, which Python 3.13's default
    VERIFY_X509_STRICT rejects. Keep chain-of-trust verification (against
    the same certifi bundle requests normally uses, plus the bundled
    intermediates above); drop only the format-strictness flag. Resource
    hosts churn between runs, so this is mounted for the whole session
    rather than a hardcoded host list."""

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = _ssl_context()
        return super().init_poolmanager(*args, **kwargs)


_session = requests.Session()
_session.mount("https://", _RelaxedStrictnessAdapter())


# Some .gov.tw hosts (tgos.tw in particular) reject unfamiliar user agents /
# cloud-runner traffic with 403; a browser-like identity gets through.
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


# Hosts written off for the rest of this run. Some municipal file hosts
# (data.kcg.gov.tw) silently drop GitHub-runner traffic; without this, six
# datasets on one dead host would each burn RETRIES × 2 × TIMEOUT_S before
# their snapshot fallback kicks in.
_timed_out_hosts: set[str] = set()
_wasted_s: dict[str, float] = defaultdict(float)

# Datasets are fetched in parallel, but never two requests at once to one
# host: polite, and the second dataset of a dead host then finds it written
# off instead of waiting for its own timeout.
_host_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
_host_locks_guard = threading.Lock()


def _host_lock(host: str) -> threading.Lock:
    with _host_locks_guard:
        return _host_locks[host]

# One transient timeout against the dataset API itself must never write off
# every remaining dataset (and, in dataset-watch, must never make all used
# datasets read as delisted).
_NEVER_BLACKLIST = {"data.gov.tw", "www.data.gov.tw"}


def _read_body(resp: requests.Response, url: str, started: float) -> bytes:
    """Stream the body under the wall-clock deadline. read1 hands back
    whatever the socket has as soon as anything arrives, so the clock is
    checked per network read, not per filled 64 KiB buffer; the size cap is
    enforced as bytes accumulate instead of after a full download."""
    chunks: list[bytes] = []
    size = 0
    while True:
        chunk = resp.raw.read1(_CHUNK_BYTES, decode_content=True)
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)
        size += len(chunk)
        if size > MAX_DOWNLOAD_BYTES:
            raise FetchError(f"{url}: response larger than {MAX_DOWNLOAD_BYTES} bytes")
        if time.monotonic() - started > DEADLINE_S:
            raise _DeadlineExceeded(f"{size} bytes after {DEADLINE_S} s wall clock")


def _get(url: str) -> bytes:
    """GET body with retries, a browser-identity fallback, per-host fast-fail
    and a per-request wall-clock deadline."""
    host = urllib.parse.urlsplit(url).hostname or ""
    with _host_lock(host):
        return _get_from(host, url)


def _get_from(host: str, url: str) -> bytes:
    if host in _timed_out_hosts:
        raise FetchError(f"skipping {url}: {host} already timed out this run")
    last_error: Exception | None = None
    for attempt in range(RETRIES):
        for headers in (
            {"User-Agent": USER_AGENT},
            {"User-Agent": BROWSER_UA, "Referer": "https://data.gov.tw/"},
        ):
            started = time.monotonic()
            try:
                timeout = (CONNECT_TIMEOUT_S, TIMEOUT_S)
                with _session.get(url, headers=headers, timeout=timeout, stream=True) as resp:
                    resp.raise_for_status()
                    return _read_body(resp, url, started)
            except requests.exceptions.ConnectTimeout as e:
                if host not in _NEVER_BLACKLIST:
                    _timed_out_hosts.add(host)
                raise FetchError(f"failed to fetch {url}: {e}") from e
            except _DeadlineExceeded as e:
                # A drip-feeding host is not a transient fault: each retry
                # would burn another DEADLINE_S, so write it off like a
                # connect timeout.
                if host not in _NEVER_BLACKLIST:
                    _timed_out_hosts.add(host)
                raise FetchError(f"failed to fetch {url}: {e}") from e
            except FetchError:
                raise  # size cap: the next attempt would be just as large
            except Exception as e:  # noqa: BLE001 - retry on any transport error
                last_error = e
                _wasted_s[host] += time.monotonic() - started
                if _wasted_s[host] >= HOST_BUDGET_S and host not in _NEVER_BLACKLIST:
                    _timed_out_hosts.add(host)
                    raise FetchError(f"failed to fetch {url}: {e} (host written off)") from e
        if attempt < RETRIES - 1:
            time.sleep(2**attempt)
    response = getattr(last_error, "response", None)
    raise FetchError(f"failed to fetch {url}: {last_error}", getattr(response, "status_code", None))


def _get_json(url: str) -> dict:
    body = _get(url)
    try:
        return json.loads(body)
    except ValueError as e:
        # A maintenance page served with status 200 is an unreachable host,
        # not a reason to lose the whole week's build.
        raise FetchError(f"{url}: not JSON ({body[:60]!r})") from e


def split_resource_urls(field: str) -> list[str]:
    """One resourceDownloadUrl field can hold several files: 臺東 178734
    publishes its fixed, tech and section lists as three URLs joined with
    blank CRLF lines. Each URL is a separate download."""
    return [part.strip() for part in re.split(r"\s+", field or "") if part.strip().lower().startswith("http")]


@dataclass(frozen=True)
class DirectDataset:
    """A dataset served only by a county portal that data.gov.tw does not
    index (宜蘭's lists live on opendata.e-land.gov.tw alone). `key` names the
    cache file and the build log line, `portal` the host the About screen
    credits, `urls` the CSV resources (one download each)."""

    key: str
    portal: str
    urls: tuple[str, ...]


def resolve_csv_urls(dataset: "int | DirectDataset") -> list[str]:
    """Ask the data.gov.tw v2 API for the current CSV resource URL(s); a
    DirectDataset carries its own."""
    if isinstance(dataset, DirectDataset):
        return list(dataset.urls)
    dataset_id = dataset
    data = _get_json(DATASET_API.format(dataset_id=dataset_id))
    if not data.get("success"):
        raise FetchError(f"dataset API returned success=false for {dataset_id}")
    try:
        distributions = data["result"]["distribution"]
    except (KeyError, TypeError) as e:
        # A shape change must stay a FetchError so the snapshot fallback applies.
        raise FetchError(f"dataset API response shape changed for {dataset_id}: {e!r}") from e
    candidates = [
        (str(dist.get("resourceDescription") or ""), urls)
        for dist in distributions
        if (dist.get("resourceFormat") or "").upper() == "CSV"
        and (urls := split_resource_urls(dist.get("resourceDownloadUrl") or ""))
    ]
    if not candidates:
        raise FetchError(f"no CSV resource found for dataset {dataset_id}")
    return _latest_edition(candidates)


_EDITION = re.compile(r"第\s*([0-9]+|[一二三四五六七八九十])\s*次")
_EDITION_NUMERALS = {n: i for i, n in enumerate("一二三四五六七八九十", start=1)}


def _latest_edition(candidates: list[tuple[str, list[str]]]) -> list[str]:
    """URLs of the resource to read when a dataset lists several CSVs.

    高雄 publishes every announcement of the year side by side, in no order
    (「…設置地點第1次公告」, 「第4次公告」, 「第3次公告」…): the highest number is the
    list in force. Anything else keeps the first resource — the others are
    statistics (臺北 130111) or the same file again (臺中 83881)."""

    def edition(description: str) -> int | None:
        m = _EDITION.search(description)
        return None if m is None else _EDITION_NUMERALS.get(m[1]) or int(m[1])

    numbered = [(number, urls) for text, urls in candidates if (number := edition(text)) is not None]
    if len(numbered) == len(candidates):
        return max(numbered, key=lambda c: c[0])[1]
    return candidates[0][1]


def resolve_csv_url(dataset: "int | DirectDataset") -> str:
    """First CSV resource URL of the dataset (see resolve_csv_urls)."""
    return resolve_csv_urls(dataset)[0]


def download(url: str) -> bytes:
    return _get(url)


def extract_csv_payloads(data: bytes) -> list[bytes]:
    """Return raw CSV bytes. Transparently unwraps ZIP archives, tolerating
    Big5/CP950-encoded member filenames (seen on tgos.tw archives)."""
    if not data.startswith(b"PK\x03\x04"):
        return [data]
    payloads = []
    try:
        zf = zipfile.ZipFile(io.BytesIO(data), metadata_encoding="cp437")
    except zipfile.BadZipFile as e:
        raise FetchError(f"corrupt ZIP archive: {e}") from e
    for info in zf.infolist():
        name = info.filename
        if info.flag_bits & 0x800 == 0:  # not UTF-8 flagged: try CP950
            try:
                name = info.filename.encode("cp437").decode("cp950")
            except (UnicodeEncodeError, UnicodeDecodeError):
                pass
        if not name.lower().endswith(".csv"):
            continue
        if name.lower().rsplit("/", 1)[-1] == "manifest.csv":  # tgos.tw metadata file
            continue
        if info.file_size > MAX_ZIP_MEMBER_BYTES:
            raise FetchError(f"ZIP member {name} decompresses to {info.file_size} bytes; refusing")
        payloads.append(zf.read(info))
    if not payloads:
        raise FetchError("ZIP archive contained no usable CSV member")
    return payloads
