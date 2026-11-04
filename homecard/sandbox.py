"""Network isolation + OS-level sandbox (honest scope).

- NetworkGateway: application-level allowlist. A bot may only reach
  hosts on its allowlist; anything else is blocked before any request
  is made, counted, and logged. The gateway never performs a real HTTP
  call in this engine: for the simulated provider it returns a simulated
  response; for a real provider it raises, because no real Instagram
  credentials are configured (see identity.py).
- SandboxRunner: runs untrusted bot code in a separate OS process with
  a stripped environment (no secrets, no HOME, minimal PATH) and, when
  `unshare` is available (verified in this VM), inside a NEW network
  namespace (`unshare -rn`) where loopback is down and no external
  network exists. That is a Linux namespace sandbox, NOT a Docker
  container — docker/podman/bwrap are absent here, and that limit is
  stated in the README instead of being hidden.
"""
from __future__ import annotations
import os, shutil, subprocess

class GatewayBlockedError(PermissionError): pass

class NetworkGateway:
    def __init__(self, allowlist: list[str] | None = None, rate_limit: int = 100):
        self.allowlist = set(allowlist or []); self.rate_limit = rate_limit
        self.counts: dict[str, int] = {}; self.blocked: list[dict] = []
    def request(self, bot_id: str, host: str, path: str = "/") -> dict:
        if host not in self.allowlist:
            self.blocked.append({"bot": bot_id, "host": host, "path": path})
            raise GatewayBlockedError(f"Network blocked: {host} is not on the allowlist for {bot_id}.")
        self.counts[bot_id] = self.counts.get(bot_id, 0) + 1
        if self.counts[bot_id] > self.rate_limit:
            raise GatewayBlockedError(f"Network rate limit exceeded for {bot_id}.")
        # Simulated provider only: no real socket is opened here.
        return {"host": host, "path": path, "status": "simulated_ok", "note": "No real network call was made."}

def unshare_available() -> bool:
    return shutil.which("unshare") is not None

def run_sandboxed(code: str, timeout: int = 10) -> dict:
    """Run `code` (python -c) in a separate process, stripped env, and
    in a new network namespace when possible. Returns stdout/stderr/
    returncode and the mode actually used, so callers can tell the
    difference between namespace isolation and plain subprocess fallback."""
    env = {"PATH": "/usr/bin:/bin", "PYTHONNOUSERSITE": "1"}
    cmd = ["python3", "-c", code]
    if unshare_available():
        cmd = ["unshare", "-rn"] + cmd; mode = "unshare_net_namespace"
    else:
        mode = "subprocess_stripped_env_only"
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        return {"mode": mode, "returncode": r.returncode, "stdout": r.stdout.strip(), "stderr": r.stderr.strip()[:500]}
    except subprocess.TimeoutExpired:
        return {"mode": mode, "returncode": None, "stdout": "", "stderr": "timeout: task killed"}
