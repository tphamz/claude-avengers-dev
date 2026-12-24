import subprocess
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/avengers-init/scripts'))
from rule_imports import import_line, import_path, migrate

class RuleImportTests(unittest.TestCase):
    def test_enable_skill_uses_substituted_plugin_root(self):
        root = Path(__file__).resolve().parents[1]
        skill = (root / "skills/enable-ironman/SKILL.md").read_text()
        script = skill.split("### 2. Detect Plugin Directory")[1].split("```bash")[1].split("```")[0]
        for directory, expected in ((root, str(root)), (root / "skills", "NOT_CONFIGURED")):
            rendered = script.replace("${CLAUDE_PLUGIN_ROOT}", str(directory))
            output = subprocess.check_output(["bash", "-c", rendered], env={}, text=True)
            self.assertEqual(output.strip(), expected)

    def test_new_import_round_trip(self):
        path = '/Users/me/My Plugins/personas/ironman.md'
        self.assertEqual(import_line(path), r'@/Users/me/My\ Plugins/personas/ironman.md')
        self.assertEqual(import_path(import_line(path)), path)

    def test_migration_preserves_custom_content(self):
        old = '# Custom\n@include /old/personas/ironman.md\n@include /old/.claude/rules/ironman-delegation.md\n@include /my rules/custom.md\nKeep this.\n'
        new = migrate(old, Path('/new plugin'))
        self.assertIn(r'@/new\ plugin/personas/ironman.md', new)
        self.assertIn(r'@/new\ plugin/.claude/rules/ironman-delegation.md', new)
        self.assertIn(r'@/my\ rules/custom.md', new)
        self.assertIn('Keep this.', new)
        self.assertEqual(migrate(new, Path('/new plugin')), new)

    def test_code_example_and_non_import_preserved(self):
        text = 'Email x@y.md\n```md\n@include /example.md\n```\n@include not-an-absolute-path\n'
        self.assertEqual(migrate(text, Path('/new')), text)

if __name__ == '__main__': unittest.main()
