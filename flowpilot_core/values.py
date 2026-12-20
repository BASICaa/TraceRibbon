"""Reviewed runtime fields and private, memory-only observations."""
import ast
from difflib import SequenceMatcher
import re
import secrets
from time import monotonic

from .store import MapError
from .trace_worker import scalar

LIMIT = 96
SENSITIVE = re.compile(
    r"password|passwd|passcode|pwd|secret|token|key|auth|credential|cookie|session|bearer|"
    r"email|phone|address|account|card|pin|ssn|salt|hash|private|signature|otp|access|env|user|customer", re.I)


def allowed(name):
    return (re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,39}", name)
            and name not in ("self", "cls") and not SENSITIVE.search(name))


def simple(node, fields):
    """Static labels only. Do not execute or re-evaluate application expressions."""
    for term in ast.walk(node):
        if isinstance(term, ast.Name):
            if term.id not in fields:
                return False
        elif isinstance(term, ast.Constant):
            if not scalar(term.value) or (type(term.value) in (int, float) and abs(term.value) > 9999):
                return False
        elif not isinstance(term, (ast.BinOp, ast.UnaryOp, ast.IfExp, ast.Compare, ast.BoolOp,
                                   ast.operator, ast.unaryop, ast.cmpop, ast.boolop, ast.Load)):
            return False
    return True


def policy(app, symbol_id):
    item = app.card(symbol_id)
    path, line = item["path"], item["line"]
    if item["kind"] not in ("function", "method") or sum(
            s["path"] == path and s["name"] == item["name"] for s in app.symbols.values()) != 1:
        raise MapError("invalid_scope")
    tree = ast.parse(app._current_files([symbol_id])[path])
    fn = next((n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.lineno == line), None)
    if (not fn or fn.decorator_list or SENSITIVE.search(fn.name)
            or any(isinstance(n, (ast.Yield, ast.YieldFrom, ast.Global, ast.Nonlocal))
                   for n in ast.walk(fn))):
        raise MapError("invalid_scope")
    args = fn.args
    names = [a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)]
    inputs = [n for n in names if allowed(n)][:6]
    fields = inputs.copy()
    statements = sorted((n for n in ast.walk(fn) if isinstance(n, ast.stmt) and n is not fn),
                        key=lambda n: n.lineno)
    # A nested scope, indirect read or suspicious reference narrows this policy to inputs.
    restricted = any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda,
                                    ast.Call, ast.Attribute, ast.Subscript, ast.Import, ast.ImportFrom))
                     and n is not fn or isinstance(n, ast.Name) and not allowed(n.id)
                     for n in ast.walk(fn))
    labels, outputs = {}, []
    if not restricted:
        for stmt in statements:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                target = stmt.targets[0]
                if (isinstance(target, ast.Name) and allowed(target.id) and simple(stmt.value, fields)
                        and target.id not in fields and len(fields) < 6):
                    fields.append(target.id)
            if isinstance(stmt, ast.Return):
                outputs.append(stmt.value is None or simple(stmt.value, fields))
            if isinstance(stmt, (ast.Assign, ast.Return)) and stmt.value and simple(stmt.value, fields):
                labels[stmt.lineno] = ast.unparse(stmt.value)[:160]
            if isinstance(stmt, ast.If) and simple(stmt.test, fields):
                labels[stmt.lineno] = ast.unparse(stmt.test)[:160]
    if outputs and all(outputs):
        fields.append("return")
    if not fields:
        raise MapError("invalid_scope")
    return dict(target=item, inputs=inputs, fields=fields, excluded=[n for n in names if n not in inputs],
                limit=LIMIT, labels=labels, review=secrets.token_hex(18))


def pending(session, app, ticket):
    request = session.pending
    if not request or ticket != request["ticket"]:
        raise MapError("preview_required")
    if monotonic() >= request["deadline"] or app.version != request["version"]:
        raise MapError("expired_request")
    return request


def review(session, app, ticket, symbol_id):
    request = pending(session, app, ticket)
    request.pop("capture", None)
    request.pop("review", None)
    plan = policy(app, symbol_id)
    request["review"] = plan
    return {k: v for k, v in plan.items() if k != "labels"}


def consent(session, app, ticket, review, fields):
    request = pending(session, app, ticket)
    plan = request.get("review")
    if (not plan or review != plan["review"] or not isinstance(fields, list)
            or not fields or len(fields) > len(plan["fields"])
            or any(k not in plan["fields"] for k in fields) or len(set(fields)) != len(fields)):
        raise MapError("preview_required")
    app.project._fresh(app.version["snapshot_id"])
    request["capture"] = request.pop("review") | dict(fields=fields.copy())
    return dict(name=plan["target"]["name"], fields=fields.copy())


def worker_scope(plan):
    target = plan["target"]
    return dict(path=target["path"], line=target["line"], name=target["name"].split(".")[-1],
                fields=plan["fields"], inputs=plan["inputs"], limit=LIMIT)


def validate(samples, events, plan):
    if not isinstance(samples, list) or len(samples) > LIMIT:
        raise ValueError()
    clean = {}
    for index, values in samples:
        if (type(index) is not int or not 0 <= index < len(events) or index in clean
                or events[index]["symbol"] != plan["target"]["id"] or not isinstance(values, dict)):
            raise ValueError()
        for name, box in values.items():
            if (name not in plan["fields"] or not isinstance(box, list) or len(box) > 1
                    or (box and not scalar(box[0])) or (name == "return" and events[index]["kind"] != "return")):
                raise ValueError()
        clean[index] = values
    return clean


def current(session, app, run_id):
    run = session.last
    if (session.process or not run or run["id"] != run_id or not session.captures
            or session.captures[-1]["run"] is not run):
        raise MapError("expired_request")
    app.project._fresh(run["snapshot"])
    return session.captures[-1]


def visits(session, app, run_id):
    latest = current(session, app, run_id)
    target = latest["policy"]["target"]
    entries = []
    for record in session.captures:
        plan, run = record["policy"], record["run"]
        if plan["target"]["id"] != target["id"]:
            continue
        for i, event in enumerate(run["events"]):
            if event.get("gap") or event["kind"] != "call" or event["symbol"] != target["id"]:
                continue
            caller = run["events"][i-1] if i and event["parent"] == run["events"][i-1]["invocation"] else None
            entries.append(dict(key=run["id"]+"."+str(i), latest=record is latest, entry=run["entry"],
                                invocation=event["invocation"], snapshot=run["snapshot"][:10],
                                caller=caller["path"]+" · L"+str(caller["line"]) if caller else None,
                                capped=i not in record["samples"]))
    return dict(target=target, visits=entries, limited=any(
        c["run"]["incomplete"] or sum(e["symbol"] == target["id"] for e in c["run"]["events"]) > LIMIT
        for c in session.captures))


def sequence(record, frame):
    """Align the selected invocation only. Recursive children have their own frames."""
    plan = record["policy"]
    steps = []
    for i, event in enumerate(record["run"]["events"]):
        if event["frame"] != frame or event.get("gap"):
            continue
        kind, line = event["kind"], event["line"]
        sample = record["samples"].get(i)
        expression = plan["labels"].get(line) if kind != "call" else None
        if kind == "call":
            fields = [k for k in plan["fields"] if k in plan["inputs"]]
        else:
            fields = [k for k in plan["fields"] if k not in plan["inputs"] and
                      (k != "return" or kind == "return")]
        cells = {}
        for name in fields:
            if sample is None or name not in sample:
                cells[name] = dict(state="missing")
            elif not sample[name]:
                cells[name] = dict(state="withheld")
            else:
                cells[name] = dict(state="observed", value=sample[name][0])
        steps.append(dict(index=i, kind=kind, line=line, expression=expression,
                          exception=event["exception"], fields=cells, capped=sample is None))
    return steps


def align(a, b, same_source):
    # Entry and exit are semantic anchors. Avoid lining up unrelated branch bodies by position.
    def anchor(step, side):
        kind = step["kind"]
        if kind in ("call", "return", "unwind"):
            return kind
        if same_source:
            return kind, step["line"]
        if step["expression"]:
            return kind, step["expression"]
        return kind, side, step["index"]

    pairs = SequenceMatcher(None, [anchor(s, 0) for s in a], [anchor(s, 1) for s in b], autojunk=False)
    for op, i, j, k, end in pairs.get_opcodes():
        if op == "equal":
            yield from zip(a[i:j], b[k:end])
        else:
            yield from ((s, None) for s in a[i:j])
            yield from ((None, s) for s in b[k:end])


def compare(session, app, run_id, left, right=None):
    catalog = visits(session, app, run_id)
    options = {v["key"]: v for v in catalog["visits"]}
    if (not isinstance(left, str) or left not in options or (right is not None and
            (not isinstance(right, str) or right not in options or right == left))
            or not options[right or left]["latest"]):
        raise MapError("invalid_scope")

    def get(key):
        run, frame = key.split(".")
        record = next(c for c in session.captures if c["run"]["id"] == run)
        return record, sequence(record, int(frame))

    before, a = get(left)
    after, b = get(right) if right else (before, [])
    same = before["run"]["snapshot"] == after["run"]["snapshot"]
    rows, first = [], None
    for x, y in align(a, b, same):
        changed = []
        unknown = []
        if x and y:
            for name in sorted(x["fields"].keys() | y["fields"].keys()):
                l = x["fields"].get(name, {})
                r = y["fields"].get(name, {})
                if l.get("state") != "observed" or r.get("state") != "observed":
                    unknown.append(name)
                elif type(l["value"]) is not type(r["value"]) or l["value"] != r["value"]:
                    changed.append(name)
            if x["exception"] and y["exception"] and x["exception"] != y["exception"]:
                changed.append("exception")
        if changed and first is None:
            first = len(rows)
        rows.append(dict(left=x, right=y, changed=changed, unknown=unknown))
    verified = False
    # A test verdict belongs to its case. Do not attach it to an unrelated pair of calls.
    if (app.baseline and before is not after and app.baseline["run"]["id"] == before["run"]["id"]
            and options[left]["caller"] and options[left]["caller"] == options[right]["caller"]):
        report = app.changes("report")
        verified = (report["verdict"] == "passed" and any(
            t["id"] == catalog["target"]["id"] and t["status"] == "modified" for t in report["targets"]))
    return dict(rows=rows, first=first, verified=verified, limited=catalog["limited"])
