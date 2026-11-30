#!/usr/bin/env python3
"""Run a pinned Nasdaq or LOBSTER validation on an approved private local machine."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NASDAQ = '12302019.NASDAQ_ITCH50.gz'
LOBSTER = 'LOBSTER_SampleFile_AAPL_2012-06-21_5.zip'
BLOCK = 1024 * 1024


def private(path, *, directory=False):
    path = path.absolute()
    if (path.resolve().is_relative_to(ROOT) or
            any(part.is_symlink() for part in (path, *path.parents))):
        raise ValueError('use a private path outside the checkout')
    info = path.stat()
    check = stat.S_ISDIR if directory else stat.S_ISREG
    if not check(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError('private directory/file must be owner-only')
    return path


def pin(path):
    sidecar = private(path.with_name(path.name + '.sha256'))
    with sidecar.open('r', encoding='ascii') as stream:
        fields = stream.read(256).strip().split()
    if len(fields) != 2 or fields[1] != path.name or not re.fullmatch('[a-f0-9]{64}', fields[0]):
        raise ValueError('invalid local SHA-256 sidecar')
    return fields[0]


def script(name, *args, **kwargs):
    subprocess.run([sys.executable, str(ROOT / 'scripts' / name), *map(str, args)],
                   check=True, **kwargs)


def lobster(args, folder, output):
    from run_lobster_validation import LOCAL_SCHEMA
    archive = private(folder / LOBSTER)
    expected = pin(archive)
    with archive.open('rb') as stream:
        raw = stream.read(32 * BLOCK + 1)
    if len(raw) > 32 * BLOCK or hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError('archive budget or pin')
    import io
    # Resolve the two CSV roles before invoking the canonical archive inspector.
    # Bound this bootstrap pass independently and keep all bytes private.
    signatures = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as zipped:
        if not 1 <= len(zipped.infolist()) <= 32:
            raise ValueError('archive member count')
        for member in zipped.infolist():
            name = member.filename.rsplit('/', 1)[-1]
            match = re.fullmatch(r'AAPL_2012-06-21_[0-9]+_[0-9]+_(message|orderbook)_5\.csv', name)
            if not match:
                continue
            role = match[1]
            if role in signatures or not 1 <= member.file_size <= 64 * BLOCK:
                raise ValueError('archive role or size')
            digest = hashlib.sha256()
            total = 0
            with zipped.open(member) as stream:
                while chunk := stream.read(BLOCK):
                    total += len(chunk)
                    if total > member.file_size:
                        raise ValueError('archive member size')
                    digest.update(chunk)
            if total != member.file_size:
                raise ValueError('archive member truncated')
            signatures[role] = digest.hexdigest()
    if set(signatures) != {'message', 'orderbook'}:
        raise ValueError('expected one AAPL message and one order-book CSV')
    manifest = output / 'lobster-manifest.json'
    manifest.write_text(json.dumps({
        'schema': LOCAL_SCHEMA, 'origin': 'observed', 'dataset': 'LOBSTER_AAPL_2012-06-21_5',
        'session': '2012-06-21', 'initialization': 'unknown',
        'instrument': {'symbol': 'AAPL', 'native_id': 1, 'venue_id': 1},
        'message_sha256': signatures['message'], 'reference_sha256': signatures['orderbook'],
        'permission': {'scope': 'private-research', 'evidence_reference': args.permission_reference,
                       'local_processing_approved': True, 'cloud_processing_approved': False,
                       'derivative_reporting_approved': False},
    }), encoding='utf-8')
    inventory, extracted = output / 'inventory.json', output / 'members'
    script('lobster_archive.py', manifest, archive, '--sha256', expected,
           '--local-only', '--extract-to', extracted, '--report', inventory)
    pair = json.loads(inventory.read_text(encoding='utf-8'))['validation_pair']
    script('run_lobster_validation.py', manifest, private(extracted / pair['messages']),
           private(extracted / pair['reference']), '--local-only', '--driver', args.driver.absolute(),
           '--output', output / 'lobster-result.json')


def nasdaq(args, folder, output):
    import gzip
    archive = private(folder / NASDAQ)
    receipt_path = output / 'gzip-integrity.json'
    script('fingerprint_nasdaq_itch_sample.py', archive, '--permission-reference',
           args.permission_reference, '--expected-sha256', pin(archive), '--verify-gzip',
           '--receipt', receipt_path)
    receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
    if shutil.disk_usage(output).free < receipt['decoded_bytes'] + 64 * BLOCK:
        raise ValueError('insufficient private storage for decoded sample')
    decoded = output / 'nasdaq.itch'
    digest = hashlib.sha256()
    size = 0
    with gzip.open(archive, 'rb') as stream, decoded.open('xb') as dest:
        while chunk := stream.read(BLOCK):
            size += len(chunk)
            if size > receipt['decoded_bytes']:
                raise ValueError('decoded size exceeds verified receipt')
            digest.update(chunk)
            dest.write(chunk)
    expected = receipt['decoded_sha256']
    if size != receipt['decoded_bytes'] or digest.hexdigest() != expected:
        raise ValueError('decoded byte identity changed')
    scan = output / 'gig-frames.json'
    scanner = [str(args.driver.absolute()), expected]
    if args.stock_locate is not None or args.all_locates:
        scanner.append('--all-locates' if args.all_locates else str(args.stock_locate))
        if args.frame_count is not None:
            scanner.append(str(args.frame_count))
    with decoded.open('rb') as source, scan.open('xb') as report:
        subprocess.run(scanner, stdin=source, stdout=report, check=True)
    if args.compare_orders:
        from reference_itch_selected_book import replay
        native = json.loads(scan.read_text(encoding='utf-8'))
        with decoded.open('rb') as source:
            reference = replay(source, expected, args.stock_locate or 0, args.frame_count)
        scope = 'market_book' if args.all_locates else 'selected_book'
        fields = ('active_orders', 'mutations', 'order_state_sha256')
        fields += ('scope', 'directory_count') if args.all_locates else ('stock_locate',)
        point = scope + '_frame_count'
        agree = (native['decoded_sha256'] == reference['decoded_sha256']
                 and native[point] == reference[point]
                 and all(native[scope][key] == reference[key] for key in fields))
        with (output / 'order-comparison.json').open('x', encoding='utf-8') as report:
            json.dump(dict(schema=('gig.itch.market_order_comparison.v1' if args.all_locates
                                   else 'gig.itch.selected_order_comparison.v1'), agrees=agree, **reference), report)
            report.write('\n')
        if not agree:
            raise ValueError('independent order state differs')
    if args.reference is not None:
        executable = args.reference.absolute()
        with executable.open('rb') as stream:
            fingerprint = hashlib.sha256()
            while chunk := stream.read(BLOCK):
                fingerprint.update(chunk)
        if fingerprint.hexdigest() != args.reference_sha256:
            raise ValueError('independent executable pin mismatch')
        counts = output / 'independent-counts.txt'
        with counts.open('xb') as report:
            subprocess.run([str(executable), str(decoded)], stdout=report, check=True)
        with (output / 'count-comparison.json').open('xb') as report:
            script('compare_itch_frame_counts.py', scan, counts, '--decoded-sha256', expected, stdout=report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', choices=('nasdaq', 'lobster'))
    parser.add_argument('--private-directory', type=Path, required=True)
    parser.add_argument('--result-directory', type=Path, required=True)
    parser.add_argument('--permission-reference', required=True,
                        help='Reference to the private record covering provider terms and local processing.')
    parser.add_argument('--driver', type=Path, required=True,
                        help='GIG gig_itch_frame_scan or gig_lobster_validate executable.')
    parser.add_argument('--reference', type=Path,
                        help='Optional pinned independent itch-replay executable for Nasdaq.')
    parser.add_argument('--reference-sha256', help='SHA-256 of the reviewed independent executable.')
    parser.add_argument('--stock-locate', type=int, help='Reconstruct the supplied Nasdaq stock locate.')
    parser.add_argument('--all-locates', action='store_true', help='Reconstruct all supplied Nasdaq locates.')
    parser.add_argument('--frame-count', type=int, help='Report selected order state after this many frames.')
    parser.add_argument('--compare-orders', action='store_true',
                        help='Run an independent Python order replay for a single Nasdaq locate.')
    parser.add_argument('--confirm-local-processing', action='store_true',
                        help='Affirm authorized local storage and processing for this run.')
    args = parser.parse_args()
    if (not args.confirm_local_processing or
            not re.fullmatch(r'[!-~]{1,128}', args.permission_reference) or
            any(os.environ.get(key) for key in ('CODESPACES', 'GITHUB_ACTIONS', 'GITPOD_WORKSPACE_ID'))):
        parser.exit(2, 'Approved local processing is required.\n')
    if args.dataset == 'lobster' and args.reference is not None:
        parser.error('--reference applies to Nasdaq only')
    if args.stock_locate is not None and (args.dataset != 'nasdaq' or not 1 <= args.stock_locate <= 65535):
        parser.error('--stock-locate must be a Nasdaq locate between 1 and 65535')
    if args.all_locates and (args.dataset != 'nasdaq' or args.stock_locate is not None):
        parser.error('--all-locates applies to Nasdaq without --stock-locate')
    if args.compare_orders and args.stock_locate is None and not args.all_locates:
        parser.error('--compare-orders requires --stock-locate or --all-locates')
    if args.frame_count is not None and ((args.stock_locate is None and not args.all_locates)
                                         or not 1 <= args.frame_count <= 400_000_000):
        parser.error('--frame-count requires a replay scope and must be between 1 and 400000000')
    if ((args.reference is None) != (args.reference_sha256 is None) or
            args.reference_sha256 is not None and not re.fullmatch('[a-f0-9]{64}', args.reference_sha256)):
        parser.error('--reference and its exact SHA-256 pin are required together')
    os.umask(0o077)
    try:
        folder = private(args.private_directory, directory=True)
        result = private(args.result_directory.parent, directory=True) / args.result_directory.name
        result.mkdir(mode=0o700)
        (nasdaq if args.dataset == 'nasdaq' else lobster)(args, folder, result)
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError,
            zipfile.BadZipFile, EOFError, KeyError):
        parser.exit(1, 'Private validation refused or failed. Any partial output remains private.\n')
    print('Local validation finished. Receipts are in the private result directory.')


if __name__ == '__main__':
    main()
