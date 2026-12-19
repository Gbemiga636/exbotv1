"""Create the exbot tables on DATABASE_URL. The password is never printed."""

from urllib.parse import urlparse

from sqlalchemy import text

from app.config import get_settings, reset_settings_cache
from app.database import SessionLocal, init_db, reset_engine


def main() -> None:
    reset_settings_cache()
    settings = get_settings()
    parsed = urlparse(settings.database_url.replace("postgresql+psycopg", "postgresql", 1))
    secret = parsed.password or ""
    reset_engine(settings.database_url)
    try:
        init_db()
        db = SessionLocal()
        try:
            schema = db.execute(text("SELECT current_schema()")).scalar()
            count = db.execute(
                text("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'exbot'")
            ).scalar()
            db.execute(
                text(
                    """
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
                    end $$
                    """
                )
            )
            db.execute(text("revoke all on schema exbot from anon, authenticated"))
            db.execute(text("grant usage on schema exbot to postgres"))
            db.commit()
            locked = db.execute(
                text(
                    "SELECT count(*) FROM pg_class c "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'exbot' AND c.relkind = 'r' AND c.relrowsecurity"
                )
            ).scalar()
        finally:
            db.close()
    except Exception as exc:
        print(type(exc).__name__)
        print(str(exc).replace(secret, "***")[:500])
        raise SystemExit(1) from exc
    print("host", parsed.hostname)
    print("schema", schema)
    print("tables", count)
    print("rls", locked)


if __name__ == "__main__":
    main()
