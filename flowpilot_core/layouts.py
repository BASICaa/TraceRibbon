"""Optional presentation settings. A damaged layout must not block source browsing."""
import json
import re
import secrets

from .store import MapError, _replace, digest, encode, read_bytes

LIMIT = 256 * 1024
MODES = ("auto", "horizontal", "vertical", "radial", "free")
COLORS = ("blue", "violet", "green", "amber", "red")
KEY = r"[0-9a-z]{1,7}-[0-9a-z]{1,7}"
NODE = "n" + KEY + r"_[0-9]{1,4}"


def _check(valid):
    if not valid:
        raise MapError("invalid_layout")


def _match(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value)


def validate(layout):
    _check(isinstance(layout, dict) and set(layout) == {"mode", "base", "places", "colors", "locks", "snap"})
    _check(layout["mode"] in MODES and layout["base"] in MODES[:-1] and type(layout["snap"]) is bool)
    places, colors, locks = layout["places"], layout["colors"], layout["locks"]
    _check(isinstance(places, dict) and len(places) <= 256)
    _check(isinstance(colors, dict) and len(colors) <= 768)
    _check(isinstance(locks, list) and len(locks) <= len(places))
    for node, pair in places.items():
        _check(_match(NODE, node) and isinstance(pair, list) and len(pair) == 2)
        _check(all(type(v) in (float, int) and 12 <= v < 50000 for v in pair))
    _check(all(_match(NODE, node) and node in places for node in locks))
    _check(len(set(locks)) == len(locks))
    for key, color in colors.items():
        _check((_match(NODE, key) or _match("e" + KEY, key)) and color in COLORS)


def read_layouts(store, owner):
    if store._owner() != owner:
        raise MapError("wrong_project")
    try:
        envelope = json.loads(read_bytes(store.directory / "layouts.json", LIMIT))
        data = envelope["data"]
        _check(data["schema"] == 1 and data["project_id"] == owner)
        _check(envelope["sha256"] == digest(encode(data)))
        records = data["views"]
        _check(isinstance(records, dict) and len(records) <= 64)
        for key, record in records.items():
            _check(_match(KEY, key) and isinstance(record, dict) and set(record) == {"revision", "layout"})
            _check(_match("[0-9a-f]{32}", record["revision"]))
            validate(record["layout"])
        return records
    except FileNotFoundError:
        return {}
    except (ValueError, KeyError, TypeError, RecursionError) as exc:
        raise MapError("invalid_layout") from exc


def save_layout(store, doc, scope, revision, layout):
    _check(_match(KEY, scope))
    validate(layout)
    owner = doc["project_id"]
    target = store.directory / "layouts.json"

    def check():
        if store.read() != doc:
            raise MapError("stale_snapshot")
        if read_layouts(store, owner) != original:
            raise MapError("layout_conflict")

    if store._owner() != owner:
        raise MapError("wrong_project")
    with store._writer(owner, False):
        original = read_layouts(store, owner)
        if original.get(scope, {}).get("revision") != revision:
            raise MapError("layout_conflict")
        record = dict(revision=secrets.token_hex(16), layout=layout)
        views = {**original, scope: record}
        data = dict(schema=1, project_id=owner, views=views)
        raw = encode(dict(data=data, sha256=digest(encode(data))))
        if len(views) > 64 or len(raw) > LIMIT:
            raise MapError("layout_limit")
        _replace(target, raw, check)
        return record
