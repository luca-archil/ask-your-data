#!/usr/bin/env python3
"""Branch trial for Ticket Triage: route the shadow messages with the candidate and the champion.

Model Scout runs this in a sandbox whose /mnt/archil is a *branch* of the disk. Every routed
ticket is logged to `triage_log` in app.db, as the live app would; those writes stay on the branch.

    python3 triage_trial.py --candidate ORG/MODEL --champion ORG/MODEL --questions FILE --out FILE
"""
import argparse
import concurrent.futures as cf
import json
import statistics
import time

import ask
import triage


def answer(model, q):
    rec = {"id": q["id"], "model": model, "text": q["text"]}
    try:
        intent, latency = triage.classify(q["text"], model)
        rec.update(intent=intent, latency_s=round(latency, 3), correct=intent is not None and triage.norm(intent) == triage.norm(q["label"]))
        if intent is None:
            rec["error"] = "no valid intent"
    except Exception as e:
        rec.update(correct=False, error=str(e)[:300])
    return rec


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
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rows = triage.log([(now, r["model"], r["id"], r["text"], r.get("intent"), r.get("latency_s"), r.get("error"))
                       for role in ("candidate", "champion") for r in results[role]["records"]], ask.DB)
    c, ch = results["candidate"], results["champion"]
    out = {
        "candidate": {k: v for k, v in c.items() if k != "records"},
        "champion": {k: v for k, v in ch.items() if k != "records"},
        # A safety check, not a contest (same rule as Ask-Your-Data): few errors, no clear regression.
        "passed": c["error_rate"] <= 5 and c["accuracy"] >= ch["accuracy"] - 10,
        "query_log_rows_on_branch": rows,
    }
    json.dump(out, open(a.out, "w"), indent=2)
    print(json.dumps(out))


if __name__ == "__main__":
    main()
