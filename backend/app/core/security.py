"""Symmetric token encryption helpers (Fernet) for storing OAuth/API tokens at rest."""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings, get_settings


def _build_fernet(settings: Settings | None = None) -> Fernet:
    cfg = settings or get_settings()
    raw_key = (cfg.token_encryption_key or "").strip()
    if raw_key:
        try:
            return Fernet(raw_key.encode("utf-8"))
        except (ValueError, TypeError):
            pass
    seed = (raw_key or cfg.secret_key or "dev-secret-key-change-me").encode("utf-8")
    derived = base64.urlsafe_b64encode(hashlib.sha256(seed).digest())
    return Fernet(derived)


def encrypt_token(plaintext: str, settings: Settings | None = None) -> str:
    """Encrypt a secret token for database persistence."""
    if not plaintext:
        return ""
    return _build_fernet(settings).encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_token(ciphertext: str, settings: Settings | None = None) -> str:
    """Decrypt a stored token; returns input unchanged if it was stored unencrypted in dev."""
    if not ciphertext:
        return ""
    try:
        return _build_fernet(settings).decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        return ciphertext
