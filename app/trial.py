#!/usr/bin/env python3
"""Branch trial: run Ask-Your-Data with a candidate and with the champion over shadow questions.

Model Scout runs this in a sandbox whose /mnt/archil is a *branch* of the disk. The app logs
every question it answers into a `query_log` table in app.db, the way a live app would. Those
writes land on the branch only; the main disk never sees them.

    python3 trial.py --candidate ORG/MODEL --champion ORG/MODEL --questions FILE --out FILE
"""
import argparse
import concurrent.futures as cf
import json
import sqlite3
import statistics
import time

import ask


def same(a, b):
    return set(map(tuple, a)) == set(map(tuple, b))


def answer(model, q):
    rec = {"id": q["id"], "model": model}
    try:
        sql, latency, _ = ask.generate_sql(q["question"], model, q.get("evidence", ""))
        rec.update(sql=sql, latency_s=round(latency, 3))
        _, pred = ask.run_sql(sql)
        _, gold = ask.run_sql(q["sql"])
        rec["correct"] = same(pred, gold)
    except Exception as e:
        rec.update(correct=False, error=str(e)[:300])
    return rec


def log_queries(records, db_path):
    """The app's own writes. On a branch they stay on the branch."""
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE IF NOT EXISTS query_log (at TEXT, model TEXT, question_id TEXT, sql TEXT, correct INTEGER, latency_s REAL, error TEXT)")
    conn.executemany("INSERT INTO query_log VALUES (?,?,?,?,?,?,?)", [
        (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), r["model"], r["id"], r.get("sql"), int(bool(r.get("correct"))), r.get("latency_s"), r.get("error"))
        for r in records])
    conn.commit()
    n = conn.execute("SELECT COUNT(*) FROM query_log").fetchone()[0]
    conn.close()
    return n


def summary(records):
    lat = [r["latency_s"] for r in records if r.get("latency_s") is not None]
    return {
        "questions": len(records),
        "accuracy": round(100 * sum(bool(r.get("correct")) for r in records) / max(1, len(records)), 1),
        "error_rate": round(100 * sum(1 for r in records if r.get("error")) / max(1, len(records)), 1),
        "latency_p50_s": round(statistics.median(lat), 2) if lat else None,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--champion", required=True)
    ap.add_argument("--questions", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    qs = [json.loads(l) for l in open(a.questions)]
    results = {}
    with cf.ThreadPoolExecutor(8) as pool:
        for role, model in (("candidate", a.candidate), ("champion", a.champion)):
            recs = list(pool.map(lambda q: answer(model, q), qs))
            results[role] = {"model": model, **summary(recs), "records": recs}
    rows = log_queries(results["candidate"]["records"] + results["champion"]["records"], ask.DB)
    c, ch = results["candidate"], results["champion"]
    out = {
        "candidate": {k: v for k, v in c.items() if k != "records"},
        "champion": {k: v for k, v in ch.items() if k != "records"},
        # A safety check, not a contest: Model Scout's 300-question held-out test decides which model is
        # better. Here the candidate must work in the real app: few errors, and no clear regression
        # (at most 2 questions in 20, i.e. 10 points, below the champion).
        "passed": c["error_rate"] <= 5 and c["accuracy"] >= ch["accuracy"] - 10,
        "query_log_rows_on_branch": rows,
    }
    json.dump(out, open(a.out, "w"), indent=2)
    print(json.dumps(out))


if __name__ == "__main__":
    main()
