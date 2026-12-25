# VM VIRA ALGO — Yahoo Finance scanner

Research-only FastAPI service. It does not connect to a broker or place orders.

## Setup

```bash
cd backend
python -m venv .venv
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and set `VIRA_SYMBOLS` to a comma-separated list of Yahoo Finance tickers. The list must be maintained from a current, verified NSE F&O universe; this service deliberately does not pretend a hard-coded sample is the full universe.

## Run

```bash
uvicorn app:app --reload --host 127.0.0.1 --port 8010
```

- Health: `http://127.0.0.1:8010/health`
- Scan: `http://127.0.0.1:8010/scan?symbols=RELIANCE.NS&symbols=HDFCBANK.NS`

The scanner requests Yahoo Finance 5-minute candles, excludes bars that have not completed, and calculates EMA20, EMA200, ADX14, +DI, -DI and ATR14. It only flags a fresh EMA crossover confirmed by ADX > 25 and DI direction. Entry/stop/target fields are rule-derived reference levels from the last completed candle and ATR, not executable quotes or promises.

## Data limitations

Yahoo Finance intraday history and symbol coverage are subject to provider limits, delays, missing bars and throttling. A successful API response is not proof of exchange verification. An all-NSE-F&O scan requires a current exchange-derived symbol master and per-symbol Yahoo mapping. Do not use this research endpoint for live order execution.
