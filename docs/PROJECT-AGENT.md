# Project Agent Factory · alpha

The factory creates a local planning profile for a selected project. It cannot
approve a mission, rewrite instructions, start a provider or certify prior work.
Claude Code uses `/avengers-dev:avengers-project`. Codex uses the
`avengers-project` skill. Both use the same Python 3.9+ implementation on
macOS or Linux. The CLI works offline without either client.

## Try a disposable project

From the plugin repository root, use a private temporary directory. The
example proposes work only. Its example worktree does not need to exist.

```bash
SCRIPT="$PWD/plugins/codex/skills/avengers-project/scripts/project.py"
DEMO=$(mktemp -d)
mkdir "$DEMO/project"
printf 'Preserve human review.\n' > "$DEMO/project/AGENTS.md"
cat > "$DEMO/request.json" <<'JSON'
{"version":1,"id":"example","sources":[
  {"id":"rules","kind":"workflow","path":"AGENTS.md"}
]}
JSON
python3 -I -B "$SCRIPT" assess "$DEMO/project" "$DEMO/request.json" > "$DEMO/inventory.json"
python3 -I - "$DEMO" <<'PY'
from pathlib import Path
import sys, json
d = Path(sys.argv[1])
request = json.loads((d / "request.json").read_text())
pin = json.loads((d / "inventory.json").read_text())["sources"]["rules"]["sha256"]
criteria = ["Unit tests cover both empty and populated input"]
title = "Test the record reader"
unit = dict(id="tests", objective=title, acceptance=criteria,
            worktree=str(d / "candidate"), check_argv=["python3","-m","unittest"])
package = dict(id="reader", objective=title, acceptance=criteria,
               base_ref="refs/heads/main", units=[unit])
request["objectives"] = [dict(id="reader", title=title, requires=[], priority=1,
    inputs={"rules":pin}, acceptance=criteria, status="pending", package=package)]
request["supervision"] = dict(mode="human-in-the-loop", milestones=[])
(d / "full.json").write_text(json.dumps(request))
PY
python3 -I -B "$SCRIPT" plan "$DEMO/project" "$DEMO/full.json"
python3 -I -B "$SCRIPT" init "$DEMO/project" "$DEMO/full.json" "$DEMO/profile" --mode human-in-the-loop
```

## Use with an existing project

1. Select explicit project-relative sources. Supported kinds are product,
   architecture, spec, decision, state, budget, workflow, test and source.
   Read up to 64 regular UTF-8 files, 256 KiB each and 2 MiB total. Keep
   requests in a non-sensitive JSON file up to 256 KiB. Never include
   credentials, private excerpts or sensitive values in names, objectives or
   proposed commands. Filtering is heuristic. Keep stdout and bundles private.
2. Assess first. Include root AGENTS.md, CLAUDE.md and immediate
   .claude/rules/*.md files when present. Missing, unreadable or unresolved
   imported instructions block planning. Imports are never followed. Coverage
   is structural. Unclassified lines and labels require human inspection.
3. Use verified source hashes as inputs. Add objectives as in the example.
   Higher priority wins, then ID. Use pending, blocked or reported. Reported
   work remains blocked for verification. Dependencies cannot be released in
   alpha. Each package follows the Fleet planner contract. No command runs.
4. Choose human-in-the-loop, milestone (name objective IDs in milestones), or
   autonomous. For init, answer the terminal prompt or provide the exact owner
   choice using --mode. Any preference in the request must agree. All effective
   checkpoints remain manual. A complete audit with conflicting clauses can
   yield a manual proposal only. Check restrictions before acting.
5. Read issues, audit_issues and blocked before using the result. A valid report
   can describe blocked work. Invalid requests and failed initialization exit
   with code 1 (including usage errors). A valid report exits 0. Code 2 is reserved for no-op. Use an existing trusted, private parent outside the project and a
   new output name. The final file is AGENT.md. Discard incomplete output after
   an interruption. Retain the original request and regenerate in a new
   directory after changes. Never use a bundle as a Fleet grant.

inventory.json contains the source map, digests and capability evidence.
roadmap.json contains the request digest, objectives, restrictions, proposed
graph and checkpoint policy. AGENT.md explains roles and recovery. No service
runs after the command exits. Leave existing Fleet missions, native SDD/BMAD
workflows and operator approvals unchanged.
