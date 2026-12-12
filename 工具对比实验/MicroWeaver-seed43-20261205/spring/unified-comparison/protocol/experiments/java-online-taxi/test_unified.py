"""Contract tests for source-to-model mapping and the paper boundary policies."""
import copy
import unittest

from compare_unified import assignment, evaluate


class UnifiedTests(unittest.TestCase):
    def setUp(self):
        self.model = {
            'entities': {'A': {'class': 'EntityA', 'attributes': ['id']},
                         'B': {'class': 'EntityB', 'attributes': ['id']}},
            'operations': {'a1': {'class': 'ServiceA', 'entities': ['B'],
                                   'javaMethod': 'ServiceA#a1/0@1', 'useCase': 'U'},
                           'a2': {'class': 'ServiceA', 'entities': ['B'],
                                   'javaMethod': 'ServiceA#a2/0@2', 'useCase': 'U'}},
            'useCases': {'U': 'ServiceA'}, 'entityRelations': []}
        self.assigned = {'ServiceA': 'caller', 'EntityA': 'caller',
                         'EntityB': 'provider', 'Infra': 'isolated'}

    def test_pdf_isolated_policy_and_origin_dedup(self):
        result = evaluate(self.model, self.assigned)
        self.assertAlmostEqual(result['IFN'], 2 / 3)
        self.assertAlmostEqual(result['CHD'], 1 / 6)
        self.assertEqual(result['CMQ'], -1)
        self.assertAlmostEqual(result['Instability'], 2 / 3)
        self.assertAlmostEqual(result['isolatedZeroSensitivity'], 1 / 3)
        self.assertEqual(result['details']['provider']['provided'], ['B'])
        self.assertEqual(len(result['remoteAccessOrigins']), 2)
        self.assertEqual(result['servicesWithoutUseCases'], ['isolated', 'provider'])

    def test_same_named_methods_do_not_merge_classes(self):
        model = copy.deepcopy(self.model)
        model['operations']['a3'] = {'class': 'ServiceB', 'entities': ['A'],
                                    'javaMethod': 'ServiceB#a1/0@1', 'useCase': 'V'}
        model['useCases']['V'] = 'ServiceB'
        result = evaluate(model, {**self.assigned, 'ServiceB': 'provider'})
        self.assertEqual(result['details']['caller']['operations'], 2)
        self.assertEqual(result['details']['provider']['operations'], 1)
        self.assertEqual(len(result['remoteAccessOrigins']), 3)

    def test_missing_or_duplicate_class_fails(self):
        with self.assertRaises(ValueError):
            assignment({'s0': ['A'], 's1': ['A']})
        with self.assertRaises(ValueError):
            assignment({'s0': []})
        with self.assertRaises(ValueError):
            evaluate(self.model, {'ServiceA': 'caller'})


if __name__ == '__main__':
    unittest.main()
