"""Paper equations on a source-qualified expansion of the existing UnifyMS graph.
Legacy same-name UCs retain their extracted operation/entity sets at each source
occurrence. This is an audited smoke adapter, not corrected Java call analysis.
"""
import json, itertools, hashlib
from pathlib import Path
HERE=Path(__file__).resolve().parent

def jaccard(a,b):
    return len(a&b)/len(a|b) if a|b else 0.0

def metrics(model,assignment,isolated=0):
    services=sorted(set(assignment.values()));required={s:set() for s in services};provided={s:set() for s in services}
    es=model['entities'];ops=model['operations'];owner={e:assignment[row['class']] for e,row in es.items()}
    def interface(caller,entity):
        provider=owner[entity]
        if caller!=provider:required[caller].add(entity);provided[provider].add(entity)
    for op,row in ops.items():
        for e in row['entities']:interface(assignment[row['class']],e)
    for a,b in model['entityRelations']:interface(owner[a],b)
    chd=[];details={}
    for s in services:
        local=[set(row['entities']) for row in ops.values() if assignment[row['class']]==s];n=len(local)
        cohesion=sum(2*jaccard(a,b) for a,b in itertools.combinations(local,2))/(n*n) if n else 0
        p=len(provided[s]);r=len(required[s]);inst=p/(p+r) if p+r else isolated
        chd.append(cohesion);details[s]=dict(operations=n,required=sorted(required[s]),provided=sorted(provided[s]),CHD=cohesion,Instability=inst)
    inside=[];outside=[]
    for a,b in itertools.combinations(sorted(es),2):
        value=jaccard(set(es[a]['attributes']),set(es[b]['attributes']))
        (inside if owner[a]==owner[b] else outside).append(value)
    mean=lambda a:sum(a)/len(a) if a else 0
    return dict(IFN=sum(len(required[s])+len(provided[s]) for s in services)/len(services),CHD=mean(chd),CMQ=mean(inside)-mean(outside),Instability=mean([d['Instability'] for d in details.values()]),services=len(services),IntraE=mean(inside),InterE=mean(outside),details=details)

def common_model(snapshot,classes):
    es={name:dict(**{'class':schema['qualifiedName']},attributes=snapshot['metricMetadata']['entityAttributeNames'][name]) for name,schema in snapshot['entitySchemas'].items()}
    ops={};occurrences=[]
    for controller in snapshot['sourceAudit']['controllers']:
        cls=controller['class']
        if cls not in classes:raise ValueError('Controller missing from partition: '+cls)
        # Same operation token in two UCs of one controller remains one occurrence.
        for uc in controller['legacyNames']:
            for op in snapshot['useCaseOperations'].get(uc,[]):
                key=cls+'::'+op
                ops[key]={'class':cls,'legacyOperation':op,'entities':snapshot['operationEntities'].get(op,[])}
            occurrences.append({'class':cls,'legacyUseCase':uc})
    for name,row in es.items():
        if row['class'] not in classes:raise ValueError('Entity missing from partition: '+name)
    en=snapshot['entityNames'];relations=[]
    for i,row in enumerate(snapshot['entityRelationMatrix']):
        for j,value in enumerate(row):
            if value==1 and i!=j:relations.append([en[str(i)],en[str(j)]])
    return dict(entities=es,operations=ops,entityRelations=relations,useCaseOccurrences=occurrences,semantics='source-qualified controller expansion of legacy UnifyMS extraction; ambiguous same-name UCs inherit the shared legacy operation set; no claim of resolved Java calls')

def main():
    snap=json.loads((HERE/'unifyms-model.json').read_text());partition=json.loads((HERE/'partition.json').read_text());info=json.loads((HERE/'class-info.json').read_text())
    assignment={c:s for s,cs in partition.items() for c in cs}
    if len(assignment)!=sum(map(len,partition.values())) or set(assignment)!=set(info):raise ValueError('Incomplete or duplicate class assignment')
    model=common_model(snap,set(info));(HERE/'common-model.json').write_text(json.dumps(model,ensure_ascii=False,indent=2))
    baseline={c:Path(row['filePath']).parts[0] for c,row in info.items()}
    results={name:{'unifyms_code_isolated_zero':metrics(model,a,0),'pdf_isolated_one':metrics(model,a,1)} for name,a in [('MicroWeaver-smoke',assignment),('original-modules',baseline)]}
    report={'status':'smoke-success','metric_graph':'source-qualified expansion, not original collapsed graph','inputHash':snap['inputHash'],'counts':{'classes':len(info),'selected_entities':len(model['entities']),'expanded_operations':len(model['operations']),'legacy_operations':len(snap['operationEntities'])},'sameNameCollisions':snap['sourceAudit']['methodNameCollisions'],'results':results}
    (HERE/'metrics.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps({k:{p:{n:v for n,v in row.items() if n!='details'} for p,row in value.items()} for k,value in results.items()},ensure_ascii=False,indent=2))
if __name__=='__main__':main()
