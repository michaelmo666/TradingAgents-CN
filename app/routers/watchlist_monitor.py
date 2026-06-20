"""Watchlist intraday monitoring APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.response import ok
from app.models.intraday_monitor import (
    IntradayInterval,
    SignalStrength,
    WatchlistMonitorConfig,
)
from app.routers.auth_db import get_current_user
from app.services.watchlist_monitor_config_repository import (
    WatchlistMonitorConfigRepository,
    get_watchlist_monitor_config_repository,
)
from app.services.watchlist_dashboard_service import (
    WatchlistDashboardService,
    get_watchlist_dashboard_service,
)

router = APIRouter(prefix="/watchlist-monitor", tags=["watchlist-monitor"])


class MonitorConfigRequest(BaseModel):
    market: str = "CN"
    symbol: str
    monitor_enabled: bool = True
    intervals: list[IntradayInterval] = [IntradayInterval.ONE_MINUTE]
    enabled_rules: list[str] = []
    rule_params: dict = {}
    minimum_strength: SignalStrength = SignalStrength.WEAK
    cooldown_minutes: int = 30
    price_alert_high: Optional[float] = None
    price_alert_low: Optional[float] = None
    notification_channels: list[str] = ["in_app"]


@router.get("/configs")
async def list_monitor_configs(
    monitor_enabled: Optional[bool] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
    repository: WatchlistMonitorConfigRepository = Depends(
        get_watchlist_monitor_config_repository
    ),
):
    result = await repository.list_configs(
        user_id=current_user["id"],
        monitor_enabled=monitor_enabled,
        page=page,
        page_size=page_size,
    )
    return ok(result)


@router.get("/configs/{symbol}")
async def get_monitor_config(
    symbol: str,
    market: str = Query("CN"),
    current_user: dict = Depends(get_current_user),
    repository: WatchlistMonitorConfigRepository = Depends(
        get_watchlist_monitor_config_repository
    ),
):
    config = await repository.get_config(
        user_id=current_user["id"], symbol=symbol, market=market
    )
    if not config:
        raise HTTPException(status_code=404, detail="Monitor config not found")
    return ok(config)


@router.put("/configs/{symbol}")
async def upsert_monitor_config(
    symbol: str,
    request: MonitorConfigRequest,
    current_user: dict = Depends(get_current_user),
    repository: WatchlistMonitorConfigRepository = Depends(
        get_watchlist_monitor_config_repository
    ),
):
    if request.symbol != symbol:
        raise HTTPException(status_code=400, detail="Path symbol and body symbol differ")
    config = WatchlistMonitorConfig(user_id=current_user["id"], **request.model_dump())
    return ok(await repository.upsert_config(config), "Monitor config saved")


@router.delete("/configs/{symbol}")
async def disable_monitor_config(
    symbol: str,
    market: str = Query("CN"),
    current_user: dict = Depends(get_current_user),
    repository: WatchlistMonitorConfigRepository = Depends(
        get_watchlist_monitor_config_repository
    ),
):
    disabled = await repository.disable_config(
        user_id=current_user["id"], symbol=symbol, market=market
    )
    if not disabled:
        raise HTTPException(status_code=404, detail="Monitor config not found")
    return ok({"symbol": symbol, "monitor_enabled": False}, "Monitor config disabled")


@router.get("/dashboard")
async def get_monitor_dashboard(
    current_user: dict = Depends(get_current_user),
    service: WatchlistDashboardService = Depends(get_watchlist_dashboard_service),
):
    return ok(await service.overview(user_id=current_user["id"]))


@router.get("/dashboard/{symbol}")
async def get_monitor_symbol_snapshot(
    symbol: str,
    market: str = Query("CN"),
    interval: IntradayInterval = Query(IntradayInterval.ONE_MINUTE),
    start_at: Optional[datetime] = Query(None),
    end_at: Optional[datetime] = Query(None),
    limit: int = Query(500, ge=1, le=2000),
    current_user: dict = Depends(get_current_user),
    service: WatchlistDashboardService = Depends(get_watchlist_dashboard_service),
):
    try:
        snapshot = await service.symbol_snapshot(
            user_id=current_user["id"],
            symbol=symbol,
            market=market,
            interval=interval,
            start_at=start_at,
            end_at=end_at,
            limit=limit,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ok(snapshot)
