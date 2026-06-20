import asyncio
from datetime import datetime, timedelta

from app.models.intraday_monitor import (
    IntradayBar,
    IntradayInterval,
    SignalStrength,
    WatchlistMonitorConfig,
)
from app.services.watchlist_monitor_service import WatchlistMonitorService
from app.services.watchlist_signal_rules import WatchlistSignalRuleEngine


class _Repository:
    def __init__(self):
        self.events = None
        self.cooldown_minutes = None

    async def persist_new_event_records(self, events, *, cooldown_minutes):
        self.events = events
        self.cooldown_minutes = cooldown_minutes
        return [
            {"id": f"event-{index + 1}", "event": event}
            for index, event in enumerate(events)
        ]


class _BarRepository:
    def __init__(self):
        self.bars = []

    async def upsert_bars(self, bars):
        self.bars = list(bars)
        return len(self.bars)


class _Publisher:
    def __init__(self):
        self.messages = []

    async def __call__(self, user_id, payload):
        self.messages.append((user_id, payload))


class _Notifier:
    def __init__(self):
        self.notifications = []

    async def __call__(self, payload):
        self.notifications.append(payload)
        return "notification-1"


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


def test_evaluate_and_persist_saves_rule_events_with_config_cooldown():
    async def _run():
        repository = _Repository()
        publisher = _Publisher()
        notifier = _Notifier()
        service = WatchlistMonitorService(
            rule_engine=WatchlistSignalRuleEngine(),
            repository=repository,
            bar_repository=_BarRepository(),
            publisher=publisher,
            notifier=notifier,
        )
        config = WatchlistMonitorConfig(
            user_id="user-1",
            symbol="000001",
            price_alert_high=11,
            cooldown_minutes=45,
        )

        result = await service.evaluate_and_persist(
            config,
            _bars([10, 11.2]),
            detected_at=datetime(2026, 6, 19, 9, 32),
        )

        assert result["evaluated_count"] == 1
        assert result["persisted_count"] == 1
        assert result["event_ids"] == ["event-1"]
        assert repository.cooldown_minutes == 45
        assert repository.events[0].rule_code == "price_high"
        assert publisher.messages[0][0] == "user-1"
        assert publisher.messages[0][1]["bar"]["close"] == 11.2
        assert notifier.notifications[0].metadata["signal_id"] == "event-1"
        assert notifier.notifications[0].link == "/monitor-dashboard"

    asyncio.run(_run())


def test_evaluate_and_persist_filters_below_minimum_strength():
    async def _run():
        repository = _Repository()
        service = WatchlistMonitorService(
            repository=repository,
            bar_repository=_BarRepository(),
            publisher=_Publisher(),
            notifier=_Notifier(),
        )
        config = WatchlistMonitorConfig(
            user_id="user-1",
            symbol="000001",
            price_alert_high=11,
            minimum_strength=SignalStrength.STRONG,
        )

        result = await service.evaluate_and_persist(
            config,
            _bars([10, 11.2]),
            detected_at=datetime(2026, 6, 19, 9, 32),
        )

        assert result["evaluated_count"] == 0
        assert result["persisted_count"] == 0
        assert repository.events == []

    asyncio.run(_run())
