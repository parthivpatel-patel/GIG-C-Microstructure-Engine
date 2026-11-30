from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from scripts.reconcile_listing_sources import reconcile


class ListingOperation(unittest.IsolatedAsyncioTestCase):
    def fixture(self):
        coverage = {'classification':'OBSERVED_OFFICIAL_RESPONSE','exact_ticker_matches':3}
        directory = SimpleNamespace(approved=Mock(return_value=True),refresh=AsyncMock(),
                                    view=Mock(return_value={
                                        'issuer_coverage':coverage,'status':'ACCEPTED',
                                        'source':{'snapshot_sha256':'a'*64},
                                        'sec_identity_source':{'sha256':'b'*64}}))
        return SimpleNamespace(permission=Mock(),directory=directory,refresh_identities=AsyncMock())

    async def test_requires_both_gates_before_requests(self):
        for gate in ('sec','directory'):
            work = self.fixture()
            if gate == 'sec':
                work.permission.side_effect = ValueError('SEC disabled')
            else:
                work.directory.approved.return_value = False
            with self.assertRaises(ValueError):
                await reconcile(work)
            work.directory.refresh.assert_not_awaited()
            work.refresh_identities.assert_not_awaited()

    async def test_requires_observed_comparable_receipts(self):
        work = self.fixture()
        result = await reconcile(work)
        self.assertEqual(result['coverage']['exact_ticker_matches'],3)
        work.permission.assert_called_once_with('sec')
        work.directory.refresh.assert_awaited_once()
        work.refresh_identities.assert_awaited_once()
        work.directory.view.return_value['issuer_coverage']['classification'] = 'HISTORICAL_SYNTHETIC'
        with self.assertRaisesRegex(ValueError,'observed_reconciliation_unavailable'):
            await reconcile(work)
