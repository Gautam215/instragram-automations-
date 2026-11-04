"""Real Vault test (dev server, localhost only).

Starts the real HashiCorp Vault binary (~/workspace/tools/vault, v1.16.3)
in dev mode on 127.0.0.1:18201, then runs the same VaultClient KV
write/read + wrong-token denial against it — NOT the mock server.
If the binary is absent, this prints SKIPPED and exits 0 (not a pass
claim). Dev mode is in-memory + unsealed: for development only;
production Vault needs HA, TLS and unseal keys, which are documented
in README, not claimed here.
"""
from __future__ import annotations
import os, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from homecard.external_proof import VaultClient, real_meta_client

BIN = Path.home() / "workspace" / "tools" / "vault"
def main():
    if not BIN.exists():
        print("SKIPPED: real Vault binary not found at ~/workspace/tools/vault"); return 0
    env = dict(os.environ, VAULT_DEV_ROOT_TOKEN_ID="test-root-token")
    proc = subprocess.Popen([str(BIN), "server", "-dev", "-dev-listen-address=127.0.0.1:18201"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    try:
        for _ in range(30):
            time.sleep(0.2)
            try:
                import urllib.request
                urllib.request.urlopen("http://127.0.0.1:18201/v1/sys/health", timeout=2); break
            except Exception: pass
        vc = VaultClient("http://127.0.0.1:18201", "test-root-token")
        vc.write_secret("instagram/token", {"value": "real-vault-value"})
        assert vc.read_secret("instagram/token")["value"] == "real-vault-value", "real Vault KV round-trip failed"
        print("  PASS real Vault dev server KV write + read")
        try:
            VaultClient("http://127.0.0.1:18201", "wrong-token").read_secret("instagram/token")
            print("  FAIL wrong token should be denied"); return 1
        except PermissionError:
            print("  PASS real Vault wrong token denied")
        try:
            real_meta_client("", ""); print("  FAIL real Meta without credentials should block"); return 1
        except PermissionError:
            print("  PASS real Meta client blocks without Secure Vault credentials (no fake real call)")
        print("\nRESULT: real Vault tests passed (dev mode, localhost)")
        return 0
    finally:
        proc.terminate()
        try: proc.wait(timeout=10)
        except Exception: proc.kill()

if __name__ == "__main__":
    raise SystemExit(main())
