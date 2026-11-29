"""Django model field that stores Fernet ciphertext and returns plaintext in application code."""
from django.db import models

from .security import decrypt_sensitive_value, encrypt_sensitive_value


class EncryptedCharField(models.CharField):
    description = "Encrypted character data"

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        return encrypt_sensitive_value(value)

    def from_db_value(self, value, expression, connection):
        return decrypt_sensitive_value(value)
