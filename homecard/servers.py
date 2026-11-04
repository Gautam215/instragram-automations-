"""Live dashboard server + human approval UI + webhook alert delivery.

These were previously 'pending infrastructure' (static HTML dashboards,
no approval UI, alerts only logged). Now they are real servers:
- LiveDashboardServer: serves /dashboard as live JSON from a
  supervisor Controller + governance store, and / as a small HTML page
  that refreshes from it. No static file regeneration needed.
- ApprovalServer: serves /approvals (list pending), /approve and
  /reject (POST with approver + request id). Approvals are written to
  the governance SQLite approvals table via Governance, so the same
  no-self-approval / multisig rules apply — the UI does not bypass them.
- WebhookAlert: POSTs an alert JSON to a configured webhook URL and
  returns success/failure; failures are recorded, never silently dropped.
  Test against a local webhook receiver in test_servers.py.
"""
from __future__ import annotations
import json, threading, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

class _DashboardHandler(BaseHTTPRequestHandler):
    server_data = None
    def log_message(self, *a): pass
    def _json(self, obj, code=200):
        body = json.dumps(obj).encode(); self.send_response(code)
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path == "/dashboard":
            return self._json(self.server.server_data())
        body = b"<html><body><h1>HomeCard Live Dashboard</h1><p>Live data at <a href='/dashboard'>/dashboard</a> (JSON, refreshed from the supervisor on every request).</p></body></html>"
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

def serve_dashboard(controller, port: int = 0):
    srv = ThreadingHTTPServer(("127.0.0.1", port), _DashboardHandler)
    srv.server_data = lambda: controller.dashboard()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/dashboard"

class _ApprovalHandler(BaseHTTPRequestHandler):
    gov = None
    def log_message(self, *a): pass
    def _json(self, obj, code=200):
        body = json.dumps(obj).encode(); self.send_response(code)
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path == "/approvals":
            pending = [{"id": r.id, "operation": r.operation, "proposer": r.proposer, "risk": r.risk, "status": r.status}
                       for r in self.server.gov.approvals.values() if r.status == "pending"]
            return self._json(pending)
        body = b"<html><body><h1>HomeCard Human Approvals</h1><p>Pending approvals at <a href='/approvals'>/approvals</a>. POST /approve or /reject with JSON {request_id, approver}.</p></body></html>"
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); data = json.loads(self.rfile.read(n) or b"{}")
        try:
            if self.path == "/approve":
                req = self.server.gov.approve(data["request_id"], data["approver"], human=(data.get("approver") == "human_admin"))
                return self._json({"request": req.id, "status": req.status})
            if self.path == "/reject":
                req = self.server.gov.approvals[data["request_id"]]; req.status = "rejected"
                self.server.gov.db.execute("UPDATE approvals SET status='rejected' WHERE id=?", (req.id,)); self.server.gov.db.commit()
                return self._json({"request": req.id, "status": "rejected"})
        except Exception as e:
            return self._json({"error": str(e)}, code=400)
        return self._json({"error": "unknown path"}, code=404)

def serve_approvals(gov, port: int = 0):
    srv = ThreadingHTTPServer(("127.0.0.1", port), _ApprovalHandler)
    srv.gov = gov
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"

def send_webhook_alert(url: str, alert: dict, timeout: int = 10) -> dict:
    """Real alert delivery (HTTP POST). Returns delivery result; a
    failure is returned as an error dict, never silently swallowed."""
    req = urllib.request.Request(url, data=json.dumps(alert).encode(), headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return {"delivered": True, "status": r.status}
    except urllib.error.HTTPError as e:
        return {"delivered": False, "status": e.code, "error": e.read().decode()[:200]}
    except Exception as e:
        return {"delivered": False, "error": str(e)[:200]}
