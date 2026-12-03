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

        # Deep update outside top 4 updates full book without growing native book beyond limit.
        deep_update = {
            'type': 'l2update',
            'product_id': 'BTC-USD',
            'time': '2026-01-01T00:00:01Z',
            'changes': [['buy', '96.00', '7']],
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

        # Deleting all top 5 bids promotes deeper retained levels (97, 96 with qty 7, 95, 94) accurately.
        delete_top = {
            'type': 'l2update',
            'product_id': 'BTC-USD',
            'time': '2026-01-01T00:00:03Z',
            'changes': [
                ['buy', '100.50', '0'],
                ['buy', '100.00', '0'],
                ['buy', '99.00', '0'],
                ['buy', '98.00', '0'],
            ],
        }
        self.adapter.feed(json.dumps(delete_top), 4)
        state = gig._checked(self.book.state())
        self.assertEqual([b['price_ticks'] for b in state['bids']], ['9700000000', '9600000000', '9500000000', '9400000000'])
        self.assertEqual(state['bids'][1]['quantity'], '700000000')

    def test_level2_50_and_account_ids_subscription_ack_and_sanitized_diagnostic(self):
        ack = {
            'type': 'subscriptions',
            'channels': [
                {'name': 'level2_50', 'product_ids': ['BTC-USD'], 'account_ids': None},
                {'name': 'matches', 'product_ids': ['BTC-USD'], 'account_ids': []},
                {'name': 'heartbeat', 'product_ids': ['BTC-USD'], 'account_ids': None},
            ],
        }
        receipt = self.adapter.feed(json.dumps(ack), 1)
        self.assertEqual(receipt['kind'], 'acknowledgment')

        bad_ack = {
            'type': 'subscriptions',
            'channels': [
                {'name': 'secret_unknown_channel', 'product_ids': ['BTC-USD'], 'unexpected_key': 'secret-value'},
            ],
        }
        with self.assertRaises(ProviderError) as ctx:
            self.adapter.feed(json.dumps(bad_ack), 2)
        self.assertEqual(ctx.exception.code, 'coinbase_subscription')
        diag = ctx.exception.diagnostic
        self.assertIsNotNone(diag)
        self.assertEqual(diag['channel_count'], 1)
        self.assertFalse(diag['channel_structures'][0]['name_allowed'])
        self.assertIn('unexpected_key', diag['channel_structures'][0]['keys'])
        self.assertNotIn('secret_unknown_channel', json.dumps(diag))
        self.assertNotIn('secret-value', json.dumps(diag))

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


class KrakenStatusProtocolTests(unittest.TestCase):
    def test_kraken_status_accepts_official_paired_maintenance_and_emergency_arrays(self):
        from .kraken import KrakenBookAdapter
        adapter = KrakenBookAdapter(lambda **_: None)
        adapter.connect()
        status_msg = {
            'channel': 'status',
            'type': 'update',
            'data': [{
                'api_version': 'v2',
                'connection_id': 13834774380200032777,
                'system': 'online',
                'version': '2.0.0',
                'upcoming_maintenance': [],
                'emergency': [],
            }],
        }
        receipt = adapter.feed(json.dumps(status_msg), 1)
        self.assertEqual(receipt['kind'], 'status')
        self.assertEqual(receipt['upcoming_maintenance'], [])
        self.assertEqual(receipt['emergency'], [])

    def test_kraken_status_rejects_unpaired_or_unknown_fields_with_sanitized_diagnostic(self):
        from .kraken import KrakenBookAdapter
        adapter = KrakenBookAdapter(lambda **_: None)
        adapter.connect()
        unpaired = {
            'channel': 'status',
            'type': 'update',
            'data': [{
                'api_version': 'v2',
                'connection_id': 123,
                'system': 'online',
                'version': '2.0.0',
                'upcoming_maintenance': [],
            }],
        }
        with self.assertRaises(ProviderError) as ctx:
            adapter.feed(json.dumps(unpaired), 1)
        self.assertEqual(ctx.exception.code, 'status_fields')
        self.assertIn('emergency', ctx.exception.diagnostic['missing_keys'])

        unknown = {
            'channel': 'status',
            'type': 'update',
            'data': [{
                'api_version': 'v2',
                'connection_id': 123,
                'system': 'online',
                'version': '2.0.0',
                'mystery_field': 'sensitive-raw-value',
            }],
        }
        with self.assertRaises(ProviderError) as ctx2:
            adapter.feed(json.dumps(unknown), 2)
        self.assertEqual(ctx2.exception.code, 'status_fields')
        self.assertIn('mystery_field', ctx2.exception.diagnostic['unexpected_keys'])
        self.assertNotIn('sensitive-raw-value', json.dumps(ctx2.exception.diagnostic))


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

    async def test_deterministic_protocol_errors_do_not_reconnect_loop(self):
        opens = []

        async def bad_kraken(*args, **kwargs):
            opens.append('kraken')
            yield json.dumps({
                'channel': 'status',
                'type': 'update',
                'data': [{'api_version': 'v2', 'connection_id': 1, 'system': 'online', 'version': '2.0.0', 'unexpected': 'raw'}],
            })

        kr = await qualify_provider(
            'kraken',
            seconds=2.0,
            execute=True,
            environment=LOCAL_KRAKEN_ENV,
            transport=bad_kraken,
            require_observed_provenance=False,
        )
        self.assertFalse(kr['qualified'])
        self.assertEqual(kr['diagnostic_category'], 'status_fields')
        self.assertEqual(kr['reconnections'], 0)
        self.assertEqual(kr['failures'], 1)
        self.assertEqual(len(opens), 1)
        self.assertIn('unexpected', kr['diagnostic_detail']['unexpected_keys'])
        self.assertNotIn('raw', json.dumps(kr['diagnostic_detail']))

        cb_opens = []

        async def bad_coinbase(*args, **kwargs):
            cb_opens.append('coinbase')
            yield json.dumps({
                'type': 'subscriptions',
                'channels': [{'name': 'bad_channel', 'product_ids': ['BTC-USD']}],
            })

        cb = await qualify_provider(
            'coinbase',
            seconds=2.0,
            execute=True,
            environment=LOCAL_COINBASE_ENV,
            transport=bad_coinbase,
            require_observed_provenance=False,
        )
        self.assertFalse(cb['qualified'])
        self.assertEqual(cb['diagnostic_category'], 'coinbase_subscription')
        self.assertEqual(cb['reconnections'], 0)
        self.assertEqual(cb['failures'], 1)
        self.assertEqual(len(cb_opens), 1)
        self.assertIsNotNone(cb['diagnostic_detail'])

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

    async def test_qualify_provider_requires_observed_provenance_and_subsequent_updates(self):
        async def kraken_snapshot_only(*args, **kwargs):
            yield book()
            await asyncio.Event().wait()

        async def kraken_source(*args, **kwargs):
            yield book()
            yield book([('100', '3')], [('101', '2')], kind='update')
            await asyncio.Event().wait()

        async def coinbase_source(*args, **kwargs):
            yield json.dumps(SNAP)
            yield json.dumps(UPDATE)
            await asyncio.Event().wait()

        # Default require_observed_provenance=True rejects synthetic injected transport.
        rejected_synthetic = await qualify_provider(
            'kraken',
            seconds=1.0,
            execute=True,
            environment=LOCAL_KRAKEN_ENV,
            transport=kraken_source,
        )
        self.assertFalse(rejected_synthetic['qualified'])
        self.assertEqual(rejected_synthetic['diagnostic_category'], 'observed_provenance_required')

        # Snapshot alone without subsequent market updates cannot pass qualification.
        snapshot_only = await qualify_provider(
            'kraken',
            seconds=1.0,
            execute=True,
            environment=LOCAL_KRAKEN_ENV,
            transport=kraken_snapshot_only,
            require_observed_provenance=False,
        )
        self.assertFalse(snapshot_only['qualified'])
        self.assertEqual(snapshot_only['diagnostic_category'], 'subsequent_market_updates_not_received')

        kr = await qualify_provider(
            'kraken',
            seconds=2.0,
            execute=True,
            environment=LOCAL_KRAKEN_ENV,
            transport=kraken_source,
            require_observed_provenance=False,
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
            require_observed_provenance=False,
        )
        self.assertTrue(cb['qualified'])
        self.assertTrue(cb['acquisition']['passed'])
        self.assertTrue(cb['shutdown']['clean'])
        self.assertEqual(cb['deployment_scope'], 'local')
        self.assertGreaterEqual(cb['snapshots'], 1)
        self.assertGreaterEqual(cb['updates'], 1)
        self.assertTrue(cb['has_spread'])
        self.assertTrue(cb['has_midprice'])
        self.assertFalse(cb['recording_enabled'])
        self.assertFalse(cb['raw_provider_data_emitted'])

    async def test_websocket_close_delay_aborts_transport_within_bounded_time(self):
        from unittest.mock import patch
        from .kraken import _close_websocket, live_messages as kraken_live
        from .coinbase_transport import live_messages as coinbase_live

        class FakeTransport:
            def __init__(self):
                self.aborted = False

            def abort(self):
                self.aborted = True

        class HungCloseWS:
            def __init__(self):
                self.transport = FakeTransport()
                self.close_called = False

            async def close(self):
                self.close_called = True
                await asyncio.Event().wait()

        ws = HungCloseWS()
        started = asyncio.get_running_loop().time()
        await _close_websocket(ws, timeout=0.05)
        elapsed = asyncio.get_running_loop().time() - started
        self.assertTrue(ws.close_called)
        self.assertTrue(ws.transport.aborted)
        self.assertLess(elapsed, 0.5)

        # Verify both Kraken and Coinbase live_messages configure close_timeout=1.
        recorded_kwargs = []

        class RecordingConnector:
            def __init__(self, *args, **kwargs):
                recorded_kwargs.append(kwargs)
                self.transport = FakeTransport()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def send(self, value):
                return None

            async def recv(self):
                return '{"channel":"heartbeat"}'

            async def close(self):
                return None

        perm = Permission(
            docs_reviewed=True,
            private_display_approved=True,
            local_processing_approved=True,
            deployment_scope='local',
            evidence_reference='local-test',
        )
        with patch('websockets.asyncio.client.connect', RecordingConnector):
            ks = kraken_live(perm, stop=asyncio.Event(), symbol='BTC/USD')
            await anext(ks)
            await ks.aclose()
            cs = coinbase_live(perm, stop=asyncio.Event(), symbol='BTC/USD')
            await anext(cs)
            await cs.aclose()
        self.assertEqual([kw['close_timeout'] for kw in recorded_kwargs], [1, 1])

    async def test_cancellation_during_active_reception_retires_worker_cleanly(self):
        closed = asyncio.Event()

        async def active_stream(*args, **kwargs):
            try:
                yield book()
                while True:
                    await asyncio.sleep(0.01)
                    yield book([('100', '3')], [('101', '2')], kind='update')
            finally:
                closed.set()

        feed = FeedSupervisor(environment=LOCAL_KRAKEN_ENV, transport=active_stream, shutdown_seconds=1.0)
        await feed.start(provider='kraken')
        for _ in range(100):
            if feed.messages >= 2:
                break
            await asyncio.sleep(0.01)
        self.assertGreaterEqual(feed.messages, 2)
        await feed.close()
        self.assertTrue(closed.is_set())
        self.assertIsNone(feed.retired)
        self.assertFalse(feed.view()['feed']['retired_worker_pending'])

    async def test_worker_shutdown_failure_preserves_acquisition_and_fails_qualification(self):
        release = asyncio.Event()

        async def hung_cleanup_stream(*args, **kwargs):
            try:
                yield book()
                yield book([('100', '3')], [('101', '2')], kind='update')
                await asyncio.Event().wait()
            finally:
                while not release.is_set():
                    try:
                        await release.wait()
                    except asyncio.CancelledError:
                        continue

        try:
            res = await qualify_provider(
                'kraken',
                seconds=1.0,
                execute=True,
                environment=LOCAL_KRAKEN_ENV,
                transport=hung_cleanup_stream,
                require_observed_provenance=False,
                shutdown_seconds=0.05,
            )
            self.assertFalse(res['qualified'])
            self.assertTrue(res['acquisition']['passed'])
            self.assertGreaterEqual(res['acquisition']['snapshots'], 1)
            self.assertGreaterEqual(res['acquisition']['updates'], 1)
            self.assertTrue(res['acquisition']['has_spread'])
            self.assertTrue(res['acquisition']['has_midprice'])
            self.assertFalse(res['shutdown']['clean'])
            self.assertEqual(res['shutdown']['reason'], 'worker_shutdown_pending')
            self.assertTrue(res['shutdown']['retired_worker_pending'])
            self.assertEqual(res['diagnostic_category'], 'worker_shutdown_pending')
            self.assertFalse(res['raw_provider_data_emitted'])
        finally:
            release.set()
            await asyncio.sleep(0.02)

    async def test_provider_failure_with_clean_shutdown_still_tests_second_provider(self):
        async def bad_kraken(*args, **kwargs):
            yield json.dumps({
                'channel': 'status',
                'type': 'update',
                'data': [{'api_version': 'v2', 'connection_id': 1, 'system': 'online', 'version': '2.0.0', 'bad': 'x'}],
            })

        async def good_coinbase(*args, **kwargs):
            yield json.dumps(SNAP)
            yield json.dumps(UPDATE)
            await asyncio.Event().wait()

        env = {**LOCAL_KRAKEN_ENV, **LOCAL_COINBASE_ENV}
        report = await run_qualification(
            ('kraken', 'coinbase'),
            seconds=2.0,
            execute=True,
            environment=env,
            transports={'kraken': bad_kraken, 'coinbase': good_coinbase},
            require_observed_provenance=False,
        )
        self.assertFalse(report['all_qualified'])
        kr, cb = report['results']
        self.assertFalse(kr['qualified'])
        self.assertFalse(kr['acquisition']['passed'])
        self.assertTrue(kr['shutdown']['clean'])
        self.assertFalse(kr['shutdown']['retired_worker_pending'])
        self.assertTrue(cb['qualified'])
        self.assertTrue(cb['acquisition']['passed'])
        self.assertTrue(cb['shutdown']['clean'])

    async def test_unconfirmed_prior_cleanup_skips_second_provider_safely(self):
        release = asyncio.Event()
        coinbase_called = []

        async def hung_kraken(*args, **kwargs):
            try:
                yield book()
                yield book([('100', '3')], [('101', '2')], kind='update')
                await asyncio.Event().wait()
            finally:
                while not release.is_set():
                    try:
                        await release.wait()
                    except asyncio.CancelledError:
                        continue

        async def coinbase_should_not_run(*args, **kwargs):
            coinbase_called.append(1)
            yield json.dumps(SNAP)

        env = {**LOCAL_KRAKEN_ENV, **LOCAL_COINBASE_ENV}
        try:
            report = await run_qualification(
                ('kraken', 'coinbase'),
                seconds=1.0,
                execute=True,
                environment=env,
                transports={'kraken': hung_kraken, 'coinbase': coinbase_should_not_run},
                require_observed_provenance=False,
                shutdown_seconds=0.05,
            )
            self.assertFalse(report['all_qualified'])
            kr, cb = report['results']
            self.assertTrue(kr['shutdown']['retired_worker_pending'])
            self.assertEqual(coinbase_called, [])
            self.assertFalse(cb['qualified'])
            self.assertEqual(cb['diagnostic_category'], 'skipped_prior_provider_cleanup_unconfirmed')
        finally:
            release.set()
            await asyncio.sleep(0.02)

    def test_alpaca_local_processing_scope_allowed_locally_and_rejected_in_cloud(self):
        from ..stocks.service import StockWorkspace, AccessError
        base = {
            'GIG_ALPACA_ENABLED': '1',
            'GIG_ALPACA_PROTOCOL_REVIEWED': '1',
            'GIG_ALPACA_PRIVATE_DISPLAY_APPROVED': '1',
            'GIG_ALPACA_LOCAL_PROCESSING_APPROVED': '1',
            'GIG_ALPACA_NO_COST_CONFIRMED': '1',
            'GIG_ALPACA_PERMISSION_REFERENCE': 'local-research-2026',
            'ALPACA_API_KEY_ID': 'authored_key',
            'ALPACA_API_SECRET_KEY': 'authored_secret',
        }
        local_ws = StockWorkspace(environment=base, fetcher=lambda *_: None)
        self.assertTrue(local_ws.configuration()['alpaca']['ready'])
        self.assertEqual(local_ws.configuration()['alpaca']['missing_configuration'], [])

        cloud_ws = StockWorkspace(environment={**base, 'CODESPACES': 'true'}, fetcher=lambda *_: None)
        self.assertFalse(cloud_ws.configuration()['alpaca']['ready'])
        self.assertIn('GIG_ALPACA_CLOUD_PROCESSING_APPROVED', cloud_ws.configuration()['alpaca']['missing_configuration'])
        with self.assertRaises(AccessError):
            cloud_ws.permission('alpaca')


if __name__ == '__main__':
    unittest.main()
