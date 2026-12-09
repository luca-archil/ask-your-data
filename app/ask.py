#!/usr/bin/env python3
"""Ask-Your-Data: plain-English questions -> SQL -> rows, using the champion open model.

    python3 ask.py "Which store had the highest revenue in 2025?"

The model comes from config/model.json. By default that file is read from the repo's main
branch on GitHub, so merging a Model Scout PR switches the app's model with no redeploy.
The database is the SQLite file on the Archil disk, opened read-only.

Environment:
  ASK_DB           SQLite file (default /mnt/archil/data/app/app.db)
  ASK_CONFIG_URL   where to read config/model.json (default: GitHub raw, main branch)
  ASK_CONFIG_FILE  read this local file instead
  HF_TOKEN         Hugging Face token. Not needed inside an Archil sandbox whose egress policy adds it.
"""
import json
import os
import re
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB = os.environ.get("ASK_DB", "/mnt/archil/data/app/app.db")
CONFIG_URL = os.environ.get("ASK_CONFIG_URL", "https://raw.githubusercontent.com/luca-archil/ask-your-data/main/config/model.json")
ROUTER = "https://router.huggingface.co/v1/chat/completions"
PROMPT = (HERE / "prompt.txt").read_text()
MAX_ROWS = 200
_config_cache = {"at": 0, "value": None}


def config():
    """The champion model. Cached for 20 s, so a merged PR shows up within seconds."""
    local = os.environ.get("ASK_CONFIG_FILE")
    if local:
        return json.loads(Path(local).read_text())
    if time.time() - _config_cache["at"] > 20 or not _config_cache["value"]:
        try:
            with urllib.request.urlopen(f"{CONFIG_URL}?t={int(time.time())}", timeout=10) as r:
                _config_cache.update(at=time.time(), value=json.load(r))
        except Exception:
            if not _config_cache["value"]:
                _config_cache["value"] = json.loads((HERE.parent / "config" / "model.json").read_text())
    return _config_cache["value"]


def schema(db_path=DB):
    side = Path(db_path).with_name("schema.sql")
    if side.exists():
        return side.read_text()
    conn = sqlite3.connect(f"file:{db_path}?mode=ro&immutable=1", uri=True)
    rows = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND sql IS NOT NULL").fetchall()
    conn.close()
    return ";\n".join(r[0] for r in rows) + ";\n"


def generate_sql(question, model, hint=""):
    prompt = PROMPT.format(schema=schema(), question=question, hint=f"Hint: {hint}\n" if hint else "")
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0, "max_tokens": 4096}
    token = os.environ.get("HF_TOKEN") or "brokered-by-archil-egress"
    req = urllib.request.Request(ROUTER, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=180) as r:
        data = json.load(r)
    text = re.sub(r"<think>.*?</think>", "", data["choices"][0]["message"].get("content") or "", flags=re.S)
    blocks = re.findall(r"```(?:sql|sqlite)?\s*(.*?)```", text, re.S | re.I)
    sql = (blocks[-1] if blocks else text).strip().rstrip(";").strip()
    return sql, time.monotonic() - t0, data.get("usage") or {}


def run_sql(sql, db_path=DB, timeout_s=20):
    conn = sqlite3.connect(f"file:{db_path}?mode=ro&immutable=1", uri=True)
    deadline = time.monotonic() + timeout_s
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 20000)
    try:
        cur = conn.execute(sql)
        cols = [d[0] for d in cur.description or []]
        return cols, cur.fetchmany(MAX_ROWS)
    finally:
        conn.close()


def ask(question, model=None):
    cfg = config()
    model = model or cfg["model"]
    out = {"question": question, "model": model, "promoted_on": cfg.get("promoted_on")}
    try:
        sql, latency, usage = generate_sql(question, model)
        out.update(sql=sql, latency_s=round(latency, 2), usage=usage)
        cols, rows = run_sql(sql)
        out.update(columns=cols, rows=rows)
    except Exception as e:
        out["error"] = str(e)[:500]
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    print(json.dumps(ask(" ".join(sys.argv[1:])), indent=2, default=str))
