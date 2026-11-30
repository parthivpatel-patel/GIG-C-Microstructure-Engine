#!/usr/bin/env python3
"""Reconcile Nasdaq Trader and SEC issuer tickers in the approved runtime."""
import argparse
import asyncio
import os
from pathlib import Path
import sys
import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from terminal.stocks.service import StockWorkspace
from terminal.verification.artifacts import write_private


async def reconcile(workspace):
    workspace.permission('sec')
    if not workspace.directory.approved():
        raise ValueError('directory_source_use_not_approved')
    await workspace.directory.refresh()
    await workspace.refresh_identities()
    state = workspace.directory.view()
    coverage = state.get('issuer_coverage')
    if (not coverage or coverage.get('classification') != 'OBSERVED_OFFICIAL_RESPONSE'
            or state.get('status') != 'ACCEPTED'):
        raise ValueError('observed_reconciliation_unavailable')
    return {
        'schema': 'gig.private.listing_reconciliation.v1',
        'coverage': coverage,
        'listing_source': state['source'],
        'issuer_source': state['sec_identity_source'],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--receipt', required=True, type=Path)
    parser.add_argument('--confirm-private-observation', action='store_true')
    args = parser.parse_args()
    try:
        target = args.receipt.absolute()
        parent = target.parent
        info = parent.stat()
        if (not args.confirm_private_observation or target.resolve().is_relative_to(ROOT)
                or target.exists() or target.is_symlink()
                or any(p.is_symlink() for p in (parent, *parent.parents))
                or info.st_uid != os.geteuid() or info.st_mode & 0o077
                or not parent.is_dir()):
            raise ValueError('new private output and observation confirmation required')
        receipt = asyncio.run(reconcile(StockWorkspace()))
        write_private(target, receipt)
    except (ValueError, OSError, RuntimeError, httpx.HTTPError):
        parser.exit(1, 'Private reconciliation refused or source unavailable.\n')
    print('Private reconciliation receipt written.')


if __name__ == '__main__':
    main()
