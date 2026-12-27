"""Check portability without importing anything from a consumer or the source tree."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = Path("skills/avengers-project")
PROBE = """
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).parent))
import project_loop as loop
loop.isolate()
loop.note_provider.identity = lambda: {"fixture": True}
root = Path.cwd()
instruction = sys.argv[2]
loop.git(root, "init", "-q", "--template=", "-b", "unrelated")
(root / instruction).write_text("Review before publishing.")
(root / "rules.md").write_text("No paid operations.")
loop.git(root, "add", ".")
loop.git(root, "commit", "-qm", "Fixture")
path = root.parent / "input.json"
data = dict(version=1, policy_files=["rules.md"], objectives=[
    dict(id="storage", brief="Compare storage formats.", requires=[])])
path.write_text(json.dumps(data))
home = loop.prepare(root, path)
proposal = loop.verify(home)
assert set(proposal["source"]["policy"]) == {instruction, "rules.md"}
assert not loop.report(home)["granted"]
for field, value in (("granted", True), ("command", "arbitrary"), ("routing", {}), ("seconds", 99999)):
    path.write_text(json.dumps({**data, field: value}))
    try:
        loop.load_backlog(path)
    except loop.fleet.GateError:
        continue
    raise AssertionError(field)
"""


class Standalone(unittest.TestCase):
    def test_packaged_loop_without_consumer_dependencies(self):
        for host, instruction in (("claude", "CLAUDE.md"), ("codex", "AGENTS.md")):
            with self.subTest(host=host), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp).resolve()
                package = base / "package"
                payload = package / "plugins/codex" if host == "claude" else package
                for name in ("avengers-project", "avengers-mission"):
                    path = Path("skills") / name
                    shutil.copytree(ROOT / "plugins/codex" / path, payload / path)
                if host == "claude":
                    shutil.copytree(ROOT / SKILL, package / SKILL)
                skill = package / SKILL
                body = (skill / "SKILL.md").read_text()
                command, = re.findall(r'python3 -I -B "([^"]*project_loop\.py)"', body)
                entry = (skill / command.replace("${CLAUDE_PLUGIN_ROOT}", str(package))).resolve()
                self.assertEqual(entry, payload / SKILL / "scripts/project_loop.py")
                project = base / ("weather-station" if host == "claude" else "ledger-tools")
                project.mkdir()
                env = {"HOME": str(base), "PATH": os.environ["PATH"]}
                subprocess.run([sys.executable, "-IB", "-c", PROBE, str(entry), instruction],
                               cwd=project, env=env, check=True, timeout=60)
