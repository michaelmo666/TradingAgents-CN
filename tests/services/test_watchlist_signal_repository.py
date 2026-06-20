import asyncio
from datetime import datetime, timedelta

from app.models.intraday_monitor import (
    IntradayInterval,
    SignalDirection,
    SignalEvent,
    SignalStrength,
)
from app.services.watchlist_signal_repository import WatchlistSignalRepository


class _InsertResult:
    def __init__(self, inserted_id):
        self.inserted_id = inserted_id


class _FakeCollection:
    def __init__(self):
        self.indexes = []
        self.documents = []

    async def create_index(self, keys, **kwargs):
        self.indexes.append((keys, kwargs))
        return kwargs.get("name")

    async def find_one(self, query, projection=None, sort=None):
        for doc in self.documents:
            if self._matches(doc, query):
                return {"_id": doc["_id"]}
        return None

    async def insert_one(self, document):
        document = dict(document)
        document["_id"] = f"signal-{len(self.documents) + 1}"
        self.documents.append(document)
        return _InsertResult(document["_id"])

    def _matches(self, doc, query):
        for key, expected in query.items():
            value = doc.get(key)
            if isinstance(expected, dict):
                if "$gte" in expected and not (value >= expected["$gte"]):
                    return False
            elif value != expected:
                return False
        return True


class _FakeDatabase:
    def __init__(self):
        self.collection = _FakeCollection()

    def __getitem__(self, name):
        return self.collection


def _event(
    *,
    rule_code="price_high",
    direction=SignalDirection.BULLISH,
    bar_time=datetime(2026, 6, 19, 9, 31),
    detected_at=datetime(2026, 6, 19, 9, 32),
):
    return SignalEvent(
        user_id="user-1",
        symbol="000001",
        interval=IntradayInterval.ONE_MINUTE,
        rule_code=rule_code,
        direction=direction,
        strength=SignalStrength.MEDIUM,
        current_price=11,
        bar_time=bar_time,
        detected_at=detected_at,
        reason="threshold reached",
    )


def test_repository_creates_signal_indexes_once():
    async def _run():
        db = _FakeDatabase()
        repository = WatchlistSignalRepository(db=db)

        await repository.ensure_indexes()
        await repository.ensure_indexes()

        assert len(db.collection.indexes) == 3
        assert db.collection.indexes[0][1]["unique"] is True
        assert db.collection.indexes[1][1]["name"] == "cooldown_lookup"

    asyncio.run(_run())


def test_persist_new_events_skips_same_dedupe_key():
    async def _run():
        db = _FakeDatabase()
        repository = WatchlistSignalRepository(db=db)
        event = _event()

        first = await repository.persist_new_events([event], cooldown_minutes=0)
        second = await repository.persist_new_events([event], cooldown_minutes=0)

        assert first == ["signal-1"]
        assert second == []
        assert len(db.collection.documents) == 1

    asyncio.run(_run())


def test_persist_new_events_applies_same_direction_cooldown():
    async def _run():
        db = _FakeDatabase()
        repository = WatchlistSignalRepository(db=db)
        first = _event()
        second = _event(
            bar_time=datetime(2026, 6, 19, 9, 35),
            detected_at=datetime(2026, 6, 19, 9, 36),
        )

        inserted = await repository.persist_new_events(
            [first, second], cooldown_minutes=30
        )

        assert inserted == ["signal-1"]
        assert len(db.collection.documents) == 1

    asyncio.run(_run())


def test_persist_new_events_allows_opposite_direction_during_cooldown():
    async def _run():
        db = _FakeDatabase()
        repository = WatchlistSignalRepository(db=db)
        first = _event(direction=SignalDirection.BULLISH)
        second = _event(
            rule_code="price_low",
            direction=SignalDirection.BEARISH,
            bar_time=datetime(2026, 6, 19, 9, 35),
            detected_at=datetime(2026, 6, 19, 9, 36),
        )

        inserted = await repository.persist_new_events(
            [first, second], cooldown_minutes=30
        )

        assert inserted == ["signal-1", "signal-2"]
        assert len(db.collection.documents) == 2

    asyncio.run(_run())
