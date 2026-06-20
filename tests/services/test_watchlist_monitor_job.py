import asyncio
from datetime import datetime, timedelta

from app.models.intraday_monitor import IntradayBar, IntradayInterval, WatchlistMonitorConfig
from app.worker.watchlist_monitor_job import WatchlistMonitorJob


def _bars(count=5):
    start = datetime(2026, 6, 19, 9, 30)
    return [
        IntradayBar(
            symbol="000001", bar_time=start + timedelta(minutes=index),
            open=10 + index, high=10.2 + index, low=9.8 + index,
            close=10.1 + index, volume=100, amount=1000,
        )
        for index in range(count)
    ]


def test_aggregate_builds_complete_five_minute_bar():
    result = WatchlistMonitorJob.aggregate(_bars(), IntradayInterval.FIVE_MINUTES)
    assert len(result) == 1
    assert result[0].open == 10
    assert result[0].close == 14.1
    assert result[0].high == 14.2
    assert result[0].volume == 500


def test_consume_quote_completes_previous_minute():
    job = WatchlistMonitorJob(
        config_repository=object(), bar_repository=object(),
        monitor_service=object(), db=object(),
    )
    first = datetime(2026, 6, 19, 9, 30, 10)
    assert job._consume_quote("000001", {"close": 10, "updated_at": first}, first) is None
    completed = job._consume_quote(
        "000001", {"close": 10.2, "updated_at": first + timedelta(minutes=1)},
        first + timedelta(minutes=1),
    )
    assert completed is not None
    assert completed.bar_time.minute == 30
    assert completed.close == 10
    assert completed.is_complete is True


def test_stale_quote_is_detected():
    current = datetime(2026, 6, 19, 10, 0)
    assert WatchlistMonitorJob._is_stale(
        {"updated_at": current - timedelta(minutes=3)}, current
    ) is True
    assert WatchlistMonitorJob._is_stale(
        {"updated_at": current - timedelta(seconds=30)}, current
    ) is False


def test_flushes_incomplete_bar_after_close():
    job = WatchlistMonitorJob(
        config_repository=object(), bar_repository=object(),
        monitor_service=object(), db=object(),
    )
    tick_time = datetime(2026, 6, 19, 15, 0, 0)
    job._consume_quote("000001", {"close": 10, "updated_at": tick_time}, tick_time)

    completed = job._flush_incomplete_states(
        ["000001"],
        current_time=tick_time + timedelta(seconds=30),
    )

    assert "000001" in completed
    assert completed["000001"].bar_time == datetime(2026, 6, 19, 15, 0)
    assert completed["000001"].is_complete is True


def test_flushes_incomplete_bar_when_symbol_stops_updating():
    job = WatchlistMonitorJob(
        config_repository=object(), bar_repository=object(),
        monitor_service=object(), db=object(),
    )
    tick_time = datetime(2026, 6, 19, 10, 0, 0)
    job._consume_quote("000001", {"close": 10, "updated_at": tick_time}, tick_time)

    completed = job._flush_incomplete_states(
        ["000001"],
        current_time=tick_time + timedelta(minutes=3),
    )

    assert "000001" in completed
    assert completed["000001"].is_complete is True


class _ConfigRepository:
    async def list_enabled_configs(self, *, limit=1000):
        return [WatchlistMonitorConfig(user_id="user-1", symbol="000001").model_dump()]


class _BarRepository:
    def __init__(self):
        self.upserted = []

    async def upsert_bars(self, bars):
        self.upserted.extend(bars)
        return len(bars)

    async def list_bars(self, *, symbol, market, interval, limit):
        return [bar.model_dump() for bar in self.upserted if bar.symbol == symbol][-limit:]


class _MonitorService:
    def __init__(self):
        self.calls = []

    async def evaluate_and_persist(self, config, bars, *, detected_at):
        self.calls.append((config.symbol, len(bars), detected_at))
        return {"evaluated_count": 0, "persisted_count": 0, "event_ids": []}


def test_run_once_flushes_after_close_instead_of_skipping():
    async def _run():
        bar_repository = _BarRepository()
        monitor_service = _MonitorService()
        job = WatchlistMonitorJob(
            config_repository=_ConfigRepository(),
            bar_repository=bar_repository,
            monitor_service=monitor_service,
            db=object(),
        )
        tick_time = datetime(2026, 6, 19, 15, 0, 0)
        job._consume_quote("000001", {"close": 10, "updated_at": tick_time}, tick_time)

        result = await job.run_once(current_time=tick_time + timedelta(seconds=30))

        assert result["status"] == "completed"
        assert result["completed_bars"] == 1
        assert len(bar_repository.upserted) == 1
        assert len(monitor_service.calls) == 1

    asyncio.run(_run())
