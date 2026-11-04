"""Live dashboard + approval UI + webhook alert tests.
Run: .venv/bin/python homecard/test_servers.py
All servers are localhost-only, temp files only."""
from __future__ import annotations
import json, sys, tempfile, threading, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from homecard.core import Agent, AuditLog
from homecard.supervisor import Controller, TamperEvidentLog
from homecard.governance import Governance
from homecard.servers import serve_dashboard, serve_approvals, send_webhook_alert

PASSED = FAILED = 0
def check(name, cond):
    global PASSED, FAILED
    if cond: PASSED += 1; print(f"  PASS {name}")
    else: FAILED += 1; print(f"  FAIL {name}")
def get(url):
    with urllib.request.urlopen(url, timeout=5) as r: return json.loads(r.read())
def post(url, data):
    req = urllib.request.Request(url, data=json.dumps(data).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=5) as r: return json.loads(r.read())

def main():
    d = Path(tempfile.mkdtemp())
    ctl = Controller("test", d / "ctl.db", TamperEvidentLog(d / "audit.jsonl"))
    ctl.provision(Agent("bot_a", "A", "victor", "bot", ["read"]))
    srv, url = serve_dashboard(ctl)
    data = get(url)
    check("live dashboard serves current controller state", data["total_agents"] == 1 and data["controller"] == "test")
    srv.shutdown()

    gov = Governance(d / "gov.db", d / "gov_audit.jsonl")
    for bid in ("anna.recovery", "anna.manager", "secops.monitor"):
        gov.register_bot(Agent(bid, bid, "anna", "bot", ["read"]))
    req = gov.request_approval("task_reassign", "anna.recovery", "task1")
    srv2, base = serve_approvals(gov)
    pending = get(base + "/approvals")
    check("approval UI lists pending request", any(p["id"] == req.id for p in pending))
    out = post(base + "/approve", {"request_id": req.id, "approver": "anna.manager"})
    check("approval UI approve works via governance rules", out["status"] == "pending")  # high risk needs 2 approvals
    out2 = post(base + "/approve", {"request_id": req.id, "approver": "secops.monitor"})
    check("second independent approval approves via UI", out2["status"] == "approved")
    srv2.shutdown()

    received = []
    class Hook(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0)); received.append(json.loads(self.rfile.read(n)))
            body = b"{}"; self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    hook = ThreadingHTTPServer(("127.0.0.1", 0), Hook); threading.Thread(target=hook.serve_forever, daemon=True).start()
    res = send_webhook_alert(f"http://127.0.0.1:{hook.server_address[1]}/alert", {"severity": "high", "message": "test alert"})
    check("webhook alert actually delivered", res["delivered"] is True and received and received[0]["message"] == "test alert")
    bad = send_webhook_alert("http://127.0.0.1:1/alert", {"message": "x"})
    check("webhook failure reported, not silently dropped", bad["delivered"] is False and "error" in bad)
    hook.shutdown()

    print(f"\nRESULT: {PASSED} passed, {FAILED} failed")
    return 1 if FAILED else 0

if __name__ == "__main__":
    raise SystemExit(main())
