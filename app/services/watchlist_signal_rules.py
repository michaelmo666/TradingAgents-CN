"""Deterministic intraday signal rules for watchlist monitoring."""

from __future__ import annotations

from datetime import datetime
from typing import Iterable, List

from app.models.intraday_monitor import (
    IntradayBar,
    SignalDirection,
    SignalEvent,
    SignalStrength,
    WatchlistMonitorConfig,
)


class WatchlistSignalRuleEngine:
    def evaluate(
        self,
        config: WatchlistMonitorConfig,
        bars: Iterable[IntradayBar],
        *,
        detected_at: datetime,
    ) -> List[SignalEvent]:
        ordered = sorted(bars, key=lambda item: item.bar_time)
        if not config.monitor_enabled or not ordered:
            return []
        latest = ordered[-1]
        if latest.interval not in config.intervals:
            return []

        events: List[SignalEvent] = []
        enabled = set(config.enabled_rules)
        if not enabled or "price_threshold" in enabled:
            events.extend(self._price_threshold(config, latest, detected_at))
        if "ma_cross" in enabled:
            cross = self._ma_cross(config, ordered, detected_at)
            if cross:
                events.append(cross)
        return events

    def _price_threshold(
        self,
        config: WatchlistMonitorConfig,
        latest: IntradayBar,
        detected_at: datetime,
    ) -> List[SignalEvent]:
        events: List[SignalEvent] = []
        if config.price_alert_high is not None and latest.close >= config.price_alert_high:
            events.append(
                self._event(
                    config,
                    latest,
                    detected_at,
                    rule_code="price_high",
                    direction=SignalDirection.BULLISH,
                    strength=SignalStrength.MEDIUM,
                    reason=f"Price {latest.close} reached high threshold {config.price_alert_high}",
                    thresholds={"price_alert_high": config.price_alert_high},
                )
            )
        if config.price_alert_low is not None and latest.close <= config.price_alert_low:
            events.append(
                self._event(
                    config,
                    latest,
                    detected_at,
                    rule_code="price_low",
                    direction=SignalDirection.BEARISH,
                    strength=SignalStrength.MEDIUM,
                    reason=f"Price {latest.close} reached low threshold {config.price_alert_low}",
                    thresholds={"price_alert_low": config.price_alert_low},
                )
            )
        return events

    def _ma_cross(
        self,
        config: WatchlistMonitorConfig,
        bars: List[IntradayBar],
        detected_at: datetime,
    ) -> SignalEvent | None:
        params = dict(config.rule_params.get("ma_cross") or {})
        short_window = int(params.get("short_window", 5))
        long_window = int(params.get("long_window", 10))
        if short_window <= 0 or long_window <= 0 or short_window >= long_window:
            return None
        if len(bars) < long_window + 1:
            return None

        closes = [bar.close for bar in bars]
        prev_short = self._mean(closes[-short_window - 1 : -1])
        prev_long = self._mean(closes[-long_window - 1 : -1])
        curr_short = self._mean(closes[-short_window:])
        curr_long = self._mean(closes[-long_window:])
        latest = bars[-1]

        if prev_short <= prev_long and curr_short > curr_long:
            return self._event(
                config,
                latest,
                detected_at,
                rule_code="ma_cross_golden",
                direction=SignalDirection.BULLISH,
                strength=SignalStrength.MEDIUM,
                reason=f"MA{short_window} crossed above MA{long_window}",
                indicator_values={
                    f"ma{short_window}": round(curr_short, 6),
                    f"ma{long_window}": round(curr_long, 6),
                },
                thresholds={"short_window": short_window, "long_window": long_window},
            )
        if prev_short >= prev_long and curr_short < curr_long:
            return self._event(
                config,
                latest,
                detected_at,
                rule_code="ma_cross_dead",
                direction=SignalDirection.BEARISH,
                strength=SignalStrength.MEDIUM,
                reason=f"MA{short_window} crossed below MA{long_window}",
                indicator_values={
                    f"ma{short_window}": round(curr_short, 6),
                    f"ma{long_window}": round(curr_long, 6),
                },
                thresholds={"short_window": short_window, "long_window": long_window},
            )
        return None

    def _event(
        self,
        config: WatchlistMonitorConfig,
        latest: IntradayBar,
        detected_at: datetime,
        *,
        rule_code: str,
        direction: SignalDirection,
        strength: SignalStrength,
        reason: str,
        indicator_values: dict | None = None,
        thresholds: dict | None = None,
    ) -> SignalEvent:
        return SignalEvent(
            user_id=config.user_id,
            market=config.market,
            symbol=config.symbol,
            interval=latest.interval,
            rule_code=rule_code,
            direction=direction,
            strength=strength,
            current_price=latest.close,
            bar_time=latest.bar_time,
            detected_at=detected_at,
            reason=reason,
            indicator_values=indicator_values or {},
            thresholds=thresholds or {},
        )

    def _mean(self, values: List[float]) -> float:
        return sum(values) / len(values)
