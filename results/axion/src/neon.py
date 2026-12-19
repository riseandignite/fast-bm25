"""Non-timed path check against the measured ELF itself. Never save query durations."""
import os, re, subprocess, sys
from pathlib import Path
from measure import arguments, signatures
for collection in ('wiki','scidocs'):
    argv = list(map(str, arguments(collection,'relative','A')))
    exe=argv[0]
    print(collection,signatures(collection,'relative'),flush=True)
    addr={}
    for line in subprocess.check_output(['nm','-S','--defined-only',exe],text=True).splitlines():
        parts=line.split()
        if len(parts)==4 and re.match(r'_ZN6review(6search|9fill_sums)E',parts[3]):
            addr[parts[3]]=(int(parts[0],16),int(parts[1],16))
    print(addr)
    locations={}
    for line in subprocess.check_output(['objdump','-d',exe],text=True).splitlines():
        m=re.match(r'\s*([a-f0-9]+):\s+[0-9a-f]+\s+(tbl|umaxv)\s+.*\.16b',line)
        if m:
            ip=int(m[1],16)
            for sym,(base,len_) in addr.items():
                if base<=ip<base+len_:
                    print(line)
                    locations.setdefault(m[2],(sym,ip-base))
    assert set(locations)=={'tbl','umaxv'}
    # Use the normal call path to the first dense table lookup, step the
    # vector lookup and the subsequent horizontal maximum, then kill this
    # diagnostic process before it can start its four recorded passes.
    cmds=['set confirm off','set disable-randomization off','set env TENTH_DRIVER 1','start']
    for key in ['tbl','umaxv']:
        sym,off=locations[key]
        cmds += [f'tbreak *{sym}+{off}', 'continue','x/i $pc','si','x/i $pc']
    cmds+=['kill']
    argv[-1]=str(Path(os.environ['BASE'])/('probe-'+collection+'.bin'))
    assert not Path(argv[-1]).exists()
    log=subprocess.run(['gdb','-q','-nx','--batch',*[t for c in cmds for t in ('-ex',c)],'--args',*argv],
                       stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=180)
    print(log.stdout,flush=True)
    assert log.returncode==0 and not Path(argv[-1]).exists()
    for term in ('tbl','umaxv'):
        assert re.search(r'^=> .*?\b'+term+r'\s+.*\.16b',log.stdout,re.M)
