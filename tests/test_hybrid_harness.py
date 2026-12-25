"""Deterministic gate tests; no provider login or network required."""
import os
import argparse
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'plugins/codex/skills/avengers-mission/scripts/harness.py'
spec = importlib.util.spec_from_file_location('hybrid_harness', SCRIPT)
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)

PASS = {'verdict': 'PASS', 'summary': 'No findings', 'findings': []}
OLD_FINDING = {'severity': 'critical', 'location': 'app.txt:1', 'description': 'incorrect'}
FINDING = {**OLD_FINDING, 'attribution': 'local', 'path': 'app.txt', 'line': 1}
FAIL = {'verdict': 'FAIL', 'summary': 'Defect', 'findings': [FINDING]}


class GateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        home = mock.patch.dict(os.environ, HOME=str(self.root))
        home.start()
        self.addCleanup(home.stop)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.git('init', '-q')
        self.git('config', 'user.name', 'Tester')
        self.git('config', 'user.email', 'tester@example.invalid')
        self.commit('base')
        self.path = self.root / 'state.json'
        self.mission = self.root / 'mission.json'
        self.mission.write_text(json.dumps({'id': 'test', 'objective': 'Implement feature', 'acceptance': ['Works'], 'checks': [['git', 'diff', '--check', 'HEAD~1', 'HEAD']]}))
        self.run_gate('init', mission=str(self.mission))

    def git(self, *args):
        subprocess.run(['git', '-C', str(self.repo), *args], check=True, stdout=subprocess.DEVNULL)

    def commit(self, text):
        (self.repo / 'app.txt').write_text(text + '\n')
        self.git('add', 'app.txt')
        self.git('commit', '-qm', text)

    def state(self):
        return json.loads(self.path.read_text())

    def run_gate(self, command, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            harness.execute(argparse.Namespace(repo=str(self.repo), state=str(self.path), command=command, timeout=30, **kwargs))

    def approve(self):
        self.run_gate('approve', digest=self.state()['mission_digest'])

    def candidate(self, text='feature'):
        self.commit(text)
        self.run_gate('candidate')

    def review(self, result):
        with mock.patch.object(harness, 'codex_review', return_value=result):
            self.run_gate('review')

    def test_happy_path_requires_explicit_acceptance(self):
        with self.assertRaises(harness.GateError):
            self.run_gate('candidate')
        self.approve(); self.candidate(); self.review(PASS)
        self.run_gate('verify')
        self.assertEqual(self.state()['stage'], 'verified')
        self.run_gate('accept', commit=self.state()['candidate'])
        self.assertEqual(self.state()['stage'], 'completed')

    def test_bad_digest_and_dirty_candidate(self):
        with self.assertRaises(harness.GateError):
            self.run_gate('approve', digest='wrong')
        self.approve()
        self.commit('feature')
        (self.repo / 'untracked').write_text('dirty')
        with self.assertRaises(harness.GateError):
            self.run_gate('candidate')

    def test_forged_stage_is_rejected(self):
        state = self.state()
        state["stage"] = "approved"
        self.path.write_text(json.dumps(state))
        with self.assertRaisesRegex(harness.GateError, "State authentication failed"):
            self.run_gate("status")

    def test_stale_review_rejected(self):
        self.approve(); self.candidate(); self.review(PASS)
        self.commit('unreviewed')
        with self.assertRaises(harness.GateError):
            self.run_gate('verify')

    def test_retry_limit_and_new_commit_requirement(self):
        self.approve()
        for i in range(3):
            self.candidate(str(i)); self.review(FAIL)
            if i < 2:
                with self.assertRaises(harness.GateError):
                    self.run_gate('candidate')
        self.assertEqual(self.state()['stage'], 'escalated')
        with self.assertRaises(harness.GateError):
            self.run_gate('candidate')

    def test_test_failure_blocks_acceptance(self):
        self.approve(); self.candidate(); self.review(PASS)
        # Mock only executable check; Git checks use check_output separately.
        original = subprocess.run
        with mock.patch.object(harness.subprocess, 'run', wraps=original) as run:
            def fail_check(argv, **kwargs):
                if argv == ['git', 'diff', '--check', 'HEAD~1', 'HEAD']:
                    return subprocess.CompletedProcess(argv, 1)
                return original(argv, **kwargs)
            run.side_effect = fail_check
            self.run_gate('verify')
        self.assertEqual(self.state()['stage'], 'needs-fix')
        with self.assertRaises(harness.GateError):
            self.run_gate('accept', commit=self.state()['candidate'])

    def test_review_error_fails_closed(self):
        self.approve(); self.candidate()
        with mock.patch.object(harness, 'codex_review', side_effect=OSError('missing CLI')):
            with self.assertRaises(harness.GateError):
                self.run_gate('review')
        self.assertEqual(self.state()['stage'], 'needs-fix')
        self.assertEqual(self.state()['review_attempts'], 1)

    def test_interrupted_operation_is_not_approved(self):
        self.approve(); self.candidate()
        state = self.state(); state.update(stage='review-running', review_attempts=1)
        harness.save(self.path, state)
        self.run_gate('recover')
        self.assertEqual(self.state()['stage'], 'needs-fix')

    def test_invalid_review(self):
        with self.assertRaises(harness.GateError):
            harness.validate_review(dict(PASS, findings=FAIL['findings']))
        with self.assertRaises(harness.GateError):
            harness.validate_review(dict(FAIL, findings=[]))
        harness.validate_review(PASS)
        harness.validate_review(FAIL)

    def test_findings_require_attribution_path_and_line(self):
        for label in ('local', 'upstream', 'unknown'):
            harness.validate_review(dict(FAIL, findings=[{**FINDING, 'attribution': label, 'path': '', 'line': 0}]))
        partial = {k: v for k, v in FINDING.items() if k != 'path'}
        for bad in (OLD_FINDING, partial, {**FINDING, 'extra': 1}, {**FINDING, 'attribution': 'mine'},
                    {**FINDING, 'attribution': None}, {**FINDING, 'path': None}, {**FINDING, 'path': 3},
                    {**FINDING, 'line': -1}, {**FINDING, 'line': '1'}, {**FINDING, 'line': 1.0},
                    {**FINDING, 'line': True}, {**FINDING, 'line': None}):
            with self.subTest(bad=bad), self.assertRaisesRegex(harness.GateError, 'Invalid finding'):
                harness.validate_review(dict(FAIL, findings=[bad]))
        item = harness.REVIEW_SCHEMA['properties']['findings']['items']
        self.assertEqual(sorted(item['required']), sorted(item['properties']))
        self.assertEqual(sorted(item['required']), sorted(FINDING))
        self.assertFalse(item['additionalProperties'])
        self.assertNotIn('minimum', json.dumps(harness.REVIEW_SCHEMA))

    def fake_codex(self, answer, seen):
        original = subprocess.run

        def run(argv, **kwargs):
            if argv[0] != 'codex':
                return original(argv, **kwargs)
            seen.update(prompt=kwargs['input'], schema=json.loads(Path(argv[argv.index('--output-schema') + 1]).read_text()))
            Path(argv[argv.index('--output-last-message') + 1]).write_text(json.dumps(answer))
            return subprocess.CompletedProcess(argv, 0)
        return mock.patch.object(harness.subprocess, 'run', side_effect=run)

    def test_manual_gate_records_schema_version(self):
        self.approve(); self.candidate()
        seen = {}
        with self.fake_codex(FAIL, seen):
            self.run_gate('review')
        review = self.state()['review']
        self.assertEqual(review, {'commit': self.state()['candidate'], 'schema': 2, **FAIL})
        self.assertEqual(self.state()['version'], 1)
        self.assertEqual(seen['schema'], harness.REVIEW_SCHEMA)
        self.assertTrue({'attribution', 'path', 'line'} <= set(seen['schema']['properties']['findings']['items']['required']))
        for phrase in ('`local`', '`upstream`', '`unknown`', 'candidate version'):
            self.assertIn(phrase, seen['prompt'])

    def test_manual_gate_rejects_old_shape_review(self):
        self.approve(); self.candidate()
        with self.fake_codex(dict(FAIL, findings=[OLD_FINDING]), {}):
            with self.assertRaisesRegex(harness.GateError, 'Review failed closed'):
                self.run_gate('review')
        self.assertEqual(self.state()['stage'], 'needs-fix')
        self.assertIsNone(self.state()['review'])


if __name__ == '__main__':
    unittest.main()
