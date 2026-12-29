# AYUSH AI BOT — Live + OTC dual-feed backend

This package serves the dashboard and a Flask API from one Render web service.

## Feeds

- **Live market:** Twelve Data `/time_series`; supported candle intervals in this build are 1m, 5m and 15m.
- **OTC market:** OTCharts read-only candle API. `QUOTEX` maps to venue `quotex`; `POCKET OPTION` maps to venue `otc`. The API key must have access to the selected book(s).
- OTC feeds are third-party and are not official broker APIs. Quotex and Pocket Option do not publish supported public developer APIs. This integration only reads market data; it does not log in to broker accounts or place trades.

## Deploy to Render

1. Extract this ZIP and push the contents of `ayush_ai_bot_backend/` to a GitHub repository root.
2. In Render, choose **New → Blueprint**, connect that repository, and apply `render.yaml`.
3. In the Render service Environment page, add:
   - `TWELVE_DATA_API_KEY` = your rotated Twelve Data key
   - `OTCHARTS_API_KEY` = your OTCharts API key
4. Redeploy. Open `/api/health`, then `/api/config` to verify the service and configured flags.

## Provider key setup

Create an OTCharts account at https://otcharts.com/api-key and create a read-only API key. Choose the required books in the account before creating the key. A free trial key is limited (the provider currently advertises 200 requests in its first month, five instruments, one selected book and no live stream); both broker OTC books may require a paid plan/add-on. Check current pricing and plan access before paying. This is an independent provider, not affiliated with either broker.

The Twelve Data key previously pasted into chat should be revoked/rotated before deployment. Never put either API key into `index.html` or a public GitHub repository.

## API endpoints

- `GET /api/health` — health check
- `GET /api/config` — feed configuration flags
- `GET /api/symbols?broker=QUOTEX` or `broker=POCKET%20OPTION` — provider symbol catalogue
- `GET /api/market-data?market=LIVE&symbol=EUR/USD&timeframe=1m&outputsize=150`
- `GET /api/market-data?market=OTC&broker=QUOTEX&symbol=EURUSD_otc&timeframe=10s&outputsize=150`
- `GET /api/market-data?market=OTC&broker=POCKET%20OPTION&symbol=EURUSD_otc&timeframe=1m&outputsize=150`

The dashboard converts its displayed `EUR/USD OTC` symbol to provider-style `EURUSD_otc` and sends the selected broker. Provider symbol names vary; use `/api/symbols` to verify that the chosen instrument exists and is open in that venue.

## Signal safeguards

- At least 60 valid OHLC candles are required.
- Stale or invalid timestamps cause a no-signal response.
- The strategy output is an analytical score, not a proven win probability. Backtest and paper-trade before risking money.
- No automated order execution is included.
