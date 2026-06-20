import asyncio
from datetime import datetime

from app.models.intraday_monitor import IntradayBar
from app.services.intraday_bar_repository import IntradayBarRepository


class _Result:
    upserted_count = 1
    modified_count = 0


class _Collection:
    def __init__(self):
        self.indexes = []
        self.operations = []

    async def create_index(self, keys, **kwargs):
        self.indexes.append((keys, kwargs))

    async def bulk_write(self, operations, ordered=False):
        self.operations.extend(operations)
        return _Result()


class _Database:
    def __init__(self):
        self.value = _Collection()

    def __getitem__(self, _name):
        return self.value


def test_upsert_bars_creates_indexes_and_writes_normalized_bar():
    async def _run():
        db = _Database()
        repository = IntradayBarRepository(db=db)
        affected = await repository.upsert_bars([
            IntradayBar(
                symbol="000001",
                bar_time=datetime(2026, 6, 19, 9, 31),
                open=10, high=10.2, low=9.9, close=10.1,
                volume=1000, amount=10100,
            )
        ])
        assert affected == 1
        assert len(db.value.indexes) == 2
        assert len(db.value.operations) == 1

    asyncio.run(_run())
