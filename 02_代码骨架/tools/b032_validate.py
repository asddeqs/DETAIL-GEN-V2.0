"""Run M02 candidate read-only validation and export a non-authorizing audit."""
import argparse,json,sys,hashlib,subprocess,platform
from pathlib import Path
from datetime import datetime,timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from ecommerce_visual.production.detail.m02_real_candidate_r01 import CandidateSession,read

def run(config,powershell,out):
 cfg=read(config);session=CandidateSession(cfg['roots'],powershell=powershell);plan=session.build(cfg['packet']);session.check_fresh(plan);audit=plan.audit();snapshots=[]
 for path,pin in plan.snapshots.items():
  p=Path(path);matches=[(k,Path(root).resolve()) for k,root in cfg['roots'].items() if p.is_relative_to(Path(root).resolve())]
  if matches:
   k,root=max(matches,key=lambda x:len(x[1].parts));label=k+'/'+p.relative_to(root).as_posix()
  elif p==Path(powershell).resolve():label='ENVIRONMENT/pwsh.exe'
  else:label='VALIDATOR_CODE/'+p.name
  snapshots.append(dict(source=label,sha256=pin))
 audit['snapshots']=snapshots;audit['audit_not_execution_permit']=True;audit['timestamp_utc']=datetime.now(timezone.utc).isoformat();audit['packet_sha256']=hashlib.sha256(Path(cfg['packet']).read_bytes()).hexdigest();audit['environment']=dict(python=sys.version,python_executable_sha256=hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest(),platform=platform.platform(),powershell_version=subprocess.check_output([powershell,'-NoProfile','-Command','$PSVersionTable.PSVersion.ToString()'],text=True).strip());audit['live_validity']='Session object only, <=300 seconds, SHA rechecked at use; JSON audit cannot be imported';audit['local_config_sha256']=hashlib.sha256(Path(config).read_bytes()).hexdigest()
 p=Path(out)
 with p.open('x',encoding='utf8',newline='\n') as f:json.dump(audit,f,ensure_ascii=False,indent=2);f.write('\n')
 print(plan.status)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--config',required=True);p.add_argument('--powershell',required=True);p.add_argument('--out',required=True);a=p.parse_args();run(a.config,a.powershell,a.out)
