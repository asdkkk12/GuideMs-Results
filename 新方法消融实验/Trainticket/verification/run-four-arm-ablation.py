#!/usr/bin/env python3
"""Fresh calibration/selection plus forty searches. Credentials only in process environment."""
import argparse,concurrent.futures,datetime,getpass,hashlib,json,os,subprocess,sys,threading,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SEEDS=[101,103,107,109,113,127,131,137,139,149]
ARMS=['full','without-offline','without-probability','without-guidance']
def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def source_hash():
 h=hashlib.sha256();base=ROOT/'src/main/java'
 for p in sorted(base.rglob('*.java'),key=lambda p:str(p.relative_to(base))):h.update(str(p.relative_to(base)).encode()+b'\0'+p.read_bytes()+b'\0')
 return h.hexdigest()
def validate_saved(directory,arm,seed,out):
 r=read(directory/'run.json');m=read(directory/'manifest.json');cal=out/'experiment/Trainticket/calibration.json';sel=out/'experiment/Trainticket/selection-jev.json'
 assert r['arm']==arm and r['run']['status']=='success' and r['run']['config']['seed']==seed
 assert m['implementationHash']==source_hash() and m['configSha256']==sha(out/'run-config.json') and m['calibrationSha256']==sha(cal) and m['selectionSha256']==sha(sel)
 assert r['run']['inputHash']==read(cal)['inputHash'] and r['run']['metricVersion']==read(cal)['metricVersion']
 assert r['run']['completedGenerations']==r['run']['config']['generations']
 for key,indexname in [('onlineControl','audit-files.json'),('guidance','guidance-files.json')]:
  summary=r['run'].get(key)
  if summary is None:assert key=='guidance' and arm=='without-guidance';continue
  root=Path(summary['auditDirectory']).resolve();index=root/indexname
  assert root.is_relative_to(directory.resolve()) and sha(index)==summary['auditIndexSha256']
  for name,digest in read(index).items():
   f=(root/name).resolve();assert f.is_relative_to(root) and sha(f)==digest
 return r
def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('output',type=Path);parser.add_argument('--workers',type=int,default=4);parser.add_argument('--resume',action='store_true');args=parser.parse_args();assert 1<=args.workers<=8
 out=args.output.resolve();cfg=out/'run-config.json';exp=out/'experiment/Trainticket'
 cp=str(ROOT/'target/classes')+':'+(ROOT/'target/tuning-classpath.txt').read_text().strip();java=['java','-Xmx1536m','-cp',cp]
 logs=out/'logs';logs.mkdir(exist_ok=True);env=os.environ.copy()
 for name in ['CHATFIRE_API_KEY','TYPESAFE_API_KEY']:
  if not env.get(name):env[name]=getpass.getpass(name+' (hidden, runtime only): ')
  assert env[name].strip()
 previous=out/'study-status.json'
 if previous.exists():
  assert args.resume,'Existing study; use --resume after all previous workers have finished'
  status=read(previous);status['status']='running';status.setdefault('resumptions',[]).append(dict(time=datetime.datetime.now().astimezone().isoformat(),workers=args.workers))
 else:status=dict(status='running',started=datetime.datetime.now().astimezone().isoformat(),arms=ARMS,seeds=SEEDS,runs=[],stages=[])
 lock=threading.Lock()
 def publish():
  with lock:
   p=out/'study-status.json';tmp=p.with_suffix('.partial');tmp.write_text(json.dumps(status,indent=2)+'\n');tmp.replace(p)
 def command(name,args):
  print('START',name,flush=True);start=time.monotonic()
  with (logs/(name+'.log')).open('a') as log:r=subprocess.run(java+args,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
  row=dict(name=name,seconds=time.monotonic()-start,status='success' if r.returncode==0 else 'failed');status['stages'].append(row);publish()
  if r.returncode:raise RuntimeError('Failed '+name+'; see '+str(logs/(name+'.log')))
  print('DONE',name,flush=True)
 publish()
 # Calibration must have completed offline before any request.
 assert read(exp/'calibration.json')['inputHash']==read(out/'shared/model-snapshot.json')['inputHash']
 command('offline-selection',['tuning.TuningCli','select',str(cfg)])
 selected=read(exp/'selection-jev.json');assert selected['status']=='success' and not selected.get('mock',False)
 status['selectedConfig']=selected['choice'];publish();print('SELECTED',selected['choice'],flush=True)
 done={(r['arm'],r['seed']) for r in status['runs']}
 for arm in ARMS:
  for seed in SEEDS:
   directory=out/'arms'/arm/('seed-'+str(seed))
   if directory.exists():
    r=validate_saved(directory,arm,seed,out)
    if (arm,seed) not in done:
     status['runs'].append(dict(arm=arm,seed=seed,status='success',hv=r['hv'],file=str(directory/'run.json'),recoveredAfterSchedulerPause=True));done.add((arm,seed))
     status['stages'].append(dict(name=arm+'-'+str(seed),seconds=r['run']['workerMillis']/1000,status='success',recoveredAfterSchedulerPause=True,timingSource='RunResult.workerMillis'))
 publish()
 def trial(arm,seed):
  if (arm,seed) in done:return
  command(arm+'-'+str(seed),['tuning.FourArmAblationCli',str(cfg),str(exp/'calibration.json'),str(exp/'selection-jev.json'),arm,str(seed)])
  f=out/'arms'/arm/('seed-'+str(seed))/'run.json';r=read(f)
  assert r['run']['status']=='success';status['runs'].append(dict(arm=arm,seed=seed,status='success',hv=r['hv'],file=str(f)));publish()
 try:
  with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
   jobs=[pool.submit(trial,a,s) for a in ARMS for s in SEEDS]
   for job in concurrent.futures.as_completed(jobs):job.result()
  assert len(status['runs'])==40
  status['status']='search-complete';status['finished']=datetime.datetime.now().astimezone().isoformat();publish()
 except BaseException as e:
  status['status']='failed';status['error']=str(e);publish();raise
if __name__=='__main__':main()
