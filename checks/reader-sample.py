"""Make a fresh, disposable local package and a separate set of portable samples."""
from pathlib import Path
import shutil
import sys

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from flowpilot_core.bundle import build
from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project
from flowpilot_core.portable import detached
from xml.etree import ElementTree


def create(folder):
    folder.mkdir()
    shop = folder / "Shop"
    shutil.copytree(BASE / "study/fixtures/delivery", shop)
    doc, _ = Project(shop).refresh()
    app = Explorer(shop, doc["project_id"])
    app.refresh()
    story = [
        ("orders.estimate", "Start with the estimate",
         "A $55 order qualifies for free delivery in the estimate. The estimate passes the full $55 to fee.",
         "At checkout the customer applies $8 of credit. Which amount reaches the fee rule now?"),
        ("orders.checkout", "Credit changes the amount",
         "Checkout subtracts the credit first. The same order now sends $47 to fee because $55 − $8 = $47.",
         "Compare $55 and $47 with the same delivery threshold."),
        ("parcel.fee", "One threshold, two fees",
         "Delivery is free at $50 or more. At $55 the fee is $0. At $47 the fee is $6.",
         "The policy question is whether delivery eligibility should use the amount before or after credit.")
    ]
    route = None
    rule = app.search("parcel.fee")["items"][0]["id"]
    for name, title, claim, why in story:
        primary = app.search(name)["items"][0]
        assert primary["name"] == name
        args = dict(title=title, claim=claim, why=why, note="PRIVATE_NOTE",
                    ids=list(dict.fromkeys([primary["id"], rule])))
        if route is None:
            args.update(question="Why did a $6 delivery fee appear?", audience="New developer")
        route = app.walk("add" if route else "create", route_id=route and route["id"], **args)["tour"]
    app.walk("go", route_id=route["id"], stop=route["stops"][0]["id"])
    package = build(shop, folder / "flowpilot-explorer")
    out = folder / "Examples"
    out.mkdir()
    shutil.copyfile(package / "detached.html", out / "detached.html")
    for kind in ("html", "flowpilot", "svg"):
        args = dict(route_id=route["id"], selected=[s["id"] for s in route["stops"]], kind=kind)
        preview = app.share(**args)
        if kind != "svg":
            assert [s["title"] for s in preview["inventory"]["stops"]] == [row[1] for row in story]
        data = app.share(**args, approval=preview["approval"])["content"].encode()
        for marker in ["PRIVATE_NOTE", "parking", "orders.py", "parcel.py", "def fee", "subtotal - credit",
                       "map_action", app.expected, route["id"], str(shop)]:
            if marker.encode() in data:
                raise RuntimeError("Unexpected private data")
        if kind == "flowpilot":
            assert detached(data) == preview["inventory"]
        if kind == "svg":
            ElementTree.fromstring(data)
        (out / ("delivery." + kind)).write_bytes(data)
    print(out)


if __name__ == "__main__":
    create(Path(sys.argv[1]).resolve())
