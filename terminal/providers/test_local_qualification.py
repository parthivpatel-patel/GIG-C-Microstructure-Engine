"""Regression tests for local-only processing permission scope, cloud rejection,
Coinbase level2_batch protocol updates, and sanitized crypto qualification."""
from __future__ import annotations

import asyncio
import json
import unittest
import gig_microstructure as gig

from scripts.qualify_crypto_feeds import qualify_provider, run_qualification
from .coinbase_candidate import CoinbaseCandidate
from .kraken import Permission, ProviderError
from .supervisor import (
    CLOUD_ENVIRONMENT_MARKERS,
    FeedSupervisor,
    configured_permission,
    is_local_only_environment,
)
from .test_coinbase_candidate import SNAP, UPDATE
from .test_kraken import book


LOCAL_KRAKEN_ENV = {
    'GIG_LIVE_ENABLED': '1',
    'GIG_LIVE_PROTOCOL_REVIEWED': '1',
    'GIG_LIVE_PRIVATE_DISPLAY_APPROVED': '1',
    'GIG_LIVE_DEPLOYMENT_SCOPE': 'local',
    'GIG_LIVE_LOCAL_PROCESSING_APPROVED': '1',
    'GIG_LIVE_CLOUD_PROCESSING_APPROVED': '0',
    'GIG_LIVE_RECORDING_RETENTION_APPROVED': '0',
    'GIG_LIVE_PERMISSION_REFERENCE': 'local-owner-terms-review-2026',
}

LOCAL_COINBASE_ENV = {
    k.replace('GIG_LIVE_', 'GIG_COINBASE_'): v for k, v in LOCAL_KRAKEN_ENV.items()
}


class LocalPermissionTests(unittest.TestCase):
    def test_permission_local_scope_requires_local_approval_not_cloud(self):
        perm = Permission(
            docs_reviewed=True,
            private_display_approved=True,
            cloud_processing_approved=False,
            recording_approved=False,
            evidence_reference='local-review-ref',
            local_processing_approved=True,
            deployment_scope='local',
        )
        perm.require_live()

        with self.assertRaisesRegex(ProviderError, 'permission_or_current_protocol_unverified'):
            Permission(
                docs_reviewed=True,
                private_display_approved=True,
                cloud_processing_approved=True,
                recording_approved=False,
                evidence_reference='local-review-ref',
                local_processing_approved=False,
                deployment_scope='local',
            ).require_live()

    def test_permission_cloud_scope_still_requires_cloud_approval(self):
        with self.assertRaisesRegex(ProviderError, 'permission_or_current_protocol_unverified'):
            Permission(
                docs_reviewed=True,
                private_display_approved=True,
                cloud_processing_approved=False,
                recording_approved=False,
                evidence_reference='cloud-review-ref',
                local_processing_approved=True,
                deployment_scope='cloud',
            ).require_live()

        Permission(
            docs_reviewed=True,
            private_display_approved=True,
            cloud_processing_approved=True,
            recording_approved=False,
            evidence_reference='cloud-review-ref',
            local_processing_approved=False,
            deployment_scope='cloud',
        ).require_live()

    def test_permission_rejects_invalid_scope_or_missing_evidence(self):
        for kwargs in (
            dict(docs_reviewed=False, private_display_approved=True, local_processing_approved=True, evidence_reference='ref', deployment_scope='local'),
            dict(docs_reviewed=True, private_display_approved=False, local_processing_approved=True, evidence_reference='ref', deployment_scope='local'),
            dict(docs_reviewed=True, private_display_approved=True, local_processing_approved=True, evidence_reference='', deployment_scope='local'),
            dict(docs_reviewed=True, private_display_approved=True, local_processing_approved=True, evidence_reference='ref', deployment_scope='hybrid'),
        ):
            with self.assertRaises(ProviderError):
                Permission(**kwargs).require_live()

    def test_configured_permission_accepts_clean_local_env_for_both_providers(self):
        for provider, env in (('kraken', LOCAL_KRAKEN_ENV), ('coinbase', LOCAL_COINBASE_ENV)):
            perm = configured_permission(env, provider)
            perm.require_live()
            self.assertEqual(perm.deployment_scope, 'local')
            self.assertTrue(perm.local_processing_approved)
            self.assertFalse(perm.cloud_processing_approved)
            self.assertFalse(perm.recording_approved)

    def test_configured_permission_rejects_local_scope_in_cloud_environments(self):
        for marker in ('CODESPACES', 'GITHUB_ACTIONS', 'CI', 'KUBERNETES_SERVICE_HOST', 'AWS_EXECUTION_ENV', 'GOOGLE_CLOUD_PROJECT'):
            self.assertIn(marker, CLOUD_ENVIRONMENT_MARKERS)
            env = {**LOCAL_KRAKEN_ENV, marker: 'true'}
            self.assertFalse(is_local_only_environment(env))
            with self.assertRaisesRegex(ProviderError, 'cloud_processing_not_approved'):
                configured_permission(env, 'kraken')

            cb_env = {**LOCAL_COINBASE_ENV, marker: '1'}
            with self.assertRaisesRegex(ProviderError, 'cloud_processing_not_approved'):
                configured_permission(cb_env, 'coinbase')

    def test_configured_permission_enforces_loopback_host_and_origins(self):
        good = {
            **LOCAL_KRAKEN_ENV,
            'GIG_HOST': '127.0.0.1',
            'GIG_ALLOWED_ORIGINS': 'http://127.0.0.1:5173,http://localhost:8000',
        }
        self.assertTrue(is_local_only_environment(good))
        configured_permission(good, 'kraken').require_live()

        for bad_override in (
            {'GIG_HOST': '0.0.0.0'},
            {'GIG_HOST': '192.168.1.50'},
            {'GIG_ALLOWED_ORIGINS': 'https://terminal.example.com'},
            {'GIG_ALLOWED_ORIGINS': 'http://localhost:5173,https://remote.example.com'},
        ):
            bad_env = {**LOCAL_KRAKEN_ENV, **bad_override}
            self.assertFalse(is_local_only_environment(bad_env))
            with self.assertRaisesRegex(ProviderError, 'cloud_processing_not_approved'):
                configured_permission(bad_env, 'kraken')

    def test_invalid_deployment_scope_rejected(self):
        env = {**LOCAL_KRAKEN_ENV, 'GIG_LIVE_DEPLOYMENT_SCOPE': 'staging'}
        with self.assertRaisesRegex(ProviderError, 'deployment_scope'):
            configured_permission(env, 'kraken')


class CoinbaseLevel2BatchTests(unittest.TestCase):
    def setUp(self):
        self.book = gig._native.AggregateDepth(256, 1048576)

        def apply(**e):
            gig._checked(
                (self.book.snapshot if e['snapshot'] else self.book.update)(
                    e['bids'], e['asks'], e['sequence']
                )
            )

        self.adapter = CoinbaseCandidate(apply, max_levels=4)

    def test_level2_batch_subscription_ack_accepted(self):
        ack = {
            'type': 'subscriptions',
            'channels': [
                {'name': 'level2_batch', 'product_ids': ['BTC-USD']},
                {'name': 'matches', 'product_ids': ['BTC-USD']},
                {'name': 'heartbeat', 'product_ids': ['BTC-USD']},
            ],
        }
        receipt = self.adapter.feed(json.dumps(ack), 1)
        self.assertEqual(receipt['kind'], 'acknowledgment')

    def test_large_snapshot_retains_best_levels_and_updates_evict_cleanly(self):
        snap = {
            'type': 'snapshot',
            'product_id': 'BTC-USD',
            'bids': [[str(100 - i), '1'] for i in range(10)],
            'asks': [[str(101 + i), '2'] for i in range(10)],
        }
        self.adapter.feed(json.dumps(snap), 1)
        self.assertTrue(self.adapter.status(1)['snapshot_truncated_to_limit'])
        state = gig._checked(self.book.state())
        self.assertEqual(len(state['bids']), 4)
        self.assertEqual(len(state['asks']), 4)
        self.assertEqual([b['price_ticks'] for b in state['bids']], ['10000000000', '9900000000', '9800000000', '9700000000'])
        self.assertEqual([a['price_ticks'] for a in state['asks']], ['10100000000', '10200000000', '10300000000', '10400000000'])

        # Deep update outside top 4 is ignored cleanly without growing book beyond limit.
        deep_update = {
            'type': 'l2update',
            'product_id': 'BTC-USD',
            'time': '2026-01-01T00:00:01Z',
            'changes': [['buy', '50.00', '3']],
        }
        self.adapter.feed(json.dumps(deep_update), 2)
        self.assertEqual(len(gig._checked(self.book.state())['bids']), 4)

        # Better bid enters top 4 and evicts worst retained bid (97.00).
        better_update = {
            'type': 'l2update',
            'product_id': 'BTC-USD',
            'time': '2026-01-01T00:00:02Z',
            'changes': [['buy', '100.50', '5']],
        }
        self.adapter.feed(json.dumps(better_update), 3)
        state = gig._checked(self.book.state())
        self.assertEqual([b['price_ticks'] for b in state['bids']], ['10050000000', '10000000000', '9900000000', '9800000000'])

    def test_oversized_non_snapshot_frame_still_rejected(self):
        oversized_update = json.dumps({
            'type': 'l2update',
            'product_id': 'BTC-USD',
            'time': '2026-01-01T00:00:01Z',
            'changes': [['buy', str(100 - (i % 50)), '1'] for i in range(4000)],
        })
        self.assertGreater(len(oversized_update), 65536)
        with self.assertRaisesRegex(ProviderError, 'payload_limit'):
            self.adapter.feed(oversized_update, 1)


class LocalQualificationHarnessTests(unittest.IsolatedAsyncioTestCase):
    async def test_supervisor_starts_with_local_scope_and_rejects_cloud(self):
        async def source(*args, **kwargs):
            yield book()
            await asyncio.Event().wait()

        feed = FeedSupervisor(environment=LOCAL_KRAKEN_ENV, transport=source)
        try:
            await feed.start(provider='kraken')
            for _ in range(100):
                if feed.messages >= 1:
                    break
                await asyncio.sleep(0.002)
            view = feed.view()
            self.assertEqual(view['provenance']['deployment_scope'], 'local')
            self.assertFalse(view['provenance']['recording_enabled'])
        finally:
            await feed.close()

        cloud_feed = FeedSupervisor(environment={**LOCAL_KRAKEN_ENV, 'GITHUB_ACTIONS': 'true'}, transport=source)
        try:
            with self.assertRaisesRegex(ProviderError, 'cloud_processing_not_approved'):
                await cloud_feed.start(provider='kraken')
            self.assertIsNone(cloud_feed.task)
            self.assertEqual(cloud_feed.reason, 'cloud_processing_not_approved')
        finally:
            await cloud_feed.close()

    async def test_qualify_crypto_feeds_dry_run_and_cloud_rejection(self):
        env = {**LOCAL_KRAKEN_ENV, **LOCAL_COINBASE_ENV}
        report = await run_qualification(('kraken', 'coinbase'), execute=False, environment=env)
        self.assertTrue(report['all_qualified'])
        self.assertEqual(report['mode'], 'dry_run')
        self.assertFalse(report['raw_provider_data_emitted'])
        self.assertFalse(report['credentials_emitted'])
        self.assertFalse(report['recording_enabled'])
        for item in report['results']:
            self.assertEqual(item['deployment_scope'], 'local')
            self.assertEqual(item['diagnostic_category'], 'ready_for_local_execution')

        cloud_report = await run_qualification(
            ('kraken', 'coinbase'),
            execute=False,
            environment={**env, 'CODESPACES': 'true'},
        )
        self.assertFalse(cloud_report['all_qualified'])
        for item in cloud_report['results']:
            self.assertEqual(item['diagnostic_category'], 'cloud_processing_not_approved')

    async def test_qualify_crypto_feeds_rejects_recording_enabled(self):
        env = {**LOCAL_KRAKEN_ENV, 'GIG_LIVE_RECORDING_RETENTION_APPROVED': '1'}
        res = await qualify_provider('kraken', execute=False, environment=env)
        self.assertFalse(res['qualified'])
        self.assertEqual(res['diagnostic_category'], 'recording_must_be_disabled')

    async def test_qualify_provider_synthetic_execution_emits_sanitized_summary(self):
        async def kraken_source(*args, **kwargs):
            yield book()
            yield book([('100', '3')], [('101', '2')], kind='update')
            await asyncio.Event().wait()

        async def coinbase_source(*args, **kwargs):
            yield json.dumps(SNAP)
            yield json.dumps(UPDATE)
            await asyncio.Event().wait()

        kr = await qualify_provider(
            'kraken',
            seconds=2.0,
            execute=True,
            environment=LOCAL_KRAKEN_ENV,
            transport=kraken_source,
        )
        self.assertTrue(kr['qualified'])
        self.assertEqual(kr['deployment_scope'], 'local')
        self.assertGreaterEqual(kr['snapshots'], 1)
        self.assertGreaterEqual(kr['updates'], 1)
        self.assertTrue(kr['has_spread'])
        self.assertTrue(kr['has_midprice'])
        self.assertFalse(kr['recording_enabled'])
        self.assertFalse(kr['raw_provider_data_emitted'])
        self.assertNotIn('bids', kr)
        self.assertNotIn('asks', kr)

        cb = await qualify_provider(
            'coinbase',
            seconds=2.0,
            execute=True,
            environment=LOCAL_COINBASE_ENV,
            transport=coinbase_source,
        )
        self.assertTrue(cb['qualified'])
        self.assertEqual(cb['deployment_scope'], 'local')
        self.assertGreaterEqual(cb['snapshots'], 1)
        self.assertGreaterEqual(cb['updates'], 1)
        self.assertTrue(cb['has_spread'])
        self.assertTrue(cb['has_midprice'])
        self.assertFalse(cb['recording_enabled'])
        self.assertFalse(cb['raw_provider_data_emitted'])


if __name__ == '__main__':
    unittest.main()
