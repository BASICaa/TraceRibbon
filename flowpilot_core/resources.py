"""Static resource metadata. Never load dependencies, resolve URLs or read environment values."""
import json
import posixpath
import re

IMAGES = (".png", ".jpg", ".jpeg", ".webp", ".svg")
KINDS = {"design token", "environment key", "image", "package", "class"}
PACKAGE = re.compile(r"(?:@[a-z\d][\w.-]*/)?[a-z\d][\w.-]*", re.ASCII)


def declarations(raw):
    doc = json.loads(raw)
    if not isinstance(doc, dict):
        raise ValueError
    seen = set()
    for section in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        entries = doc.get(section)
        if not isinstance(entries, dict):
            continue
        for name, value in entries.items():
            if name in seen or len(name) > 120 or not PACKAGE.fullmatch(name):
                continue
            seen.add(name)
            # Never include registry URLs, credentials, git refs, local paths or arbitrary strings.
            version = value if (isinstance(value, str) and
                                re.fullmatch(r"[~^<>= ]{0,3}v?(?:\d{1,6}|[x*])(?:\.(?:\d{1,6}|[x*])){0,2}", value)) else ""
            yield name, version, section


def library(path, spec, manifests):
    parts = spec.split("/")
    name = "/".join(parts[:2]) if spec.startswith("@") else parts[0]
    if not PACKAGE.fullmatch(name):
        return None
    directory = posixpath.dirname(path)
    while True:
        manifest = posixpath.join(directory, "package.json")
        if manifest in manifests:
            return manifests[manifest].get(name)
        if not directory:
            return None
        directory = posixpath.dirname(directory)


def local_image(path, spec):
    if (not spec.lower().endswith(IMAGES) or spec.startswith("/") or
            any(c in spec for c in "\\:?#%") or len(spec) > 260):
        return None
    name = posixpath.normpath(posixpath.join(posixpath.dirname(path), spec))
    if any(p.startswith(".") for p in name.split("/")):
        return None
    return name


def _vector(raw):
    # Decode just simple, flat drawings. Neither markup nor arbitrary attributes cross the bridge.
    from defusedxml.ElementTree import fromstring
    if len(raw) > 65536:
        raise ValueError
    root = fromstring(raw, forbid_dtd=True)
    ns = "{http://www.w3.org/2000/svg}" if root.tag.startswith("{") else ""
    if (root.tag != ns+"svg" or not 1 <= len(root) <= 128 or
            set(root.attrib) - {"width", "height", "viewBox", "fill"}):
        raise ValueError

    def number(value):
        size = float(value)
        if not -32768 <= size <= 32768:
            raise ValueError
        return size

    if "viewBox" in root.attrib:
        box = list(map(number, root.attrib["viewBox"].replace(",", " ").split()))
    else:
        box = [0, 0, number(root.get("width", "0")), number(root.get("height", "0"))]
    if len(box) != 4 or min(box[2:]) < .01:
        raise ValueError
    shapes = []
    for child in root:
        kind = child.tag.removeprefix(ns)
        allowed = {"rect": ("x", "y", "width", "height"), "circle": ("cx", "cy", "r"), "path": ("d",)}
        if kind not in allowed or len(child) or set(child.attrib) - {"fill", *allowed[kind]}:
            raise ValueError
        fill = child.get("fill", root.get("fill", "#000"))
        if not re.fullmatch(r"#[a-fA-F0-9]{3}(?:[a-fA-F0-9]{3})?|black|white|blue|red|green", fill):
            raise ValueError
        if kind == "path":
            data = child.get("d", "")
            if not re.fullmatch(r"[Mm][MmLlHhVvCcSsQqTtAaZz0-9.,+\s-]{1,4095}", data):
                raise ValueError
        else:
            data = [number(child.get(k, "0")) for k in allowed[kind]]
            if data[-1] <= 0 or (kind == "rect" and data[-2] <= 0):
                raise ValueError
        shapes.append([kind, fill, data])
    return dict(box=box, shapes=shapes)


def preview(path, raw):
    from base64 import b64encode
    from io import BytesIO
    from xml.etree.ElementTree import ParseError
    try:
        if path.lower().endswith(".svg"):
            return _vector(raw)
        from PIL import Image
        try:
            image = Image.open(BytesIO(raw), formats=("PNG", "JPEG", "WEBP"))
        except Image.DecompressionBombError:
            raise ValueError from None
        with image as img:
            if img.width * img.height > 8_000_000 or max(img.size) > 8192:
                raise ValueError
            img.thumbnail((96, 96))
            return dict(width=img.width, height=img.height,
                        pixels=b64encode(img.convert("RGBA").tobytes()).decode("ascii"))
    except ImportError:
        return dict(error="Preview decoder unavailable")
    except (ValueError, SyntaxError, OSError, OverflowError, ParseError):
        return dict(error="Preview blocked or unsupported")
