    // Replace only the old serial collection loop. The reader and all term slices are shared.
    use std::sync::{Barrier,atomic::{AtomicUsize,AtomicU64,Ordering::Relaxed}};
    fn shareable<T:Sync>(_:&T){}
    shareable(&reader);
    let mut plan=open("plan.bin");
    let n=plan.u() as usize;
    assert_eq!(n,queries.len());
    let refs:Vec<_>=(0..n).map(|_|{
        let len=plan.u() as usize;
        let mut r=Vec::with_capacity(10);
        for _ in 0..10 {
            let id=plan.u();
            let mut bits=[0;8]; plan.0.read_exact(&mut bits).unwrap();
            r.push((id,f64::from_le_bytes(bits)));
        }
        r.truncate(len); r
    }).collect();
    let reader=&reader; let queries=&queries; let refs=&refs;
    let call=|q:usize,real:bool| async move {
        let expected=&refs[q];
        if !real {
            let now=Instant::now();
            std::hint::black_box(expected);
            return now.elapsed().as_nanos() as u64
        }
        let now=Instant::now();
        let r=reader.bm25_search_pretokenized("text",&queries[q],10,FtsBoolMode::Or).await.unwrap();
        let ns=now.elapsed().as_nanos() as u64;
        assert_eq!(r.len(),expected.len());
        for (i,(id,score)) in r.into_iter().enumerate(){assert_eq!((id.get(),score as f64),expected[i]);}
        ns
    };
    runtime.block_on(async {for _ in 0..3*n {call(plan.u() as usize,true).await;}});
    for w in 0..12 {
        let c=plan.u() as usize; let real=plan.u()!=0; let m=plan.u() as usize;
        let ids=(0..m).map(|_|plan.u() as usize).collect::<Vec<_>>();
        let times=(0..m).map(|_|AtomicU64::new(0)).collect::<Vec<_>>();
        let gate=Barrier::new(c+1);
        let next=AtomicUsize::new(0);
        let elapsed=std::thread::scope(|scope|{
            let (gate,next,ids,times)=(&gate,&next,&ids,&times);
            for k in 0..c {
                scope.spawn(move ||{
                    let rt=tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
                    rt.block_on(async {
                        for i in (k..n).step_by(c){call(ids[i],true).await;}
                        gate.wait(); gate.wait();
                        loop {
                            let i=next.fetch_add(1,Relaxed);
                            if i>=m {break}
                            times[i].store(call(ids[i],real).await,Relaxed);
                        }
                        gate.wait();
                    });
                });
            }
            gate.wait(); handshake("start");
            let now=Instant::now();
            gate.wait(); gate.wait();
            let ns=now.elapsed().as_nanos() as u64;
            handshake("end");
            ns
        });
        let mut out=std::io::BufWriter::new(fs::File::create_new(format!("w{w}.bin")).unwrap());
        out.write_all(&elapsed.to_le_bytes()).unwrap();
        for ns in times{out.write_all(&ns.into_inner().to_le_bytes()).unwrap();}
        out.flush().unwrap();
    }
    plan.eof();
