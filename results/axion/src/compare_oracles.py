"""Check the mechanism behind any cross-OS score differences, outside all timed code."""
import json,math,os,shutil,gzip,struct,tempfile
from types import SimpleNamespace
from pathlib import Path
from common import ROOT,DATA,HIT
import rescore
base=Path(os.environ['BASE'])
for c,n in [('wiki',1000000),('scidocs',25657)]:
    vals={int(s[1]):float.fromhex(s[2]) for l in (base/'bin/darwin-log.txt').read_text().splitlines() if (s:=l.split())[0]==c}
    byarg={(n+1.0)/(df+.5):v for df,v in vals.items()}
    print(c,'distinct dfs',len(vals),'different libm log values',sum(math.log(k)!=v for k,v in byarg.items()))
    hist=ROOT/'results/native'/c
    arch=gzip.decompress((hist/'truth.gz').read_bytes())
    now=(ROOT/'work/refs'/c/'oracle.bin').read_bytes()
    assert len(arch)==len(now)
    def rows(raw):
        return [dict(HIT.iter_unpack(raw[j+4:j+4+12*int.from_bytes(raw[j:j+4],'little')])) for j in range(0,len(raw),124)]
    a=rows(arch); b=rows(now)
    diffs=[(q,d) for q,(x,y) in enumerate(zip(a,b)) for d,s in x.items() if d in y and s!=y[d]]
    print('changed ordered IDs',sum(list(x)!=list(y) for x,y in zip(a,b)),'different sets',sum(x.keys()!=y.keys() for x,y in zip(a,b)),'differing scores for shared IDs',len(diffs),'topics',len(set(q for q,d in diffs)))
    if not diffs:continue
    with tempfile.TemporaryDirectory() as tmp:
        dest=Path(tmp)/c
        dest.mkdir()
        for key in ('metadata.json','truth.gz'):shutil.copyfile(hist/key,dest/key)
        # Re-score archived top tens on Linux while reading precomputed Darwin log(x). No ranking.
        rescore.math=SimpleNamespace(isfinite=math.isfinite,log=byarg.__getitem__)
        raw=rescore.compute(dest)
        other={(q,d):s for q,d,s in rescore.ROW.iter_unpack(raw)}
        print('archived score bits recovered on Linux using Darwin log values',sum(other[q,d]==v for q,x in enumerate(a) for d,v in x.items()),'of',len(other))
        print('of differing scores recovered',sum(other[q,d]==a[q][d] for q,d in diffs),'of',len(diffs))
        q,d=diffs[0]; print('first example',q,d,'Linux',b[q][d].hex(),'archived',a[q][d].hex(),'Darwin log on Linux',other[q,d].hex())
