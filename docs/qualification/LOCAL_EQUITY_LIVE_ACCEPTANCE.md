# Local Live Equity 3D Acceptance Procedure (Alpaca IEX)

This procedure validates genuine live equity market-data ingestion, shared-socket subscription handover, and live 3D quantitative visualization on a private local workstation during active US regular trading hours (`09:30–16:00 ET`).

> **Governance & Cost Boundaries**: Zero additional spending (existing Alpaca Basic IEX plan only), read-only market-data display, no order submission, no recording or redistribution, and no cloud processing. Synthetic fixtures and subscription acknowledgments alone do not constitute live observed-market qualification.

## 1. Local Environment Configuration (Ubuntu WSL / Bash)

```bash
export ALPACA_API_KEY_ID="<your-alpaca-key>"
export ALPACA_API_SECRET_KEY="<your-alpaca-secret>"
export GIG_ALPACA_ENABLED=1
export GIG_ALPACA_PROTOCOL_REVIEWED=1
export GIG_ALPACA_PRIVATE_DISPLAY_APPROVED=1
export GIG_ALPACA_LOCAL_PROCESSING_APPROVED=1
export GIG_ALPACA_NO_COST_CONFIRMED=1
export GIG_ALPACA_PERMISSION_REFERENCE="local-private-research"
export GIG_ALPACA_IEX_STREAM_ENABLED=1
# Optional: configure up to 30 concurrent symbols on the single shared IEX WebSocket
export GIG_ALPACA_LIVE_MAX_SYMBOLS=8
```

## 2. Build & Start Local Workstation

```bash
git pull origin main
npm --prefix terminal/web run build
bash scripts/start_terminal.sh
```

Open `http://127.0.0.1:8787` in your local browser.

## 3. Live Acceptance Checklist (Active US Market Hours)

1. **Universal Symbol Selection & Automatic Shared Subscription**
   - Open **Live Markets** and confirm the status pill reads **Unavailable** (ready on demand) or **Waiting** — never an unexplained error.
   - Click **Start Live Feed**. Status transitions `Connecting → Waiting → Live` as genuine IEX observations arrive.
   - Search and pin any eligible security (e.g., `NVDA`, `AAPL`, `MSFT`, `PLTR`, `JPM`). Confirm automatic in-place shared-socket handover without duplicate upstream connections.
2. **Genuine Live 3D Geometry Updates (Stationary Camera)**
   - Keep `Auto-orbit` off (`Camera paused · drag to inspect`).
   - Switch between compatible live 3D models in the **Quantitative 3D Studio**:
     - `Bid-Ask Spread Ribbon`
     - `BBO Quote Size`
     - `Quote-Size Imbalance`
     - `Price & Return`
     - `Price & Volume Bars` (trades / 1m bars)
     - `Realized Volatility Surface`
     - `Multi-Security Comparison` (when ≥ 2 pinned stocks have observations)
   - Confirm geometry updates automatically as new IEX quotes and prints arrive while the camera remains stationary.
3. **Strict Level 1 Separation**
   - Confirm Level 2/3 order-book models (`Liquidity Terrain`, `Cumulative Depth Canyon`, `Depth Rank Wheel`, `Order Event Cloud`) remain disabled with explicit requirement labels (`requires L2/L3 depth` / `requires L3 events`).
4. **Independent Historical Playback (Works When Market Is Closed)**
   - Click **Load Historical** (`1D` / `1H` / `1M`) for any security and verify chronological playback (`⏮`, `▶/⏸`, `0.5×–10×`, `↻ Loop`) operates independently of live ingestion and camera controls.
5. **Clean Shutdown**
   - Click **Stop** in Live Markets, then stop the server with `Ctrl+C`. Confirm zero orphan processes remain.
