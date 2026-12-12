import importlib.util,json,tempfile,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('runtime_report',Path(__file__).with_name('report-runtime-changes.py'));report=importlib.util.module_from_spec(spec);spec.loader.exec_module(report)

class RuntimeReportTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.base=Path(self.tmp.name);self.root=self.base/'experiment/Fixture';self.audit=self.base/'audit';self.guide=self.base/'guidance';self.audit.mkdir();self.guide.mkdir();self.root.mkdir(parents=True)
  self.save(self.base/'run-config.json',{'systems':[{'id':'Fixture'}],'validationSeeds':[101],'guidance':{'intervalGenerations':10,'lossTolerance':.5}})
  self.save(self.root/'calibration.json',{'normalization':{}});self.save(self.root/'selection-jev.json',{'config':{}});self.save(self.guide/'dependency-snapshot.json',{'useCases':{},'entities':{}})
  self.point={'chromosome':[0],'metrics':[0,0,0,0,0],'serviceCount':1,'normalizedLoss':[0,0,0,0,0]};snap={'members':[self.point],'size':1,'uniqueGenotypes':1,'nonDominatedObjectivePoints':1}
  self.rows=[{'generation':g,'parentHv':.5,'ordinaryUnionHv':.5,'unionHv':.5,'selectedHv':.5,'selectedDelta':0,'ordinaryCoverageGain':0,'guideMarginalCoverage':0,'selectionTruncationDelta':0,'injectedGuideCount':0,'parent':snap,'offspring':snap,'selected':snap} for g in [1,2]]
  self.result=self.root/'online-jev/guidance-jev/run-jev-101.json';self.result.parent.mkdir(parents=True)
  self.save(self.result,{'hv':.5,'representative':{'metrics':[0]*5},'run':{'status':'success','completedGenerations':2,'config':{'populationSize':1},'onlineControl':{'auditDirectory':str(self.audit)},'guidance':{'auditDirectory':str(self.guide)}}})
  (self.audit/'control-decisions.jsonl').write_text('');(self.audit/'generation-stats.jsonl').write_text('\n'.join(json.dumps({'parentHv':.5,'unionHv':.5,'probability':.5,'novelty':0,'gain':0}) for _ in [1,2]));self.flush()
 def save(self,p,d):p.write_text(json.dumps(d))
 def flush(self):
  p=self.audit/'runtime-populations.jsonl';p.write_text('\n'.join(json.dumps(r) for r in self.rows));self.save(self.audit/'audit-files.json',{'runtime-populations.jsonl':report.sha(p)})
 def test_report_embeds_population_and_rejects_broken_accounting(self):
  data=report.build(self.base,partial=True);self.assertEqual(1,len(data['seeds']));self.assertEqual(1,len(data['seeds'][0]['populationDictionary']));self.assertIn('运行时变化',(self.base/'运行时变化_预览.html').read_text());self.rows[1]['selectedDelta']=.1;self.flush()
  with self.assertRaises(AssertionError):report.build(self.base,partial=True)
 def test_report_rejects_untraceable_injected_candidates(self):
  self.rows[1]['injectedGuideCount']=1;self.flush()
  with self.assertRaises(AssertionError):report.build(self.base,partial=True)

if __name__=='__main__':unittest.main()
