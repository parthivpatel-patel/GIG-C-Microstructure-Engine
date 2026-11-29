#!/usr/bin/env python3
"""Produce a private offline Institutional workspace import from supplied originals."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from terminal.stocks.disclosures import MAX_SOURCE_BYTES,reconstruct_information_table
from terminal.stocks.xbrl_instance import canonical
from terminal.verification.artifacts import read_bytes


def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('--information-table',required=True)
    parser.add_argument('--manifest',required=True)
    parser.add_argument('--expected-manifest-sha256',required=True)
    args=parser.parse_args(argv)
    try:
        manifest=read_bytes(args.manifest,4096,private=True)
        raw=read_bytes(args.information_table,MAX_SOURCE_BYTES,private=True)
        result=reconstruct_information_table(raw,manifest,args.expected_manifest_sha256)
    except (ValueError,OSError,RuntimeError):
        print('Supplied Form 13F information table or manifest rejected.',file=sys.stderr)
        return 1
    sys.stdout.buffer.write(canonical(result)+b'\n')
    return 0


if __name__=='__main__':
    raise SystemExit(main())
