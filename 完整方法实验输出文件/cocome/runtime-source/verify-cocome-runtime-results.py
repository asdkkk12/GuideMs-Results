from pathlib import Path
from decimal import Decimal
import json,hashlib,statistics,math,re,collections
OUT=Path('/Users/yuanyaowu/Desktop/新实验');NAMES=['cocome'];KEYS=['IFN','CHD','Instability','UCM','CMQ'];state=json.loads((OUT/'cocome-runtime-rerun-status.json').read_text());assert state['status']=='success';history=Path(state['history']);SEEDS=state['seeds'];manifest=json.loads((OUT/'cocome-runtime-rerun-manifest.json').read_text());rows=[]
for r in json.loads((history/'all-80-runs.json').read_text()):
 if r['case'] not in NAMES:rows.append(r)
for name in NAMES:
 data=json.loads((OUT/name/'report/fresh-full-results.json').read_text());assert data['sampleCount']==10 and data['edCalculated'] is False;cfg=json.loads((OUT/name/'run-config.json').read_text());assert hashlib.sha256(Path(cfg['systems'][0]['input']).read_bytes()).hexdigest()==data['inputHash'];assert sorted(r['seed'] for r in data['runs'])==sorted(SEEDS);assert 'ED' not in data['aggregates']
 for r in data['runs']:
  assert 'ED' not in r;p=OUT/r['runFile'];assert hashlib.sha256(p.read_bytes()).hexdigest()==r['sha256'];raw=json.loads(p.read_text());run=raw['run'];assert run['inputHash']==data['inputHash'];assert run['status']=='success' and run['completedGenerations']==run['config']['generations'] and run['config']['seed']==r['seed'];assert raw['representative']['valid'];assert run['guidance']['mode']==run['onlineControl']['mode']=='jev';rows.append({'case':name,**r})
 for k in KEYS:
  values=[r[k] for r in data['runs']];assert all(math.isfinite(v) for v in values);exact=float(sum(Decimal(str(v)) for v in values)/Decimal(10));assert abs(exact-data['aggregates'][k]['mean'])<1e-12;assert math.isclose(statistics.stdev(values),data['aggregates'][k]['sampleSD'],rel_tol=1e-12,abs_tol=1e-12)
 assert len(list((OUT/name/'report/visualizations').glob('seed-*/*.req')))==10
for file,sha in manifest['otherCaseRawHashes'].items():assert hashlib.sha256((OUT/file).read_bytes()).hexdigest()==sha
before=(history/'新实验汇总Case.md').read_text();after=(OUT/'新实验汇总Case.md').read_text();split=lambda s:{p.splitlines()[0][3:]:p for p in re.split(r'(?m)(?=^## )',s)[1:]};b=split(before);a=split(after)
for name in ['loan','library','trainticket','piggy','spring','java-online-taxi','light-reading']:assert b[name]==a[name],name
for name in NAMES:
 section=a[name];assert '|ED' not in section and '|HV' not in section and '|MS_Num' not in section;assert len(re.findall(r'^\|(?:101|103|107|109|113|127|131|137|139|149)\|',section,re.M))==10
counts=collections.Counter(r['case'] for r in rows);assert len(rows)==80 and len(counts)==8 and set(counts.values())=={10}
(OUT/'all-80-runs.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n')
proof={'status':'verified','freshRuns':10,'freshCases':NAMES,'reportedMetrics':KEYS,'newEDCalculated':False,'meanAndSampleSDVerified':True,'currentCaseCounts':dict(counts),'other70RawHashesUnchanged':True,'otherSevenSummarySectionsByteIdentical':True,'visualizations':10,'batchId':state['batchId']}
batch=json.loads((OUT/'batch-status.json').read_text())
for entry in batch['cases']:
 if entry['case'] in NAMES:
  name=entry['case'];priorIssue=entry.pop('recoveredReportError',None);entry.update(status='success',batchId=state['batchId'],started=state['cases'][name]['started'],finished=state['cases'][name]['finished'])
  if priorIssue:entry['previousBatchReportIssue']=priorIssue
(OUT/'batch-status.json').write_text(json.dumps(batch,ensure_ascii=False,indent=2)+'\n')
(OUT/'cocome-runtime-rerun-validation.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n');print(json.dumps(proof,ensure_ascii=False))
for name in NAMES:
 d=json.loads((OUT/name/'report/fresh-full-results.json').read_text());print(name,{k:round(d['aggregates'][k]['mean'],6) for k in KEYS})
