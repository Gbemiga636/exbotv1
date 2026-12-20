-- EXBOT tables live in the exbot schema.
-- The first script failed because public already has a table (often orders)
-- with no account_id column. CREATE TABLE IF NOT EXISTS skipped it, then the
-- index on account_id failed. This script does not touch public.
--
-- Run the whole file in the Supabase SQL editor.
-- Then set the app connection to the Database password string, with this
-- search path, replacing the password:
-- postgresql+psycopg://postgres.[PROJECT-REF]:[PASSWORD]@aws-0-[REGION].pooler.supabase.com:5432/postgres?options=-csearch_path%3Dexbot
-- Direct host also works:
-- postgresql+psycopg://postgres:[PASSWORD]@db.[PROJECT-REF].supabase.co:5432/postgres?options=-csearch_path%3Dexbot

create schema if not exists exbot;

create table if not exists exbot.users (
    id varchar(36) primary key,
    email varchar(255) not null unique,
    password_hash varchar(255) not null,
    role varchar(32) not null default 'owner',
    created_at timestamptz not null default now()
);
create index if not exists ix_users_email on exbot.users (email);

create table if not exists exbot.accounts (
    id varchar(36) primary key,
    user_id varchar(36) not null references exbot.users (id),
    name varchar(80) not null,
    environment varchar(16) not null default 'simulated',
    market varchar(16) not null default 'crypto',
    exchange varchar(32) not null default '',
    cash varchar(48) not null default '0',
    equity_peak varchar(48) not null default '0',
    day_start_equity varchar(48) not null default '0',
    day_key varchar(10) not null default '',
    fee_rate varchar(48) not null default '0.001',
    slippage_bps varchar(48) not null default '5',
    spread_bps varchar(48) not null default '2',
    risk_per_trade varchar(48) not null default '0.005',
    max_position_pct varchar(48) not null default '0.10',
    max_daily_loss_pct varchar(48) not null default '0.02',
    max_drawdown_pct varchar(48) not null default '0.10',
    max_open_positions integer not null default 3,
    max_leverage varchar(48) not null default '1',
    max_portfolio_exposure varchar(48) not null default '0.50',
    max_correlated_exposure varchar(48) not null default '0.35',
    min_reward_risk varchar(48) not null default '1.3',
    allow_short boolean not null default false,
    kill_switch boolean not null default false,
    trading_locked boolean not null default false,
    lock_reason varchar(255) not null default '',
    risk_configured boolean not null default false,
    live_authorized boolean not null default false,
    live_authorized_at timestamptz,
    created_at timestamptz not null default now()
);
create index if not exists ix_accounts_user_id on exbot.accounts (user_id);

create table if not exists exbot.ledger_entries (
    id varchar(36) primary key,
    account_id varchar(36) not null references exbot.accounts (id),
    entry_type varchar(32) not null,
    amount varchar(48) not null,
    balance_after varchar(48) not null,
    note varchar(400) not null default '',
    ref_id varchar(64) not null default '',
    created_at timestamptz not null default now()
);
create index if not exists ix_ledger_entries_account_id on exbot.ledger_entries (account_id);

create table if not exists exbot.orders (
    id varchar(36) primary key,
    account_id varchar(36) not null references exbot.accounts (id),
    client_order_id varchar(64) not null,
    exchange_order_id varchar(64) not null default '',
    symbol varchar(32) not null,
    side varchar(8) not null,
    order_type varchar(16) not null,
    quantity varchar(48) not null,
    price varchar(48) not null default '0',
    stop_price varchar(48) not null default '0',
    stop_loss varchar(48) not null default '0',
    take_profit varchar(48) not null default '0',
    filled_qty varchar(48) not null default '0',
    avg_fill_price varchar(48) not null default '0',
    fee varchar(48) not null default '0',
    status varchar(24) not null default 'pending',
    strategy varchar(64) not null default 'manual',
    reason text not null default '',
    reject_reason text not null default '',
    environment varchar(16) not null default 'simulated',
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint uq_client_order unique (account_id, client_order_id)
);
create index if not exists ix_orders_account_id on exbot.orders (account_id);
create index if not exists ix_orders_symbol on exbot.orders (symbol);

create table if not exists exbot.positions (
    id varchar(36) primary key,
    account_id varchar(36) not null references exbot.accounts (id),
    symbol varchar(32) not null,
    side varchar(8) not null,
    quantity varchar(48) not null,
    entry_price varchar(48) not null,
    stop_loss varchar(48) not null default '0',
    take_profit varchar(48) not null default '0',
    initial_risk varchar(48) not null default '0',
    fees varchar(48) not null default '0',
    strategy varchar(64) not null default 'manual',
    entry_reason text not null default '',
    exit_reason text not null default '',
    regime varchar(32) not null default '',
    mfe varchar(48) not null default '0',
    mae varchar(48) not null default '0',
    status varchar(16) not null default 'open',
    exit_price varchar(48) not null default '0',
    realized_pnl varchar(48) not null default '0',
    gross_pnl varchar(48) not null default '0',
    opened_at timestamptz not null default now(),
    closed_at timestamptz
);
alter table exbot.positions add column if not exists regime varchar(32) not null default '';
alter table exbot.positions add column if not exists mfe varchar(48) not null default '0';
alter table exbot.positions add column if not exists mae varchar(48) not null default '0';
create index if not exists ix_positions_account_id on exbot.positions (account_id);
create index if not exists ix_positions_symbol on exbot.positions (symbol);

create table if not exists exbot.strategy_settings (
    id varchar(36) primary key,
    user_id varchar(36) not null references exbot.users (id),
    strategy_key varchar(64) not null,
    enabled boolean not null default false,
    constraint uq_user_strategy unique (user_id, strategy_key)
);
create index if not exists ix_strategy_settings_user_id on exbot.strategy_settings (user_id);

create table if not exists exbot.exchange_credentials (
    id varchar(36) primary key,
    user_id varchar(36) not null references exbot.users (id),
    exchange varchar(32) not null,
    environment varchar(16) not null,
    api_key_encrypted text not null default '',
    api_secret_encrypted text not null default '',
    passphrase_encrypted text not null default '',
    api_key_masked varchar(32) not null default '',
    last_test_status varchar(32) not null default 'untested',
    last_test_message text not null default '',
    last_tested_at timestamptz,
    updated_at timestamptz not null default now(),
    constraint uq_credential unique (user_id, exchange, environment)
);
create index if not exists ix_exchange_credentials_user_id on exbot.exchange_credentials (user_id);

create table if not exists exbot.backtest_runs (
    id varchar(36) primary key,
    user_id varchar(36) not null references exbot.users (id),
    strategy_key varchar(64) not null,
    symbol varchar(32) not null,
    timeframe varchar(8) not null,
    exchange varchar(32) not null default 'binance',
    start_at timestamptz not null,
    end_at timestamptz not null,
    starting_balance varchar(48) not null,
    params_json text not null default '{}',
    metrics_json text not null default '{}',
    trades_json text not null default '[]',
    equity_json text not null default '[]',
    monthly_json text not null default '[]',
    extra_json text not null default '{}',
    created_at timestamptz not null default now()
);
create index if not exists ix_backtest_runs_user_id on exbot.backtest_runs (user_id);

create table if not exists exbot.news_articles (
    id varchar(36) primary key,
    source varchar(80) not null,
    title varchar(500) not null,
    url varchar(1000) not null,
    summary text not null default '',
    published_at timestamptz,
    fetched_at timestamptz not null default now(),
    sentiment varchar(48) not null default '0',
    sentiment_method varchar(32) not null default 'lexicon',
    assets varchar(200) not null default '',
    event_tags varchar(300) not null default '',
    credibility varchar(16) not null default 'unknown',
    constraint uq_news_url unique (url)
);

create table if not exists exbot.notifications (
    id varchar(36) primary key,
    user_id varchar(36) not null references exbot.users (id),
    level varchar(16) not null default 'info',
    title varchar(200) not null,
    body text not null default '',
    read boolean not null default false,
    created_at timestamptz not null default now()
);
create index if not exists ix_notifications_user_id on exbot.notifications (user_id);

create table if not exists exbot.audit_logs (
    id varchar(36) primary key,
    user_id varchar(36) not null default '',
    action varchar(80) not null,
    detail text not null default '',
    ip varchar(64) not null default '',
    created_at timestamptz not null default now()
);
create index if not exists ix_audit_logs_action on exbot.audit_logs (action);

create table if not exists exbot.bot_states (
    user_id varchar(36) primary key references exbot.users (id),
    running boolean not null default false,
    interval_seconds integer not null default 60,
    timeframe varchar(8) not null default '15m',
    watchlist text not null default 'BTC/USDT,ETH/USDT,SOL/USDT,BNB/USDT,XRP/USDT',
    account_id varchar(36) not null default '',
    last_run_at timestamptz,
    last_error text not null default '',
    last_summary text not null default ''
);

create table if not exists exbot.model_versions (
    id varchar(36) primary key,
    user_id varchar(36) not null references exbot.users (id),
    name varchar(80) not null,
    algorithm varchar(40) not null,
    symbol varchar(32) not null,
    timeframe varchar(8) not null,
    status varchar(24) not null default 'candidate',
    metrics_json text not null default '{}',
    feature_importance_json text not null default '{}',
    artifact_path varchar(400) not null default '',
    created_at timestamptz not null default now()
);
create index if not exists ix_model_versions_user_id on exbot.model_versions (user_id);

create table if not exists exbot.equity_points (
    id varchar(36) primary key,
    account_id varchar(36) not null references exbot.accounts (id),
    day varchar(10) not null,
    equity varchar(48) not null,
    created_at timestamptz not null default now(),
    constraint uq_equity_day unique (account_id, day)
);
create index if not exists ix_equity_points_account_id on exbot.equity_points (account_id);

create table if not exists exbot.user_settings (
    user_id varchar(36) primary key references exbot.users (id),
    watchlist text not null default 'BTC/USDT,ETH/USDT,SOL/USDT,BNB/USDT,XRP/USDT',
    default_timeframe varchar(8) not null default '1h',
    llm_base_url varchar(300) not null default '',
    llm_model varchar(80) not null default '',
    llm_api_key_encrypted text not null default ''
);

do $$
declare
    table_name text;
begin
    foreach table_name in array array[
        'users', 'accounts', 'ledger_entries', 'orders', 'positions',
        'strategy_settings', 'exchange_credentials', 'backtest_runs',
        'news_articles', 'notifications', 'audit_logs', 'bot_states',
        'model_versions', 'equity_points', 'user_settings'
    ]
    loop
        execute format('alter table exbot.%I enable row level security', table_name);
        execute format('revoke all on table exbot.%I from anon, authenticated', table_name);
    end loop;
end $$;

revoke all on schema exbot from anon, authenticated;
grant usage on schema exbot to postgres;

alter table exbot.accounts add column if not exists market varchar(16) not null default 'crypto';
alter table exbot.accounts add column if not exists display_currency varchar(8) not null default 'USD';
alter table exbot.accounts add column if not exists forex_lot_units varchar(48) not null default '1000';
