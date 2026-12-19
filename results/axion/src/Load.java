import java.io.*;
import java.nio.*;
import java.nio.file.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import org.apache.lucene.search.*;

final class Load {
    final IndexSearcher search;
    final Query[] questions;
    final int[] map;
    final int[] counts,ids;
    final double[] scores;
    final ByteBuffer input;
    final int n;
    Load(IndexSearcher s, Query[] qs, int[] external) throws IOException {
        search=s; questions=qs; map=external;
        input=ByteBuffer.wrap(Files.readAllBytes(Path.of("plan.bin"))).order(ByteOrder.LITTLE_ENDIAN);
        n=input.getInt();
        if(n!=qs.length) throw new AssertionError();
        counts=new int[n]; ids=new int[10*n]; scores=new double[10*n];
        for(int q=0;q<n;q++) {
            counts[q]=input.getInt();
            for(int i=10*q;i<10*q+10;i++){ids[i]=input.getInt(); scores[i]=input.getDouble();}
        }
    }
    long call(int q,boolean real) throws IOException {
        Query query=questions[q];
        if(!real) {
            long t=System.nanoTime();
            if(counts[q]>10) throw new AssertionError();
            return System.nanoTime()-t;
        }
        long t=System.nanoTime();
        TopDocs result=search.search(query,new TopScoreDocCollectorManager(10,null,10));
        if(map!=null)for(ScoreDoc h:result.scoreDocs)h.doc=map[h.doc];
        long ns=System.nanoTime()-t;
        if(result.scoreDocs.length!=counts[q])throw new AssertionError("count");
        for(int i=0;i<counts[q];i++) {
            ScoreDoc h=result.scoreDocs[i];
            if(h.doc!=ids[10*q+i]||h.score!=scores[10*q+i])throw new AssertionError("answer "+q);
        }
        return ns;
    }
    void run() throws Exception {
        for(int i=0;i<3*n;i++)call(input.getInt(),true);
        for(int w=0;w<12;w++) {
            int c=input.getInt(); boolean real=input.getInt()!=0; int m=input.getInt();
            int[] order=new int[m]; for(int i=0;i<m;i++)order[i]=input.getInt();
            long[] times=new long[m];
            AtomicInteger next=new AtomicInteger();
            CyclicBarrier gate=new CyclicBarrier(c+1);
            Thread[] workers=new Thread[c];
            for(int k=0;k<c;k++) {
                int id=k;
                workers[k]=Thread.ofPlatform().start(()->{
                    try{
                        for(int i=id;i<n;i+=c)call(order[i],true);
                        gate.await();gate.await();
                        for(;;) {
                            int i=next.getAndIncrement();
                            if(i>=m)break;
                            times[i]=call(order[i],real);
                        }
                        gate.await();
                    }catch(Throwable e){e.printStackTrace();Runtime.getRuntime().halt(21);}
                });
            }
            gate.await(); MillionLucene.signal("start");
            long start=System.nanoTime();
            gate.await(); gate.await();
            long elapsed=System.nanoTime()-start;
            MillionLucene.signal("end");
            for(Thread th:workers)th.join();
            ByteBuffer out=ByteBuffer.allocate((m+1)*8).order(ByteOrder.LITTLE_ENDIAN);
            out.putLong(elapsed);for(long t:times)out.putLong(t);
            Files.write(Path.of("w"+w+".bin"),out.array(),StandardOpenOption.CREATE_NEW);
        }
        if(input.hasRemaining())throw new AssertionError();
    }
}
