"""Verschlüsselung der Daten mit dem gemeinsamen Passwort.

PBKDF2-SHA256 -> AES-256-GCM. Kompatibel mit WebCrypto im Browser (docs/app.js).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ITERATIONS = 310_000


def derive_key(password: str, salt_b64: str, iterations: int = ITERATIONS) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), base64.b64decode(salt_b64), iterations, 32)


def new_salt() -> str:
    return base64.b64encode(os.urandom(16)).decode()


def encrypt_json(key: bytes, obj) -> dict:
    iv = os.urandom(12)
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ct = AESGCM(key).encrypt(iv, data, None)
    return {"v": 1, "iv": base64.b64encode(iv).decode(), "ct": base64.b64encode(ct).decode()}


def decrypt_json(key: bytes, box: dict):
    pt = AESGCM(key).decrypt(base64.b64decode(box["iv"]), base64.b64decode(box["ct"]), None)
    return json.loads(pt.decode("utf-8"))
