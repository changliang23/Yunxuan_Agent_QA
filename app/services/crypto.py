"""Credential encryption utility (ported from the main project).

Uses Fernet symmetric encryption for sensitive credentials (LLM key / Langfuse secret / webhook URL).
The master key is read from the YUNXUAN_MASTER_KEY env var; when unset, a dev default key is used with a warning.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os

logger = logging.getLogger(__name__)

_master_key: bytes | None = None


def _get_master_key() -> bytes:
    global _master_key
    if _master_key is not None:
        return _master_key

    raw = os.getenv("YUNXUAN_MASTER_KEY", "")
    if not raw:
        raw = "yunxuan-dev-master-key-change-in-production"
        logger.warning(
            "[Crypto] YUNXUAN_MASTER_KEY not set; using the dev default key. You must configure it in production!"
        )
    digest = hashlib.sha256(raw.encode("utf-8")).digest()
    _master_key = base64.urlsafe_b64encode(digest)
    return _master_key


def encrypt(plaintext: str) -> str:
    """Encrypt plaintext and return url-safe base64 ciphertext. Returns an empty string on failure."""
    if not plaintext:
        return ""
    try:
        from cryptography.fernet import Fernet
        return Fernet(_get_master_key()).encrypt(plaintext.encode("utf-8")).decode("utf-8")
    except Exception as e:
        logger.warning(f"[Crypto] encryption failed: {e}")
        return ""


def decrypt(ciphertext: str) -> str:
    """Decrypt ciphertext. Returns an empty string on failure."""
    if not ciphertext:
        return ""
    try:
        from cryptography.fernet import Fernet
        return Fernet(_get_master_key()).decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except Exception as e:
        logger.debug(f"[Crypto] decryption failed: {e}")
        return ""
