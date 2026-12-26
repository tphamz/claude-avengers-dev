"""assess(root, sources) returns private v2 inventory metadata (POSIX).
sources maps admitted IDs to kind/path/sha256. statuses maps declared IDs to
admitted/missing/refused/skipped. issues block planning, including discovery
gaps independent of readability. capabilities are hints only.
"""

import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import sys
from contextlib import ExitStack, contextmanager

KINDS = frozenset("product architecture spec decision state budget workflow test source".split())
FILE_LIMIT = 256 * 1024
TOTAL_LIMIT = 2 * 1024 * 1024
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
COMPONENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_ .+-]{0,254}")
SENSITIVE = re.compile(
    r"(?:^|[._ -])(?:env|auth|oauth|creds?|pass|pwd|db[_ -]?passwords?|secrets?|credentials?|passwords?|passwd|tokens?|keys?|"
    r"(?:private|api|access|secret)[_ -]?keys?|client[_ -]?secrets?|access[_ -]?tokens?|id_(?:rsa|dsa|ecdsa|ed25519)|"
    r"pem|ppk|p8|p12|pfx|jks|keystore|der|crt|kdbx|netrc|kubeconfig|service[_-]?account)"
    r"\d*(?:$|[._ -])", re.I)
SECRET_DATA = re.compile(
    r"-----BEGIN [^-\n]*PRIVATE KEY(?: BLOCK)?-----|"
    r"(?:(?:\b|[_-]|db|(?-i:(?<=[a-z0-9])(?=[A-Z])))(?:pass|pwd)|passwords?|passwd|credentials?|secrets?|(?:api|access|private|secret)[_ -]?keys?|tokens?)\d*"
    r"""["']?\s*[:=]\s*\S|\bBearer\s+\S|\bauthorization["']?(?:(?:\s*\])?\s*[:=]\s*["']?|\s+)basic\s+\S|"""
    r"[a-z][a-z0-9+.-]{0,31}://(?:[^\s/@:]*:[^\s/@]+|[^\s/@?#]+)@|"
    r"\b(?:(?:AKIA|ASIA)[A-Z0-9]{16}|(?:glpat-|github_pat_|gh[pousr]_|xox[baprs]-|AIza)[\w-]+|sk-[\w-]{20,})",
    re.I)
MARKERS = {
    "pyproject.toml": ("python", "python3"), "requirements.txt": ("python", "python3"),
    "package.json": ("node", "node"), "cargo.toml": ("rust", "cargo"),
    "go.mod": ("go", "go"), "pytest.ini": ("pytest", "pytest"),
    "makefile": ("make", "make"), "agents.md": ("agents", None),
    "claude.md": ("claude", None), "tasks.md": ("sdd", None),
    "sprint-status.yaml": ("bmad", None),
}


# Exempt only verdict prose, never a bare, quoted or prefixed PASS field.
VERDICT = re.compile(
    r'(?<=Clean pass):(?= "✅ Approved\. Good work\.")|'
    r'(?<=after the PASS):(?= any later commit needs a new\b)|'
    r'(?<=FAIL or CONDITIONAL PASS):(?= verified findings appended as )'
)


def _safe_path(path):
    if not isinstance(path, str) or not 0 < len(path) <= 4096:
        return False
    for index, part in enumerate(path.split("/")):
        if index == 0 and (part == ".github" or (
                part in (".claude", ".agents", ".codex") and path.lower().endswith(".md"))):
            continue
        if not COMPONENT.fullmatch(part) or part.endswith((" ", ".")):
            return False
        words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", part)
        if SENSITIVE.search(part) or SENSITIVE.search(words):
            return False
    return True


@contextmanager
def _directory(parts):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(parts[0], flags)
    try:
        for part in parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _read(root_parts, path, remaining, seen):
    parts = path.split("/")
    with _directory((*root_parts, *parts[:-1])) as parent:
        before = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise ValueError("expected a single-link regular source")
        if before.st_size > min(FILE_LIMIT, remaining):
            raise ValueError("source size limit exceeded")
        identity = before.st_dev, before.st_ino
        if identity in seen:
            raise ValueError("duplicate source file")
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            if not os.path.samestat(before, os.fstat(fd)):
                raise ValueError("source replaced")
            data = stream.read(before.st_size + 1)
            after = os.fstat(fd)
            if len(data) != before.st_size or before.st_ctime_ns != after.st_ctime_ns:
                raise ValueError("source changed")
    seen.add(identity)
    text = data.decode("utf-8")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\x85\u2028\u2029]", text) or SECRET_DATA.search(VERDICT.sub(" ", text)):
        raise ValueError("binary or sensitive source")
    return data, text


def _capabilities(records):
    result = []
    tools = set()
    for key, record in records.items():
        path = Path(record["path"])
        name = path.name.lower()
        markers = []
        if name in MARKERS:
            markers.append(MARKERS[name])
        if name.endswith(".py"):
            markers.append(("python", "python3"))
        if name.startswith("test_") or name.endswith("_test.py") or "tests" in path.parts:
            markers.append(("tests", None))
        if path.parts[:2] == (".github", "workflows"):
            markers.append(("github-actions", None))
        for marker, tool in markers:
            result.append(dict(name=marker, status="declared", evidence=[key]))
            if tool:
                tools.add(tool)
    # Validate only the input format. Never promote tool discovery to validation.
    result.append(dict(name="utf-8", status="validated", evidence=list(records)))
    for tool in sorted(tools):
        found = shutil.which(tool)
        result.append(dict(name=tool, status="located" if found else "unavailable",
                           evidence=["PATH"] if found else []))
    return result


def _known_gaps(parts, declared):
    """Probe two fixed names and at most 65 immediate directory entries."""
    issues = []
    try:
        with _directory(parts) as fd:
            for name in ("AGENTS.md", "CLAUDE.md"):
                try:
                    os.stat(name, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if name not in declared:
                    issues.append("undeclared_" + name[:-3].lower())
        with ExitStack() as stack:
            try:
                fd = stack.enter_context(_directory((*parts, ".claude", "rules")))
            except FileNotFoundError:
                return issues
            with os.scandir(fd) as entries:
                for index, entry in enumerate(entries):
                    if index >= 64:
                        issues.append("rules_overflow")
                        break
                    if (entry.name.lower().endswith(".md") and
                            ".claude/rules/" + entry.name not in declared):
                        issues.append(f"undeclared_rule_{index + 1}")
    except (OSError, ValueError):
        issues.append("instruction_discovery_failed")
    return issues


def _snapshot(root, sources):
    """Keep audit text private and bind it to the exact bytes used for provenance."""
    statuses = {}
    report = dict(version=2, sources={}, statuses=statuses, capabilities=[], issues=[])
    issues = report["issues"]
    if type(sources) is not list or not 1 <= len(sources) <= 64:
        issues.append("invalid_source_count")
        return report, {}
    paths = set()
    for index, item in enumerate(sources):
        if (type(item) is not dict or type(item.get("id")) is not str
                or not IDENTIFIER.fullmatch(item["id"])):
            issues.append(f"invalid_id_{index}")
            continue
        key = item["id"]
        if (key in statuses or set(item) != {"id", "kind", "path"}
                or type(item["kind"]) is not str or item["kind"] not in KINDS
                or type(item["path"]) is not str or not _safe_path(item["path"])
                or item["path"] in paths):
            statuses[key] = "refused"
            issues.append(f"invalid_source_{index}")
            continue
        paths.add(item["path"])
        statuses[key] = "skipped"
    if not isinstance(root, Path) or ".." in root.parts or root.anchor == "//":
        issues.append("invalid_root")
    if issues:
        return report, {}

    root_parts = root.absolute().parts
    # macOS system aliases used by tempfile. Never resolve user-controlled links.
    if sys.platform == "darwin" and root_parts[:2] in (("/", "var"), ("/", "tmp")):
        root_parts = ("/", "private", *root_parts[1:])
    documents = {}
    seen = set()
    remaining = TOTAL_LIMIT
    for item in sources:
        key = item["id"]
        try:
            data, text = _read(root_parts, item["path"], remaining, seen)
        except FileNotFoundError:
            statuses[key] = "missing"
            issues.append(f"{key}: missing")
            break
        except (OSError, ValueError):
            statuses[key] = "refused"
            issues.append(f"{key}: refused")
            break
        remaining -= len(data)
        statuses[key] = "admitted"
        documents[key] = text
        report["sources"][key] = dict(kind=item["kind"], path=item["path"],
                                      sha256=hashlib.sha256(data).hexdigest())
    issues.extend(_known_gaps(root_parts, paths))
    if not issues:
        report["capabilities"] = _capabilities(report["sources"])
    return report, documents


def _bindings(report, mode):
    # Validated paths and kinds cannot contain NUL. Keep paths out of audit.
    return {key: hashlib.sha256("\0".join((mode, key, row["kind"], row["path"],
                                            row["sha256"])).encode()).hexdigest()
            for key, row in report["sources"].items()}


def assess(root, sources):
    return _snapshot(root, sources)[0]


def _has_import(line, source):
    """Treat punctuation and format characters as possible import boundaries."""
    # Only recognized code/data being assessed as source or tests is exempt.
    # Markdown rules remain in scope regardless of their declared kind.
    if (source["kind"] in ("source", "test")
            and Path(source["path"]).suffix.lower() in (".py", ".json", ".toml")):
        return False
    # A quoted keyword in prose is documentation. Keep quoted paths, standalone
    # directives and additional imports visible. Never open the target.
    for match in re.finditer(r"@(?=\S)", line):
        pos = match.start()
        if pos and line[pos - 1].isalnum():  # word-internal, e.g. mail
            continue
        if (pos >= 3 and line[pos - 2].isspace() and line[pos - 3].isalnum()
                and line.startswith("`@include` ", pos - 1)):
            continue
        return True
    return False
