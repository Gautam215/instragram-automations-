"""External-flow proof tests: Meta OAuth (mock), Vault KV (mock), and
mutual TLS (real TLS on localhost). Run with the project venv:
  homecard-ai/.venv/bin/python homecard/test_external_proof.py
No real Meta, no real Vault, no real external service is contacted.
"""
from __future__ import annotations
import socket, ssl, sys, tempfile, threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from homecard.external_proof import (_MetaMockHandler, _VaultMockHandler, MetaOAuthClient,
                                     VaultClient, make_ca_and_certs, serve_mock_server)

PASSED = FAILED = 0
def check(name, cond):
    global PASSED, FAILED
    if cond: PASSED += 1; print(f"  PASS {name}")
    else: FAILED += 1; print(f"  FAIL {name}")

def main():
    print("== Meta OAuth flow (mock server) ==")
    srv, base = serve_mock_server(_MetaMockHandler)
    cli = MetaOAuthClient(base, "test-app-id", "test-app-secret")
    check("authorize URL contains app + scope", "test-app-id" in cli.authorize_url("http://localhost/cb") and "instagram_basic" in cli.authorize_url("http://localhost/cb"))
    tok = cli.exchange_code("valid-code")
    check("code exchange returns access + refresh", tok["access_token"] == "mock-access-1" and tok["refresh_token"] == "mock-refresh-1")
    try: cli.exchange_code("bad-code"); check("invalid code rejected", False)
    except PermissionError: check("invalid code rejected", True)
    new = cli.refresh(tok["refresh_token"])
    check("refresh rotates refresh token", new["refresh_token"] != tok["refresh_token"])
    try: cli.refresh(tok["refresh_token"]); check("old refresh reuse rejected", False)
    except PermissionError: check("old refresh reuse rejected", True)
    srv.shutdown()

    print("== Vault KV flow (mock server) ==")
    srv2, base2 = serve_mock_server(_VaultMockHandler)
    vc = VaultClient(base2, "test-root-token")
    vc.write_secret("instagram/token", {"value": "secret-value-123"})
    check("vault write + read round-trips (value never printed here)", vc.read_secret("instagram/token")["value"] == "secret-value-123")
    try: VaultClient(base2, "wrong-token").read_secret("instagram/token"); check("wrong vault token denied", False)
    except PermissionError: check("wrong vault token denied", True)
    srv2.shutdown()

    print("== Mutual TLS (real TLS, localhost) ==")
    tmp = Path(tempfile.mkdtemp()); make_ca_and_certs(tmp)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_cert_chain(str(tmp / "srv-cert.pem"), str(tmp / "srv.pem")); ctx.load_verify_locations(str(tmp / "ca-cert.pem"))
    raw = socket.socket(); raw.bind(("127.0.0.1", 0)); raw.listen(1); port = raw.getsockname()[1]
    results = {}
    def serve_once():
        conn, _ = raw.accept()
        try:
            s = ctx.wrap_socket(conn, server_side=True)
            subject = s.getpeercert()["subject"]
            s.sendall(b"OK"); s.close(); results["subject"] = str(subject)
        except ssl.SSLError as e:
            results["error"] = str(e)
    threading.Thread(target=serve_once, daemon=True).start()
    cli_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT); cli_ctx.check_hostname = False
    cli_ctx.load_verify_locations(str(tmp / "ca-cert.pem")); cli_ctx.load_cert_chain(str(tmp / "cli-cert.pem"), str(tmp / "cli.pem"))
    with socket.create_connection(("127.0.0.1", port)) as sock:
        with cli_ctx.wrap_socket(sock, server_hostname="localhost") as ss:
            check("mutual TLS with client cert succeeds", ss.recv(10) == b"OK")
    check("server saw client cert subject", "bot-client" in results.get("subject", ""))
    raw.close()

    print(f"\nRESULT: {PASSED} passed, {FAILED} failed")
    return 1 if FAILED else 0

if __name__ == "__main__":
    raise SystemExit(main())
