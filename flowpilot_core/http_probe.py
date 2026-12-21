"""Run a fixed local browser fixture and retain only typed parent relationships."""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import subprocess

from .runtime import Recording

SCRIPT=Path(__file__).resolve().parents[1]/"checks/http-probe.mjs"


def normalize(rows,source):
    lines=source.splitlines()
    trace=Recording(secrets.token_hex(16),hashlib.sha256(source.encode()).hexdigest(),
                    {SCRIPT.name:len(lines)},consent=True)
    for i,row in enumerate(rows,1):
        adapter=row["adapter"]
        server=adapter=="server"
        marker="recordStep(e.name" if row.get("caught") else (("mark('server','receive'" if row["kind"]=="receive" else "mark('server',code") if server else {
            "request":"recordStep('request'","retry":"recordStep('retry'","timeout":"recordStep(e.name",
        }.get(row["kind"],"recordStep(kind"))
        line=next((i for i,s in enumerate(lines,1) if marker in s),0)
        trace.append(trace.run,trace.snapshot,i,adapter,row["kind"],SCRIPT.name,line,
                     process=2 if server else 1,parent=row["parent"],correlation=row["correlation"])
        if not trace.active:
            break
    trace.stop()
    return trace.export()


def capture(*,consent=False):
    if consent is not True:
        raise PermissionError("Explicit consent required")
    source=SCRIPT.read_text(encoding="utf8")
    result=subprocess.run(["node",str(SCRIPT),"--record"],capture_output=True,timeout=45,check=True)
    if SCRIPT.read_text(encoding="utf8")!=source:
        raise ValueError("Source changed")
    return normalize(json.loads(result.stdout),source)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--record",action="store_true",required=True)
    cli.add_argument("--output",required=True)
    args=cli.parse_args()
    data=capture(consent=args.record)
    with open(args.output,"x",encoding="utf8") as out:
        json.dump(data,out)
