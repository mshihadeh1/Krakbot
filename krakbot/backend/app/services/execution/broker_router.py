from app.services.execution.paper_broker import paper_broker
from app.services.execution.hyperliquid_live_broker import hyperliquid_live_broker
from app.services.execution.dydx_live_broker import dydx_live_broker


def get_broker(mode: str, venue: str | None = None):
    selected = str(venue or "").lower()
    if mode == "paper" or selected == "paper":
        return paper_broker
    if selected == "dydx":
        return dydx_live_broker
    return hyperliquid_live_broker
