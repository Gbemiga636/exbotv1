# Architecture

EXBOT is a single FastAPI process plus a Next.js terminal. The process owns the bot loop, so closing the browser does not stop a running backend.

## Order path

1. The terminal, the bot, or a manual close creates an order request.
2. Simulated, demo, and live accounts are different rows. The environment is never rewritten by a fill.
3. New risk goes through `risk.engine.evaluate_order`. A rejection is stored and no cash moves.
4. Simulated orders match inside `execution.simulator`. A market order walks the public book when one is available and otherwise fills at the bid or ask plus slippage. The offline test flag skips the book and uses the cached quote.
5. Demo and live orders are built by separate client classes. Binance demo refuses any host other than `testnet.binance.vision`. Bybit demo refuses any host other than `api-demo.bybit.com`. OKX demo refuses to send a request without `x-simulated-trading: 1`. Live clients can read a balance while orders are locked. They refuse `place_order` unless `EXBOT_ALLOW_LIVE` is true and that user's book has been armed. Keys come from that user's encrypted row, never from a shared server default.
6. A venue acknowledgement updates the local order. Executed quantity is applied as a fill delta. A successful HTTP response with zero executed quantity stays open. It is not marked filled.
7. Cash changes only inside `portfolio.ledger.post`. Closing a position stores gross and net P&L on the position and does not book that P&L into cash a second time.

## Research path

Indicators are causal. The scanner drops the candle that has not closed. The backtester decides on the close of bar `t` and fills at the open of bar `t+1`. Stops and targets are resting orders and may fill inside a bar. When both are touched, the stop fills.

Strategy selection can abstain. A strategy with 30 or more closed trades and a profit factor below 1 is skipped. That record comes from this user's closed positions, not from a seeded return.

The scanner then runs `intelligence.orchestrator.rank_book`. It rejects a missing signal, a NO TRADE decision, a stop that cannot cover estimated fees, spread, and slippage, a reward/risk below the account minimum, an unknown regime, a change-of-character conflict, an abnormal return, and a second correlated major long. The score ranks accepted rows. It is not a probability of profit. The risk engine still has the last word.

Closed positions store the regime at entry, maximum favorable excursion, and maximum adverse excursion. Three consecutive losing closes pause new entries. The AI and the orchestrator cannot lift that pause.

Models train on the first 70% of a time-ordered sample and score the last 30%. The label is the sign of the return six bars ahead, and those future rows are removed from the training frame. Promotion requires a better Brier score than predicting the base rate. The artifact is stored on disk and the status is stored in `model_versions`. No order reads the model as permission to trade.

## Data

SQLite is the default, via an exact decimal string column. PostgreSQL is the Docker target. Redis is a health dependency only in this version; rate limits and the bot clock are in-process so a missing Redis does not stop the desk.

Secrets are Fernet-encrypted with `EXBOT_ENCRYPTION_KEY` or a key derived from `EXBOT_SECRET_KEY`. Responses show a masked key. Logs pass through a redaction filter. The browser keeps only the session token.

## Processes

- `bot_loop` checks enabled users every five seconds and runs a cycle at the configured interval, at least 30 seconds apart.
- `stream_loop` subscribes to Binance public mini-tickers and reconnects with backoff. The health payload shows `disabled`, `connected`, or `reconnecting`.
