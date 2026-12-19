"""Small table-only checks. Compare CPU, host contention and controller timings after export."""
import json,csv,re,statistics as st,sys
from pathlib import Path
root=Path(sys.argv[1])
def read(n):
    with (root/n).open() as f:return list(csv.DictReader(f))
def f(z,k):return float(z[k])
agg=read('summary.csv')
w=[x for x in read('windows.csv') if x['round']!='0']
rounds=read('paired-rounds.csv')
def fmt(nums):
    return f'{min(nums):.6g} to {max(nums):.6g}'
for metric in ['steal_ticks','throttled_us','major_faults','max_swap','tick_delta_ms','caller_busy_fraction']:
    print(metric,fmt([f(x,metric) for x in w]))
print('load-only capacity / measured QPS',fmt([f(x,'load_control_ratio') for x in agg]))
print('controller bracket minus native wall, ms',fmt([1000*(f(x,'window_s')-f(x,'wall_s')) for x in w]))
print('host nonidle minus process CPU, seconds',fmt([f(x,'host_nonidle_s')-f(x,'process_cpu_seconds') for x in w]))
for j in json.loads((root/'lock.json').read_text())['jobs']:
    tag=j['tag']
    log=[json.loads(t) for t in (root/tag/'events.jsonl').read_text().splitlines()]
    for c in ['1','2','4']:
        group=[x for x in w if x['panel']==j['panel'] and x['engine']==j['engine'] and x['callers']==c]
        nums=[f(x,'qps') for x in group]
        print(tag,c,'QPS',fmt(nums),'max/min - 1 %',round(100*(max(nums)/min(nums)-1),2),'process CPU/wall',fmt([f(x,'process_cpu_over_wall') for x in group]))
        for key in ['memory','cpu','io']:
            def p(t):return int(re.search('total=([0-9]+)',t['pressure'][key])[1])
            deltas=[100*(p(log[2*int(x['window'])+1])-p(log[2*int(x['window'])]))/(f(x,'wall_s')*1e6) for x in group]
            print(' ',key,'some pressure % of elapsed',fmt(deltas))
for panel in ['fresh','game']:
    for engine in sorted({r['engine'] for r in rounds if r['panel']==panel}):
        z=[x for x in rounds if x['panel']==panel and x['engine']==engine and x['callers']=='4']
        print(panel,engine,'4-worker candidate QPS ratios',fmt([f(x,'candidate_qps_ratio') for x in z]),'rival CPU ratios',fmt([f(x,'rival_cpu_ratio') for x in z]))
