"""Symmetric encryption for third-party credentials stored per business (M-Pesa keys, eTIMS, SMS API keys).

The key comes from FIELD_ENCRYPTION_KEY, or is derived from SECRET_KEY when that is not set. Rotating
SECRET_KEY without setting FIELD_ENCRYPTION_KEY makes stored secrets unreadable, so production should
set FIELD_ENCRYPTION_KEY explicitly (any long random string).
"""
import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import models


def _fernet():
    secret = os.getenv("FIELD_ENCRYPTION_KEY") or settings.SECRET_KEY
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())
    return Fernet(key)


def encrypt(value: str) -> str:
    if not value:
        return ""
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return ""


class EncryptedTextField(models.TextField):
    """Stores ciphertext; Python code always sees plaintext."""

    def from_db_value(self, value, expression, connection):
        return decrypt(value) if value else value

    def get_prep_value(self, value):
        return encrypt(value) if value else value
