"""Serial controller for three in-process, shared-index adapters. No calls originate in Python."""
from pathlib import Path
import subprocess,os,time,json,sys,hashlib,struct,gzip,re
from common import DATA,digest
from linux_sample import sample
import measure
base=Path(os.environ['BASE'])
out=base/'phase2'
lk=json.loads((out/'lock.json').read_text())
env=dict(os.environ,TENTH_DRIVER='1')
for k in ('JAVA_TOOL_OPTIONS','JDK_JAVA_OPTIONS','_JAVA_OPTIONS','TENTH_INDEX_ONLY'):
    env.pop(k,None)
assert int((base/'logs/secure1.status').read_text())==0
def run(j):
    tag=j['tag']; e=j['engine']; paths=base/'plans'/j['panel']
    folder=out/tag
    assert not (folder/'stderr.txt').exists(), 'refuse repeat'
    assert measure.signatures('wiki',e)==lk['binaries'][e]
    plan=lk['plans'][tag]
    assert digest(folder/'plan.bin')==plan['plan']
    assert digest(paths/'queries.bin')==plan['query'] and digest(paths/'A.bin')==plan['warm']
    assert digest(base/'repo/work/phase1/evidence/tables/comparisons.csv')==lk['phase1_layout_lock']
    print(time.strftime('%F %T'),tag,'begin',flush=True)
    events=[]; text=[]; wlist=lk['windows'][j['panel']]
    with (folder/'stderr.txt').open('x') as err,(folder/'events.jsonl').open('x') as log:
        with subprocess.Popen(j['cmd'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=err,cwd=folder,env=env,text=True) as p:
            for line in p.stdout:
                if line.startswith('SAMPLE '):
                    label=line.split()[1];i=len(events)
                    assert i<24 and label==('start','end')[i%2]
                    data=sample(p.pid,label)
                    p.stdin.write('go\n');p.stdin.flush()
                    events.append(data)
                    log.write(json.dumps(data,sort_keys=True)+'\n');log.flush()
                    if label=='end':print(time.strftime('%F %T'),tag,'window',i//2,'complete',flush=True)
                else:text.append(line)
            rc=p.wait()
    (folder/'stdout.txt').write_text(''.join(text))
    assert rc==0 and len(events)==24,(rc,tag,len(events))
    if e in ('lucene','bp'):
        assert 'Java vector incubator API enabled' in (folder/'stderr.txt').read_text()
        assert 'df_checked=10155' in ''.join(text)
    if e in ('infino-lto','compact-lto'):assert 'df_checked=10155' in ''.join(text)
    if e=='relative':
        import json as js
        assert 'sha256='+js.loads((base/'repo/work/phase1/evidence/wiki/A-relative.json').read_text())['stdout']['sha256'] in ''.join(text)
    hashes=[]
    for i,w in enumerate(wlist):
        file=folder/f'w{i}.bin';raw=file.read_bytes()
        assert len(raw)==8*(w['count']+1)
        hashes.append(digest(file))
        file.with_suffix('.bin.gz').write_bytes(gzip.compress(raw,compresslevel=3,mtime=0))
    (folder/'checked.json').write_text(json.dumps(dict(windows=hashes,completed=sum(v['count'] for v in wlist if v['round']),rc=rc),indent=2)+'\n')
    if (folder/'vm.log').exists():
        (folder/'vm.log.gz').write_bytes(gzip.compress((folder/'vm.log').read_bytes(),mtime=0))
    print(time.strftime('%F %T'),tag,'checked',flush=True)
if __name__=='__main__':
    for job in lk['jobs']:
        if (out/job['tag']/'checked.json').exists():
            print('Existing checked job',job['tag']);continue
        run(job)
