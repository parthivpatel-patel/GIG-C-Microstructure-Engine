#!/usr/bin/env python3
"""Compare GIG frame counts with the pinned independent itch-replay count report."""
import argparse
import hashlib
import json
from pathlib import Path
import re

MAX_REPORT = 32 * 1024


def read_report(path):
    with Path(path).open('rb') as stream:
        body = stream.read(MAX_REPORT + 1)
    if not 0 < len(body) <= MAX_REPORT:
        raise ValueError('report_size')
    return body


def compare(scan, reference, source_sha256):
    if not re.fullmatch('[a-f0-9]{64}', source_sha256):
        raise ValueError('expected_decoded_identity')
    def unique(entries):
        result = dict(entries)
        if len(result) != len(entries):
            raise ValueError('duplicate_scan_key')
        return result

    packet = json.loads(scan, object_pairs_hook=unique)
    if (type(packet) is not dict or packet.get('schema') != 'gig.itch.frame_scan.v1'
            or packet.get('decoded_sha256') != source_sha256):
        raise ValueError('scan_identity')
    counts = packet.get('type_byte_counts')
    total = packet.get('record_count')
    if (type(total) is not int or not 1 <= total <= 400_000_000 or type(counts) is not dict
            or not 1 <= len(counts) <= 256 or any(
                not re.fullmatch('0|[1-9][0-9]{0,2}', k) or int(k) > 255
                or type(v) is not int or not 1 <= v <= total for k,v in counts.items())
            or sum(counts.values()) != total):
        raise ValueError('scan_counts')
    independent = {}
    messages = None
    rejection = False
    for line in reference.decode('ascii').splitlines():
        match = re.fullmatch(r'([!-~])\s+([1-9][0-9]{0,8}) *', line)
        if match:
            key = str(ord(match[1]))
            if key in independent:
                raise ValueError('reference_duplicate')
            independent[key] = int(match[2])
        elif match := re.fullmatch(r'messages\s+([1-9][0-9]{0,8}) *', line):
            if messages is not None:
                raise ValueError('reference_duplicate')
            messages = int(match[1])
        elif re.match(r'^(unknown|malformed)\s|^warning: [0-9]+ trailing bytes', line):
            rejection = True
    if messages is None or not independent:
        raise ValueError('reference_counts_missing')
    matches = not rejection and messages == total and independent == counts
    return {'schema':'gig.itch.frame_count_comparison.v1',
            'status':'COUNTS_AGREE' if matches else 'COUNTS_DIFFER_OR_REFERENCE_REJECTED',
            'decoded_sha256':source_sha256,
            'scan_sha256':hashlib.sha256(scan).hexdigest(),
            'reference_report_sha256':hashlib.sha256(reference).hexdigest(),
            'gig_record_count':total,'reference_message_count':messages,
            'reference_input_identity_embedded':False,'l3_compared':False,
            'exchange_certified':False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('gig_scan')
    parser.add_argument('independent_counts')
    parser.add_argument('--decoded-sha256', required=True)
    args = parser.parse_args()
    try:
        receipt = compare(read_report(args.gig_scan), read_report(args.independent_counts),
                          args.decoded_sha256)
    except (OSError, UnicodeError, ValueError, RecursionError):
        parser.exit(2, 'Private comparison inputs refused.\n')
    print(json.dumps(receipt,sort_keys=True))
    return 0 if receipt['status'] == 'COUNTS_AGREE' else 1


if __name__=='__main__':
    raise SystemExit(main())
