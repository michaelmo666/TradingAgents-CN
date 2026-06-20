"""Read model for the watchlist intraday monitoring dashboard."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from app.core.database import get_mongo_db
from app.models.intraday_monitor import IntradayBar, IntradayInterval, WatchlistMonitorConfig
from app.services.intraday_bar_repository import (
    IntradayBarRepository,
    get_intraday_bar_repository,
)
from app.services.watchlist_monitor_config_repository import (
    WatchlistMonitorConfigRepository,
    get_watchlist_monitor_config_repository,
)
from app.services.watchlist_signal_repository import (
    WatchlistSignalRepository,
    get_watchlist_signal_repository,
)
from app.services.watchlist_signal_rules import WatchlistSignalRuleEngine


class WatchlistDashboardService:
    def __init__(
        self,
        *,
        config_repository: Optional[WatchlistMonitorConfigRepository] = None,
        bar_repository: Optional[IntradayBarRepository] = None,
        signal_repository: Optional[WatchlistSignalRepository] = None,
        db=None,
    ) -> None:
        self.config_repository = config_repository or get_watchlist_monitor_config_repository()
        self.bar_repository = bar_repository or get_intraday_bar_repository()
        self.signal_repository = signal_repository or get_watchlist_signal_repository()
        self.db = db
        self.rule_engine = WatchlistSignalRuleEngine()

    def get_db(self):
        return self.db or get_mongo_db()

    async def overview(self, *, user_id: str) -> dict:
        configs_result = await self.config_repository.list_configs(
            user_id=user_id, monitor_enabled=True, page=1, page_size=100
        )
        configs = configs_result["items"]
        symbols = [item["symbol"] for item in configs]
        if not symbols:
            return {"items": [], "total": 0}

        quotes = await self.get_db()["market_quotes"].find(
            {"code": {"$in": symbols}},
            {"_id": 0, "code": 1, "close": 1, "pct_chg": 1, "amount": 1, "updated_at": 1},
        ).to_list(length=len(symbols))
        basics = await self.get_db()["stock_basic_info"].find(
            {"code": {"$in": symbols}}, {"_id": 0, "code": 1, "name": 1}
        ).to_list(length=len(symbols))
        quote_map = {str(item.get("code")): item for item in quotes}
        name_map = {str(item.get("code")): item.get("name") for item in basics}
        latest_events = await self.signal_repository.latest_events_by_symbol(
            user_id=user_id, symbols=symbols
        )

        items = []
        for config in configs:
            symbol = config["symbol"]
            quote = quote_map.get(symbol, {})
            updated_at = quote.get("updated_at")
            items.append({
                "symbol": symbol,
                "stock_name": name_map.get(symbol) or symbol,
                "market": config.get("market", "CN"),
                "monitor_enabled": config.get("monitor_enabled", False),
                "intervals": config.get("intervals", []),
                "current_price": quote.get("close"),
                "change_percent": quote.get("pct_chg"),
                "amount": quote.get("amount"),
                "quote_updated_at": updated_at.isoformat()
                if hasattr(updated_at, "isoformat") else updated_at,
                "latest_signal": latest_events.get(symbol),
            })
        return {"items": items, "total": len(items)}

    async def symbol_snapshot(
        self,
        *,
        user_id: str,
        symbol: str,
        market: str = "CN",
        interval: IntradayInterval = IntradayInterval.ONE_MINUTE,
        start_at: Optional[datetime] = None,
        end_at: Optional[datetime] = None,
        limit: int = 500,
    ) -> dict:
        config_document = await self.config_repository.get_config(
            user_id=user_id, symbol=symbol, market=market
        )
        if not config_document:
            raise LookupError("Monitor config not found")
        bars = await self.bar_repository.list_bars(
            symbol=symbol,
            market=market,
            interval=interval,
            start_at=start_at,
            end_at=end_at,
            limit=limit,
        )
        config = WatchlistMonitorConfig.model_validate(config_document)
        bar_models = [IntradayBar.model_validate(item) for item in bars]
        indicators = self.rule_engine.build_indicator_series(config, bar_models)
        signals = await self.signal_repository.list_events(
            user_id=user_id,
            symbol=symbol,
            market=market,
            interval=interval,
            limit=100,
        )
        return {
            "config": config_document,
            "bars": bars,
            "indicators": indicators,
            "signals": signals,
        }


_dashboard_service: Optional[WatchlistDashboardService] = None


def get_watchlist_dashboard_service() -> WatchlistDashboardService:
    global _dashboard_service
    if _dashboard_service is None:
        _dashboard_service = WatchlistDashboardService()
    return _dashboard_service
