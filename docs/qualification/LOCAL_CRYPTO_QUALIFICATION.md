# Local-Only Kraken & Coinbase Live Market-Data Qualification

This procedure qualifies read-only, zero-spending, private local display of public L2 market data from **Kraken WebSocket v2** (`wss://ws.kraken.com/v2`) and **Coinbase Exchange WebSocket** (`wss://ws-feed.exchange.coinbase.com/`) on a local workstation.

## Scope & Safeguards

- **Authorized scope**: Private local research and market-data display only.
- **No trading, no recording, no redistribution**: `RECORDING_RETENTION_APPROVED=0` is enforced; no disk capture or redistribution is enabled.
- **Explicit local-only permission scope**:
  - Setting `GIG_LIVE_DEPLOYMENT_SCOPE=local` + `GIG_LIVE_LOCAL_PROCESSING_APPROVED=1` (Kraken) and `GIG_COINBASE_DEPLOYMENT_SCOPE=local` + `GIG_COINBASE_LOCAL_PROCESSING_APPROVED=1` (Coinbase) authorizes localhost-only processing without requiring `CLOUD_PROCESSING_APPROVED=1`.
  - Cloud deployments remain fail-closed: if cloud/CI environment indicators (`CODESPACES`, `GITHUB_ACTIONS`, `CI`, `KUBERNETES_SERVICE_HOST`, `AWS_EXECUTION_ENV`, `GOOGLE_CLOUD_PROJECT`, etc.) or non-loopback `GIG_HOST` / `GIG_ALLOWED_ORIGINS` are detected, `configured_permission` rejects `deployment_scope=local` with `cloud_processing_not_approved`.
  - Cloud deployments (`DEPLOYMENT_SCOPE=cloud`, the default) continue to require explicit `CLOUD_PROCESSING_APPROVED=1`.
- **Protocol alignment**:
  - **Kraken WebSocket v2**: `wss://ws.kraken.com/v2`, public `book` (`depth` 10..1000, `snapshot: true`, CRC32 checksum validation over top 10 bids/asks), `trade`, `status`, `heartbeat`.
  - **Coinbase Exchange WebSocket**: `wss://ws-feed.exchange.coinbase.com/`, public unauthenticated `level2_batch` (replaces auth-required `level2`), `matches`, `heartbeat`, bounded 4 MiB snapshot frame limit, and deterministic top-256 native L2 depth retention with crossing/duplicate validation.
- **Sanitized output**: `scripts/qualify_crypto_feeds.py` emits only aggregate status, counts, and diagnostic categories—never raw WebSocket frames, order-book prices/quantities, or credentials.

## PowerShell Local Qualification Procedure

Run from the repository root on your local Windows workstation (with the native C++ extension built under `build/release/python`):

```powershell
$env:PYTHONPATH = "$PWD\build\release\python"

# Kraken local-only read-only permissions (no cloud processing, no recording)
$env:GIG_LIVE_ENABLED = "1"
$env:GIG_LIVE_PROTOCOL_REVIEWED = "1"
$env:GIG_LIVE_PRIVATE_DISPLAY_APPROVED = "1"
$env:GIG_LIVE_DEPLOYMENT_SCOPE = "local"
$env:GIG_LIVE_LOCAL_PROCESSING_APPROVED = "1"
$env:GIG_LIVE_CLOUD_PROCESSING_APPROVED = "0"
$env:GIG_LIVE_RECORDING_RETENTION_APPROVED = "0"
$env:GIG_LIVE_PERMISSION_REFERENCE = "owner-local-terms-review-2026"

# Coinbase Exchange local-only read-only permissions (no cloud processing, no recording)
$env:GIG_COINBASE_ENABLED = "1"
$env:GIG_COINBASE_PROTOCOL_REVIEWED = "1"
$env:GIG_COINBASE_PRIVATE_DISPLAY_APPROVED = "1"
$env:GIG_COINBASE_DEPLOYMENT_SCOPE = "local"
$env:GIG_COINBASE_LOCAL_PROCESSING_APPROVED = "1"
$env:GIG_COINBASE_CLOUD_PROCESSING_APPROVED = "0"
$env:GIG_COINBASE_RECORDING_RETENTION_APPROVED = "0"
$env:GIG_COINBASE_PERMISSION_REFERENCE = "owner-local-terms-review-2026"

# Step 1 (Optional): Offline permission dry-run (opens zero sockets)
.\.venv\Scripts\python.exe scripts\qualify_crypto_feeds.py --provider both --symbol BTC/USD

# Step 2: Live local-only qualification (read-only, 10s bounded window per venue)
.\.venv\Scripts\python.exe scripts\qualify_crypto_feeds.py --provider both --symbol BTC/USD --seconds 10 --execute
```

Expected sanitized output confirms `all_qualified: true`, `deployment_scope: "local"`, `recording_enabled: false`, `raw_provider_data_emitted: false`, `credentials_emitted: false`, non-zero `snapshots`, `updates`, `native_depth_counts`, `has_spread: true`, and `has_midprice: true` for both `kraken` and `coinbase`.
