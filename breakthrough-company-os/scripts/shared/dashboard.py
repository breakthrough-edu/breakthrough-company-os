#!/usr/bin/env python3
"""dashboard.py: one page that shows every machine, green running, grey idle, red stopped. Read only.

Started in the person's own Terminal, served on 127.0.0.1 only, stopped with Ctrl-C; nothing is
installed and nothing runs when no page is open. The page asks for the machines' status every 30
seconds while it is open, and only then does this program read them: this Mac's machines through
local_status.py, and, from a maintenance folder (`./maint dashboard`), each company computer through
SSH `bcos-fixed status --json`, the Super Admin's own read-only door. It never asks Lark, never
opens a key or a login, and changes nothing.

    python3 dashboard.py [--port 8770]          this Mac's machines (a Mac with machines and no maintenance folder)
    ./maint dashboard [--port 8770]             this Mac's machines and every company computer in the folder

Green: running. Grey: idle, a scheduled machine between runs (its last good run and when it is next
due), or paused. Red: failed, overdue or down, with its reason and its last activity.

EXIT 0 stopped with Ctrl-C · 2 the port is taken
"""
import argparse
import http.server
import json
import os
import socketserver
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 8770
CACHE_SECONDS = 15  # two pages open at once read the machines once, not twice

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Machines</title>
<style>
:root { --ok: #1f7a3a; --idle: #6b7280; --bad: #b42318; --bg: #fafafa; --fg: #111827; --card: #ffffff; --line: #e5e7eb; }
@media (prefers-color-scheme: dark) { :root { --bg: #111318; --fg: #e5e7eb; --card: #1a1d24; --line: #2a2f3a; --idle: #9ca3af; } }
body { margin: 0; padding: 16px; background: var(--bg); color: var(--fg); font: 14px/1.45 -apple-system, system-ui, sans-serif; }
h1 { font-size: 18px; margin: 0 0 4px; } .when { color: var(--idle); margin-bottom: 16px; }
section { background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 12px 14px; margin-bottom: 14px; }
h2 { font-size: 15px; margin: 0 0 8px; } .note { color: var(--idle); margin: 4px 0; }
.row { display: flex; gap: 10px; padding: 6px 0; border-top: 1px solid var(--line); align-items: baseline; flex-wrap: wrap; }
.dot { width: 10px; height: 10px; border-radius: 50%; flex: none; align-self: center; }
.running .dot { background: var(--ok); } .idle .dot, .paused .dot { background: var(--idle); } .failed .dot { background: var(--bad); }
.name { font-weight: 600; min-width: 180px; } .words { flex: 1; min-width: 200px; } .failed .words { color: var(--bad); }
.small { color: var(--idle); font-size: 12px; width: 100%; padding-left: 20px; }
</style></head><body>
<h1>Machines</h1><div class="when" id="when">reading...</div><div id="all"></div>
<script>
function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
function row(state, name, words, small) {
  var r = el("div", "row " + state); r.appendChild(el("span", "dot")); r.appendChild(el("span", "name", name));
  r.appendChild(el("span", "words", words)); if (small) r.appendChild(el("span", "small", small)); return r;
}
function show(data) {
  var all = document.getElementById("all"); all.textContent = "";
  document.getElementById("when").textContent = "Read at " + new Date().toLocaleTimeString() + "; again every 30 seconds while this page is open.";
  data.forEach(function (c) {
    var s = el("section"); s.appendChild(el("h2", null, c.computer || "a computer"));
    if (c.error) { s.appendChild(row("failed", "not reached", c.error)); all.appendChild(s); return; }
    (c.machines || []).forEach(function (m) {
      var bits = [];
      if (m.last_good) bits.push("last good run " + m.last_good);
      if (m.next_due) bits.push("next due " + m.next_due);
      if (m.state === "failed" && m.last_activity) bits.push("last activity: " + m.last_activity);
      s.appendChild(row(m.state || "failed", m.name + (m.kind ? " (" + m.kind + ")" : ""), m.words || "", bits.join("; ")));
    });
    if (!(c.machines || []).length) s.appendChild(el("p", "note", "No machines here."));
    if (c.heartbeat) {
      var hb = c.heartbeat;
      s.appendChild(row(hb.stale ? "failed" : "running", "heartbeat", hb.stale ? "STALE: the last beat was " + hb.at : "beating, last at " + hb.at,
                        hb.lark_error ? "Lark: " + hb.lark_error : ""));
    }
    if (c.acceptance && c.acceptance.line) s.appendChild(el("p", "note", c.acceptance.line));
    all.appendChild(s);
  });
}
function read() {
  fetch("/status").then(function (r) { return r.json(); }).then(show).catch(function () {
    document.getElementById("when").textContent = "The dashboard program is not answering: start it again in Terminal.";
  });
}
read(); setInterval(read, 30000);
</script></body></html>
"""


def this_mac(agents=None):
    """This Mac's machines, through local_status.py."""
    sys.path.insert(0, HERE)
    import local_status
    if not os.path.isfile(os.path.join(local_status.FIXED, "bcos_common.py")):
        return {"computer": "this Mac", "machines": [], "error": local_status.NOT_INSTALLED}
    return {"computer": "this Mac",
            "machines": local_status.read_all(agents or os.path.expanduser("~/Library/LaunchAgents"), sys.executable)}


class Reader:
    """Reads every source when a page asks, at most once every CACHE_SECONDS."""

    def __init__(self, sources):
        self.sources, self.at, self.data, self.lock = sources, 0.0, None, threading.Lock()

    def read(self):
        with self.lock:
            if self.data is None or time.time() - self.at >= CACHE_SECONDS:
                out = []
                for src in self.sources:
                    try:
                        out.append(src())
                    except Exception as exc:  # one computer not answering never hides the others
                        out.append({"computer": getattr(src, "name", "a computer"), "error": "could not be read (%s)" % exc.__class__.__name__})
                self.data, self.at = out, time.time()
            return self.data


def server(reader, port):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.split("?")[0] == "/status":
                body, kind = json.dumps(reader.read(), ensure_ascii=False).encode("utf-8"), "application/json"
            elif self.path.split("?")[0] in ("/", "/index.html"):
                body, kind = PAGE.encode("utf-8"), "text/html; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    return Server(("127.0.0.1", port), Handler)


def serve(sources, port):
    try:
        httpd = server(Reader(sources), port)
    except OSError as exc:
        print("FAILED: port %d on 127.0.0.1 could not be opened (%s)." % (port, exc.strerror or exc.__class__.__name__))
        print("Next: another dashboard may be open already; or start it with --port <another number>.")
        return 2
    print("DASHBOARD: http://127.0.0.1:%d (only this Mac can open it). Ctrl-C stops it." % httpd.server_address[1])
    sys.stdout.flush()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    print("Stopped.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="One page with every machine on this Mac. Read only; Ctrl-C stops it.")
    ap.add_argument("--port", type=int, default=PORT, help="the port on 127.0.0.1 (default %d)" % PORT)
    ap.add_argument("--agents-dir", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    return serve([lambda: this_mac(a.agents_dir)], a.port)


if __name__ == "__main__":
    sys.exit(main())
