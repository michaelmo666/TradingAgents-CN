from datetime import datetime, timedelta

from app.models.intraday_monitor import (
    IntradayBar,
    IntradayInterval,
    SignalDirection,
    WatchlistMonitorConfig,
)
from app.services.watchlist_signal_rules import WatchlistSignalRuleEngine


def _bars(closes):
    start = datetime(2026, 6, 19, 9, 30)
    return [
        IntradayBar(
            symbol="000001",
            interval=IntradayInterval.ONE_MINUTE,
            bar_time=start + timedelta(minutes=index),
            open=close,
            high=close,
            low=close,
            close=close,
        )
        for index, close in enumerate(closes)
    ]


def test_price_threshold_generates_bullish_and_bearish_events():
    engine = WatchlistSignalRuleEngine()
    config = WatchlistMonitorConfig(
        user_id="user-1",
        symbol="000001",
        price_alert_high=11,
        price_alert_low=9,
    )

    high_event = engine.evaluate(
        config, _bars([10, 11.2]), detected_at=datetime(2026, 6, 19, 9, 32)
    )[0]
    low_event = engine.evaluate(
        config, _bars([10, 8.8]), detected_at=datetime(2026, 6, 19, 9, 32)
    )[0]

    assert high_event.rule_code == "price_high"
    assert high_event.direction == SignalDirection.BULLISH
    assert low_event.rule_code == "price_low"
    assert low_event.direction == SignalDirection.BEARISH
    assert high_event.dedupe_key.endswith("price_high:2026-06-19T09:31:00:bullish")


def test_ma_cross_detects_golden_cross():
    engine = WatchlistSignalRuleEngine()
    config = WatchlistMonitorConfig(
        user_id="user-1",
        symbol="000001",
        enabled_rules=["ma_cross"],
        rule_params={"ma_cross": {"short_window": 2, "long_window": 3}},
    )

    events = engine.evaluate(
        config,
        _bars([5, 5, 5, 4, 7]),
        detected_at=datetime(2026, 6, 19, 9, 35),
    )

    assert len(events) == 1
    assert events[0].rule_code == "ma_cross_golden"
    assert events[0].direction == SignalDirection.BULLISH
    assert events[0].indicator_values["ma2"] > events[0].indicator_values["ma3"]


def test_disabled_monitor_returns_no_events():
    engine = WatchlistSignalRuleEngine()
    config = WatchlistMonitorConfig(
        user_id="user-1",
        symbol="000001",
        monitor_enabled=False,
        price_alert_high=1,
    )

    assert engine.evaluate(config, _bars([2]), detected_at=datetime(2026, 6, 19)) == []



def test_macd_cross_detects_golden_cross():
    engine = WatchlistSignalRuleEngine()
    config = WatchlistMonitorConfig(
        user_id="user-1",
        symbol="000001",
        enabled_rules=["macd_cross"],
        rule_params={"macd_cross": {"fast": 2, "slow": 4, "signal": 2}},
    )

    events = engine.evaluate(
        config,
        _bars([5, 5, 5, 5, 5, 5, 5, 6]),
        detected_at=datetime(2026, 6, 19, 9, 40),
    )

    assert len(events) == 1
    assert events[0].rule_code == "macd_cross_golden"
    assert events[0].direction == SignalDirection.BULLISH
    assert events[0].indicator_values["dif"] > events[0].indicator_values["dea"]


def test_rsi_reversal_detects_oversold_rebound():
    engine = WatchlistSignalRuleEngine()
    config = WatchlistMonitorConfig(
        user_id="user-1",
        symbol="000001",
        enabled_rules=["rsi_reversal"],
        rule_params={"rsi_reversal": {"period": 3, "oversold": 40, "overbought": 60}},
    )

    events = engine.evaluate(
        config,
        _bars([10, 9, 8, 7, 8, 9]),
        detected_at=datetime(2026, 6, 19, 9, 40),
    )

    assert len(events) == 1
    assert events[0].rule_code == "rsi_oversold_rebound"
    assert events[0].direction == SignalDirection.BULLISH
    assert events[0].indicator_values["rsi"] > 40
