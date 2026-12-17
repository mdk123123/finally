"""Data models for market data."""

from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class PriceUpdate:
    """Immutable snapshot of a single ticker's price at a point in time."""

    ticker: str
    price: float
    previous_price: float
    timestamp: float = field(default_factory=time.time)  # Unix seconds
    reference_price: float = 0.0  # Session/previous-close reference; 0 means "use price"

    @property
    def change(self) -> float:
        """Absolute price change from previous update."""
        return round(self.price - self.previous_price, 4)

    @property
    def change_percent(self) -> float:
        """Percentage change from previous update."""
        if self.previous_price == 0:
            return 0.0
        return round((self.price - self.previous_price) / self.previous_price * 100, 4)

    @property
    def ref_price(self) -> float:
        """Reference price for daily change (falls back to the current price)."""
        return self.reference_price if self.reference_price > 0 else self.price

    @property
    def change_pct(self) -> float:
        """Daily change % vs the reference price."""
        ref = self.ref_price
        if ref == 0:
            return 0.0
        return round((self.price - ref) / ref * 100, 2)

    @property
    def direction(self) -> str:
        """'up', 'down', or 'flat'."""
        if self.price > self.previous_price:
            return "up"
        elif self.price < self.previous_price:
            return "down"
        return "flat"

    def to_dict(self) -> dict:
        """Serialize for JSON / SSE transmission."""
        return {
            "ticker": self.ticker,
            "price": self.price,
            "previous_price": self.previous_price,
            "timestamp": self.timestamp,
            "reference_price": self.ref_price,
            "change_pct": self.change_pct,
            "change": self.change,
            "change_percent": self.change_percent,
            "direction": self.direction,
        }
