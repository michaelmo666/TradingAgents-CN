"""Persistence for user watchlist monitor configurations."""

from __future__ import annotations

from typing import Any, List, Optional

from motor.motor_asyncio import AsyncIOMotorDatabase

from app.core.database import get_mongo_db
from app.models.intraday_monitor import WatchlistMonitorConfig
from app.utils.timezone import now_tz


class WatchlistMonitorConfigRepository:
    COLLECTION = "watchlist_monitor_configs"

    def __init__(self, db: Optional[AsyncIOMotorDatabase] = None) -> None:
        self._db = db
        self._indexes_ensured = False

    def get_db(self) -> AsyncIOMotorDatabase:
        if self._db is None:
            self._db = get_mongo_db()
        return self._db

    def collection(self) -> Any:
        return self.get_db()[self.COLLECTION]

    async def ensure_indexes(self) -> None:
        if self._indexes_ensured:
            return
        await self.collection().create_index(
            [("user_id", 1), ("market", 1), ("symbol", 1)],
            unique=True,
            name="user_market_symbol_unique",
            background=True,
        )
        await self.collection().create_index(
            [("user_id", 1), ("monitor_enabled", 1), ("updated_at", -1)],
            name="user_enabled_updated",
            background=True,
        )
        self._indexes_ensured = True

    async def upsert_config(self, config: WatchlistMonitorConfig) -> dict:
        await self.ensure_indexes()
        now = now_tz()
        document = config.model_dump(mode="python")
        document["intervals"] = [item.value for item in config.intervals]
        document["minimum_strength"] = config.minimum_strength.value
        document["updated_at"] = now
        result = await self.collection().find_one_and_update(
            {
                "user_id": config.user_id,
                "market": config.market,
                "symbol": config.symbol,
            },
            {
                "$set": document,
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
            return_document=True,
        )
        return self._normalize(result)

    async def get_config(
        self, *, user_id: str, symbol: str, market: str = "CN"
    ) -> Optional[dict]:
        document = await self.collection().find_one(
            {"user_id": user_id, "market": market, "symbol": symbol}
        )
        return self._normalize(document) if document else None

    async def list_configs(
        self,
        *,
        user_id: str,
        monitor_enabled: Optional[bool] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        query: dict[str, Any] = {"user_id": user_id}
        if monitor_enabled is not None:
            query["monitor_enabled"] = monitor_enabled
        skip = (page - 1) * page_size
        collection = self.collection()
        total = await collection.count_documents(query)
        cursor = (
            collection.find(query)
            .sort([("updated_at", -1), ("symbol", 1)])
            .skip(skip)
            .limit(page_size)
        )
        items = [self._normalize(item) for item in await cursor.to_list(length=page_size)]
        return {"items": items, "total": total, "page": page, "page_size": page_size}

    async def disable_config(
        self, *, user_id: str, symbol: str, market: str = "CN"
    ) -> bool:
        result = await self.collection().update_one(
            {"user_id": user_id, "market": market, "symbol": symbol},
            {"$set": {"monitor_enabled": False, "updated_at": now_tz()}},
        )
        return result.modified_count > 0

    async def list_enabled_configs(self, *, limit: int = 1000) -> List[dict]:
        cursor = (
            self.collection()
            .find({"monitor_enabled": True})
            .sort([("user_id", 1), ("symbol", 1)])
            .limit(limit)
        )
        return [self._normalize(item) for item in await cursor.to_list(length=limit)]

    def _normalize(self, document: dict) -> dict:
        item = dict(document)
        if "_id" in item:
            item["id"] = str(item.pop("_id"))
        for key in ("created_at", "updated_at"):
            if hasattr(item.get(key), "isoformat"):
                item[key] = item[key].isoformat()
        return item


_watchlist_monitor_config_repository: Optional[WatchlistMonitorConfigRepository] = None


def get_watchlist_monitor_config_repository() -> WatchlistMonitorConfigRepository:
    global _watchlist_monitor_config_repository
    if _watchlist_monitor_config_repository is None:
        _watchlist_monitor_config_repository = WatchlistMonitorConfigRepository()
    return _watchlist_monitor_config_repository
