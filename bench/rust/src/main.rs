//! Same document bytes and permutation stream for both native libraries.
//! Move metadata validation, ID widening and packet serialization outside both clocks.
use std::{
    env, fs,
    io::{BufReader, Read, Write},
    time::Instant,
};
struct Packed<R: Read>(R);
impl<R: Read> Packed<R> {
    fn u(&mut self) -> u32 {
        let mut b = [0; 4];
        self.0.read_exact(&mut b).unwrap();
        u32::from_le_bytes(b)
    }
    fn blob(&mut self) -> String {
        let mut b = vec![0; self.u() as usize];
        self.0.read_exact(&mut b).unwrap();
        String::from_utf8(b).unwrap()
    }
    fn eof(&mut self) {
        assert_eq!(self.0.read(&mut [0u8; 1]).unwrap(), 0);
    }
}
fn open(p: &str) -> Packed<BufReader<fs::File>> {
    Packed(BufReader::with_capacity(
        1 << 20,
        fs::File::open(p).unwrap(),
    ))
}

fn handshake(stage: &str) {
    println!("SAMPLE {stage}");
    std::io::stdout().flush().unwrap();
    let mut response = String::new();
    std::io::stdin().read_line(&mut response).unwrap();
    assert_eq!(response.trim(), "go");
}

struct Run {
    file: String,
    qs: Vec<Vec<String>>,
    passes: Vec<Vec<u32>>,
    warm: usize,
    out: String,
    n: u32,
    total: u64,
    df: Vec<(String, u64)>,
    variant: String,
}

impl Run {
    fn parse() -> Self {
        let args: Vec<_> = env::args().collect();
        assert_eq!(args.len(), 9);
        let mut f = open(&args[3]);
        let q = f.u();
        let warm = f.u();
        let reps = f.u();
        let mut passes = vec![];
        for _ in 0..warm + reps {
            let mut seen = vec![false; q as usize];
            passes.push(
                (0..q)
                    .map(|_| {
                        let x = f.u();
                        assert!(!std::mem::replace(&mut seen[x as usize], true));
                        x
                    })
                    .collect(),
            );
        }
        f.eof();
        let mut f = open(&args[2]);
        let mut qs = vec![];
        for _ in 0..q {
            for _ in 0..6 {
                f.u();
            }
            qs.push((0..f.u()).map(|_| f.blob()).collect());
        }
        f.eof();
        let df = fs::read_to_string(&args[7])
            .unwrap()
            .lines()
            .map(|s| {
                let (term, count) = s.split_once('\t').unwrap();
                (term.to_owned(), count.parse().unwrap())
            })
            .collect();
        Self {
            file: args[1].clone(),
            qs,
            passes,
            warm: warm as usize,
            out: args[4].clone(),
            n: args[5].parse().unwrap(),
            total: args[6].parse().unwrap(),
            df,
            variant: args[8].clone(),
        }
    }
    fn capacity(&self) -> usize {
        (self.passes.len() - self.warm) * self.qs.len() * 140
    }
    fn record(&self, log: &mut Vec<u8>, p: usize, q: u32, ns: u64, hits: &[(u32, f64)]) {
        assert!(
            hits.len() <= 10
                && hits
                    .iter()
                    .all(|x| x.0 < self.n && x.1.is_finite() && x.1 > 0.)
        );
        assert!(hits.windows(2).all(|pair| pair[0].1 >= pair[1].1));
        if p < self.warm {
            std::hint::black_box(hits);
            return;
        }
        log.extend(q.to_le_bytes());
        log.extend(((p - self.warm) as u32).to_le_bytes());
        log.extend(ns.to_le_bytes());
        log.extend((hits.len() as u32).to_le_bytes());
        for &(id, score) in hits {
            log.extend(id.to_le_bytes());
            log.extend(score.to_le_bytes());
        }
        log.resize(log.len() + 12 * (10 - hits.len()), 0);
    }
    fn finish(&self, log: Vec<u8>) {
        handshake("end");
        assert_eq!(self.capacity(), log.len());
        fs::File::create_new(&self.out)
            .unwrap()
            .write_all(&log)
            .unwrap();
    }
}

#[cfg(feature = "t")]
fn execute(c: &Run) {
    use tantivy::{
        Index, Term,
        collector::TopDocs,
        query::{BooleanQuery, BoostQuery, Occur, Query, TermQuery},
        schema::*,
    };
    let mut schema = Schema::builder();
    let opt = TextOptions::default().set_indexing_options(
        TextFieldIndexing::default()
            .set_tokenizer("whitespace")
            .set_index_option(IndexRecordOption::WithFreqs),
    );
    let t = schema.add_text_field("text", opt);
    let start = Instant::now();
    let idx = Index::create_in_ram(schema.build());
    let mut w = idx
        .writer_with_num_threads::<TantivyDocument>(1, 900_000_000)
        .unwrap();
    let mut f = open(&c.file);
    assert_eq!(f.u(), c.n);
    for _ in 0..c.n {
        let mut doc = TantivyDocument::default();
        doc.add_text(t, f.blob());
        w.add_document(doc).unwrap();
    }
    f.eof();
    w.commit().unwrap();
    w.wait_merging_threads().unwrap();
    let reader = idx.reader().unwrap();
    let search = reader.searcher();
    let index_ns = start.elapsed().as_nanos();
    assert_eq!(search.segment_readers().len(), 1);
    assert_eq!(search.num_docs(), c.n as u64);
    let inv = search.segment_readers()[0].inverted_index(t).unwrap();
    assert_eq!(inv.total_num_tokens(), c.total);
    for (word, df) in &c.df {
        assert_eq!(
            search.doc_freq(&Term::from_field_text(t, word)).unwrap(),
            *df,
            "term: {word}"
        );
    }
    println!(
        "index_ns={index_ns} tokens={} df_checked={} index_bytes={}",
        c.total,
        c.df.len(),
        search.space_usage().unwrap().total().get_bytes()
    );
    let queries: Vec<BooleanQuery> =
        c.qs.iter()
            .map(|q| {
                if c.variant != "boost" {
                    return BooleanQuery::new_multiterms_query(
                        q.iter().map(|s| Term::from_field_text(t, s)).collect(),
                    );
                }
                let mut words: Vec<(&str, u32)> = vec![];
                for token in q {
                    if let Some(row) = words.iter_mut().find(|p| p.0 == token.as_str()) {
                        row.1 += 1;
                    } else {
                        words.push((token, 1));
                    }
                }
                BooleanQuery::new(
                    words
                        .into_iter()
                        .map(|(s, n)| {
                            let mut tq: Box<dyn Query> = Box::new(TermQuery::new(
                                Term::from_field_text(t, s),
                                IndexRecordOption::WithFreqs,
                            ));
                            if n > 1 {
                                tq = Box::new(BoostQuery::new(tq, n as f32));
                            }
                            (Occur::Should, tq)
                        })
                        .collect(),
                )
            })
            .collect();
    let collector = TopDocs::with_limit(10).order_by_score();
    if env::var_os("TENTH_INDEX_ONLY").is_some() {
        return;
    }
    let mut log = Vec::with_capacity(c.capacity());
    let mut hits = Vec::with_capacity(10);
    for (p, order) in c.passes.iter().enumerate() {
        if p == c.warm {
            handshake("start");
        }
        for &q in order {
            hits.clear();
            let now = Instant::now();
            let r = search.search(&queries[q as usize], &collector).unwrap();
            let ns = now.elapsed().as_nanos() as u64;
            for (score, addr) in r {
                assert_eq!(addr.segment_ord, 0);
                hits.push((addr.doc_id, score as f64));
            }
            c.record(&mut log, p, q, ns, &hits);
        }
    }
    c.finish(log);
}

#[cfg(feature = "i")]
fn execute(c: &Run) {
    use arrow_array::{Decimal128Array, LargeStringArray, RecordBatch};
    use arrow_schema::{DataType, Field, Schema};
    use infino::superfile::{
        SuperfileReader,
        builder::{BuilderOptions, FtsConfig, SuperfileBuilder},
        reader::FtsBoolMode,
    };
    use std::sync::Arc;
    rayon::ThreadPoolBuilder::new()
        .num_threads(1)
        .build_global()
        .unwrap();
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    let start = Instant::now();
    let schema = Arc::new(Schema::new(vec![
        Field::new("_id", DataType::Decimal128(38, 0), false),
        Field::new("text", DataType::LargeUtf8, false),
    ]));
    let options = BuilderOptions::new(
        schema.clone(),
        "_id",
        vec![
            FtsConfig::new("text")
                .positions(false)
                .stored(false)
                .bm25(1.2, 0.75),
        ],
        vec![],
    );
    let mut builder = SuperfileBuilder::new(options).unwrap();
    let mut f = open(&c.file);
    assert_eq!(f.u(), c.n);
    for j in (0..c.n).step_by(10000) {
        let end = c.n.min(j + 10000);
        // This key is not the returned zero-based RowId.
        let ids = Decimal128Array::from_iter_values((j..end).map(|d| (d + 1) as i128))
            .with_precision_and_scale(38, 0)
            .unwrap();
        let texts = LargeStringArray::from_iter_values((j..end).map(|_| f.blob()));
        let batch =
            RecordBatch::try_new(schema.clone(), vec![Arc::new(ids), Arc::new(texts)]).unwrap();
        builder.add_batch(&batch, &[]).unwrap();
    }
    f.eof();
    let direct = SuperfileReader::open(builder.finish().unwrap().into()).unwrap();
    // Rebuild a complete FTS file through the native postings merge. This is the public
    // in-memory equivalent of the final merge, with one contributing run and no deletions.
    let merged = c.variant == "compact";
    let reader = if merged {
        let (bytes, _) =
            SuperfileBuilder::build_from_readers_fts_merge(&[(Arc::new(direct), None)]).unwrap();
        SuperfileReader::open(bytes.into()).unwrap()
    } else {
        direct
    };
    let index_ns = start.elapsed().as_nanos();
    let size = reader.parquet_bytes().unwrap().len();
    // Synthetic build-parity check. No corpus is written on a timed application run.
    if c.n == 16387 && env::var_os("TENTH_SYNTHETIC_PARITY").is_some() {
        fs::write("synthetic-superfile.bin", reader.parquet_bytes().unwrap()).unwrap();
    }
    assert_eq!(reader.n_docs(), u64::from(c.n));
    if merged {
        // Verify the native permutation outside all clocks. Offsets refer to Infino 1.1.0
        // superfile/format/mod.rs, V12 and superfile/fts/reader/core.rs. No scoring here.
        let meta = reader.parquet_metadata();
        let outer: usize = meta
            .file_metadata()
            .key_value_metadata()
            .unwrap()
            .iter()
            .find(|item| item.key == "inf.fts.offset")
            .unwrap()
            .value
            .as_ref()
            .unwrap()
            .parse()
            .unwrap();
        let blob = &reader.parquet_bytes().unwrap()[outer..];
        let word = |offset: usize| u32::from_le_bytes(blob[offset..offset + 4].try_into().unwrap());
        let wide =
            |offset: usize| usize::from_le_bytes(blob[offset..offset + 8].try_into().unwrap());
        assert_eq!(word(8), 12, "Unrecognized FTS revision");
        assert_eq!(word(16), c.n);
        let directory = wide(40);
        let map_bytes = wide(directory - 8);
        assert_eq!(map_bytes, 4 * (c.n as usize + 1));
        let begin = directory - 24 - map_bytes;
        let mut seen = vec![false; c.n as usize];
        let mut moved = 0;
        for index in 0..c.n as usize {
            let row = word(begin + 4 * index) as usize;
            assert!(!std::mem::replace(&mut seen[row], true));
            moved += usize::from(row != index);
        }
        assert!(moved > 0, "The merge did not reorder its postings");
        println!("moved={moved} map_payload_bytes={map_bytes}");
    }
    let queries: Vec<Vec<&str>> =
        c.qs.iter()
            .map(|q| q.iter().map(|w| w.as_str()).collect())
            .collect();
    let lengths = reader
        .fts()
        .unwrap()
        .column_length_stats("text")
        .unwrap()
        .unwrap();
    assert_eq!(lengths.total_tokens, c.total);
    for chunk in c.df.chunks(256) {
        let terms = chunk.iter().map(|(w, _)| w.as_str()).collect::<Vec<_>>();
        let dfs = runtime.block_on(reader.term_dfs("text", &terms)).unwrap().0;
        assert_eq!(dfs.len(), chunk.len());
        for (got, (word, expected)) in dfs.iter().zip(chunk) {
            assert_eq!(got, expected, "term: {word}");
        }
    }
    println!(
        "index_ns={index_ns} tokens={} nonempty={} df_checked={} index_bytes={size}",
        lengths.total_tokens,
        lengths.n_scored_docs,
        c.df.len()
    );
    if env::var_os("TENTH_INDEX_ONLY").is_some() {
        return;
    }
    let mut log = Vec::with_capacity(c.capacity());
    let mut hits = Vec::with_capacity(10);
    let query =
        |q: usize| reader.bm25_search_pretokenized("text", &queries[q], 10, FtsBoolMode::Or);
    if c.variant == "percall" {
        for (p, order) in c.passes.iter().enumerate() {
            if p == c.warm {
                handshake("start");
            }
            for &q in order {
                hits.clear();
                let now = Instant::now();
                let r = runtime.block_on(query(q as usize)).unwrap();
                let ns = now.elapsed().as_nanos() as u64;
                for (id, score) in r {
                    hits.push((id.get(), score as f64));
                }
                c.record(&mut log, p, q, ns, &hits);
            }
        }
    } else {
        let loop_body = || {
            runtime.block_on(async {
                for (p, order) in c.passes.iter().enumerate() {
                    if p == c.warm {
                        handshake("start");
                    }
                    for &q in order {
                        hits.clear();
                        let now = Instant::now();
                        let r = query(q as usize).await.unwrap();
                        let ns = now.elapsed().as_nanos() as u64;
                        for (id, score) in r {
                            hits.push((id.get(), score as f64));
                        }
                        c.record(&mut log, p, q, ns, &hits);
                    }
                }
            })
        };
        if c.variant == "pool" {
            rayon::ThreadPoolBuilder::new()
                .num_threads(1)
                .build()
                .unwrap()
                .install(loop_body);
        } else {
            let mut body = loop_body;
            body();
        }
    }
    c.finish(log);
}

pub(crate) fn main() {
    let c = Run::parse();
    execute(&c);
}
