import asyncio
from datetime import datetime, timedelta

from app.models.intraday_monitor import IntradayInterval
from app.services.watchlist_dashboard_service import WatchlistDashboardService


class _ConfigRepository:
    async def get_config(self, *, user_id, symbol, market):
        return {
            "user_id": user_id,
            "symbol": symbol,
            "market": market,
            "monitor_enabled": True,
            "intervals": ["1m"],
            "enabled_rules": ["ma_cross", "macd_cross", "rsi_reversal"],
            "rule_params": {
                "ma_cross": {"short_window": 3, "long_window": 5},
                "macd_cross": {"fast": 3, "slow": 5, "signal": 2},
                "rsi_reversal": {"period": 3},
            },
        }


class _BarRepository:
    async def list_bars(self, **kwargs):
        start = datetime(2026, 6, 19, 9, 30)
        return [
            {
                "market": "CN",
                "symbol": "000001",
                "interval": "1m",
                "bar_time": start + timedelta(minutes=index),
                "open": close,
                "high": close + 0.1,
                "low": close - 0.1,
                "close": close,
                "volume": 1000 + index,
                "amount": 10000 + index,
            }
            for index, close in enumerate([10, 10.1, 10.2, 10.15, 10.3, 10.4])
        ]


class _SignalRepository:
    async def list_events(self, **kwargs):
        return [{"id": "signal-1", "rule_code": "ma_cross_golden"}]


def test_symbol_snapshot_returns_aligned_bars_indicators_and_signals():
    async def _run():
        service = WatchlistDashboardService(
            config_repository=_ConfigRepository(),
            bar_repository=_BarRepository(),
            signal_repository=_SignalRepository(),
        )
        result = await service.symbol_snapshot(
            user_id="user-1",
            symbol="000001",
            interval=IntradayInterval.ONE_MINUTE,
        )

        assert len(result["bars"]) == 6
        assert len(result["indicators"]) == 6
        assert result["indicators"][0]["ma3"] is None
        assert result["indicators"][4]["ma5"] is not None
        assert result["indicators"][-1]["macd_dif"] is not None
        assert result["indicators"][-1]["rsi"] is not None
        assert result["signals"][0]["id"] == "signal-1"

    asyncio.run(_run())


def test_symbol_snapshot_rejects_unconfigured_symbol():
    class _MissingConfigRepository:
        async def get_config(self, **kwargs):
            return None

    async def _run():
        service = WatchlistDashboardService(
            config_repository=_MissingConfigRepository(),
            bar_repository=_BarRepository(),
            signal_repository=_SignalRepository(),
        )
        try:
            await service.symbol_snapshot(user_id="user-1", symbol="missing")
        except LookupError:
            return
        raise AssertionError("Expected LookupError")

    asyncio.run(_run())
