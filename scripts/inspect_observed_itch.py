#!/usr/bin/env python3
"""Show bounded context from a pinned private raw ITCH BinaryFile capture."""
import argparse
from dataclasses import fields
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gig_microstructure.itch_recovery import (
    MAX_BYTES, ObservedItchContextAdmission, inspect_observed_binary_source,
)
from terminal.itch_product import digest, read_private
from terminal.verification.artifacts import decode


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True)
    parser.add_argument('--admission', required=True)
    parser.add_argument('--admission-sha256', required=True)
    args = parser.parse_args(argv)
    try:
        raw = read_private(args.admission, limit=8192)
        if digest(raw) != args.admission_sha256:
            raise ValueError('itch_observed_admission_digest')
        manifest = decode(raw, numeric_policy='exact-integer')
        if type(manifest) is not dict or set(manifest) != {
            field.name for field in fields(ObservedItchContextAdmission)
        }:
            raise ValueError('itch_observed_admission_fields')
        report = inspect_observed_binary_source(
            read_private(args.source, limit=MAX_BYTES), ObservedItchContextAdmission(**manifest),
        )
    except (ValueError, OSError, RuntimeError):
        print(json.dumps({'schema': 'gig.itch.observed_context.v1', 'status': 'REJECTED'}))
        return 1
    print(json.dumps(report, sort_keys=True))
    return 1 if report['error'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
