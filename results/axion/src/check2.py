"""Compute window and pooled figures from every completed call. No external libraries."""
from pathlib import Path
from collections import defaultdict
import array,sys,struct,json,hashlib,gzip,math
from statistics import fmean
from tables import save,quantile
from check1 import load,diagnostics
def readwin(folder,i,spec,hashes,events):
    buf=gzip.decompress((folder/f'w{i}.bin.gz').read_bytes())
    assert hashlib.sha256(buf).hexdigest()==hashes[i]
    vals=array.array('Q',buf)
    if sys.byteorder!='little':vals.byteswap()
    duration=vals.pop(0)
    n=spec['count']; c=spec['callers']
    assert len(vals)==n and duration>0 and 0<=min(vals)<=max(vals)<=duration
    t=sorted(vals)
    d=diagnostics({'samples':dict(start=events[2*i],end=events[2*i+1])},n)
    wall=duration/1e9
    return vals,dict(callers=c,round=spec['round'],wall_s=wall,qps=n/wall,
                     mean_us=sum(vals)/n/1e3,p50_us=quantile(t,50)/1e3,p95_us=quantile(t,95)/1e3,
                     p99_us=quantile(t,99)/1e3,max_us=max(t)/1e3,zero_calls=vals.count(0),
                     caller_busy_fraction=sum(vals)/(duration*c),**d)
def main(root):
    lk=load(root/'lock.json')
    win=[];agg=[];screen=[];perround=[]
    for j in lk['jobs']:
        tag=j['tag']; name=j['panel'];e=j['engine'];folder=root/tag
        stream=load(folder/'checked.json')
        hashes=stream['windows']
        events=[json.loads(r) for r in (folder/'events.jsonl').read_text().splitlines()]
        assert len(events)==24 and len(hashes)==12 and stream['rc']==0
        byc=defaultdict(list); times=defaultdict(list); capacity={}
        for i,spec in enumerate(lk['windows'][name]):
            data,row=readwin(folder,i,spec,hashes,events)
            c=spec['callers']
            win.append(dict(panel=name,engine=e,window=i,**row))
            if spec['round']==0:capacity[c]=row['qps']
            else:
                times[c].extend(data)
                byc[c].append(row)
        assert sum(map(len,times.values()))==stream['completed']
        first=None
        for c in [1,2,4]:
            z=byc[c];s=sorted(times[c]);n=len(s)
            assert [r['round'] for r in z]==[1,2,3]
            q=n/sum(r['wall_s'] for r in z)
            if c==1:first=q
            cpu=sum(r['process_cpu_seconds'] for r in z)/n*1e6
            rate=q*3600/0.1796
            agg.append(dict(panel=name,engine=e,callers=c,calls=n,qps=q,low_qps=min(r['qps'] for r in z),
                            high_qps=max(r['qps'] for r in z),mean_us=fmean(s)/1e3,
                            p50_us=quantile(s,50)/1e3,p95_us=quantile(s,95)/1e3,p99_us=quantile(s,99)/1e3,
                            cpu_s_per_million=cpu,queries_per_usd=rate,usd_per_million=1e6/rate,
                            scaling=q/first,efficiency=q/(c*first),load_control_ratio=capacity[c]/q,
                            min_caller_busy_fraction=min(r['caller_busy_fraction'] for r in z),
                            all_p99_le_2ms=all(r['p99_us']<=2000 for r in z),
                            **{k+'_MiB':max(r['start_'+k] for r in z)/2**20 for k in ('resident','pss','private')},
                            end_rss_max_MiB=max(r['end_resident'] for r in z)/2**20,
                            peak_rss_MiB=max(r['end_peak_rss'] for r in z)/2**20))
        ok=[v for v in agg if v['engine']==e and v['panel']==name and v['all_p99_le_2ms']]
        best=max(ok,key=lambda v:v['qps']) if ok else None
        screen.append(dict(panel=name,engine=e,callers=best['callers'] if best else '',qps=best['qps'] if best else ''))
    for v in win:
        if v['engine']=='relative' or v['round']==0:continue
        ref=next(x for x in win if x['engine']=='relative' and all(x[k]==v[k] for k in ('panel','callers','round')))
        perround.append(dict(panel=v['panel'],engine=v['engine'],callers=v['callers'],round=v['round'],
                             candidate_qps_ratio=ref['qps']/v['qps'],rival_cpu_ratio=v['cpu_us_per_query']/ref['cpu_us_per_query']))
    for path,data in [('windows',win),('summary',agg),('p99-screen',screen),('paired-rounds',perround)]:
        save(root/(path+'.csv'),data)
    print(len(win),'windows including',len(win)-len(perround)*3//2,'load controls,',sum(r['calls'] for r in agg),'verified measured calls')
    print('Minimum control ratio',min(v['load_control_ratio'] for v in agg),'minimum caller busy fraction',min(v['min_caller_busy_fraction'] for v in agg))
if __name__=='__main__':main(Path(sys.argv[1]))
