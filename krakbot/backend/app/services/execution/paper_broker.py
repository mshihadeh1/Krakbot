from datetime import datetime, timezone
import uuid

from app.services.execution.broker_base import BrokerBase
from app.services.ingest.hyperliquid_market import fetch_market_snapshot


class PaperBroker(BrokerBase):
    def __init__(self):
        self.positions: dict[str, float] = {}
        self.fills: list[dict] = []

    def _paper_mark(self, symbol: str) -> float:
        coin = symbol.replace('-PERP', '')
        try:
            m = fetch_market_snapshot(coin)
            px = float(m.get('mark_price') or m.get('last_price') or 0.0)
            if px > 0:
                return px
        except Exception:
            pass
        return 100.0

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
        px = float(reference_price or 0.0) or self._paper_mark(symbol)
        qty = notional_usd / px if px > 0 else 0.0
        requested_sign = -1.0 if side == "sell" else 1.0
        qty = requested_sign * qty

        current_qty = float(self.positions.get(symbol, 0.0))
        if reduce_only:
            if abs(current_qty) <= 1e-9:
                return {"accepted": False, "reason": "no_position_to_reduce", "symbol": symbol}
            if current_qty * qty >= 0:
                return {"accepted": False, "reason": "reduce_only_would_increase_exposure", "symbol": symbol}
            qty = requested_sign * min(abs(qty), abs(current_qty))
            notional_usd = abs(qty) * px

        self.positions[symbol] = self.positions.get(symbol, 0.0) + qty
        fill = {
            "order_id": client_order_id or f"paper_{uuid.uuid4().hex[:10]}",
            "symbol": symbol,
            "side": side,
            "notional_usd": notional_usd,
            "fill_price": px,
            "filled_qty": qty,
            "reduce_only": bool(reduce_only),
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "idempotency_key": idempotency_key,
            "metadata": metadata or {},
            "ts": datetime.now(timezone.utc).isoformat(),
        }
        self.fills.append(fill)
        return {"accepted": True, **fill}

    def cancel_order(self, order_id: str) -> dict:
        return {"accepted": True, "order_id": order_id}

    def get_open_orders(self) -> list[dict]:
        return []

    def get_positions(self) -> list[dict]:
        return [{"symbol": k, "qty": v} for k, v in self.positions.items() if abs(v) > 1e-9]

    def get_fills(self) -> list[dict]:
        return self.fills[-100:]

    def flatten_position(self, symbol: str) -> dict:
        self.positions[symbol] = 0.0
        return {"accepted": True, "symbol": symbol}

    def flatten_all_positions(self) -> dict:
        for k in list(self.positions):
            self.positions[k] = 0.0
        return {"accepted": True}


paper_broker = PaperBroker()
