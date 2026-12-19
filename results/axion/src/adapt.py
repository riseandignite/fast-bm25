"""Generate the separate phase 2 working tree. Keep phase 1 and the scorers intact."""
import os,shutil,difflib,subprocess,sys
from pathlib import Path
base=Path(os.environ['BASE'])
orig=base/'repo'; cloud=base/'shared'; src=base/'bin'
log=base/'phase2'/'build'
log.mkdir(parents=True)
cloud.mkdir()
(cloud/'work/bin/wiki').mkdir(parents=True)
for name in ('scripts','bench','inputs'):
    shutil.copytree(orig/name,cloud/name)
for name in ('jars','data'):
    (cloud/'work'/name).symlink_to(orig/'work'/name,target_is_directory=True)
shutil.copyfile(orig/'rust-toolchain.toml',cloud/'rust-toolchain.toml')
rel=Path('work/generated/wiki/relative')
shutil.copytree(orig/rel,cloud/rel)
def edit(path,data):
    a=orig/path
    patch=''.join(difflib.unified_diff(a.read_text().splitlines(True),data.splitlines(True),'a/'+str(path),'b/'+str(path)))
    assert patch
    (log/(a.name+'.diff')).write_text(patch)
    (cloud/path).write_text(data)
p=rel/'relative.cpp'
s=(orig/p).read_text()
edit(p,s[:s.index('void collect(')]+'}\n'+(src/'load.cpp').read_text()+s[s.index('int main('):])
for cls,bp in [('BPMillion',True),('MillionLucene',False)]:
    p=Path('bench/java/'+cls+'.java')
    s=(orig/p).read_text()
    start=s.index('                try (OutputStream out = Files.newOutputStream')
    end=s.index('        check(Files.size(output)')
    s=s[:start]+'                new Load(searcher, queries, '+('external' if bp else 'null')+').run();\n            }\n        }\n    }\n}\n'
    edit(p,s)
shutil.copyfile(src/'Load.java',cloud/'bench/java/Load.java')
p=Path('bench/rust/src/main.rs')
s=(orig/p).read_text()
start=s.index('    let mut log = Vec::with_capacity(c.capacity());',s.index('#[cfg(feature = "i")]'))
edit(p,s[:start]+(src/'load.rs').read_text()+s[s.index('\n}\n\npub(crate) fn main()'):])
