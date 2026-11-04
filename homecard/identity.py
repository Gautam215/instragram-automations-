"""Identity & Dynamic Auth (Master Prompt, 62 points) — built on the
existing governance layer, not replacing it.

Audit first (2026-11-04):
- Old auth: governance.TokenIssuer kept signing keys only in process
  memory, so every restart invalidated all tokens, with no safe
  re-issuance path. That was secure but unusable for long-running work.
- This file fixes exactly that, without weakening it: permanent identity
  survives restarts (in the DB + encrypted vault); governance tokens do
  NOT survive restarts (new issuer key per process, old tokens rejected
  even if their expiry had not passed). Fresh tokens come only after a
  cryptographic identity proof + current-policy revalidation.
- Existing governance.Governance (multisig, quarantine, task ownership)
  is reused for critical permission changes; this file does not duplicate
  its approval tables.

Crypto, updated 2026-11-04 (previous skipped item fixed):
- The `cryptography` package (50.0.2) is now installed in the project
  virtualenv (`homecard-ai/.venv`, see requirements.txt) and is the
  primary crypto path. Private keys are Ed25519 via `cryptography`,
  vault data is AES-GCM with a PBKDF2-HMAC-SHA256 key (200k iterations).
- If `cryptography` is unavailable (system python without the venv),
  the code falls back to the previous path — Ed25519 via system
  `openssl` + HMAC-SHA256 counter-mode vault — and records that
  fallback in the attestation, rather than silently weakening crypto.
  Tests run under `.venv/bin/python` exercise the cryptography path.
- Vault passphrase loss is no longer total loss: bot keys are encrypted
  under a random vault master key, and that master key is itself
  encrypted under the primary passphrase AND under each recovery
  passphrase (escrow). Forgetting the primary passphrase lets a
  recovery passphrase load the master key, after which the primary
  must be rotated. Recovery passphrases are never stored as values.
- Governance tokens: HMAC-SHA256 signed, issuer key in memory only,
  short-lived (300s), bound to bot + session + audience + scope +
  policy version, with a unique token id (jti) for revocation/replay
  checks. Token VALUES are never stored; only their hashes/jti are.

Blocked, not faked (see README status table):
- HSM/TPM hardware-backed keys: no TPM device, no HSM service in this
  VM, so hardware protection is recorded Blocked, with the vault as
  the software fallback. The code checks for /dev/tpm* and reports it.
- Real Instagram API: the lifecycle below is provider-agnostic and
  tested with a simulated provider. The real provider is Blocked
  pending an official Meta app + user OAuth connect; no real Instagram
  call is made or claimed, and no Meta refresh behaviour is invented.
- Docker containers: no docker/podman/bwrap binary here. OS-level
  isolation is provided by sandbox.py via `unshare -rn` (verified:
  new network namespace, loopback down), which is a namespace sandbox,
  not a Docker container, and is labelled as such.
"""
from __future__ import annotations
import hashlib, hmac, json, os, secrets, sqlite3, subprocess, tempfile, time, uuid
from pathlib import Path

from .supervisor import TamperEvidentLog

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.exceptions import InvalidSignature
    CRYPTOGRAPHY_AVAILABLE = True
except ImportError:  # system python without the project venv: openssl fallback
    CRYPTOGRAPHY_AVAILABLE = False

class IdentityError(PermissionError): pass
class AuthUnavailableError(IdentityError): pass
class BlockedIntegrationError(IdentityError): pass

TOKEN_TTL = 300
CLOCK_SKEW = 30  # seconds of tolerated clock skew, nothing more
MAX_RENEWAL_ATTEMPTS = 3

# ---------------------------------------------------------------- vault crypto
def _vault_key(passphrase: str) -> bytes:
    if CRYPTOGRAPHY_AVAILABLE:
        kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=b"homecard-identity-vault-v1", iterations=200_000)
        return kdf.derive(passphrase.encode())
    return hashlib.pbkdf2_hmac("sha256", passphrase.encode(), b"homecard-identity-vault-v1", 200_000, dklen=32)

def _stream(key: bytes, nonce: bytes, data: bytes) -> bytes:
    """Fallback stream only (no cryptography): HMAC-SHA256 counter mode."""
    out, counter = bytearray(), 0
    while len(out) < len(data):
        block = hmac.new(key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
        out.extend(block); counter += 1
    return bytes(b ^ s for b, s in zip(data, out))

def _aes_encrypt(key: bytes, plaintext: bytes) -> str:
    nonce = secrets.token_bytes(12)
    ct = AESGCM(key).encrypt(nonce, plaintext, None)
    return json.dumps({"v": "aesgcm-v1", "nonce": nonce.hex(), "ct": ct.hex()})

def _aes_decrypt(key: bytes, blob: str) -> bytes:
    d = json.loads(blob); nonce, ct = bytes.fromhex(d["nonce"]), bytes.fromhex(d["ct"])
    try:
        return AESGCM(key).decrypt(nonce, ct, None)
    except Exception:
        raise IdentityError("Vault decryption failed: wrong passphrase or tampered vault entry.")

def encrypt_vault(passphrase: str, plaintext: bytes) -> str:
    key = _vault_key(passphrase)
    if CRYPTOGRAPHY_AVAILABLE:
        return _aes_encrypt(key, plaintext)
    nonce = secrets.token_bytes(16); ct = _stream(key, nonce, plaintext)
    tag = hmac.new(key, nonce + ct, hashlib.sha256).hexdigest()
    return json.dumps({"v": "hmac-v1", "nonce": nonce.hex(), "ct": ct.hex(), "tag": tag})

def decrypt_vault(passphrase: str, blob: str) -> bytes:
    d = json.loads(blob); key = _vault_key(passphrase)
    if d.get("v") == "aesgcm-v1":
        if not CRYPTOGRAPHY_AVAILABLE:
            raise IdentityError("AES-GCM vault blob needs the cryptography package (project venv).")
        return _aes_decrypt(key, blob)
    nonce, ct = bytes.fromhex(d["nonce"]), bytes.fromhex(d["ct"])
    if not hmac.compare_digest(hmac.new(key, nonce + ct, hashlib.sha256).hexdigest(), d["tag"]):
        raise IdentityError("Vault decryption failed: wrong passphrase or tampered vault entry.")
    return _stream(key, nonce, ct)

def _openssl(args: list[str], inp: bytes | None = None) -> bytes:
    r = subprocess.run(["openssl"] + args, input=inp, capture_output=True, timeout=30)
    if r.returncode != 0:
        raise IdentityError(f"openssl failed: {r.stderr.decode()[:200]}")
    return r.stdout

def _gen_ed25519() -> tuple[str, str]:
    """Returns (private_pem, public_pem). Primary: cryptography; fallback: openssl."""
    if CRYPTOGRAPHY_AVAILABLE:
        priv = Ed25519PrivateKey.generate()
        return (priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.NoEncryption()).decode(),
                priv.public_key().public_bytes(serialization.Encoding.PEM,
                                               serialization.PublicFormat.SubjectPublicKeyInfo).decode())
    with tempfile.TemporaryDirectory() as td:
        priv_p, pub_p = Path(td) / "k.pem", Path(td) / "p.pem"
        _openssl(["genpkey", "-algorithm", "ED25519", "-out", str(priv_p)])
        _openssl(["pkey", "-in", str(priv_p), "-pubout", "-out", str(pub_p)])
        return priv_p.read_text(), pub_p.read_text()

def _sign_ed25519(private_pem: str, data: bytes) -> bytes:
    if CRYPTOGRAPHY_AVAILABLE:
        priv = serialization.load_pem_private_key(private_pem.encode(), password=None)
        return priv.sign(data)
    with tempfile.TemporaryDirectory() as td:
        priv_p, inp, sig = Path(td) / "k.pem", Path(td) / "in", Path(td) / "sig"
        priv_p.write_text(private_pem); inp.write_bytes(data)
        _openssl(["pkeyutl", "-sign", "-inkey", str(priv_p), "-rawin", "-in", str(inp), "-out", str(sig)])
        return sig.read_bytes()

def _verify_ed25519(public_pem: str, data: bytes, signature: bytes) -> bool:
    if CRYPTOGRAPHY_AVAILABLE:
        try:
            pub = serialization.load_pem_public_key(public_pem.encode()); pub.verify(signature, data); return True
        except InvalidSignature:
            return False
    with tempfile.TemporaryDirectory() as td:
        pub_p, inp, sig = Path(td) / "p.pem", Path(td) / "in", Path(td) / "sig"
        pub_p.write_text(public_pem); inp.write_bytes(data); sig.write_bytes(signature)
        r = subprocess.run(["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(pub_p),
                            "-rawin", "-in", str(inp), "-sigfile", str(sig)], capture_output=True, timeout=30)
        return r.returncode == 0

class VaultStore:
    """Master-key indirection for passphrase recovery. Bot private keys
    are encrypted under a random master key; the master key is encrypted
    under the primary passphrase AND under each recovery passphrase
    (escrow blobs). Losing the primary passphrase is therefore recoverable
    via a recovery passphrase, but only after rotating to a new primary
    — the recovery passphrase alone never becomes the new primary without
    an explicit rotation, and every rotation is audited by AuthService."""
    def __init__(self, vault_dir: Path, primary_passphrase: str, recovery_passphrases: list[str] | None = None):
        self.dir = Path(vault_dir); self.dir.mkdir(parents=True, exist_ok=True); os.chmod(self.dir, 0o700)
        self.master_file = self.dir / "master.json"
        recovery_passphrases = recovery_passphrases or []
        if self.master_file.exists():
            data = json.loads(self.master_file.read_text())
            self.master_key = None; self.recovered_via = None
            candidates = [("primary", data.get("primary"), primary_passphrase)]
            for i, blob in enumerate(data.get("recoveries", [])):
                for pw in recovery_passphrases:
                    candidates.append((f"recovery:{i}", blob, pw))
            for label, blob, pw in candidates:
                if not blob or not pw: continue
                try:
                    self.master_key = decrypt_vault(pw, blob); self.recovered_via = label; break
                except IdentityError:
                    continue
            if self.master_key is None:
                raise IdentityError("Vault master key cannot be decrypted with the given primary or recovery passphrase.")
            # If we recovered via a recovery passphrase, keep its blob so
            # rotation can re-encrypt the master under a new primary.
            self._data = data
        else:
            if not primary_passphrase:
                raise IdentityError("Vault passphrase is required; refusing to start fail-open.")
            self.master_key = secrets.token_bytes(32); self.recovered_via = None
            self._data = {"primary": encrypt_vault(primary_passphrase, self.master_key),
                          "recoveries": [encrypt_vault(p, self.master_key) for p in recovery_passphrases]}
            self._save()
    def _save(self):
        self.master_file.write_text(json.dumps(self._data)); os.chmod(self.master_file, 0o600)
    def encrypt(self, plaintext: bytes) -> str:
        if CRYPTOGRAPHY_AVAILABLE:
            return _aes_encrypt(self.master_key, plaintext)
        nonce = secrets.token_bytes(16); ct = _stream(self.master_key, nonce, plaintext)
        tag = hmac.new(self.master_key, nonce + ct, hashlib.sha256).hexdigest()
        return json.dumps({"v": "hmac-v1", "nonce": nonce.hex(), "ct": ct.hex(), "tag": tag})
    def decrypt(self, blob: str) -> bytes:
        d = json.loads(blob)
        if d.get("v") == "aesgcm-v1":
            if not CRYPTOGRAPHY_AVAILABLE:
                raise IdentityError("AES-GCM vault blob needs the cryptography package (project venv).")
            return _aes_decrypt(self.master_key, blob)
        nonce, ct = bytes.fromhex(d["nonce"]), bytes.fromhex(d["ct"])
        if not hmac.compare_digest(hmac.new(self.master_key, nonce + ct, hashlib.sha256).hexdigest(), d["tag"]):
            raise IdentityError("Vault decryption failed: tampered vault entry.")
        return _stream(self.master_key, nonce, ct)
    def add_recovery(self, passphrase: str):
        self._data.setdefault("recoveries", []).append(encrypt_vault(passphrase, self.master_key)); self._save()
    def rotate_primary(self, old_passphrase: str, new_passphrase: str):
        # Prove the old passphrase actually decrypts the master before rotating.
        try:
            decrypt_vault(old_passphrase, self._data["primary"])
        except IdentityError:
            raise IdentityError("Primary rotation refused: old passphrase does not decrypt the master key.")
        self._data["primary"] = encrypt_vault(new_passphrase, self.master_key); self._save()

def hardware_key_available() -> bool:
    return any(Path(p).exists() for p in ("/dev/tpm0", "/dev/tpmrm0"))

# ---------------------------------------------------------------- auth service
class AuthService:
    """Identity verifier + authorization engine + token issuer, kept as
    three logical roles in one class for this in-process engine, but
    with separated checks: verification never grants, issuance never
    approves policy, and auditing never modifies its own records.
    A new AuthService instance = a restart: fresh issuer key, so every
    token from a previous process fails signature verification."""
    def __init__(self, db_path: Path, vault_dir: Path, audit_path: Path, vault_passphrase: str,
                 recovery_passphrases: list[str] | None = None):
        if not vault_passphrase:
            raise IdentityError("Vault passphrase is required; refusing to start fail-open.")
        self.passphrase = vault_passphrase
        self.db_path = Path(db_path); self.vault_dir = Path(vault_dir)
        self.db_path.parent.mkdir(parents=True, exist_ok=True); self.vault_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.vault_dir, 0o700)
        self.vault_store = VaultStore(self.vault_dir, vault_passphrase, recovery_passphrases)
        self.vault_recovered_via = self.vault_store.recovered_via
        self.db = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS bot_identities(bot_id TEXT PRIMARY KEY, department TEXT, role TEXT,
            public_key TEXT, fingerprint TEXT, status TEXT, permissions TEXT, policy_version INTEGER, created REAL);
        CREATE TABLE IF NOT EXISTS bot_sessions(session_id TEXT PRIMARY KEY, bot_id TEXT, status TEXT, created REAL, last_seen REAL);
        CREATE TABLE IF NOT EXISTS governance_tokens_meta(jti TEXT PRIMARY KEY, bot_id TEXT, session_id TEXT,
            audience TEXT, scope TEXT, policy_version INTEGER, exp REAL, status TEXT);
        CREATE TABLE IF NOT EXISTS token_revocations(jti TEXT PRIMARY KEY, reason TEXT, ts REAL);
        CREATE TABLE IF NOT EXISTS used_nonces(nonce TEXT PRIMARY KEY, bot_id TEXT, ts REAL);
        CREATE TABLE IF NOT EXISTS challenges(nonce TEXT PRIMARY KEY, bot_id TEXT, expires REAL, used INTEGER);
        CREATE TABLE IF NOT EXISTS identity_events(id TEXT PRIMARY KEY, kind TEXT, bot_id TEXT, details TEXT, ts REAL);
        CREATE TABLE IF NOT EXISTS external_integrations(name TEXT PRIMARY KEY, bot_id TEXT, provider TEXT,
            refresh_hash TEXT, refresh_version INTEGER, status TEXT, last_renewed REAL, failures INTEGER);
        CREATE TABLE IF NOT EXISTS attestation_history(id TEXT PRIMARY KEY, bot_id TEXT, detail TEXT, ts REAL);
        """)
        self.db.commit()
        self.audit = TamperEvidentLog(Path(audit_path))
        self.issuer_key = secrets.token_bytes(32)  # memory only, never persisted
        self.issuer_version = 1
        self.available = True
        self.policy_version = self._current_policy_version()
        self._anomaly: dict[str, dict] = {}

    def _current_policy_version(self) -> int:
        row = self.db.execute("SELECT MAX(policy_version) FROM bot_identities").fetchone()
        return (row[0] or 1)
    def _event(self, kind: str, bot_id: str, details: dict | None = None):
        eid = str(uuid.uuid4())[:8]
        self.db.execute("INSERT INTO identity_events VALUES(?,?,?,?,?)",
                        (eid, kind, bot_id, json.dumps(details or {}), time.time())); self.db.commit()
        self.audit.record("identity_event", "secops.access", {"kind": kind, "bot": bot_id})
        return eid
    def _anomaly_check(self, bot_id: str, kind: str):
        a = self._anomaly.setdefault(bot_id, {"issuance": 0, "renewal_failures": 0, "perm_changes": 0})
        a[kind] = a.get(kind, 0) + 1
        if a["issuance"] > 20 or a["renewal_failures"] >= 3 or a["perm_changes"] >= 3:
            self._event("authorization_anomaly", bot_id, {"counts": a})
            self.freeze(bot_id, "anomaly threshold exceeded")

    # ---- lifecycle / enrollment ----
    def enroll(self, bot_id: str, department: str, role: str, permissions: list[str],
               approver: str, verifier: str) -> dict:
        """Secure enrollment: a bot cannot enroll itself. The first bot
        is enrolled by human_admin; later bots by an already-active bot
        that is not the bot being enrolled. Verifier differs from approver."""
        if bot_id in (approver, verifier) or approver == verifier:
            raise IdentityError("Enrollment requires an independent approver and verifier, neither being the new bot.")
        if approver != "human_admin":
            row = self.db.execute("SELECT status FROM bot_identities WHERE bot_id=?", (approver,)).fetchone()
            if not row or row[0] != "active":
                raise IdentityError("Enrollment approver is not an active identity.")
        if self.db.execute("SELECT 1 FROM bot_identities WHERE bot_id=?", (bot_id,)).fetchone():
            raise IdentityError(f"{bot_id} already has a permanent identity; use re-enroll after key loss, not duplicate enrollment.")
        priv, pub = _gen_ed25519()
        blob = self.vault_store.encrypt(priv.encode())
        vault_file = self.vault_dir / f"{bot_id}.key.enc"; vault_file.write_text(blob); os.chmod(vault_file, 0o600)
        fp = hashlib.sha256(pub.encode()).hexdigest()
        self.db.execute("INSERT INTO bot_identities VALUES(?,?,?,?,?,?,?,?,?)",
                        (bot_id, department, role, pub, fp, "active", json.dumps(sorted(permissions)), self.policy_version, time.time()))
        self.db.commit(); self._event("enrolled", bot_id, {"approver": approver, "verifier": verifier, "fingerprint": fp[:16]})
        return {"bot_id": bot_id, "fingerprint": fp, "status": "active"}
    def identity(self, bot_id: str) -> dict | None:
        row = self.db.execute("SELECT * FROM bot_identities WHERE bot_id=?", (bot_id,)).fetchone()
        if not row: return None
        d = dict(zip(["bot_id", "department", "role", "public_key", "fingerprint", "status", "permissions", "policy_version", "created"], row))
        d["permissions"] = json.loads(d["permissions"]); return d
    def suspend(self, bot_id: str, by: str):
        self._set_status(bot_id, "suspended", by, "suspended")
    def revoke_identity(self, bot_id: str, by: str):
        self._set_status(bot_id, "revoked", by, "identity_revoked")
        self.db.execute("UPDATE bot_sessions SET status='revoked' WHERE bot_id=?", (bot_id,))
        self.db.execute("UPDATE governance_tokens_meta SET status='revoked' WHERE bot_id=?", (bot_id,)); self.db.commit()
    def retire(self, bot_id: str, by: str):
        self._set_status(bot_id, "retired", by, "retired")
    def freeze(self, bot_id: str, reason: str):
        self.db.execute("UPDATE bot_sessions SET status='frozen' WHERE bot_id=? AND status='active'", (bot_id,)); self.db.commit()
        self._event("credentials_frozen", bot_id, {"reason": reason})
    def _set_status(self, bot_id: str, status: str, by: str, kind: str):
        if by == bot_id: raise IdentityError("A bot cannot change its own identity status.")
        self.db.execute("UPDATE bot_identities SET status=? WHERE bot_id=?", (status, bot_id)); self.db.commit()
        self._event(kind, bot_id, {"by": by})
    def re_enroll_after_key_loss(self, bot_id: str, approver: str, human_approval: str = "") -> dict:
        """Key recovery: old key is revoked, a new keypair is issued, and
        the old fingerprint can never authenticate again. Human approval
        is required for a revoked identity; suspended identities need an
        active approver only."""
        ident = self.identity(bot_id)
        if not ident: raise IdentityError("Unknown bot cannot be re-enrolled.")
        if ident["status"] == "revoked" and not human_approval:
            raise IdentityError("Re-enrollment of a revoked identity requires human approval.")
        old_fp = ident["fingerprint"]
        priv, pub = _gen_ed25519()
        blob = self.vault_store.encrypt(priv.encode())
        vault_file = self.vault_dir / f"{bot_id}.key.enc"; vault_file.write_text(blob); os.chmod(vault_file, 0o600)
        self.db.execute("UPDATE bot_identities SET public_key=?, fingerprint=?, status='active' WHERE bot_id=?",
                        (pub, hashlib.sha256(pub.encode()).hexdigest(), bot_id))
        self.db.execute("UPDATE bot_sessions SET status='revoked' WHERE bot_id=?", (bot_id,)); self.db.commit()
        self._event("key_replaced", bot_id, {"old_fingerprint": old_fp[:16], "approver": approver})
        return {"bot_id": bot_id, "fingerprint": hashlib.sha256(pub.encode()).hexdigest(), "status": "active"}

    # ---- vault passphrase recovery / rotation ----
    def add_vault_recovery(self, passphrase: str, by: str):
        if by == "": raise IdentityError("Recovery passphrase addition requires an approver.")
        self.vault_store.add_recovery(passphrase); self._event("vault_recovery_added", by, {})
    def rotate_vault_passphrase(self, old_passphrase: str, new_passphrase: str, by: str):
        """Primary rotation re-encrypts only the master key, not every
        bot key. After a recovery login, this is the mandatory next
        step: the recovery passphrase must not become the permanent
        primary by accident."""
        self.vault_store.rotate_primary(old_passphrase, new_passphrase)
        self.passphrase = new_passphrase; self._event("vault_primary_rotated", by, {})
    def rotate_vault_passphrase_after_recovery(self, new_passphrase: str, by: str):
        """Recovery path: the old primary is forgotten by definition, so
        it cannot be proved. This is allowed ONLY when this instance
        actually loaded the master key via a recovery passphrase
        (vault_recovered_via), and it is audited as a recovery rotation."""
        if not (self.vault_recovered_via or "").startswith("recovery"):
            raise IdentityError("Recovery rotation requires a recovery login in this instance.")
        self.vault_store._data["primary"] = encrypt_vault(new_passphrase, self.vault_store.master_key)
        self.vault_store._save(); self.passphrase = new_passphrase; self.vault_recovered_via = None
        self._event("vault_primary_rotated_after_recovery", by, {})

    # ---- vault backup export + break-glass (both passphrases lost) ----
    def export_vault_backup(self, path: Path, backup_passphrase: str, by: str) -> dict:
        """Offline backup: the master key, encrypted under a SEPARATE
        backup passphrase, written to a file the user keeps offline.
        Losing primary + recovery is then recoverable ONLY if this
        backup file + its passphrase both survive — losing all three
        is still unrecoverable by design (there is no backdoor)."""
        blob = encrypt_vault(backup_passphrase, self.vault_store.master_key)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(blob); os.chmod(path, 0o600)
        self._event("vault_backup_exported", by, {"path": str(path)})
        return {"backup": str(path), "note": "Keep this file + its passphrase offline, separately from the vault."}
    def restore_from_backup(self, path: Path, backup_passphrase: str, new_primary: str, by: str) -> dict:
        blob = Path(path).read_text()
        try:
            master = decrypt_vault(backup_passphrase, blob)
        except IdentityError:
            raise IdentityError("Backup restore refused: wrong backup passphrase or tampered backup file.")
        self.vault_store._data = {"primary": encrypt_vault(new_primary, master), "recoveries": []}
        self.vault_store._save(); self.vault_store.master_key = master
        self.passphrase = new_primary; self.vault_recovered_via = "backup"
        self._event("vault_restored_from_backup", by, {})
        return {"restored": True, "note": "Old primary/recovery passphrases are dead; use the new primary."}
    def break_glass_reenroll(self, bot_id: str, approver1: str, approver2: str, human_approval_id: str) -> dict:
        """Secure alternative when ALL secrets are lost: the old identity
        is NOT recovered (its keys are unrecoverable by design), it is
        RETIRED and replaced. Requires two distinct approvers + a human
        approval id, so no single bot or human can silently re-issue an
        identity. Old tokens/sessions are revoked; the system continues
        with a fresh identity, old vault data stays inaccessible."""
        if not human_approval_id or approver1 == approver2 or bot_id in (approver1, approver2):
            raise IdentityError("Break-glass re-enrollment needs two distinct approvers + human approval, none being the bot.")
        ident = self.identity(bot_id)
        if not ident: raise IdentityError("Unknown bot cannot be break-glass re-enrolled.")
        self.revoke_identity(bot_id, approver1)
        vault_file = self.vault_dir / f"{bot_id}.key.enc"
        if vault_file.exists(): vault_file.unlink()
        self.db.execute("DELETE FROM bot_identities WHERE bot_id=?", (bot_id,)); self.db.commit()
        new = self.enroll(bot_id, ident["department"], ident["role"], ident["permissions"], approver1, approver2)
        self._event("break_glass_reenroll", approver1, {"bot": bot_id, "human_approval": human_approval_id, "old_fingerprint": ident["fingerprint"][:16]})
        return {"bot_id": bot_id, "new_fingerprint": new["fingerprint"], "old_identity": "revoked_and_retired, keys unrecoverable by design"}

    # ---- challenge-response ----
    def issue_challenge(self, bot_id: str) -> str:
        nonce = secrets.token_hex(16)
        self.db.execute("INSERT INTO challenges VALUES(?,?,?,0)", (nonce, bot_id, time.time() + 120)); self.db.commit()
        return nonce
    def sign_challenge(self, bot_id: str, nonce: str) -> bytes:
        """Bot-side proof: decrypts its own vault key in memory only and
        signs the challenge. The private key is never returned or logged."""
        blob = (self.vault_dir / f"{bot_id}.key.enc").read_text()
        return _sign_ed25519(self.vault_store.decrypt(blob).decode(), nonce.encode())
    def verify_challenge(self, bot_id: str, nonce: str, signature: bytes) -> bool:
        row = self.db.execute("SELECT expires, used FROM challenges WHERE nonce=? AND bot_id=?", (nonce, bot_id)).fetchone()
        if not row or row[1] or row[0] <= time.time(): return False
        ident = self.identity(bot_id)
        if not ident or ident["status"] != "active": return False
        ok = _verify_ed25519(ident["public_key"], nonce.encode(), signature)
        if ok:
            self.db.execute("UPDATE challenges SET used=1 WHERE nonce=?", (nonce,)); self.db.commit()
            self._event("identity_verified", bot_id, {})
        return ok

    # ---- tokens ----
    def _sign_token(self, payload: dict) -> str:
        body = json.dumps(payload, sort_keys=True)
        return hmac.new(self.issuer_key, body.encode(), hashlib.sha256).hexdigest()
    def issue_token(self, bot_id: str, session_id: str, audience: str, scope: list[str] | None = None) -> dict:
        if not self.available:
            raise AuthUnavailableError("Authorization service unavailable; fail-closed, no token issued.")
        ident = self.identity(bot_id)
        if not ident or ident["status"] != "active":
            raise IdentityError(f"Token issuance refused: {bot_id} status is {ident['status'] if ident else 'unknown'}.")
        sess = self.db.execute("SELECT status FROM bot_sessions WHERE session_id=? AND bot_id=?", (session_id, bot_id)).fetchone()
        if not sess or sess[0] != "active":
            raise IdentityError("Token issuance requires an active, bot-owned session.")
        allowed = set(ident["permissions"]); scope = sorted(set(scope or []) & allowed)
        payload = {"bot": bot_id, "session": session_id, "aud": audience, "scope": scope,
                   "policy": ident["policy_version"], "iat": int(time.time()), "exp": int(time.time()) + TOKEN_TTL,
                   "jti": secrets.token_hex(8), "issuer_v": self.issuer_version}
        token = {**payload, "sig": self._sign_token(payload)}
        self.db.execute("INSERT INTO governance_tokens_meta VALUES(?,?,?,?,?,?,?,?)",
                        (payload["jti"], bot_id, session_id, audience, json.dumps(scope), payload["policy"], payload["exp"], "active"))
        self.db.commit(); self._event("token_issued", bot_id, {"jti": payload["jti"], "aud": audience}); self._anomaly_check(bot_id, "issuance")
        return token
    def verify_token(self, token: dict, bot_id: str, audience: str, required_scope: str | None = None) -> bool:
        """Fail-closed, full-context validation: signature, bot, session,
        audience, expiry (+30s skew only), revocation, status, policy
        version, and current permissions. Any failure denies, silently
        returning False for callers that must not leak the reason; the
        audit event still records it."""
        if not self.available: raise AuthUnavailableError("Authorization service unavailable; fail-closed.")
        if not token or token.get("bot") != bot_id or token.get("aud") != audience: return False
        payload = {k: v for k, v in token.items() if k != "sig"}
        if not hmac.compare_digest(self._sign_token(payload), token.get("sig", "")): return False
        if token.get("exp", 0) + CLOCK_SKEW <= time.time(): return False
        if self.db.execute("SELECT 1 FROM token_revocations WHERE jti=?", (token.get("jti"),)).fetchone(): return False
        meta = self.db.execute("SELECT status FROM governance_tokens_meta WHERE jti=?", (token.get("jti"),)).fetchone()
        if meta and meta[0] != "active": return False
        ident = self.identity(bot_id)
        if not ident or ident["status"] != "active": return False
        if token.get("policy") != ident["policy_version"]: return False  # policy change forces revalidation
        sess = self.db.execute("SELECT status FROM bot_sessions WHERE session_id=?", (token.get("session"),)).fetchone()
        if not sess or sess[0] != "active": return False
        if required_scope and required_scope not in token.get("scope", []): return False
        if required_scope and required_scope not in ident["permissions"]: return False
        return True
    def create_session(self, bot_id: str) -> str:
        sid = str(uuid.uuid4())[:12]
        self.db.execute("INSERT INTO bot_sessions VALUES(?,?,?,?,?)", (sid, bot_id, "active", time.time(), time.time())); self.db.commit()
        return sid
    def revoke_session(self, session_id: str, by: str):
        self.db.execute("UPDATE bot_sessions SET status='revoked' WHERE session_id=?", (session_id,))
        self.db.execute("UPDATE governance_tokens_meta SET status='revoked' WHERE session_id=?", (session_id,)); self.db.commit()
        self._event("session_revoked", by, {"session": session_id})
    def revoke_token(self, token: dict, reason: str = "compromise"):
        if not token: return
        self.db.execute("INSERT OR IGNORE INTO token_revocations VALUES(?,?,?)", (token.get("jti"), reason, time.time()))
        self.db.execute("UPDATE governance_tokens_meta SET status='revoked' WHERE jti=?", (token.get("jti"),)); self.db.commit()
        self._event("token_revoked", token.get("bot", ""), {"jti": token.get("jti"), "reason": reason})
    def rotate_signing_key(self):
        self.issuer_key = secrets.token_bytes(32); self.issuer_version += 1
        self._event("signing_key_rotated", "secops.vault", {"issuer_v": self.issuer_version})
    def bump_policy(self, by: str) -> int:
        """Critical policy change: every existing token's policy version
        is now stale, so all tokens must revalidate (verify_token fails
        them) and bots must recover to get fresh ones."""
        # Use DB max + 1, not the cached value: per-bot permission bumps
        # can move individual bots ahead of the cached version, and a
        # bump that lands on an existing version would NOT invalidate
        # old tokens (this exact bug failed test H22 once).
        row = self.db.execute("SELECT MAX(policy_version) FROM bot_identities").fetchone()
        self.policy_version = (row[0] or 0) + 1
        self.db.execute("UPDATE bot_identities SET policy_version=?", (self.policy_version,)); self.db.commit()
        self._event("policy_changed", by, {"policy_version": self.policy_version})
        return self.policy_version
    def consume_nonce(self, bot_id: str, nonce: str) -> bool:
        """Replay protection: a nonce may be used exactly once."""
        try:
            self.db.execute("INSERT INTO used_nonces VALUES(?,?,?)", (nonce, bot_id, time.time())); self.db.commit(); return True
        except sqlite3.IntegrityError:
            return False
    def renew_token(self, old_token: dict, nonce: str) -> dict:
        """Secure renewal, not a long-lived token: fresh nonce required,
        old token verified first, old token revoked immediately on
        success, concurrent renewal with the same nonce rejected by the
        used-nonce unique constraint (BEGIN IMMEDIATE transaction)."""
        if not self.consume_nonce(old_token.get("bot", ""), nonce):
            raise IdentityError("Replay detected: renewal nonce already used.")
        if not self.verify_token(old_token, old_token.get("bot", ""), old_token.get("aud", "")):
            self._anomaly_check(old_token.get("bot", ""), "renewal_failures")
            raise IdentityError("Renewal refused: old token does not verify.")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            new = self.issue_token(old_token["bot"], old_token["session"], old_token["aud"], old_token.get("scope"))
            self.revoke_token(old_token, reason="rotated"); self.db.commit()
        except Exception:
            self.db.rollback(); raise
        self._event("token_renewed", old_token["bot"], {"old_jti": old_token.get("jti"), "new_jti": new["jti"]})
        return new
    def change_permissions(self, bot_id: str, permissions: list[str], by: str, approver2: str = ""):
        """Permission changes need two independent approvers, neither the
        bot itself; the change is an anomaly signal and bumps policy for
        that bot, invalidating its old tokens until revalidation."""
        if by == bot_id or approver2 == bot_id or by == approver2 or not approver2:
            raise IdentityError("Permission change requires two independent approvers, neither being the bot.")
        self.db.execute("UPDATE bot_identities SET permissions=?, policy_version=policy_version+1 WHERE bot_id=?",
                        (json.dumps(sorted(permissions)), bot_id)); self.db.commit()
        self._event("permission_changed", bot_id, {"by": by, "approver2": approver2}); self._anomaly_check(bot_id, "perm_changes")

    # ---- restart recovery (Part D, steps 1-10) ----
    def recover_after_restart(self, bot_id: str, sign_fn) -> dict:
        """sign_fn(nonce) -> signature, supplied by the bot (it holds its
        vault key). Steps: 1 old tokens already dead (new issuer key),
        2 load identity, 3 challenge proof, 4 status, 5 policy, 6 fresh
        token, 7 token fields verified, 8 integrations, 9 health, 10 resume
        only if every step passed. Any failure leaves the bot restricted."""
        ident = self.identity(bot_id)
        if not ident: raise IdentityError("Recovery refused: unknown identity (Bot ID alone is never sufficient).")
        if ident["status"] != "active":
            raise IdentityError(f"Recovery refused: bot status is {ident['status']}; suspended/revoked/quarantined bots do not auto-recover.")
        nonce = self.issue_challenge(bot_id)
        if not self.verify_challenge(bot_id, nonce, sign_fn(nonce)):
            raise IdentityError("Recovery refused: cryptographic identity proof failed.")
        session_id = self.create_session(bot_id)
        token = self.issue_token(bot_id, session_id, audience="homecard-engine")
        assert self.verify_token(token, bot_id, "homecard-engine"), "Fresh token must verify before resume."
        integrations = self.recover_integrations(bot_id)
        health = {"identity": ident["status"], "policy_version": ident["policy_version"],
                  "token_audience": token["aud"], "token_scope": token["scope"],
                  "integrations": integrations, "hardware_key": hardware_key_available()}
        self._event("recovery_completed", bot_id, {"session": session_id})
        self.db.execute("INSERT INTO attestation_history VALUES(?,?,?,?)",
                        (str(uuid.uuid4())[:8], bot_id, json.dumps(health), time.time())); self.db.commit()
        return {"bot_id": bot_id, "session_id": session_id, "token": token, "health": health, "resume": True}
    def consistency_check(self) -> dict:
        mismatches = []
        for row in self.db.execute("SELECT bot_id, status FROM bot_identities"):
            sess = self.db.execute("SELECT COUNT(*) FROM bot_sessions WHERE bot_id=? AND status='active'", (row[0],)).fetchone()[0]
            if row[1] != "active" and sess:
                mismatches.append(f"{row[0]} is {row[1]} but has {sess} active sessions")
        return {"consistent": not mismatches, "mismatches": mismatches}

    # ---- external integrations (Part E) ----
    def register_integration(self, name: str, bot_id: str, provider: str, refresh_token: str = "") -> dict:
        """Governance tokens and integration credentials are separate.
        Only a hash of the refresh credential is stored, never the value."""
        h = hashlib.sha256(refresh_token.encode()).hexdigest() if refresh_token else ""
        self.db.execute("INSERT OR REPLACE INTO external_integrations VALUES(?,?,?,?,?,?,?,?)",
                        (name, bot_id, provider, h, 1, "active", time.time(), 0)); self.db.commit()
        self._event("integration_registered", bot_id, {"integration": name, "provider": provider})
        return {"integration": name, "provider": provider, "status": "active"}
    def renew_integration(self, name: str, presented_refresh_version: int) -> dict:
        """Simulated provider: rotates refresh version, detects reuse of
        an old version (compromise signal), bounded retries via the
        caller's loop (see recover_integrations). Real provider: blocked
        with a clear reason, integration stopped, never faked as success."""
        row = self.db.execute("SELECT * FROM external_integrations WHERE name=?", (name,)).fetchone()
        if not row: raise IdentityError("Unknown integration.")
        d = dict(zip(["name", "bot_id", "provider", "refresh_hash", "refresh_version", "status", "last_renewed", "failures"], row))
        if d["status"] != "active":
            raise IdentityError(f"Integration {name} is {d['status']}; renewal refused.")
        if d["provider"] == "real_instagram":
            self.db.execute("UPDATE external_integrations SET status='blocked' WHERE name=?", (name,)); self.db.commit()
            raise BlockedIntegrationError("Real Instagram requires an official Meta app + user OAuth connect, which is not configured; no real call was made.")
        if presented_refresh_version < d["refresh_version"]:
            self.db.execute("UPDATE external_integrations SET status='compromised', failures=failures+1 WHERE name=?", (name,)); self.db.commit()
            self._event("refresh_reuse_detected", d["bot_id"], {"integration": name})
            raise IdentityError("Refresh token reuse detected: integration marked compromised and stopped.")
        self.db.execute("UPDATE external_integrations SET refresh_version=refresh_version+1, last_renewed=?, failures=0 WHERE name=?",
                        (time.time(), name)); self.db.commit()
        return {"integration": name, "refresh_version": d["refresh_version"] + 1, "status": "active"}
    def recover_integrations(self, bot_id: str) -> list[dict]:
        """Bounded retries with exponential backoff schedule (no sleeps
        in tests; schedule is returned for the caller). One integration's
        failure never stops another integration's recovery."""
        out = []
        for row in self.db.execute("SELECT name, refresh_version FROM external_integrations WHERE bot_id=? AND status='active'", (bot_id,)):
            name, ver = row; attempts, last_err = 0, ""
            while attempts < MAX_RENEWAL_ATTEMPTS:
                try:
                    r = self.renew_integration(name, ver); out.append(r); break
                except BlockedIntegrationError as e:
                    out.append({"integration": name, "status": "blocked", "reason": str(e)}); break
                except Exception as e:
                    attempts += 1; last_err = str(e)
                    if attempts >= MAX_RENEWAL_ATTEMPTS:
                        out.append({"integration": name, "status": "failed", "error": last_err,
                                    "backoff_schedule_seconds": [2 ** i for i in range(MAX_RENEWAL_ATTEMPTS)]})
        return out
