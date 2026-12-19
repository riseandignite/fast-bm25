"""Deterministic whole-panel schedules and predeclared layout choice from phase 1."""
import json,gzip,random,struct,os,hashlib,sys
from pathlib import Path
from common import DATA,ROOT,digest
import prepare,measure
from check1 import readcsv,stream,load
base=Path(os.environ['BASE'])
p1=base/'repo/work/phase1/evidence'
out=base/'phase2'
queries=list(prepare.read_queries(DATA/'wiki/queries.bin'))
panels=load(p1/'wiki/features.json')
choices=readcsv(p1/'tables/comparisons.csv')
assert digest(DATA/'wiki/queries.bin')==load(p1/'wiki/metadata.json')['files']['queries.bin']
meta={'phase1_layout_lock':digest(p1/'tables/comparisons.csv'),'jobs':[],'windows':{},'plans':{},'binaries':{}}
def pack(seq):
    return struct.pack(f'<{len(seq)}I',*seq)
def perm(n,seed):
    x=list(range(n));random.Random(seed).shuffle(x);return x
for name,n,seed,reps in [('fresh',2000,61219,16),('game',302,81219,400)]:
    selected={r['system']:r['selected'] for r in choices if r['panel']==name}
    keys=['relative',selected['Infino'],selected['Lucene']]
    if name=='game': keys.reverse()
    ids=[i for i,v in enumerate(panels) if v[0]==name]
    assert len(ids)==n
    path=base/'plans'/name; path.mkdir(parents=True)
    (path/'queries.bin').write_bytes(prepare.encode([queries[i] for i in ids]))
    order=prepare.schedule([(name,n,seed)],'A')
    (path/'A.bin').write_bytes(order)
    windows=[]; block=bytearray()
    for r,counts in enumerate([(1,2,4),(1,2,4),(2,4,1),(4,1,2)]):
        slots=b''.join(pack(perm(n,seed+10000*(r+1)+j)) for j in range(reps))
        for c in counts:
            windows.append(dict(callers=c,round=r,count=n*reps,order_sha256=hashlib.sha256(slots).hexdigest()))
            block.extend(pack([c,int(r!=0),n*reps])+slots)
    meta['windows'][name]=windows
    for e in keys:
        a=stream(p1/'wiki','A-'+e);b=stream(p1/'wiki','B-'+e)
        assert all(a[q*124:q*124+124]==b[q*124:q*124+124] for q in ids), 'phase 1 layout instability'
        tag=name+'-'+e
        folder=out/tag
        folder.mkdir()
        refs=b''.join(a[q*124:q*124+124] for q in ids)
        plan=folder/'plan.bin'
        plan.write_bytes(pack([n])+refs+order[12:12+n*3*4]+block)
        args=[str(t) for t in measure.arguments('wiki',e,'A')]
        for i,arg in enumerate(args):
            if arg.endswith('/wiki/A.bin') or arg.endswith('/wiki/queries.bin'):
                args[i]=str(path/Path(arg).name)
        meta['jobs'].append(dict(panel=name,engine=e,cmd=args,tag=tag))
        meta['plans'][tag]=dict(plan=digest(plan),query=digest(path/'queries.bin'),warm=digest(path/'A.bin'),ref=hashlib.sha256(refs).hexdigest())
        meta['binaries'][e]=measure.signatures('wiki',e)
(out/'lock.json').write_text(json.dumps(meta,sort_keys=True,indent=2)+'\n')
print('Phase 2 lock',digest(out/'lock.json'))
