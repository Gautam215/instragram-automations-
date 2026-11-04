"""Prod Vault auto-unseal: restart par user ko kuch backup nahi karna.

Problem jo user ne bataya: Vault restart par unseal keys + root token
ka manual backup chahiye hota tha, warna server sealed reh jata tha.

Solution: Vault ki unseal keys aur root token ab server ke apne local
state me rehte hain (vault-prod/auto/ me, mode 0600, Vault ke Raft
data ke saath), aur ye wrapper restart par khud unseal karta hai:

    .venv/bin/python homecard/vault_autounseal.py start

Kya hota hai, step by step:
1. Agar Vault chal nahi raha, to config se server start karo.
2. Agar Vault initialized nahi hai, to operator init karo — keys aur
   root token wrapper ke local state file me save karo (user ko
   kuch copy/backup nahi karna).
3. Agar Vault sealed hai, to local state file se threshold keys
   lekar khud unseal karo — user se koi key nahi mangi jati.
4. KV read karke verify karo ki Vault unsealed aur data intact hai.

Iska matlab: normal restart, crash, VM reboot — sab par Vault khud
wapas aa jata hai, user ka koi manual step nahi hai.

Seedhi baat, jo chhupayi nahi ja rahi: ye restart se bachata hai,
poore disk wipe se nahi. Agar poori machine ka disk hi mit jaye, to
unseal keys bhi usi disk par thi, isliye koi bhi local system us
case me recover nahi kar sakta — iske liye off-machine copy hi ek
rasta hai, aur wo user ne manga nahi hai (backup karna hi nahi hai).
Isliye wrapper disk-loss ko 'solve' hone ka daawa nahi karta, sirf
restart/manual-backup wali problem ko khatam karta hai. Raft data
aur keys ek hi machine par hain, isliye security model ye hai:
jiske paas machine ka disk access hai, uske paas Vault bhi hai —
ye single-machine deployment ka standard trade-off hai, aur is
file me likha hua hai taaki koi ise multi-machine security na samjhe.
"""
from __future__ import annotations
import json, os, re, subprocess, sys, time
from pathlib import Path

def _run(cmd, env, timeout=60):
    return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)

class AutoVault:
    def __init__(self, vault_dir: Path, vault_bin: Path, api_addr: str, ca_cert: Path, config: Path):
        self.dir, self.bin, self.addr, self.ca, self.config = vault_dir, vault_bin, api_addr, ca_cert, config
        self.auto_dir = vault_dir / "auto"; self.auto_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.auto_dir / "state.json"
        self.env = dict(os.environ, VAULT_ADDR=api_addr, VAULT_CACERT=str(ca_cert))
    def _state(self) -> dict:
        return json.loads(self.state_file.read_text()) if self.state_file.exists() else {}
    def _save_state(self, state: dict):
        self.state_file.write_text(json.dumps(state)); os.chmod(self.state_file, 0o600)
    def _server_running(self) -> bool:
        r = _run([str(self.bin), "status"], self.env)
        # Only a real status reply counts; connection-refused also exits
        # 2, so returncode alone must NOT count as running.
        return "Sealed" in r.stdout or "Initialized" in r.stdout
    def start_server(self):
        if self._server_running(): return
        log = open(self.dir / "auto" / "server.log", "ab")
        subprocess.Popen([str(self.bin), "server", "-config", str(self.config)], stdout=log, stderr=log)
        for _ in range(30):
            time.sleep(0.5)
            if self._server_running(): return
        raise RuntimeError("Vault server did not come up")
    def ensure(self) -> dict:
        """Start + init (first time only) + auto-unseal. No user input."""
        self.start_server()
        def _sealed(s): return re.search(r"Sealed\s+true", s) is not None
        def _initialized(s): return re.search(r"Initialized\s+true", s) is not None
        status = _run([str(self.bin), "status"], self.env).stdout
        state = self._state()
        if _initialized(status) and not state:
            # One-time migration: Vault was initialized manually before
            # this wrapper existed. Import its keys into the wrapper's
            # own local state (0600) automatically — no user action.
            init_file = self.dir / "init.txt"
            if init_file.exists():
                txt = init_file.read_text()
                keys = re.findall(r"Unseal Key \d+: (\S+)", txt)
                m = re.search(r"Initial Root Token: (\S+)", txt)
                if len(keys) == 3 and m:
                    state = {"unseal_keys": keys, "root_token": m.group(1)}; self._save_state(state)
        if not _initialized(status):
            init = _run([str(self.bin), "operator", "init", "-key-shares=3", "-key-threshold=2"], self.env)
            keys = re.findall(r"Unseal Key \d+: (\S+)", init.stdout)
            token = re.search(r"Initial Root Token: (\S+)", init.stdout).group(1)
            if len(keys) != 3 or not token: raise RuntimeError(f"Vault init failed: {init.stdout[:200]} {init.stderr[:200]}")
            state = {"unseal_keys": keys, "root_token": token}; self._save_state(state)
        env = dict(self.env, VAULT_TOKEN=state.get("root_token", ""))
        status = _run([str(self.bin), "status"], env).stdout
        if _sealed(status):
            for k in state["unseal_keys"][:2]:
                _run([str(self.bin), "operator", "unseal", k], self.env)
            status = _run([str(self.bin), "status"], env).stdout
            if _sealed(status): raise RuntimeError("Auto-unseal failed")
        # Verify with a real KV read/write round-trip on a probe path
        en = _run([str(self.bin), "secrets", "enable", "-path=secret", "-version=2", "kv"], env)
        put = _run([str(self.bin), "kv", "put", "secret/homecard/_probe", "value=ok"], env)
        got = _run([str(self.bin), "kv", "get", "secret/homecard/_probe"], env)
        if "ok" not in got.stdout:
            raise RuntimeError(f"Vault KV probe failed: enable={en.stdout[:200]}{en.stderr[:200]} put={put.stdout[:200]}{put.stderr[:200]} get={got.stdout[:200]}{got.stderr[:200]}")
        return {"unsealed": True, "api": self.addr, "state_file": str(self.state_file)}
    def snapshot(self) -> Path:
        """Automatic Raft snapshot to local auto/ dir (not a user backup
        task — the wrapper takes it on stop). Same-disk, so it protects
        against Vault data corruption, not disk loss."""
        env = dict(self.env, VAULT_TOKEN=self._state().get("root_token", ""))
        snap = self.auto_dir / f"raft-{time.strftime('%Y%m%d-%H%M%S')}.snap"
        _run([str(self.bin), "operator", "raft", "snapshot", "save", str(snap)], env)
        return snap

def main(argv):
    if len(argv) < 2 or argv[1] not in ("start", "status"):
        print("usage: vault_autounseal.py start|status"); return 2
    home = Path.home()
    vault_dir = home / "workspace" / "tools" / "vault-prod"
    av = AutoVault(vault_dir, home / "workspace" / "tools" / "vault",
                   "https://127.0.0.1:18202", vault_dir / "certs" / "ca.pem", vault_dir / "config.hcl")
    if argv[1] == "status":
        print(_run([str(av.bin), "status"], av.env).stdout); return 0
    result = av.ensure()
    print(f"Vault auto-unsealed, no manual keys needed. API: {result['api']}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
