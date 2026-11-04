"""Proof-of-flow for the three previously untested external pieces.

These flows are PROVEN against local mock servers, not against the real
services — and that distinction is kept in every name, docstring and
README line:
- Meta OAuth: the client implements the real OAuth2 code-exchange +
  refresh-rotation logic, but talks to a local mock that mimics Meta's
  endpoints. A real Meta app + user OAuth connect is still required
  before any real graph.facebook.com call, and no real call is made here.
- Mutual TLS: a real TLS server + client-certificate verification using
  `cryptography`-generated CA/certs, run on localhost. Real
  service-to-service TLS still needs real services with real certs.
- Vault service: a HashiCorp-KV-shaped HTTP client, proven against a
  local mock Vault server. A real HashiCorp Vault deployment is still
  not configured; the software vault in identity.py remains the default.
"""
from __future__ import annotations
import json, ssl, threading, urllib.request, urllib.error
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# ---------------------------------------------------------------- mock Meta OAuth
class _MetaMockHandler(BaseHTTPRequestHandler):
    tokens = {"current_refresh": "mock-refresh-1", "counter": 1}
    def log_message(self, *a): pass
    def _json(self, code, obj):
        body = json.dumps(obj).encode(); self.send_response(code)
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); data = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/oauth/access_token":
            if data.get("code") != "valid-code": return self._json(400, {"error": "invalid code"})
            return self._json(200, {"access_token": "mock-access-1", "token_type": "bearer", "expires_in": 3600, "refresh_token": "mock-refresh-1"})
        if self.path == "/oauth/refresh":
            if data.get("refresh_token") != self.tokens["current_refresh"]:
                return self._json(400, {"error": "refresh reuse or expired"})
            self.tokens["counter"] += 1; self.tokens["current_refresh"] = f"mock-refresh-{self.tokens['counter']}"
            return self._json(200, {"access_token": f"mock-access-{self.tokens['counter']}", "refresh_token": self.tokens["current_refresh"], "expires_in": 3600})
        return self._json(404, {"error": "not found"})
    def do_GET(self):
        if self.path.startswith("/me"):
            return self._json(200, {"id": "mock-user-1", "name": "Mock User"})
        return self._json(404, {"error": "not found"})

class MetaOAuthClient:
    """OAuth2 code exchange + refresh rotation. base_url defaults to
    the mock in tests; for real Meta it would be graph.facebook.com —
    but constructing this client with a real base without a Meta app
    and user consent is NOT a real integration, and is never claimed."""
    def __init__(self, base_url: str, app_id: str, app_secret: str):
        self.base_url, self.app_id, self.app_secret = base_url.rstrip("/"), app_id, app_secret
    def authorize_url(self, redirect_uri: str, scope: str = "instagram_basic") -> str:
        return f"{self.base_url}/oauth/authorize?client_id={self.app_id}&redirect_uri={redirect_uri}&scope={scope}&response_type=code"
    def _post(self, path: str, payload: dict) -> dict:
        req = urllib.request.Request(self.base_url + path, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r: return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise PermissionError(f"OAuth request failed: {e.code} {e.read().decode()[:200]}")
    def exchange_code(self, code: str) -> dict: return self._post("/oauth/access_token", {"code": code, "client_id": self.app_id, "client_secret": self.app_secret})
    def refresh(self, refresh_token: str) -> dict: return self._post("/oauth/refresh", {"refresh_token": refresh_token})

class VaultTransitSigner:
    """HSM-style signing: the Ed25519 private key lives in Vault's
    transit engine and never leaves it. sign() sends only the data hash
    input to Vault and gets back a signature — no key material in
    process memory, no key file on disk. This is the software
    key-management alternative to a hardware HSM (no TPM/HSM device
    exists in this VM; that hardware gap is documented, not faked)."""
    def __init__(self, client: VaultClient, key_name: str):
        self.client, self.key_name = client, key_name
    def sign(self, data: bytes) -> str:
        import base64 as _b64
        out = self.client._req("POST", f"/v1/transit/sign/{self.key_name}", {"input": _b64.b64encode(data).decode()})
        return out["data"]["signature"]

def real_meta_client(app_id: str, app_secret: str):
    """Real Meta client factory. Credentials must come from the user's
    Secure Vault / environment, never from chat and never hardcoded.
    Without both values this raises instead of returning a client that
    would fail (or fake) a real call. With values, the client points at
    graph.facebook.com and the OAuth flow in MetaOAuthClient applies;
    the final real exchange still needs the user's Meta app + consent."""
    if not app_id or not app_secret:
        raise PermissionError("Real Meta client requires app_id + app_secret from Secure Vault; none supplied, so no real Meta call will be attempted.")
    return MetaOAuthClient("https://graph.facebook.com/v19.0", app_id, app_secret)

# ---------------------------------------------------------------- mock Vault (KV-shaped)
class _VaultMockHandler(BaseHTTPRequestHandler):
    store: dict = {}
    def log_message(self, *a): pass
    def _json(self, code, obj):
        body = json.dumps(obj).encode(); self.send_response(code)
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def _auth(self):
        return self.headers.get("X-Vault-Token") == "test-root-token"
    def do_PUT(self):
        if not self._auth(): return self._json(403, {"errors": ["permission denied"]})
        n = int(self.headers.get("Content-Length", 0)); data = json.loads(self.rfile.read(n) or b"{}")
        self.store[self.path] = data.get("data", {}); return self._json(200, {"data": {}})
    def do_GET(self):
        if not self._auth(): return self._json(403, {"errors": ["permission denied"]})
        if self.path not in self.store: return self._json(404, {"errors": []})
        return self._json(200, {"data": {"data": self.store[self.path]}})

class VaultClient:
    def __init__(self, base_url: str, token: str, ca_cert: str | None = None):
        self.base_url, self.token, self.ca_cert = base_url.rstrip("/"), token, ca_cert
    def _req(self, method: str, path: str, payload: dict | None = None) -> dict:
        req = urllib.request.Request(self.base_url + path, method=method,
                                     data=json.dumps(payload).encode() if payload is not None else None,
                                     headers={"X-Vault-Token": self.token, "Content-Type": "application/json"})
        ctx = None
        if self.ca_cert:
            import ssl as _ssl
            ctx = _ssl.create_default_context(cafile=self.ca_cert)
        try:
            with urllib.request.urlopen(req, timeout=10, context=ctx) as r: return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise PermissionError(f"Vault request failed: {e.code}")
    def write_secret(self, path: str, value: dict): return self._req("PUT", f"/v1/secret/data/{path}", {"data": value})
    def read_secret(self, path: str) -> dict: return self._req("GET", f"/v1/secret/data/{path}")["data"]["data"]

# ---------------------------------------------------------------- mutual TLS (localhost, real TLS)
def make_ca_and_certs(tmp: Path):
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    def key(): return rsa.generate_private_key(public_exponent=65537, key_size=2048)
    def cert(subject, issuer, issuer_key, pub, is_ca=False):
        now = datetime.now(timezone.utc)
        b = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, subject)]))
             .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer)]))
             .public_key(pub).serial_number(x509.random_serial_number())
             .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=365))
             .add_extension(x509.BasicConstraints(ca=is_ca, path_length=None), critical=True))
        return b.sign(issuer_key, hashes.SHA256())
    ca_key, ca_cert = key(), None
    ca_cert = cert("TestCA", "TestCA", ca_key, ca_key.public_key(), is_ca=True)
    srv_key, cli_key = key(), key()
    srv_cert = cert("localhost", "TestCA", ca_key, srv_key.public_key())
    cli_cert = cert("bot-client", "TestCA", ca_key, cli_key.public_key())
    def write(name, k, c):
        (tmp / f"{name}.pem").write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        (tmp / f"{name}-cert.pem").write_bytes(c.public_bytes(serialization.Encoding.PEM))
    write("ca-key", ca_key, ca_cert); write("srv", srv_key, srv_cert); write("cli", cli_key, cli_cert)
    (tmp / "ca-cert.pem").write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    return tmp

def serve_mock_server(handler_cls, tmp: Path | None = None):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls); threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"
