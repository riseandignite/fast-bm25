import java.io.*;
import java.nio.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import org.apache.lucene.analysis.TokenStream;
import org.apache.lucene.analysis.tokenattributes.CharTermAttribute;
import org.apache.lucene.document.*;
import org.apache.lucene.index.*;
import org.apache.lucene.search.*;
import org.apache.lucene.search.similarities.BM25Similarity;
import org.apache.lucene.store.FSDirectory;
import org.apache.lucene.util.Version;

/** Streaming immutable snapshot. Timing ends at the return of native score-sorted hit IDs. */
public final class MillionLucene {
    static final String FIELD = "text";
    static final int TOP = 10, RECORD = 140;
    static final BM25Similarity BM25 = new BM25Similarity(1.2f, .75f);

    static void check(boolean ok, String error) {
        if (!ok) throw new IllegalStateException(error);
    }

    static ByteBuffer read(String path) throws IOException {
        return ByteBuffer.wrap(Files.readAllBytes(Path.of(path))).order(ByteOrder.LITTLE_ENDIAN);
    }

    record Schedule(int count, int warm, int timed, int[][] passes) {}

    static Schedule schedule(String path) throws IOException {
        ByteBuffer b = read(path);
        int size = b.getInt(), warm = b.getInt(), timed = b.getInt();
        check(size > 0 && warm >= 0 && timed > 0
              && b.remaining() == 4L * size * ((long)warm + timed), "Bad schedule");
        int[][] passes = new int[warm + timed][size];
        for (int[] p : passes) {
            boolean[] seen = new boolean[size];
            for (int i = 0; i < size; i++) {
                int q = b.getInt();
                check(q >= 0 && q < size && !seen[q], "Bad permutation");
                seen[q] = true;
                p[i] = q;
            }
        }
        return new Schedule(size, warm, timed, passes);
    }

    static Query[] queries(String path, int size) throws IOException {
        ByteBuffer b = read(path);
        Query[] all = new Query[size];
        for (int i = 0; i < size; i++) {
            b.position(b.position() + 24);
            int count = b.getInt();
            check(count >= 0 && count <= b.remaining()/5, "Bad query");
            var builder = new BooleanQuery.Builder();
            for (int j = 0; j < count; j++) {
                int len = b.getInt();
                check(len > 0 && len <= b.remaining(), "Bad token");
                String word = new String(b.array(), b.position(), len, StandardCharsets.US_ASCII);
                b.position(b.position() + len);
                builder.add(new TermQuery(new Term(FIELD, word)), BooleanClause.Occur.SHOULD);
            }
            all[i] = builder.build();
        }
        check(!b.hasRemaining(), "Query count mismatch");
        return all;
    }

    static final class Tokens extends TokenStream {
        final CharTermAttribute word = addAttribute(CharTermAttribute.class);
        byte[] row = new byte[1024];
        int len, pos, count;

        void load(DataInputStream in) throws IOException {
            len = Integer.reverseBytes(in.readInt());
            check(len >= 0, "Bad document length");
            if (len > row.length) row = new byte[len];
            in.readFully(row, 0, len);
        }

        @Override public void reset() throws IOException {
            super.reset();
            pos = count = 0;
        }

        @Override public boolean incrementToken() {
            while (pos < len && row[pos] == ' ') pos++;
            if (pos == len) return false;
            int start = pos;
            while (pos < len && row[pos] != ' ') pos++;
            clearAttributes();
            int size = pos - start;
            char[] buffer = word.resizeBuffer(size);
            for (int j = 0; j < size; j++) {
                int c = row[start+j];
                if (c < 0 || c <= 32) throw new IllegalStateException("Bad text token");
                buffer[j] = (char)c;
            }
            word.setLength(size);
            count++;
            return true;
        }
    }

    record Snapshot(int docs, int nonempty, long tokens) {}

    static Snapshot build(FSDirectory dir, String path) throws IOException {
        FieldType type = new FieldType();
        type.setTokenized(true);
        type.setIndexOptions(IndexOptions.DOCS_AND_FREQS);
        type.freeze();

        // Keep contiguous flush order across merges so external IDs match Lucene IDs.
        IndexWriterConfig cfg = new IndexWriterConfig();
        cfg.setSimilarity(BM25);
        cfg.setUseCompoundFile(false);
        cfg.setRAMBufferSizeMB(96);
        cfg.setMergePolicy(new LogDocMergePolicy());
        cfg.setMergeScheduler(new SerialMergeScheduler());
        try (DataInputStream in = new DataInputStream(new BufferedInputStream(
                     Files.newInputStream(Path.of(path)), 1 << 20));
             IndexWriter writer = new IndexWriter(dir, cfg);
             Tokens stream = new Tokens()) {
            int n = Integer.reverseBytes(in.readInt());
            check(n > 0, "Bad row count");
            int nonempty = 0;
            long tokens = 0;
            Document doc = new Document();
            doc.add(new Field(FIELD, stream, type));
            for (int d = 0; d < n; d++) {
                stream.load(in);
                writer.addDocument(doc);
                check(stream.pos == stream.len, "Incomplete token stream");
                tokens += stream.count;
                if (stream.count > 0) nonempty++;
            }
            check(in.read() == -1, "Trailing rows");
            writer.forceMerge(1);
            return new Snapshot(n, nonempty, tokens);
        }
    }

    // All probes, VM logging boundaries and resource samples are outside the search clocks.
    static long uptime() {
        return java.lang.management.ManagementFactory.getRuntimeMXBean().getUptime();
    }

    static void signal(String name) throws IOException {
        System.out.println("SAMPLE " + name);
        System.out.flush();
        if (!"go".equals(new BufferedReader(new InputStreamReader(System.in)).readLine())) {
            throw new IOException("Missing sampler");
        }
    }

    static void prepare(IndexSearcher searcher, DirectoryReader reader, Snapshot image,
                        Query[] queries, Schedule order, String[] args) throws IOException {
        check(image.docs == Integer.parseInt(args[6]) && image.tokens == Long.parseLong(args[5]), "Corpus drift");
        var terms = Files.readAllLines(Path.of(args[4]), StandardCharsets.US_ASCII);
        for (String line : terms) {
            String[] pair = line.split("\t");
            check(reader.docFreq(new Term(FIELD, pair[0])) == Integer.parseInt(pair[1]), "df mismatch");
        }
        long extra = System.getenv("TENTH_INDEX_ONLY") == null ? Long.parseLong(args[7]) : 0;
        long start = System.nanoTime();
        int warmed = 0;
        int antiElision = 0;
        while (System.nanoTime()-start < extra * 1_000_000L) {
            int id = order.passes[(warmed/order.count)%order.warm][warmed%order.count];
            TopDocs result = searcher.search(queries[id], new TopScoreDocCollectorManager(TOP, null, TOP));
            antiElision += result.scoreDocs.length;
            warmed++;
        }
        System.out.printf("df_checked=%d warm_queries=%d warm_returned=%d%n",terms.size(),warmed,antiElision);
    }

    static void execute(IndexSearcher searcher, int docs, Query[] queries,
                        Schedule order, OutputStream out) throws IOException {
        ByteBuffer batch = ByteBuffer.allocate(RECORD * 512).order(ByteOrder.LITTLE_ENDIAN);
        for (int pass = 0; pass < order.passes.length; pass++) {
            int rep = pass - order.warm;
            if (rep == 0) {
                signal("start");
                System.out.println("start_ms=" + uptime());
            }
            for (int q : order.passes[pass]) {
                Query query = queries[q];
                long start = System.nanoTime();
                TopDocs result = searcher.search(query, new TopScoreDocCollectorManager(TOP, null, TOP));
                long rankNs = System.nanoTime() - start;
                ScoreDoc[] hits = result.scoreDocs;
                check(rankNs >= 0 && hits.length <= TOP, "Bad search");
                for (int i = 0; i < hits.length; i++) {
                    ScoreDoc hit = hits[i];
                    check(hit.doc >= 0 && hit.doc < docs && Float.isFinite(hit.score) && hit.score > 0,
                          "Invalid hit");
                    if (i > 0) check(hits[i-1].score >= hit.score, "Bad ranking");
                    for (int j = 0; j < i; j++) check(hits[j].doc != hit.doc, "Duplicate hit");
                }
                if (rep < 0) continue;
                batch.putInt(q).putInt(rep).putLong(rankNs).putInt(hits.length);
                for (int i = 0; i < TOP; i++) {
                    batch.putInt(i < hits.length ? hits[i].doc : 0);
                    batch.putDouble(i < hits.length ? hits[i].score : 0);
                }
                if (!batch.hasRemaining()) {
                    out.write(batch.array());
                    batch.clear();
                }
            }
        }
        long end = uptime();
        System.out.println("end_ms=" + end);
        signal("end");
        out.write(batch.array(), 0, batch.position());
    }

    public static void main(String[] args) throws Exception {

        check(args.length == 8, "Expected text, questions, schedule, output, df, tokens, docs and extra warm ms");
        Schedule order = schedule(args[2]);
        Query[] queries = queries(args[1], order.count);
        Path output = Path.of(args[3]);
        Path fresh = Files.createDirectory(Path.of("lucene-data"));
        try (FSDirectory dir = FSDirectory.open(fresh)) {
            long start = System.nanoTime();
            Snapshot image = build(dir, args[0]);
            long buildNs = System.nanoTime() - start;
            long indexBytes = 0;
            for (String entry : dir.listAll()) indexBytes += dir.fileLength(entry);
            try (DirectoryReader reader = DirectoryReader.open(dir)) {
                check(reader.leaves().size() == 1 && reader.numDocs() == image.docs
                      && reader.maxDoc() == image.docs && reader.getDocCount(FIELD) == image.nonempty
                      && reader.getSumTotalTermFreq(FIELD) == image.tokens, "Invalid index");
                IndexSearcher searcher = new IndexSearcher(reader);
                searcher.setQueryCache(null);
                searcher.setSimilarity(BM25);
                System.out.printf("Lucene=%s JDK=%s similarity=%s directory=%s docs=%d nonempty=%d "
                        + "tokens=%d segments=%d index_ns=%d index_bytes=%d k=%d Q=%d W=%d R=%d%n",
                        Version.LATEST, Runtime.version(), BM25, dir.getClass().getSimpleName(),
                        image.docs, image.nonempty, image.tokens, reader.leaves().size(),
                        buildNs, indexBytes, TOP, order.count, order.warm, order.timed);
                prepare(searcher, reader, image, queries, order, args);
                if (System.getenv("TENTH_INDEX_ONLY") != null) return;
                try (OutputStream out = Files.newOutputStream(output,
                             StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE)) {
                    execute(searcher, image.docs, queries, order, out);
                }
            }
        }
        check(Files.size(output) == (long) RECORD * order.count * order.timed, "Wrong output length");
    }
}
