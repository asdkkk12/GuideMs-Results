from pathlib import Path
import concurrent.futures,datetime,json,os,getpass,subprocess,sys,shutil,hashlib,re,statistics,threading
ROOT=Path('/Users/yuanyaowu/Desktop/实验室材料/UnifyMs/UnifyMS代码');OUT=Path('/Users/yuanyaowu/Desktop/新实验');NAMES=['cocome'];KEYS=['IFN','CHD','Instability','UCM','CMQ'];RAW_ORDER=['IFN','CHD','CMQ','Instability','UCM'];SEEDS=[101,103,107,109,113,127,131,137,139,149]
SOURCES={'cocome':ROOT/'cocome.remodel','loan':ROOT/'loan.remodel','library':ROOT/'library.remodel','java-online-taxi':Path('/Volumes/PPLE/UnifyMS实验结果/四层模型消融实验/java-online-taxi/shared/java-online-taxi.remodel')}
env=os.environ.copy();env['PYTHONDONTWRITEBYTECODE']='1';env['UNIFYMS_RUNTIME_TRACE']='true'
for key in ['CHATFIRE_API_KEY','TYPESAFE_API_KEY']:
 if not env.get(key):env[key]=getpass.getpass(key+' (hidden, runtime only): ')
 if not env[key].strip():raise RuntimeError('Missing runtime credential')

stamp=datetime.datetime.now().astimezone().strftime('%Y%m%d-%H%M%S');batchId='cocome-runtime-rerun-'+stamp;history=OUT/'history'/batchId;history.mkdir(parents=True,exist_ok=False)
summary=OUT/'新实验汇总Case.md';original=summary.read_text();(history/summary.name).write_text(original)
for name in ['all-80-runs.json','api-execution-audit.json','completion-validation.json','batch-status.json','batch-manifest.json']:
 p=OUT/name
 if p.exists():shutil.copy2(p,history/name)
for name in NAMES:
 target=OUT/name
 if target.exists():shutil.move(str(target),str(history/name))
 (target/'input').mkdir(parents=True)
 source=SOURCES[name];dest=target/'input'/source.name;shutil.copy2(source,dest)
 cfg=json.loads((OUT/'configs'/(name+'.json')).read_text());shutil.copy2(OUT/'configs'/(name+'.json'),history/(name+'-config-before.json'));cfg['systems'][0]['input']=str(dest);cfg['outputDirectory']=str(target/'experiment');cfg['validationSeeds']=SEEDS;cfg['calibrationSeeds']=[11];cfg['populationSizing']='input-aware';cfg['guidance']['generator']['maxOutputTokens']=4096;cfg['guidance']['mode']='jev';cfg['onlineControl']['mode']='jev';cfg['selector']='jev'
 (OUT/'configs'/(name+'.json')).write_text(json.dumps(cfg,ensure_ascii=False,indent=2)+'\n');(target/'run-config.json').write_text(json.dumps(cfg,ensure_ascii=False,indent=2)+'\n')
# Inventory the other five Cases' saved final results. They must not change.
otherRows=[r for r in json.loads((history/'all-80-runs.json').read_text()) if r['case'] not in NAMES];assert len(otherRows)==70
otherHashes={r['runFile']:hashlib.sha256((OUT/r['runFile']).read_bytes()).hexdigest() for r in otherRows}
chunks=re.split(r'(?m)(?=^## )',original);otherSections={p.splitlines()[0][3:]:p for p in chunks[1:] if p.splitlines()[0][3:] in ['loan','library','trainticket','piggy','spring','java-online-taxi','light-reading']};assert len(otherSections)==7
status={'batchId':batchId,'status':'running','started':datetime.datetime.now().astimezone().isoformat(),'cases':{n:{'status':'queued','completedSeeds':0} for n in NAMES},'seeds':SEEDS,'calibrationSeeds':[11],'reportedMetrics':KEYS,'edCalculated':False,'allRunsRetained':True,'history':str(history)};lock=threading.Lock();results={}
def save(p,d):
 t=p.with_suffix(p.suffix+'.partial');t.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n');t.replace(p)
def audit(base,case,runs):
 calls={'generator':{'success':0,'records':0,'failed':0},'selection':{'success':0,'records':0,'failed':0}};online={'requestCount':0,'fallbackCount':0};selected=retained=windows=0;failures={}
 for r in runs:
  run=r['run'];g=run['guidance'];p=run['onlineControl'];assert g['mode']==p['mode']=='jev';paths=list(Path(g['auditDirectory']).glob('window-*.json'));assert len(paths)==g['windowCount']==(run['config']['generations']-1)//10
  for wpath in paths:
   w=json.loads(wpath.read_text());windows+=1;selected+=w.get('selectedCount',0);retained+=w.get('retainedCount',0)
   for label,key in [('generator','generationCalls'),('selection','selectionCalls')]:
    for c in w.get(key,[]):
     c=c.get('response',c) if label=='selection' else c
     calls[label]['records']+=1;calls[label]['success' if c.get('status')=='success' else 'failed']+=1
     if label=='generator':assert c['request']['max_tokens']==4096
     if c.get('status')!='success':
      tag=label+': '+str(c.get('httpStatus'))+' '+str(c.get('error',''))[:180];failures[tag]=failures.get(tag,0)+1
  for key in online:online[key]+=p.get(key,0)
 return {'case':case,'batchId':batchId,'calls':calls,'onlineControl':online,'windows':windows,'selected':selected,'retained':retained,'failures':failures}
def summarize(name):
 base=OUT/name;cfg=json.loads((base/'run-config.json').read_text());case=cfg['systems'][0]['id'];cal=json.loads((base/'experiment'/case/'calibration.json').read_text());sel=json.loads((base/'experiment'/case/'selection-jev.json').read_text());assert sel['status']=='success' and sel['mock'] is False
 rs=[];rows=[]
 for seed in SEEDS:
  path=base/'experiment'/case/'online-jev/guidance-jev'/('run-jev-'+str(seed)+'.json');r=json.loads(path.read_text());run=r['run'];assert run['status']=='success' and run['config']['seed']==seed and run['completedGenerations']==run['config']['generations'];assert run['inputHash']==cal['inputHash'];assert r['representative']['valid']
  row={'seed':seed,'MS_Num':r['representative']['serviceCount'],'HV':r['hv'],'evaluations':run['evaluations'],'completedGenerations':run['completedGenerations'],'runFile':str(path.relative_to(OUT)),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'batchId':batchId};row.update(zip(RAW_ORDER,r['representative']['metrics']));rows.append(row);rs.append(r)
 aggregate={k:{'mean':statistics.mean(r[k] for r in rows),'sampleSD':statistics.stdev(r[k] for r in rows)} for k in ['MS_Num']+KEYS+['HV']}
 data={'schema':'full-five-metrics-rerun-v1','case':name,'batchId':batchId,'sampleCount':10,'seeds':SEEDS,'selectedConfig':sel['choice'],'metricVersion':cal['metricVersion'],'inputHash':cal['inputHash'],'normalization':cal['normalization'],'edCalculated':False,'aggregates':aggregate,'runs':rows};save(base/'report/fresh-full-results.json',data);a=audit(base,name,rs);save(base/'report/api-execution-audit.json',a);return data,a

def render_case(name):
 if name not in results:return '## '+name+'\n\n本次重新运行完整 UnifyMS，各10个固定种子；当前状态：'+status['cases'][name]['status']+'。旧均值暂不作为本次结果，完成后只展示五指标。\n\n'
 d,a=results[name];lines=['## '+name,'','本次重跑批次：`'+batchId+'`。所选配置：`'+d['selectedConfig']+'`。完整方法 O/P/G 全部开启，各10次；此 Case 暂不计算或展示 ED。','','### 指标结果（五指标十次均值 ± 样本标准差）','','|IFN ↓|CHD ↑|Instability ↑|UCM ↑|CMQ ↑|','|---:|---:|---:|---:|---:|','|'+'|'.join(f"{d['aggregates'][k]['mean']:.6f} ± {d['aggregates'][k]['sampleSD']:.6f}" for k in KEYS)+'|','','### 十个种子的逐次结果','','|seed|IFN ↓|CHD ↑|Instability ↑|UCM ↑|CMQ ↑|原始输出|','|---|---:|---:|---:|---:|---:|---|']
 for r in d['runs']:lines.append('|'+str(r['seed'])+'|'+'|'.join(f'{r[k]:.6f}' for k in KEYS)+'|[JSON]('+r['runFile']+')|')
 g=a['calls']['generator'];c=a['calls']['selection'];lines+=['','[机器汇总]('+name+'/report/fresh-full-results.json) · [调用与失败审计]('+name+'/report/api-execution-audit.json) · [拆分图及逐次报告]('+name+'/report/ten-run-results.md)。',f"生成/响应校验成功 {g['success']}/{g['records']}；候选优选成功 {c['success']}/{c['records']}。失败窗口均保留，不以结果或接口成功情况筛选种子。",'','']
 return '\n'.join(lines)

def publish():
 parts=re.split(r'(?m)(?=^## )',original)
 for i in range(1,len(parts)):
  heading=parts[i].splitlines()[0][3:]
  if heading in NAMES:parts[i]=render_case(heading)
  elif heading=='执行状态':
   rows=['## 执行状态','','|Case|状态|','|---|---|']
   for name in ['cocome','loan','library','trainticket','piggy','spring','java-online-taxi','light-reading']:rows.append('|'+name+'|'+(status['cases'][name]['status'] if name in NAMES else 'success（保留原批次）')+'|')
   parts[i]='\n'.join(rows)+'\n\n'
  elif heading=='完整配置与外部调用审计':
   lines=parts[i].splitlines()
   for j,line in enumerate(lines):
    for name in NAMES:
     if line.startswith('|'+name+'|'):
      if name not in results:lines[j]='|'+name+'|待完成|待完成|待完成|待完成|待完成|待完成|'
      else:
       data,a=results[name];cfg=json.loads((OUT/name/'run-config.json').read_text());case=cfg['systems'][0]['id'];s=json.loads((OUT/name/'experiment'/case/'selection-jev.json').read_text())['config'];g=a['calls']['generator'];c=a['calls']['selection'];o=a['onlineControl'];lines[j]=f"|{name}|{s['populationSize']}|{s['generations']}|{g['success']}/{g['records']}|{c['success']}/{c['records']}|{o['requestCount']}/{o['fallbackCount']}|{a['selected']}/{a['retained']}|"
   parts[i]='\n'.join(lines)+'\n'
 new=''.join(parts)
 note='\n> 本次仅重跑 cocome，并逐代记录种群与 HV 变化（批次 `'+batchId+'`），替换对应 Case 的结果；此 Case 仅展示五指标，不计算 ED。其余七个 Case 保留原批次内容，其 ED 说明仅适用于此前批次的七个 Case。原汇总及旧全局索引已保存在 history/'+batchId+'。\n'
 new=new.replace('# 新实验汇总Case\n','# 新实验汇总Case\n'+note,1)
 # The original audit paragraph referred to one common 80-run cohort; explicitly update its scope.
 new=new.replace('本轮生成请求固定','原批次及本次重跑的生成请求固定').replace('未混入本轮80次结果','未混入各 Case 当前展示结果')
 summary.write_text(new);save(OUT/'cocome-runtime-rerun-status.json',status)

publish()
manifest={'batchId':batchId,'cases':NAMES,'seeds':SEEDS,'calibrationSeeds':[11],'profile':'formal','freshCalibrationAndOfflineSelection':True,'fullComponents':['offline-jev','online-jev','llm-generation','jev-candidate-selection'],'outputTokens':4096,'reportedMetrics':KEYS,'edCalculated':False,'otherCaseRawHashes':otherHashes,'history':str(history)};save(OUT/'cocome-runtime-rerun-manifest.json',manifest)

def run_case(name):
 with lock:status['cases'][name].update(status='running',started=datetime.datetime.now().astimezone().isoformat());publish()
 print('START CASE',name,flush=True);log=OUT/'logs'/(name+'-'+batchId+'.log')
 try:
  with log.open('w') as stream:
   p=subprocess.run([sys.executable,str(ROOT/'scripts/run-guidance-study.py'),'--config',str(OUT/'configs'/(name+'.json')),'--output',str(OUT/name),'--arms','jev','--workers','4','--resume','--skip-build'],cwd=ROOT,env=env,stdout=stream,stderr=subprocess.STDOUT)
  if p.returncode:raise RuntimeError('Study failed; see '+str(log))
  data,a=summarize(name)
  with lock:results[name]=(data,a);status['cases'][name].update(status='success',completedSeeds=10,finished=datetime.datetime.now().astimezone().isoformat());publish()
  print('DONE CASE',name,flush=True)
 except Exception as e:
  with lock:status['cases'][name].update(status='failed',error=str(e));publish()
  print('FAILED CASE',name,str(e),flush=True)

with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
 for f in concurrent.futures.as_completed([pool.submit(run_case,n) for n in NAMES]):f.result()
for path,sha in otherHashes.items():assert hashlib.sha256((OUT/path).read_bytes()).hexdigest()==sha,'Other Case modified: '+path
final=summary.read_text();finalparts={p.splitlines()[0][3:]:p for p in re.split(r'(?m)(?=^## )',final)[1:]}
for name,section in otherSections.items():assert finalparts[name]==section,'Other Case section modified: '+name
if len(results)==1:
 rows=otherRows+[{'case':n,**r} for n in NAMES for r in results[n][0]['runs']];assert len(rows)==80;save(OUT/'all-80-runs.json',rows)
 oldaudits=json.loads((history/'api-execution-audit.json').read_text());currentAudits=[]
 for name in NAMES:
  a=results[name][1];g=a['calls']['generator'];c=a['calls']['selection'];cfg=json.loads((OUT/name/'run-config.json').read_text());case=cfg['systems'][0]['id'];effective=json.loads((OUT/name/'experiment'/case/'selection-jev.json').read_text())['config'];currentAudits.append({'case':name,'batchId':batchId,'sampleCount':10,'seeds':SEEDS,'configuration':effective,'guidanceWindows':a['windows'],'calls':{'generationRecords':g['records'],'generationSuccess':g['success'],'generationFailed':g['failed'],'candidateSelectionRecords':c['records'],'candidateSelectionSuccess':c['success'],'candidateSelectionFailed':c['failed']},'onlineControl':a['onlineControl'],'selected':a['selected'],'retained':a['retained'],'failures':a['failures']})
 save(OUT/'api-execution-audit.json',[a for a in oldaudits if a['case'] not in NAMES]+currentAudits)
 validation={'status':'verified','cases':8,'formalRuns':80,'currentCaseCount':8,'currentFormalRunCount':80,'freshRerunCases':NAMES,'freshRerunCount':10,'otherCaseCount':7,'otherFormalRunCount':70,'otherCaseRawHashesUnchanged':True,'otherCaseSummarySectionsUnchanged':True,'rerunEDCalculated':False,'batchId':batchId};save(OUT/'completion-validation.json',validation)
 oldstatus=json.loads((history/'batch-status.json').read_text());oldstatus.update(status='success',freshRerunBatchId=batchId,validatedFormalRuns=80)
 for r in oldstatus['cases']:
  if r['case'] in NAMES:r.update(status='success',batchId=batchId,finished=status['cases'][r['case']]['finished'])
 save(OUT/'batch-status.json',oldstatus)
status.update(status='success' if len(results)==1 else 'incomplete',finished=datetime.datetime.now().astimezone().isoformat());publish()
print('BATCH',status['status'],len(results),'/1 Case complete; other seven unchanged',flush=True)
