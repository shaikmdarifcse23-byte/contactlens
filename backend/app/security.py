"""Encryption at rest, keyed hashing, API keys."""
import hashlib
import hmac
import secrets

from cryptography.fernet import Fernet

from . import config

if not config.FERNET_KEY or not config.HMAC_KEY:
    raise RuntimeError("Set FERNET_KEY and HMAC_KEY in .env (see README).")

_fernet = Fernet(config.FERNET_KEY.encode())


def normalize(kind: str, value: str) -> str:
    value = value.strip()
    if kind in ("work_email", "email"):
        return value.lower()
    return value  # phones are normalized to E.164 before they get here


def vhash(value: str) -> str:
    """HMAC, not a plain hash: phone numbers are too few to resist enumeration."""
    return hmac.new(config.HMAC_KEY.encode(), value.encode(), hashlib.sha256).hexdigest()


def encrypt(value: str) -> bytes:
    return _fernet.encrypt(value.encode())


def decrypt(blob: bytes) -> str:
    return _fernet.decrypt(blob).decode()


def new_api_key() -> str:
    return "cl_" + secrets.token_urlsafe(32)


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()
