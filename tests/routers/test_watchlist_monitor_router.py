import asyncio

import pytest
from fastapi import HTTPException

from app.models.intraday_monitor import IntradayInterval, SignalStrength
from app.routers import watchlist_monitor


class _Repository:
    def __init__(self):
        self.saved = None
        self.disabled = None
        self.config = {
            "id": "config-1",
            "user_id": "user-1",
            "market": "CN",
            "symbol": "000001",
            "monitor_enabled": True,
            "intervals": ["1m"],
            "enabled_rules": ["price_threshold"],
            "rule_params": {},
            "minimum_strength": "weak",
            "cooldown_minutes": 30,
            "notification_channels": ["in_app"],
        }

    async def list_configs(self, **kwargs):
        return {"items": [self.config], "total": 1, "page": kwargs["page"], "page_size": kwargs["page_size"]}

    async def get_config(self, **kwargs):
        if kwargs["symbol"] == "000001":
            return self.config
        return None

    async def upsert_config(self, config):
        self.saved = config
        return {**self.config, "symbol": config.symbol, "minimum_strength": config.minimum_strength.value}

    async def disable_config(self, **kwargs):
        self.disabled = kwargs
        return kwargs["symbol"] == "000001"


class _DashboardService:
    async def overview(self, **kwargs):
        return {"items": [{"symbol": "000001"}], "total": 1, "user_id": kwargs["user_id"]}

    async def symbol_snapshot(self, **kwargs):
        if kwargs["symbol"] == "missing":
            raise LookupError("Monitor config not found")
        return {"bars": [], "indicators": [], "signals": [], "symbol": kwargs["symbol"]}


def _user():
    return {"id": "user-1", "is_admin": False}


def test_list_monitor_configs_uses_current_user():
    async def _run():
        response = await watchlist_monitor.list_monitor_configs(
            monitor_enabled=True,
            page=1,
            page_size=20,
            current_user=_user(),
            repository=_Repository(),
        )

        assert response["data"]["total"] == 1

    asyncio.run(_run())


def test_upsert_monitor_config_validates_path_symbol():
    async def _run():
        with pytest.raises(HTTPException) as exc_info:
            await watchlist_monitor.upsert_monitor_config(
                "000001",
                watchlist_monitor.MonitorConfigRequest(symbol="000002"),
                current_user=_user(),
                repository=_Repository(),
            )
        assert exc_info.value.status_code == 400

    asyncio.run(_run())


def test_upsert_monitor_config_saves_request():
    async def _run():
        repository = _Repository()
        response = await watchlist_monitor.upsert_monitor_config(
            "000001",
            watchlist_monitor.MonitorConfigRequest(
                symbol="000001",
                intervals=[IntradayInterval.ONE_MINUTE],
                enabled_rules=["price_threshold"],
                minimum_strength=SignalStrength.MEDIUM,
                price_alert_high=11,
            ),
            current_user=_user(),
            repository=repository,
        )

        assert response["success"] is True
        assert repository.saved.user_id == "user-1"
        assert repository.saved.symbol == "000001"
        assert repository.saved.minimum_strength == SignalStrength.MEDIUM

    asyncio.run(_run())


def test_disable_monitor_config_returns_404_when_missing():
    async def _run():
        with pytest.raises(HTTPException) as exc_info:
            await watchlist_monitor.disable_monitor_config(
                "missing",
                market="CN",
                current_user=_user(),
                repository=_Repository(),
            )
        assert exc_info.value.status_code == 404

    asyncio.run(_run())


def test_dashboard_overview_uses_current_user():
    async def _run():
        response = await watchlist_monitor.get_monitor_dashboard(
            current_user=_user(), service=_DashboardService()
        )
        assert response["data"]["total"] == 1
        assert response["data"]["user_id"] == "user-1"

    asyncio.run(_run())


def test_dashboard_symbol_snapshot_maps_missing_config_to_404():
    async def _run():
        with pytest.raises(HTTPException) as exc_info:
            await watchlist_monitor.get_monitor_symbol_snapshot(
                "missing",
                market="CN",
                interval=IntradayInterval.ONE_MINUTE,
                start_at=None,
                end_at=None,
                limit=500,
                current_user=_user(),
                service=_DashboardService(),
            )
        assert exc_info.value.status_code == 404

    asyncio.run(_run())
