#!/usr/bin/env python3
"""Explicit bounded account-reference qualification;counts/hashes only,never credentials."""
import argparse,asyncio,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from terminal.stocks.service import StockWorkspace
async def qualify(workspace=None):
    from terminal.stocks.qualification import nonretaining_environment
    w=workspace if workspace is not None else StockWorkspace(environment=nonretaining_environment())
    await w.asset_reference.refresh()
    from terminal.stocks.qualification import reference_summary
    qualification=reference_summary(w)
    rows=w.catalog.rows
    return {'schema':'gig.alpaca.reference.qualification.v1','status':'ACCEPTED_ACCOUNT_REFERENCE_NOT_COMPLETE_US_LISTING_PROOF',
        'qualification_status':qualification['status'],'provider':'alpaca','account_endpoint':'paper /v2/assets GET only','accepted_identities':len(rows),
        'active':sum(r['listing_status']=='ACTIVE' for r in rows.values()),'inactive':sum(r['listing_status']=='INACTIVE' for r in rows.values()),
        'source':w.catalog.source,'representative_symbols':{s:s in rows for s in ('AAPL','GOOGL','MSFT','NVDA','AMZN','APLD','CRWV')},
        'sec_mapping_count':0,'orders_or_raw_market_observations_emitted':False,'market_data_entitlement_verified':False}
def _sanitized_failure(workspace,exc):
    from terminal.stocks.alpaca_reference import SAFE_DIAGNOSTIC_CODES
    category=getattr(getattr(workspace,'asset_reference',None),'last_diagnostic_category',None)
    if category not in SAFE_DIAGNOSTIC_CODES and category!='transport_or_unexpected_failure':
        code=str(exc) if isinstance(exc,ValueError) else ''
        if code in SAFE_DIAGNOSTIC_CODES:
            category=code
        elif code in ('alpaca_asset_refresh_cooldown','upstream_refresh_busy'):
            category=code
        elif isinstance(exc,ValueError) and any(tok in code for tok in ('permission','credential','key','approved','enabled')):
            category='permissions_or_credentials'
        else:
            category='source_permissions_credentials_network_or_validation'
    return {'status':'BLOCKED_OR_REJECTED','reason':'source_permissions_credentials_network_or_validation',
            'diagnostic_category':category,'credential_values_emitted':False}
def main():
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');a=p.parse_args()
    if not a.execute:p.error('No request made;explicit --execute and existing server permissions required')
    from terminal.stocks.qualification import nonretaining_environment
    w=StockWorkspace(environment=nonretaining_environment())
    try:r=asyncio.run(qualify(w))
    except Exception as exc:print(json.dumps(_sanitized_failure(w,exc)));return 2
    print(json.dumps(r,indent=2));return 0 if r['qualification_status']=='PASS_OBSERVED_ACCOUNT_REFERENCE' else 1
if __name__=='__main__':raise SystemExit(main())
