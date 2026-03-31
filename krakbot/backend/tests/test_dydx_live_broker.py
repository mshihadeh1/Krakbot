from pathlib import Path
from uuid import uuid4

from app.core.database import Base
from app.services.execution.dydx_live_broker import DydxLiveBroker


class _Resp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.text = str(payload)

    def json(self):
        return self._payload


def test_dydx_live_broker_builds_size_and_triggers(monkeypatch):
    from app.core.config import settings
    from app.core import database as database_mod
    from app.services.execution import dydx_live_broker as dydx_broker_mod

    scratch = Path(__file__).resolve().parent / "_scratch"
    scratch.mkdir(exist_ok=True)
    db_url = f"sqlite:///{scratch / f'dydx_broker_{uuid4().hex}.db'}"
    monkeypatch.setattr(settings, "database_url", db_url, raising=False)

    engine = database_mod.create_engine(db_url, future=True)
    Session = database_mod.sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    monkeypatch.setattr(database_mod, "engine", engine, raising=False)
    monkeypatch.setattr(database_mod, "SessionLocal", Session, raising=False)
    monkeypatch.setattr(dydx_broker_mod, "SessionLocal", Session, raising=False)
    Base.metadata.create_all(bind=engine)

    captured = {}

    def fake_post(url, json, headers, timeout):
        captured["url"] = url
        captured["json"] = json
        captured["headers"] = headers
        return _Resp({"accepted": True, "status": "ok", "remote_order_id": "dydx_123"})

    monkeypatch.setattr(settings, "dydx_enabled", True, raising=False)
    monkeypatch.setattr(settings, "dydx_network", "testnet", raising=False)
    monkeypatch.setattr(settings, "dydx_account_address", "dydx1abc", raising=False)
    monkeypatch.setattr(settings, "dydx_order_relay_url", "https://relay.example.test/dydx", raising=False)
    monkeypatch.setattr(settings, "dydx_order_relay_token", "secret", raising=False)
    monkeypatch.setattr("app.services.execution.dydx_live_broker.requests.post", fake_post)

    broker = DydxLiveBroker()
    out = broker.place_order(
        "ETH-PERP",
        "buy",
        250.0,
        reference_price=2000.0,
        stop_loss=1950.0,
        take_profit=2100.0,
        client_order_id="kb_order_1",
        idempotency_key="idem_1",
        metadata={"strategy": "smoke"},
    )

    assert out["accepted"] is True
    assert captured["url"] == "https://relay.example.test/dydx"
    assert captured["json"]["market"] == "ETH-USD"
    assert captured["json"]["size"] == 0.125
    assert len(captured["json"]["trigger_orders"]) == 2
    assert all(item["reduce_only"] is True for item in captured["json"]["trigger_orders"])
    assert captured["headers"]["Authorization"] == "Bearer secret"


def test_dydx_live_broker_requires_testnet_and_reference_price(monkeypatch):
    from app.core.config import settings

    broker = DydxLiveBroker()

    monkeypatch.setattr(settings, "dydx_enabled", True, raising=False)
    monkeypatch.setattr(settings, "dydx_network", "mainnet", raising=False)
    blocked = broker.place_order("ETH-PERP", "buy", 100.0, reference_price=2000.0)
    assert blocked["accepted"] is False
    assert blocked["reason"] == "unsafe_environment"

    monkeypatch.setattr(settings, "dydx_network", "testnet", raising=False)
    bad = broker.place_order("ETH-PERP", "buy", 100.0, reference_price=None)
    assert bad["accepted"] is False
    assert bad["reason"] == "reference_price_required_for_dydx"
