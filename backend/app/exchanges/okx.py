"""OKX V5 clients.

Demo and live share a hostname. The demo client refuses to send a request
unless the simulated-trading header is present.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from datetime import datetime, timezone

import httpx

from app.exchanges.base import SafetyError, assert_host, assert_okx_demo_header


class _OkxClient:
    base_url = "https://www.okx.com"
    simulated = False

    def __init__(self, api_key: str, api_secret: str, passphrase: str, transport: httpx.BaseTransport | None = None):
        if not api_key or not api_secret or not passphrase:
            raise SafetyError("OKX credentials are incomplete")
        self.api_key = api_key
        self.api_secret = api_secret
        self.passphrase = passphrase
        self._client = httpx.Client(base_url=self.base_url, timeout=15.0, transport=transport)

    def close(self) -> None:
        self._client.close()

    def _headers(self, method: str, path: str, body: str) -> dict:
        timestamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        message = f"{timestamp}{method.upper()}{path}{body}"
        signature = base64.b64encode(
            hmac.new(self.api_secret.encode(), message.encode(), hashlib.sha256).digest()
        ).decode()
        headers = {
            "OK-ACCESS-KEY": self.api_key,
            "OK-ACCESS-SIGN": signature,
            "OK-ACCESS-TIMESTAMP": timestamp,
            "OK-ACCESS-PASSPHRASE": self.passphrase,
            "Content-Type": "application/json",
        }
        if self.simulated:
            headers["x-simulated-trading"] = "1"
            assert_okx_demo_header(headers)
        return headers

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        assert_host(f"{self.base_url}{path}", "www.okx.com")
        raw = json.dumps(body) if body else ""
        headers = self._headers(method, path, raw)
        response = self._client.request(method, path, content=raw or None, headers=headers)
        if response.status_code >= 400:
            raise SafetyError(f"OKX HTTP {response.status_code}: {response.text[:300]}")
        payload = response.json()
        if str(payload.get("code")) not in {"0", "None"} and payload.get("code") not in (0, "0", None):
            raise SafetyError(f"OKX error {payload.get('code')}: {payload.get('msg')}")
        return payload

    def balance(self) -> dict:
        return self._request("GET", "/api/v5/account/balance")

    def account_config(self) -> dict:
        return self._request("GET", "/api/v5/account/config")

    def place_order(self, symbol: str, side: str, order_type: str, quantity: str, price: str | None, client_id: str) -> dict:
        inst = symbol.replace("/", "-")
        body = {
            "instId": inst,
            "tdMode": "cash",
            "side": side.lower(),
            "ordType": "market" if order_type.lower() == "market" else "limit",
            "sz": quantity,
            "clOrdId": client_id.replace("-", "")[:32],
        }
        if order_type.lower() == "limit":
            if not price:
                raise SafetyError("Limit orders require a price")
            body["px"] = price
        return self._request("POST", "/api/v5/trade/order", body)

    def cancel_order(self, symbol: str, client_id: str) -> dict:
        return self._request(
            "POST",
            "/api/v5/trade/cancel-order",
            {"instId": symbol.replace("/", "-"), "clOrdId": client_id.replace("-", "")[:32]},
        )


class OkxDemoClient(_OkxClient):
    simulated = True


class OkxLiveClient(_OkxClient):
    simulated = False

    def __init__(self, api_key: str, api_secret: str, passphrase: str, allow_live: bool, transport: httpx.BaseTransport | None = None):
        self.orders_enabled = bool(allow_live)
        super().__init__(api_key, api_secret, passphrase, transport=transport)

    def place_order(self, *args, **kwargs):
        if not self.orders_enabled:
            raise SafetyError("Live trading is disabled on this server")
        return super().place_order(*args, **kwargs)

    def cancel_order(self, *args, **kwargs):
        if not self.orders_enabled:
            raise SafetyError("Live trading is disabled on this server")
        return super().cancel_order(*args, **kwargs)
