"""Local-only official adapters for Polygon.io, Alpha Vantage, Twelve Data, and Nasdaq Data Link.

Security & provenance guarantees:
  * Strictly refuses outbound requests outside local-only workstation environments.
  * API keys are read from server-side environment variables and are NEVER returned,
    logged, or included in error messages.
  * Bounded TTL caches protect free-tier rate limits (e.g. Alpha Vantage 25/day,
    Polygon 5/min, Twelve Data 8/min).
  * Missing or non-numeric fields remain None (never fabricated).
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
import urllib.request
from typing import Any, Callable, Mapping

from terminal.providers.supervisor import is_local_only_environment

SYMBOL_RE = re.compile(r'^[A-Z0-9][A-Z0-9./-]{0,14}$')
INTERVAL_ALLOWLIST = frozenset(('1min', '5min', '15min', '1h', '1day', '1week'))
DATASET_RE = re.compile(r'^[A-Z0-9_]{2,32}/[A-Z0-9_]{2,48}$')

Fetcher = Callable[[str, float], Any]


def _default_http_json(url: str, timeout: float = 8.0) -> Any:
    req = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'GIG-Workstation/1.0'})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(2 * 1024 * 1024)
    return json.loads(raw.decode('utf-8'))


def _num(val: Any) -> float | None:
    if val is None or val in ('', 'None', 'N/A', '-', '.'):
        return None
    try:
        x = float(val)
    except (TypeError, ValueError):
        return None
    if x != x or x in (float('inf'), float('-inf')):
        return None
    return x


def _check_local_and_key(env: Mapping[str, str], schema: str, key_names: tuple[str, ...], disable_var: str, label: str, extra: dict[str, Any]) -> tuple[str | None, dict[str, Any] | None]:
    if not is_local_only_environment(env):
        return None, {
            'schema': schema,
            'status': 'BLOCKED_CLOUD',
            'origin': 'UNAVAILABLE',
            'reason': f'{label} outbound requests are restricted to local workstation environments.',
            **extra,
        }
    if env.get(disable_var) == '0':
        return None, {
            'schema': schema,
            'status': 'DISABLED',
            'origin': 'UNAVAILABLE',
            'reason': f'{label} disabled via {disable_var}=0.',
            **extra,
        }
    for name in key_names:
        v = (env.get(name) or '').strip()
        if v:
            return v, None
    return None, {
        'schema': schema,
        'status': 'NOT_CONFIGURED',
        'origin': 'UNAVAILABLE',
        'reason': f'Add {key_names[0]} to your local .env file to enable {label}.',
        **extra,
    }


class PolygonService:
    """Official Polygon.io free-tier adapter (previous-day bar, reference metadata, market status)."""

    def __init__(
        self,
        environment: Mapping[str, str] | None = None,
        fetcher: Fetcher | None = None,
        clock: Callable[[], float] | None = None,
        ttl_seconds: float = 300.0,
    ) -> None:
        self._env = os.environ if environment is None else environment
        self._fetch = _default_http_json if fetcher is None else fetcher
        self._clock = time.monotonic if clock is None else clock
        self._ttl = ttl_seconds
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def snapshot(self, raw_symbol: str, force_refresh: bool = False) -> dict[str, Any]:
        symbol = (raw_symbol or '').strip().upper()
        if not SYMBOL_RE.fullmatch(symbol):
            raise ValueError('invalid_polygon_symbol')

        key, err = _check_local_and_key(
            self._env, 'gig.polygon.snapshot.v1', ('POLYGON_API_KEY',), 'GIG_POLYGON_ENABLED', 'Polygon.io',
            {'symbol': symbol, 'prev_bar': None, 'reference': None, 'market_status': None},
        )
        if err is not None:
            return err

        now = self._clock()
        cached = self._cache.get(symbol)
        if not force_refresh and cached and (now - cached[0]) < self._ttl:
            return cached[1]

        prev_bar = None
        reference = None
        market_status = None
        errors = 0

        try:
            url = f'https://api.polygon.io/v2/aggs/ticker/{urllib.parse.quote(symbol)}/prev?' + urllib.parse.urlencode({'adjusted': 'true', 'apiKey': key})
            p = self._fetch(url, 8.0)
            rows = p.get('results', []) if isinstance(p, dict) else []
            if rows and isinstance(rows[0], dict):
                r = rows[0]
                prev_bar = {
                    'open': _num(r.get('o')),
                    'high': _num(r.get('h')),
                    'low': _num(r.get('l')),
                    'close': _num(r.get('c')),
                    'volume': _num(r.get('v')),
                    'vwap': _num(r.get('vw')),
                    'trades': int(r['n']) if isinstance(r.get('n'), (int, float)) else None,
                    'timestamp_ms': int(r['t']) if isinstance(r.get('t'), (int, float)) else None,
                }
        except Exception:
            errors += 1

        try:
            url = f'https://api.polygon.io/v3/reference/tickers/{urllib.parse.quote(symbol)}?' + urllib.parse.urlencode({'apiKey': key})
            p = self._fetch(url, 8.0)
            r = p.get('results') if isinstance(p, dict) else None
            if isinstance(r, dict):
                reference = {
                    'name': str(r.get('name') or '')[:160],
                    'primary_exchange': str(r.get('primary_exchange') or '')[:32],
                    'market_cap': _num(r.get('market_cap')),
                    'shares_outstanding': _num(r.get('share_class_shares_outstanding')),
                    'sic_description': str(r.get('sic_description') or '')[:120],
                    'total_employees': int(r['total_employees']) if isinstance(r.get('total_employees'), (int, float)) else None,
                    'locale': str(r.get('locale') or '')[:16],
                }
        except Exception:
            errors += 1

        try:
            url = 'https://api.polygon.io/v1/marketstatus/now?' + urllib.parse.urlencode({'apiKey': key})
            m = self._fetch(url, 8.0)
            if isinstance(m, dict):
                ex = m.get('exchanges') if isinstance(m.get('exchanges'), dict) else {}
                market_status = {
                    'market': str(m.get('market') or 'unknown')[:32],
                    'nyse': str(ex.get('nyse') or 'unknown')[:32],
                    'nasdaq': str(ex.get('nasdaq') or 'unknown')[:32],
                    'after_hours': bool(m.get('afterHours', False)),
                    'early_hours': bool(m.get('earlyHours', False)),
                }
        except Exception:
            errors += 1

        ok = prev_bar is not None or reference is not None or market_status is not None
        out = {
            'schema': 'gig.polygon.snapshot.v1',
            'symbol': symbol,
            'status': 'LIVE_OBSERVED' if ok else 'ERROR',
            'origin': 'LIVE_OBSERVED' if ok else 'UNAVAILABLE',
            'reason': None if ok else 'Polygon.io returned no data (check POLYGON_API_KEY or free-tier rate limit).',
            'errors': errors,
            'prev_bar': prev_bar,
            'reference': reference,
            'market_status': market_status,
        }
        if ok:
            if len(self._cache) >= 64:
                self._cache.pop(next(iter(self._cache)))
            self._cache[symbol] = (now, out)
        return out


class AlphaVantageService:
    """Official Alpha Vantage free-tier adapter (fundamental overview & valuation ratios)."""

    def __init__(
        self,
        environment: Mapping[str, str] | None = None,
        fetcher: Fetcher | None = None,
        clock: Callable[[], float] | None = None,
        ttl_seconds: float = 900.0,
    ) -> None:
        self._env = os.environ if environment is None else environment
        self._fetch = _default_http_json if fetcher is None else fetcher
        self._clock = time.monotonic if clock is None else clock
        self._ttl = ttl_seconds
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def snapshot(self, raw_symbol: str, force_refresh: bool = False) -> dict[str, Any]:
        symbol = (raw_symbol or '').strip().upper()
        if not SYMBOL_RE.fullmatch(symbol):
            raise ValueError('invalid_alphavantage_symbol')

        key, err = _check_local_and_key(
            self._env, 'gig.alphavantage.overview.v1',
            ('ALPHA_VANTAGE_API_KEY', 'ALPHAVANTAGE_API_KEY'),
            'GIG_ALPHAVANTAGE_ENABLED', 'Alpha Vantage',
            {'symbol': symbol, 'overview': None},
        )
        if err is not None:
            return err

        now = self._clock()
        cached = self._cache.get(symbol)
        if not force_refresh and cached and (now - cached[0]) < self._ttl:
            return cached[1]

        overview = None
        rate_limited = False
        try:
            url = 'https://www.alphavantage.co/query?' + urllib.parse.urlencode({
                'function': 'OVERVIEW',
                'symbol': symbol,
                'apikey': key,
            })
            p = self._fetch(url, 8.0)
            if isinstance(p, dict):
                if 'Information' in p or 'Note' in p:
                    rate_limited = True
                elif p.get('Symbol'):
                    overview = {
                        'name': str(p.get('Name') or '')[:160],
                        'sector': str(p.get('Sector') or '')[:80],
                        'industry': str(p.get('Industry') or '')[:120],
                        'market_cap': _num(p.get('MarketCapitalization')),
                        'pe_ratio': _num(p.get('PERatio')),
                        'forward_pe': _num(p.get('ForwardPE')),
                        'peg_ratio': _num(p.get('PEGRatio')),
                        'ev_to_ebitda': _num(p.get('EVToEBITDA')),
                        'profit_margin': _num(p.get('ProfitMargin')),
                        'roe_ttm': _num(p.get('ReturnOnEquityTTM')),
                        'beta': _num(p.get('Beta')),
                        'dividend_yield': _num(p.get('DividendYield')),
                        'week_52_high': _num(p.get('52WeekHigh')),
                        'week_52_low': _num(p.get('52WeekLow')),
                        'analyst_target_price': _num(p.get('AnalystTargetPrice')),
                    }
        except Exception:
            overview = None

        ok = overview is not None
        out = {
            'schema': 'gig.alphavantage.overview.v1',
            'symbol': symbol,
            'status': 'LIVE_OBSERVED' if ok else ('RATE_LIMITED' if rate_limited else 'ERROR'),
            'origin': 'LIVE_OBSERVED' if ok else 'UNAVAILABLE',
            'reason': None if ok else ('Alpha Vantage free-tier daily/minute rate limit reached.' if rate_limited else 'Alpha Vantage returned no fundamental overview for this symbol.'),
            'overview': overview,
        }
        if ok:
            if len(self._cache) >= 64:
                self._cache.pop(next(iter(self._cache)))
            self._cache[symbol] = (now, out)
        return out


class TwelveDataService:
    """Official Twelve Data free-tier adapter (multi-asset quotes & OHLCV time series)."""

    def __init__(
        self,
        environment: Mapping[str, str] | None = None,
        fetcher: Fetcher | None = None,
        clock: Callable[[], float] | None = None,
        ttl_seconds: float = 120.0,
    ) -> None:
        self._env = os.environ if environment is None else environment
        self._fetch = _default_http_json if fetcher is None else fetcher
        self._clock = time.monotonic if clock is None else clock
        self._ttl = ttl_seconds
        self._cache: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}

    def snapshot(self, raw_symbol: str, interval: str = '1day', force_refresh: bool = False) -> dict[str, Any]:
        symbol = (raw_symbol or '').strip().upper()
        if not SYMBOL_RE.fullmatch(symbol):
            raise ValueError('invalid_twelvedata_symbol')
        iv = interval if interval in INTERVAL_ALLOWLIST else '1day'

        key, err = _check_local_and_key(
            self._env, 'gig.twelvedata.snapshot.v1',
            ('TWELVE_DATA_API_KEY', 'TWELVEDATA_API_KEY'),
            'GIG_TWELVEDATA_ENABLED', 'Twelve Data',
            {'symbol': symbol, 'interval': iv, 'quote': None, 'bars': []},
        )
        if err is not None:
            return err

        now = self._clock()
        ck = (symbol, iv)
        cached = self._cache.get(ck)
        if not force_refresh and cached and (now - cached[0]) < self._ttl:
            return cached[1]

        quote = None
        bars: list[dict[str, Any]] = []
        errors = 0

        try:
            q_url = 'https://api.twelvedata.com/quote?' + urllib.parse.urlencode({'symbol': symbol, 'apikey': key})
            q = self._fetch(q_url, 8.0)
            if isinstance(q, dict) and q.get('status') != 'error' and _num(q.get('close')) is not None:
                quote = {
                    'name': str(q.get('name') or '')[:120],
                    'exchange': str(q.get('exchange') or '')[:32],
                    'currency': str(q.get('currency') or '')[:12],
                    'close': _num(q.get('close')),
                    'open': _num(q.get('open')),
                    'high': _num(q.get('high')),
                    'low': _num(q.get('low')),
                    'volume': _num(q.get('volume')),
                    'change': _num(q.get('change')),
                    'percent_change': _num(q.get('percent_change')),
                    'datetime': str(q.get('datetime') or '')[:32],
                }
        except Exception:
            errors += 1

        try:
            ts_url = 'https://api.twelvedata.com/time_series?' + urllib.parse.urlencode({
                'symbol': symbol,
                'interval': iv,
                'outputsize': '20',
                'apikey': key,
            })
            ts = self._fetch(ts_url, 8.0)
            vals = ts.get('values', []) if isinstance(ts, dict) and ts.get('status') != 'error' else []
            for item in vals[:20]:
                if not isinstance(item, dict):
                    continue
                bars.append({
                    'datetime': str(item.get('datetime') or '')[:32],
                    'open': _num(item.get('open')),
                    'high': _num(item.get('high')),
                    'low': _num(item.get('low')),
                    'close': _num(item.get('close')),
                    'volume': _num(item.get('volume')),
                })
        except Exception:
            errors += 1

        ok = quote is not None or bool(bars)
        out = {
            'schema': 'gig.twelvedata.snapshot.v1',
            'symbol': symbol,
            'interval': iv,
            'status': 'LIVE_OBSERVED' if ok else 'ERROR',
            'origin': 'LIVE_OBSERVED' if ok else 'UNAVAILABLE',
            'reason': None if ok else 'Twelve Data returned no quote or time series (check key/rate limit).',
            'errors': errors,
            'quote': quote,
            'bars': bars,
        }
        if ok:
            if len(self._cache) >= 64:
                self._cache.pop(next(iter(self._cache)))
            self._cache[ck] = (now, out)
        return out


class NasdaqDataLinkService:
    """Official Nasdaq Data Link adapter for institutional time-series reference datasets."""

    def __init__(
        self,
        environment: Mapping[str, str] | None = None,
        fetcher: Fetcher | None = None,
        clock: Callable[[], float] | None = None,
        ttl_seconds: float = 900.0,
    ) -> None:
        self._env = os.environ if environment is None else environment
        self._fetch = _default_http_json if fetcher is None else fetcher
        self._clock = time.monotonic if clock is None else clock
        self._ttl = ttl_seconds
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def snapshot(self, raw_dataset: str = 'USTREASURY/YIELD', force_refresh: bool = False) -> dict[str, Any]:
        dataset = (raw_dataset or 'USTREASURY/YIELD').strip().upper()
        if not DATASET_RE.fullmatch(dataset):
            raise ValueError('invalid_nasdaq_dataset')

        key, err = _check_local_and_key(
            self._env, 'gig.nasdaq_data_link.dataset.v1',
            ('NASDAQ_DATA_LINK_API_KEY', 'NASDAQ_API_KEY'),
            'GIG_NASDAQ_DATA_LINK_ENABLED', 'Nasdaq Data Link',
            {'dataset': dataset, 'columns': [], 'rows': []},
        )
        if err is not None:
            return err

        now = self._clock()
        cached = self._cache.get(dataset)
        if not force_refresh and cached and (now - cached[0]) < self._ttl:
            return cached[1]

        columns: list[str] = []
        rows: list[list[Any]] = []
        try:
            url = f'https://data.nasdaq.com/api/v3/datasets/{dataset}/data.json?' + urllib.parse.urlencode({
                'limit': '10',
                'api_key': key,
            })
            p = self._fetch(url, 8.0)
            dd = p.get('dataset_data') if isinstance(p, dict) else None
            if isinstance(dd, dict):
                cols = dd.get('column_names', [])
                data_rows = dd.get('data', [])
                if isinstance(cols, list):
                    columns = [str(c)[:40] for c in cols[:16]]
                if isinstance(data_rows, list):
                    rows = [list(r[:len(columns)]) for r in data_rows[:10] if isinstance(r, list)]
        except Exception:
            columns, rows = [], []

        ok = bool(columns) and bool(rows)
        out = {
            'schema': 'gig.nasdaq_data_link.dataset.v1',
            'dataset': dataset,
            'status': 'LIVE_OBSERVED' if ok else 'ERROR',
            'origin': 'LIVE_OBSERVED' if ok else 'UNAVAILABLE',
            'reason': None if ok else 'Nasdaq Data Link returned no rows (check key or dataset entitlements).',
            'columns': columns,
            'rows': rows,
        }
        if ok:
            if len(self._cache) >= 32:
                self._cache.pop(next(iter(self._cache)))
            self._cache[dataset] = (now, out)
        return out


def provider_readiness_summary(environment: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Returns sanitized boolean readiness flags for all 10 free providers (zero secrets)."""
    env = os.environ if environment is None else environment
    local = is_local_only_environment(env)
    return {
        'schema': 'gig.providers.readiness.v1',
        'local_environment': local,
        'providers': {
            'alpaca': bool((env.get('APCA_API_KEY_ID') or env.get('ALPACA_API_KEY_ID') or env.get('ALPACA_API_KEY')) and (env.get('APCA_API_SECRET_KEY') or env.get('ALPACA_API_SECRET_KEY') or env.get('ALPACA_SECRET_KEY'))),
            'sec_edgar': bool(env.get('GIG_SEC_USER_AGENT') or env.get('EDGAR_USER_AGENT')),
            'kraken': local,
            'coinbase': local,
            'fred': bool((env.get('FRED_API_KEY') or '').strip()),
            'finnhub': bool((env.get('FINNHUB_API_KEY') or '').strip()),
            'polygon': bool((env.get('POLYGON_API_KEY') or '').strip()),
            'alphavantage': bool((env.get('ALPHA_VANTAGE_API_KEY') or env.get('ALPHAVANTAGE_API_KEY') or '').strip()),
            'twelvedata': bool((env.get('TWELVE_DATA_API_KEY') or env.get('TWELVEDATA_API_KEY') or '').strip()),
            'nasdaq_data_link': bool((env.get('NASDAQ_DATA_LINK_API_KEY') or env.get('NASDAQ_API_KEY') or '').strip()),
        },
    }
