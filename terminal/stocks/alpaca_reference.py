"""Bounded paper-account asset reference. Identity is not a market-data entitlement."""
import asyncio
from copy import deepcopy
import datetime
import hashlib
import re
import uuid
from .alpaca_transport import ASSETS
from .directory import SearchIndex
from .identity import SYMBOL_PATTERN
from .market_catalog import MarketCatalog

MAX_ASSETS = 50000
SAFE_DIAGNOSTIC_CODES = frozenset((
    'alpaca_assets_budget',
    'alpaca_assets_total_budget',
    'alpaca_assets_empty',
    'alpaca_asset_status',
    'alpaca_asset_id',
    'alpaca_asset_flag',
    'alpaca_duplicate_asset_id',
    'alpaca_active_symbol_collision',
    'alpaca_cached_asset_identity_changed',
    'listing_catalog_superseded',
    'catalog_text',
))


def parse(batches, origin):
    rows, identities = {}, set()
    candidates_by_symbol = {}
    excluded = {
        'unsupported_symbol': 0,
        'non_us_equity': 0,
        'inactive_empty_name': 0,
        'inactive_control_char_name': 0,
        'inactive_symbol_superseded_by_active': 0,
        'inactive_symbol_ambiguous': 0,
    }
    total_input = 0
    for status, assets in batches:
        if status not in ('active', 'inactive'):
            raise ValueError('alpaca_asset_status')
        if type(assets) is not list or len(assets) > MAX_ASSETS:
            raise ValueError('alpaca_assets_budget')
        for asset in assets:
            total_input += 1
            if type(asset) is not dict or asset.get('status') != status:
                raise ValueError('alpaca_asset_status')
            MarketCatalog.text(asset.get('class'), 32)
            if asset.get('class') != 'us_equity':
                excluded['non_us_equity'] += 1
                continue
            symbol, name, exchange, identity = (asset.get(k) for k in ('symbol', 'name', 'exchange', 'id'))
            for value, limit in ((symbol, 32), (exchange, 32), (identity, 36)):
                MarketCatalog.text(value, limit)
            try:
                parsed_uuid = uuid.UUID(identity)
            except (ValueError, TypeError, AttributeError):
                raise ValueError('alpaca_asset_id') from None
            if str(parsed_uuid) != identity:
                raise ValueError('alpaca_asset_id')
            flags = {}
            for key in ('tradable', 'marginable', 'shortable', 'easy_to_borrow', 'fractionable'):
                value = asset.get(key)
                if value is not None and type(value) is not bool:
                    raise ValueError('alpaca_asset_flag')
                flags[key] = value
            if identity in identities:
                raise ValueError('alpaca_duplicate_asset_id')
            identities.add(identity)
            if status == 'inactive':
                if type(name) is not str or len(name) > 256:
                    raise ValueError('catalog_text')
                if name == '':
                    excluded['inactive_empty_name'] += 1
                    continue
                if any(ord(c) < 32 or ord(c) == 127 for c in name):
                    excluded['inactive_control_char_name'] += 1
                    continue
            else:
                MarketCatalog.text(name, 256)
            if not re.fullmatch(SYMBOL_PATTERN, symbol):
                excluded['unsupported_symbol'] += 1
                continue
            candidates_by_symbol.setdefault(symbol, []).append({
                'symbol': symbol, 'name': name, 'exchange': exchange, 'asset_id': identity,
                'security_type': 'US_EQUITY_SUBTYPE_UNVERIFIED', 'listing_status': status.upper(),
                'provider_flags': flags, 'source_directory': 'alpaca_paper_assets',
                'aliases': {'alpaca_symbol': symbol},
            })
    for symbol in sorted(candidates_by_symbol):
        group = candidates_by_symbol[symbol]
        active_group = [row for row in group if row['listing_status'] == 'ACTIVE']
        inactive_group = [row for row in group if row['listing_status'] == 'INACTIVE']
        if len(active_group) > 1:
            raise ValueError('alpaca_active_symbol_collision')
        if len(active_group) == 1:
            if len(rows) >= MAX_ASSETS:
                raise ValueError('alpaca_assets_total_budget')
            rows[symbol] = active_group[0]
            if inactive_group:
                excluded['inactive_symbol_superseded_by_active'] += len(inactive_group)
        elif len(inactive_group) > 1:
            excluded['inactive_symbol_ambiguous'] += len(inactive_group)
        else:
            if len(rows) >= MAX_ASSETS:
                raise ValueError('alpaca_assets_total_budget')
            rows[symbol] = inactive_group[0]
    if not rows:
        raise ValueError('alpaca_assets_empty')
    catalog = MarketCatalog()
    catalog.rows = rows
    catalog.index = []
    catalog.search_index = SearchIndex(rows)
    catalog.source = {
        'reference': 'Alpaca paper account /v2/assets active+inactive us_equity',
        'as_of': None,
        'authority': 'ALPACA_ACCOUNT_ASSET_REFERENCE',
        'classification': origin,
        'received_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'excluded': excluded,
        'accounting': {
            'input_records': total_input,
            'accepted_records': len(rows),
            'excluded_records': sum(excluded.values()),
        },
        'coverage': (
            'Provider account asset universe,including inactive/OTC if supplied;not complete '
            'current exchange listings,SEC identity,feed entitlement or trading permission'
        ),
    }
    return catalog

def reconcile_assets(previous, candidate):
    """Compare only exact provider IDs within the same accepted account scope."""
    if (previous.source.get('authority')!='ALPACA_ACCOUNT_ASSET_REFERENCE'
            or previous.source.get('classification')!=candidate.source.get('classification')
            or not previous.source.get('snapshot_sha256')):
        return None
    before={row['asset_id']:row for row in previous.rows.values()}
    after={row['asset_id']:row for row in candidate.rows.values()}
    counts={key:0 for key in ('added','absent','symbol_changed','listing_status_changed','exchange_changed')}
    examples=[]
    for asset in sorted(before.keys()|after.keys()):
        old,new=before.get(asset),after.get(asset)
        if old is None:
            counts['added']+=1
        elif new is None:
            counts['absent']+=1
        else:
            changes=[label for field,label in (
                ('symbol','symbol_changed'),('listing_status','listing_status_changed'),('exchange','exchange_changed'),
            ) if old[field]!=new[field]]
            for label in changes:counts[label]+=1
            if changes and len(examples)<20:
                examples.append({'asset_id':asset,'changes':changes,
                                 'before':{key:old[key] for key in ('symbol','listing_status','exchange')},
                                 'after':{key:new[key] for key in ('symbol','listing_status','exchange')}})
    return {'schema':'gig.alpaca.asset_reference_reconciliation.v1',
            'previous_snapshot_sha256':previous.source['snapshot_sha256'],
            'snapshot_sha256':candidate.source['snapshot_sha256'],
            'counts':counts,'examples':examples,'scope':'SAME_PROVIDER_ASSET_ID_ONLY'}

class AssetReference:
    def __init__(self, workspace):
        self.workspace = workspace
        self.status = 'NOT_REQUESTED'
        self.last_attempt = None
        self.last_error = None
        self.last_diagnostic_category = None
        self.reconciliation = None

    def enabled(self):
        mode = self.workspace.environment.get('GIG_ALPACA_ASSET_REFERENCE_ENABLED')
        return mode == '1' or mode is None and self.workspace.production_configuration and not self.workspace.directory.approved() and not self.workspace.environment.get('GIG_MARKET_CATALOG_FILE')

    def view(self):
        w = self.workspace
        try:
            w.permission('alpaca')
            ready = True
        except ValueError:
            ready = False
        catalog=w.catalog
        active=catalog.source.get('authority')=='ALPACA_ACCOUNT_ASSET_REFERENCE'
        status=self.status
        if status=='ACCEPTED' and not active:
            status=('PERMISSION_SCOPE_CHANGED' if w._catalog.source.get('authority')=='ALPACA_ACCOUNT_ASSET_REFERENCE'
                    else 'SUPERSEDED')
        result={'schema':'gig.alpaca.asset-reference.v1','status':status,'ready':ready,
            'automatic_enabled':self.enabled(),'last_error':self.last_error,
            'last_diagnostic_category':self.last_diagnostic_category,
            'accepted_count':len(catalog.rows) if active else 0,
            'observed_provider_count':len(catalog.rows) if active and catalog.source.get('classification') == 'OBSERVED_OFFICIAL_RESPONSE' else 0,
            'source':catalog.source if active else None,
            'retention':'Process-lifetime reference only;no source files persisted',
            'boundary':'GET paper /v2/assets only;no account/order/position or trading operations'}
        if active and self.reconciliation and self.reconciliation['snapshot_sha256']==catalog.source.get('snapshot_sha256'):
            result['reconciliation']=deepcopy(self.reconciliation)
        return result

    async def refresh(self):
        w = self.workspace
        headers = w.permission('alpaca')
        grant=w._market_grant('alpaca',headers) if w.fetcher is None else None
        if self.last_attempt is not None and w.clock() - self.last_attempt < 300:
            raise ValueError('alpaca_asset_refresh_cooldown')
        if w.lock.locked():
            raise ValueError('upstream_refresh_busy')
        async with w.lock:
            self.last_attempt = w.clock()
            try:
                async with asyncio.timeout(25):
                    batches, receipts = [], []
                    parent=w._catalog
                    previous=w.catalog
                    for status in ('active','inactive'):
                        await asyncio.sleep(max(0, 1.01-(w.clock()-w.last_request)))
                        url = ASSETS + '?asset_class=us_equity&status=' + status
                        data, digest = await w.fetch('alpaca',url,headers,market_grant=grant)
                        batches.append((status,data))
                        receipts.append({'url':url,'sha256':digest})
                    catalog = await asyncio.to_thread(parse,batches,w.origin)
                    if w._catalog is not parent or w.catalog is not previous:
                        raise ValueError('listing_catalog_superseded')
                    catalog.source['sources'] = receipts
                    catalog.source['snapshot_sha256']=hashlib.sha256(
                        b''.join(bytes.fromhex(receipt['sha256']) for receipt in receipts),
                    ).hexdigest()
                    comparison=await asyncio.to_thread(reconcile_assets,previous,catalog)
                    if w._catalog is not parent or w.catalog is not previous:
                        raise ValueError('listing_catalog_superseded')
                    # Do not relabel retained observations after provider symbol reuse.
                    protected = set(w.cache) | {key[0] for key in w.market_history_cache}
                    for symbol in protected:
                        retained = previous.rows.get(symbol,{})
                        if retained.get('asset_id') is not None and (symbol not in catalog.rows or catalog.rows[symbol]['asset_id'] != retained['asset_id']):
                            raise ValueError('alpaca_cached_asset_identity_changed')
                    if grant is None:w.catalog=catalog
                    else:w.install_observed_catalog(catalog,'alpaca',grant)
                    self.reconciliation=comparison
                    self.status, self.last_error, self.last_diagnostic_category = 'ACCEPTED', None, None
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                code = str(exc) if isinstance(exc, ValueError) else ''
                self.last_diagnostic_category = (
                    code if code in SAFE_DIAGNOSTIC_CODES else 'transport_or_unexpected_failure'
                )
                self.status, self.last_error = 'REJECTED_LAST_ACCEPTED_PRESERVED', 'asset_reference_transport_or_validation_failure'
                raise ValueError(self.last_error) from None
        return self.view()

    async def run(self):
        while True:
            if self.enabled():
                try:
                    # SEC initialization can own the shared upstream lock at startup.
                    # Wait for that local work instead of delaying assets for six hours.
                    # This does not retry a rejected remote request.
                    self.workspace.permission('alpaca')
                    async with asyncio.timeout(55):
                        async with self.workspace.lock:
                            pass
                        await self.refresh()
                except ValueError:
                    pass
                except TimeoutError:
                    self.status, self.last_error = 'INITIALIZATION_BUSY', 'shared_upstream_startup_budget'
            await asyncio.sleep(21600)
