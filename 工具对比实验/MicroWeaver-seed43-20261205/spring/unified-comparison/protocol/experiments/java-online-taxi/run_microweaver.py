"""Seeded CPU smoke run; original encoder and CP-SAT, no Agent or dynamic traces."""
import os, sys, json, random, argparse
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('--struct-epochs',type=int,default=40);p.add_argument('--fusion-epochs',type=int,default=5);p.add_argument('--reuse-weights',action='store_true');p.add_argument('--output-dir',type=Path,default=HERE);p.add_argument('--checkpoint',type=Path)
p.add_argument('--class-info',type=Path,default=HERE/'class-info.json');p.add_argument('--app-name',default='java-online-taxi');p.add_argument('--services',type=int,default=4);p.add_argument('--min-size',type=int,default=5);p.add_argument('--max-size',type=int,default=50);p.add_argument('--time-limit',type=int,default=180)
p.add_argument('--seed',type=int,default=42);p.add_argument('--solver-seed',type=int,default=0)
args=p.parse_args()
if args.services<1 or args.min_size<1 or args.max_size<args.min_size or args.struct_epochs<1 or args.fusion_epochs<1:raise ValueError('Invalid experiment parameters')
OUT=args.output_dir.resolve();OUT.mkdir(parents=True,exist_ok=True)
os.environ.update(BASE_DIR=str(OUT/'work'),APP_NAME=args.app_name,NUM_CLUSTERS=str(args.services),min_size=str(args.min_size),max_size=str(args.max_size),pair_threshold='0.95',time_limit=str(args.time_limit),num_cpu='4',max_iterations='1',ENABLE_AGENT_OPTIMIZATION='False',HF_HUB_OFFLINE='1',TOKENIZERS_PARALLELISM='false')
sys.path.insert(0,str(ROOT/'src'))
import numpy as np, torch
random.seed(args.seed);np.random.seed(args.seed);torch.manual_seed(args.seed);torch.set_num_threads(4)
# CPU BF16 falls back to slow scalar kernels on this Mac. Keep CPU FP32.
original_autocast=torch.amp.autocast
def cpu_fp32_autocast(*a,**kw):
    if kw.get('device_type',a[0] if a else None)=='cpu':kw['enabled']=False
    return original_autocast(*a,**kw)
torch.amp.autocast=cpu_fp32_autocast
from microweaver.microservice_split.config import MicroWeaverConfig
from microweaver.microservice_split.model import train_structural_encoder as structural, train_full_encoder as full
from microweaver.microservice_split.model.code_graph_encoder import CodeGraphEncoder,CodeGraphDataBuilder
from microweaver.microservice_split.model.code_graph_encoder import CodeClass
from microweaver.microservice_split.config import get_config_by_graph_size
from microweaver.microservice_split.partition.microservice_partition import partition_from_multi_embeddings_iterative
from ortools.sat.python import cp_model
# Experiment-local seed override; retain the original partition objective/constraints.
OriginalCpSolver=cp_model.CpSolver
class SeededCpSolver(OriginalCpSolver):
    def __init__(self,*a,**kw):
        super().__init__(*a,**kw)
        self.parameters.random_seed=args.solver_seed
cp_model.CpSolver=SeededCpSolver
import asyncio

# Preserve qualified names: simple names collide in this multi-module input.
info=json.loads(args.class_info.read_text());names=sorted(info);ids={n:i for i,n in enumerate(names)}
if not args.services*args.min_size<=len(names)<=args.services*args.max_size:raise ValueError('Infeasible class capacity')
nodes=[]
for name in names:
    row=info[name];deps={n:'call' for n in row['dependencies'] if n in ids}
    deps.update({n:'extends' for n in row['extendsAndImplements'] if n in ids})
    targets=sorted(deps)
    nodes.append(dict(id=ids[name],name=name,qualifiedName=name,description=row.get('javaDoc',''),methods=row['methods'],dependencies=[ids[n] for n in targets],edge_types=[deps[n] for n in targets],filePath=row['filePath']))
config=MicroWeaverConfig();Path(config.data_path).parent.mkdir(parents=True,exist_ok=True)
# The repository's numeric env reader returns floats; range() requires int.
config.partition_config.max_iterations=1
Path(config.data_path).write_text(json.dumps(nodes,ensure_ascii=False,indent=2))
manifest=dict(seed=args.seed,service_count=args.services,structural_epochs=args.struct_epochs,fusion_epochs=args.fusion_epochs,agent=False,dynamic=False,device='cpu',precision='FP32',input_classes=len(nodes),description='existing JavaDoc; no LLM-generated descriptions',status='training',qualified_names=True,app=args.app_name,min_size=args.min_size,max_size=args.max_size,time_limit_sec=args.time_limit,class_info=str(args.class_info.resolve()))
checkpoint=args.checkpoint.resolve() if args.checkpoint else Path(config.full_model_path)
if args.checkpoint and not args.reuse_weights:raise ValueError('--checkpoint requires --reuse-weights')
manifest.update(reused_weights=args.reuse_weights,checkpoint=str(checkpoint),solver_random_seed=args.solver_seed,solver_workers=4,solver_deterministic=False,python_hash_seed=os.getenv('PYTHONHASHSEED'))
if args.reuse_weights:
    import hashlib
    manifest['checkpoint_sha256']=hashlib.file_digest(checkpoint.open('rb'),'sha256').hexdigest()
(OUT/'run-manifest.json').write_text(json.dumps(manifest,indent=2))
for trainer,epochs in [(structural.StructuralTrainer,args.struct_epochs),(full.FullEncoderTrainer,args.fusion_epochs)]:
    original=trainer.train
    def shortened(self,*a,_original=original,_epochs=epochs,**kw):
        kw['epochs']=_epochs
        count=[0]
        def progress(*unused):
            count[0]+=1
            if _epochs<=5 or count[0]%20==0:print(f'training forward {count[0]}/{_epochs}',flush=True)
        hook=self.model.register_forward_hook(progress)
        try:return _original(self,*a,**kw)
        finally:hook.remove()
    trainer.train=shortened
if not args.reuse_weights:
    structural.main(config)
    full.main(config)
elif not checkpoint.is_file():
    raise RuntimeError('Cannot reuse missing full encoder checkpoint')
classes=[CodeClass(**{k:n[k] for k in ['id','name','description','methods','dependencies','edge_types']}) for n in nodes]
builder=CodeGraphDataBuilder(classes)
x,edges,types,pos,texts,weights=builder.build_graph_data(edge_type_weights=config.partition_config.edge_type_weights)
cfg=get_config_by_graph_size(len(nodes))
model=CodeGraphEncoder(structural_hidden_dim=cfg.structural.hidden_dim,structural_output_dim=cfg.structural.output_dim,semantic_output_dim=cfg.semantic.output_dim,final_output_dim=cfg.fusion.output_dim,num_edge_types=len(builder.edge_type_to_idx),num_structural_layers=cfg.structural.num_layers,num_heads=cfg.structural.num_heads,dropout=cfg.structural.dropout,code_encoder_model=cfg.semantic.model_name,freeze_code_encoder=cfg.semantic.freeze_encoder,structural_only=False)
model.load_state_dict(torch.load(checkpoint,map_location='cpu'),strict=True)
model.eval()
with torch.no_grad(): zs,zt,zf=model(x=x,edge_index=edges,edge_types=types,pos_encoding=pos,texts=texts,edge_weights=weights)
res=asyncio.run(partition_from_multi_embeddings_iterative(emb_struct=zs,emb_sem=zt,emb_fused=zf,edge_index=edges,edge_weights=weights,config=config.partition_config,agent_optimize_fn=None,agent_analyze_fn=None,node_names=names))
if len(res.assignments)!=len(nodes) or any(int(s)<0 for s in res.assignments):raise RuntimeError('Invalid or incomplete solver assignment')
groups={str(s):[n for n,k in zip(names,res.assignments) if int(k)==s] for s in range(args.services)}
if not all(args.min_size<=len(v)<=args.max_size for v in groups.values()):raise RuntimeError('Invalid service sizes')
(OUT/'partition.json').write_text(json.dumps(groups,indent=2))
manifest.update(status='success',solver_status=str(res.solver_status),objective=float(res.objective_value),service_sizes={k:len(v) for k,v in groups.items()})
(OUT/'run-manifest.json').write_text(json.dumps(manifest,indent=2));print(json.dumps(manifest),flush=True)
