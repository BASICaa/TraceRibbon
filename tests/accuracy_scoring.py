"""Independent occurrence oracle. Spans are original UTF-8 byte offsets."""
from collections import defaultdict


def score(labels, observations, version=1):
    groups = defaultdict(dict)
    found = defaultdict(set)
    for row in labels:
        fixture, scope, path, start, end, verb, target, rev = row
        key = tuple(row[:6])
        bucket = groups[fixture.split('/')[0] + '/' + verb]
        if rev != version or start < 0 or end <= start or key in bucket:
            raise ValueError(row)
        bucket[key] = target
    for site, target, visible, reason in observations:
        key = tuple(site)
        if key not in groups[key[0].split('/')[0] + '/' + key[-1]]:
            raise ValueError(key)
        found[key].add((target, visible, reason))
    result = {}
    for group, expected in sorted(groups.items()):
        eligible = correct = asserted = extracted = visible = explained = 0
        for key, truth in expected.items():
            claims = {t for t, _, _ in found[key] if t}
            extracted += bool(found[key])
            eligible += bool(truth)
            asserted += len(claims)
            correct += bool(truth and claims == {truth})
            visible += any(v for _, v, _ in found[key])
            explained += any(t or r for t, _, r in found[key])
        result[group] = dict(sites=len(expected), extracted=extracted, visible=visible,
                             explained=explained, correct=correct, asserted=asserted,
                             eligible=eligible, precision=correct/asserted if asserted else None,
                             recall=correct/eligible if eligible else None)
    return result
