import unittest
from evaluate_partition import metrics

class MetricTests(unittest.TestCase):
    def setUp(self):
        self.model={'entities':{'A':{'class':'A','attributes':['id']},'B':{'class':'B','attributes':['id']}},'operations':{'a1':{'class':'A','entities':['B']},'a2':{'class':'A','entities':['B']}},'entityRelations':[]}
    def test_direction_dedup_and_means(self):
        r=metrics(self.model,{'A':'s0','B':'s1'})
        self.assertEqual([r[k] for k in ['IFN','CHD','CMQ','Instability']],[1,.25,-1,.5])
        self.assertEqual(r['details']['s0']['required'],['B']);self.assertEqual(r['details']['s1']['provided'],['B'])
    def test_isolated_policy_is_explicit(self):
        a={'A':'s0','B':'s1','unused':'s2'}
        self.assertAlmostEqual(metrics(self.model,a,0)['Instability'],1/3)
        self.assertAlmostEqual(metrics(self.model,a,1)['Instability'],2/3)
    def test_one_service_empty_interfaces_and_entity_pairs(self):
        r=metrics(self.model,{'A':'s','B':'s'},1)
        self.assertEqual(r['IFN'],0);self.assertEqual(r['CMQ'],1);self.assertEqual(r['Instability'],1);self.assertEqual(r['CHD'],.5)
    def test_directed_entity_relation(self):
        self.model['operations']={};self.model['entityRelations']=[['A','B'],['A','B']]
        r=metrics(self.model,{'A':'s0','B':'s1'})
        self.assertEqual(r['IFN'],1);self.assertEqual(r['CHD'],0)
    def test_empty_union_is_zero(self):
        for row in self.model['entities'].values():row['attributes']=[]
        for row in self.model['operations'].values():row['entities']=[]
        r=metrics(self.model,{'A':'s0','B':'s1'})
        self.assertEqual(r['CMQ'],0);self.assertEqual(r['CHD'],0)
if __name__=='__main__':unittest.main()
