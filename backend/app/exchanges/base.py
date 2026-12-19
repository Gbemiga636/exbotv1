"""Safety boundaries shared by every venue adapter."""

from urllib.parse import urlparse


class SafetyError(RuntimeError):
    """Raised when an order would leave the environment it belongs to."""


DEMO_HOSTS = {
    "binance": "testnet.binance.vision",
    "bybit": "api-demo.bybit.com",
    "okx": "www.okx.com",
}

LIVE_HOSTS = {
    "binance": "api.binance.com",
    "bybit": "api.bybit.com",
    "okx": "www.okx.com",
}


def assert_host(url: str, expected_host: str) -> None:
    host = urlparse(url).hostname
    if host != expected_host:
        raise SafetyError(f"Refusing request to {host}. This client may only call {expected_host}.")


def assert_okx_demo_header(headers: dict) -> None:
    if headers.get("x-simulated-trading") != "1":
        raise SafetyError("OKX demo requests must send x-simulated-trading: 1. Refusing to continue.")
