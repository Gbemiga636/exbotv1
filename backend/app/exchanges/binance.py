"""Binance Spot clients.

Demo orders can only be addressed to testnet.binance.vision.
Live orders can only be addressed to api.binance.com, and only after the
server flag and the account arming checks have both passed.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from urllib.parse import urlencode

import httpx

from app.exchanges.base import DEMO_HOSTS, LIVE_HOSTS, SafetyError, assert_host


class _BinanceClient:
    base_url = ""

    def __init__(self, api_key: str, api_secret: str, transport: httpx.BaseTransport | None = None):
        if not api_key or not api_secret:
            raise SafetyError("Binance credentials are not configured")
        self.api_key = api_key
        self.api_secret = api_secret
        self._client = httpx.Client(base_url=self.base_url, timeout=15.0, transport=transport)

    def close(self) -> None:
        self._client.close()

    def _sign(self, params: dict) -> dict:
        params = {**params, "timestamp": int(time.time() * 1000), "recvWindow": 5000}
        query = urlencode(params)
        signature = hmac.new(self.api_secret.encode(), query.encode(), hashlib.sha256).hexdigest()
        params["signature"] = signature
        return params

    def _request(self, method: str, path: str, params: dict | None = None, signed: bool = False) -> dict:
        url = f"{self.base_url}{path}"
        assert_host(url, urlparse_host := self._expected_host())
        del urlparse_host
        payload = self._sign(params or {}) if signed else (params or {})
        response = self._client.request(method, path, params=payload, headers={"X-MBX-APIKEY": self.api_key})
        if response.status_code >= 400:
            raise SafetyError(f"Binance rejected the request ({response.status_code}): {response.text[:300]}")
        return response.json()

    def _expected_host(self) -> str:
        raise NotImplementedError

    def account(self) -> dict:
        return self._request("GET", "/api/v3/account", signed=True)

    def api_restrictions(self) -> dict:
        return self._request("GET", "/sapi/v1/account/apiRestrictions", signed=True)

    def open_orders(self, symbol: str | None = None) -> list:
        params = {"symbol": symbol.replace("/", "")} if symbol else {}
        return self._request("GET", "/api/v3/openOrders", params, signed=True)

    def place_order(self, symbol: str, side: str, order_type: str, quantity: str, price: str | None, client_id: str, stop_price: str | None = None) -> dict:
        params = {
            "symbol": symbol.replace("/", ""),
            "side": side.upper(),
            "type": order_type.upper(),
            "quantity": quantity,
            "newClientOrderId": client_id[:36],
        }
        if order_type.upper() == "LIMIT":
            if not price:
                raise SafetyError("Limit orders require a price")
            params["price"] = price
            params["timeInForce"] = "GTC"
        elif order_type.upper() in {"STOP_LOSS_LIMIT", "TAKE_PROFIT_LIMIT"}:
            if not price or not stop_price:
                raise SafetyError("Stop-limit orders require price and stopPrice")
            params["price"] = price
            params["stopPrice"] = stop_price
            params["timeInForce"] = "GTC"
        elif order_type.upper() != "MARKET":
            raise SafetyError(f"Unsupported Binance order type {order_type}")
        return self._request("POST", "/api/v3/order", params, signed=True)

    def cancel_order(self, symbol: str, client_id: str) -> dict:
        return self._request(
            "DELETE",
            "/api/v3/order",
            {"symbol": symbol.replace("/", ""), "origClientOrderId": client_id[:36]},
            signed=True,
        )

    def query_order(self, symbol: str, client_id: str) -> dict:
        return self._request(
            "GET",
            "/api/v3/order",
            {"symbol": symbol.replace("/", ""), "origClientOrderId": client_id[:36]},
            signed=True,
        )


class BinanceDemoClient(_BinanceClient):
    base_url = "https://testnet.binance.vision"

    def _expected_host(self) -> str:
        return DEMO_HOSTS["binance"]


class BinanceLiveClient(_BinanceClient):
    base_url = "https://api.binance.com"

    def __init__(self, api_key: str, api_secret: str, allow_live: bool, transport: httpx.BaseTransport | None = None):
        self.orders_enabled = bool(allow_live)
        super().__init__(api_key, api_secret, transport=transport)

    def _expected_host(self) -> str:
        return LIVE_HOSTS["binance"]

    def place_order(self, *args, **kwargs):
        if not self.orders_enabled:
            raise SafetyError("Live trading is disabled on this server")
        return super().place_order(*args, **kwargs)

    def cancel_order(self, *args, **kwargs):
        if not self.orders_enabled:
            raise SafetyError("Live trading is disabled on this server")
        return super().cancel_order(*args, **kwargs)
