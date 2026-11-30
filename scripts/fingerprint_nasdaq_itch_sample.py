#!/usr/bin/env python3
"""Fingerprint the official December 30, 2019 ITCH sample in private storage."""

import argparse
import gzip
import hashlib
import os
from pathlib import Path
import stat
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from terminal.verification.artifacts import digest, write_private

NAME = '12302019.NASDAQ_ITCH50.gz'
SOURCE_URL = 'https://emi.nasdaq.com/ITCH/Nasdaq%20ITCH/' + NAME
PUBLISHED_BYTES = 3_524_013_057
MAX_DECODED_BYTES = 12 * 1024**3
BLOCK_BYTES = 1024**2


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_uid, info.st_mode,
            info.st_nlink, info.st_mtime_ns, info.st_ctime_ns)


def _open_sample(path):
    # Open every directory component relative to a pinned descriptor. Keep
    # this local workflow usable without the optional Python native extension.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory = os.open(path.anchor, flags)
    try:
        for component in path.parts[1:-1]:
            if component == '..':
                raise ValueError('private_sample_path_components')
            child = os.open(component, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        info = os.fstat(directory)
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError('private_sample_parent_required')
        return os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                       dir_fd=directory)
    finally:
        os.close(directory)


def fingerprint(path, permission_reference, expected_sha256=None, *, verify_gzip=False):
    if (not 1 <= len(permission_reference) <= 128
            or any(not 33 <= ord(c) <= 126 for c in permission_reference)):
        raise ValueError('private_permission_reference_required')
    if expected_sha256 is not None:
        digest(expected_sha256)
    if verify_gzip and expected_sha256 is None:
        raise ValueError('gzip_verification_requires_compressed_pin')
    path = Path(path).absolute()
    if path.name != NAME or path.resolve().is_relative_to(ROOT):
        raise ValueError('private_official_sample_path_required')

    with os.fdopen(_open_sample(path), 'rb') as source:
        before = os.fstat(source.fileno())
        if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.geteuid()
                or before.st_mode & 0o077 or before.st_nlink != 1):
            raise ValueError('private_regular_sample_required')
        if before.st_size != PUBLISHED_BYTES:
            raise ValueError('sample_published_size_mismatch')
        sha = hashlib.sha256()
        remaining = PUBLISHED_BYTES
        while remaining:
            block = source.read(min(BLOCK_BYTES, remaining))
            if not block:
                raise ValueError('sample_changed')
            sha.update(block)
            remaining -= len(block)
        if source.read(1) or _identity(before) != _identity(os.fstat(source.fileno())):
            raise ValueError('sample_changed')
        sha256 = sha.hexdigest()
        if expected_sha256 is not None and expected_sha256 != sha256:
            raise ValueError('sample_sha256_mismatch')
        if verify_gzip:
            source.seek(0)
            decoded_size = 0
            decoded_hash = hashlib.sha256()
            try:
                with gzip.GzipFile(fileobj=source, mode='rb') as stream:
                    while block := stream.read(min(BLOCK_BYTES, MAX_DECODED_BYTES - decoded_size + 1)):
                        decoded_size += len(block)
                        if decoded_size > MAX_DECODED_BYTES:
                            raise ValueError('sample_gzip_expansion_budget')
                        decoded_hash.update(block)
            except (OSError, EOFError, zlib.error) as error:
                raise ValueError('sample_gzip_integrity') from error
            if _identity(before) != _identity(os.fstat(source.fileno())):
                raise ValueError('sample_changed')
    receipt = {
        'schema': 'gig.itch.private_sample_fingerprint.v1',
        'source_url': SOURCE_URL,
        'sample_session': '2019-12-30',
        'bytes': PUBLISHED_BYTES,
        'sha256': sha256,
        'operator_pin_matched': expected_sha256 is not None,
        'permission_basis': 'operator-supplied attestation',
        'permission_reference': permission_reference,
        'publisher_digest_verified': False,
        'decoded': False,
        'full_l3_complete': False,
    }
    if verify_gzip:
        receipt.update(schema='gig.itch.private_sample_gzip_receipt.v1', decoded=True,
                       decoded_bytes=decoded_size, decoded_sha256=decoded_hash.hexdigest(),
                       decoded_file_written=False, itch_frames_validated=False)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--permission-reference', required=True)
    parser.add_argument('--expected-sha256')
    parser.add_argument('--verify-gzip', action='store_true',
                        help='When local processing is authorized, verify gzip integrity without writing a decoded file.')
    parser.add_argument('--receipt', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.receipt.resolve().is_relative_to(ROOT):
            raise ValueError('private_receipt_path_required')
        result = fingerprint(args.source, args.permission_reference, args.expected_sha256,
                             verify_gzip=args.verify_gzip)
        write_private(args.receipt, result)
    except (OSError, ValueError, NotImplementedError):
        parser.exit(2, 'Private sample fingerprint refused.\n')
    print('Private sample fingerprint written.')


if __name__ == '__main__':
    main()
