
import sys,json,hashlib,os,inspect,unittest
sys.path.insert(0,os.getcwd())
import binding_rules as b,profile_rules as p,change_rules as c,handoff_rules as h
from copy import deepcopy as cp
def probe(n,fn,x,expected):
 try:v=fn();actual='ALLOW';msg=''
 except ValueError as e:actual='BLOCK';msg=str(e);v=None
 print(json.dumps(dict(scope='SYNTHETIC_ONLY',test_id=n,inputs=x,expected=expected,actual=actual,reason=msg,result=v,status='PASS' if expected==actual else 'FAIL'),ensure_ascii=False))
S,P=b.OCC
for stage in ['PRECHECK','EXPANDED','CHANGE']:
 for reverse in [False,True]:
  rows=[h.item(k,'PRODUCT',v,'%','fixed' if v==85 else 'variable','VARIABLE','DECLARED','SIM-'+str(v)) if stage!='CHANGE' else dict(path=k,target='PRODUCT',value=v,unit='%',level='VARIABLE') for k,v in [(P,35),(S,85)]]
  if reverse:rows.reverse()
  probe('legacy/'+stage+str(reverse),lambda:c.conflict_check(rows) if stage=='CHANGE' else h.check_claims(rows,stage),rows,'BLOCK')
  if stage=='PRECHECK':
   f=h.envelope('SKU');f['values']+=rows
   probe('receipt/'+str(reverse),lambda:h.accept('SKU',f,h.proof('SKU')),f,'BLOCK')
  if stage=='EXPANDED':
   rs=h.expansion_fixture('SKU')+rows
   probe('render/'+str(reverse),lambda:h.compare_expanded('SKU',h.envelope('SKU'),h.proof('SKU'),rs,h.PAIR),rs,'BLOCK')
f=p.line_case('SKU');f['parameters'][P]=[35,'%']
a=b.Ledger(f['scope'],f['parameters'],facts=f['facts'])
f['parameters'][P]=[85,'%'];d=b.Ledger(f['scope'],f['parameters'],facts=f['facts'])
for name,rows in [('both',[a.read(),d.read()]),('onlyA',[a.read()]),('onlyB',[d.read()])]:
 probe('two-heads/'+name,lambda:b.select_current(rows),rows,'BLOCK')
for name,g in [('A',a),('B',d)]:
 probe('two-effective/'+name,g.effective,g.read(),'BLOCK')
f['scope']['task_id']='SECOND';f['facts']['scope']=f['scope']
q=b.Ledger(f['scope'],f['parameters'],facts=f['facts'])
req=q.review({P:[45,'%']},reason='SYNTHETIC_ONLY Window',start=1,end=3)
v=q.commit(req,tick=2)
probe('expiry/control',lambda:q.commit(q.review({'camera.iso':[200,None]},reason='SYNTHETIC_ONLY',start=1,end=3),tick=4),dict(tick=4),'BLOCK')
probe('expiry/select-after-tick4',lambda:b.select_current([v]),v,'BLOCK')
probe('expiry/measurement',lambda:q.measurement_ref(P),v,'BLOCK')
q.revoked.add(req['authorization_ref'])
probe('revoke/current-event',lambda:b.select_current([v]),v,'BLOCK')
def flatten(u):
 if isinstance(u,unittest.TestSuite):
  for r in u:yield from flatten(r)
 else:yield u
for case in flatten(unittest.defaultTestLoader.discover(os.getcwd(),pattern='test_*.py')):
 func=getattr(case,case._testMethodName)
 print(json.dumps(dict(scope='SYNTHETIC_ONLY',test_id=case._testMethodName,module=case.__class__.__module__,line=inspect.getsourcelines(func)[1],body=inspect.getsource(func),args=repr(getattr(func,'__defaults__',None)),closure=[repr(i.cell_contents)[:500] for i in (getattr(func,'__closure__',None) or [])]),ensure_ascii=False))
