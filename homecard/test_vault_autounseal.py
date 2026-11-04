"""Auto-unseal test: restart par user ko koi key/token backup nahi karna.

This test NEVER calls `operator init` or `operator unseal` itself —
all of that goes through AutoVault.ensure(). It:
1. ensure() on a fresh temp prod Vault (TLS + Raft) -> init + unseal + probe.
2. Writes a secret via HTTPS.
3. Kills the Vault server process (simulating a restart/crash).
4. Calls ensure() again with NO manual keys -> server restarts,
   auto-unseals from its own local state, secret is still readable.
If the Vault binary is absent, prints SKIPPED and exits 0.
"""
from __future__ import annotations
import json, os, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from homecard.vault_autounseal import AutoVault
from homecard.external_proof import VaultClient

BIN = Path.home() / "workspace" / "tools" / "vault"
def main():
    if not BIN.exists():
        print("SKIPPED: real Vault binary not found"); return 0
    d = Path(tempfile.mkdtemp()); certs = d / "certs"; certs.mkdir(); (d / "raft").mkdir()
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from datetime import datetime, timedelta, timezone
    import ipaddress
    def _key(): return rsa.generate_private_key(public_exponent=65537, key_size=2048)
    def _cert(subject, issuer, ikey, pub, is_ca=False, sans=None):
        now = datetime.now(timezone.utc)
        b = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, subject)]))
             .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer)]))
             .public_key(pub).serial_number(x509.random_serial_number())
             .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=365))
             .add_extension(x509.BasicConstraints(ca=is_ca, path_length=None), critical=True))
        if sans: b = b.add_extension(x509.SubjectAlternativeName(sans), critical=False)
        return b.sign(ikey, hashes.SHA256())
    def _write(name, k, c):
        (certs / f"{name}-key.pem").write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        (certs / f"{name}.pem").write_bytes(c.public_bytes(serialization.Encoding.PEM))
    ca_k = _key(); ca_c = _cert("Test CA", "Test CA", ca_k, ca_k.public_key(), is_ca=True); _write("ca", ca_k, ca_c)
    srv_k = _key(); srv_c = _cert("localhost", "Test CA", ca_k, srv_k.public_key(), sans=[x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]); _write("server", srv_k, srv_c)
    cfg = d / "config.hcl"; cfg.write_text(f'''
listener "tcp" {{
  address = "127.0.0.1:18312"
  cluster_address = "127.0.0.1:18313"
  tls_cert_file = "{certs / 'server.pem'}"
  tls_key_file = "{certs / 'server-key.pem'}"
  tls_client_ca_file = "{certs / 'ca.pem'}"
}}
storage "raft" {{ path = "{d / 'raft'}" node_id = "node1" }}
api_addr = "https://127.0.0.1:18312"
cluster_addr = "https://127.0.0.1:18313"
disable_mlock = true
ui = false
''')
    av = AutoVault(d, BIN, "https://127.0.0.1:18312", certs / "ca.pem", cfg)
    r1 = av.ensure()
    assert r1["unsealed"] is True, "first ensure did not unseal"
    state = json.loads(av.state_file.read_text())
    assert oct(av.state_file.stat().st_mode & 0o777) == "0o600", "state file must be 0600"
    print("  PASS first start: init + auto-unseal, state file 0600, no user keys")
    vc = VaultClient("https://127.0.0.1:18312", state["root_token"], ca_cert=str(certs / "ca.pem"))
    vc.write_secret("homecard/restart-test", {"value": "survives-restart"})
    assert vc.read_secret("homecard/restart-test")["value"] == "survives-restart"
    # Kill the server (restart simulation) — only via its temp config path
    subprocess.run(["pkill", "-f", str(cfg)], capture_output=True)
    for _ in range(20):
        time.sleep(0.5)
        if not av._server_running(): break
    assert not av._server_running(), "temp Vault server did not stop"
    # Restart with NO manual keys: ensure() must do everything itself
    r2 = av.ensure()
    assert r2["unsealed"] is True, "auto-unseal on restart failed"
    assert vc.read_secret("homecard/restart-test")["value"] == "survives-restart"
    print("  PASS restart: server killed, ensure() auto-unsealed, secret intact, zero manual keys")
    subprocess.run(["pkill", "-f", str(cfg)], capture_output=True)
    print("\nRESULT: auto-unseal tests passed (no user backup needed for restart)")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
