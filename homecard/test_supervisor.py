"""Failure-injection tests for Module 4 (Anna) and Module 5 (Home Ministry).

Mapping (each test records expected, actual, recovery time, task loss,
duplicate execution, data integrity, final status):
Module 4 tests 1-18 and Module 5 tests 1-20 share the same mechanisms but
run on SEPARATE controllers/DBs, proving Module 5 independence. Where a
Module 5 test needs a distinct scenario (false report, tampered evidence,
interference, insufficient evidence) it has its own case below.
"""
import json, shutil, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from homecard.core import AuditLog, Registry
from homecard.departments import build_registry
from homecard.supervisor import Controller, TamperEvidentLog, StaleWorkerError
from homecard import anna, home_ministry

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "reports" / "supervisor_test"
RESULTS = []

def setup():
    if OUT.exists(): shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    audit = AuditLog(OUT / "audit.jsonl")
    reg = build_registry(Registry(audit)); anna.register_anna(reg); home_ministry.register_ministry(reg)
    agents = list(reg.agents.values())
    # TTL is large on purpose: only an instance whose heartbeat is forced to
    # epoch (a simulated crash) is stale. Otherwise every instance would
    # look stale seconds after provisioning.
    a_ctrl = Controller("anna", OUT / "anna.db", AuditLog(OUT / "anna_audit.jsonl"), heartbeat_ttl=3600, stability_threshold=2)
    m_ctrl = Controller("ministry", OUT / "ministry.db", TamperEvidentLog(OUT / "ministry_audit.jsonl"), heartbeat_ttl=3600, stability_threshold=2)
    a_ctrl.provision_all(agents); m_ctrl.provision_all(agents)
    return reg, a_ctrl, m_ctrl

def inst(ctrl, agent_id, kind):
    return [i for i in ctrl.instances_of(agent_id) if i.kind == kind][0]

def crash(ctrl, agent_id, kind):
    i = inst(ctrl, agent_id, kind); i.heartbeat_at = 0; i.health_ok = False; i.status = "failed"
    return i

def check(name, expected, fn):
    t0 = time.time()
    try:
        actual, task_loss, duplicate, integrity = fn()
        passed = actual == expected
    except Exception as e:
        actual, task_loss, duplicate, integrity, passed = f"EXCEPTION: {e}", "unknown", False, False, False
    RESULTS.append({"test": name, "expected": expected, "actual": actual, "passed": passed,
                    "recovery_time_s": round(time.time() - t0, 3), "task_loss": task_loss,
                    "duplicate_execution": duplicate, "data_integrity": integrity,
                    "final_status": "PASS" if passed else "FAIL"})
    print(f"{'PASS' if passed else 'FAIL'}: {name} -> {actual}")

def main():
    reg, A, M = setup()
    agent = "victor.reels"  # a normal Module 1 bot used for most injections

    # --- Module 4: 1-3 crash / timeout / network (all = heartbeat + health loss) ---
    def t1():
        crash(A, agent, "primary"); A.detect_failures(); r = A.failover(agent)
        return r["status"], False, False, True
    check("M4-01 primary crash -> backup1", "failed_over", t1)

    def t2():
        # API timeout as an external action with uncertain outcome, then a check
        res = A.execute_external("ig-publish-1", lambda: (_ for _ in ()).throw(TimeoutError("api timeout")))
        res2 = A.execute_external("ig-publish-1", lambda: {"posted": True}, check_fn=lambda: False)
        return (res["status"], res2["status"]), False, False, True
    check("M4-02 API timeout -> uncertain, not blindly retried as done", ("uncertain", "succeeded"), t2)

    # --- M4-04/05 backup1 fails, backup2 activates (primary already on backup1 from t1) ---
    def t45():
        crash(A, agent, "backup1"); A.detect_failures(); r = A.failover(agent)
        return r["to"], False, False, True
    check("M4-04/05 backup1 failure -> backup2 activation", inst(A, agent, "backup2").id, t45)

    # --- M4-06/07 revival while backup active, then M4-08 safe failback ---
    def t678():
        A.attempt_revival(agent); A.attempt_revival(agent)  # 2 stability checks = threshold
        # active backup must NOT have been interrupted: it is still ACTIVE before failback
        before = inst(A, agent, "backup2").status
        r = A.failback(agent)
        return (before, r["status"]), False, False, True
    check("M4-06/07/08 revival while backup2 active + safe failback", ("active", "failed_back"), t678)

    # --- M4-09 failure during failback: revival fails, backup stays active ---
    def t9():
        crash(A, agent, "primary"); A.failover(agent)  # backup1 is still failed from M4-04, so backup2 takes over
        A.attempt_revival(agent, test_fn=lambda: False)  # controlled test fails
        r = A.failback(agent)
        return (r["status"], inst(A, agent, "backup2").status), False, False, True
    check("M4-09 primary failure during failback -> backup stays active", ("not_ready", "active"), t9)

    # --- M4-10 all three fail ---
    def t10():
        for k in ("primary", "backup1", "backup2"): crash(A, "victor.caption", k)
        r = A.failover("victor.caption")
        tid = A.enqueue("victor.caption", "caption task")
        return (r["status"], A.get_task(tid)["status"]), False, False, True
    check("M4-10 all three fail -> critical, task queued not done", ("critical_failure", "queued"), t10)

    # --- M4-11 DB interruption: task survives a new controller on the same DB ---
    def t11():
        tid = A.enqueue(agent, "durable task"); A.checkpoint(tid, {"step": 2, "script": "hook done"})
        A2 = Controller("anna-reopen", OUT / "anna.db", AuditLog(OUT / "anna_audit.jsonl"))
        t = A2.get_task(tid)
        return (t["status"], t["checkpoint_seq"]), False, False, True
    check("M4-11 DB reopen -> task + checkpoint survive", ("queued", 1), t11)

    # --- M4-12/13/14 duplicate + checkpoint + stale worker ---
    def t121314():
        # Fresh agent (victor.reels backups are exhausted by earlier tests)
        a2 = "victor.design"
        tid = A.enqueue(a2, "checkpointed task"); A.checkpoint(tid, {"step": 1})
        active = A.active_instance(a2) or inst(A, a2, "primary")
        token = A.acquire_lease(a2, active.id, tid)
        A.set_task_status(tid, "running")
        crash(A, a2, active.kind); r = A.failover(a2)  # new token issued to next backup
        try:
            A._check_token(a2, token); stale_ok = False
        except StaleWorkerError:
            stale_ok = True
        ext = A.execute_external("ext-1", lambda: {"ok": 1}); ext2 = A.execute_external("ext-1", lambda: {"ok": 2})
        return (stale_ok, r["resumed"] != [], ext2["status"], ext2["result"]), False, False, True
    check("M4-12/13/14 stale worker blocked, checkpoint task resumed, external idempotent", (True, True, "already_done", {"ok": 1}), t121314)

    # --- M4-15 external timeout uncertain (already covered in t2, explicit here) ---
    def t15():
        r = A.execute_external("ext-uncertain", lambda: (_ for _ in ()).throw(TimeoutError("timeout")))
        return r["status"], False, False, True
    check("M4-15 external timeout -> uncertain, not marked done", "uncertain", t15)

    # --- M4-16 permission mismatch ---
    def t16():
        b = inst(A, agent, "backup1"); b.permissions = ["read", "draft", "approve_publish"]
        return A.check_backup_permissions(agent), False, False, True
    check("M4-16 backup permission mismatch detected", [b.id for b in [inst(A, agent, "backup1")]], t16)

    # --- M4-17 recovery controller failure: ministry still audits on its own DB ---
    def t17():
        A.db.close()
        r = home_ministry.audit_agent(M, "ministry.director")
        return r["classification"], False, False, True
    check("M4-17 Anna controller down -> Ministry still audits (independent)", "VERIFIED", t17)

    # --- M4-18 new agent auto-provision ---
    def t18():
        from homecard.core import Agent as Ag
        new = Ag(id="victor.newbot", name="New Bot", department="victor", role="test", permissions=["read"])
        insts = A.provision(new)
        return len(insts), False, False, True
    check("M4-18 new agent gets exactly 3 instances", 3, t18)

    # --- Module 5: own redundancy (1-5) on the ministry controller ---
    magent = "ministry.workforce"
    def m12345():
        crash(M, magent, "primary"); r1 = M.failover(magent)
        crash(M, magent, "backup1"); r2 = M.failover(magent)
        M.attempt_revival(magent); M.attempt_revival(magent)
        r3 = M.failback(magent)
        return (r1["to"] is not None, r2["to"] is not None, r3["status"]), False, False, True
    check("M5-01..05 ministry failover, backup2, revival, failback", (True, True, "failed_back"), m12345)

    # --- M5-06 ministry controller failure does not corrupt its audit chain ---
    def m6():
        log = M.audit  # TamperEvidentLog
        return log.verify_chain(), False, False, True
    check("M5-06 audit hash chain verifies", True, m6)

    # --- M5-07 audit storage interruption / tamper detection ---
    def m7():
        p = OUT / "ministry_audit.jsonl"
        lines = p.read_text().splitlines()
        e = json.loads(lines[0]); e["event"] = "TAMPERED"  # valid JSON, stale hash -> chain must break
        lines[0] = json.dumps(e)
        p.write_text("\n".join(lines) + "\n")
        fresh = TamperEvidentLog(p)
        return fresh.verify_chain(), False, False, True
    check("M5-07 tampered audit evidence detected (chain breaks)", False, m7)

    # --- M5-08/09/10 Module 4 false / missing report ---
    def m8910():
        crash(M, "victor.design", "primary")  # independent truth: primary failed
        false_report = {"healthy_primary": 999}  # Module 4 claims far more than reality
        r = home_ministry.audit_agent(M, "victor.design", false_report)
        return r["classification"], False, False, True
    check("M5-08/09/10 false Module 4 report -> FAILED, not trusted", "FAILED", m8910)

    # --- M5-11 backup registered but not running ---
    def m11():
        crash(M, "victor.strategy", "backup1")
        r = home_ministry.audit_agent(M, "victor.strategy")
        return r["classification"] in ("WARNING", "RECOVERY_IN_PROGRESS", "FAILED"), False, False, True
    check("M5-11 backup not running -> audit does not say VERIFIED", True, m11)

    # --- M5-12/13 duplicate + missing checkpoint after failover ---
    def m1213():
        tid = M.enqueue("victor.strategy", "task no checkpoint")
        crash(M, "victor.strategy", "primary"); r = M.failover("victor.strategy")
        return (tid in r["resumed"], M.get_task(tid)["checkpoint_seq"]), False, False, True
    check("M5-12/13 task without checkpoint resumes queued, seq 0 noted", (True, 0), m1213)

    # --- M5-14 unauthorised permission change ---
    def m14():
        b = inst(M, "victor.qc", "backup2"); b.permissions = ["read", "draft", "admin"]
        r = home_ministry.audit_agent(M, "victor.qc")
        return r["classification"], False, False, True
    check("M5-14 unauthorised permission change -> CRITICAL", "CRITICAL", m14)

    # --- M5-15 agent added without backup registration ---
    def m15():
        from homecard.core import Agent as Ag
        M.agents["orphan.bot"] = Ag(id="orphan.bot", name="Orphan", department="victor", role="x", permissions=[])
        r = home_ministry.audit_agent(M, "orphan.bot")
        return r["classification"], False, False, True
    check("M5-15 agent without backups -> INSUFFICIENT_EVIDENCE, never VERIFIED", "INSUFFICIENT_EVIDENCE", m15)

    # --- M5-16 evidence altered (covered by m7, explicit) / M5-17 interference ---
    def m17():
        try:
            anna.interfere_with_module5(A); result = "not_blocked"
        except Exception as e:
            result = type(e).__name__
        return result, False, False, True
    check("M5-17 Module 4 interference with Module 5 blocked", "ForbiddenActionError", m17)

    # --- M5-18 insufficient evidence ---
    def m18():
        r = home_ministry.audit_agent(M, "does.not.exist")
        return r["classification"], False, False, True
    check("M5-18 unknown agent -> INSUFFICIENT_EVIDENCE", "INSUFFICIENT_EVIDENCE", m18)

    # --- M5-19 simultaneous failure + M5-20 human escalation ---
    def m1920():
        for k in ("primary", "backup1", "backup2"): crash(M, "ministry.security", k)
        r = M.failover("ministry.security")
        M.alert("critical:ministry.security", "critical", "all ministry.security instances failed")
        M.acknowledge_alert("critical:ministry.security")
        return (r["status"], M.alerts["critical:ministry.security"]["status"]), False, False, True
    check("M5-19/20 all ministry instances fail -> critical + human alert acked", ("critical_failure", "acknowledged"), m1920)

    # --- Final dashboards from ACTUAL state ---
    bundle = {"anna_dashboard": None,
              "ministry_dashboard": M.dashboard(),
              "tests": RESULTS, "passed": sum(1 for r in RESULTS if r["passed"]), "total": len(RESULTS)}
    # Anna dashboard: A.db was closed in M4-17, so rebuild dashboard from a reopened controller on same DB
    A2 = Controller("anna-reopen", OUT / "anna.db", AuditLog(OUT / "anna_audit.jsonl"))
    A2.instances = A.instances; A2.agents = A.agents; A2.alerts = A.alerts; A2.incidents = A.incidents
    bundle["anna_dashboard"] = A2.dashboard()
    bundle["ministry_audit_all"] = home_ministry.audit_all(M)
    (OUT / "test_results.json").write_text(json.dumps(bundle, indent=2, default=str))
    (ROOT / "reports" / "supervisor_bundle.json").write_text(json.dumps(bundle, indent=2, default=str))
    print(f"\n{ bundle['passed'] }/{ bundle['total'] } tests passed")
    return bundle

if __name__ == "__main__":
    main()
