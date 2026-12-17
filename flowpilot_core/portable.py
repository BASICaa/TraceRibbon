"""Portable walkthroughs never contain a project binding or live map objects."""
from html import escape
import json
from textwrap import wrap
from pathlib import Path
import re
import secrets

from .store import MapError
from .changes import reviewed_outcome, outcome_text

FORMAT = "flowpilot.walkthrough/1"
LIMITS = {"question": 400, "audience": 100, "title": 100, "claim": 600, "why": 240}
SENSITIVE = re.compile(
    r"(?i)(?:[a-z]:[\\/]|\\\\|(?:^|\s)[/~][^\s/]+/|https?://|"
    r"\b(?:password|api[_-]?key|token|secret)\s*[:=]|bearer\s+\S+|"
    r"\b(?:sk-|ghp_)[\w-]{12,}|-----BEGIN [\w ]*PRIVATE KEY|"
    r"[\x00-\x08\x0b-\x1f\u202a-\u202e\u2066-\u2069\ud800-\udfff])")


def _prose(record, key):
    value = record[key]
    if not isinstance(value, str) or not value.strip() or len(value) > LIMITS[key]:
        raise MapError("invalid_portable")
    if SENSITIVE.search(value):
        raise MapError("sensitive_text")
    return value


def project_route(app, route_id, selected, results=None):
    route = app.doc["work"].get(route_id)
    if not route or route["type"] != "walkthrough":
        raise MapError("unknown_reference")
    if not isinstance(selected, list) or not 1 <= len(selected) <= 24:
        raise MapError("invalid_selection")
    stops = [s for s in route["stops"] if s["id"] in selected]
    if [s["id"] for s in stops] != selected:
        raise MapError("invalid_selection")
    if results is None:
        results = []
    if not isinstance(results, list) or results != [key for key in selected if key in results]:
        raise MapError("invalid_selection")
    public = dict(format=FORMAT, question=_prose(route, "question"),
                  audience=_prose(route, "audience"), stops=[])
    for stop in stops:
        if stop["status"] != "current":
            raise MapError("review_required")
        refs = []
        for key in stop["anchors"]:
            symbol = app.symbol(key)
            # Never include paths, import prefixes or local symbol identifiers.
            label = "module" if symbol["kind"] == "module" else symbol["name"].rsplit(".", 1)[-1]
            if not label.isidentifier() or len(label) > 120:
                raise MapError("invalid_portable")
            refs.append(dict(name=label, line=symbol["line"]))
        public["stops"].append(dict(title=_prose(stop, "title"), claim=_prose(stop, "claim"),
                                    why=_prose(stop, "why"), references=refs))
        if stop["id"] in results:
            outcome = reviewed_outcome(stop, app.version["snapshot_id"])
            if not outcome:
                raise MapError("review_required")
            public["stops"][-1]["outcome"] = outcome
    return public


def validate(public, *, html=False):
    """Accept only a detached, versioned set of reader fields."""
    def fields(record, keys):
        if not isinstance(record, dict) or set(record) != set(keys.split()):
            raise MapError("invalid_portable")

    def items(value, limit):
        if not isinstance(value, list) or not 1 <= len(value) <= limit:
            raise MapError("invalid_portable")
        return value

    fields(public, "format question audience stops")
    if public["format"] != FORMAT:
        raise MapError("unsupported_version")
    _prose(public, "question")
    _prose(public, "audience")
    for stop in items(public["stops"], 24):
        if html and isinstance(stop, dict) and "outcome" in stop:
            fields(stop, "title claim why references outcome")
            text = stop["outcome"]
            if not isinstance(text, str):
                raise MapError("invalid_portable")
            line = re.search(r"test line ([0-9]{1,9})", text)
            if text != outcome_text(int(line[1]) if line else None):
                raise MapError("invalid_portable")
        else:
            fields(stop, "title claim why references")
        for key in ("title", "claim", "why"):
            _prose(stop, key)
        for ref in items(stop["references"], 8):
            fields(ref, "name line")
            label = ref["name"]
            if (not isinstance(label, str) or not label.isidentifier() or len(label) > 120
                    or type(ref["line"]) is not int or not 1 <= ref["line"] <= 2**31-1):
                raise MapError("invalid_portable")
    return public


def detached(raw):
    if not isinstance(raw, bytes) or len(raw) > 512_000:
        raise MapError("invalid_portable")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise MapError("invalid_portable") from None
    return validate(data)


def region(public):
    return [dict(title=s["title"], **s["references"][0]) for s in public["stops"]]


def diagram(public):
    # This is narrative order. Never imply that consecutive stops call each other.
    parts = []
    top = 16
    for i, record in enumerate(region(public), 1):
        title = wrap(record["title"], width=37)
        location = wrap(record["name"] + " · L" + str(record["line"]), width=48)
        height = 40 + 28 * len(title) + 22 * len(location)
        if i > 1:
            parts.append(f'<path d="M56 {top-20}v20" stroke="#aabde3" stroke-width="3"/>')
        parts.append(f'<rect x="16" y="{top}" width="728" height="{height}" rx="14" fill="#21252e"/>')
        parts.append(f'<circle cx="56" cy="{top+34}" r="22" fill="#aabde3"/>')
        parts.append(f'<text x="56" y="{top+41}" text-anchor="middle" fill="#18243b">{i}</text>')
        y = top + 36
        for line in title:
            parts.append(f'<text x="96" y="{y}" font-weight="600">{escape(line)}</text>')
            y += 28
        for line in location:
            parts.append(f'<text x="96" y="{y}" fill="#aabde3" font-size="16">{escape(line)}</text>')
            y += 22
        top += height + 20
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="760" height="{top}" '
            f'viewBox="0 0 760 {top}" font-family="monospace" font-size="20" fill="#eef0f4">'
            + "".join(parts) + "</svg>")


def reader(public):
    template = Path(__file__).with_name("reader.html").read_text(encoding="utf-8")
    data = json.dumps(public, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    return template.replace("<!--REVIEWED-->", data)


def render(public, kind):
    validate(public, html=kind == "html")
    if kind == "flowpilot":
        return json.dumps(public, ensure_ascii=False, indent=2)
    if kind == "svg":
        return diagram(public)
    if kind == "html":
        return reader(public)
    raise MapError("invalid_format")


class Sharing:
    _review = None

    def share(self, route_id, selected, kind="html", approval=None, results=None):
        self.project._fresh(self.version["snapshot_id"])
        if results and kind != "html":
            raise MapError("invalid_format")
        public = project_route(self, route_id, selected, results)
        if kind not in ("html", "svg", "flowpilot"):
            raise MapError("invalid_format")
        binding = (self.version, route_id, selected, kind, public)
        if approval is None:
            token = secrets.token_hex(18)
            self._review = (token, binding)
            return dict(inventory=region(public) if kind == 'svg' else public, approval=token)
        if self._review != (approval, binding):
            raise MapError("preview_required")
        self._review = None
        return dict(filename="walkthrough." + kind, content=render(public, kind))
