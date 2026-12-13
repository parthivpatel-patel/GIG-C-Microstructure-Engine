"""Local-only official FRED (Federal Reserve) and Finnhub free-tier market-data adapters.

Security & provenance guarantees:
  * Strictly refuses outbound connections outside local-only workstation environments.
  * API keys are read from server-side environment variables and are NEVER returned
    to the browser, logged, or embedded in error messages.
  * Missing or "." FRED values remain None (never fabricated or forward-filled).
  * Bounded in-memory TTL cache prevents redundant API calls and respects free-tier limits.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Mapping

from terminal.providers.supervisor import is_local_only_environment

SYMBOL_RE = re.compile(r'^[A-Z][A-Z0-9.-]{0,9}$')

FRED_SERIES: tuple[tuple[str, str, str], ...] = (
    ('DGS3MO', 'US 3M Treasury', '%'),
    ('DGS2', 'US 2Y Treasury', '%'),
    ('DGS5', 'US 5Y Treasury', '%'),
    ('DGS10', 'US 10Y Treasury', '%'),
    ('DGS30', 'US 30Y Treasury', '%'),
    ('T10Y2Y', '10Y–2Y Spread', '%'),
    ('SOFR', 'SOFR Overnight', '%'),
    ('VIXCLS', 'CBOE VIX', 'pts'),
    ('BAMLH0A0HYM2', 'US HY Credit OAS', '%'),
)

Fetcher = Callable[[str, float], dict[str, Any] | list[Any]]


def _default_http_json(url: str, timeout: float = 8.0) -> Any:
    req = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'GIG-Workstation/1.0'})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(2 * 1024 * 1024)
    return json.loads(raw.decode('utf-8'))


def _parse_float(value: Any) -> float | None:
    if value is None or value == '' or value == '.':
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num or num in (float('inf'), float('-inf')):
        return None
    return num


def _sanitize_url(url: Any) -> str | None:
    if not isinstance(url, str):
        return None
    u = url.strip()
    if u.startswith('https://') or u.startswith('http://'):
        return u[:512]
    return None


class FredService:
    """Official FRED API v1 adapter for US Treasury yield curve & macro regime indicators."""

    def __init__(
        self,
        environment: Mapping[str, str] | None = None,
        fetcher: Fetcher | None = None,
        clock: Callable[[], float] | None = None,
        cache_ttl_seconds: float = 900.0,
    ) -> None:
        self._env = os.environ if environment is None else environment
        self._fetch = _default_http_json if fetcher is None else fetcher
        self._clock = time.monotonic if clock is None else clock
        self._ttl = cache_ttl_seconds
        self._cached: tuple[float, dict[str, Any]] | None = None

    def snapshot(self, force_refresh: bool = False) -> dict[str, Any]:
        if not is_local_only_environment(self._env):
            return {
                'schema': 'gig.macro.fred.v1',
                'status': 'BLOCKED_CLOUD',
                'origin': 'UNAVAILABLE',
                'reason': 'FRED outbound requests are restricted to local workstation environments.',
                'series': [],
                'yield_curve': [],
            }
        api_key = (self._env.get('FRED_API_KEY') or '').strip()
        if not api_key:
            return {
                'schema': 'gig.macro.fred.v1',
                'status': 'NOT_CONFIGURED',
                'origin': 'UNAVAILABLE',
                'reason': 'Add FRED_API_KEY to your local .env file to load live Federal Reserve rates and macro series.',
                'series': [],
                'yield_curve': [],
            }
        if self._env.get('GIG_FRED_ENABLED') == '0':
            return {
                'schema': 'gig.macro.fred.v1',
                'status': 'DISABLED',
                'origin': 'UNAVAILABLE',
                'reason': 'FRED integration disabled via GIG_FRED_ENABLED=0.',
                'series': [],
                'yield_curve': [],
            }

        now = self._clock()
        if not force_refresh and self._cached and (now - self._cached[0]) < self._ttl:
            return self._cached[1]

        series_out: list[dict[str, Any]] = []
        errors = 0
        for series_id, label, unit in FRED_SERIES:
            params = urllib.parse.urlencode({
                'series_id': series_id,
                'api_key': api_key,
                'file_type': 'json',
                'sort_order': 'desc',
                'limit': '12',
            })
            url = f'https://api.stlouisfed.org/fred/series/observations?{params}'
            try:
                payload = self._fetch(url, 8.0)
                obs = payload.get('observations', []) if isinstance(payload, dict) else []
                valid_pts: list[tuple[str, float]] = []
                for item in obs:
                    if not isinstance(item, dict):
                        continue
                    v = _parse_float(item.get('value'))
                    d = str(item.get('date') or '')
                    if v is not None and d:
                        valid_pts.append((d, v))
                latest_date, latest_val = valid_pts[0] if valid_pts else (None, None)
                prev_val = valid_pts[1][1] if len(valid_pts) > 1 else None
                change = (latest_val - prev_val) if (latest_val is not None and prev_val is not None) else None
                series_out.append({
                    'id': series_id,
                    'label': label,
                    'unit': unit,
                    'value': latest_val,
                    'previous': prev_val,
                    'change': round(change, 6) if change is not None else None,
                    'date': latest_date,
                    'status': 'AVAILABLE' if latest_val is not None else 'UNAVAILABLE',
                })
            except Exception:
                errors += 1
                series_out.append({
                    'id': series_id,
                    'label': label,
                    'unit': unit,
                    'value': None,
                    'previous': None,
                    'change': None,
                    'date': None,
                    'status': 'ERROR',
                })

        curve_ids = (('DGS3MO', '3M'), ('DGS2', '2Y'), ('DGS5', '5Y'), ('DGS10', '10Y'), ('DGS30', '30Y'))
        by_id = {row['id']: row for row in series_out}
        yield_curve = [
            {'tenor': tenor, 'series_id': sid, 'yield_pct': by_id[sid]['value'], 'date': by_id[sid]['date']}
            for sid, tenor in curve_ids
            if sid in by_id and by_id[sid]['value'] is not None
        ]

        spread_2s10s = by_id.get('T10Y2Y', {}).get('value')
        regime = 'UNAVAILABLE'
        if spread_2s10s is not None:
            regime = 'INVERTED' if spread_2s10s < 0 else 'FLAT' if spread_2s10s < 0.25 else 'NORMAL'

        any_available = any(row['status'] == 'AVAILABLE' for row in series_out)
        result = {
            'schema': 'gig.macro.fred.v1',
            'status': 'LIVE_OBSERVED' if any_available else 'ERROR',
            'origin': 'LIVE_OBSERVED' if any_available else 'UNAVAILABLE',
            'reason': None if any_available else 'Unable to reach FRED API (check FRED_API_KEY and network).',
            'curve_regime': regime,
            'errors': errors,
            'series': series_out,
            'yield_curve': yield_curve,
        }
        if any_available:
            self._cached = (now, result)
        return result


class FinnhubService:
    """Official Finnhub API v1 adapter for US equity quotes, company news, and EPS surprises."""

    def __init__(
        self,
        environment: Mapping[str, str] | None = None,
        fetcher: Fetcher | None = None,
        clock: Callable[[], float] | None = None,
        quote_ttl_seconds: float = 60.0,
    ) -> None:
        self._env = os.environ if environment is None else environment
        self._fetch = _default_http_json if fetcher is None else fetcher
        self._clock = time.monotonic if clock is None else clock
        self._ttl = quote_ttl_seconds
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def snapshot(self, raw_symbol: str, force_refresh: bool = False) -> dict[str, Any]:
        symbol = (raw_symbol or '').strip().upper()
        if not SYMBOL_RE.fullmatch(symbol):
            raise ValueError('invalid_finnhub_symbol')

        if not is_local_only_environment(self._env):
            return {
                'schema': 'gig.finnhub.snapshot.v1',
                'symbol': symbol,
                'status': 'BLOCKED_CLOUD',
                'origin': 'UNAVAILABLE',
                'reason': 'Finnhub outbound requests are restricted to local workstation environments.',
                'quote': None,
                'earnings': [],
                'news': [],
            }

        api_key = (self._env.get('FINNHUB_API_KEY') or '').strip()
        if not api_key:
            return {
                'schema': 'gig.finnhub.snapshot.v1',
                'symbol': symbol,
                'status': 'NOT_CONFIGURED',
                'origin': 'UNAVAILABLE',
                'reason': 'Add FINNHUB_API_KEY to your local .env file to load live quotes, news, and earnings surprises.',
                'quote': None,
                'earnings': [],
                'news': [],
            }
        if self._env.get('GIG_FINNHUB_ENABLED') == '0':
            return {
                'schema': 'gig.finnhub.snapshot.v1',
                'symbol': symbol,
                'status': 'DISABLED',
                'origin': 'UNAVAILABLE',
                'reason': 'Finnhub integration disabled via GIG_FINNHUB_ENABLED=0.',
                'quote': None,
                'earnings': [],
                'news': [],
            }

        now = self._clock()
        cached = self._cache.get(symbol)
        if not force_refresh and cached and (now - cached[0]) < self._ttl:
            return cached[1]

        today = dt.date.today()
        from_date = (today - dt.timedelta(days=14)).isoformat()
        to_date = today.isoformat()

        quote_out: dict[str, Any] | None = None
        earnings_out: list[dict[str, Any]] = []
        news_out: list[dict[str, Any]] = []
        errors = 0
        http_status: int | None = None

        # 1. Quote
        try:
            q_url = 'https://finnhub.io/api/v1/quote?' + urllib.parse.urlencode({'symbol': symbol, 'token': api_key})
            q = self._fetch(q_url, 8.0)
            if isinstance(q, dict) and _parse_float(q.get('c')) not in (None, 0.0):
                quote_out = {
                    'price': _parse_float(q.get('c')),
                    'change': _parse_float(q.get('d')),
                    'change_pct': _parse_float(q.get('dp')),
                    'high': _parse_float(q.get('h')),
                    'low': _parse_float(q.get('l')),
                    'open': _parse_float(q.get('o')),
                    'prev_close': _parse_float(q.get('pc')),
                    'timestamp': int(q['t']) if isinstance(q.get('t'), (int, float)) else None,
                }
        except urllib.error.HTTPError as exc:
            errors += 1
            http_status = http_status or exc.code
        except Exception:
            errors += 1

        # 2. Earnings surprises (latest 4 quarters)
        try:
            e_url = 'https://finnhub.io/api/v1/stock/earnings?' + urllib.parse.urlencode({'symbol': symbol, 'limit': '4', 'token': api_key})
            earns = self._fetch(e_url, 8.0)
            if isinstance(earns, list):
                for item in earns[:4]:
                    if not isinstance(item, dict):
                        continue
                    earnings_out.append({
                        'period': str(item.get('period') or ''),
                        'quarter': item.get('quarter'),
                        'year': item.get('year'),
                        'actual': _parse_float(item.get('actual')),
                        'estimate': _parse_float(item.get('estimate')),
                        'surprise': _parse_float(item.get('surprise')),
                        'surprise_pct': _parse_float(item.get('surprisePercent')),
                    })
        except urllib.error.HTTPError as exc:
            errors += 1
            http_status = http_status or exc.code
        except Exception:
            errors += 1

        # 3. Company news (bounded to 10 most recent items)
        try:
            n_url = 'https://finnhub.io/api/v1/company-news?' + urllib.parse.urlencode({
                'symbol': symbol,
                'from': from_date,
                'to': to_date,
                'token': api_key,
            })
            items = self._fetch(n_url, 8.0)
            if isinstance(items, list):
                for item in items[:10]:
                    if not isinstance(item, dict):
                        continue
                    headline = str(item.get('headline') or '').strip()
                    if not headline:
                        continue
                    news_out.append({
                        'headline': headline[:240],
                        'source': str(item.get('source') or '')[:64],
                        'datetime': int(item['datetime']) if isinstance(item.get('datetime'), (int, float)) else None,
                        'url': _sanitize_url(item.get('url')),
                    })
        except urllib.error.HTTPError as exc:
            errors += 1
            http_status = http_status or exc.code
        except Exception:
            errors += 1

        has_any = quote_out is not None or bool(earnings_out) or bool(news_out)
        if has_any:
            err_reason = None
        elif http_status == 401:
            err_reason = 'Finnhub rejected the API key (HTTP 401). Verify FINNHUB_API_KEY.'
        elif http_status == 403:
            err_reason = 'Finnhub endpoint restricted on current plan (HTTP 403).'
        elif http_status == 429:
            err_reason = 'Finnhub free-tier rate limit reached (HTTP 429). Retry shortly.'
        elif http_status is not None:
            err_reason = f'Finnhub returned HTTP {http_status}.'
        else:
            err_reason = 'No Finnhub data returned for this symbol.'
        result = {
            'schema': 'gig.finnhub.snapshot.v1',
            'symbol': symbol,
            'status': 'LIVE_OBSERVED' if has_any else 'ERROR',
            'origin': 'LIVE_OBSERVED' if has_any else 'UNAVAILABLE',
            'reason': err_reason,
            'errors': errors,
            'quote': quote_out,
            'earnings': earnings_out,
            'news': news_out,
        }
        if has_any:
            if len(self._cache) >= 64:
                self._cache.pop(next(iter(self._cache)))
            self._cache[symbol] = (now, result)
        return result
