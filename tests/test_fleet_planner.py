import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugins/codex/skills/avengers-mission/scripts'))
from fleet import normalize, GateError
from planner import compile_plan


def unit(name, deps=()):
    return {'id': name, 'objective': 'Implement '+name, 'acceptance': [name+' works'],
            'worktree': '/tmp/'+name, 'depends_on': list(deps), 'check_argv': ['pytest'],
            'check_resources': {'database': 1}}


class PlannerTests(unittest.TestCase):
    def plan(self, units, **kw):
        return {'id': 'test', 'objective': 'Build feature', 'acceptance': ['All pass'], 'units': units, **kw}

    def test_commit_paths_are_explicit_and_relative(self):
        for paths in ([], ["../outside"], ["/absolute"], [".git/config"], ["a", "a"]):
            with self.assertRaises(GateError):
                compile_plan(self.plan([dict(unit("api"), commit_paths=paths)]))
        graph = compile_plan(self.plan([dict(unit("api"), commit_paths=["src/api.py"])]))
        self.assertEqual(graph["tasks"][0]["commit_paths"], ["src/api.py"])

    def test_single_unit_linear_with_mandatory_gates(self):
        graph = compile_plan(self.plan([unit('api')]))
        self.assertEqual(graph['workflow'], 'traditional')
        self.assertEqual([t['kind'] for t in graph['tasks']], ['build', 'review', 'check'])
        self.assertEqual(graph, normalize(graph))

    def test_parallel_and_verified_dependency(self):
        graph = compile_plan(self.plan([unit('api'), unit('ui', ['api']), unit('docs')],
            integration={'objective': 'Combine', 'acceptance': ['Combined suite passes'],
                         'worktree': '/tmp/integration', 'check_argv': ['pytest'], 'check_resources': {'e2e': 1}}))
        nodes = {t['id']: t for t in graph['tasks']}
        self.assertEqual(graph['workflow'], 'graph')
        self.assertEqual(nodes['ui']['depends_on'], ['api-check'])
        self.assertEqual(nodes['integration']['depends_on'], ['api-check','ui-check','docs-check'])
        self.assertEqual(nodes['integration-check']['resources']['test-stack'], 1)
        self.assertEqual(graph, normalize(graph))

    def test_reject_missing_integration_or_bad_dependencies(self):
        for plan in [self.plan([unit('api'), unit('ui')]), self.plan([unit('api', ['missing'])]), self.plan([unit('api', ['api'])])]:
            with self.assertRaises(GateError): compile_plan(plan)

    def test_manual_squad_cannot_omit_reviewer(self):
        with self.assertRaises(GateError): compile_plan(self.plan([unit('api')], assembly='manual', agents=['thor']))

if __name__ == '__main__': unittest.main()
