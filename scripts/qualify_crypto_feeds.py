"""Local-only sanitized qualification script for Kraken and Coinbase Exchange feeds.

PowerShell-compatible, read-only, zero-spending, no-recording verification harness.
Never emits raw provider frames, prices, order-book payloads, or credentials.
Refuses to open any live WebSocket unless ``--execute`` is explicitly passed AND
explicit local-only processing permissions are verified on a non-cloud localhost host.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Mapping

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from terminal.providers.kraken import ProviderError  # noqa: E402
from terminal.providers.supervisor import (  # noqa: E402
    FeedSupervisor,
    SYMBOLS,
    configured_permission,
    is_local_only_environment,
)

PROVIDERS = ("kraken", "coinbase")


def _permission_check(environment: Mapping[str, str], provider: str) -> dict:
    enabled_key = "GIG_LIVE_ENABLED" if provider == "kraken" else "GIG_COINBASE_ENABLED"
    enabled = environment.get(enabled_key) == "1"
    local_env = is_local_only_environment(environment)
    result = {
        "provider": provider,
        "enabled": enabled,
        "local_only_environment": local_env,
        "permission_valid": False,
        "deployment_scope": None,
        "recording_approved": False,
        "diagnostic_category": "ok",
    }
    if not enabled:
        result["diagnostic_category"] = "live_disabled_pending_protocol_and_usage_review"
        return result
    try:
        permission = configured_permission(environment, provider)
        permission.require_live()
    except ProviderError as error:
        result["diagnostic_category"] = error.code
        return result
    result["deployment_scope"] = permission.deployment_scope
    result["recording_approved"] = bool(permission.recording_approved)
    if permission.deployment_scope != "local":
        result["diagnostic_category"] = "local_deployment_scope_required"
        return result
    if permission.recording_approved:
        result["diagnostic_category"] = "recording_must_be_disabled"
        return result
    result["permission_valid"] = True
    return result


async def qualify_provider(
    provider: str,
    *,
    symbol: str = "BTC/USD",
    seconds: float = 10.0,
    execute: bool = False,
    environment: Mapping[str, str] | None = None,
    transport=None,
    require_observed_provenance: bool = True,
    shutdown_seconds: float = 3.0,
) -> dict:
    env = os.environ if environment is None else environment
    if provider not in PROVIDERS:
        raise ProviderError("configuration")
    if symbol not in SYMBOLS:
        raise ProviderError("configuration")
    if not (1.0 <= seconds <= 30.0):
        raise ProviderError("qualification_duration_budget")

    preflight = _permission_check(env, provider)
    base = {
        "provider": provider,
        "symbol": symbol,
        "mode": "live_local_qualification" if execute else "dry_run",
        "qualified": False,
        "deployment_scope": preflight["deployment_scope"],
        "local_only_environment": preflight["local_only_environment"],
        "recording_enabled": False,
        "diagnostic_category": preflight["diagnostic_category"],
        "diagnostic_detail": None,
        "acquisition": {
            "passed": False,
            "diagnostic_category": preflight["diagnostic_category"],
        },
        "shutdown": {
            "clean": True,
            "reason": "not_started",
            "retired_worker_pending": False,
        },
        "raw_provider_data_emitted": False,
        "credentials_emitted": False,
    }
    if not preflight["permission_valid"]:
        return base
    if not execute:
        base["qualified"] = True
        base["diagnostic_category"] = "ready_for_local_execution"
        base["acquisition"]["passed"] = True
        base["acquisition"]["diagnostic_category"] = "ready_for_local_execution"
        return base

    supervisor = FeedSupervisor(
        environment=dict(env),
        transport=transport,
        shutdown_seconds=shutdown_seconds,
    )
    view = None
    start_error = None
    start_detail = None
    try:
        await supervisor.start(symbol, provider=provider)
        deadline = asyncio.get_running_loop().time() + seconds
        while asyncio.get_running_loop().time() < deadline:
            view = supervisor.view()
            feed = view["feed"]
            if feed["state"] == "ERROR":
                break
            if (
                feed["snapshots"] >= 1
                and feed["updates"] >= 1
                and feed["state"] in ("LIVE_VERIFIED", "TESTED_WITH_FIXTURES")
            ):
                break
            await asyncio.sleep(0.25)
        view = supervisor.view()
    except ProviderError as error:
        start_error = error.code
        start_detail = dict(error.diagnostic) if error.diagnostic else None
        view = supervisor.view()
    except Exception:
        start_error = "provider_transport_or_integrity_failure"
        view = supervisor.view()

    shutdown_clean = False
    shutdown_reason = "ok"
    retired_worker_pending = False
    try:
        await supervisor.close()
        shutdown_clean = True
    except ProviderError as error:
        shutdown_reason = error.code
        retired_worker_pending = bool(supervisor.retired and not supervisor.retired.done())
    except Exception:
        shutdown_reason = "shutdown_runtime_error"
        retired_worker_pending = bool(supervisor.retired and not supervisor.retired.done())

    base["shutdown"] = {
        "clean": shutdown_clean,
        "reason": shutdown_reason,
        "retired_worker_pending": retired_worker_pending,
    }

    if start_error is not None:
        base["diagnostic_category"] = start_error if shutdown_clean else shutdown_reason
        base["diagnostic_detail"] = start_detail
        base["acquisition"] = {
            "passed": False,
            "diagnostic_category": start_error,
        }
        return base

    feed = view["feed"]
    metrics = view["metrics"]
    depth = feed["native_depth_counts"]
    observed_ok = (
        view["origin"] == "LIVE_OBSERVED"
        and feed["state"] == "LIVE_VERIFIED"
        and bool(feed["real_time"])
    ) if require_observed_provenance else (
        feed["state"] in ("LIVE_VERIFIED", "TESTED_WITH_FIXTURES")
    )
    acquisition_passed = (
        observed_ok
        and not feed["stale"]
        and feed["snapshots"] >= 1
        and feed["updates"] >= 1
        and depth["bids"] > 0
        and depth["asks"] > 0
        and metrics["spread"] is not None
        and metrics["midprice"] is not None
    )
    if acquisition_passed:
        acq_diag_category = "ok"
    elif feed["state"] == "ERROR":
        acq_diag_category = str(feed["reason"])
    elif require_observed_provenance and view["origin"] != "LIVE_OBSERVED":
        acq_diag_category = "observed_provenance_required"
    elif feed["snapshots"] < 1:
        acq_diag_category = "snapshot_not_received"
    elif feed["updates"] < 1:
        acq_diag_category = "subsequent_market_updates_not_received"
    else:
        acq_diag_category = str(feed["reason"])

    qualified = acquisition_passed and shutdown_clean
    overall_diag = "ok" if qualified else (acq_diag_category if not acquisition_passed else shutdown_reason)
    acquisition_summary = {
        "passed": acquisition_passed,
        "diagnostic_category": acq_diag_category,
        "origin": view["origin"],
        "feed_state": feed["state"],
        "feed_reason": feed["reason"],
        "real_time": bool(feed["real_time"]),
        "stale": bool(feed["stale"]),
        "snapshots": int(feed["snapshots"]),
        "updates": int(feed["updates"]),
        "messages": int(feed["messages"]),
        "failures": int(feed["failures"]),
        "reconnections": int(feed["reconnections"]),
        "native_depth_counts": {"bids": int(depth["bids"]), "asks": int(depth["asks"])},
        "has_spread": metrics["spread"] is not None,
        "has_midprice": metrics["midprice"] is not None,
        "integrity": feed["integrity"],
    }
    base.update(
        {
            "qualified": qualified,
            "origin": view["origin"],
            "feed_state": feed["state"],
            "feed_reason": feed["reason"],
            "real_time": bool(feed["real_time"]),
            "stale": bool(feed["stale"]),
            "snapshots": int(feed["snapshots"]),
            "updates": int(feed["updates"]),
            "messages": int(feed["messages"]),
            "failures": int(feed["failures"]),
            "reconnections": int(feed["reconnections"]),
            "native_depth_counts": {"bids": int(depth["bids"]), "asks": int(depth["asks"])},
            "has_spread": metrics["spread"] is not None,
            "has_midprice": metrics["midprice"] is not None,
            "integrity": feed["integrity"],
            "recording_enabled": bool(view["provenance"]["recording_enabled"]),
            "diagnostic_category": overall_diag,
            "diagnostic_detail": feed.get("last_diagnostic"),
            "acquisition": acquisition_summary,
        }
    )
    return base


async def run_qualification(
    providers: tuple[str, ...],
    *,
    symbol: str = "BTC/USD",
    seconds: float = 10.0,
    execute: bool = False,
    environment: Mapping[str, str] | None = None,
    transports: Mapping[str, object] | None = None,
    require_observed_provenance: bool = True,
    shutdown_seconds: float = 3.0,
) -> dict:
    results = []
    cleanup_blocked = False
    for provider in providers:
        if cleanup_blocked:
            results.append(
                {
                    "provider": provider,
                    "symbol": symbol,
                    "mode": "live_local_qualification" if execute else "dry_run",
                    "qualified": False,
                    "deployment_scope": None,
                    "local_only_environment": is_local_only_environment(
                        os.environ if environment is None else environment
                    ),
                    "recording_enabled": False,
                    "diagnostic_category": "skipped_prior_provider_cleanup_unconfirmed",
                    "diagnostic_detail": None,
                    "acquisition": {
                        "passed": False,
                        "diagnostic_category": "skipped_prior_provider_cleanup_unconfirmed",
                    },
                    "shutdown": {
                        "clean": True,
                        "reason": "not_started",
                        "retired_worker_pending": False,
                    },
                    "raw_provider_data_emitted": False,
                    "credentials_emitted": False,
                }
            )
            continue
        item = await qualify_provider(
            provider,
            symbol=symbol,
            seconds=seconds,
            execute=execute,
            environment=environment,
            transport=None if transports is None else transports.get(provider),
            require_observed_provenance=require_observed_provenance,
            shutdown_seconds=shutdown_seconds,
        )
        results.append(item)
        if item["shutdown"]["retired_worker_pending"]:
            cleanup_blocked = True
    return {
        "schema": "gig.crypto_local_qualification.v1",
        "mode": "live_local_qualification" if execute else "dry_run",
        "symbol": symbol,
        "all_qualified": all(item["qualified"] for item in results),
        "raw_provider_data_emitted": False,
        "credentials_emitted": False,
        "recording_enabled": False,
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sanitized local-only qualification for Kraken and Coinbase Exchange feeds."
    )
    parser.add_argument(
        "--provider",
        choices=("kraken", "coinbase", "both"),
        default="both",
        help="Provider(s) to qualify (default: both).",
    )
    parser.add_argument(
        "--symbol",
        choices=SYMBOLS,
        default="BTC/USD",
        help="Normalized crypto pair to qualify (default: BTC/USD).",
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=10.0,
        help="Bounded observation window per provider in seconds (1..30, default: 10).",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Explicitly execute live local-only WebSocket qualification. Without this flag, runs offline permission dry-run only.",
    )
    args = parser.parse_args(argv)
    targets = PROVIDERS if args.provider == "both" else (args.provider,)
    report = asyncio.run(
        run_qualification(
            targets,
            symbol=args.symbol,
            seconds=args.seconds,
            execute=args.execute,
        )
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["all_qualified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
