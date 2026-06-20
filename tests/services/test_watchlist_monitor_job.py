from datetime import datetime, timedelta

from app.models.intraday_monitor import IntradayBar, IntradayInterval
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
