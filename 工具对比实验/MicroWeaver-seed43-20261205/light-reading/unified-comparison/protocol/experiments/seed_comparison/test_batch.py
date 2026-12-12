"""Check source identity, functional ownership, and the real solver seed override."""
import ast
import sys
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run_batch import CASES, ROOT, build_model, read, sha, source_hashes


class BatchTests(unittest.TestCase):
    def test_four_requested_sources_and_shared_model_coverage(self):
        expected = {'spring': (735, 66, 359, 58), 'piggymetrics': (88, 6, 14, 13),
                    'light-reading': (129, 12, 30, 12), 'java-online-taxi': (126, 31, 49, 8)}
        for name, cfg in CASES.items():
            with self.subTest(case=name):
                case = ROOT / 'experiments/seed43-20261205' / name
                audit = read(case / 'prepared.json')
                self.assertEqual(source_hashes(Path(audit['source'])), audit['sourceFiles'])
                self.assertEqual(sha(case / 'class-info.json'), audit['classInfoSha256'])
                model = build_model(case, cfg)
                self.assertEqual((len(read(case / 'class-info.json')), len(model['useCases']),
                                  len(model['operations']), len(model['entities'])), expected[name])
                self.assertTrue(set(model['useCases'].values()) <= set(read(case / 'class-info.json')))

    def test_inherited_operations_stay_on_effective_business_class(self):
        case = ROOT / 'experiments/seed43-20261205/spring'
        model = build_model(case, CASES['spring'])
        inherited = [r for r in model['operations'].values() if r['inherited']]
        self.assertEqual(len(inherited), 175)
        for row in inherited:
            self.assertEqual(row['class'], row['javaMethod'].split('#')[0])

    def test_seeded_solver_constructs_with_requested_seed(self):
        from ortools.sat.python import cp_model
        path = ROOT / 'experiments/java-online-taxi/run_microweaver.py'
        tree = ast.parse(path.read_text())
        definition = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'SeededCpSolver')
        namespace = {'OriginalCpSolver': cp_model.CpSolver, 'args': types.SimpleNamespace(solver_seed=43)}
        exec(compile(ast.Module(body=[definition], type_ignores=[]), str(path), 'exec'), namespace)
        self.assertEqual(namespace['SeededCpSolver']().parameters.random_seed, 43)


if __name__ == '__main__':
    unittest.main()
