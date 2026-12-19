"""Bybit V5 clients. Demo traffic is pinned to api-demo.bybit.com."""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import httpx

from app.exchanges.base import DEMO_HOSTS, LIVE_HOSTS, SafetyError, assert_host


class _BybitClient:
    base_url = ""

    def __init__(self, api_key: str, api_secret: str, transport: httpx.BaseTransport | None = None):
        if not api_key or not api_secret:
            raise SafetyError("Bybit credentials are not configured")
        self.api_key = api_key
        self.api_secret = api_secret
        self._client = httpx.Client(base_url=self.base_url, timeout=15.0, transport=transport)

    def close(self) -> None:
        self._client.close()

    def _headers(self, payload: str) -> dict:
        timestamp = str(int(time.time() * 1000))
        recv = "5000"
        message = f"{timestamp}{self.api_key}{recv}{payload}"
        signature = hmac.new(self.api_secret.encode(), message.encode(), hashlib.sha256).hexdigest()
        return {
            "X-BAPI-API-KEY": self.api_key,
            "X-BAPI-SIGN": signature,
            "X-BAPI-TIMESTAMP": timestamp,
            "X-BAPI-RECV-WINDOW": recv,
            "Content-Type": "application/json",
        }

    def _request(self, method: str, path: str, params: dict | None = None, body: dict | None = None) -> dict:
        assert_host(f"{self.base_url}{path}", self._expected_host())
        if method == "GET":
            query = "&".join(f"{key}={params[key]}" for key in sorted(params or {}))
            response = self._client.get(path, params=params or {}, headers=self._headers(query))
        else:
            raw = json.dumps(body or {}, separators=(",", ":"))
            response = self._client.request(method, path, content=raw, headers=self._headers(raw))
        if response.status_code >= 400:
            raise SafetyError(f"Bybit HTTP {response.status_code}: {response.text[:300]}")
        payload = response.json()
        if str(payload.get("retCode")) not in {"0", "None"} and payload.get("retCode") not in (0, None):
            raise SafetyError(f"Bybit error {payload.get('retCode')}: {payload.get('retMsg')}")
        return payload

    def _expected_host(self) -> str:
        raise NotImplementedError

    def wallet(self) -> dict:
        return self._request("GET", "/v5/account/wallet-balance", {"accountType": "UNIFIED"})

    def api_key_info(self) -> dict:
        return self._request("GET", "/v5/user/query-api")

    def place_order(self, symbol: str, side: str, order_type: str, quantity: str, price: str | None, client_id: str) -> dict:
        body = {
            "category": "spot",
            "symbol": symbol.replace("/", ""),
            "side": "Buy" if side.lower() == "buy" else "Sell",
            "orderType": "Market" if order_type.lower() == "market" else "Limit",
            "qty": quantity,
            "orderLinkId": client_id[:36],
        }
        if order_type.lower() == "limit":
            if not price:
                raise SafetyError("Limit orders require a price")
            body["price"] = price
        return self._request("POST", "/v5/order/create", body=body)

    def cancel_order(self, symbol: str, client_id: str) -> dict:
        return self._request(
            "POST",
            "/v5/order/cancel",
            body={"category": "spot", "symbol": symbol.replace("/", ""), "orderLinkId": client_id[:36]},
        )

    def open_orders(self, symbol: str) -> dict:
        return self._request("GET", "/v5/order/realtime", {"category": "spot", "symbol": symbol.replace("/", "")})


class BybitDemoClient(_BybitClient):
    base_url = "https://api-demo.bybit.com"

    def _expected_host(self) -> str:
        return DEMO_HOSTS["bybit"]


class BybitLiveClient(_BybitClient):
    base_url = "https://api.bybit.com"

    def __init__(self, api_key: str, api_secret: str, allow_live: bool, transport: httpx.BaseTransport | None = None):
        self.orders_enabled = bool(allow_live)
        super().__init__(api_key, api_secret, transport=transport)

    def _expected_host(self) -> str:
        return LIVE_HOSTS["bybit"]

    def place_order(self, *args, **kwargs):
        if not self.orders_enabled:
            raise SafetyError("Live trading is disabled on this server")
        return super().place_order(*args, **kwargs)

    def cancel_order(self, *args, **kwargs):
        if not self.orders_enabled:
            raise SafetyError("Live trading is disabled on this server")
        return super().cancel_order(*args, **kwargs)
