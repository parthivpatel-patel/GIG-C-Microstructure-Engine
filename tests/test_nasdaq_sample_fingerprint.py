"""Authored gzip evidence only. No provider or observed data access."""
import gzip
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import fingerprint_nasdaq_itch_sample as sample


class NasdaqSampleFingerprint(unittest.TestCase):
    def inspect(self, compressed, **options):
        with tempfile.TemporaryDirectory() as private:
            path = Path(private) / sample.NAME
            path.write_bytes(compressed)
            path.chmod(0o600)
            with patch.object(sample, 'PUBLISHED_BYTES', len(compressed)):
                return sample.fingerprint(path, 'authored-fixture',
                                          hashlib.sha256(compressed).hexdigest(), **options)

    def test_gzip_receipt_is_bounded_and_leaves_no_decoded_file(self):
        compressed = gzip.compress(b'one', mtime=0) + gzip.compress(b'two', mtime=0)
        legacy = self.inspect(compressed)
        receipt = self.inspect(compressed, verify_gzip=True)
        self.assertFalse(legacy['decoded'])
        self.assertEqual(receipt['decoded_bytes'], 6)
        self.assertEqual(receipt['decoded_sha256'], hashlib.sha256(b'onetwo').hexdigest())
        self.assertFalse(receipt['decoded_file_written'])
        self.assertFalse(receipt['itch_frames_validated'])
        self.assertFalse(receipt['full_l3_complete'])

    def test_pinned_corruption_and_expansion_are_rejected(self):
        compressed = gzip.compress(b'authored', mtime=0)
        with self.assertRaisesRegex(ValueError, 'sample_gzip_integrity'):
            self.inspect(compressed[:-1], verify_gzip=True)
        with patch.object(sample, 'MAX_DECODED_BYTES', 7):
            with self.assertRaisesRegex(ValueError, 'sample_gzip_expansion_budget'):
                self.inspect(compressed, verify_gzip=True)

    def test_integrity_mode_requires_a_pin_before_access(self):
        with self.assertRaisesRegex(ValueError, 'requires_compressed_pin'):
            sample.fingerprint('/unused', 'authored-fixture', verify_gzip=True)

    def test_rejects_nonprivate_parent_and_symlink_components(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            public = root / 'public'
            public.mkdir()
            public.chmod(0o755)
            with self.assertRaisesRegex(ValueError, 'private_sample_parent_required'):
                sample.fingerprint(public / sample.NAME, 'authored-fixture')
            link = root / 'alias'
            link.symlink_to(public, target_is_directory=True)
            with self.assertRaises(OSError):
                sample.fingerprint(link / sample.NAME, 'authored-fixture')
