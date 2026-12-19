"""Independent packet checks. Run from the patched checkout with PYTHONPATH=scripts."""
from pathlib import Path
from collections import defaultdict
import csv,json,gzip,struct,sys,hashlib,statistics,itertools
from common import ROOT, HIT, digest
from measure import ORDERS
import records
from tables import save, REAL, quantile
def load(p):return json.loads(p.read_text())
def readfile(p):return gzip.decompress(p.read_bytes())
def num(x):return struct.unpack('<Q',struct.pack('<d',x))[0]
def stream(home,tag):
    h=load(home/(tag+'.json'))['response_sha256']
    f=home/(h+'.gz')
    data=readfile(f if f.exists() else home/'truth.gz')
    assert hashlib.sha256(data).hexdigest()==h
    return data
def row(data,q):
    n=struct.unpack_from('<I',data,124*q)[0]
    return [HIT.unpack_from(data,124*q+4+12*i) for i in range(n)]
def readcsv(p):
    with open(p) as f:return list(csv.DictReader(f))
def diagnostics(info, count):
    a,b=[info['samples'][k] for k in ('start','end')]
    c=b['process_cpu_ns']-a['process_cpu_ns']
    w=b['monotonic_ns']-a['monotonic_ns']
    delta=[j-i for i,j in zip(a['system_cpu_ticks'],b['system_cpu_ticks'])]
    ticks=(b['user_ticks']+b['system_ticks']-a['user_ticks']-a['system_ticks'])/a['hz']
    assert w>0 and c>0
    return dict(calls=count,cpu_us_per_query=c/count/1000,process_cpu_seconds=c/1e9,window_s=w/1e9,
                process_cpu_over_wall=c/w,tick_cpu_seconds=ticks,tick_delta_ms=(ticks-c/1e9)*1000,
                steal_ticks=delta[7],steal_pct=100*delta[7]/max(1,sum(delta)),
                host_nonidle_s=(sum(delta)-delta[3]-delta[4]-delta[7])/a['hz'],
                throttled_us=b['cgroup_cpu']['throttled_usec']-a['cgroup_cpu']['throttled_usec'],
                major_faults=b['pageins']-a['pageins'],minor_faults=b['minor_faults']-a['minor_faults'],
                max_swap=max(x['smaps_bytes']['Swap'] for x in (a,b)),
                **{p+'_'+k:x[k] for p,x in [('start',a),('end',b)] for k in ['resident','pss','private','peak_rss','threads']})
def main(root):
    tables=root/'tables'
    lk=load(root/'lock.json')
    assert lk['orders']=={k:list(v) for k,v in ORDERS.items()}
    assert lk['platform']=='Linux' and lk['machine']=='aarch64'
    recs=readcsv(tables/'comparisons.csv')
    pool=readcsv(tables/'pooled.csv')
    res=[]; cross=[]; paired=[]; losses=[]; bad=[]; byrow=[]; total=exact=0
    for name in ['wiki','scidocs']:
        home=root/name; m4=ROOT/'results/native'/name
        assert lk['inputs'][name]==digest(home/'metadata.json')==digest(m4/'metadata.json')
        meta=load(home/'metadata.json')
        labs=load(home/'features.json')
        n=meta['questions']
        assert n==len(labs)
        groups=defaultdict(list)
        for q,l in enumerate(labs):groups[l[0]].append(q)
        times={}; ids={}; payload={}
        for d in 'AB':
            for e in ORDERS[d]:
                info,t,ans,truth=records.unpack(home,e,d)
                assert info['binaries']==lk['binaries'][name][e]
                if e in ('bp','lucene'):assert info['vm']['vector_bits']>=128
                if e=='relative':
                    assert ans==truth
                    exact+=4*n
                total+=4*n
                times[d,e]=t
                ids[d,e]=ans
                payload[d,e]=stream(home,d+'-'+e)
                res.append(dict(collection=name,order=d,engine=e,**diagnostics(info,4*n)))
        for e in ORDERS['A']:
            for d in 'AB':
                x=payload[d,e]; y=stream(m4,d+'-'+e)
                for panel,qs in groups.items():
                    changed=score_diff=setdiff=diffshots=0
                    ulp=absdiff=0; first=''
                    for q in qs:
                        a,b=row(x,q),row(y,q)
                        changed+=[t[0] for t in a]!=[t[0] for t in b]
                        setdiff+=set(dict(a))!=set(dict(b))
                        diffs=[(abs(num(s)-num(dict(b)[j])),abs(s-dict(b)[j]),j) for j,s in a if j in dict(b) and s!=dict(b)[j]]
                        if diffs:
                            diffshots+=1
                            score_diff+=len(diffs)
                            ulp=max(ulp,max(t[0] for t in diffs))
                            absdiff=max(absdiff,max(t[1] for t in diffs))
                            if not first:
                                j=diffs[0][2]; first=f'q={q} doc={j} Linux={dict(a)[j].hex()} M4={dict(b)[j].hex()}'
                    cross.append(dict(collection=name,engine=e,order=d,panel=panel,n=len(qs),different_ordered_ids=changed,
                                      different_sets=setdiff,q_with_changed_shared_scores=diffshots,shared_score_diffs=score_diff,
                                      max_abs_delta=absdiff,max_binary64_ulp=ulp if e=='relative' else '',first=first))
        for panel,qs in groups.items():
            if panel not in REAL: continue
            vals={e:[sum(times['A',e][q]+times['B',e][q]) for q in qs] for e in ORDERS['A']}
            for q in qs:
                byrow.append(dict(collection=name,panel=panel,qid=q,**{e:sum(times['A',e][q]+times['B',e][q])/8000 for e in ORDERS['A']}))
            for e,arr in vals.items():
                v=sorted(t for q in qs for d in 'AB' for t in times[d,e][q])
                p=next(z for z in pool if z['engine']==e and z['panel']==panel)
                assert abs(float(p['mean_us'])-sum(v)/len(v)/1000)<1e-7
                for pct,key in [(50,'median'),(90,'p90'),(95,'p95'),(99,'p99')]:
                    assert float(p[key+'_us'])==v[(len(v)*pct-1)//100]/1000
                a=vals['relative']
                win=sum(i<j for i,j in zip(a,arr)); loss=sum(i>j for i,j in zip(a,arr))
                chosen=[r for r in recs if r['selected']==e and r['panel']==panel]
                if chosen:
                    assert int(chosen[0]['q_wins'])==win and int(chosen[0]['q_ties'])==len(a)-win-loss
                if e!='relative':
                    paired.append(dict(panel=panel,engine=e,selected=bool(chosen),wins=win,losses=loss,ties=len(a)-win-loss,
                                       n=len(qs),candidate_median_ratio=statistics.median(j/i for i,j in zip(a,arr) if i)))
                worst=sorted(qs,key=lambda q:-sum(times[d,e][q][i] for d in 'AB' for i in range(4)))[:5]
                for q in worst:
                    bad.append(dict(panel=panel,engine=e,qid=q,mean_us=sum(times['A',e][q]+times['B',e][q])/8000,max_us=max(times['A',e][q]+times['B',e][q])/1000))
        if name=='wiki':
            from prepare import read_queries
            from common import DATA
            query=list(read_queries(DATA/'wiki/queries.bin'))
            h=[q for q in groups['game'] if query[q]==['the','incredibles']]
            assert len(h)==1
            q=h[0]
            for e in ORDERS['A']:
                s=times['A',e][q]+times['B',e][q]
                losses.append(dict(qid=q,engine=e,mean_us=sum(s)/8000,median_us=sorted(s)[3]/1000,
                                   ns=' '.join(map(str,s)),ids_A=' '.join(map(str,ids['A',e][q])),
                                   ids_B=' '.join(map(str,ids['B',e][q]))))
    assert total==366720 and exact==73344
    for key,rows in [('linux-resources',res),('cross-platform',cross),('paired',paired),('the-incredibles',losses),('slowest-questions',bad),('question-means-us',byrow)]:
        save(tables/(key+'.csv'),rows)
    print('Verified 20 reconstructed raw streams, '+str(total)+' calls. All '+str(exact)+' fast-bm25 rankings matched exhaustive Linux scores, ID order and bits. Per-panel counts and quantiles verified.')
if __name__=='__main__':main(Path(sys.argv[1]))
