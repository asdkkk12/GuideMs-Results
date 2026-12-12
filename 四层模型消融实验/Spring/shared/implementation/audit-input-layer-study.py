from pathlib import Path
import sys,json,subprocess,math,statistics,hashlib,shutil
root=Path.cwd();base=Path(sys.argv[1]);name=sys.argv[2];title=sys.argv[3];case=base/name
read=lambda p:json.loads(p.read_text())
manifest=read(base/'manifest.json');report=read(case/'report/results.json');runs=[read(base/row['run']) for row in report['rows']]
assert len(runs)==50 and read(base/'status.json')['status']=='complete'
assert len(read(base/'status.json')['completed'])==55
n=manifest['populationSize'];g=manifest['generations'];full_model=read(case/'full/calibration/search-model.json')
u=full_model['decisionUseCaseSlots'];e=full_model['decisionEntitySlots']
input_name=manifest['inputName'];request=case/'report/independent-evaluation-request.json'
request.write_text(json.dumps(dict(input=str(base/'shared'/input_name),inputHash=manifest['inputSha256'],taskKey=name+'-independent-full-model-audit',chromosomes=[r['representative']['chromosome'] for r in runs],config=dict(id='audit',populationSize=n,generations=g,crossoverProbability=.7,crossP=.5,populationSizing='legacy-fixed'))))
cp=str(root/'target/classes')+':'+(root/'target/tuning-classpath.txt').read_text().strip()
with (case/'report/independent-evaluation.log').open('w') as log:
 subprocess.run(['java','-Xmx512m','-cp',cp,'tuning.Worker',str(request),str(case/'report/independent-evaluation.json')],check=True,stdout=log,stderr=subprocess.STDOUT)
audit=read(case/'report/independent-evaluation.json');assert len(audit['population'])==50
for run,reevaluated in zip(runs,audit['population']):
 assert run['representative']['metrics']==reevaluated['metrics'] and run['representative']['chromosome']==reevaluated['chromosome']
 assert run['selectionCompletedBeforeFullEvaluation'] and run['config']['populationSize']==n
 assert run['search']['completedGenerations']==g and run['search']['evaluations']==(3*g+1)*n
keys=['IFN','CHD','Instability','UCM','CMQ'];order=['IFN','CHD','CMQ','Instability','UCM']
vectors=[dict(zip(order,r['representative']['metrics'])) for r in runs]
limits={k:(min(v[k] for v in vectors),max(v[k] for v in vectors)) for k in keys}
models={};zero=lambda rows:all(v==0 for row in rows for v in row)
for row,values in zip(report['rows'],vectors):
 terms=[]
 for k in keys:
  lo,hi=limits[k];terms.append(0 if hi==lo else ((values[k]-lo)/(hi-lo) if k=='IFN' else (hi-values[k])/(hi-lo))**2)
 assert abs(math.sqrt(sum(terms))-row['ED'])<1e-12
 model=read((base/row['run']).parent/'search-model.json');arm=row['arm']
 assert model['decisionUseCaseSlots']==u and model['decisionEntitySlots']==e
 if arm in models:assert models[arm]==model
 else:models[arm]=model
 if arm=='without-usecases':
  assert all(v.startswith('anonymous_uc_') for v in model['useCases'].values()) and not model['actorUseCases'] and not model['scenarioPairs']
  assert all(not v for v in model['useCaseOperations'].values()) and zero(model['useCaseEntityMatrix']) and zero(model['derivedUseCaseSimilarity'])
 if arm=='without-entities':
  assert all(v.startswith('anonymous_entity_') for v in model['entities'].values()) and not model['forcedEntityGroups']
  assert all(not v for v in model['entityAttributes'].values()) and all(not v for v in model['operationEntities'].values())
  assert zero(model['useCaseEntityMatrix']) and zero(model['entityEntityMatrix'])
 if arm=='without-operations':assert not model['operationEntities'] and all(not v for v in model['useCaseOperations'].values()) and zero(model['useCaseEntityMatrix'])
 if arm=='without-actors':assert not model['actorUseCases']
for arm in report['statistics']:
 part=[r for r in report['rows'] if r['arm']==arm]
 assert {r['seed'] for r in part}==set(manifest['formalSeeds'])
 for k in keys+['MS_Num','ED']:
  assert abs(statistics.mean(r[k] for r in part)-report['statistics'][arm][k]['mean'])<1e-12
  assert abs(statistics.stdev(r[k] for r in part)-report['statistics'][arm][k]['sampleStd'])<1e-12
for k,ranking in report['rankings'].items():
 assert [r['arm'] for r in ranking]==sorted(report['statistics'],key=lambda a:report['statistics'][a][k]['mean'],reverse=k not in ['ED','IFN'])
assert hashlib.sha256(Path(manifest['inputSource']).read_bytes()).hexdigest()==manifest['inputSha256']
verification=dict(status='passed',case=name,formalRuns=50,calibrationRuns=5,independentlyReevaluated=50,EDRecomputed=50,maskSnapshotsChecked=50,meanAndStdChecks=35,rankingChecks=6,pairedSeedsChecked=True,inputUnchanged=True,resultDependentRetries=False)
(case/'report/verification.json').write_text(json.dumps(verification,ensure_ascii=False,indent=2)+'\n')
section=(base/'汇总Case.md').read_text().split('\n',1)[1].lstrip()
section=section.replace('## '+name+'\n','## '+title+'\n',1).replace('(shared/','('+name+'/shared/').replace('(manifest.json)','('+name+'/manifest.json)').replace('(status.json)','('+name+'/status.json)')
section=section.replace('### ED 计算口径\n\n','### ED 计算口径\n\n本 Case 独立采用 '+title+' 五组 50 次结果的共同边界，不与其他 Case 合并归一化；ED 不用于跨 Case 比较。\n\n')
ranking=' < '.join(f"{manifest['arms'][r['arm']]}（{r['mean']:.6f}）" for r in report['rankings']['ED'])
section+='\n### '+title+' 核验与结论\n\nED 均值由小到大：**'+ranking+'**。这是预设种子下的描述性排序，不代表统计显著性。\n\n50 次代表方案已在独立进程中恢复完整原始模型复算，染色体与五指标精确一致；50 份屏蔽输入、ED、均值、样本标准差及排序均已独立复核。\n\n[核验记录]('+name+'/report/verification.json) · [独立完整模型评价]('+name+'/report/independent-evaluation.json)。\n'
if not any(len(set(v))>1 for v in models['full']['forcedEntityGroups']):
 section+='\n原始模型没有包含多个不同实体的强制同属组，因此本 Case 的同属约束满足数不代表额外的可行性优势；该项仅表示没有违反已声明的此类约束。\n'
coverage=dict(useCases=u,entities=e,useCasesWithoutOperations=sum(not v for v in full_model['useCaseOperations'].values()),useCasesWithoutEntityAccess=sum(not any(v) for v in full_model['useCaseEntityMatrix']))
(case/'report/input-coverage.json').write_text(json.dumps(coverage,ensure_ascii=False,indent=2)+'\n')
section+='\n### 原始输入提取覆盖\n\n完整输入提取到 '+str(u)+' 个用例、'+str(e)+' 个实体；其中 '+str(coverage['useCasesWithoutOperations'])+' 个用例未提取到操作，'+str(coverage['useCasesWithoutEntityAccess'])+' 个用例未提取到实体访问关系。这些空关系按当前原始输入与提取器的结果保留，未自动补造，解释各层消融效果时需考虑这一覆盖限制。[覆盖统计]('+name+'/report/input-coverage.json)。\n'
(base/(name+'-section.md')).write_text(section)
shutil.copytree(base/'shared',case/'shared')
for filename in ['manifest.json','status.json']:shutil.copy2(base/filename,case/filename)
impl=case/'shared/implementation';impl.mkdir()
for filename in ['src/main/java/tuning/InputLayerMask.java','src/main/java/tuning/InputLayerAblationCli.java','scripts/run-input-layer-ablation.py']:
 dest=impl/filename;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(filename,dest)
shutil.copy2(Path(__file__),impl/'audit-input-layer-study.py')
checksums={str(p.relative_to(case)):hashlib.sha256(p.read_bytes()).hexdigest() for p in case.rglob('*') if p.is_file()}
(case/'artifacts-sha256.json').write_text(json.dumps(checksums,ensure_ascii=False,indent=2)+'\n')
print('Verification:',verification)
print('ED ranking:',ranking)
print('Original constraint valid counts:',{a:s['originalForcedGroupsValidRuns'] for a,s in report['statistics'].items()})
print('Coverage:',coverage)
print('Files:',len(checksums)+1)
