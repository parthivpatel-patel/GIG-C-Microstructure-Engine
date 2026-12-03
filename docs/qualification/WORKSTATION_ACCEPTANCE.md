# Institutional Workstation Local Acceptance Procedure

Use this consolidated procedure on your local Windows / WSL workstation to verify the redesigned GIG C++ Microstructure Workstation across equities, cryptocurrencies, and 3D quantitative visualizations.

## 1. Build Native Extension & Frontend

```powershell
git pull origin main
npm --prefix terminal/web run build
```

## 2. Verify Offline Automated Suites (Zero Network)

```powershell
$env:PYTHONPATH = "$PWD\build\release\python"
$env:GIG_TEST_PYTHON = "$PWD\.venv\Scripts\python.exe"
npm --prefix terminal/web test
.\.venv\Scripts\python.exe terminal\tests\run_no_launch_suite.py
```

Expected: `474/474` frontend tests pass and `1,559/1,559` Python no-launch tests pass.

## 3. Local-Only Live Crypto Qualification (Kraken + Coinbase)

```powershell
$env:GIG_LIVE_ENABLED = "1"
$env:GIG_LIVE_PROTOCOL_REVIEWED = "1"
$env:GIG_LIVE_PRIVATE_DISPLAY_APPROVED = "1"
$env:GIG_LIVE_DEPLOYMENT_SCOPE = "local"
$env:GIG_LIVE_LOCAL_PROCESSING_APPROVED = "1"
$env:GIG_LIVE_CLOUD_PROCESSING_APPROVED = "0"
$env:GIG_LIVE_RECORDING_RETENTION_APPROVED = "0"
$env:GIG_LIVE_PERMISSION_REFERENCE = "owner-local-terms-review-2026"

$env:GIG_COINBASE_ENABLED = "1"
$env:GIG_COINBASE_PROTOCOL_REVIEWED = "1"
$env:GIG_COINBASE_PRIVATE_DISPLAY_APPROVED = "1"
$env:GIG_COINBASE_DEPLOYMENT_SCOPE = "local"
$env:GIG_COINBASE_LOCAL_PROCESSING_APPROVED = "1"
$env:GIG_COINBASE_CLOUD_PROCESSING_APPROVED = "0"
$env:GIG_COINBASE_RECORDING_RETENTION_APPROVED = "0"
$env:GIG_COINBASE_PERMISSION_REFERENCE = "owner-local-terms-review-2026"

.\.venv\Scripts\python.exe scripts\qualify_crypto_feeds.py --provider both --symbol BTC/USD --seconds 10 --execute
```

## 4. Launch Local Workstation & Interactive Verification

1. Start the local backend bound to `127.0.0.1:8787` and open the workstation in your browser.
2. **Order Book**: Switch Operating Mode to `Live Market Data`, connect Kraken or Coinbase `BTC/USD`, and verify:
   - Compact institutional price ladder with proportional liquidity bars and subtle live delta highlights.
   - Live revision counter displays `Rev <N> · <M> frames` (never `0000 / 0000`).
   - Clicking any price level updates the bottom exact-values inspector bar (`Price ticks`, `Quantity integer`, `Displayed cumulative`) without per-row `<details>` clutter.
   - Displayed vs admitted depth counts (`10 / <admitted>`) are clearly shown.
3. **3D Depth Laboratory**: Open `3D Quantitative Laboratory` in `Market Depth`:
   - Verify capture ordinal advances strictly (`Capture 1, 2, 3...`, never stuck at `capture 0`).
   - Verify `Fit view`, `Top`, `Front`, `Pause orbit`, `Fullscreen`, `2D View`, and timeline slider work smoothly.
4. **Genuine 3D Equity Visualization**:
   - Search and open `AAPL` or `NVDA` in `Stock Intelligence` -> expand `3D Quantitative Laboratory` -> verify `Price & return evolution`, `Price & trade-volume landscape`, `Realized volatility horizons`, and `Volatility dome` render genuine equity data and switch cleanly between symbols with zero observation leakage.
   - In `Live Markets`, subscribe to authorized Alpaca IEX symbols -> open `3D Quantitative Laboratory` -> verify `Bid-ask spread ribbon`, `Quote-size & BBO liquidity`, `Price & trade-volume landscape`, `Price & return evolution`, and `Realized volatility horizons`, and confirm Level 2 depth models (`Order-book height-map surface`, `V-canyon liquidity`) remain unavailable with one-click compatible model switches.
