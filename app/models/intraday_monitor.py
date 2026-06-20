"""Domain models for watchlist intraday monitoring."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class SignalDirection(str, Enum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"


class SignalStrength(str, Enum):
    WEAK = "weak"
    MEDIUM = "medium"
    STRONG = "strong"


class IntradayInterval(str, Enum):
    ONE_MINUTE = "1m"
    FIVE_MINUTES = "5m"
    FIFTEEN_MINUTES = "15m"


class IntradayBar(BaseModel):
    market: str = "CN"
    symbol: str = Field(min_length=1, max_length=20)
    interval: IntradayInterval = IntradayInterval.ONE_MINUTE
    bar_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0
    amount: float = 0
    source: str = "unknown"
    source_timestamp: Optional[datetime] = None
    received_at: Optional[datetime] = None
    is_complete: bool = True
    data_quality_flags: List[str] = Field(default_factory=list)


class WatchlistMonitorConfig(BaseModel):
    user_id: str = Field(min_length=1)
    market: str = "CN"
    symbol: str = Field(min_length=1, max_length=20)
    monitor_enabled: bool = True
    intervals: List[IntradayInterval] = Field(
        default_factory=lambda: [IntradayInterval.ONE_MINUTE]
    )
    enabled_rules: List[str] = Field(default_factory=list)
    rule_params: Dict[str, Any] = Field(default_factory=dict)
    minimum_strength: SignalStrength = SignalStrength.WEAK
    cooldown_minutes: int = Field(default=30, ge=0)
    price_alert_high: Optional[float] = None
    price_alert_low: Optional[float] = None
    notification_channels: List[str] = Field(default_factory=lambda: ["in_app"])


class SignalEvent(BaseModel):
    user_id: str
    market: str = "CN"
    symbol: str
    interval: IntradayInterval
    rule_code: str
    rule_version: str = "v1"
    direction: SignalDirection
    strength: SignalStrength
    current_price: float
    bar_time: datetime
    detected_at: datetime
    reason: str
    indicator_values: Dict[str, Any] = Field(default_factory=dict)
    thresholds: Dict[str, Any] = Field(default_factory=dict)

    @property
    def dedupe_key(self) -> str:
        return ":".join(
            [
                self.user_id,
                self.symbol,
                self.interval.value,
                self.rule_code,
                self.bar_time.isoformat(),
                self.direction.value,
            ]
        )
