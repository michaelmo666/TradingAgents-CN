"""MongoDB persistence for normalized intraday bars."""

from __future__ import annotations

from datetime import datetime
from typing import Iterable, List, Optional

from motor.motor_asyncio import AsyncIOMotorDatabase
from pymongo import UpdateOne

from app.core.database import get_mongo_db
from app.models.intraday_monitor import IntradayBar, IntradayInterval


class IntradayBarRepository:
    COLLECTION = "intraday_bars"

    def __init__(self, db: Optional[AsyncIOMotorDatabase] = None) -> None:
        self._db = db
        self._indexes_ensured = False

    def collection(self):
        return (self._db or get_mongo_db())[self.COLLECTION]

    async def ensure_indexes(self) -> None:
        if self._indexes_ensured:
            return
        collection = self.collection()
        await collection.create_index(
            [("market", 1), ("symbol", 1), ("interval", 1), ("bar_time", 1)],
            unique=True,
            name="market_symbol_interval_time_unique",
            background=True,
        )
        await collection.create_index(
            [("symbol", 1), ("bar_time", -1)],
            name="symbol_bar_time",
            background=True,
        )
        self._indexes_ensured = True

    async def upsert_bars(self, bars: Iterable[IntradayBar]) -> int:
        items = list(bars)
        if not items:
            return 0
        await self.ensure_indexes()
        operations = []
        for bar in items:
            document = bar.model_dump(mode="python")
            document["interval"] = bar.interval.value
            key = {
                "market": bar.market,
                "symbol": bar.symbol,
                "interval": bar.interval.value,
                "bar_time": bar.bar_time,
            }
            operations.append(UpdateOne(key, {"$set": document}, upsert=True))
        result = await self.collection().bulk_write(operations, ordered=False)
        return result.upserted_count + result.modified_count

    async def list_bars(
        self,
        *,
        symbol: str,
        market: str = "CN",
        interval: IntradayInterval = IntradayInterval.ONE_MINUTE,
        start_at: Optional[datetime] = None,
        end_at: Optional[datetime] = None,
        limit: int = 500,
    ) -> List[dict]:
        query = {"market": market, "symbol": symbol, "interval": interval.value}
        if start_at or end_at:
            query["bar_time"] = {}
            if start_at:
                query["bar_time"]["$gte"] = start_at
            if end_at:
                query["bar_time"]["$lte"] = end_at
        cursor = self.collection().find(query, {"_id": 0}).sort("bar_time", -1).limit(limit)
        rows = await cursor.to_list(length=limit)
        rows.reverse()
        return rows


_repository: Optional[IntradayBarRepository] = None


def get_intraday_bar_repository() -> IntradayBarRepository:
    global _repository
    if _repository is None:
        _repository = IntradayBarRepository()
    return _repository
