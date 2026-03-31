from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

import requests

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.db_models import LiveRelayRequestDB
from app.services.execution.broker_base import BrokerBase


class DydxLiveBroker(BrokerBase):
    """dYdX testnet broker with deterministic sizing and relay-friendly payloads.

    This repo does not yet include a signer service. The broker therefore focuses on:
    - correct notional -> size conversion using a reference price
    - carrying SL/TP/reduce-only metadata end-to-end
    - idempotent relay submission once a signer/relay is configured
    """

    name = "dydx"

    def _idem_key(self, payload: dict) -> str:
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode()).hexdigest()[:40]

    def _normalize_market(self, symbol: str) -> str:
        raw = str(symbol or "").upper()
        if raw.endswith("-PERP"):
            return raw.replace("-PERP", "-USD")
        return raw.replace("/USD", "-USD")

    def _opposite_side(self, side: str) -> str:
        return "sell" if str(side).lower() == "buy" else "buy"

    def _resolve_reference_price(self, symbol: str, reference_price: float | None) -> float:
        px = float(reference_price or 0.0)
        if px > 0:
            return px
        raise ValueError(f"reference_price_required_for_{self.name}")

    def _size_from_notional(self, notional_usd: float, reference_price: float) -> float:
        if reference_price <= 0:
            raise ValueError("invalid_reference_price")
        if notional_usd <= 0:
            raise ValueError("invalid_notional")
        return round(float(notional_usd) / float(reference_price), 8)

    def _relay(self, payload: dict) -> dict:
        idem = self._idem_key(payload)

        with SessionLocal() as db:
            existing = db.get(LiveRelayRequestDB, idem)
            if existing:
                return existing.response

        if not settings.dydx_order_relay_url:
            response = {"accepted": False, "reason": "relay_not_configured", "idempotency_key": idem, "venue": self.name}
        else:
            headers = {"X-Idempotency-Key": idem}
            if settings.dydx_order_relay_token:
                headers["Authorization"] = f"Bearer {settings.dydx_order_relay_token}"
            r = requests.post(settings.dydx_order_relay_url, json=payload, headers=headers, timeout=20)
            if r.status_code >= 400:
                response = {"accepted": False, "reason": f"relay_error_{r.status_code}", "body": r.text[:400], "idempotency_key": idem, "venue": self.name}
            else:
                body = r.json()
                if "accepted" not in body:
                    body["accepted"] = bool(body.get("status") in {"ok", "accepted"})
                body["idempotency_key"] = idem
                body["venue"] = self.name
                response = body

        with SessionLocal() as db:
            db.add(
                LiveRelayRequestDB(
                    idempotency_key=idem,
                    action=str(payload.get("action", "unknown")),
                    status="ok" if response.get("accepted") else "rejected",
                    payload=payload,
                    response=response,
                    created_at=datetime.now(timezone.utc),
                )
            )
            db.commit()

        return response

    def place_order(
        self,
        symbol: str,
        side: str,
        notional_usd: float,
        reduce_only: bool = False,
        reference_price: float | None = None,
        stop_loss: float | None = None,
        take_profit: float | None = None,
        client_order_id: str | None = None,
        idempotency_key: str | None = None,
        metadata: dict | None = None,
    ) -> dict:
        if not settings.dydx_enabled:
            return {"accepted": False, "reason": "venue_disabled", "venue": self.name}
        if settings.dydx_network != "testnet":
            return {"accepted": False, "reason": "unsafe_environment", "venue": self.name}

        try:
            ref_px = self._resolve_reference_price(symbol, reference_price)
            size = self._size_from_notional(notional_usd, ref_px)
        except ValueError as exc:
            return {"accepted": False, "reason": str(exc), "venue": self.name}

        payload = {
            "action": "place_order",
            "venue": self.name,
            "network": settings.dydx_network,
            "account": settings.dydx_account_address,
            "market": self._normalize_market(symbol),
            "symbol": symbol,
            "side": str(side).lower(),
            "size": size,
            "reference_price": ref_px,
            "notional_usd": float(notional_usd),
            "reduce_only": bool(reduce_only),
            "client_order_id": client_order_id,
            "idempotency_key": idempotency_key,
            "trigger_orders": [],
            "metadata": metadata or {},
        }

        if stop_loss is not None:
            payload["trigger_orders"].append(
                {
                    "type": "stop_loss",
                    "side": self._opposite_side(side),
                    "trigger_price": float(stop_loss),
                    "size": size,
                    "reduce_only": True,
                }
            )
        if take_profit is not None:
            payload["trigger_orders"].append(
                {
                    "type": "take_profit",
                    "side": self._opposite_side(side),
                    "trigger_price": float(take_profit),
                    "size": size,
                    "reduce_only": True,
                }
            )

        response = self._relay(payload)
        if response.get("accepted"):
            response.setdefault("order_id", client_order_id or idempotency_key or response.get("idempotency_key"))
            response.setdefault("size", size)
            response.setdefault("reference_price", ref_px)
            response.setdefault("notional_usd", float(notional_usd))
            response.setdefault("stop_loss", stop_loss)
            response.setdefault("take_profit", take_profit)
        return response

    def cancel_order(self, order_id: str) -> dict:
        if not settings.dydx_enabled:
            return {"accepted": False, "reason": "venue_disabled", "order_id": order_id, "venue": self.name}
        if settings.dydx_network != "testnet":
            return {"accepted": False, "reason": "unsafe_environment", "order_id": order_id, "venue": self.name}
        return self._relay({"action": "cancel_order", "venue": self.name, "order_id": order_id, "account": settings.dydx_account_address})

    def get_open_orders(self) -> list[dict]:
        return []

    def get_positions(self) -> list[dict]:
        return []

    def get_fills(self) -> list[dict]:
        return []

    def flatten_position(self, symbol: str) -> dict:
        return self._relay({"action": "flatten_position", "venue": self.name, "symbol": symbol, "account": settings.dydx_account_address})

    def flatten_all_positions(self) -> dict:
        return self._relay({"action": "flatten_all_positions", "venue": self.name, "account": settings.dydx_account_address})


dydx_live_broker = DydxLiveBroker()
