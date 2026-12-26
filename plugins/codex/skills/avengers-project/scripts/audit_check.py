"""check(root, sources, mode, inventory, audit) -> list of blocking codes.

Only [] permits A2 to consume supervision.audit v2 with inventory.assess v2.
Re-read the exact manifest and verify physical coverage and hint consistency.
No semantic classification, authenticity guarantee or execution authority.
"""

from collections import Counter

if __package__:
    from .inventory import _bindings, _has_import, _snapshot
else:
    from inventory import _bindings, _has_import, _snapshot


CATEGORIES = {
    "protected": {"runtime", "creative", "rights", "spending", "security", "product", "fleet"},
    "conflicts": {"architecture", "spec", "milestone", "engineering"},
    "unresolved": {"context", "mixed", "ambiguous"},
    "unclassified": {"unknown"},
}


def _same(actual, expected):
    """Strict JSON comparison driven by the bounded expected structure."""
    if actual is expected:
        return True
    if type(actual) is not type(expected):
        return False
    if type(expected) is dict:
        return (actual.keys() == expected.keys()
                and all(_same(actual[k], v) for k, v in expected.items()))
    if type(expected) is list:
        return len(actual) == len(expected) and all(map(_same, actual, expected))
    return actual == expected


def _verify_lines(key, text, source, segments, counts, findings):
    if type(segments) is not list:
        return False
    offset = 0
    number = 0
    # bytes.splitlines recognizes just CR, LF and CRLF. No producer offsets.
    for number, raw in enumerate(text.encode().splitlines(True), 1):
        end = offset + len(raw)
        if number > len(segments):
            return False
        segment = segments[number - 1]
        if type(segment) is not dict:
            return False
        labels = segment.get("labels")
        if (type(labels) is not list or not 1 <= len(labels) <= 8
                or any(type(label) is not str for label in labels)
                or len(set(labels)) != len(labels)
                or not _same(segment, dict(line=number, start=offset, end=end, labels=labels))):
            return False
        line = raw.decode("utf-8-sig" if number == 1 else "utf-8")
        if _has_import(line, source) or ("blank" in labels) != (not line.strip()):
            return False
        counts.update(labels)
        for label in labels:
            if label in ("blank", "unclassified"):
                if len(labels) != 1:
                    return False
                if label == "blank":
                    continue
                bucket, category = label, "unknown"
            else:
                bucket, _, category = label.partition(":")
                if bucket == "unclassified" or category not in CATEGORIES.get(bucket, ()):
                    return False
            findings[bucket].append(dict(source=key, line=number, sha256=source["sha256"],
                                         category=category))
        offset = end
    return len(segments) == number


def check(root, sources, mode, inventory, audit):
    if type(mode) is not str or mode not in ("human-in-the-loop", "milestone", "autonomous"):
        return ["invalid_mode"]
    current, documents = _snapshot(root, sources)
    if current["issues"] or not _same(inventory, current):
        return ["invalid_inventory"]
    if type(audit) is not dict or type(audit.get("segments")) is not dict:
        return ["invalid_audit"]
    segments = audit["segments"]
    if segments.keys() != documents.keys():
        return ["source_mismatch"]
    counts = Counter()
    findings = {name: [] for name in CATEGORIES}
    for key, text in documents.items():
        if not _verify_lines(key, text, current["sources"][key],
                             segments[key], counts, findings):
            return ["invalid_coverage"]
    expected = dict(version=2, mode=mode, statuses=current["statuses"], issues=[],
                    complete=True, bindings=_bindings(current, mode), counts=dict(counts),
                    segments=segments, **findings)
    return [] if _same(audit, expected) else ["invalid_audit"]
