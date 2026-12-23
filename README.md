# EXBOT

EXBOT is a quantitative research and execution terminal for liquid cryptocurrency pairs. Simulated trading is the default. Demo orders can only be addressed to official demo hosts. Live trading stays off unless the server is explicitly unlocked and a user completes the in-app arming checklist.

EXBOT does not promise profits, and it will abstain when no enabled strategy clears its own rules and the risk engine.

## What it does

- Simulated books with presets of $100, $500, $1,000, $10,000, and $100,000, plus custom deposits, withdrawals, and resets.
- Exact cash journal. Equity is cash plus marked open positions. If a mark is missing, equity is reported as unknown.
- Seventeen rule-based strategies. They start disabled. Short signals are research-only unless paper shorts are turned on, and they are never sent to a live spot venue.
- A scanner over the watchlist that ranks a signal or explains why it abstained.
- A risk engine on every new order: per-trade risk, position cap, daily loss, drawdown, exposure, correlation, stale prices, kill switch. No martingale and no averaging down.
- An event-driven backtest. Signals at the close fill on the next open. If stop and target print in the same bar, the stop is assumed first. Fees, slippage, and half-spread are applied. Walk-forward, in-sample versus out-of-sample, and trade resampling are reported from that run, not from a hardcoded result.
- Walk-forward classification models (logistic regression, random forest, and XGBoost or LightGBM when installed). A model that does not beat the base-rate Brier score cannot be promoted. Promoted models still cannot place orders.
- News from CoinDesk, Cointelegraph, the Federal Reserve, and GDELT, with source, time, and a disclosed lexicon sentiment. CryptoPanic is used only when `CRYPTOPANIC_TOKEN` is set.
- Optional OpenAI-compatible commentary. The model receives the structured report and is not on the order path.
- Binance, Bybit, and OKX adapters. Demo and live clients are separate classes. There is no withdrawal method.

## Run it locally

Python 3.12+ and Node 22+ are expected. This workspace was developed on Python 3.13.

```powershell
cd backend
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000
```

In another terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:3000 and create a desk. The first simulated book starts at $1,000. Change it on the Paper page.

## Host it

The database is already Supabase, through the Session pooler `aws-1-eu-north-1.pooler.supabase.com` on port 5432. The direct `db.` host is IPv6-only, so this PC and most hosts should keep using the pooler. The user is `postgres.ptpfmjskashbbluhryps`. The app creates schema `exbot` itself. Do not put the database password, the service-role key, or the OpenAI key in the frontend or in git.

The easiest place to deploy the app itself is [Render](https://render.com). You connect GitHub and Render builds the Dockerfiles. There is no virtual machine and no SSH.

If you create a Docker web service by hand, Render looks for `Dockerfile` at the repo root. That root file builds the API. The site is a second service with Root Directory `frontend`. A Blueprint from `render.yaml` creates both services.

1. Create a GitHub repository and push this project. Do not commit `.env`.
2. In Render, choose New, then Blueprint, and point it at the repo. `render.yaml` describes the API and the site.
3. When Render asks, paste `DATABASE_URL` from `.env` (the pooler string, driver `postgresql+psycopg`, `sslmode=require`). Also paste `EXBOT_SECRET_KEY`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, and `SUPABASE_SERVICE_ROLE_KEY`. Leave `EXBOT_ALLOW_LIVE=false`.
4. After the first deploy, set `NEXT_PUBLIC_API_URL` to the API’s public `https://` address and set `CORS_ORIGINS` to the site’s public `https://` address. Render will rebuild the site so the browser calls that API.
5. Open the site, create a desk, and confirm `https://your-api.onrender.com/api/health` says the database is ok and `database_engine` is postgres.

Render Free sleeps a web service after 15 minutes without inbound traffic, and that stops the bot loop. Free also has no persistent disk, so the ledger must stay on Supabase. One always-awake free service uses about 720 to 744 of the 750 monthly free hours, so keep only `exbot-api` awake. Let `exbot-web` sleep; the bot runs in the API process.

To keep the API awake on Free, the GitHub Action `Keep API awake` pings `GET https://exbot-api.onrender.com/api/keepalive` every 4 minutes for 48 minutes, then queues the next window. The reply is the plain text `ok`. HEAD also returns 200. A sleeping Render Free service can take about 50 seconds to wake, so each ping waits up to 90 seconds and retries. GitHub can delay a plain `*/10` schedule by hours, which is why this job stays alive and re-queues itself. A second workflow lands an empty commit only if the repo has been quiet for 45 days, so GitHub does not disable the schedule after 60 quiet days. You can also keep a free cron at [cron-job.org](https://cron-job.org) that sends the same GET every 10 minutes. cron-job.org waits only 30 seconds and disables a job after more than 25 failed runs. If that job was disabled, open it, confirm the method is GET, and enable it again. This is a best-effort workaround, not a guarantee. Render can still restart, rebuild, or suspend a free service, and a month of keeping both free web services awake would exceed the 750 free hours. Keep only `exbot-api` awake. A paid instance is the reliable 24/7 option. The bot loop runs only while `exbot-api` is awake. Open books stay marked running in the database while the API sleeps, and cycles resume after the next inbound ping.

Redis can stay off. Health will report it unavailable, and the app continues.

Crypto, Forex, options, and gold stay separate books. Forex paper uses ECB reference rates. Options numbers are Black-Scholes estimates. Gold paper uses a public XAUUSD spot. None of those three is a live broker.

If port 3000 is already taken, start the terminal with `npx next dev --port 3010` and open http://localhost:3010. The API allows both origins.

SQLite is the zero-dependency database (`backend/data/exbot.db`). Redis is optional. The health endpoint says `unavailable` when Redis is down, and the app keeps running.

PostgreSQL and Redis are in `docker-compose.yml`. Copy `.env.example` to `.env` before `docker compose up --build`.

```powershell
python -m pytest
```

Run that from `backend`.

## Live and demo trading

Public market data uses Binance's public REST and websocket. No key is required for charts, the scanner, or backtests.

Each user adds Binance, Bybit, or OKX keys on Settings. The key is encrypted for that user. Choosing demo or live loads that venue's free USDT, USDC, or USD balance into a book that belongs to the same user. Another login cannot see or use those keys. Live orders still require `EXBOT_ALLOW_LIVE=true` and the arming phrase on the Risk page.

The Postgres schema for Supabase is in `docs/supabase.sql`. The running app creates that `exbot` schema on the Session pooler and does not alter tables already in `public`. It does not log in with the anon or service-role JWT.

| Venue | Demo host | Live host |
| --- | --- | --- |
| Binance Spot | `testnet.binance.vision` | `api.binance.com` |
| Bybit V5 | `api-demo.bybit.com` | `api.bybit.com` |
| OKX V5 | `www.okx.com` with header `x-simulated-trading: 1` | `www.okx.com` without that header |

Create trade-only keys. EXBOT never calls a withdrawal endpoint, and the connection test warns if a Binance key still has withdraw permission.

Live orders require all of the following:

1. `EXBOT_ALLOW_LIVE=true` in the server environment.
2. A live account, which cannot even be created while the flag is false.
3. Saved risk settings.
4. A successful live connection test.
5. The confirmation phrase `ENABLE LIVE TRADING`.

The bot will not start on an unarmed live account. Nothing automatically moves a simulated or demo book into live.

## Risk defaults

- Spot, leverage cap 1.
- 0.5% equity risk per trade.
- 10% maximum position, 50% gross exposure, 35% correlated major-asset exposure.
- 2% daily loss lock and 10% drawdown lock.
- Three open positions.
- Minimum reward/risk 1.3.
- 10 bps fee, 5 bps slippage, 2 bps spread unless you change them.
- A missing or 20-second-stale price blocks a new market order.
- Protective closes (stop, target, manual close, flatten) remain available when new risk is blocked.

## Layout

```
backend/app
  api/                HTTP routes
  exchanges/          Binance, Bybit, OKX demo and live clients
  market_data/        public prices and candles
  intelligence/       indicators, structure, regimes
  strategies/         strategy laboratory
  risk/               the only gate for new risk
  execution/          internal matching
  backtesting/        next-bar backtests
  machine_learning/   time-ordered models
  news/               public feeds
  portfolio/          journal and statistics
  services/           orders, scanner, analyst, bot loop
frontend/             Next.js terminal
```

More detail is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/OPERATIONS.md](docs/OPERATIONS.md).

## Honest limits

- The bar-based strategies are research rules. A passing backtest is a description of that sample.
- Order-book and funding strategies abstain in historical tests unless that data was supplied. Candles are not turned into a fake book.
- Statistical arbitrage needs a BTC benchmark series.
- Funding is read from Binance USD-M public data for research. Spot execution does not trade perps.
- The spread-capture strategy is a bar approximation, not a colocated market maker.
- VectorBT, PyTorch, Optuna, and MLflow are not required to run. Gradient boosting is used when its package imports.
- Backtests are capped at 2,500 bars so a request stays bounded.
