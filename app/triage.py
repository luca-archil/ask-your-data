#!/usr/bin/env python3
"""Ticket Triage: route a customer message to one of 77 banking intents, using the champion model.

    python3 triage.py "I still haven't received my new card"

The model comes from config/triage_model.json on the repo's main branch (merging a Model Scout PR
switches it). Routed tickets are logged to the `triage_log` table of the app's SQLite database.
Same environment as ask.py (ASK_DB, HF_TOKEN).
"""
import json
import re
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path

import ask

HERE = Path(__file__).resolve().parent
PROMPT = (HERE / "triage_prompt.txt").read_text()
LABELS = json.loads((HERE / "triage_labels.json").read_text())


def norm(x):
    return re.sub(r"[\s-]+", "_", str(x).strip().strip("`*\"' .:")).lower()


NORMED = {norm(l): l for l in LABELS}


def parse(text):
    """The intent in a model's answer (same rule as Model Scout's scorer), or None."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    last = norm(text.splitlines()[-1]) if text else ""
    if last in NORMED:
        return NORMED[last]
    found = [l for l in NORMED if re.search(rf"\b{re.escape(l)}\b", text.lower().replace(" ", "_"))]
    return NORMED[found[0]] if len(found) == 1 else None


def classify(text, model):
    """Returns (intent or None, latency_s). Retries once on an empty answer."""
    import os
    body = {"model": model, "messages": [{"role": "user", "content": PROMPT.format(labels="\n".join(LABELS), text=text)}],
            "temperature": 0, "max_tokens": 16384}
    token = os.environ.get("HF_TOKEN") or "brokered-by-archil-egress"
    latency = 0.0
    for _ in range(2):
        req = urllib.request.Request(ask.ROUTER, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
        t0 = time.monotonic()
        with urllib.request.urlopen(req, timeout=180) as r:
            data = json.load(r)
        latency += time.monotonic() - t0
        content = data["choices"][0]["message"].get("content") or ""
        if content.strip():
            return parse(content), latency
    return None, latency


def log(rows, db_path=ask.DB):
    """The app's own writes: one row per routed ticket."""
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE IF NOT EXISTS triage_log (at TEXT, model TEXT, ticket_id TEXT, text TEXT, intent TEXT, latency_s REAL, error TEXT)")
    conn.executemany("INSERT INTO triage_log VALUES (?,?,?,?,?,?,?)", rows)
    conn.commit()
    n = conn.execute("SELECT COUNT(*) FROM triage_log").fetchone()[0]
    conn.close()
    return n


def route(text, model=None):
    cfg = ask.config("triage_model.json")
    model = model or cfg["model"]
    out = {"text": text, "model": model, "promoted_on": cfg.get("promoted_on")}
    try:
        intent, latency = classify(text, model)
        out.update(intent=intent, latency_s=round(latency, 2))
    except Exception as e:
        out["error"] = str(e)[:500]
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    print(json.dumps(route(" ".join(sys.argv[1:])), indent=2))
