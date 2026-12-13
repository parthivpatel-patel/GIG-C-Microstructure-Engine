"""Unit tests for Polygon.io, Alpha Vantage, Twelve Data, and Nasdaq Data Link adapters."""
import unittest

from terminal.providers.multi_provider_feeds import (
    AlphaVantageService,
    NasdaqDataLinkService,
    PolygonService,
    TwelveDataService,
    provider_readiness_summary,
)


class MultiProviderFeedsTests(unittest.TestCase):
    def test_polygon_parses_and_protects_key(self):
        def fake_fetch(url: str, _t: float):
            if '/prev?' in url:
                return {'results': [{'o': 190.0, 'h': 195.0, 'l': 189.0, 'c': 194.2, 'v': 50000000, 'vw': 193.1, 'n': 420000, 't': 1700000000000}]}
            if '/reference/tickers/' in url:
                return {'results': {'name': 'Apple Inc.', 'primary_exchange': 'XNAS', 'market_cap': 3e12, 'sic_description': 'Electronic Computers'}}
            return {'market': 'open', 'exchanges': {'nyse': 'open', 'nasdaq': 'open'}}

        res = PolygonService(environment={'POLYGON_API_KEY': 'DUMMY_POLY_SECRET'}, fetcher=fake_fetch).snapshot('aapl')
        self.assertEqual(res['status'], 'LIVE_OBSERVED')
        self.assertEqual(res['prev_bar']['close'], 194.2)
        self.assertEqual(res['reference']['primary_exchange'], 'XNAS')
        self.assertNotIn('DUMMY_POLY_SECRET', repr(res))

        cloud = PolygonService(environment={'CODESPACES': 'true', 'POLYGON_API_KEY': 'DUMMY'}).snapshot('AAPL')
        self.assertEqual(cloud['status'], 'BLOCKED_CLOUD')

    def test_alphavantage_parses_and_handles_rate_limit(self):
        def fake_ok(_url: str, _t: float):
            return {'Symbol': 'MSFT', 'Name': 'Microsoft', 'PERatio': '32.5', 'ForwardPE': '28.1', 'Beta': '0.91', 'AnalystTargetPrice': '480.0'}

        res = AlphaVantageService(environment={'ALPHA_VANTAGE_API_KEY': 'DUMMY_AV_SECRET'}, fetcher=fake_ok).snapshot('msft')
        self.assertEqual(res['status'], 'LIVE_OBSERVED')
        self.assertEqual(res['overview']['pe_ratio'], 32.5)
        self.assertNotIn('DUMMY_AV_SECRET', repr(res))

        limited = AlphaVantageService(environment={'ALPHA_VANTAGE_API_KEY': 'DUMMY'}, fetcher=lambda *_: {'Note': 'API rate limit'}).snapshot('MSFT')
        self.assertEqual(limited['status'], 'RATE_LIMITED')

    def test_twelvedata_parses_quote_and_bars(self):
        def fake_fetch(url: str, _t: float):
            if '/quote?' in url:
                return {'name': 'NVIDIA Corp', 'exchange': 'NASDAQ', 'currency': 'USD', 'close': '138.4', 'change': '2.1', 'percent_change': '1.54'}
            return {'values': [{'datetime': '2026-12-11', 'open': '136.0', 'high': '139.0', 'low': '135.5', 'close': '138.4', 'volume': '12000000'}]}

        res = TwelveDataService(environment={'TWELVE_DATA_API_KEY': 'DUMMY_TD_SECRET'}, fetcher=fake_fetch).snapshot('nvda', '1day')
        self.assertEqual(res['status'], 'LIVE_OBSERVED')
        self.assertEqual(res['quote']['close'], 138.4)
        self.assertEqual(len(res['bars']), 1)
        self.assertNotIn('DUMMY_TD_SECRET', repr(res))

    def test_nasdaq_data_link_parses_and_validates_dataset(self):
        def fake_fetch(_url: str, _t: float):
            return {'dataset_data': {'column_names': ['Date', '2 YR', '10 YR'], 'data': [['2026-12-11', 4.12, 4.45]]}}

        res = NasdaqDataLinkService(environment={'NASDAQ_API_KEY': 'DUMMY_NDL_SECRET'}, fetcher=fake_fetch).snapshot('USTREASURY/YIELD')
        self.assertEqual(res['status'], 'LIVE_OBSERVED')
        self.assertEqual(res['columns'], ['Date', '2 YR', '10 YR'])
        self.assertNotIn('DUMMY_NDL_SECRET', repr(res))
        with self.assertRaises(ValueError):
            NasdaqDataLinkService(environment={'NASDAQ_API_KEY': 'DUMMY'}).snapshot('../bad/path')

    def test_readiness_summary_reports_booleans_without_secrets(self):
        summary = provider_readiness_summary({
            'POLYGON_API_KEY': 'SECRET_1',
            'ALPHA_VANTAGE_API_KEY': 'SECRET_2',
            'TWELVE_DATA_API_KEY': 'SECRET_3',
            'NASDAQ_DATA_LINK_API_KEY': 'SECRET_4',
            'FRED_API_KEY': 'SECRET_5',
            'FINNHUB_API_KEY': 'SECRET_6',
        })
        self.assertTrue(summary['providers']['polygon'])
        self.assertTrue(summary['providers']['alphavantage'])
        self.assertTrue(summary['providers']['twelvedata'])
        self.assertTrue(summary['providers']['nasdaq_data_link'])
        self.assertNotIn('SECRET_', repr(summary))


if __name__ == '__main__':
    unittest.main()
