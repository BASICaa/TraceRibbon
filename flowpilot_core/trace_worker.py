"""Child interpreter. Structural events by default, separately approved scalars only."""
import math
import json
import os
import runpy
import sys
from pathlib import Path


def scalar(value):
    """Box observed None separately from withheld values. Never call repr or coerce objects."""
    if value is None or type(value) is bool:
        return [value]
    if type(value) is int and abs(value) <= 999999999:
        return [value]
    if type(value) is float and math.isfinite(value) and abs(value) <= 999999999:
        return [value]
    return []


def main():
    report = os.fdopen(os.dup(1), 'wb')
    with open(os.devnull, 'wb') as sink:
        os.dup2(sink.fileno(), 1)
    config = json.load(sys.stdin)
    root = Path.cwd()
    entry = root / sys.argv[1]
    sys.argv = [str(entry)]
    sys.path[:0] = list(dict.fromkeys([str(entry.parent), str(root)]))
    files = {os.path.normcase(str(root / p)): i for i, p in enumerate(config['paths'])}
    frames, events = {}, []
    capture, samples = config.get('capture'), []
    clipped = False
    failure = None
    status = 'passed'
    invocation = 0

    def trace(frame, kind, arg):
        nonlocal clipped, invocation
        if kind not in ('call', 'line', 'exception', 'return'):
            return trace
        code = frame.f_code
        if kind == 'call':
            file = files.get(os.path.normcase(code.co_filename))
            if file is None:
                return None
            invocation += 1
            parent = frames.get(frame.f_back)
            frames[frame] = (file, invocation, parent[1] if parent else None)
        if frame not in frames:
            return None
        if len(events) >= config['limit']:
            clipped = True
            sys.settrace(None)
            return None
        file, number, parent = frames[frame]
        if kind == 'line' and events and events[-1][0] == 'exception' and events[-1][2] == number:
            # A handler or finally block resumed in this frame.
            kind = 'resume'
        if kind == 'return':
            frames.pop(frame)
            if events and events[-1][0] == 'exception' and events[-1][2] == number:
                kind = 'unwind'
        name = code.co_name if code.co_name.isidentifier() or code.co_name == '<module>' else ''
        exception = None
        if kind == 'exception':
            exception = arg[0].__name__ if arg[0].__module__ == 'builtins' else 'Exception'
        if (capture and len(samples) < capture['limit'] and name == capture['name']
                and code.co_firstlineno == capture['line'] and config['paths'][file] == capture['path']):
            fields = {}
            for key in capture['fields']:
                if key == 'return':
                    if kind == 'return':
                        fields[key] = scalar(arg)
                elif (key in capture['inputs']) == (kind == 'call') and key in frame.f_locals:
                    fields[key] = scalar(frame.f_locals[key])
            samples.append([len(events), fields])
        events.append([kind, file, number, parent, frame.f_lineno or 1,
                       code.co_firstlineno, name, exception])
        return trace

    sys.settrace(trace)
    try:
        runpy.run_path(str(entry), run_name='__main__')
    except BaseException as exc:
        if not (isinstance(exc, SystemExit) and exc.code in (0, None)):
            status = 'failed'
            tb = exc.__traceback__
            while tb:
                file = files.get(os.path.normcase(tb.tb_frame.f_code.co_filename))
                if file is not None:
                    failure = [file, tb.tb_lineno]
                tb = tb.tb_next
    finally:
        sys.settrace(None)
    with report:
        payload = [status, clipped, events, failure]
        if capture:
            payload.append(samples)
        report.write(json.dumps(payload).encode())


if __name__ == '__main__':
    main()
