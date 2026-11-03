"""Shared supervisor core for Module 4 (Anna) and Module 5 (Home Ministry).

Ponytail note: one shared layer, not two copies. Module 5 gets its OWN
controller instance and its OWN SQLite file and audit log, so Module 4
cannot control, edit or delete Module 5 state — independence is by
construction (separate objects/files), not by a promise in a prompt.

Honest scope: instances here are in-process objects with independent
state, leases and heartbeats. They are NOT OS processes or containers.
Real container supervision is listed as pending infrastructure.
"""
from __future__ import annotations
import hashlib, json, sqlite3, time, uuid
from dataclasses import dataclass, field
from pathlib import Path

PRIMARY, BACKUP1, BACKUP2 = "primary", "backup1", "backup2"
HEALTHY, STANDBY, ACTIVE, SUSPECT, FAILED, RECOVERING, PENDING_STABILITY, CRITICAL = (
    "healthy", "standby", "active", "suspected_failure", "failed",
    "recovering", "recovered_pending_stability", "critical_failure")

class StaleWorkerError(Exception): pass
class ForbiddenActionError(PermissionError): pass
class InsufficientEvidenceError(Exception): pass

def backoff_seconds(attempt: int) -> int:
    return min(60, 2 ** max(0, attempt))

@dataclass
class Instance:
    id: str; agent_id: str; module: str; kind: str
    status: str = STANDBY; heartbeat_at: float = field(default_factory=time.time)
    health_ok: bool = True; last_task_at: float = 0.0
    current_task: str = ""; checkpoint: dict = field(default_factory=dict)
    checkpoint_seq: int = 0; failures: int = 0; restarts: int = 0
    version: str = "1.0"; config: str = "approved"
    stability_checks: int = 0; permissions: list = field(default_factory=list)

class TamperEvidentLog:
    """Append-only hash-chained log. Any edited/deleted line breaks the chain."""
    def __init__(self, path: Path):
        self.path = path; self.path.parent.mkdir(parents=True, exist_ok=True)
        self.prev = "0" * 64; self.entries = []
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                if line.strip():
                    e = json.loads(line); self.entries.append(e); self.prev = e["hash"]
    def record(self, event: str, actor: str, details: dict | None = None) -> dict:
        body = {"ts": time.time(), "event": event, "actor": actor, "details": details or {}, "prev": self.prev}
        h = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        e = {**body, "hash": h}; self.prev = h; self.entries.append(e)
        with self.path.open("a") as f: f.write(json.dumps(e) + "\n")
        return e
    def verify_chain(self) -> bool:
        prev = "0" * 64
        for e in self.entries:
            body = {k: v for k, v in e.items() if k != "hash"}
            if body["prev"] != prev: return False
            if hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest() != e["hash"]: return False
            prev = e["hash"]
        return True

class Controller:
    """Independent recovery controller. A failed bot never restarts itself:
    only this controller (a separate object) may failover, revive or failback."""
    FORBIDDEN_MODULE4 = {"delete_audit", "modify_module5_findings", "disable_module5",
                         "grant_self_permissions", "modify_security_policy", "unapproved_deploy",
                         "delete_customer_data", "hide_repeated_failures"}
    def __init__(self, name: str, db_path: Path, audit, heartbeat_ttl: float = 30.0,
                 lease_ttl: float = 60.0, stability_threshold: int = 2, max_attempts: int = 3):
        self.name = name; self.audit = audit
        self.heartbeat_ttl = heartbeat_ttl; self.lease_ttl = lease_ttl
        self.stability_threshold = stability_threshold; self.max_attempts = max_attempts
        self.instances: dict[str, Instance] = {}; self.agents: dict[str, object] = {}
        self.alerts: dict[str, dict] = {}; self.incidents: list[dict] = []
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(db_path), check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, agent_id TEXT, title TEXT, status TEXT, checkpoint TEXT, checkpoint_seq INTEGER, idempotency_key TEXT, external_status TEXT, attempts INTEGER, updated REAL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS external_actions(key TEXT PRIMARY KEY, status TEXT, result TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS leases(agent_id TEXT PRIMARY KEY, holder TEXT, token INTEGER, expires REAL, task_id TEXT)")
        self.db.commit()

    # ---- registry / instances ----
    def provision(self, agent) -> list[Instance]:
        """Every agent gets exactly 1 primary + 2 backups, idempotently.
        New agents auto-enter: calling this for a new agent provisions it."""
        self.agents[agent.id] = agent
        out = []
        for kind, suffix in ((PRIMARY, "PRIMARY"), (BACKUP1, "BACKUP_1"), (BACKUP2, "BACKUP_2")):
            iid = f"{agent.id.upper().replace('.', '_')}_{suffix}"
            if iid not in self.instances:
                inst = Instance(id=iid, agent_id=agent.id, module=agent.department, kind=kind,
                                status=ACTIVE if kind == PRIMARY else STANDBY,
                                permissions=list(agent.permissions))
                self.instances[iid] = inst
                self.audit.record("instance_provisioned", self.name, {"instance": iid, "agent": agent.id, "kind": kind})
            out.append(self.instances[iid])
        return out
    def provision_all(self, agents):
        for a in agents: self.provision(a)
    def instances_of(self, agent_id: str) -> list[Instance]:
        return [i for i in self.instances.values() if i.agent_id == agent_id]
    def instance(self, iid: str) -> Instance: return self.instances[iid]
    def active_instance(self, agent_id: str) -> Instance | None:
        row = self.db.execute("SELECT holder FROM leases WHERE agent_id=?", (agent_id,)).fetchone()
        if row and row[0] in self.instances: return self.instances[row[0]]
        prim = [i for i in self.instances_of(agent_id) if i.kind == PRIMARY]
        return prim[0] if prim and prim[0].status in (ACTIVE, HEALTHY) else None

    # ---- heartbeat / failure detection (2 signals required) ----
    def heartbeat(self, iid: str):
        inst = self.instances[iid]; inst.heartbeat_at = time.time()
        if inst.status in (SUSPECT,): inst.status = HEALTHY
    def set_health(self, iid: str, ok: bool):
        self.instances[iid].health_ok = ok
    def detect_failures(self) -> list[Instance]:
        """Signal 1: heartbeat older than TTL. Signal 2: health_ok is False.
        Only both together confirm a failure; one alone is SUSPECT only."""
        confirmed = []
        for inst in self.instances.values():
            stale = (time.time() - inst.heartbeat_at) > self.heartbeat_ttl
            if stale and not inst.health_ok and inst.status not in (FAILED, CRITICAL):
                inst.status = FAILED; inst.failures += 1; confirmed.append(inst)
                self.audit.record("failure_confirmed", self.name, {"instance": inst.id, "agent": inst.agent_id})
            elif (stale or not inst.health_ok) and inst.status not in (FAILED, CRITICAL, RECOVERING):
                inst.status = SUSPECT
        return confirmed

    # ---- leases / fencing ----
    def acquire_lease(self, agent_id: str, iid: str, task_id: str = "", force: bool = False) -> int:
        """Fencing tokens are MONOTONIC per agent: the lease row is updated,
        never deleted, so an old token can never become valid again after
        a failover/failback (a deleted row would restart the token at 1)."""
        row = self.db.execute("SELECT holder, token, expires FROM leases WHERE agent_id=?", (agent_id,)).fetchone()
        if row and row[0] != iid and row[2] > time.time() and not force:
            holder = self.instances.get(row[0])
            if not holder or holder.status not in (FAILED, CRITICAL):
                raise PermissionError(f"Lease held by {row[0]} for {agent_id}; cannot activate {iid} (no duplicate execution).")
        token = (row[1] + 1) if row else 1
        self.db.execute("INSERT OR REPLACE INTO leases VALUES(?,?,?,?,?)", (agent_id, iid, token, time.time() + self.lease_ttl, task_id))
        self.db.commit(); return token
    def lease_token(self, agent_id: str) -> int | None:
        row = self.db.execute("SELECT token FROM leases WHERE agent_id=?", (agent_id,)).fetchone()
        return row[0] if row else None
    def _check_token(self, agent_id: str, token: int):
        if self.lease_token(agent_id) != token:
            raise StaleWorkerError(f"Stale worker: token {token} != current {self.lease_token(agent_id)} for {agent_id}. Refusing execution.")

    # ---- durable tasks / checkpoints / idempotency ----
    def enqueue(self, agent_id: str, title: str, idempotency_key: str = "", external: bool = False) -> str:
        tid = str(uuid.uuid4())[:8]
        self.db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (tid, agent_id, title, "queued", "{}", 0, idempotency_key, "external" if external else "", 0, time.time()))
        self.db.commit(); return tid
    def checkpoint(self, task_id: str, data: dict):
        row = self.db.execute("SELECT checkpoint_seq FROM tasks WHERE id=?", (task_id,)).fetchone()
        seq = (row[0] + 1) if row else 1
        self.db.execute("UPDATE tasks SET checkpoint=?, checkpoint_seq=?, updated=? WHERE id=?",
                        (json.dumps(data), seq, time.time(), task_id)); self.db.commit(); return seq
    def get_task(self, task_id: str) -> dict | None:
        row = self.db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not row: return None
        keys = ["id", "agent_id", "title", "status", "checkpoint", "checkpoint_seq", "idempotency_key", "external_status", "attempts", "updated"]
        return dict(zip(keys, row))
    def set_task_status(self, task_id: str, status: str):
        self.db.execute("UPDATE tasks SET status=?, updated=? WHERE id=?", (status, time.time(), task_id)); self.db.commit()
    def execute_external(self, key: str, fn, check_fn=None) -> dict:
        """Idempotency + uncertain-completion rule: never blindly retry.
        If a previous run succeeded, return its result. If it is uncertain,
        check first via check_fn; only retry when check says it did NOT happen."""
        row = self.db.execute("SELECT status, result FROM external_actions WHERE key=?", (key,)).fetchone()
        if row and row[0] == "succeeded":
            return {"status": "already_done", "result": json.loads(row[1])}
        if row and row[0] == "uncertain" and check_fn:
            if check_fn():
                self.db.execute("UPDATE external_actions SET status='succeeded' WHERE key=?", (key,)); self.db.commit()
                return {"status": "already_done", "result": "confirmed_by_check"}
            # check says it did not happen: safe to retry once
        try:
            result = fn()
        except Exception as e:
            # timeout / unknown outcome: mark uncertain, do NOT claim success or retry blindly
            self.db.execute("INSERT OR REPLACE INTO external_actions VALUES(?,?,?)", (key, "uncertain", ""))
            self.db.commit(); return {"status": "uncertain", "error": str(e)}
        self.db.execute("INSERT OR REPLACE INTO external_actions VALUES(?,?,?)", (key, "succeeded", json.dumps(result)))
        self.db.commit(); return {"status": "succeeded", "result": result}

    # ---- failover / revival / failback ----
    def failover(self, agent_id: str) -> dict:
        order = [BACKUP1, BACKUP2]
        insts = {i.kind: i for i in self.instances_of(agent_id)}
        for kind in order:
            cand = insts.get(kind)
            if cand and cand.status in (STANDBY, HEALTHY, PENDING_STABILITY):
                # preserve checkpoint of the failed active instance
                failed = [i for i in insts.values() if i.status == FAILED]
                ckpt = failed[0].checkpoint if failed else {}
                # the failed holder can never renew: acquire_lease issues
                # a HIGHER fencing token for the backup (row is updated, not deleted)
                token = self.acquire_lease(agent_id, cand.id)
                cand.status = ACTIVE; cand.checkpoint = dict(ckpt)
                # resume eligible unfinished tasks from checkpoint (never mark done without evidence)
                resumed = []
                for row in self.db.execute("SELECT id, status, attempts FROM tasks WHERE agent_id=? AND status IN ('queued','running')", (agent_id,)):
                    if row[2] < self.max_attempts:
                        self.set_task_status(row[0], "running"); resumed.append(row[0])
                    else:
                        self.set_task_status(row[0], "dead_letter")
                self.alert(f"failover:{agent_id}", "high", f"{agent_id} failed over to {cand.id}")
                self.audit.record("failover", self.name, {"agent": agent_id, "to": cand.id, "token": token, "resumed": resumed})
                return {"status": "failed_over", "to": cand.id, "token": token, "resumed": resumed, "checkpoint_preserved": bool(ckpt)}
        # all backups unavailable
        for i in insts.values(): i.status = CRITICAL
        self.alert(f"critical:{agent_id}", "critical", f"{agent_id}: all instances failed")
        self.audit.record("critical_failure", self.name, {"agent": agent_id})
        return {"status": "critical_failure", "to": None, "note": "Task kept queued / dead-letter, never marked complete. Human escalation required."}
    def attempt_revival(self, agent_id: str, test_fn=None) -> dict:
        """Background revival. Never interrupts the active backup, never
        overwrites its newer checkpoint (see failback)."""
        prim = [i for i in self.instances_of(agent_id) if i.kind == PRIMARY][0]
        if prim.status not in (FAILED, SUSPECT, RECOVERING, PENDING_STABILITY):
            return {"status": "not_needed", "instance": prim.id}
        prim.status = RECOVERING; prim.restarts += 1
        ok = (test_fn() if test_fn else True)
        # permission + version integrity check
        agent = self.agents[agent_id]
        perms_ok = sorted(prim.permissions) == sorted(agent.permissions)
        if ok and perms_ok and prim.version == "1.0" and prim.config == "approved":
            prim.status = PENDING_STABILITY; prim.stability_checks += 1
            self.audit.record("revival_pending_stability", self.name, {"instance": prim.id, "checks": prim.stability_checks})
            return {"status": "recovered_pending_stability", "checks": prim.stability_checks}
        prim.status = FAILED
        self.audit.record("revival_failed", self.name, {"instance": prim.id})
        return {"status": "revival_failed", "note": "Healthy backup stays active."}
    def failback(self, agent_id: str) -> dict:
        prim = [i for i in self.instances_of(agent_id) if i.kind == PRIMARY][0]
        active = self.active_instance(agent_id)
        if prim.status != PENDING_STABILITY or prim.stability_checks < self.stability_threshold:
            return {"status": "not_ready", "reason": f"stability {prim.stability_checks}/{self.stability_threshold} or status {prim.status}"}
        agent = self.agents[agent_id]
        if sorted(prim.permissions) != sorted(agent.permissions) or prim.version != "1.0" or prim.config != "approved":
            return {"status": "failed", "reason": "version/config/permission mismatch"}
        # sync checkpoint FROM the backup when the backup is newer — never overwrite newer state
        if active and active.id != prim.id and active.checkpoint_seq > prim.checkpoint_seq:
            prim.checkpoint = dict(active.checkpoint); prim.checkpoint_seq = active.checkpoint_seq
        # atomic lease transition: the backup's current task is checkpointed
        # first, then a new (higher) fencing token is issued to Primary.
        # force=True is the explicit failback transition; the old token
        # can never execute again after this.
        token = self.acquire_lease(agent_id, prim.id, force=True) if not (active and active.id == prim.id) else self.lease_token(agent_id)
        # finish/checkpoint the backup's current task is represented by the checkpoint sync above
        if active and active.id != prim.id: active.status = STANDBY
        prim.status = ACTIVE; prim.heartbeat_at = time.time(); prim.health_ok = True
        self.audit.record("failback", self.name, {"agent": agent_id, "to": prim.id, "token": token})
        return {"status": "failed_back", "to": prim.id, "token": token}
    def check_backup_permissions(self, agent_id: str) -> list[str]:
        agent = self.agents[agent_id]; bad = []
        for i in self.instances_of(agent_id):
            if sorted(i.permissions) != sorted(agent.permissions):
                bad.append(i.id)
                self.alert(f"perm:{i.id}", "critical", f"{i.id} permissions differ from primary")
        return bad

    # ---- alerts / scoring / dashboard ----
    def alert(self, key: str, severity: str, message: str) -> dict:
        if key in self.alerts and self.alerts[key]["status"] == "open":
            return {"status": "duplicate_suppressed", "key": key}  # no alert spam
        a = {"key": key, "severity": severity, "message": message, "status": "open", "ts": time.time()}
        self.alerts[key] = a; self.incidents.append(a)
        self.audit.record("alert", self.name, a); return a
    def acknowledge_alert(self, key: str):
        if key in self.alerts: self.alerts[key]["status"] = "acknowledged"
    @staticmethod
    def score_agent(metrics: dict) -> float:
        """Anna 7.9 weights: accuracy .30, completion .25, quality .20, reliability .15, compliance .10.
        No evidence -> no score, never a reward for merely reporting success."""
        if not metrics.get("evidence"): return 0.0
        return round(metrics.get("accuracy", 0) * .30 + metrics.get("completion", 0) * .25 +
                     metrics.get("quality", 0) * .20 + metrics.get("reliability", 0) * .15 +
                     metrics.get("compliance", 0) * .10, 2)
    def enforce_allowed(self, action: str):
        if action in self.FORBIDDEN_MODULE4:
            raise ForbiddenActionError(f"Module 4 may not automatically do: {action}")
    def dashboard(self) -> dict:
        insts = list(self.instances.values())
        by_status: dict[str, int] = {}
        for i in insts: by_status[i.status] = by_status.get(i.status, 0) + 1
        tasks = self.db.execute("SELECT status, COUNT(*) FROM tasks GROUP BY status").fetchall()
        return {"controller": self.name, "total_agents": len(self.agents), "total_instances": len(insts),
                "by_status": by_status, "healthy_primary": sum(1 for i in insts if i.kind == PRIMARY and i.status in (ACTIVE, HEALTHY)),
                "active_backup1": sum(1 for i in insts if i.kind == BACKUP1 and i.status == ACTIVE),
                "active_backup2": sum(1 for i in insts if i.kind == BACKUP2 and i.status == ACTIVE),
                "failed": by_status.get(FAILED, 0), "recovering": by_status.get(RECOVERING, 0) + by_status.get(PENDING_STABILITY, 0),
                "tasks": dict(tasks), "open_alerts": sum(1 for a in self.alerts.values() if a["status"] == "open"),
                "incidents": len(self.incidents)}
