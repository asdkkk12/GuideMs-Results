#!/usr/bin/env python3
"""Validate a fresh forty-run study, export models and compute per-run ED."""
import collections,csv,datetime,hashlib,json,math,statistics,sys
from pathlib import Path
from merm_model import export_req,parse_req,write_json
from merm_view import render_svg,render_html
ARMS={'full':'Full：完整方法','without-offline':'−O：无离线选参','without-probability':'−P：无动态概率','without-guidance':'−G：无候选引导'}
SEEDS=[101,103,107,109,113,127,131,137,139,149]
KEYS=['MS_Num','IFN','CHD','Instability','UCM','CMQ','ED','HV']
EDKEYS=['IFN','CHD','Instability','UCM','CMQ']
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def audit(summary,indexname):
 p=Path(summary['auditDirectory']);f=p/indexname
 assert sha(f)==summary['auditIndexSha256']
 for name,h in read(f).items():
  target=(p/name).resolve();assert target.is_relative_to(p.resolve()) and sha(target)==h

def calls_stats(calls):
 attempted=[c for c in calls if c.get('attempted',True)];known=[]
 for c in attempted:
  usage=(c.get('response') or {}).get('usage') or {};v=usage.get('prompt_tokens',usage.get('input_tokens'))
  if v is not None:known.append(v)
 return dict(requests=len(attempted),failures=sum(c.get('status')!='success' for c in attempted),localFailures=sum(c.get('status')!='success' for c in calls if not c.get('attempted',True)),keep=sum(c.get('status')=='success' and c.get('choice')=='KEEP' for c in attempted),knownInputTokens=sum(known),unknownUsageCalls=len(attempted)-len(known),responseMillis=sum(c.get('responseMillis',0) for c in attempted))

def main():
 root=Path(sys.argv[1]).resolve();case='Trainticket';cfg=read(root/'run-config.json');exp=root/'experiment'/case;cal=read(exp/'calibration.json');sel=read(exp/'selection-jev.json');status=read(root/'study-status.json')
 assert status['status']=='search-complete' and len(status['runs'])==40
 rows=[];modules=[];failures=collections.Counter();filehash={};shortfalls=collections.Counter();skipreasons=collections.Counter();rejections=collections.Counter()
 for arm in ARMS:
  for seed in SEEDS:
   d=root/'arms'/arm/('seed-'+str(seed));r=read(d/'run.json');run=r['run'];manifest=read(d/'manifest.json');c=run['config'];rep=r['representative'];v=rep['metrics']
   assert run['status']=='success' and r['arm']==arm and c['seed']==seed
   assert run['inputHash']==cal['inputHash'] and run['metricVersion']==cal['metricVersion']
   expected='C0' if arm=='without-offline' else sel['choice'];assert c['id']==expected
   cc=cal['candidates'][expected]['config']
   assert all(c[k]==cc[k] for k in ['populationSize','generations','crossoverProbability','crossP'])
   assert run['completedGenerations']==c['generations'] and c['evaluationBudget']==0
   assert manifest['calibrationSha256']==sha(exp/'calibration.json') and manifest['selectionSha256']==sha(exp/'selection-jev.json')
   assert manifest['configSha256']==sha(root/'run-config.json')
   audit(run['onlineControl'],'audit-files.json')
   probability=[read(f) for f in sorted((d/'audit/requests').glob('*.json'))]
   decisions=[json.loads(s) for s in (d/'audit/control-decisions.jsonl').read_text().splitlines()]
   assert all(x['generation']%10==0 and x['generation']<c['generations'] for x in decisions)
   if arm=='without-probability':
    assert not probability and run['onlineControl']['requestCount']==0 and run['onlineControl']['finalProbability']==c['crossoverProbability']
    assert all(x['probabilityBefore']==c['crossoverProbability'] and x['probabilityAfter']==c['crossoverProbability'] for x in decisions)
   else:assert len(decisions)==(c['generations']-1)//10
   windows=[];generations=[];choices=[]
   if arm=='without-guidance':assert run.get('guidance') is None and run['guidanceEvaluations']==0 and not (d/'guidance').exists()
   else:
    audit(run['guidance'],'guidance-files.json');windows=[read(f) for f in sorted((d/'guidance').glob('window-*.json'))];assert len(windows)==(c['generations']-1)//10
    for w in windows:
     shortfalls[(arm,w.get('selectedMetric'))]+=1;skipreasons[(arm,w.get('skipReason'))]+=1
     for candidate in w.get('candidates',[]):
      if candidate.get('rejection'):rejections[(arm,str(candidate['rejection']))]+=1
     assert w['generation']%10==0 and w['generation']<c['generations'];generations+=w['generationCalls'];choices += [x['response'] for x in w['selectionCalls']]
   for name,calls in [('probability-JEV',probability),('generation-LLM',generations),('candidate-JEV',choices)]:
    modules.append(dict(arm=arm,seed=seed,module=name,**calls_stats(calls)))
    for call in calls:
     if call.get('status')!='success':failures[(arm,name,call.get('error','unknown'),bool(call.get('attempted',True)))]+=1
   rows.append(dict(arm=arm,seed=seed,MS_Num=rep['serviceCount'],IFN=v[0],CHD=v[1],CMQ=v[2],Instability=v[3],UCM=v[4],HV=r['hv'],generations=run['completedGenerations'],evaluations=run['evaluations'],candidateEvaluations=run['guidanceEvaluations'],generatedCandidates=sum(len(w.get('candidates',[])) for w in windows),eligibleCandidates=sum(c.get('status')=='eligible' for w in windows for c in w.get('candidates',[])),selected=sum(w.get('selectedCount',0) for w in windows),retained=sum(w.get('retainedCount',0) for w in windows),workerSeconds=run['workerMillis']/1000,representativeChromosomeHash=hashlib.sha256(json.dumps(rep['chromosome'],separators=(',',':')).encode()).hexdigest(),frontSolutionsHash=hashlib.sha256(json.dumps(sorted([(x['chromosome'],x['metrics']) for x in run['front']]),separators=(',',':')).encode()).hexdigest(),run=str((d/'run.json').relative_to(root))))
   vis=d/'visualization';vis.mkdir(exist_ok=True);req=vis/(case+'.req');export_req(d/'run.json',root/'shared'/ (case+'.remodel'),root/'shared/model-snapshot.json',req);model=parse_req(req)
   assert not any(x.get('severity')=='error' for x in model['diagnostics'])
   uc,ul=render_svg(model,'usecases');dom,dl=render_svg(model,'domain');model['layout']={'usecases':ul,'domain':dl}
   for name,data in [(case+'-usecases.svg',uc),(case+'-domain.svg',dom),(case+'-merm.html',render_html(model,uc,dom))]:(vis/name).write_text(data)
   write_json(vis/(case+'-merm.json'),model);write_json(vis/(case+'-diagnostics.json'),model['diagnostics'])
   for f in vis.iterdir():filehash[str(f.relative_to(root))]=sha(f)
 bounds={k:dict(min=min(r[k] for r in rows),max=max(r[k] for r in rows)) for k in EDKEYS}
 for r in rows:
  sq=[]
  for k in EDKEYS:
   lo,hi=bounds[k]['min'],bounds[k]['max'];z=(r[k]-lo)/(hi-lo) if hi>lo else (0 if k=='IFN' else 1);sq.append((z-(0 if k=='IFN' else 1))**2)
  r['ED']=math.sqrt(sum(sq))
 aggregates={a:{k:dict(mean=statistics.mean(r[k] for r in rows if r['arm']==a),sampleStd=statistics.stdev(r[k] for r in rows if r['arm']==a)) for k in KEYS} for a in ARMS}
 ranks={}
 for k in EDKEYS+['ED']:
  order=sorted(ARMS,key=lambda a:aggregates[a][k]['mean'],reverse=k not in ['IFN','ED']);ranks[k]=[dict(arm=a,rank=1+sum((aggregates[b][k]['mean']<aggregates[a][k]['mean'] if k in ['IFN','ED'] else aggregates[b][k]['mean']>aggregates[a][k]['mean']) and not math.isclose(aggregates[b][k]['mean'],aggregates[a][k]['mean'],rel_tol=1e-10,abs_tol=1e-12) for b in ARMS)) for a in order]
 out=root/'report';out.mkdir(exist_ok=True)
 result=dict(case=case,protocolVersion='fresh-four-arm-v1',metricVersion=cal['metricVersion'],inputHash=cal['inputHash'],normalization=cal['normalization'],selectedConfig=sel['choice'],seeds=SEEDS,aggregates=aggregates,runs=rows,moduleStatistics=modules,files=filehash,edBounds=bounds,rankings=ranks)
 write_json(out/'candidate-rejections.json',[dict(arm=a,reason=reason,count=n) for (a,reason),n in sorted(rejections.items())]);write_json(out/'results.json',result);write_json(out/'ed-calculation.json',dict(bounds=bounds,ideal=[0,1,1,1,1],order=EDKEYS,zeroSpan='zero contribution',formula='sqrt(sum((z-ideal)^2))',aggregation='mean of per-run ED',runs=[{k:r[k] for k in ['arm','seed']+EDKEYS+['ED']} for r in rows]));write_json(out/'call-failures.json',[dict(arm=a,module=m,error=e,attempted=t,count=n) for (a,m,e,t),n in sorted(failures.items())])
 for name,data in [('runs.csv',rows),('module-statistics.csv',modules)]:
  with (out/name).open('w',newline='') as f:w=csv.DictWriter(f,list(data[0]));w.writeheader();w.writerows(data)
 md=['## Trainticket','','本节新增日期：2026-11-27。','','### 分组与实验口径','','四组均为本次重新运行，每组十个配对种子；Full 未导入历史结果。六组配置以校准种子 11 新校准，真实离线 JEV 选中 '+sel['choice']+'，Full、−P、−G 共享该选择；−O 固定 C0。10 代观察窗口，末代不调用；候选退化门槛 0.5。按名义代数执行，各组实际评价量单列，不宣称等预算。','','|组别|起始配置|概率控制|LLM 生成＋JEV 优选|次数|','|---|---|---|---|---:|']
 for a in ARMS:
  cid='C0' if a=='without-offline' else sel['choice'];c=cal['candidates'][cid]['config'];md.append(f"|{ARMS[a]}|{cid}：N={c['populationSize']}，G={c['generations']}，p_var={c['crossoverProbability']}，crossP={c['crossP']}|{'关闭，概率固定' if a=='without-probability' else '开启'}|{'关闭' if a=='without-guidance' else '开启'}|10|")
 md+=['','### 五指标对比（十次均值，含 ED）','','五指标与 MS_Num 来自每次按原规则选定的代表方案；HV 来自最终完整前沿。表内为十次均值，标准差另表列出。','','|方法|MS_Num|IFN ↓|CHD ↑|Instability ↑|UCM ↑|CMQ ↑|ED ↓|','|---|---:|---:|---:|---:|---:|---:|---:|']
 for a in ARMS:md.append('|'+ARMS[a]+'|'+'|'.join(f"{aggregates[a][k]['mean']:.6f}" for k in KEYS if k!='HV')+'|')
 md+=['','### 五指标排序（含 ED）','','|指标|排序（同名次并列）|','|---|---|']
 for k in EDKEYS+['ED']:md.append('|'+k+(' ↓' if k in ['IFN','ED'] else ' ↑')+'|'+'；'.join(str(x['rank'])+'. '+ARMS[x['arm']] for x in ranks[k])+'|')
 md+=['','### 均值与样本标准差','','|组别|'+'|'.join(KEYS)+'|','|---|'+'---:|'*len(KEYS)]
 for a in ARMS:md.append('|'+ARMS[a]+'|'+'|'.join(f"{aggregates[a][k]['mean']:.6f} ± {aggregates[a][k]['sampleStd']:.6f}" for k in KEYS)+'|')
 md+=['','指标版本 `'+cal['metricVersion']+'`，IFN 最小化，其余四项最大化；无接口服务 Instability=0。ED 按本案例全部 40 次代表方案共同 min/max 归一化，逐次计算后求均值，零跨度距离贡献 0；与冻结校准归一化及 HV 分开。排名依据均值，未作显著性检验。','','### 实际调用与计算量','','|组别|实际评价合计|候选评价|入选 / 留存|进程耗时合计（秒）|','|---|---:|---:|---:|---:|']
 for a in ARMS:
  part=[r for r in rows if r['arm']==a];md.append('|'+ARMS[a]+'|'+str(sum(r['evaluations'] for r in part))+'|'+str(sum(r['candidateEvaluations'] for r in part))+'|'+str(sum(r['selected'] for r in part))+' / '+str(sum(r['retained'] for r in part))+'|'+f"{sum(r['workerSeconds'] for r in part):.3f}"+'|')
 md+=['','|组别|模块|实际请求|接口失败|本地失败|成功 KEEP|已知输入 tokens|usage 未知请求|响应秒|','|---|---|---:|---:|---:|---:|---:|---:|---:|']
 for a in ARMS:
  for module in ['probability-JEV','generation-LLM','candidate-JEV']:
   part=[m for m in modules if m['arm']==a and m['module']==module];total=lambda k:sum(m[k] for m in part);md.append('|'+ARMS[a]+'|'+module+'|'+'|'.join(str(total(k)) for k in ['requests','failures','localFailures','keep','knownInputTokens','unknownUsageCalls'])+'|'+f"{total('responseMillis')/1000:.3f}"+'|')
 md+=['','输入 tokens 仅统计接口已返回 usage 的部分，usage 缺失不计作零。接口失败不等于成功 KEEP；本地请求预算拒绝不计为实际 HTTP 请求。候选未通过门槛、JEV 选择 KEEP 或调用失败时正常搜索继续。进程时间合计不是并行批次墙钟时间。','','### 原始结果与拆分文件','','|组别|种子|实际评价|HV|ED|输出|','|---|---:|---:|---:|---:|---|']
 for r in rows:
  base='../'+str(Path(r['run']).parent);vis=base+'/visualization/'+case;md.append(f"|{ARMS[r['arm']]}|{r['seed']}|{r['evaluations']}|{r['HV']:.6f}|{r['ED']:.6f}|[JSON]({base}/run.json) · [.req]({vis}.req) · [HTML]({vis}-merm.html) · [用例 SVG]({vis}-usecases.svg) · [实体 SVG]({vis}-domain.svg)|")
 md+=['','种子：'+', '.join(map(str,SEEDS))+'。模型：`gpt-4.1-mini-2025-04-14`、`jev-1.14.0`；候选优选协议 `candidate-consistency-choice-v2-compact`，请求上限 24000 UTF-8 字节。两项一致性依据本次四层模型，跨服务依赖不自动判错，不能据此证明需求行为等价。','','[逐次指标](runs.csv) · [完整数据与文件哈希](results.json) · [ED 计算](ed-calculation.json) · [失败分类](call-failures.json) · [校准](../experiment/Trainticket/calibration.json) · [真实选参](../experiment/Trainticket/selection-jev.json) · [状态和阶段耗时](../study-status.json)','','输入 SHA256：`'+cal['inputHash']+'`。']
 snap=read(root/'shared/model-snapshot.json');empty=sum(not v for v in snap['useCaseOperations'].values());zero=sum(not any(v) for v in snap['useCaseEntityMatrix'])
 md+=['','### 短板识别与窗口结果','','|组别|识别指标|窗口数|','|---|---|---:|']
 for (a,k),n in sorted(shortfalls.items()):md.append('|'+ARMS[a]+'|'+str(k)+'|'+str(n)+'|')
 md+=['','窗口跳过原因（未跳过记为 None）：`'+json.dumps({a:{str(k):n for (arm,k),n in skipreasons.items() if arm==a} for a in ARMS},ensure_ascii=False)+'`。']
 md+=['','候选拒绝原因见 [分类统计](candidate-rejections.json)。逐次数据同时记录生成候选数、通过门槛数、JEV 入选数与环境选择留存数。']
 md+=['','### 保存结果差异检查','','|组别|不同代表染色体数|不同最终前沿数|','|---|---:|---:|']
 for a in ARMS:
  part=[r for r in rows if r['arm']==a];md.append('|'+ARMS[a]+'|'+str(len({r['representativeChromosomeHash'] for r in part}))+'|'+str(len({r['frontSolutionsHash'] for r in part}))+'|')
 md+=['','逐次染色体与前沿哈希保存在 runs.csv。指标相同不自动代表未运行，需同时核对运行配置、模块审计、染色体和最终前沿。']
 elapsed=(datetime.datetime.fromisoformat(status['finished'])-datetime.datetime.fromisoformat(status['started'])).total_seconds()
 calibrationSeconds=sum(read(f).get('endToEndMillis',0)/1000 for f in (root/'experiment/executions').glob('*.json') if read(f).get('command')=='calibrate')
 md+=['','### 批次耗时','','六组离线校准墙钟时间：'+f'{calibrationSeconds:.3f}'+' 秒。正式实验调度墙钟时间（含一次真实选参、调度校验与并发搜索）：'+f'{elapsed:.3f}'+' 秒；包含调度切换等待，不含后续导出和复制。进程时间合计按组另列，不能与墙钟时间混同。']
 md+=['','### 输入证据覆盖范围','','本次中间模型中，'+str(empty)+' / '+str(snap['structure']['useCases'])+' 个用例没有关联操作，'+str(zero)+' 个用例没有实体访问边。按原输入及既有解析规则计算，不补造缺失关系；此范围限制会影响指标诊断与一致性判断，未发现冲突不等于证明行为保持。','','离线选参仅执行一次，共享成本未重复分摊到四组：响应耗时 '+str(sel.get('totalResponseMillis'))+' ms，总 tokens '+str(sel.get('totalTokens'))+'（接口未返回时为未知）。']
 (out/'ablation-analysis.md').write_text('\n'.join(md)+'\n');print('REPORT',out/'ablation-analysis.md')
if __name__=='__main__':main()
