"""Claude Code @path imports: safely migrate the plugin's legacy directives.
See https://code.claude.com/docs/en/memory#import-additional-files.
"""
from pathlib import Path
import re


def import_line(path):
    value = str(path).replace('\\', '/') if isinstance(path, Path) and path.drive else str(path)
    if not value or '\n' in value or '\r' in value or '\t' in value:
        raise ValueError('Invalid rule path')
    return '@' + value.replace(' ', r'\ ')


def import_path(line):
    # Only standalone, absolute/home-relative .md lines, not prose or email.
    stripped = line.strip()
    legacy = stripped.startswith('@include ')
    if legacy:
        value = stripped[len('@include '):]
    elif stripped.startswith('@'):
        value = stripped[1:].replace(r'\ ', ' ')
    else:
        return None
    if not (value.startswith(('/', '~/', './', '../')) or re.match(r'^[A-Za-z]:/', value)) or not value.endswith('.md'):
        return None
    return value


def migrate(content, plugin_dir=None):
    """Preserve user text and extra imports. Only repoint the two canonical roles."""
    lines = []
    fence = None
    for line in content.splitlines(keepends=True):
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            lines.append(line); continue
        if fence is not None:
            lines.append(line); continue
        path = import_path(line)
        if path is None:
            lines.append(line); continue
        if plugin_dir is not None:
            for suffix in ('personas/ironman.md', '.claude/rules/ironman-delegation.md'):
                if path.replace('\\', '/').endswith('/' + suffix):
                    path = str(plugin_dir / suffix); break
        if line.strip().startswith('@include ') or plugin_dir is not None:
            # Preserve indentation and line endings.
            prefix = line[:len(line) - len(line.lstrip(' \t'))]
            ending = '\r\n' if line.endswith('\r\n') else '\n' if line.endswith('\n') else ''
            lines.append(prefix + import_line(path) + ending)
        else:
            lines.append(line)
    return ''.join(lines)


if __name__ == '__main__':
    # The plugin's legacy script-smoke suite invokes every scripts/*.py with
    # --help. This is a library, not a separate mutation command.
    import argparse
    argparse.ArgumentParser(description=__doc__).parse_args()
