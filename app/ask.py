#!/usr/bin/env python3
"""Ask-Your-Data: plain-English questions -> SQL -> rows, using the champion open model.

    python3 ask.py "Which store had the highest revenue in 2025?"

The model comes from config/model.json. By default that file is read from the repo's main
branch on GitHub, so merging a Model Scout PR switches the app's model with no redeploy.
The database is the SQLite file on the Archil disk, opened read-only.

Environment:
  ASK_DB           SQLite file (default /mnt/archil/data/app/app.db)
  ASK_CONFIG_URL   where to read config/model.json (default: GitHub contents API, main branch)
  ASK_CONFIG_FILE  read this local file instead
  HF_TOKEN         Hugging Face token. Not needed inside an Archil sandbox whose egress policy adds it.
"""
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB = os.environ.get("ASK_DB", "/mnt/archil/data/app/app.db")
CONFIG_URL = os.environ.get("ASK_CONFIG_URL", "https://api.github.com/repos/luca-archil/ask-your-data/contents/config/{name}?ref=main")
ROUTER = "https://router.huggingface.co/v1/chat/completions"
PROMPT = (HERE / "prompt.txt").read_text()
MAX_ROWS = 200
_config_caches = {}


def config(name="model.json"):
    """The champion model, re-checked every 10 s, so a merged PR shows up within seconds.

    Uses the GitHub contents API with an ETag (raw.githubusercontent.com caches for minutes;
    a 304 from the API doesn't count against the rate limit)."""
    local = os.environ.get("ASK_CONFIG_FILE") if name == "model.json" else None
    if local:
        return json.loads(Path(local).read_text())
    _config_cache = _config_caches.setdefault(name, {"at": 0, "value": None})
    url = CONFIG_URL.format(name=name)
    if time.time() - _config_cache["at"] > 10 or not _config_cache["value"]:
        headers = {"Accept": "application/vnd.github.raw+json", "User-Agent": "ask-your-data"}
        if _config_cache.get("etag"):
            headers["If-None-Match"] = _config_cache["etag"]
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=10) as r:
                _config_cache.update(value=json.load(r), etag=r.headers.get("ETag"))
        except urllib.error.HTTPError as e:
            if e.code != 304 and not _config_cache["value"]:
                raise RuntimeError(f"can't read config from {url}: HTTP {e.code}")
        except Exception as e:
            fallback = HERE.parent / "config" / name
            if not _config_cache["value"]:
                if not fallback.exists():
                    raise RuntimeError(f"can't read config from {url} ({e}) and no {fallback}")
                _config_cache["value"] = json.loads(fallback.read_text())
        _config_cache["at"] = time.time()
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
    """The SQL for a question. Retries once if a reasoning model ends with an empty answer."""
    sql, latency, usage = _generate_once(question, model, hint)
    if not sql:
        sql, latency2, usage = _generate_once(question, model, hint)
        latency += latency2
    return sql, latency, usage


def _generate_once(question, model, hint=""):
    prompt = PROMPT.format(schema=schema(), question=question, hint=f"Hint: {hint}\n" if hint else "")
    # Same answer budget as Model Scout's eval (eval_version 2), so the app sees what the eval measured.
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0, "max_tokens": 16384}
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
