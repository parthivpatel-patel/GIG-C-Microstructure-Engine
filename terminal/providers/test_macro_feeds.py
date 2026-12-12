"""Unit tests for local-only FRED and Finnhub adapters (zero external network calls)."""
import unittest

from terminal.providers.macro_feeds import FinnhubService, FredService


class MacroFeedsTests(unittest.TestCase):
    def test_fred_blocks_cloud_and_reports_not_configured(self):
        cloud = FredService(environment={'CODESPACES': 'true', 'FRED_API_KEY': 'SECRET_KEY'}).snapshot()
        self.assertEqual(cloud['status'], 'BLOCKED_CLOUD')
        self.assertNotIn('SECRET_KEY', repr(cloud))

        unconf = FredService(environment={}).snapshot()
        self.assertEqual(unconf['status'], 'NOT_CONFIGURED')

    def test_fred_parses_yield_curve_missing_dots_and_caches(self):
        calls = 0

        def fake_fetch(url: str, _timeout: float):
            nonlocal calls
            calls += 1
            if 'DGS3MO' in url:
                return {'observations': [{'date': '2026-12-11', 'value': '.'}, {'date': '2026-12-10', 'value': '4.35'}, {'date': '2026-12-09', 'value': '4.30'}]}
            if 'DGS2' in url:
                return {'observations': [{'date': '2026-12-11', 'value': '4.10'}, {'date': '2026-12-10', 'value': '4.05'}]}
            if 'DGS10' in url:
                return {'observations': [{'date': '2026-12-11', 'value': '4.45'}, {'date': '2026-12-10', 'value': '4.40'}]}
            if 'T10Y2Y' in url:
                return {'observations': [{'date': '2026-12-11', 'value': '0.35'}, {'date': '2026-12-10', 'value': '0.30'}]}
            return {'observations': [{'date': '2026-12-11', 'value': '15.2'}]}

        t = [100.0]
        svc = FredService(environment={'FRED_API_KEY': 'MY_SECRET_FRED'}, fetcher=fake_fetch, clock=lambda: t[0])
        res = svc.snapshot()
        self.assertEqual(res['status'], 'LIVE_OBSERVED')
        self.assertEqual(res['curve_regime'], 'NORMAL')
        self.assertNotIn('MY_SECRET_FRED', repr(res))
        dgs3 = next(s for s in res['series'] if s['id'] == 'DGS3MO')
        self.assertEqual(dgs3['value'], 4.35)
        self.assertEqual(dgs3['change'], 0.05)
        self.assertGreaterEqual(len(res['yield_curve']), 3)
        first_calls = calls
        # Cache hit within TTL must not re-fetch
        svc.snapshot()
        self.assertEqual(calls, first_calls)

    def test_finnhub_parses_quote_earnings_news_and_validates_symbol(self):
        def fake_fetch(url: str, _timeout: float):
            if '/quote?' in url:
                return {'c': 195.5, 'd': 2.5, 'dp': 1.29, 'h': 196.0, 'l': 193.0, 'o': 193.5, 'pc': 193.0, 't': 1700000000}
            if '/stock/earnings?' in url:
                return [{'period': '2026-09-30', 'quarter': 3, 'year': 2026, 'actual': 1.64, 'estimate': 1.55, 'surprise': 0.09, 'surprisePercent': 5.81}]
            if '/company-news?' in url:
                return [{'headline': 'NVDA expands data center platform', 'source': 'Reuters', 'datetime': 1700000000, 'url': 'https://example.com/news'}]
            return {}

        svc = FinnhubService(environment={'FINNHUB_API_KEY': 'MY_SECRET_FINN'}, fetcher=fake_fetch)
        res = svc.snapshot('nvda')
        self.assertEqual(res['status'], 'LIVE_OBSERVED')
        self.assertEqual(res['symbol'], 'NVDA')
        self.assertEqual(res['quote']['price'], 195.5)
        self.assertEqual(len(res['earnings']), 1)
        self.assertEqual(len(res['news']), 1)
        self.assertNotIn('MY_SECRET_FINN', repr(res))

        with self.assertRaises(ValueError):
            svc.snapshot('BAD SYMBOL!!')

        cloud = FinnhubService(environment={'GITHUB_ACTIONS': 'true', 'FINNHUB_API_KEY': 'SECRET'}).snapshot('AAPL')
        self.assertEqual(cloud['status'], 'BLOCKED_CLOUD')
        self.assertNotIn('SECRET', repr(cloud))


if __name__ == '__main__':
    unittest.main()
