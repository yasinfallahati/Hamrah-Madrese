"""Database field that keeps secrets (SMS panel API keys) encrypted at rest."""
import base64
import hashlib
import logging

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import models

log = logging.getLogger("deputy.fields")

PREFIX = "enc1:"
PLAIN_MAX_LENGTH = 255


def _fernet():
    secret = settings.SMS_ENCRYPTION_KEY or settings.SECRET_KEY
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))


def encrypt(value):
    return PREFIX + _fernet().encrypt(value.encode()).decode()


def decrypt(value):
    """Plain text; values saved before encryption pass through, unreadable ones become empty."""
    if not value.startswith(PREFIX):
        return value
    try:
        return _fernet().decrypt(value[len(PREFIX):].encode()).decode()
    except InvalidToken:
        log.error("An encrypted API key could not be read; SECRET_KEY or SMS_ENCRYPTION_KEY has changed.")
        return ""


class EncryptedCharField(models.CharField):
    """max_length sizes the database column, which must fit the encrypted text."""

    def from_db_value(self, value, expression, connection):
        return decrypt(value) if value else value

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        return encrypt(value) if value else value

    def formfield(self, **kwargs):
        return super().formfield(**{"max_length": PLAIN_MAX_LENGTH, **kwargs})
