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
    def build_indicator_series(
        self,
        config: WatchlistMonitorConfig,
        bars: Iterable[IntradayBar],
    ) -> List[dict]:
        """Return chart indicator series using the exact signal-rule algorithms."""
        ordered = sorted(bars, key=lambda item: item.bar_time)
        if not ordered:
            return []
        closes = [bar.close for bar in ordered]
        ma_params = dict(config.rule_params.get("ma_cross") or {})
        short_window = int(ma_params.get("short_window", 5))
        long_window = int(ma_params.get("long_window", 10))
        macd_params = dict(config.rule_params.get("macd_cross") or {})
        fast = int(macd_params.get("fast", 12))
        slow = int(macd_params.get("slow", 26))
        signal = int(macd_params.get("signal", 9))
        rsi_params = dict(config.rule_params.get("rsi_reversal") or {})
        rsi_period = int(rsi_params.get("period", 14))

        dif, dea = self._macd_lines(closes, fast=fast, slow=slow, signal=signal)
        rsi = self._rsi_values(closes, period=rsi_period)
        output = []
        for index, bar in enumerate(ordered):
            short_start = index - short_window + 1
            long_start = index - long_window + 1
            output.append({
                "bar_time": bar.bar_time.isoformat(),
                f"ma{short_window}": round(self._mean(closes[short_start:index + 1]), 6)
                if short_start >= 0 else None,
                f"ma{long_window}": round(self._mean(closes[long_start:index + 1]), 6)
                if long_start >= 0 else None,
                "macd_dif": round(dif[index], 6),
                "macd_dea": round(dea[index], 6),
                "macd_hist": round(dif[index] - dea[index], 6),
                "rsi": round(rsi[index], 6),
            })
        return output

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
        if "macd_cross" in enabled:
            cross = self._macd_cross(config, ordered, detected_at)
            if cross:
                events.append(cross)
        if "rsi_reversal" in enabled:
            rsi_event = self._rsi_reversal(config, ordered, detected_at)
            if rsi_event:
                events.append(rsi_event)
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

    def _macd_cross(
        self,
        config: WatchlistMonitorConfig,
        bars: List[IntradayBar],
        detected_at: datetime,
    ) -> SignalEvent | None:
        params = dict(config.rule_params.get("macd_cross") or {})
        fast = int(params.get("fast", 12))
        slow = int(params.get("slow", 26))
        signal = int(params.get("signal", 9))
        minimum_bars = max(slow + signal, 4)
        if fast <= 0 or slow <= 0 or signal <= 0 or fast >= slow:
            return None
        if len(bars) < minimum_bars:
            return None

        closes = [bar.close for bar in bars]
        dif, dea = self._macd_lines(closes, fast=fast, slow=slow, signal=signal)
        prev_dif, curr_dif = dif[-2], dif[-1]
        prev_dea, curr_dea = dea[-2], dea[-1]
        latest = bars[-1]

        if prev_dif <= prev_dea and curr_dif > curr_dea:
            return self._event(
                config,
                latest,
                detected_at,
                rule_code="macd_cross_golden",
                direction=SignalDirection.BULLISH,
                strength=SignalStrength.MEDIUM,
                reason="MACD DIF crossed above DEA",
                indicator_values={"dif": round(curr_dif, 6), "dea": round(curr_dea, 6)},
                thresholds={"fast": fast, "slow": slow, "signal": signal},
            )
        if prev_dif >= prev_dea and curr_dif < curr_dea:
            return self._event(
                config,
                latest,
                detected_at,
                rule_code="macd_cross_dead",
                direction=SignalDirection.BEARISH,
                strength=SignalStrength.MEDIUM,
                reason="MACD DIF crossed below DEA",
                indicator_values={"dif": round(curr_dif, 6), "dea": round(curr_dea, 6)},
                thresholds={"fast": fast, "slow": slow, "signal": signal},
            )
        return None

    def _rsi_reversal(
        self,
        config: WatchlistMonitorConfig,
        bars: List[IntradayBar],
        detected_at: datetime,
    ) -> SignalEvent | None:
        params = dict(config.rule_params.get("rsi_reversal") or {})
        period = int(params.get("period", 14))
        oversold = float(params.get("oversold", 30))
        overbought = float(params.get("overbought", 70))
        if period <= 1 or len(bars) < period + 2:
            return None

        closes = [bar.close for bar in bars]
        rsi_values = self._rsi_values(closes, period=period)
        prev_rsi, curr_rsi = rsi_values[-2], rsi_values[-1]
        latest = bars[-1]

        if prev_rsi <= oversold and curr_rsi > oversold:
            return self._event(
                config,
                latest,
                detected_at,
                rule_code="rsi_oversold_rebound",
                direction=SignalDirection.BULLISH,
                strength=SignalStrength.MEDIUM,
                reason=f"RSI rebounded above oversold threshold {oversold}",
                indicator_values={"rsi": round(curr_rsi, 6), "previous_rsi": round(prev_rsi, 6)},
                thresholds={"period": period, "oversold": oversold, "overbought": overbought},
            )
        if prev_rsi >= overbought and curr_rsi < overbought:
            return self._event(
                config,
                latest,
                detected_at,
                rule_code="rsi_overbought_fall",
                direction=SignalDirection.BEARISH,
                strength=SignalStrength.MEDIUM,
                reason=f"RSI fell below overbought threshold {overbought}",
                indicator_values={"rsi": round(curr_rsi, 6), "previous_rsi": round(prev_rsi, 6)},
                thresholds={"period": period, "oversold": oversold, "overbought": overbought},
            )
        return None

    def _macd_lines(
        self, closes: List[float], *, fast: int, slow: int, signal: int
    ) -> tuple[List[float], List[float]]:
        ema_fast = self._ema_values(closes, fast)
        ema_slow = self._ema_values(closes, slow)
        dif = [fast_val - slow_val for fast_val, slow_val in zip(ema_fast, ema_slow)]
        dea = self._ema_values(dif, signal)
        return dif, dea

    def _ema_values(self, values: List[float], period: int) -> List[float]:
        alpha = 2 / (period + 1)
        output = [float(values[0])]
        for value in values[1:]:
            output.append(alpha * float(value) + (1 - alpha) * output[-1])
        return output

    def _rsi_values(self, closes: List[float], *, period: int) -> List[float]:
        values: List[float] = []
        for index in range(len(closes)):
            if index == 0:
                values.append(50.0)
                continue
            start = max(1, index - period + 1)
            gains = []
            losses = []
            for pos in range(start, index + 1):
                delta = closes[pos] - closes[pos - 1]
                if delta > 0:
                    gains.append(delta)
                    losses.append(0.0)
                else:
                    gains.append(0.0)
                    losses.append(abs(delta))
            avg_gain = self._mean(gains) if gains else 0.0
            avg_loss = self._mean(losses) if losses else 0.0
            if avg_loss == 0:
                values.append(100.0 if avg_gain > 0 else 50.0)
            else:
                rs = avg_gain / avg_loss
                values.append(100 - (100 / (1 + rs)))
        return values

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
