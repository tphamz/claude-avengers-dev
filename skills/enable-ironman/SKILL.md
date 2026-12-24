---
name: enable-ironman
description: >
  Activate the IronMan persona for this project. Creates .claude/rules/avengers-dev.md
  with @path references to the ironman persona. IronMan is activated on next session start.
allowed-tools: Bash, Read, Write
---

# Enable IronMan Persona

## Steps

### 1. Check Current State

```bash
test -f .claude/rules/avengers-dev.md && echo "EXISTS" || echo "NOT_FOUND"
```

If EXISTS: Run `/avengers-init` to repair legacy imports without overwriting settings. Verify both imports before reporting enabled.

### 2. Detect Plugin Directory

```bash
printf '%s\n' "${CLAUDE_PLUGIN_ROOT:?Plugin root is unavailable; run avengers-init}"
```

If NOT_CONFIGURED: instruct user to run `/avengers-init` first.

### 3. Write Rules File

Create `.claude/rules/avengers-dev.md`:

```markdown
# Avengers Dev - Active Rules

@{PLUGIN_DIR}/personas/ironman.md
@{PLUGIN_DIR}/.claude/rules/ironman-delegation.md
```

Where `{PLUGIN_DIR}` is the detected plugin directory (absolute path). Escape each space with a backslash. Preserve unrelated existing rules; verify imports with `/memory` after restarting.

### 4. Add to .gitignore

The rules file contains absolute paths (machine-specific). Add to `.gitignore`:

```
.claude/rules/avengers-dev.md
```

### 5. Confirm

Report: "IronMan enabled. Active on next Claude Code session start in this project."
