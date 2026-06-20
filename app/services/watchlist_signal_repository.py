"""Persistence and cooldown handling for watchlist signal events."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any, List, Optional

from motor.motor_asyncio import AsyncIOMotorDatabase

from app.core.database import get_mongo_db
from app.models.intraday_monitor import IntradayInterval, SignalEvent

logger = logging.getLogger("webapi.watchlist_monitor")


class WatchlistSignalRepository:
    SIGNAL_COLLECTION = "watchlist_signal_events"

    def __init__(self, db: Optional[AsyncIOMotorDatabase] = None) -> None:
        self._db = db
        self._indexes_ensured = False

    def get_db(self) -> AsyncIOMotorDatabase:
        if self._db is None:
            self._db = get_mongo_db()
        return self._db

    def collection(self) -> Any:
        return self.get_db()[self.SIGNAL_COLLECTION]

    async def ensure_indexes(self) -> None:
        if self._indexes_ensured:
            return
        collection = self.collection()
        await collection.create_index(
            [("dedupe_key", 1)],
            unique=True,
            name="dedupe_key_unique",
            background=True,
        )
        await collection.create_index(
            [
                ("user_id", 1),
                ("symbol", 1),
                ("interval", 1),
                ("rule_code", 1),
                ("direction", 1),
                ("detected_at", -1),
            ],
            name="cooldown_lookup",
            background=True,
        )
        await collection.create_index(
            [("user_id", 1), ("detected_at", -1)],
            name="user_detected_at",
            background=True,
        )
        self._indexes_ensured = True

    async def persist_new_events(
        self,
        events: List[SignalEvent],
        *,
        cooldown_minutes: int = 30,
    ) -> List[str]:
        records = await self.persist_new_event_records(
            events, cooldown_minutes=cooldown_minutes
        )
        return [record["id"] for record in records]

    async def persist_new_event_records(
        self,
        events: List[SignalEvent],
        *,
        cooldown_minutes: int = 30,
    ) -> List[dict]:
        if not events:
            return []
        await self.ensure_indexes()
        inserted_records: List[dict] = []
        for event in events:
            if await self._exists(event):
                continue
            if cooldown_minutes > 0 and await self._in_cooldown(
                event, cooldown_minutes=cooldown_minutes
            ):
                continue
            document = self._to_document(event)
            try:
                result = await self.collection().insert_one(document)
            except Exception as exc:
                if "duplicate" in str(exc).lower() or "E11000" in str(exc):
                    continue
                raise
            inserted_records.append({"id": str(result.inserted_id), "event": event})
        if inserted_records:
            logger.info(
                "Watchlist signal events persisted",
                extra={
                    "feature": "watchlist_monitor",
                    "operation": "persist_signal_events",
                    "result_count": len(inserted_records),
                    "input_count": len(events),
                },
            )
        return inserted_records

    async def _exists(self, event: SignalEvent) -> bool:
        existing = await self.collection().find_one(
            {"dedupe_key": event.dedupe_key}, {"_id": 1}
        )
        return existing is not None

    async def _in_cooldown(
        self, event: SignalEvent, *, cooldown_minutes: int
    ) -> bool:
        cutoff = event.detected_at - timedelta(minutes=cooldown_minutes)
        existing = await self.collection().find_one(
            {
                "user_id": event.user_id,
                "symbol": event.symbol,
                "interval": event.interval.value,
                "rule_code": event.rule_code,
                "direction": event.direction.value,
                "detected_at": {"$gte": cutoff},
            },
            {"_id": 1},
            sort=[("detected_at", -1)],
        )
        return existing is not None

    def _to_document(self, event: SignalEvent) -> dict:
        document = event.model_dump(mode="python")
        document["interval"] = event.interval.value
        document["direction"] = event.direction.value
        document["strength"] = event.strength.value
        document["dedupe_key"] = event.dedupe_key
        return document

    async def list_events(
        self,
        *,
        user_id: str,
        symbol: Optional[str] = None,
        market: Optional[str] = None,
        interval: Optional[IntradayInterval] = None,
        limit: int = 100,
    ) -> List[dict]:
        query: dict[str, Any] = {"user_id": user_id}
        if symbol:
            query["symbol"] = symbol
        if market:
            query["market"] = market
        if interval:
            query["interval"] = interval.value
        cursor = self.collection().find(query).sort("detected_at", -1).limit(limit)
        documents = await cursor.to_list(length=limit)
        return [self._normalize(document) for document in documents]

    async def latest_events_by_symbol(
        self, *, user_id: str, symbols: List[str]
    ) -> dict[str, dict]:
        if not symbols:
            return {}
        pipeline = [
            {"$match": {"user_id": user_id, "symbol": {"$in": symbols}}},
            {"$sort": {"detected_at": -1}},
            {"$group": {"_id": "$symbol", "event": {"$first": "$$ROOT"}}},
        ]
        rows = await self.collection().aggregate(pipeline).to_list(length=len(symbols))
        return {str(row["_id"]): self._normalize(row["event"]) for row in rows}

    def _normalize(self, document: dict) -> dict:
        item = dict(document)
        if "_id" in item:
            item["id"] = str(item.pop("_id"))
        for key in ("bar_time", "detected_at"):
            if hasattr(item.get(key), "isoformat"):
                item[key] = item[key].isoformat()
        return item


_watchlist_signal_repository: Optional[WatchlistSignalRepository] = None


def get_watchlist_signal_repository() -> WatchlistSignalRepository:
    global _watchlist_signal_repository
    if _watchlist_signal_repository is None:
        _watchlist_signal_repository = WatchlistSignalRepository()
    return _watchlist_signal_repository
