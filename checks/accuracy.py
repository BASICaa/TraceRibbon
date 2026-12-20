"""Measure current behavior against the frozen M32 baseline."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tests'), str(ROOT)]
from accuracy.fixtures import report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true')
    args = parser.parse_args()
    data = report()
    directory = ROOT/'tests'/'accuracy'
    data['schema'] = 3
    data['oracle'] = hashlib.sha256((directory/'expected.json').read_text().encode()).hexdigest()
    if args.check:
        baseline = json.loads((directory/'baseline.json').read_text())
        for k in sorted(set(data)|set(baseline)):
            if data.get(k)!=baseline.get(k):
                print(k, 'differs from baseline',baseline.get(k),'observed',data.get(k),file=sys.stderr)
        if data != baseline:
            return 1
    print(json.dumps(data,sort_keys=True,indent=2))
    return 0


if __name__=='__main__':
    sys.exit(main())
