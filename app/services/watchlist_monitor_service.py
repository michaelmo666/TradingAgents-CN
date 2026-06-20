"""Application service for evaluating and persisting watchlist signals."""

from __future__ import annotations

from datetime import datetime
import logging
from typing import Awaitable, Callable, Iterable, List, Optional

from app.models.intraday_monitor import (
    IntradayBar,
    SignalEvent,
    SignalStrength,
    WatchlistMonitorConfig,
)
from app.models.notification import NotificationCreate
from app.services.watchlist_signal_repository import (
    WatchlistSignalRepository,
    get_watchlist_signal_repository,
)
from app.services.watchlist_signal_rules import WatchlistSignalRuleEngine
from app.services.intraday_bar_repository import (
    IntradayBarRepository,
    get_intraday_bar_repository,
)
from app.utils.timezone import now_tz

_STRENGTH_RANK = {
    SignalStrength.WEAK: 1,
    SignalStrength.MEDIUM: 2,
    SignalStrength.STRONG: 3,
}

logger = logging.getLogger("webapi.watchlist_monitor")


async def _publish_watchlist_update(user_id: str, payload: dict) -> None:
    from app.routers.websocket_notifications import send_watchlist_update_via_websocket

    await send_watchlist_update_via_websocket(user_id, payload)


async def _create_signal_notification(payload: NotificationCreate) -> str:
    from app.services.notifications_service import get_notifications_service

    return await get_notifications_service().create_and_publish(payload)


class WatchlistMonitorService:
    def __init__(
        self,
        *,
        rule_engine: Optional[WatchlistSignalRuleEngine] = None,
        repository: Optional[WatchlistSignalRepository] = None,
        bar_repository: Optional[IntradayBarRepository] = None,
        publisher: Optional[Callable[[str, dict], Awaitable[None]]] = None,
        notifier: Optional[Callable[[NotificationCreate], Awaitable[str]]] = None,
    ) -> None:
        self.rule_engine = rule_engine or WatchlistSignalRuleEngine()
        self.repository = repository or get_watchlist_signal_repository()
        self.bar_repository = bar_repository or get_intraday_bar_repository()
        self.publisher = publisher or _publish_watchlist_update
        self.notifier = notifier or _create_signal_notification

    async def evaluate_and_persist(
        self,
        config: WatchlistMonitorConfig,
        bars: Iterable[IntradayBar],
        *,
        detected_at: Optional[datetime] = None,
    ) -> dict:
        detected = detected_at or now_tz()
        bar_items = list(bars)
        await self.bar_repository.upsert_bars(bar_items)
        events = self.rule_engine.evaluate(config, bar_items, detected_at=detected)
        events = self._filter_by_strength(events, config.minimum_strength)
        inserted_records = await self.repository.persist_new_event_records(
            events,
            cooldown_minutes=config.cooldown_minutes,
        )
        inserted_ids = [record["id"] for record in inserted_records]
        for record in inserted_records:
            event = record["event"]
            try:
                await self.notifier(
                    NotificationCreate(
                        user_id=config.user_id,
                        type="alert",
                        title=f"{config.symbol} 技术信号：{event.rule_code}",
                        content=event.reason,
                        link="/monitor-dashboard",
                        source="watchlist_monitor",
                        severity="warning" if event.direction.value == "bearish" else "info",
                        metadata={
                            "signal_id": record["id"],
                            "symbol": config.symbol,
                            "interval": event.interval.value,
                            "direction": event.direction.value,
                            "strength": event.strength.value,
                            "price": event.current_price,
                            "bar_time": event.bar_time.isoformat(),
                        },
                    )
                )
            except Exception:
                logger.warning(
                    "Watchlist signal notification failed",
                    extra={
                        "feature": "watchlist_monitor",
                        "operation": "create_signal_notification",
                        "user_id": config.user_id,
                        "symbol": config.symbol,
                        "signal_id": record["id"],
                    },
                    exc_info=True,
                )
        if bar_items:
            try:
                await self.publisher(
                    config.user_id,
                    {
                        "market": config.market,
                        "symbol": config.symbol,
                        "interval": bar_items[-1].interval.value,
                        "bar": bar_items[-1].model_dump(mode="json"),
                        "events": [event.model_dump(mode="json") for event in events],
                        "persisted_event_ids": inserted_ids,
                    },
                )
            except Exception:
                logger.warning(
                    "Watchlist WebSocket update failed",
                    extra={
                        "feature": "watchlist_monitor",
                        "operation": "publish_watchlist_update",
                        "user_id": config.user_id,
                        "symbol": config.symbol,
                    },
                    exc_info=True,
                )
        return {
            "evaluated_count": len(events),
            "persisted_count": len(inserted_ids),
            "event_ids": inserted_ids,
            "events": [event.model_dump(mode="json") for event in events],
        }

    def _filter_by_strength(
        self, events: List[SignalEvent], minimum: SignalStrength
    ) -> List[SignalEvent]:
        minimum_rank = _STRENGTH_RANK[minimum]
        return [
            event
            for event in events
            if _STRENGTH_RANK[event.strength] >= minimum_rank
        ]


_watchlist_monitor_service: Optional[WatchlistMonitorService] = None


def get_watchlist_monitor_service() -> WatchlistMonitorService:
    global _watchlist_monitor_service
    if _watchlist_monitor_service is None:
        _watchlist_monitor_service = WatchlistMonitorService()
    return _watchlist_monitor_service
