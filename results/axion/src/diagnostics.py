"""Describe anomalies from saved traces only. No removal or reranking."""
from pathlib import Path
import csv,gzip,hashlib,json,math,re,struct,sys
from collections import Counter
from statistics import fmean
from prepare import schedule
from records import read_order
from tables import REAL
home=Path(sys.argv[1])
def read(path):return json.loads(path.read_text())
def rows(name):
    with (home/'tables'/name).open() as f:return list(csv.DictReader(f))
apps=[r for r in rows('by-run.csv') if r['panel'] in REAL]
worst=max(apps,key=lambda x:abs(float(x['drift_pct'])))
print('Largest absolute drift among',len(apps),'panel/configuration/order means',worst['panel'],worst['engine'],worst['order'],worst['drift_pct'])
comp=rows('comparisons.csv')
pool=rows('pooled.csv')
for name in REAL:
    rivals=[r['selected'] for r in comp if r['panel']==name]
    head=[next(t for t in pool if t['panel']==name and t['engine']==key) for key in ['relative']+rivals]
    vals=[float(head[0]['p99_us'])]+[float(t['median_us']) for t in head[1:]]
    print(name,'candidate p99 vs selected medians',*vals,vals[0]<min(vals[1:]))
for k in ('wiki','scidocs'):
    for engine in ('relative','compact-lto','bp'):
        entries=[e for e in rows('linux-resources.csv') if e['collection']==k and e['engine']==engine]
        print(k,engine,'CPU us/request incl. probes',fmean(float(r['cpu_us_per_query']) for r in entries))
        for r in entries:
            p=home/k/(r['order']+'-'+engine+'.json')
            a,b=[read(p)['samples'][i] for i in ('start','end')]
            for s in (a,b):assert s['smaps_bytes']['Swap']==0
            assert a['pageins']==b['pageins']
            if (k,engine)==('scidocs','compact-lto'):
                f=home/k
                print(p.stem,'delta byte counts',{key:b['smaps_bytes'][key]-a['smaps_bytes'][key] for key in ('Pss_Anon','Pss_File','Swap')},'memory PSI',a['pressure']['memory']==b['pressure']['memory'])
                data=gzip.decompress(p.with_suffix('.ns.gz').read_bytes())
                t=[i[0] for i in struct.iter_unpack('<Q',data)]
                meta=read(f/'metadata.json')
                q=[qid for seq in read_order(schedule(meta['panels'],r['order']),meta['questions']) for qid in seq]
                incidents=[(j,q[j],v/1000,sum(t[:j])/1e6) for j,v in enumerate(t) if v>=1000000]
                print('calls >=1 ms (index, qid, us, preceding accumulated search ms)',incidents)
print('Phase 1 windows, first and second order')
for r in rows('linux-resources.csv'):
    p=home/r['collection']/(r['order']+'-'+r['engine']+'.json')
    x,y=[read(p)['samples'][k] for k in ('start','end')]
    def pressure(l):
        return int(re.search('total=([0-9]+)',y['pressure'][l])[1])-int(re.search('total=([0-9]+)',x['pressure'][l])[1])
    print(r['collection'],p.stem,'steal, throttle, major faults, swap, PSI cpu/io/memory some us',r['steal_ticks'],r['throttled_us'],r['major_faults'],r['max_swap'],*(pressure(k) for k in ('cpu','io','memory')))
