"""Static Vue single-file components using the shared HTML, CSS and JS/TS parsers."""
from pathlib import PurePosixPath
import re

from .web import _parsers, literal, text, walk


VOID = set("area base br col embed hr img input link meta param source track wbr".split())


def attributes(tag):
    return {text(attr.named_children[0]): (literal(attr.named_children[-1]), attr)
            for attr in tag.named_children if attr.type == "attribute"}


def parse(raw):
    parsers = _parsers()
    root = parsers[".html"].parse(raw).root_node
    templates, blocks = [], []
    if root.has_error:
        return None
    for part in root.named_children:
        if part.type not in ("element", "script_element", "style_element"):
            continue
        tag = part.named_children[0]
        attrs = attributes(tag)
        kind = text(tag.named_children[0])
        if kind == "template":
            if templates or "lang" in attrs or "src" in attrs:
                return None
            # The HTML grammar silently auto-closes elements that Vue requires to be paired.
            for element in walk(part):
                if element.type == "element" and element.named_children[-1].type != "end_tag":
                    start = element.named_children[0]
                    if start.type == "start_tag" and text(start.named_children[0]) not in VOID:
                        return None
            templates.append(part)
        elif kind in ("script", "style"):
            language = attrs.get("lang", ("js" if kind == "script" else "css",))[0]
            supported = ("js", "ts", "tsx", "jsx") if kind == "script" else ("css",)
            content = next((n for n in part.named_children if n.type == "raw_text"), None)
            if language not in supported or "src" in attrs or (kind == "script" and "setup" not in attrs):
                blocks.append((tag, None))
            elif content and content.text.strip():
                # Keep byte offsets in the original file for source lines, IDs and CSS URL spans.
                prefix = re.sub(rb"[^\n]", b" ", raw[:content.start_byte])
                block = parsers["."+language].parse(prefix+content.text).root_node
                if block.has_error:
                    return None
                blocks.append((tag, block))
            if len(blocks) > 16:
                return None
    return root, tuple(templates), tuple(blocks)


def index_component(graph, path, raw, parsed):
    filename = PurePosixPath(path)
    module = graph.files[path] = graph.add(path, None, "file", filename.name)
    if parsed is None:
        graph.errors.append(path)
        return
    root, templates, blocks = parsed
    component = graph.add(path, root, "component", filename.stem)
    graph.ref(module, root, "defines", "node", component)
    graph.exports[path, "default"].append(component)
    graph.parent[component] = module
    for tag, block in blocks:
        if block is None:
            graph.ref(component, tag, "uses", "dynamic", "", "Unsupported block")
        elif block.type == "stylesheet":
            graph.markup(path, component, block, ".css", raw)
        else:
            graph.script(path, component, block)
    for template in templates:
        for tag in walk(template):
            if tag.type not in ("start_tag", "self_closing_tag"):
                continue
            name = text(tag.named_children[0])
            control = graph.control(component,tag,name)
            if name == "component":
                graph.ref(component, tag, "renders", "dynamic", "", "Dynamic component")
            elif name[:1].isupper() or "-" in name:
                candidate = "".join(s[:1].upper()+s[1:] for s in name.split("-"))
                graph.ref(component, tag, "renders", "binding", candidate)
            for prop, (value, attr) in attributes(tag).items():
                if prop == "class":
                    for cls in value.split():
                        graph.ref(component, attr, "styles", "style", cls)
                elif prop in (":class", "v-bind:class"):
                    graph.ref(component, attr, "styles", "dynamic", "", "Dynamic class")
                elif prop.startswith(("@", "v-on:")):
                    match = re.fullmatch(r"([a-zA-Z_$][\w$]*)(?:\(\s*\))?", value.strip())
                    event = prop.split(".")[0]
                    graph.ref(control, attr, "handles", "binding", match[1] if match else "",
                              event if re.fullmatch(r"(?:@|v-on:)[\w:-]{1,48}", event) else "Dynamic event")
                elif name == "img" and prop == "src":
                    graph.ref(component, attr, "shows", "image", value)
                elif name == "img" and prop in (":src", "v-bind:src"):
                    graph.ref(component, attr, "shows", "binding", value if value.isidentifier() else "")
