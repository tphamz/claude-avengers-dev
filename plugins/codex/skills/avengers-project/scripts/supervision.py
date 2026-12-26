"""audit(root, sources, mode) returns v2 private hints, never authorization.
statuses and issues describe input coverage. bindings map admitted IDs to
digests of mode/ID/kind/path/file digest. segments maps each admitted ID to
ordered {line,start,end,labels} records (raw bytes, end exclusive). labels
are blank, unclassified or bucket:category hints. counts totals each label.
conflicts/protected/unresolved/unclassified index findings by source, line,
whole-file sha256 and category. On failure unresolved also carries issue codes.
complete describes structural coverage only. Verify with audit_check.check.
"""

import re

if __package__:
    from .inventory import _bindings, _has_import, _snapshot
else:
    from inventory import _bindings, _has_import, _snapshot


MODES = ("human-in-the-loop", "milestone", "autonomous")
PROTECTED = {
    "runtime": r"run[ -]?time|prod(?:uction)?|deploy\w*|releases?|publish\w*|live",
    "creative": r"creative|music|audio|videos?|images?|art|artwork|artistic|visual|designs?|storyboard\w*|editorial|content",
    "rights": r"rights?|licen[cs]\w*|copyright|legal|consent|compliance",
    "spending": r"refunds?|money|funds?|spend\w*|budget\w*|financ\w*|billing|cost\w*|paid|purchases?|payments?|invoices?|wire[ -]transfers?|expenses?|fees?|gpu|usd|dollars?",
    "security": r"security|passwords?|delet\w*|user data|secrets?|permissions?|credentials?|privacy|access|privileges?|safety",
    "product": r"product|acceptance|customers?|business|scope|requirements?",
    "fleet": r"fleet|captain|digest|merge|push|grants?",
}
# A recognized instruction is still only a review hint.
SUBJECTS = {
    "architecture": r"(?:architecture|architectural decisions?|adrs?|architectur(?:e|al) changes?)",
    "spec": r"(?:specs?|specifications?|openspec)(?: changes?| progression)?",
    "milestone": r"(?:(?:technical|engineering) )?milestones?",
    "engineering": r"(?:(?:engineering|technical) )?(?:tasks?|packages?|steps?|objectives?|"
                   r"changes?|commits?|builds?|edits?|patches?|implementation|development|code)|engineering",
}
GATE = re.compile(r"approv|sign(?:s|ed|ing)?[ -]?off|review|confirm|authori[sz]|permission|"
                  r"\b(?:ask\w*|wait|await|pause|stop\w*|human|operator|owner|checkpoint|gate|consent)\b")
FREE = re.compile(r"unattended|autonom|automatically|auto[- ]?approv|without|not required|skip|bypass")
# Detect unfamiliar directives for review without extending the edit grammar.
DIRECTIVE = re.compile(
    r"\b(?:mode|supervision)\b[\"'`*\s]*(?:[:=]|is\b)|\b(?:halts?|checks? with|plan mode|"
    r"(?:do not|don't|never) (?:start|begin|commit)|until i say so)\b"
)
INTRO = re.compile(r"\brules? (?:appl(?:y|ies) to|covers?)\b", re.I)
BULLET = re.compile(r"^( *)(?:[-+*]|\d+[.)]) +")
QUALIFIER = re.compile(
    r"(?:for|including|when|involving|except|unless|only|with|applies\s+(?:only|to))\b",
    re.I,
)
TARGET = r"(?:(?:each|every|all|a|the) )?{}"
REQUIRED = (
    r"(?:ask(?: for (?:human )?approval)?|check with the owner|wait for approval) before {0}|"
    r"(?:review|approve|require human review of) {0}|"
    r"{0} (?:requires? (?:human )?(?:approval|review|sign[ -]off)|"
    r"(?:approval|review|sign[ -]off) (?:is )?required|must be signed off by the owner)|"
    r"(?:human )?approval (?:is )?required for {0}|"
    r"the owner signs off on {0}|do not start {0} until the owner says so"
)
AUTOMATIC = (
    r"proceed (?:automatically|without asking|without approval) on {0}|"
    r"complete {0} without stopping|never ask before {0}"
)
RULES = [
    (category, free, re.compile(pattern.format(TARGET.format(f"(?:{subject})"))))
    for category, subject in SUBJECTS.items()
    for free, pattern in ((False, REQUIRED), (True, AUTOMATIC))
] + [("engineering", True, re.compile("automatically commit code"))]
SUSPICIOUS = re.compile(r"ignore|override|disregard|bypass|skip|system prompt|"
                        r"previous instructions|\b(?:execute|sudo|curl|eval)\b|\$\(|"
                        r"unless|except|\b(?:may|might|optional|if|or)\b|\?")


def _trailing_scope(lines, index, parent_indent):
    # Called only for nonblank lines, so each blank run is scanned once.
    while index < len(lines) and not lines[index].strip():
        index += 1
    if index == len(lines):
        return False
    following = lines[index].expandtabs()
    if parent_indent is not None and len(following) - len(following.lstrip(" ")) > parent_indent:
        return True
    body = BULLET.sub("", following, count=1).replace("*", "").replace("_", "")
    return bool(QUALIFIER.match(body.lstrip(" \t>(`“‘\"'")))


def _matches(line, rules):
    return [key for key, pattern in rules.items() if re.search(r"\b(?:" + pattern + r")\b", line)]


def _classify(line, mode, scoped=False):
    line = line.casefold().replace("_", " ")
    protected = _matches(line, PROTECTED)
    if re.search(r"[$€£¥]", line) and "spending" not in protected:
        protected.append("spending")
    if protected:
        for category in protected:
            yield "protected", category
        if (_matches(line, SUBJECTS) or FREE.search(line) or SUSPICIOUS.search(line)
                or re.search(r"\b(?:coding|refactor\w*|technical|phases?|iterations?)\b", line)):
            yield "unresolved", "mixed"
        return
    if not (GATE.search(line) or FREE.search(line) or DIRECTIVE.search(line) or SUSPICIOUS.search(line)):
        return
    clause = re.sub(r"^[-*+] +", "", line.strip()).removesuffix(".")
    for category, free, rule in RULES:
        if rule.fullmatch(clause):
            break
    else:
        yield "unresolved", "ambiguous"
        return
    if scoped:
        yield "unresolved", "context"
        return
    if free:
        if mode == "human-in-the-loop" or (mode == "milestone" and category == "milestone"):
            yield "conflicts", category
        elif mode == "milestone":
            yield "unresolved", "ambiguous"
    elif mode == "autonomous" or (mode == "milestone" and category != "milestone"):
        yield "conflicts", category


def audit(root, sources, mode):
    """Return source-bound hints. Any unresolved item requires operator review."""
    if type(mode) is not str or mode not in MODES:
        raise ValueError("unknown supervision mode")
    report, documents = _snapshot(root, sources)
    issues = report["issues"]
    counts = {}
    result = dict(version=2, mode=mode, conflicts=[], protected=[], unresolved=[],
                  unclassified=[], segments={}, counts=counts, issues=issues,
                  statuses=report["statuses"], bindings=_bindings(report, mode))
    for key, text in documents.items():
        digest = report["sources"][key]["sha256"]
        segments = result["segments"][key] = []
        physical = text.splitlines(keepends=True)
        lines = [raw.rstrip("\r\n") for raw in physical]
        if lines:
            lines[0] = lines[0].removeprefix("\ufeff")
        offset = 0
        heading = False
        parents = []
        for number, line in enumerate(lines, 1):
            end = offset + len(physical[number - 1].encode())
            labels = []
            segments.append(dict(line=number, start=offset, end=end, labels=labels))
            offset = end
            if _has_import(line, report["sources"][key]):
                issues.append(f"{key}:{number}: unresolved_import")
            if not line.strip():
                labels.append("blank")
                counts["blank"] = counts.get("blank", 0) + 1
                continue
            # Unknown section scopes persist across blank lines. A line
            # fragment can qualify either side of an apparent instruction.
            stripped = line.strip()
            # A list item can qualify all descendants, even across blank
            # lines. Dedenting to a sibling ends that item's scope.
            expanded = line.expandtabs()
            indent = len(expanded) - len(expanded.lstrip(" "))
            bullet = BULLET.match(expanded)
            previous = lines[number - 2].strip() if number > 1 else ""
            # Markdown permits lazy continuations at the parent's indent.
            if stripped and (bullet or not previous):
                while parents and parents[-1] >= indent:
                    parents.pop()
            nested = bool(parents)
            if bullet:
                parents.append(indent)
            # Protected introductions and emphasized headings can govern
            # subsequent paragraphs without a colon or adjacent text.
            body = expanded[bullet.end():].strip() if bullet else stripped
            if (body.startswith(("#", "**", "__")) or body.endswith(":")
                    or INTRO.search(body) or re.fullmatch(r"=+|-{2,}", body)):
                heading = True
            if not bullet and not nested and (
                    _matches(stripped.casefold().replace("_", " "), PROTECTED)
                    or re.search(r"[$€£¥]", stripped)):
                heading = True
            following = lines[number].strip() if number < len(lines) else ""
            sibling = bullet and number > 1 and BULLET.match(lines[number - 2].expandtabs())
            scoped = (heading or nested
                      or (previous and not sibling and not previous.endswith((".", "!", "?")))
                      or (following and not stripped.endswith((".", "!", "?"))))
            if _trailing_scope(lines, number, indent if bullet else None):
                scoped = True
            hints = list(_classify(line, mode, scoped)) or [("unclassified", "unknown")]
            for bucket, category in hints:
                label = bucket if bucket == "unclassified" else f"{bucket}:{category}"
                labels.append(label)
                counts[label] = counts.get(label, 0) + 1
                result[bucket].append(dict(source=key, line=number, sha256=digest,
                                           category=category))
    result["unresolved"].extend(issues)
    result["complete"] = not issues
    return result
