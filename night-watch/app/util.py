"""Small shared helpers: the MISSING sentinel, dotted-path lookup, strict JSON typing, timestamps."""
from __future__ import annotations

import json
import re
from datetime import date, datetime

MISSING = object()  # a fact that is absent or null

TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def get_path(obj, path: str):
    """Value at a dotted path, or MISSING if any part is absent or the value is null."""
    cur = obj
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return MISSING
        cur = cur[part]
    return MISSING if cur is None else cur


def is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def jtype(v) -> str:
    """JSON type name. Booleans are not numbers."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, (int, float)):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    if isinstance(v, dict):
        return "object"
    return "other"


def jeq(a, b) -> bool:
    """Strictly typed equality: values of different JSON types are never equal."""
    return jtype(a) == jtype(b) and a == b


def jkey(v):
    """Hashable key for distinct-counting where values of different types differ."""
    t = jtype(v)
    if t in ("array", "object"):
        return (t, json.dumps(v, sort_keys=True))
    return (t, v)


def parse_ts(s) -> int | None:
    """Epoch seconds for a 'YYYY-MM-DDTHH:MM:SS+06:00' timestamp, or None if malformed."""
    if not isinstance(s, str) or not TS_RE.match(s):
        return None
    try:
        return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%S%z").timestamp())
    except ValueError:
        return None


def parse_date(s) -> date | None:
    if not isinstance(s, str) or not DATE_RE.match(s):
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def ts_hour(ts: str) -> int:
    """Hour on a Dhaka clock. Timestamps are always sent in +06:00, so it's the literal hour."""
    return int(ts[11:13])


def ts_date(ts: str) -> date:
    return date.fromisoformat(ts[:10])


def hour_bucket(ts: str) -> str:
    """The Dhaka clock hour an event happened in, e.g. '2026-12-10T23'."""
    return ts[:13]
