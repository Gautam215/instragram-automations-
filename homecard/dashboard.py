"""Generate dashboard HTML from ACTUAL runtime state (supervisor_bundle.json).
No invented numbers: every count comes from the controller/test bundle.
Filters are plain client-side selects over the rendered rows."""
import json, html
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def _rows(bundle, key):
    d = bundle[key]
    return "".join(
        f"<tr><td>{html.escape(str(k))}</td><td>{v}</td></tr>" for k, v in sorted(d.items()))

def render():
    bundle = json.loads((ROOT / "reports" / "supervisor_bundle.json").read_text())
    a, m = bundle["anna_dashboard"], bundle["ministry_dashboard"]
    tests = "".join(
        f"<tr><td>{html.escape(t['test'])}</td><td>{t['passed']}</td><td>{html.escape(str(t['actual']))}</td>"
        f"<td>{t['task_loss']}</td><td>{t['duplicate_execution']}</td><td>{t['data_integrity']}</td></tr>"
        for t in bundle["tests"])
    page = f"""<!doctype html><html><head><meta charset=utf-8><title>HomeCard Operational Dashboard — Anna</title></head>
<body><h1>HomeCard Operational Dashboard (Anna, Module 4)</h1>
<p>Generated from actual test/controller state in supervisor_bundle.json. Filters: use your browser find, or filter the test table by status below.</p>
<label>Test passed filter: <select onchange="document.querySelectorAll('#tests tr').forEach(r=>{{r.style.display=(this.value==='all'||r.cells[1].textContent===this.value)?'':'none'}})"><option value=all>all</option><option value=True>True</option><option value=False>False</option></select></label>
<h2>Counts</h2><table border=1><tr><th>Metric</th><th>Value</th></tr>
<tr><td>Total agents</td><td>{a['total_agents']}</td></tr><tr><td>Total instances</td><td>{a['total_instances']}</td></tr>
<tr><td>Healthy primaries</td><td>{a['healthy_primary']}</td></tr><tr><td>Active Backup 1</td><td>{a['active_backup1']}</td></tr>
<tr><td>Active Backup 2</td><td>{a['active_backup2']}</td></tr><tr><td>Failed</td><td>{a['failed']}</td></tr>
<tr><td>Recovering</td><td>{a['recovering']}</td></tr><tr><td>Open alerts</td><td>{a['open_alerts']}</td></tr><tr><td>Incidents</td><td>{a['incidents']}</td></tr></table>
<h2>Instance status</h2><table border=1>{_rows(bundle['anna_dashboard'], 'by_status')}</table>
<h2>Tasks (SQLite durable queue)</h2><table border=1>{_rows(bundle['anna_dashboard'], 'tasks')}</table>
<h2>Ministry controller (for comparison)</h2><p>Agents {m['total_agents']}, instances {m['total_instances']}, open alerts {m['open_alerts']}</p>
<h2>Failure-injection tests: {bundle['passed']}/{bundle['total']} passed</h2>
<table border=1 id=tests><tr><th>Test</th><th>Passed</th><th>Actual</th><th>Task loss</th><th>Duplicate</th><th>Integrity</th></tr>{tests}</table>
<p>Note: instances are in-process objects, not containers. See IMPLEMENTATION_PLAN_MODULES_4_5.md for pending infrastructure.</p></body></html>"""
    (ROOT / "reports" / "dashboard.html").write_text(page)
    audit = bundle["ministry_audit_all"]
    rows = "".join(
        f"<tr><td>{html.escape(k)}</td><td>{v['classification']}</td><td>{v['severity']}</td><td>{html.escape(v['reason'][:120])}</td></tr>"
        for k, v in audit["results"].items())
    page2 = f"""<!doctype html><html><head><meta charset=utf-8><title>HomeCard Supreme Audit Dashboard — Home Ministry</title></head>
<body><h1>Supreme Audit Dashboard (Home Ministry, Module 5)</h1>
<p>Independent of Module 4: separate controller, separate SQLite DB, hash-chained audit log. Coverage {audit['coverage_pct']}% of registered agents in the ministry controller.</p>
<h2>By classification</h2><table border=1>{_rows(audit, 'by_classification')}</table>
<h2>Agents</h2><table border=1><tr><th>Agent</th><th>Classification</th><th>Severity</th><th>Reason</th></tr>{rows}</table>
<p>INSUFFICIENT_EVIDENCE is never shown as VERIFIED. Module 4 does not set its own score.</p></body></html>"""
    (ROOT / "reports" / "audit_dashboard.html").write_text(page2)
    print("Wrote reports/dashboard.html and reports/audit_dashboard.html")

if __name__ == "__main__":
    render()
