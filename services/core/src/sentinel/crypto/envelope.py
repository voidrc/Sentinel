"""Envelope encryption helpers for secrets at rest.

Master key is supplied externally (env or Docker secret). Each secret is
encrypted with a random data key; the data key is wrapped with the master key.
"""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
import struct
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class EnvelopeError(Exception):
    pass


@dataclass(frozen=True)
class EnvelopeContext:
    master_key: bytes


class Envelope:
    """AES-256-GCM envelope encryption using `cryptography`."""

    _VERSION = 1
    _KEY_LEN = 32
    _NONCE_LEN = 12
    _TAG_LEN = 16

    def __init__(self, master_key: bytes | str) -> None:
        if isinstance(master_key, str):
            master_key = master_key.encode("utf-8")
        if len(master_key) < self._KEY_LEN:
            master_key = hashlib.sha256(master_key).digest()
        self._ctx = EnvelopeContext(master_key=master_key)

    def encrypt(self, plaintext: str | bytes) -> str:
        if isinstance(plaintext, str):
            plaintext = plaintext.encode("utf-8")

        data_key = secrets.token_bytes(self._KEY_LEN)
        data_nonce = secrets.token_bytes(self._NONCE_LEN)
        wrap_nonce = secrets.token_bytes(self._NONCE_LEN)

        data_cipher = self._aesgcm(data_key)
        ct = data_cipher.encrypt(data_nonce, plaintext, None)

        master_key = self._derive_master(self._ctx.master_key, wrap_nonce)
        wrap_cipher = self._aesgcm(master_key)
        wrapped_key = wrap_cipher.encrypt(wrap_nonce, data_key, None)

        blob = (
            struct.pack("B", self._VERSION)
            + wrap_nonce
            + wrapped_key
            + data_nonce
            + ct
        )
        return base64.urlsafe_b64encode(blob).decode("ascii")

    def decrypt(self, token: str) -> bytes:
        try:
            blob = base64.urlsafe_b64decode(token.encode("ascii"))
        except Exception as exc:
            raise EnvelopeError("invalid envelope encoding") from exc

        min_len = (
            1 + self._NONCE_LEN + self._KEY_LEN + self._TAG_LEN
            + self._NONCE_LEN + self._TAG_LEN
        )
        if len(blob) < min_len:
            raise EnvelopeError("envelope too short")

        version = blob[0]
        if version != self._VERSION:
            raise EnvelopeError(f"unsupported envelope version {version}")

        offset = 1
        wrap_nonce = blob[offset : offset + self._NONCE_LEN]
        offset += self._NONCE_LEN
        wrapped_key = blob[offset : offset + self._KEY_LEN + self._TAG_LEN]
        offset += self._KEY_LEN + self._TAG_LEN
        data_nonce = blob[offset : offset + self._NONCE_LEN]
        offset += self._NONCE_LEN
        ct = blob[offset:]

        master_key = self._derive_master(self._ctx.master_key, wrap_nonce)
        wrap_cipher = self._aesgcm(master_key)
        try:
            data_key: bytes = wrap_cipher.decrypt(wrap_nonce, wrapped_key, None)
        except Exception as exc:
            raise EnvelopeError("envelope key unwrap failed") from exc

        data_cipher = self._aesgcm(data_key)
        try:
            plain: bytes = data_cipher.decrypt(data_nonce, ct, None)
            return plain
        except Exception as exc:
            raise EnvelopeError("envelope decryption failed") from exc

    @staticmethod
    def _derive_master(master_key: bytes, nonce: bytes) -> bytes:
        return hashlib.sha256(master_key + nonce + b"wrap").digest()

    @staticmethod
    def _aesgcm(key: bytes) -> AESGCM:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        return AESGCM(key)


def load_master_key(env_var: str = "SENTINEL_MASTER_KEY") -> bytes:
    """Load master key from env var, file, or Docker secret path."""
    raw = os.environ.get(env_var)
    if raw:
        return raw.encode("utf-8")

    path = os.environ.get(f"{env_var}_FILE")
    if path:
        return open(path, "rb").read().strip()

    default_path = "/run/secrets/sentinel_master_key"
    if os.path.exists(default_path):
        return open(default_path, "rb").read().strip()

    raise EnvelopeError(f"master key not found (set {env_var} or {env_var}_FILE)")
