"""Offline, standard-library reconstruction of the native comparison from all saved calls."""

from collections import defaultdict
import csv
import gzip
import json
import math
import random
from statistics import fmean
from pathlib import Path

from common import ROOT, HIT, require, verify
from measure import ORDERS, JVM, EXTRA
from records import unpack, sha
import rescore

SYSTEM = {
    "relative": "fast-bm25",
    "infino": "Infino",
    "infino101": "Infino",
    "pool": "Infino",
    "compact": "Infino",
    "compact-lto": "Infino",
    "tantivy": "Tantivy",
    "boost": "Tantivy",
    "infino-lto": "Infino",
    "tantivy-lto": "Tantivy",
    **{k: "Lucene" for k in JVM},
}
REAL = ["nq", "fresh", "squad", "shortened", "game", "scidocs"]
TOPIC = REAL + ["absent", "singleton"]


def ratio(a, b):
    return a / b if b else 0.0


def quantile(sorted_data, k):
    return sorted_data[(len(sorted_data) * k - 1) // 100]


def save(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        w.writeheader()
        for row in rows:
            w.writerow(
                {key: round(val, 8) if isinstance(val, float) else val for key, val in row.items()}
            )


def qstats(values):
    raw = sorted(t for v in values for t in v)
    return dict(
        mean_us=fmean(raw) / 1000,
        zero_ns=raw.count(0),
        median_us=quantile(raw, 50) / 1000,
        p90_us=quantile(raw, 90) / 1000,
        p99_us=quantile(raw, 99) / 1000,
        drop_slowest_1pct_us=fmean(raw[: len(raw) - len(raw) // 100]) / 1000,
    )


def resource(info):
    a, b = (info["samples"][k] for k in ("start", "end"))
    s = info["stdout"]
    diff = {
        k: b[k] - a[k]
        for k in (
            "user",
            "system",
            "p_user",
            "p_system",
            "p_cycles",
            "cycles",
            "instructions",
            "pageins",
            "elapsed",
        )
        if k in a and k in b
    }
    return dict(
        collection=info["collection"],
        engine=info["engine"],
        order=info["order"],
        build_ms=int(s.get("index_ns", s.get("build_ns", 0))) / 1e6,
        component_bytes=int(s.get("posting_bytes", s.get("index_bytes", 0))),
        map_bytes=int(s.get("map_payload_bytes", 0)),
        start_footprint=a.get("footprint", ""),
        end_footprint=b.get("footprint", ""),
        peak_footprint=b.get("peak", ""),
        start_resident=a.get("resident", ""),
        end_resident=b.get("resident", ""),
        cycles=diff.get("cycles", ""),
        instructions=diff.get("instructions", ""),
        pageins=diff.get("pageins", ""),
        p_cycle_share=ratio(diff["p_cycles"], diff["cycles"]) if diff.get("cycles") else "",
        timed_process_cpu_ms=(diff["user"] + diff["system"])
        * info["timebase"][0]
        / info["timebase"][1]
        / 1e6
        if "user" in diff
        else "",
        observed_window_ms=diff["elapsed"] / 1e6,
        **{
            k: info.get("vm", {}).get(k, "")
            for k in (
                "vector_bits",
                "all_jit_events",
                "lucene_jit_events",
                "gc_pauses",
                "gc_pause_ms",
            )
        },
    )


def concordance(q, ids, correct):
    overlap = sum(len(set(ids[i]) & set(correct[i])) for i in q)
    total = sum(len(correct[i]) for i in q)
    return dict(
        ordered=sum(ids[i] == correct[i] for i in q),
        set_equal=sum(set(ids[i]) == set(correct[i]) for i in q),
        shared=overlap,
        positions=total,
        shared_fraction=ratio(overlap, total),
        zero_shared_nonempty=sum(bool(correct[i]) and not set(ids[i]) & set(correct[i]) for i in q),
        empty=sum(not correct[i] for i in q),
    )


def quality(q, panel, masks, grades):
    values = dict(alias10_count="", alias10="", ndcg10="", recall10="", any_label10="")
    if panel in ["nq", "fresh"]:
        require(all(0 <= masks[i] < 1024 for i in q), "Bad alias indicator")
        found = sum(masks[i] > 0 for i in q)
        values.update(alias10_count=found, alias10=found / len(q))
    if panel == "scidocs":
        discounts = [1 / math.log2(i + 2) for i in range(10)]
        n = grades["positive_counts"]
        require(
            all(0 <= masks[i] < 1024 and masks[i].bit_count() <= n[i] for i in q), "Bad judgments"
        )
        values.update(
            ndcg10=fmean(
                sum(w for k, w in enumerate(discounts) if (masks[i] >> k) & 1)
                / sum(discounts[: n[i]])
                for i in q
            ),
            recall10=fmean(masks[i].bit_count() / n[i] for i in q),
            any_label10=fmean(masks[i] > 0 for i in q),
        )
    return values


def subgroups(feat):
    _, words, unique, dense, largest, total = feat
    return (
        "dense:" + str(dense) if dense < 3 else "dense:3+",
        "tokens:1-3" if words <= 3 else "tokens:4-7" if words <= 7 else "tokens:8+",
        "terms:unique" if unique == words else "terms:repeated",
        "max_df:<100"
        if largest < 100
        else "max_df:100-9999"
        if largest < 10000
        else "max_df:10000+",
    )


def bootstrap(x, y):
    """Paired, topic-weighted percentile interval. One draw carries all eight calls."""
    rng = random.Random(991278)
    ratios = []
    n = len(x)
    for _ in range(2000):
        # Positive integer microbench totals, so the resampling is float-independent.
        a = b = 0
        for j in rng.choices(range(n), k=n):
            a += x[j]
            b += y[j]
        ratios.append(b / a)
    ratios.sort()
    return ratios[49], ratios[1949]


def comparison(panel, indices, means, rows, systems):
    by_key = {(r["order"], r["engine"]): r for r in rows if r["panel"] == panel}

    def question_totals(code):
        return [sum(means[d, code][i] for d in ORDERS) for i in indices]

    x = question_totals("relative")
    baseline = {d: by_key[d, "relative"] for d in ORDERS}
    for group in systems:
        engines = [k for k in ORDERS["A"] if SYSTEM[k] == group]
        best = min(engines, key=lambda e: sum(by_key[d, e]["mean_us"] for d in ORDERS))
        fastest = {d: min(engines, key=lambda e: by_key[d, e]["mean_us"]) for d in ORDERS}
        y = question_totals(best)
        lows, highs = bootstrap(x, y)
        envelope = [by_key[d, fastest[d]]["mean_us"] / baseline[d]["mean_us"] for d in ORDERS]
        tail = [
            min(by_key[d, e]["late_us"] for e in engines) / baseline[d]["late_us"] for d in ORDERS
        ]
        consistent_loss = any(
            all(by_key[d, e]["mean_us"] * 1.1 <= baseline[d]["mean_us"] for d in ORDERS)
            for e in engines
        )
        rule = "close"
        margin = 1.10
        if min(envelope) >= margin and lows > 1 and min(tail) > 1:
            rule = "lower mean"
        if consistent_loss and highs < 1 and max(tail) < 1:
            rule = "higher mean"
        yield dict(
            panel=panel,
            system=group,
            selected=best,
            n=len(x),
            candidate_us=fmean(x) / (4000 * len(ORDERS)),
            rival_us=fmean(y) / (4000 * len(ORDERS)),
            ratio=sum(y) / sum(x),
            low=lows,
            high=highs,
            q_wins=sum(a < b for a, b in zip(x, y)),
            q_ties=sum(a == b for a, b in zip(x, y)),
            **{f"fastest_{d}": fastest[d] for d in ORDERS},
            **{f"ratio_{d}": v for d, v in zip(ORDERS, envelope)},
            min_ratio=min(envelope),
            max_ratio=max(envelope),
            min_late=min(tail),
            max_late=max(tail),
            win_margin=margin,
            mean_rule=rule,
        )


def prior_answer_check(home, engine, digest):
    # Compare the direct native releases with the older, ordinary-library
    # Infino 1.0.1 capture on the identical NQ-Open questions and documents.
    if home.name != "wiki" or engine not in ("infino101", "infino", "infino-lto", "pool"):
        return "", ""
    with (ROOT / "results/history/summaries.csv").open() as f:
        expected = {
            r["reply_sha256"]
            for r in csv.DictReader(f)
            if (r["phase"], r["task"], r["code"]) == ("fresh", "nq", "i")
        }
    require(len(expected) == 1, "Historical Infino comparison changed")
    archive = home / (digest + ".gz")
    data = gzip.decompress((archive if archive.exists() else home / "truth.gz").read_bytes())
    h = sha(data[: 3610 * 124])
    return h, h in expected


def layout_check(home, panels, direction):
    """Compare sibling builds on their own native scores. No reference rescoring."""
    def stream(key):
        stamp = json.loads((home / f"{direction}-{key}.json").read_text())["response_sha256"]
        file = home / (stamp + ".gz")
        data = gzip.decompress((file if file.exists() else home / "truth.gz").read_bytes())
        require(sha(data) == stamp, "Unexpected native stream")
        return data

    def packet(raw, i):
        row = raw[124 * i:124 * (i + 1)]
        n = int.from_bytes(row[:4], "little")
        hits = list(HIT.iter_unpack(row[4:]))[:n]
        return tuple(d for d, s in hits), tuple(s for d, s in hits)

    for direct, changed in (("infino-lto", "compact-lto"), ("lucene", "bp")):
        a, b = stream(direct), stream(changed)
        for panel, q in panels.items():
            order = membership = scores = both = changed_shared = 0
            maximum = 0.0
            for i in q:
                ix, x = packet(a, i)
                iy, y = packet(b, i)
                require(len(ix) == len(iy), "Layouts disagree on size")
                order += ix != iy
                membership += set(ix) != set(iy)
                scores += x != y
                both += set(ix) != set(iy) and x != y
                left, right = dict(zip(ix, x)), dict(zip(iy, y))
                changed_shared += any(left[d] != right[d] for d in left.keys() & right.keys())
                maximum = max(maximum, max((abs(u-v) for u, v in zip(x, y)), default=0.0))
            yield dict(collection=home.name, panel=panel, order=direction,
                       direct=direct, reordered=changed, questions=len(q),
                       changed_ordered_ids=order, changed_sets=membership,
                       changed_score_sequences=scores, changed_sets_and_scores=both,
                       score_changed_for_shared_id=changed_shared, max_rank_score_delta=maximum)

def produce(folder, out):
    layout_rows, extremes = [], []
    rows, resources, changes, groups, headlines, pooled = [], [], [], [], [], []
    extra_rows, extra_resources, extra_answers = [], [], []
    require(all(set(engines) == set(ORDERS["A"]) for engines in ORDERS.values()), "Unbalanced plan")
    for name in ["wiki", "scidocs"]:
        home = folder / name
        features = json.loads((home / "features.json").read_text())
        meta = json.loads((home / "metadata.json").read_text())
        require(len(features) == meta["questions"], "Missing question features")
        verify(home / "features.json", meta["files"]["features.json"])
        verify(home / "singleton.json", meta["files"]["singleton.json"])
        panels = defaultdict(list)
        for i, feature in enumerate(features):
            panels[feature[0]].append(i)
        grades = json.loads(gzip.decompress((home / "quality.json.gz").read_bytes()))
        scores = rescore.read(home, meta)
        totals = {}
        measurements = defaultdict(list)
        for d, engines in ORDERS.items():
            layout_rows.extend(layout_check(home, panels, d))
            own = None
            extras = EXTRA if (folder / "original-lock.json").exists() and (name, d) == ("wiki", "A") else ()
            for code in ["relative"] + [e for e in engines if e != "relative"] + list(extras):
                info, times, ids, truth = unpack(home, code, d)
                if code in ("infino-lto", "compact-lto", "infino", "infino101", "compact", "pool"):
                    require(int(info["stdout"]["nonempty"]) == meta["nonempty"],
                            "Infino nonempty count")
                masks = grades["masks"][info["response_sha256"]]
                extra = code in extras
                (extra_resources if extra else resources).append(resource(info))
                means = [sum(x) for x in times]
                totals[d, code] = means
                if code == "relative":
                    own = means
                for panel, q in panels.items():
                    selected = [times[i] for i in q]
                    h = dict(collection=name, panel=panel, order=d, engine=code)
                    if not extra:
                        measurements[panel, code].extend(selected)
                    report = qstats(selected)
                    perpass = {
                        f"pass{k + 1}_us": fmean(v[k] for v in selected) / 1000 for k in range(4)
                    }
                    early, late = (
                        fmean(t for row in selected for t in row[a : a + 2]) / 1000 for a in (0, 2)
                    )
                    (extra_rows if extra else rows).append(
                        dict(
                            **h,
                            questions=len(q),
                            calls=4 * len(q),
                            **report,
                            **perpass,
                            late_us=late,
                            drift_pct=100 * (late / early - 1),
                            candidate_wins=sum(own[i] < means[i] for i in q),
                            **concordance(q, ids, truth),
                            **rescore.compare(q, ids, truth, scores),
                            **quality(q, panel, masks, grades),
                        )
                    )
                    if panel not in REAL or extra:
                        continue
                    subsets = defaultdict(list)
                    for i in q:
                        for key in subgroups(features[i]):
                            subsets[key].append(i)
                    for key, xx in sorted(subsets.items()):
                        groups.append(
                            dict(
                                **h,
                                group=key,
                                n=len(xx),
                                candidate_us=fmean(own[i] for i in xx) / 4000,
                                native_us=fmean(means[i] for i in xx) / 4000,
                                candidate_wins=sum(own[i] < means[i] for i in xx),
                            )
                        )
                nq_hash, old_match = prior_answer_check(home, code, info["response_sha256"])
                (extra_answers if extra else changes).append(
                    dict(
                        collection=name,
                        engine=code,
                        order=d,
                        hash=info["response_sha256"],
                        direct_nq_sha256=nq_hash,
                        matches_historical_infino101=old_match,
                    )
                )
                print(name, d, code, "packet stream verified", flush=True)
        for (panel, code), sample in measurements.items():
            group = [
                r
                for r in rows
                if r["collection"] == name and r["panel"] == panel and r["engine"] == code
            ]
            require(
                len(group) == len(ORDERS) and len(sample) == len(ORDERS) * len(panels[panel]), "Incomplete schedule"
            )
            ns = [v for query in sample for v in query]
            extremes.append(dict(collection=name, panel=panel, engine=code, calls=len(ns),
                                 above_one_ms=sum(v > 1000000 for v in ns),
                                 max_us=max(ns) / 1000))
            row = dict(
                collection=name,
                panel=panel,
                system=SYSTEM[code],
                engine=code,
                questions=len(panels[panel]),
                calls=4 * len(sample),
                **qstats(sample),
                min_mean_us=min(r["mean_us"] for r in group),
                max_mean_us=max(r["mean_us"] for r in group),
            )
            for field in (
                "ordered",
                "set_equal",
                "shared_fraction",
                "zero_shared_nonempty",
                "alias10",
                "ndcg10",
                "recall10",
                "any_label10",
            ):
                values = [r[field] for r in group if r[field] != ""]
                row[field + "_min"] = min(values, default="")
                row[field + "_max"] = max(values, default="")
            pooled.append(row)
        for panel in REAL:
            if panel not in panels:
                continue
            batch = list(
                comparison(panel, panels[panel], totals, rows, ["Infino", "Lucene"])
            )
            headlines.extend(batch)
            print(panel, *[f"{row['system']} {row['ratio']:.3f}x" for row in batch], flush=True)
    if extra_rows:
        save(out / "preliminary.csv", extra_rows)
        save(out / "preliminary-resources.csv", extra_resources)
        save(out / "preliminary-answers.csv", extra_answers)
    for label, data in [
        ("layout", layout_rows),
        ("extremes", extremes),
        ("pooled", pooled),
        ("by-run", rows),
        ("resources", resources),
        ("strata", groups),
        ("answers", changes),
        ("comparisons", headlines),
    ]:
        save(out / (label + ".csv"), data)
    return headlines
