import asyncio

from app.models.intraday_monitor import IntradayInterval, SignalStrength, WatchlistMonitorConfig
from app.services.watchlist_monitor_config_repository import WatchlistMonitorConfigRepository


class _FakeResult:
    def __init__(self, modified_count=0):
        self.modified_count = modified_count


class _Cursor:
    def __init__(self, documents):
        self.documents = documents

    def sort(self, spec):
        return self

    def skip(self, n):
        return self

    def limit(self, n):
        return self

    async def to_list(self, length):
        return self.documents[:length]


class _Collection:
    def __init__(self):
        self.indexes = []
        self.documents = []

    async def create_index(self, keys, **kwargs):
        self.indexes.append((keys, kwargs))
        return kwargs.get("name")

    async def find_one_and_update(self, query, update, upsert=False, return_document=None):
        for doc in self.documents:
            if all(doc.get(k) == v for k, v in query.items()):
                doc.update(update["$set"])
                return doc
        doc = {**query, **update["$setOnInsert"], **update["$set"], "_id": "config-1"}
        self.documents.append(doc)
        return doc

    async def find_one(self, query):
        for doc in self.documents:
            if all(doc.get(k) == v for k, v in query.items()):
                return doc
        return None

    def find(self, query):
        return _Cursor([
            doc for doc in self.documents
            if all(doc.get(k) == v for k, v in query.items())
        ])

    async def count_documents(self, query):
        return len([
            doc for doc in self.documents
            if all(doc.get(k) == v for k, v in query.items())
        ])

    async def update_one(self, query, update):
        for doc in self.documents:
            if all(doc.get(k) == v for k, v in query.items()):
                changed = doc.get("monitor_enabled") is not False
                doc.update(update["$set"])
                return _FakeResult(1 if changed else 0)
        return _FakeResult(0)


class _Db:
    def __init__(self):
        self.collection = _Collection()

    def __getitem__(self, name):
        return self.collection


def test_config_repository_upserts_lists_and_disables_configs():
    async def _run():
        db = _Db()
        repository = WatchlistMonitorConfigRepository(db=db)
        config = WatchlistMonitorConfig(
            user_id="user-1",
            symbol="000001",
            intervals=[IntradayInterval.ONE_MINUTE, IntradayInterval.FIVE_MINUTES],
            enabled_rules=["price_threshold"],
            minimum_strength=SignalStrength.MEDIUM,
            price_alert_high=11,
        )

        saved = await repository.upsert_config(config)
        fetched = await repository.get_config(user_id="user-1", symbol="000001")
        listed = await repository.list_configs(user_id="user-1")
        disabled = await repository.disable_config(user_id="user-1", symbol="000001")

        assert len(db.collection.indexes) == 2
        assert saved["intervals"] == ["1m", "5m"]
        assert saved["minimum_strength"] == "medium"
        assert fetched["symbol"] == "000001"
        assert listed["total"] == 1
        assert disabled is True
        assert db.collection.documents[0]["monitor_enabled"] is False

    asyncio.run(_run())
