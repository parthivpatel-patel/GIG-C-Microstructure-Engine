"""Bounded Alpaca indicative option snapshots; no paid feed fallback."""
import asyncio
import datetime
import hashlib
import json
from decimal import Decimal,InvalidOperation
from urllib.parse import urlencode
from .options import contract
from .prices import quote,trade,decimal,timestamp

MAX_PAGES=4
PAGE_TTL=300
OPTION_BASE='https://data.alpaca.markets/v1beta1/options/snapshots/'


def page_token(value):
    if value is None or value=='':return None
    if type(value)is not str or not 1<=len(value)<=512 or any(not 33<=ord(c)<=126 for c in value):
        raise ValueError('option_snapshot_cursor')
    return value

def signed(value):
    if type(value) not in (int,Decimal,str) or isinstance(value,bool) or len(str(value))>48:raise ValueError('option_model_value')
    try:n=Decimal(value)
    except InvalidOperation:raise ValueError('option_model_value') from None
    if not n.is_finite() or n.copy_abs()>1000000 or not -12<=n.as_tuple().exponent<=12:raise ValueError('option_model_value')
    return str(n)

def snapshots(payload,ticker):
    data=payload.get('snapshots')
    if type(data) is not dict or len(data)>100:raise ValueError('option_snapshot_budget')
    rows=[]
    for code,s in data.items():
        identity=contract(code)
        if identity['underlying']!=ticker or type(s) is not dict:raise ValueError('option_underlying')
        row={**identity,'symbol':code,'quote':None,'trade':None,'provider_implied_volatility':None,'provider_greeks':{}}
        if s.get('latestQuote') is not None:row['quote']={**quote({'symbol':code,'quote':s['latestQuote']},code),'scope':'indicative option quote;not IEX equity,OPRA or executable price'}
        if s.get('latestTrade') is not None:row['trade']={**trade({'symbol':code,'trade':s['latestTrade']},code),'scope':'indicative-feed option print;feed-specific delay unverified'}
        if s.get('impliedVolatility') is not None:
            v=decimal(s['impliedVolatility'])
            if Decimal(v)>10:raise ValueError('option_iv_range')
            row['provider_implied_volatility']=v
        if s.get('greeks') is not None:
            if type(s['greeks']) is not dict:raise ValueError('option_greeks')
            row['provider_greeks']={k:signed(v) for k,v in s['greeks'].items() if k in ('delta','gamma','theta','vega','rho') and v is not None}
        rows.append(row)
    rows.sort(key=lambda r:(r['expiration'],int(r['strike_millis']),r['right']))
    return {'contracts':rows,'feed':'indicative','observation_class':'INDICATIVE_FEED_NOT_OPRA_NOT_EXECUTABLE_PRICE','delay_seconds':None,'delay_authority':'current feed-specific quote/trade delay not independently verified','model_value_scope':'IV/Greeks are provider-supplied derived estimates,not independent observed market quantities','complete_chain':False,'next_page_available':page_token(payload.get('next_page_token')) is not None,'reason':None if rows else 'no_contracts_returned;check underlying,feed entitlement and current API profile','open_interest_available':False}


async def acquire_page(workspace,ticker,headers,grant,previous,revision):
    """Append one advertised page to the admitted receipt; provider cursors stay private."""
    asset_id=workspace.market_identity(ticker).get('asset_id')
    previous=previous or {}
    cursor=workspace._option_cursors.get(ticker) if revision is not None else None
    if revision is not None and (cursor is None or previous.get('page_revision')!=revision or cursor['revision']!=revision or
        cursor['grant']!=grant or cursor['asset_id']!=asset_id or not 0<=workspace.clock()-cursor['accepted']<PAGE_TTL):
        raise ValueError('option_snapshot_continuation_unavailable')
    params={'feed':'indicative','limit':'100'}
    base=OPTION_BASE+ticker+'?'+urlencode(params)
    receipts=list(previous['source_records']) if cursor else []
    if cursor:
        if len(receipts)>=MAX_PAGES:raise ValueError('option_snapshot_page_budget')
        params['page_token']=cursor['next']
        await asyncio.sleep(max(0,1.01-(workspace.clock()-workspace.last_request)))
        if not 0<=workspace.clock()-cursor['accepted']<PAGE_TTL:raise ValueError('option_snapshot_continuation_unavailable')
    payload,body_sha256=await workspace.fetch('options',OPTION_BASE+ticker+'?'+urlencode(params),headers,market_grant=grant)
    if workspace.market_identity(ticker).get('asset_id')!=asset_id:raise ValueError('option_snapshot_instrument_changed')
    candidate=snapshots(payload,ticker)
    next_token=page_token(payload.get('next_page_token'))
    seen=cursor['tokens'] if cursor else ()
    if next_token is not None and (next_token in seen or not candidate['contracts']):
        raise ValueError('option_snapshot_cursor_no_progress')
    page=len(receipts)+1
    rows={row['symbol']:row for row in previous['contracts']} if cursor else {}
    duplicates=previous['duplicate_contracts_removed'] if cursor else 0
    for row in candidate['contracts']:
        old=rows.get(row['symbol'])
        if old is not None:
            if {key:value for key,value in old.items() if key!='source_page'}!=row:
                raise ValueError('option_snapshot_conflicting_contract')
            duplicates+=1
            continue
        rows[row['symbol']]={**row,'source_page':page}
    receipts.append({'component':'option_snapshots','url':base,'sha256':body_sha256,'page':page,
                     'records':len(candidate['contracts']),'received_at':datetime.datetime.now(datetime.timezone.utc).isoformat()})
    identity=hashlib.sha256(json.dumps([ticker,asset_id,receipts],sort_keys=True,separators=(',',':')).encode()).hexdigest()
    more=next_token is not None
    candidate.update(contracts=sorted(rows.values(),key=lambda row:(row['expiration'],int(row['strike_millis']),row['right'],row['symbol'])),
                     page_revision=identity,pages=page,page_limit=MAX_PAGES,continuation_available=more and page<MAX_PAGES,
                     duplicate_contracts_removed=duplicates,reason=None if rows else candidate['reason'])
    if candidate['continuation_available']:
        cursor={'next':next_token,'tokens':(*seen,next_token),'revision':identity,'grant':grant,
                'asset_id':asset_id,'accepted':workspace.clock()}
    else:cursor=None
    return candidate,receipts,cursor
