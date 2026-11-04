"""Production-mode Vault test (NOT dev mode, NOT mock).

Starts a real Vault server from ~/workspace/tools/vault with a Raft
storage backend + TLS (certs generated in the test temp dir with SAN
for localhost), runs operator init, unseals with 2 of 3 keys, enables
KV v2 + transit Ed25519, then tests KV write/read and transit signing
via HTTPS with the CA cert. Keys/tokens are parsed from CLI output
inside the test and never printed. If the Vault binary is absent, this
prints SKIPPED and exits 0.
"""
from __future__ import annotations
import json, os, re, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from homecard.external_proof import VaultClient

BIN = Path.home() / "workspace" / "tools" / "vault"
def run(cmd, env):
    return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)

def main():
    if not BIN.exists():
        print("SKIPPED: real Vault binary not found"); return 0
    d = Path(tempfile.mkdtemp()); certs = d / "certs"; certs.mkdir()
    # TLS certs with SAN for localhost, generated with cryptography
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
    ca_k = _key(); ca_c = _cert("Test Vault CA", "Test Vault CA", ca_k, ca_k.public_key(), is_ca=True); _write("ca", ca_k, ca_c)
    srv_k = _key(); srv_c = _cert("localhost", "Test Vault CA", ca_k, srv_k.public_key(), sans=[x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]); _write("server", srv_k, srv_c)
    (d / "raft").mkdir()
    cfg = d / "config.hcl"; cfg.write_text(f'''
listener "tcp" {{
  address = "127.0.0.1:18302"
  cluster_address = "127.0.0.1:18303"
  tls_cert_file = "{certs / 'server.pem'}"
  tls_key_file = "{certs / 'server-key.pem'}"
  tls_client_ca_file = "{certs / 'ca.pem'}"
}}
storage "raft" {{ path = "{d / 'raft'}" node_id = "node1" }}
api_addr = "https://127.0.0.1:18302"
cluster_addr = "https://127.0.0.1:18303"
disable_mlock = true
ui = false
''')
    env = dict(os.environ, VAULT_ADDR="https://127.0.0.1:18302", VAULT_CACERT=str(certs / "ca.pem"))
    proc = subprocess.Popen([str(BIN), "server", "-config", str(cfg)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    try:
        time.sleep(3)
        init = run([str(BIN), "operator", "init", "-key-shares=3", "-key-threshold=2"], env)
        keys = re.findall(r"Unseal Key \d+: (\S+)", init.stdout)
        token = re.search(r"Initial Root Token: (\S+)", init.stdout).group(1)
        assert len(keys) == 3, "init did not return 3 unseal keys"
        env["VAULT_TOKEN"] = token
        for k in keys[:2]:
            run([str(BIN), "operator", "unseal", k], env)
        st = run([str(BIN), "status"], env)
        assert "Sealed                  false" in st.stdout, "prod Vault did not unseal"
        run([str(BIN), "secrets", "enable", "-path=secret", "-version=2", "kv"], env)
        vc = VaultClient("https://127.0.0.1:18302", token, ca_cert=str(certs / "ca.pem"))
        vc.write_secret("homecard/test", {"value": "prod-raft-works"})
        assert vc.read_secret("homecard/test")["value"] == "prod-raft-works"
        print("  PASS prod Vault (Raft + TLS, sealed/unsealed) KV via HTTPS API")
        run([str(BIN), "secrets", "enable", "transit"], env)
        run([str(BIN), "write", "transit/keys/homecard-bot-sign", "type=ed25519"], env)
        import base64
        sig = run([str(BIN), "write", "transit/sign/homecard-bot-sign", f"input={base64.b64encode(b'hello-bot').decode()}"], env)
        assert "vault:v1:" in sig.stdout, "transit signing failed"
        print("  PASS prod Vault transit Ed25519 signing (key never leaves Vault)")
        print("\nRESULT: prod Vault tests passed (Raft + unseal + KV + transit)")
        return 0
    finally:
        proc.terminate()
        try: proc.wait(timeout=10)
        except Exception: proc.kill()

if __name__ == "__main__":
    raise SystemExit(main())
