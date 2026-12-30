"""Crypto + audit unit tests."""
import os

from app.services.audit import AuditLogger, get_audit_logger
from app.services.crypto import decrypt, encrypt


# ---------- crypto ----------

def test_encrypt_decrypt_roundtrip():
    plaintext = "sk-langfuse-secret-123456"
    ciphertext = encrypt(plaintext)
    assert ciphertext != plaintext
    assert ciphertext  # Non-empty
    assert decrypt(ciphertext) == plaintext


def test_encrypt_empty():
    assert encrypt("") == ""
    assert decrypt("") == ""


def test_decrypt_invalid_returns_empty():
    assert decrypt("not-a-valid-ciphertext") == ""


def test_master_key_env_override(monkeypatch):
    """Setting a different MASTER_KEY should cause decryption to fail."""
    monkeypatch.setenv("YUNXUAN_MASTER_KEY", "key-A")
    # Reload the module-level key
    import app.services.crypto as crypto_mod
    crypto_mod._master_key = None

    ciphertext = encrypt("hello")
    assert decrypt(ciphertext) == "hello"

    # After switching keys, decryption fails
    monkeypatch.setenv("YUNXUAN_MASTER_KEY", "key-B")
    crypto_mod._master_key = None
    assert decrypt(ciphertext) == ""

    # Restore
    monkeypatch.delenv("YUNXUAN_MASTER_KEY", raising=False)
    crypto_mod._master_key = None


# ---------- audit ----------

def test_audit_writes_file(tmp_path):
    audit = AuditLogger(log_dir=str(tmp_path), enabled=True)
    audit.log(
        "golden_case_created",
        tenant_id=1,
        description="created golden case",
        details={"slug": "beijing-weather", "api_key": "sk-secret-123"},
    )
    # Read back
    log_file = list(tmp_path.glob("audit_*.log"))[0]
    content = log_file.read_text()
    assert "golden_case_created" in content
    assert "beijing-weather" in content
    # Sensitive fields are redacted
    assert "sk-secret-123" not in content
    assert "REDACTED" in content


def test_audit_disabled(tmp_path):
    audit = AuditLogger(log_dir=str(tmp_path), enabled=False)
    audit.log("anything", description="should not write")
    assert list(tmp_path.glob("*.log")) == []


def test_audit_singleton():
    a1 = get_audit_logger()
    a2 = get_audit_logger()
    assert a1 is a2
