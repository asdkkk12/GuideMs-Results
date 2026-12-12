#!/usr/bin/env python3
"""Build an offline, interactive population/HV/guidance report from measured traces."""
from pathlib import Path
import argparse,json,collections,hashlib,statistics,math

def read(p):return json.loads(p.read_text())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def build(study,partial=False):
 cfg=read(study/'run-config.json');case=cfg['systems'][0]['id'];root=study/'experiment'/case;cal=read(root/'calibration.json');choice=read(root/'selection-jev.json');data={'case':case,'metricOrder':['IFN','CHD','CMQ','Instability','UCM'],'config':choice['config'],'normalization':cal['normalization'],'seeds':[],'partial':partial};hashes={};proof=[]
 for seed in cfg['validationSeeds']:
  result=root/'online-jev/guidance-jev'/f'run-jev-{seed}.json'
  if partial and (study/'runtime-normalized').exists():
   manifest=study/'runtime-normalized/normalization-manifest.json'
   if not manifest.exists() or seed not in [r['seed'] for r in read(manifest)['runs']]:continue
  if not result.exists():
   if partial:continue
   raise ValueError('Missing formal seed '+str(seed))
  final=read(result);run=final['run'];assert run['status']=='success';audit=Path(run['onlineControl']['auditDirectory']);guide=Path(run['guidance']['auditDirectory']);raw_path=audit/'runtime-populations.jsonl';normalized=study/'runtime-normalized'/f'seed-{seed}.jsonl';path=normalized if normalized.exists() else raw_path;hashes[str(path)]=sha(path)
  data.setdefault('model',read(guide/'dependency-snapshot.json'))
  assert read(audit/'audit-files.json')['runtime-populations.jsonl']==sha(raw_path),'Raw trace is not bound to the run audit'
  if normalized.exists():
   binding=next(r for r in read(study/'runtime-normalized/normalization-manifest.json')['runs'] if r['seed']==seed);assert binding['sourceSha256']==sha(raw_path) and binding['normalizedSha256']==sha(path)
  stats=[json.loads(l) for l in (audit/'generation-stats.jsonl').read_text().splitlines()];control={r['generation']:r for r in map(json.loads,(audit/'control-decisions.jsonl').read_text().splitlines())};windows={w['generation']:w for w in [read(p) for p in sorted(guide.glob('window-*.json'))]}
  traces=[json.loads(l) for l in path.read_text().splitlines()];assert len(traces)==run['completedGenerations'];assert [t['generation'] for t in traces]==list(range(1,len(traces)+1));assert len(windows)==(len(traces)-1)//cfg['guidance']['intervalGenerations']
  records=[];dictionary=[];ids={};interventions=[];previous=None
  def encode(snapshot):
   out=[]
   for member in snapshot['members']:
    key=tuple(member['chromosome']);values=[member['chromosome'],member['metrics'],member['serviceCount'],member['normalizedLoss']]
    if key not in ids:ids[key]=len(dictionary);dictionary.append(values)
    else:assert dictionary[ids[key]]==values,'Same genotype with inconsistent metrics'
    out.append(ids[key])
   return {'size':snapshot['size'],'unique':snapshot['uniqueGenotypes'],'frontPoints':snapshot['nonDominatedObjectivePoints'],'members':out}
  for i,t in enumerate(traces):
   g=t['generation'];eps=1e-9
   assert all(math.isfinite(t[k]) for k in ['parentHv','ordinaryUnionHv','unionHv','selectedHv','ordinaryCoverageGain','guideMarginalCoverage','selectionTruncationDelta','selectedDelta'])
   assert abs(t['selectedDelta']-sum(t[k] for k in ['ordinaryCoverageGain','guideMarginalCoverage','selectionTruncationDelta']))<eps
   assert t['ordinaryCoverageGain']>=-eps and t['guideMarginalCoverage']>=-eps and t['selectionTruncationDelta']<=eps
   assert abs(t['parentHv']-stats[i]['parentHv'])<eps and abs(t['unionHv']-stats[i]['unionHv'])<eps
   if previous is not None:assert abs(t['parentHv']-previous)<eps
   previous=t['selectedHv']
   expected=windows.get(g-1,{}).get('selectedCount',0);assert t['injectedGuideCount']==expected
   r={k:v for k,v in t.items() if k not in ['parent','offspring','selected','normalization','metricOrder','decompositionOrder']}
   for k in ['parent','offspring','selected']:r[k]=encode(t[k]);assert r[k]['size']==run['config']['populationSize']
   r['probability']=stats[i]['probability'];r['novelty']=stats[i]['novelty'];r['gain']=stats[i]['gain'];r['control']=control.get(g);r['hvChanged']=abs(t['selectedDelta'])>1e-10
   if g in windows:
    w=windows[g];rejections=collections.Counter(c.get('rejection','UNKNOWN') for c in w['candidates'] if c.get('status')=='rejected');generationSuccess=sum(c.get('status')=='success' for c in w['generationCalls']);selectionSuccess=sum(c.get('response',{}).get('status')=='success' for c in w['selectionCalls']);losses=w['medianLosses'];rankable=[(j,v) for j,v in enumerate(losses) if v is not None]
    if rankable:assert w['selectedMetric']==data['metricOrder'][max(rankable,key=lambda jv:jv[1])[0]]
    event={k:w.get(k) for k in ['generation','effectiveGeneration','selectedMetric','medianLosses','selectedCount','retainedCount','skipReason','selectionStopped','evidenceHash','fixedReference','base','windowMillis']}
    event.update(tasks=len(w.get('tasks',[])),generatorCalls=len(w['generationCalls']),generatorSuccess=generationSuccess,selectionCalls=len(w['selectionCalls']),selectionSuccess=selectionSuccess,candidates=len(w['candidates']),eligible=sum(c.get('status')=='eligible' for c in w['candidates']),rejections=dict(rejections),selected=[{'id':c['id'],'retained':c.get('retainedAfterNextSelection'),'metricDelta':c.get('rawMetricDelta'),'chromosome':c.get('chromosome'),'metrics':c.get('solution',{}).get('metrics')} for c in w['selected']],rawFile=str((guide/f'window-{g:04d}.json').relative_to(study)),lossTolerance=cfg['guidance']['lossTolerance'],interval=cfg['guidance']['intervalGenerations'])
    r['intervention']=event;interventions.append(event)
   records.append(r)
  assert abs(records[-1]['selectedHv']-final['hv'])<1e-9
  totals={'windows':len(interventions),'attemptedWindows':sum(w['generatorCalls']>0 for w in interventions),'eligibleWindows':sum(w['eligible']>0 for w in interventions),'injectedWindows':sum(w['selectedCount']>0 for w in interventions),'retainedWindows':sum((w['retainedCount'] or 0)>0 for w in interventions),'injectedCandidates':sum(w['selectedCount'] for w in interventions),'retainedCandidates':sum(w['retainedCount'] or 0 for w in interventions),'targets':dict(collections.Counter(w['selectedMetric'] or 'unrankable' for w in interventions))}
  totals.update(generatorRequests=sum(w['generatorCalls'] for w in interventions),generatorSuccess=sum(w['generatorSuccess'] for w in interventions),selectionRequests=sum(w['selectionCalls'] for w in interventions),selectionSuccess=sum(w['selectionSuccess'] for w in interventions),generationFailedWindows=sum(w['skipReason']=='GENERATION_FAILED' for w in interventions),noEligibleWindows=sum(w['skipReason']=='NO_ELIGIBLE_IMPROVEMENT' for w in interventions),hvIncreases=sum(r['selectedDelta']>1e-10 for r in records),hvDecreases=sum(r['selectedDelta']<-1e-10 for r in records))
  data['seeds'].append({'seed':seed,'finalHv':final['hv'],'metrics':final['representative']['metrics'],'records':records,'populationDictionary':dictionary,'totals':totals,'traceFile':str(path.relative_to(study)),'rawTraceFile':str(raw_path.relative_to(study))});proof.append({'seed':seed,'generations':len(records),'finalHv':final['hv'],'traceSha256':hashes[str(path)],'populationDictionarySize':len(dictionary),**totals})
 if not partial:assert len(data['seeds'])==10
 out=study/('运行时变化_预览.html' if partial else '运行时变化.html');payload=json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c');template=Path(__file__).with_name('runtime-changes-template.html').read_text();assert '__DATA__' in template;out.write_text(template.replace('__DATA__',payload))
 report=study/('runtime-preview' if partial else 'report');report.mkdir(exist_ok=True);(report/'runtime-trace-validation.json').write_text(json.dumps({'status':'partial' if partial else 'verified','seedCount':len(proof),'checks':['one complete population per stage per generation','fixed population size','HV accounting reconciliation','parent/union HV matches independent observer','selected-to-next-parent HV continuity','last selected HV matches final run','injected counts match preceding guidance window','shortfall metric matches maximum median loss'],'runs':proof},ensure_ascii=False,indent=2)+'\n')
 print(json.dumps({'html':str(out),'bytes':out.stat().st_size,'seeds':len(proof),'runs':proof},ensure_ascii=False))
 return data
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('study',type=Path);p.add_argument('--partial',action='store_true');args=p.parse_args();build(args.study,args.partial)
