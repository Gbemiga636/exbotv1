# Operations

## Install

```powershell
cd backend
python -m pip install -r requirements.txt
python -m pytest
python -m uvicorn app.main:app --port 8000
```

```powershell
cd frontend
npm install
npm run dev
```

Optional research packages:

```powershell
python -m pip install -r requirements-ml.txt
```

## Environment

Copy `.env.example` to `.env`. Change `EXBOT_SECRET_KEY` before any real credential is saved. Leave `EXBOT_ALLOW_LIVE` false unless this host is meant to send live orders.

`DATABASE_URL` defaults to SQLite. For Docker:

`postgresql+psycopg://exbot:exbot@postgres:5432/exbot`

## Demo keys

1. Create a trade-only key on the venue's demo environment.
2. Open Exchanges, choose the venue and Demo, and save the key.
3. Run Test connection. A failure is shown as returned by the venue. The app does not invent a balance.
4. Create a demo account on the Paper screen's account flow (or `POST /api/accounts`) and select it before any demo order.

Binance Spot testnet: https://testnet.binance.vision/

Bybit demo: https://bybit-exchange.github.io/docs/v5/demo

OKX simulated trading uses the production host with `x-simulated-trading: 1`. The demo client sets that header in one place and refuses to continue if it is absent.

## Live checklist

Do this only on a host you intend to trade from.

1. Set `EXBOT_ALLOW_LIVE=true` and restart the API.
2. Create a live account.
3. Save a trade-only live key and pass the connection test.
4. Save risk settings in the Risk centre.
5. Type `ENABLE LIVE TRADING` and acknowledge the warning.

The kill switch cancels resting simulated orders and blocks new risk. Flatten sends reduce-only closes. Unlock is a manual acknowledgement and is written to the audit log.

## Backups and shutdown

SQLite lives in `backend/data/exbot.db`. Copy that file while the API is stopped, or use `VACUUM INTO`. PostgreSQL should be dumped with `pg_dump`. Model artifacts live in `backend/data/models`.

The API handles shutdown by cancelling the bot and stream tasks. Restarting reloads accounts, open positions, and the bot flag from the database.

## Health

`GET /api/health` reports database, Redis, the market stream, and whether live trading is enabled. Treat a value other than `ok` as degraded. Do not assume a disconnected stream still has a fresh price: new market orders are rejected after 20 seconds.

## Tests

`python -m pytest` from `backend` covers indicator bounds, performance math, next-bar fills, risk rejections, round-trip cash, demo host locks, the absence of withdrawal methods, and the simulated API flow including the live-account refusal.
