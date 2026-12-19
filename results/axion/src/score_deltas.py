"""Unrounded binary64 differences for the archived and Linux references."""
import csv,sys,struct,gzip,json
from pathlib import Path
H=struct.Struct('<Id')
def bits(x):return struct.unpack('<Q',struct.pack('<d',x))[0]
w=csv.writer(sys.stdout,lineterminator='\n')
w.writerow(['collection','panel','qid','rank','id','M4_hex','Linux_hex','absolute_delta','ulp'])
for name in ('wiki','scidocs'):
    dirs=[Path(u)/name for u in sys.argv[1:3]]
    a,b=[gzip.decompress((p/'truth.gz').read_bytes()) for p in dirs]
    labs=json.loads((dirs[-1]/'features.json').read_text())
    assert len(a)==len(b)==len(labs)*124
    for q,lab in enumerate(labs):
        o=q*124
        if a[o:o+124]==b[o:o+124]:continue
        assert a[o:o+4]==b[o:o+4]
        for j in range(struct.unpack_from('<I',a,o)[0]):
            (d,x),(e,y)=[H.unpack_from(z,o+4+12*j) for z in (a,b)]
            assert d==e
            if x!=y:w.writerow([name,lab[0],q,j+1,d,x.hex(),y.hex(),abs(x-y),abs(bits(x)-bits(y))])
