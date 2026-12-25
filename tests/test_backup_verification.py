"""Check the upgrade backup gate without Docker or deployment keys."""
import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from powerall.backup import verify_backup


class BackupVerificationTests(unittest.TestCase):
    def setUp(self):
        self.key = AESGCM.generate_key(bit_length=256)

    def archive(self, content):
        nonce = bytes(12)
        return b'POWERALL-BACKUP-1\n' + nonce + AESGCM(self.key).encrypt(nonce, content, None)

    def verify(self, data):
        with patch('powerall.backup.read_secret', return_value=self.key.hex().encode()), \
             patch('powerall.backup.sys.stdin', SimpleNamespace(buffer=io.BytesIO(data))):
            verify_backup()

    def test_archive_spanning_multiple_chunks(self):
        self.verify(self.archive(b'PGDMP' + bytes(140000)))

    def test_incomplete_or_modified_data_is_rejected(self):
        data = self.archive(b'PGDMP' + bytes(100))
        for invalid in (data[:-1], data[:27], data[:40], data[:35] + b'bad' + data[38:]):
            with self.subTest(length=len(invalid)), self.assertRaises((InvalidTag, ValueError)):
                self.verify(invalid)

    def test_authenticated_non_postgres_content_is_rejected(self):
        with self.assertRaises(ValueError):
            self.verify(self.archive(b'wrong format'))
