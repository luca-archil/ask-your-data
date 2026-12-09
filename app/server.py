#!/usr/bin/env python3
"""Ask-Your-Data web page: a question box, the generated SQL, the rows, and the current champion.

    python3 server.py [--port 8080]
"""
import argparse
import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import ask

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Ask-Your-Data</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
 body{{font:16px/1.5 system-ui,sans-serif;max-width:860px;margin:40px auto;padding:0 20px;color:#111}}
 h1{{font-size:28px;margin:0}} .sub{{color:#555;margin:4px 0 24px}}
 form{{display:flex;gap:8px}} input{{flex:1;font:inherit;padding:10px 12px;border:1px solid #bbb;border-radius:8px}}
 button{{font:inherit;padding:10px 16px;border:0;border-radius:8px;background:#111;color:#fff;cursor:pointer}}
 pre{{background:#f4f4f5;padding:12px;border-radius:8px;overflow:auto;white-space:pre-wrap}}
 table{{border-collapse:collapse;margin-top:8px}} td,th{{border:1px solid #ddd;padding:4px 8px;text-align:left}}
 .err{{color:#b91c1c}} code{{background:#f4f4f5;padding:1px 4px;border-radius:4px}}
</style></head><body>
<h1>Ask-Your-Data</h1>
<p class="sub">Spoke &amp; Chain bike shops · model <code>{model}</code> · promoted {promoted}</p>
<form method="get"><input name="q" value="{q}" placeholder="e.g. Which store had the highest revenue in 2025?" autofocus>
<button>Ask</button></form>{result}</body></html>"""


def render_result(r):
    if not r:
        return ""
    parts = [f"<h3>SQL</h3><pre>{html.escape(r.get('sql') or '')}</pre>"]
    if r.get("error"):
        parts.append(f"<p class='err'>{html.escape(r['error'])}</p>")
    if r.get("columns"):
        head = "".join(f"<th>{html.escape(str(c))}</th>" for c in r["columns"])
        body = "".join("<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in row) + "</tr>" for row in r["rows"])
        parts.append(f"<h3>Rows</h3><table><tr>{head}</tr>{body}</table>")
    if r.get("latency_s") is not None:
        parts.append(f"<p class='sub'>{r['latency_s']} s</p>")
    return "".join(parts)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        q = (parse_qs(url.query).get("q") or [""])[0].strip()
        if url.path == "/api/ask":
            body = json.dumps(ask.ask(q) if q else {"error": "missing q"}, default=str).encode()
            ctype = "application/json"
        elif url.path == "/api/config":
            body, ctype = json.dumps(ask.config()).encode(), "application/json"
        else:
            cfg = ask.config()
            result = render_result(ask.ask(q)) if q else ""
            body = PAGE.format(model=html.escape(cfg["model"]), promoted=html.escape(str(cfg.get("promoted_on") or "—")),
                               q=html.escape(q), result=result).encode()
            ctype = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8080)
    a = ap.parse_args()
    print(f"Ask-Your-Data on http://0.0.0.0:{a.port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", a.port), Handler).serve_forever()
