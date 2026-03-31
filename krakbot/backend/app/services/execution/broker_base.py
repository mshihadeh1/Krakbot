from abc import ABC, abstractmethod


class BrokerBase(ABC):
    @abstractmethod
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
    ) -> dict: ...

    @abstractmethod
    def cancel_order(self, order_id: str) -> dict: ...

    @abstractmethod
    def get_open_orders(self) -> list[dict]: ...

    @abstractmethod
    def get_positions(self) -> list[dict]: ...

    @abstractmethod
    def get_fills(self) -> list[dict]: ...

    @abstractmethod
    def flatten_position(self, symbol: str) -> dict: ...

    @abstractmethod
    def flatten_all_positions(self) -> dict: ...
