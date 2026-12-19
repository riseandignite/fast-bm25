"""Small independent count and consistency checks on the *exported* packet, no timing."""
from pathlib import Path
import csv,sys,hashlib,json,gzip,math,struct
E=Path(__file__).resolve().parents[1]
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def obj(path):return json.loads(path.read_text())
def rows(path):
    with path.open() as f:return list(csv.DictReader(f))
def checkfiles(root,name):
    count=0
    for line in (root/name).read_text().splitlines():
        h,key=line.split(maxsplit=1)
        assert sha(root/key)==h,key
        count+=1
    print(name,count,'files verified')
def phase1():
    checkfiles(E,'phase1.sha256')
    checkfiles(E,'phase2/build/driver.sha256')
    p=E/'phase1';lk=obj(p/'lock.json')
    assert lk['orders']['B']==lk['orders']['A'][::-1] and len(lk['orders']['A'])==5
    counted=exact=0
    for corpus in ['wiki','scidocs']:
        d=p/corpus; meta=obj(d/'metadata.json')
        assert sha(d/'metadata.json')==lk['inputs'][corpus]
        truth=gzip.decompress((d/'truth.gz').read_bytes())
        assert len(truth)==124*meta['questions']
        for order,engines in lk['orders'].items():
            for eng in engines:
                t=order+'-'+eng
                info=obj(d/(t+'.json'))
                assert info['binaries']==lk['binaries'][corpus][eng]
                clock=gzip.decompress((d/(t+'.ns.gz')).read_bytes())
                n=len(clock)//8
                assert n==meta['questions']*4 and info['clock_sha256']==hashlib.sha256(clock).hexdigest()
                counted+=n
                if eng=='relative':
                    assert info['response_sha256']==hashlib.sha256(truth).hexdigest()
                    exact+=n
    assert counted==366720 and exact==73344
    tab=p/'tables'
    a=rows(tab/'comparisons.csv');b=rows(tab/'pooled.csv')
    assert len(a)==12
    for r in a:
        opts=[z for z in b if z['panel']==r['panel'] and z['system']==r['system']]
        assert len(opts)==2
        assert min(opts,key=lambda z:float(z['mean_us']))['engine']==r['selected']
        assert abs(float(r['rival_us'])/float(r['candidate_us'])-float(r['ratio']))<1e-7
    print('Phase 1 OK',counted,'calls,',exact,'exact. Both orders, 6 panels, both layouts per rival.')
def phase2():
    checkfiles(E,'phase2.sha256')
    p=E/'phase2';lk=obj(p/'lock.json')
    assert lk['phase1_layout_lock']==sha(E/'phase1/tables/comparisons.csv')
    summary=rows(p/'summary.csv')
    assert len(summary)==18 and len(lk['jobs'])==6
    count=0
    for j in lk['jobs']:
        z=p/j['tag']; h=obj(z/'checked.json'); assert h['rc']==0 and len(h['windows'])==12
        ev=[json.loads(x) for x in (z/'events.jsonl').read_text().splitlines()]
        assert len(ev)==24
        ans=rows(p/'windows.csv')
        for c in [1,2,4]:
            a=[r for r in ans if int(r['callers'])==c and r['engine']==j['engine'] and r['panel']==j['panel'] and int(r['round'])]
            assert len(a)==3
            i=next(r for r in summary if r['panel']==j['panel'] and r['engine']==j['engine'] and int(r['callers'])==c)
            n=sum(int(r['calls']) for r in a)
            qps=n/sum(float(r['wall_s']) for r in a)
            cpu=sum(float(r['process_cpu_seconds']) for r in a)*1e6/n
            assert math.isclose(qps,float(i['qps']),rel_tol=1e-6)
            assert math.isclose(cpu,float(i['cpu_s_per_million']),rel_tol=1e-6)
            assert math.isclose(1e6*.1796/(3600*qps),float(i['usd_per_million']),rel_tol=1e-5,abs_tol=6e-9)
            count+=n
        for index,window in enumerate(lk['windows'][j['panel']]):
            raw=gzip.decompress((z/('w%d.bin.gz'%index)).read_bytes())
            assert len(raw)==8*(1+window['count']) and hashlib.sha256(raw).hexdigest()==h['windows'][index]
    assert count==3*9*(2000*16+302*400)
    print('Phase 2 OK',count,'calls in 54 measured windows and 18 separate controls. QPS, CPU, USD verified.')
if __name__=='__main__':
    assert __debug__
    phase1()
    if '--both' in sys.argv:phase2()
