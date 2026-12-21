"""Opt-in headless Godot 4 signal fixture. No user project is opened."""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import subprocess
import tempfile

from .runtime import Recording

SCRIPT = """extends SceneTree
signal ping
class Receiver extends Node:
    func heard():
        print("TR delivery ", get_instance_id())

func _initialize():
    call_deferred("exercise")

func exercise():
    var scene = Node.new()
    root.add_child(scene)
    current_scene = scene
    print("TR enter ", scene.get_instance_id())
    var first = Receiver.new()
    var second = Receiver.new()
    for receiver in [first, second]:
        scene.add_child(receiver)
        print("TR enter ", receiver.get_instance_id())
        if ping.connect(receiver.heard, CONNECT_DEFERRED) == OK:
            print("TR connect ", receiver.get_instance_id())
    ping.disconnect(second.heard)
    if not ping.is_connected(second.heard):
        print("TR disconnect ", second.get_instance_id())
    print("TR emit ", scene.get_instance_id())
    ping.emit()
    await process_frame
    await process_frame
    for receiver in [first, second]:
        var rid = receiver.get_instance_id()
        receiver.free()
        print("TR exit ", rid)
    var old = scene.get_instance_id()
    scene.free()
    print("TR exit ", old)
    var next = Node.new()
    root.add_child(next)
    current_scene = next
    print("TR transition ", current_scene.get_instance_id())
    quit()
"""


# This fixture has a fixed lifecycle. Never fill in missing deliveries.
ORDER = "enter:1 enter:2 connect:2 enter:3 connect:3 disconnect:3 emit:1 delivery:2 exit:2 exit:3 exit:1 transition:4".split()


def parse(stdout):
    lines=SCRIPT.splitlines()
    trace=Recording(secrets.token_hex(16),hashlib.sha256(SCRIPT.encode()).hexdigest(),
                    {"probe.gd":len(lines)},consent=True)
    ids={}
    emission=None
    for row in stdout.splitlines():
        if not row.startswith("TR "):
            continue
        parts=row.split()
        if len(parts)!=3 or not parts[2].lstrip("-").isdigit():
            trace.gap("identity")
            break
        _,kind,raw=parts
        instance=ids.setdefault(int(raw),len(ids)+1)
        if len(trace.events)>=len(ORDER) or ORDER[len(trace.events)]!=f"{kind}:{instance}":
            trace.gap("unobserved")
            break
        if kind=="emit":
            emission=len(trace.events)+1
        line=next((i for i,s in enumerate(lines,1) if '"TR '+kind+' ' in s and
                   (kind not in ("enter","exit") or ("scene." in s or "old)" in s)==(instance==1))),0)
        trace.append(trace.run,trace.snapshot,len(trace.events)+1,"godot",kind,"probe.gd",line,
                     instance=instance,parent=emission if kind=="delivery" else None)
    if not trace.events or trace.events[-1]["kind"]!="transition":
        trace.gap("incomplete")
    trace.stop()
    return trace.export()


def capture(engine,*,consent=False):
    if consent is not True:
        raise PermissionError("Explicit consent required")
    engine=str(Path(engine).resolve(strict=True))
    with tempfile.TemporaryDirectory(prefix="traceribbon-godot-") as directory:
        root=Path(directory)
        (root/"project.godot").write_text('config_version=5\n[application]\nconfig/name="TraceRibbon fixture"\n')
        (root/"probe.gd").write_text(SCRIPT,encoding="utf8")
        def run(*args):
            return subprocess.run([engine,"--headless",*args],cwd=root,timeout=25,check=True,
                                  stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding="utf8",errors="replace").stdout
        if not run("--version").strip().startswith("4."):
            raise ValueError("Godot 4 required")
        return parse(run("--path",directory,"--script","res://probe.gd"))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--engine",required=True)
    cli.add_argument("--record",action="store_true",required=True)
    cli.add_argument("--output",required=True)
    args=cli.parse_args()
    result=capture(args.engine,consent=args.record)
    with open(args.output,"x",encoding="utf8") as out:
        json.dump(result,out)
